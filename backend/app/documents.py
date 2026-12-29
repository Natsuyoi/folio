"""Library file lifecycle, preview and retrieval diagnostics."""
import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from . import rag, security, showcase
from .db import DB, Chunk, Document, DocumentJob, Library
from .security import user_id

router = APIRouter(prefix="/api")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def fingerprint(parts):
    return digest(json.dumps([(p, s) for p,s in parts],ensure_ascii=False).encode())


def fragments(db,did):
    return db.execute(select(Chunk.page,Chunk.body).where(Chunk.doc==did).order_by(Chunk.seq)).all()


def backfill():
    with DB.begin() as db:
        missing=db.scalars(select(Document).where(~Document.id.in_(select(DocumentJob.doc))))
        for d in missing:
            raw=d.raw
            db.add(DocumentJob(doc=d.id,digest=digest(raw) if raw else None,
                   text_digest=fingerprint(fragments(db,d.id)) if d.count else None,
                   size=len(raw) if raw else None,progress=100 if d.state=="ready" else 0))


def owned(db,lid,owner):
    lib=db.get(Library,lid)
    if not lib: raise HTTPException(404,"知识库不存在。")
    if lib.owner!=owner: raise HTTPException(403,"无权访问此知识库。")


def get_doc(db,did,owner):
    d=db.get(Document,did)
    if not d: raise HTTPException(404,"文档不存在。")
    owned(db,d.library,owner)
    return d


def summary(d,job):
    return dict(id=d.id,name=d.name,state=d.state,count=d.count,error=d.error,
                created=d.created,size=job.size,original=job.size is not None,
                indexed=d.count>0,vectorized=d.count>0 and d.space==rag.SPACE,
                operation=job.kind,attempt=job.attempt,progress=job.progress,updated=job.updated)


@router.get("/libraries/{lid}/documents")
def listing(lid:str,owner:str=Depends(user_id)):
    with DB() as db:
        owned(db,lid,owner)
        rows=db.execute(select(Document,DocumentJob).join(DocumentJob).where(
            Document.library==lid).order_by(Document.created,Document.id))
        return [summary(d,j) for d,j in rows]


async def read_file(file):
    name=Path((file.filename or "").replace("\\","/")).name
    if len(name)>180 or not name.lower().endswith((".txt",".md",".pdf")):
        raise HTTPException(415,"仅支持 PDF、MD、TXT，文件名最长 180 字符。")
    raw=await file.read(rag.LIMIT+1)
    if not raw or len(raw)>rag.LIMIT:
        raise HTTPException(413,"文件必须非空且不超过 4 MiB。")
    return name,raw


def check_duplicate(db,lid,sha,old_text=None,ignore=None):
    hit=db.scalar(select(Document).join(DocumentJob).where(
        Document.library==lid,Document.id!=ignore,DocumentJob.digest==sha))
    if not hit and old_text:
        hit=db.scalar(select(Document).join(DocumentJob).where(
            Document.library==lid,Document.id!=ignore,DocumentJob.digest.is_(None),
            DocumentJob.text_digest==old_text))
    if hit:
        raise HTTPException(409,f"已跳过重复内容：{hit.name}")


@router.post("/libraries/{lid}/documents",status_code=202)
async def upload(lid:str,file:UploadFile=File(),owner:str=Depends(user_id)):
    security.throttle(("upload",owner),60)
    with DB() as db:
        owned(db,lid,owner)
        legacy=db.scalar(select(Document.id).join(DocumentJob).where(
            Document.library==lid,DocumentJob.digest.is_(None),Document.count>0))
    name,raw=await read_file(file)
    if showcase.guest(owner) and len(raw)>2097152: raise HTTPException(413,"游客单份上限 2 MiB。")
    sha=digest(raw)
    old_text=None
    if legacy:
        try: old_text=fingerprint(await asyncio.to_thread(rag.split,name,raw))
        except Exception: pass  # malformed input is handled by the asynchronous worker
    with DB.begin() as db:
        db.execute(text("BEGIN IMMEDIATE"))
        owned(db,lid,owner)
        check_duplicate(db,lid,sha,old_text)
        showcase.reserve("upload:"+owner,2 if showcase.guest(owner) else 30,db)
        doc=Document(library=lid,name=name,raw=raw)
        showcase.reserve("all-uploads",100,db)
        db.add(doc);db.flush()
        job=DocumentJob(doc=doc.id,digest=sha,size=len(raw))
        db.add(job);db.flush()
        return summary(doc,job)


