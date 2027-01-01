import asyncio
import contextlib
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Depends, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarHTTP

from .streaming import managed_stream, active
from . import agent, rag, security, documents, showcase, compare, observability
from .db import Base, DB, Chunk, Document, Library, Thread, Turn, TurnRun, User, engine
from .security import user_id

def seed():
    pwd = os.getenv("DEMO_PASSWORD", "")
    if not pwd:
        return
    if not 12 <= len(pwd) <= 128:
        raise RuntimeError("DEMO_PASSWORD length must be 12..128")
    with DB.begin() as db:
        if db.scalar(select(User.id).where(User.name=="demo")):
            return
        u = User(name="demo",password=security.hasher.hash(pwd))
        db.add(u); db.flush()
        lib = Library(owner=u.id,name="团队知识手册")
        db.add(lib); db.flush()
        db.add(Document(library=lib.id,name="新成员入职手册.md",raw=Path(__file__).with_name("sample.md").read_bytes()))

@asynccontextmanager
async def lifespan(_app):
    for logger in ("httpx","httpcore","pypdf","sqlalchemy.engine"):
        logging.getLogger(logger).setLevel(logging.CRITICAL)
    with engine.connect() as c:
        c.exec_driver_sql("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine)
    observability.initialize()
    rag.hybrid.initialize()
    with DB.begin() as db:
        db.execute(update(Document).where(Document.state=="processing").values(state="pending"))
        db.execute(update(Turn).where(Turn.state=="running").values(state="interrupted"))
    seed()
    documents.backfill()
    cleanup = asyncio.create_task(showcase.sweep())
    task = asyncio.create_task(rag.worker())
    try:
        yield
    finally:
        cleanup.cancel()
        task.cancel()
        await asyncio.gather(cleanup, return_exceptions=True)
        with contextlib.suppress(asyncio.CancelledError):
            await task
        engine.dispose()

app = FastAPI(version="1.5.0-dev",title="Folio · Knowledge API", lifespan=lifespan, docs_url="/api/docs",openapi_url="/api/openapi.json", redoc_url=None)
app.include_router(observability.router)
app.include_router(compare.router)
app.include_router(documents.router)
app.include_router(showcase.router)
origins = [s.strip() for s in os.getenv("CORS_ORIGINS","").split(",") if s.strip()]
if origins:
    app.add_middleware(CORSMiddleware,allow_origins=origins,allow_headers=["Authorization","Content-Type"],
                       allow_methods=["GET","POST","PATCH","DELETE"])

CODES = {400:"bad_request",401:"unauthorized",403:"forbidden",404:"not_found",405:"method_not_allowed",
         409:"conflict",413:"too_large",415:"unsupported_type",422:"invalid_input",429:"rate_limited",500:"internal_error"}
def problem(status, message, headers=None):
    return JSONResponse({"error":{"code":CODES.get(status,"request_error"),"message":message}},
                        status_code=status, headers=headers)

@app.exception_handler(StarHTTP)
async def http_error(_, exc):
    return problem(exc.status_code, exc.detail if isinstance(exc.detail,str) else "请求失败。", exc.headers)

@app.exception_handler(RequestValidationError)
async def invalid(_, exc):
    return problem(422, "输入无效，请检查名称、密码长度和必填字段。")

@app.middleware("http")
async def shield(req, call_next):
    try:
        return await call_next(req)
    except Exception:
        logging.getLogger("folio").error("request failed: internal_error")  # no payload, path, keys or exception text
        return problem(500, "服务暂不可用。")

class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_-]{3,40}$")
    password: str = Field(min_length=8,max_length=128)

class Named(BaseModel):
    name: str = Field(min_length=1,max_length=80)
    @field_validator("name")
    @classmethod
    def clean(cls,v):
        if not v.strip():
            raise ValueError("empty")
        return v.strip()

class Ask(BaseModel):
    retry_of: str | None = Field(default=None,max_length=32)
    question: str = Field(min_length=1,max_length=3000)
    use_tool: bool = False
    agent_mode: bool = False
    @field_validator("question")
    @classmethod
    def clean(cls,v):
        if not v.strip():
            raise ValueError("empty")
        return v.strip()

