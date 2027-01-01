"""Read-only, owner-scoped tools. Context and artifact receipts are server-owned.

Never construct ToolContext from model/client arguments. Reuse it within one run;
execute records successful results for generate_report, not arbitrary evidence.
"""
import asyncio
from copy import deepcopy
from dataclasses import dataclass, field
import os
from typing import Annotated

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import Integer, func, select
from sqlalchemy.exc import OperationalError

from . import documents, rag
from .db import DB, Chunk, Document

TOOL_TIMEOUT = max(.01, min(30., float(os.getenv("TOOL_TIMEOUT_SECONDS", "2"))))
MAX_RETRIES = 1
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


@dataclass
class ToolContext:
    owner: str
    library: str
    artifacts: list = field(default_factory=list)
    _receipts: dict = field(default_factory=dict, init=False, repr=False)


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Search(Arguments):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class Empty(Arguments):
    pass


class DocumentArgs(Arguments):
    document: Short


class Summarize(DocumentArgs):
    max_sentences: int = Field(default=5, ge=1, le=12)


class Fields(Arguments):
    fields: list[Short] = Field(min_length=1, max_length=6)

    @field_validator("fields")
    @classmethod
    def unique_fields(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("fields must be unique")
        return values


class Extract(Fields):
    document: Short


class Compare(Fields):
    documents: list[Short] = Field(min_length=2, max_length=3)

    @field_validator("documents")
    @classmethod
    def unique_documents(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("documents must be unique")
        return values


class Report(Arguments):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)] = "资料报告"
    artifact_indices: list[Annotated[int, Field(ge=0)]] | None = Field(default=None, max_length=20)

    @field_validator("artifact_indices")
    @classmethod
    def unique_indices(cls, values):
        if values is not None and (not values or len(set(values)) != len(values)):
            raise ValueError("select unique nonempty artifact indices")
        return values


def _scope(ctx):
    with DB() as db:
        documents.owned(db, ctx.library, ctx.owner)


def _document(db, did, ctx):
    documents.owned(db, ctx.library, ctx.owner)
    doc = db.get(Document, did)
    if not doc or doc.library != ctx.library:
        raise HTTPException(404, "所选文档不在当前知识库。")
    if doc.state != "ready" or not doc.count:
        raise HTTPException(409, "请等待文档索引完成。")
    return doc


def _ref(row, doc, quote=None):
    return dict(id=row.id, doc_id=doc.id, source=doc.name, chunk=row.seq,
                page=row.page, text=quote if quote is not None else row.body,
                score=0., channels=["extractive"])


def _validate_refs(refs, ctx):
    """Check current ownership and exact provenance, including after async work."""
    with DB() as db:
        documents.owned(db, ctx.library, ctx.owner)
        for ref in refs:
            row = db.get(Chunk, ref.get("id"))
            if not row:
                raise HTTPException(409, "引用来源已失效。")
            doc = _document(db, row.doc, ctx)
            if (ref.get("doc_id") != doc.id or ref.get("source") != doc.name
                    or ref.get("page") != row.page or ref.get("chunk") != row.seq
                    or not isinstance(ref.get("text"), str) or not ref["text"]
                    or ref["text"] not in row.body):
                raise HTTPException(409, "引用与原文不一致。")


def _result(summary, data, refs=None):
    return dict(refs=refs or [], summary=summary, data=data)


async def _search(args, ctx):
    hits = await rag.search(ctx.owner, ctx.library, args.query)
    # Only citation fields enter public tool results, not provider/debug metadata.
    refs = [{**{k: h[k] for k in ("id", "doc_id", "source", "chunk", "page", "text")},
             "score": float(h.get("score", 0.)), "channels": list(h.get("channels", []))} for h in hits]
    return _result(f"检索到 {len(refs)} 条原文证据。", {"query": args.query, "matches": refs}, refs)


def _list(args, ctx):
    with DB() as db:
        documents.owned(db, ctx.library, ctx.owner)
        rows = db.scalars(select(Document).where(Document.library == ctx.library)
                          .order_by(Document.created, Document.id).limit(100)).all()
        files = [dict(id=d.id, name=d.name, state=d.state, count=d.count) for d in rows]
        return _result(f"列出 {len(files)} 份文档（最多 100 份）。", {"files": files})