@router.get("/documents/{did}/preview")
def preview(did:str,offset:int=0,owner:str=Depends(user_id)):
    with DB() as db:
        d=get_doc(db,did,owner)
        if not d.count: raise HTTPException(409,"暂无可预览的文本。")
        if offset<0 or offset>=d.count: raise HTTPException(422,"片段范围无效。")
        rows=db.scalars(select(Chunk).where(Chunk.doc==did).order_by(Chunk.seq).offset(offset).limit(10))
        return {"name":d.name,"total":d.count,"offset":offset,
                "chunks":[dict(id=r.id,page=r.page,seq=r.seq,text=r.body) for r in rows]}


@router.delete("/documents/{did}",status_code=204)
def remove(did:str,owner:str=Depends(user_id)):
    with DB.begin() as db:
        db.execute(text("BEGIN IMMEDIATE"))
        db.delete(get_doc(db,did,owner))


@router.post("/documents/{did}/actions/{action}",status_code=202)
async def action(did:str,action:Literal["reparse","reembed","retry"],
                 file:UploadFile | None=File(None),owner:str=Depends(user_id)):
    security.throttle(("maintenance",owner),60)
    with DB() as db:
        d=get_doc(db,did,owner)
        existing=db.get(DocumentJob,did).text_digest
    supplied=await read_file(file) if file else None
    if supplied and showcase.guest(owner) and len(supplied[1])>2097152: raise HTTPException(413,"游客单份上限 2 MiB。")
    showcase.reserve("actions:"+owner,8 if showcase.guest(owner) else 60)
    if supplied and existing:
        try: same=fingerprint(await asyncio.to_thread(rag.split,*supplied))==existing
        except Exception: same=False
        if not same: raise HTTPException(409,"补交原件与已保存的分块不一致，未覆盖旧索引。")
    with DB.begin() as db:
        db.execute(text("BEGIN IMMEDIATE"))
        d=get_doc(db,did,owner)
        j=db.get(DocumentJob,did)
        if d.state in ("pending","processing"): raise HTTPException(409,"该文档已有任务。")
        if action=="retry" and d.state!="failed": raise HTTPException(409,"只有失败任务可重试。")
        kind=j.kind if action=="retry" else action
        if supplied:
            if kind=="reembed" or j.text_digest!=existing:
                raise HTTPException(409,"当前操作无法替换文件。")
            if d.count and j.digest and digest(supplied[1])!=j.digest:
                raise HTTPException(409,"不能替换已入库原件。")
            sha=digest(supplied[1])
            check_duplicate(db,d.library,sha,ignore=did)
            d.name,d.raw=supplied
            j.digest,j.size=sha,len(d.raw)
        if kind=="reembed" and not d.count: raise HTTPException(409,"请先成功解析文档。")
        if kind!="reembed" and j.size is None: raise HTTPException(409,"请补交原件后再解析。")
        d.state,d.error="pending",None
        j.kind,j.progress,j.attempt=kind,0,j.attempt+1
        db.flush()
        return summary(d,j)


class Probe(BaseModel):
    question:str=Field(min_length=1,max_length=3000)
    mode:Literal["hybrid","vector","bm25"]="hybrid"
    k:int=Field(default=rag.K,ge=1,le=10)
    floor:float=Field(default=rag.MIN_SCORE,ge=0,le=1)


@router.post("/libraries/{lid}/probe")
async def probe(lid:str,form:Probe,owner:str=Depends(user_id)):
    with DB() as db: owned(db,lid,owner)
    if not form.question.strip(): raise HTTPException(422,"请输入问题。")
    security.throttle(("search",owner),60)
    start=time.perf_counter()
    vec=None
    warning=None
    if form.mode!="bm25":
        try: vec,=await rag.vectors([form.question])
        except Exception:
            warning="向量服务不可用。" + ("仅展示关键词结果。" if form.mode=="hybrid" else "")
    mid=time.perf_counter()
    comparison=None
    if form.mode=="hybrid":
        codes=sorted(rag.hybrid.identifiers(form.question))
        hits, missing=rag.retrieve(owner,lid,form.question,vec,form.k,form.floor)
        before=rag.retrieve(owner,lid,form.question,vec,form.k,form.floor,strict=False)[0] if codes else hits
        comparison={"codes":codes,"missing":missing,
                    "before":[{"id":h["id"],"source":h["source"],"chunk":h["chunk"]} for h in before]}
    else:
        hits=rag.hybrid.ranked(owner,lid,form.question,vec,rag.SPACE,form.k,form.floor,form.mode)
    return {"results":hits,"comparison":comparison,"warning":warning,"mode":form.mode,"model":rag.EMBED,
            "elapsed_ms":round((time.perf_counter()-start)*1000,2),
            "embedding_ms":round((mid-start)*1000,2),"context":"\n\n".join(
                f"[{i}] {r['text']}" for i,r in enumerate(hits,1))}