def library(db, lid, owner):
    row = db.get(Library,lid)
    if not row:
        raise HTTPException(404,"知识库不存在。")
    if row.owner != owner:
        raise HTTPException(403,"没有此知识库的访问权限。")
    return row

def thread(db, tid, owner):
    row = db.get(Thread,tid)
    if not row:
        raise HTTPException(404,"会话不存在。")
    library(db,row.library,owner)
    return row

def fields(row,*names):
    return {k:getattr(row,k) for k in names}

@app.get("/api/health")
def health():
    with engine.connect() as c:
        c.exec_driver_sql("SELECT vec_version()").scalar_one()
    return {"status":"ok"}

@app.get("/api/runtime")
def runtime(owner:str=Depends(user_id)):
    return {"provider":rag.PROVIDER,"model":rag.MODEL if rag.KEY or rag.PROVIDER=="ollama" else None,
            "embedding":rag.EMBED,"version":app.version, "k":rag.K,"floor":rag.MIN_SCORE}

@app.post("/api/auth/register",status_code=201)
def register(req:Request, form:Credentials):
    security.throttle(("register",req.client.host),10)
    name = form.username.lower()
    if name == "demo":
        raise HTTPException(409,"此名称已保留。")
    try:
        with DB.begin() as db:
            showcase.reserve("registrations",100,db)
            u = User(name=name,password=security.hasher.hash(form.password))
            db.add(u); db.flush()
            return {"token":security.issue(u.id),"username":name}
    except IntegrityError:
        raise HTTPException(409,"用户名已被使用。")

@app.post("/api/auth/login")
def login(req:Request,form:Credentials):
    security.throttle(("login",req.client.host),20)
    with DB() as db:
        u = db.scalar(select(User).where(User.name==form.username.lower()))
        valid = security.verify(u.password if u else security.dummy,form.password)
        if not valid or not u:
            raise HTTPException(401,"用户名或密码不正确。")
        return {"token":security.issue(u.id),"username":u.name}

@app.get("/api/libraries")
def libraries(owner:str=Depends(user_id)):
    with DB() as db:
        return [fields(x,"id","name","created") for x in db.scalars(select(Library).where(
            Library.owner==owner).order_by(Library.created,Library.id))]

@app.post("/api/libraries",status_code=201)
def create(form:Named,owner:str=Depends(user_id)):
    with DB.begin() as db:
        if showcase.guest(owner): raise HTTPException(403,"请注册后创建更多知识库。")
        showcase.reserve("library:"+owner,30,db)
        lib=Library(owner=owner,name=form.name)
        db.add(lib); db.flush()
        return fields(lib,"id","name","created")

@app.get("/api/libraries/{lid}")
def detail(lid:str,owner:str=Depends(user_id)):
    with DB() as db:
        return fields(library(db,lid,owner),"id","name","created")

@app.patch("/api/libraries/{lid}")
def rename(lid:str,form:Named,owner:str=Depends(user_id)):
    with DB.begin() as db:
        lib=library(db,lid,owner); lib.name=form.name
        return fields(lib,"id","name","created")

@app.delete("/api/libraries/{lid}",status_code=204)
def remove(lid:str,owner:str=Depends(user_id)):
    if showcase.guest(owner): raise HTTPException(403,"访客仅有一个临时库。")
    with DB.begin() as db:
        db.delete(library(db,lid,owner))

@app.get("/api/libraries/{lid}/threads")
def threads(lid:str,owner:str=Depends(user_id)):
    with DB() as db:
        library(db,lid,owner)
        return [fields(x,"id","title","created") for x in db.scalars(select(Thread)
                .where(Thread.library==lid).order_by(Thread.created.desc(),Thread.id.desc()))]