def _stats(args, ctx):
    with DB() as db:
        documents.owned(db, ctx.library, ctx.owner)
        total, ready, chunks = db.execute(select(func.count(Document.id),
            func.coalesce(func.sum((Document.state == "ready").cast(Integer)), 0),
            func.coalesce(func.sum(Document.count), 0)).where(Document.library == ctx.library)).one()
        return _result(f"当前库有 {total} 份文档，{ready} 份已就绪，{chunks} 个片段。",
                       dict(documents=total, ready=ready, chunks=chunks))


def _rows(db, did):
    return db.scalars(select(Chunk).where(Chunk.doc == did).order_by(Chunk.seq).limit(1200)).all()


def _summarize(args, ctx):
    import re
    refs, sentences, seen = [], [], set()
    with DB() as db:
        doc = _document(db, args.document, ctx)
        for row in _rows(db, doc.id):
            for sentence in re.split(r"(?<=[。！？.!?])\s*|[\r\n]+", row.body):
                sentence = sentence.strip()
                if not sentence or sentence in seen:
                    continue
                seen.add(sentence)
                sentences.append(sentence)
                refs.append(_ref(row, doc, sentence))
                if len(sentences) >= args.max_sentences:
                    break
            if len(sentences) >= args.max_sentences:
                break
    return _result("原句抽取摘要（非模型生成）：\n" + "\n".join(sentences),
                   dict(method="extractive", document=args.document, sentences=sentences), refs)


def _field_report(args, ctx, comparison):
    # Lazy import: compare currently depends on agent; tools must not import agent.
    from .compare import candidates, classify
    ids = args.documents if comparison else [args.document]
    matrix = [[None] * len(ids) for _ in args.fields]
    refs, names = [], []
    with DB() as db:
        for col, did in enumerate(ids):
            doc = _document(db, did, ctx)
            names.append(doc.name)
            rows = _rows(db, did)
            by_id = {r.id: r for r in rows}
            for i, pool in enumerate(candidates(rows, args.fields)):
                exact = [item for score, item in pool if score == 3]
                chosen = None
                if exact and len({item["value"] for item in exact}) == 1:
                    chosen = dict(exact[0], method="字段")
                elif not exact and pool and pool[0][0] == 2 and sum(s == 2 for s, _ in pool) == 1:
                    chosen = dict(pool[0][1], method="原句")
                if chosen:
                    chosen["doc_id"] = did
                    matrix[i][col] = chosen
                    ref = _ref(by_id[chosen["id"]], doc, chosen["quote"])
                    if ref not in refs:
                        refs.append(ref)
    rows = [dict(field=f, cells=c, status=classify(c)) for f, c in zip(args.fields, matrix)]
    return _result("按字段和原句抽取完成；未明确的项目保留为空（非模型生成）。",
                   dict(method="extractive", documents=ids, names=names, rows=rows), refs)


def _compare(args, ctx):
    return _field_report(args, ctx, True)


def _extract(args, ctx):
    return _field_report(args, ctx, False)


