"""Opt-in retrieval transforms. Local heuristics are explicitly not semantic models."""
from dataclasses import asdict, dataclass
import os
import re
import time

from sqlalchemy import select

from . import hybrid
from .db import DB, Chunk, Document, Library


@dataclass(frozen=True)
class RetrievalOptions:
    rewrite: bool = True
    multi_query: bool = True
    rerank: bool = True
    parent_child: bool = True
    compress: bool = True
    deduplicate: bool = True
    confidence: bool = True
    documents: tuple[str, ...] = ()
    name_contains: str = ""
    page_min: int = 1
    page_max: int = 120
    min_coverage: float = .12

    def __post_init__(self):
        if not 1 <= self.page_min <= self.page_max <= 120 or len(self.documents) > 100:
            raise ValueError("invalid metadata bounds")
        if not 0 <= self.min_coverage <= 1 or len(self.name_contains) > 180:
            raise ValueError("invalid retrieval options")

    @classmethod
    def environment(cls):
        names = ("rewrite", "multi_query", "rerank", "parent_child", "compress", "deduplicate", "confidence")
        return cls(**{n: os.getenv("RAG_" + n.upper(), "true").lower() == "true" for n in names})


def queries(question, history, options):
    # Same explicit subject-carrying rule as legacy chat, avoiding a circular agent import.
    q = question.strip()
    if options.rewrite and history and re.match(r"^(那|它|这个|上述|前者|后者|what about|how about)", q, re.I):
        q = history[-1]["q"][:240] + "；后续问题：" + q
    result = [q]
    if options.multi_query:
        # Split compound clauses, not invented synonyms or benchmark-specific rewrites.
        parts = [p.strip() for p in re.split(r"[；;？?]|以及|并且", q) if len(p.strip()) >= 4]
        for part in parts:
            if part not in result:
                result.append(part)
    return result[:3]


def metadata_ids(owner, library, options):
    with DB() as db:
        conditions = [Library.owner == owner, Library.id == library, Document.count > 0]
        if options.documents:
            conditions.append(Document.id.in_(options.documents))
        if options.name_contains:
            conditions.append(Document.name.contains(options.name_contains, autoescape=True))
        return tuple(db.scalars(select(Document.id).join(Library).where(*conditions)))


def compress(query, body):
    terms = set(hybrid.terms(query).split())
    # Track offsets rather than joining sentences: citations must be a literal
    # substring, including whitespace and everything between separated hits.
    spans = [(m.start(), m.end()) for m in re.finditer(r"[^。！？.!?\r\n]+[。！？.!?]*", body)
             if m.group().strip()]
    matches = [i for i, (start, end) in enumerate(spans)
               if terms & set(hybrid.terms(body[start:end]).split())]
    if not matches:
        return body
    first = max(0, matches[0] - 1)
    last = min(len(spans) - 1, matches[-1] + 1)
    return body[spans[first][0]:spans[last][1]]


async def search(owner, library, question, options=None, history=None):
    from . import rag
    started = time.perf_counter()
    options = options or RetrievalOptions.environment()
    lookup = queries(question, history or [], options)
    dids = metadata_ids(owner, library, options)
    if not dids:
        return [], {"queries": lookup, "options": asdict(options), "elapsed_ms": round((time.perf_counter()-started)*1000,2), "reason": "no_matching_documents"}
    pool = {}
    warnings = []
    for query in lookup:
        try:
            vector, = await rag.vectors([query])
        except Exception:
            vector = None
            warnings.append("embedding_unavailable")
        candidates = hybrid.ranked(owner, library, query, vector, rag.SPACE, min(30, rag.K*3), rag.MIN_SCORE,
                                   strict=True, document_ids=dids, page_min=options.page_min, page_max=options.page_max)
        for rank, hit in enumerate(candidates, 1):
            item = pool.setdefault(hit["id"], dict(hit, multi_rrf=0.0))
            item["multi_rrf"] += 1 / (60 + rank)
    ranked = sorted(pool.values(), key=lambda x: (-x["multi_rrf"], x["id"]))
    if options.rerank:
        # Scoring and duplicate removal are separate switches; retain each hit here.
        terms = set(hybrid.terms(lookup[0]).split())
        for item in ranked:
            match = terms.intersection(hybrid.terms(item["text"]).split())
            item["coverage"] = round(len(match) / max(1, len(terms)), 4)
            item["rerank"] = round(60 * item["multi_rrf"] + .5 * item["coverage"] + .25 * item["score"], 5)
        ranked.sort(key=lambda item: (-item["rerank"], item["id"]))
    hits, seen = [], set()
    for hit in ranked:
        body = hit["text"]
        terms = set(hybrid.terms(lookup[0]).split())
        coverage = len(terms & set(hybrid.terms(body).split())) / max(1, len(terms))
        if options.confidence and coverage < options.min_coverage:
            continue
        key = "".join(body.casefold().split())
        if options.deduplicate and key in seen:
            continue
        seen.add(key)
        item = dict(hit, coverage=round(coverage, 4))
        if options.compress:
            compressed = compress(lookup[0], body)
            # Preserve identifiers used by the guard in the cited text itself.
            required = hybrid.identifiers(question) & hybrid.identifiers(body)
            item["text"] = compressed if required <= hybrid.identifiers(compressed) else body
            item["compressed"] = item["text"] != body
        hits.append(item)
        if len(hits) >= rag.K:
            break
    codes = hybrid.identifiers(question)
    present = {code for h in hits for code in hybrid.identifiers(h["text"])}
    if codes - present:
        hits = []
    # Append independently citable neighbors after all ranked hits. A separate K
    # budget preserves hit order and prevents expansion from displacing evidence.
    # Guard the original hits first: adjacent text must not validate an otherwise
    # unsupported identifier query.
    if options.parent_child and hits:
        initial_count = len(hits)
        ids = {h["id"] for h in hits}
        with DB() as db:
            for hit in list(hits):
                rows = db.execute(select(Chunk, Document.name).join(Document).join(Library).where(
                    Library.owner == owner, Library.id == library,
                    Document.id.in_(dids), Document.id == hit["doc_id"], Document.count > 0,
                    Chunk.page >= options.page_min, Chunk.page <= options.page_max,
                    Chunk.seq.in_((hit["chunk"] - 1, hit["chunk"] + 1)))
                    .order_by(Chunk.seq, Chunk.id)).all()
                for row, name in rows:
                    key = "".join(row.body.casefold().split())
                    if row.id in ids or not row.body or (options.deduplicate and key in seen):
                        continue
                    ids.add(row.id)
                    seen.add(key)
                    hits.append(dict(id=row.id, doc_id=row.doc, source=name, chunk=row.seq,
                                     page=row.page, text=row.body, score=0., channels=["adjacent"]))
                    if len(hits) >= initial_count + rag.K:
                        break
                if len(hits) >= initial_count + rag.K:
                    break
    return hits, {"queries": lookup, "options": asdict(options), "warnings": sorted(set(warnings)),
                  "elapsed_ms": round((time.perf_counter()-started)*1000,2), "candidate_count": len(pool),
                  "method": "local_clause_queries_lexical_rerank_adjacent_parent"}