@app.post("/api/libraries/{lid}/threads",status_code=201)
def new_thread(lid:str,form:Named,owner:str=Depends(user_id)):
    with DB.begin() as db:
        library(db,lid,owner)
        showcase.reserve("threads:"+owner,100,db)
        t=Thread(library=lid,title=form.name); db.add(t); db.flush()
        return fields(t,"id","title","created")

@app.get("/api/threads/{tid}/turns")
def history(tid:str,owner:str=Depends(user_id)):
    with DB() as db:
        thread(db,tid,owner)
        rows = db.execute(select(Turn, TurnRun.steps).outerjoin(TurnRun, TurnRun.turn == Turn.id)
                          .where(Turn.thread == tid).order_by(Turn.created, Turn.id))
        return [dict(fields(x,"id","question","answer","refs","trace","mode","state","created"),
                     steps=steps or []) for x, steps in rows]

@app.post("/api/threads/{tid}/stream")
async def stream(tid:str,form:Ask,owner:str=Depends(user_id)):
    security.throttle(("chat",owner),20)
    with DB.begin() as db:
        t=thread(db,tid,owner)
        if db.scalar(select(Turn.id).where(Turn.thread==tid,Turn.state=="running")):
            raise HTTPException(409,"此会话已有回答正在生成。")
        conditions=[Turn.thread==tid,Turn.state=="complete"]
        if form.retry_of:
            prior=db.get(Turn,form.retry_of)
            if not prior or prior.thread!=tid or prior.question!=form.question: raise HTTPException(404,"原回答不存在。")
            conditions.append(Turn.created<prior.created)
            form.use_tool = form.use_tool or bool(prior.trace)
        recent=list(db.scalars(select(Turn).where(*conditions)
                               .order_by(Turn.created.desc(),Turn.id.desc()).limit(4)))
        history=[{"q":x.question,"a":x.answer[:1000]} for x in reversed(recent)]
        showcase.charge_turn(db,owner)
        turn=Turn(thread=tid,question=form.question); db.add(turn); db.flush()
        turn_id,lib=turn.id,t.library
    return StreamingResponse(managed_stream(turn_id,owner,lib,form.question,form.use_tool,history,agent_mode=form.agent_mode),
                             media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

@app.post("/api/turns/{turn_id}/stop")
async def stop_turn(turn_id:str,owner:str=Depends(user_id)):
    with DB() as db:
        row=db.get(Turn,turn_id)
        if not row: raise HTTPException(404,"回答不存在。")
        thread(db,row.thread,owner)
    if turn_id in active and active[turn_id][0]==owner:
        active[turn_id][1].cancel()
    return {"ok":True}

@app.get("/api/chunks/{cid}/source")
def source(cid:str,owner:str=Depends(user_id)):
    with DB() as db:
        ch=db.get(Chunk,cid)
        if not ch: raise HTTPException(404,"原文不可用。")
        doc=db.get(Document,ch.doc)
        library(db,doc.library,owner)
        chunks=db.scalars(select(Chunk).where(Chunk.doc==doc.id,Chunk.page==ch.page).order_by(Chunk.seq)).all()
        return {"name":doc.name,"page":ch.page,"doc_id":doc.id,"original_available":doc.raw is not None,
                "chunks":[fields(c,"id","seq","body") for c in chunks]}

@app.post("/api/libraries/{lid}/search")
async def retrieval_preview(lid:str,form:Ask,owner:str=Depends(user_id)):
    with DB() as db:
        library(db,lid,owner)
    security.throttle(("search",owner),60)
    return await rag.search(owner,lid,form.question)

@app.get("/api/documents/{did}/original")
def original(did:str,owner:str=Depends(user_id)):
    from fastapi.responses import Response
    from urllib.parse import quote
    with DB() as db:
        d=db.get(Document,did)
        if not d: raise HTTPException(404,"文档不存在。")
        library(db,d.library,owner)
        if d.raw is None: raise HTTPException(404,"此旧文档仅保留解析文本。")
        return Response(d.raw,media_type="application/octet-stream",headers={
            "Content-Disposition":"attachment; filename*=UTF-8''"+quote(d.name,safe=""),"X-Content-Type-Options":"nosniff"})