def _report(args, ctx):
    indices = args.artifact_indices if args.artifact_indices is not None else list(range(len(ctx.artifacts)))
    if not indices or len(indices) > 20:
        raise HTTPException(422, "报告需要 1 至 20 个已成功工具结果。")
    sections, refs = [], []
    for index in indices:
        receipt = ctx._receipts.get(index)
        if (receipt is None or index >= len(ctx.artifacts)
                or receipt[0] != (ctx.owner, ctx.library)
                or ctx.artifacts[index] != receipt[1]):
            raise HTTPException(422, "报告只能使用本次上下文已验证的成功工具结果。")
        artifact = deepcopy(receipt[1])
        if artifact["tool"] == "generate_report":
            raise HTTPException(422, "报告不能作为报告证据。")
        result = artifact["result"]
        _validate_refs(result["refs"], ctx)
        numbers = []
        for ref in result["refs"]:
            if ref not in refs:
                refs.append(ref)
            numbers.append(refs.index(ref) + 1)
        sections.append(dict(tool=artifact["tool"], summary=result["summary"],
                             data=result["data"], citations=numbers))
    def escape(value):
        return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("|", "&#124;").replace("\r", " ").replace("\n", "<br>")

    lines = ["# " + escape(args.title), "", "仅整合已验证工具结果；原句抽取不是模型推断。", ""]
    missing = []
    for section in sections:
        lines.extend(["## " + section["tool"], "", escape(section["summary"]), ""])
        data = section["data"]
        if data.get("rows"):
            names = data["names"]
            lines.extend(["| 字段 | " + " | ".join(escape(n) for n in names) + " | 核对状态 |",
                          "| --- | " + " | ".join("---" for _ in names) + " | --- |"])
            for row in data["rows"]:
                cells = []
                for name, cell in zip(names, row["cells"]):
                    if not cell:
                        cells.append("未找到明确原句")
                        missing.append(f"{name} / {row['field']}")
                    else:
                        number = next(i for i, ref in enumerate(refs, 1)
                                      if ref["id"] == cell["id"] and ref["text"] == cell["quote"])
                        cells.append(escape(cell["value"]) + f" [{number}]")
                lines.append("| " + escape(row["field"]) + " | " + " | ".join(cells) + " | " + row["status"] + " |")
            lines.append("")
        elif section["citations"]:
            lines.append("来源：" + " ".join(f"[{n}]" for n in section["citations"]))
    lines.extend(["", "## 缺失项与风险复核", "",
                  "缺失明确证据：" + ("；".join(escape(v) for v in missing) if missing else "所选字段未发现空项；不代表资料完整。"),
                  "未实现风险等级或‘风险最高’的自动判定；差异、缺失及其业务影响均待人工风险复核。",
                  "", "## 原句引用", ""])
    lines.extend(f"[{i}] {escape(ref['source'])} · 第 {ref['page']} 页 · 片段 {ref['chunk']}：{escape(ref['text'])}"
                 for i, ref in enumerate(refs, 1))
    text = "\n".join(lines)
    return _result(text, dict(title=args.title, method="verified_tool_results", sections=sections,
                             markdown=text, missing=missing, risk_assessment="not_implemented"), refs)


class ToolRegistry:
    def __init__(self):
        self._tools = {
            "search_knowledge": (Search, _search, "检索当前知识库的原文证据"),
            "list_documents": (Empty, _list, "列出当前知识库的文档与状态"),
            "library_stats": (Empty, _stats, "统计当前知识库的文档与片段"),
            "compare_documents": (Compare, _compare, "按字段对比两至三份文档的原句"),
            "summarize_document": (Summarize, _summarize, "抽取文档原句作为摘要，非模型生成"),
            "extract_information": (Extract, _extract, "按字段抽取文档原句，非模型生成"),
            "generate_report": (Report, _report, "整合本次已成功工具结果并复验引用来源"),
        }

    def schemas(self):
        return [{"type": "function", "function": {"name": name, "description": description,
                 "parameters": model.model_json_schema()}}
                for name, (model, _, description) in self._tools.items()]

    async def execute(self, name, args, ctx):
        if name not in self._tools:
            raise ValueError("unsupported tool")
        if not isinstance(ctx, ToolContext):
            raise TypeError("server ToolContext required")
        model, handler, _ = self._tools[name]
        parsed = model.model_validate(args)
        for attempt in range(MAX_RETRIES + 1):
            phase = "scope"
            try:
                async with asyncio.timeout(TOOL_TIMEOUT):
                    await asyncio.to_thread(_scope, ctx)
                    phase = "async_handler" if asyncio.iscoroutinefunction(handler) else "thread_handler"
                    if phase == "async_handler":
                        result = await handler(parsed, ctx)
                    else:
                        result = await asyncio.to_thread(handler, parsed, ctx)
                    phase = "validation"
                    await asyncio.to_thread(_validate_refs, result["refs"], ctx)
                # No timed-out or failed result ever enters the artifact ledger.
                artifact = dict(tool=name, result=deepcopy(result))
                index = len(ctx.artifacts)
                ctx.artifacts.append(artifact)
                ctx._receipts[index] = ((ctx.owner, ctx.library), deepcopy(artifact))
                return result
            except TimeoutError:
                # asyncio cannot terminate a running worker thread. Retrying while
                # it is still active would amplify resource usage and duplicate work.
                if phase != "async_handler" or attempt >= MAX_RETRIES:
                    raise
                await asyncio.sleep(.02 * (attempt + 1))
            except (httpx.TransportError, OperationalError):
                if attempt >= MAX_RETRIES:
                    raise
                await asyncio.sleep(.02 * (attempt + 1))


registry = ToolRegistry()
