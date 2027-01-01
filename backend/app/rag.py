"""Ingestion, embeddings and owner-scoped exact cosine retrieval."""
import asyncio
import hashlib
import io
import math
import os
import re
from collections import Counter

import httpx
from pypdf import PdfReader
from sqlalchemy import select, text, update
from sqlite_vec import serialize_float32

from . import hybrid
from .db import DB, Chunk, Document

PROVIDER = os.getenv("MODEL_PROVIDER","openai")
BASE = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
KEY = os.getenv("OPENAI_API_KEY", "")
MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")
EMBED = os.getenv("EMBEDDING_MODEL", "local-hash-v1")
SPACE = EMBED if EMBED == "local-hash-v1" else BASE + "|" + EMBED
if PROVIDER == "ollama":
    BASE=os.getenv("OLLAMA_BASE_URL","http://host.docker.internal:11434").rstrip("/")+"/v1"
    SPACE=BASE+"|"+EMBED if EMBED!="local-hash-v1" else EMBED
EMBED_BASE = os.getenv("EMBEDDING_BASE_URL","").rstrip("/")
if EMBED_BASE and EMBED!="local-hash-v1":
    SPACE=EMBED_BASE+"|"+EMBED
LIMIT = 4 * 1024 * 1024
K = max(1, min(10, int(os.getenv("TOP_K", "4"))))
MIN_SCORE = float(os.getenv("MIN_SCORE", "0.17"))

def local_vector(value):
    tokens = re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]", value.casefold())
    grams = tokens + [a + ":" + b for a, b in zip(tokens, tokens[1:])]
    v = [0.0] * 768
    for token, n in Counter(grams).items():
        h = hashlib.blake2s(token.encode(), digest_size=4).digest()
        v[int.from_bytes(h[:3], "little") % len(v)] += (1 if h[3] & 1 else -1) * math.sqrt(n)
    return serialize_float32(v)

async def vectors(items):
    if EMBED == "local-hash-v1":
        return await asyncio.to_thread(lambda: [local_vector(x) for x in items])
    from .showcase import reserve
    key=os.getenv("EMBEDDING_API_KEY","") if EMBED_BASE else (KEY if PROVIDER!="ollama" else "")
    if key: reserve("embeddings",int(os.getenv("EMBEDDING_DAILY_CALLS","600")))
    async with httpx.AsyncClient(timeout=80) as client:
        r = await client.post((EMBED_BASE or BASE) + "/embeddings", headers=({"Authorization":"Bearer " + key} if key else {}),
                              json={"model": EMBED, "input": items})
        r.raise_for_status()
        data = sorted(r.json()["data"], key=lambda row: row["index"])
        if [x["index"] for x in data] != list(range(len(items))):
            raise ValueError("invalid embedding response")
        return [serialize_float32(x["embedding"]) for x in data]

def split(name, raw):
    if name.lower().endswith(".pdf"):
        pdf = PdfReader(io.BytesIO(raw))
        if pdf.is_encrypted or len(pdf.pages) > 120:
            raise ValueError("unsupported PDF")
        pages = ((i + 1, p.extract_text() or "") for i, p in enumerate(pdf.pages))
    else:
        pages = [(1, raw.decode("utf-8-sig"))]
    parts = []
    for page, body in pages:
        body = body.strip()
        if os.getenv("RAG_STRUCTURE_SPLIT", "false").lower() == "true":
            # Keep section boundaries; only oversized sections use the legacy overlap window.
            sections = re.split(r"(?m)(?=^#{1,6}\s)|\n\s*\n", body)
            for section in sections:
                section = section.strip()
                if not section:
                    continue
                for start in range(0, len(section), 540):
                    chunk = section[start:start+640].strip()
                    if chunk:
                        parts.append((page, chunk))
                    if len(parts) > 1200:
                        raise ValueError("too many chunks")
                    if start + 640 >= len(section):
                        break
            continue
        for start in range(0, len(body), 540):
            chunk = body[start:start + 640].strip()
            if chunk:
                parts.append((page, chunk))
            if len(parts) > 1200:
                raise ValueError("too many chunks")
            if start + 640 >= len(body):
                break
    if not parts:
        raise ValueError("no text")
    return parts

async def ingest_one():
    from .db import DocumentJob
    from .documents import fingerprint, fragments
    with DB.begin() as db:
        doc=db.scalar(select(Document).where(Document.state=="pending")
                       .order_by(Document.created,Document.id).limit(1))
        if not doc: return False
        did=doc.id
        job=db.get(DocumentJob,did)
        kind=job.kind
        doc.state,job.progress="processing",5
        previous=fragments(db,did)
        name,raw=doc.name,doc.raw if kind!="reembed" else None
    try:
        parts=previous if kind=="reembed" else await asyncio.to_thread(split,name,raw)
        if not parts: raise ValueError("empty")
        space=SPACE
        values=[]
        try:
            for i in range(0,len(parts),32):
                with DB.begin() as db:
                    job=db.get(DocumentJob,did)
                    if not job:return True
                    job.progress=15+int(80*i/len(parts))
                values.extend(await vectors([s for _,s in parts[i:i+32]]))
        except httpx.HTTPError:
            if previous: raise
            # Only a first import may fall back; never overwrite a healthy vector.
            space,values="fts-only",[b""]*len(parts)
        if len(values)!=len(parts):raise ValueError("incomplete embeddings")
        with DB.begin() as db:
            db.execute(text("BEGIN IMMEDIATE"))
            doc=db.get(Document,did)
            if not doc:return True
            job=db.get(DocumentJob,did)
            if previous and fingerprint(previous)==fingerprint(parts):
                # Stable ids keep old citations clickable across re-parses.
                rows=db.scalars(select(Chunk).where(Chunk.doc==did).order_by(Chunk.seq)).all()
                for row,v in zip(rows,values,strict=True):row.vector=v
            else:
                db.execute(text("DELETE FROM chunks WHERE doc=:id"),{"id":did})
                db.add_all([Chunk(doc=did,seq=i+1,page=p,body=s,vector=v)
                            for i,((p,s),v) in enumerate(zip(parts,values,strict=True))])
                db.flush()
                hybrid.index_doc(db,did)
            job.text_digest,job.progress=fingerprint(parts),100
            doc.state,doc.count,doc.space,doc.error="ready",len(parts),space,None
    except Exception as exc:
        msg="向量服务失败，请稍后重试。" if isinstance(exc,httpx.HTTPError) else "处理失败，请检查 UTF-8 编码、PDF 文本层、大小限制及模型设置。"
        with DB.begin() as db:
            db.execute(update(Document).where(Document.id==did).values(state="failed",error=msg))
    return True

async def worker():
    while True:
        try:
            worked = await ingest_one() or await hybrid.upgrade_one(SPACE,vectors)
        except Exception:
            await asyncio.sleep(5)
            worked = False
        await asyncio.sleep(0.05 if worked else 0.6)

def advanced_enabled():
    return os.getenv("ADVANCED_RAG", "false").lower() == "true"


async def search(owner, lib, query, *, options=None, history=None):
    if options is not None or advanced_enabled():
        from .advanced_rag import search as advanced_search
        return (await advanced_search(owner, lib, query, options, history))[0]
    try:
        v, = await vectors([query])
    except Exception:
        v = None  # BM25 remains usable during provider outages.
    return retrieve(owner, lib, query, v, K, MIN_SCORE)[0]


def retrieve(owner, lib, query, vector, k, floor, *, strict=True):
    pool = hybrid.ranked(owner, lib, query, vector, SPACE, min(30, k*3), floor, strict=strict)
    for rank, hit in enumerate(pool, 1):
        hit["fusion_rank"] = rank
    hits = rerank(query, pool, k)
    codes = hybrid.identifiers(query) if strict else set()
    if not codes:
        return hits, []
    present = {c for hit in hits for c in hybrid.identifiers(hit["text"])}
    missing = sorted(codes - present)
    return ([] if missing else hits), missing


def rerank(query,hits,k):
    """Lexical coverage and cosine reranking on reciprocal-rank candidates."""
    terms=set(hybrid.terms(query).split())
    for r in hits:
        match=terms.intersection(hybrid.terms(r["text"]).split())
        r["coverage"]=round(len(match)/max(1,len(terms)),4)
        r["rerank"]=round(60*r["rrf"] + .5*r["coverage"] + .25*r["score"],5)
    seen=set()
    result=[]
    for r in sorted(hits,key=lambda x:-x["rerank"]):
        key="".join(r["text"].casefold().split())
        if key not in seen:
            result.append(r)
            seen.add(key)
        if len(result)==k: break
    return result
