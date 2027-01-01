"""Anonymous workspaces and atomic, persistent UTC request budgets."""
import asyncio
from datetime import datetime, timedelta, timezone
import os
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, select, text
from . import security, hybrid
from .db import Base, DB, User, Library, Document, DocumentJob, Chunk, uid, Mapped, mapped_column

router = APIRouter(prefix="/api")
SAMPLES = {
    "青岚 · 采购方案.md": "付款条件：验收后 30 天内付清。交付周期：签约后 14 天。质保期：12 个月。违约责任：每日按合同额 0.1% 计收。",
    "云岸 · 采购方案.md": "付款条件：预付 30%，验收后付余款。交付周期：签约后 10 天。质保期：12 个月。违约责任：每日按合同额 0.2% 计收。",
    "远舟 · 采购方案.md": "付款条件：验收后 30 天内付清。交付周期：签约后 21 天。质保期：12 个月。",
    "身份认证 · 故障手册.md": "SYNC-401：刷新令牌失效。解决办法是退出账号，重新授权。",
    "团队共享 · 故障手册.md": "SYNC-403 同步失败怎么办？检查团队共享权限，管理员需重新授权目录。",
    "Folio 技术手册.md": "Folio 如何检索文档？系统将问题向量与当前知识库分块比较，按余弦相似度召回；同时用 BM25 检索关键词。RRF 融合两路排名，再由 Agent 根据片段生成附带编号的回答。点击引用可核对原文。",
    "AI 入门 · RAG.md": "RAG 是检索增强生成。先查找与问题相关的外部资料，再将证据和问题一起交给语言模型。更新资料无需重新训练模型。相比微调，RAG 更适合经常变化的事实查询。",
    "工程笔记 · 索引.md": "数据库索引为什么常用 B+ 树？内部节点仅存键和子节点指针，每页能容纳更多键，降低树高。叶子节点通过链表相连，适合范围扫描。",
    "员工手册 · 示例.md": "员工满一年享有五天带薪年假，满三年享有十天带薪年假。年假申请需提前三个工作日提交。设备领取时间为工作日上午九点至十一点。"
}


class Budget(Base):
    __tablename__ = "daily_budget"
    key: Mapped[str] = mapped_column(primary_key=True)
    used: Mapped[int]


def reserve(bucket, limit, db=None):
    if db is None:
        with DB.begin() as conn:
            return reserve(bucket, limit, conn)
    key = datetime.now(timezone.utc).date().isoformat() + ":" + bucket
    if limit <= 0 or not db.execute(text(
        "INSERT INTO daily_budget(key,used) VALUES (:key,1) "
        "ON CONFLICT(key) DO UPDATE SET used=used+1 WHERE used<:cap"
    ), dict(key=key, cap=limit)).rowcount:
        raise HTTPException(429, "今日体验额度已用完，请明天再试。")


def guest(owner):
    return owner.startswith("g-")


def charge_turn(db, owner):
    reserve("all-turns", int(os.getenv("GLOBAL_DAILY_REQUEST_LIMIT","200")), db)
    limit = os.getenv("GUEST_DAILY_LIMIT","10") if guest(owner) else os.getenv("USER_DAILY_LIMIT","30")
    reserve(owner, int(limit), db)


async def sweep():
    while True:
        now = datetime.now(timezone.utc)
        with DB.begin() as db:
            from .observability import RunEvent
            expired = select(User.id).where(User.id.like("g-%"), User.created < (now-timedelta(hours=8)).isoformat())
            db.execute(delete(RunEvent).where(RunEvent.owner.in_(expired)))
            db.execute(delete(User).where(User.id.in_(expired)))
            db.execute(delete(Budget).where(Budget.key < now.date().isoformat()))
        await asyncio.sleep(900)


@router.post("/auth/guest", status_code=201)
def enter(req:Request):
    if os.getenv("GUEST_ENABLED","true").lower() != "true":
        raise HTTPException(403, "游客入口已关闭，请登录。")
    security.throttle(("guest", req.client.host), 15)
    owner = "g-" + uid()[:30]
    with DB.begin() as db:
        reserve("guests", 200, db)
        db.add(User(id=owner, name="guest:"+owner, password=security.dummy))
        db.flush()
        lib = Library(owner=owner, name="探索 Folio")
        db.add(lib)
        db.flush()
        for name, body in SAMPLES.items():
            raw = body.encode()
            d = Document(library=lib.id, name=name, raw=raw, state="ready", count=1, space="fts-only")
            db.add(d)
            db.flush()
            from .documents import digest, fingerprint
            db.add(DocumentJob(doc=d.id, digest=digest(raw), text_digest=fingerprint([(1,body)]), size=len(raw), progress=100))
            db.add(Chunk(doc=d.id, seq=1, page=1, body=body, vector=b""))
            db.flush()
            hybrid.index_doc(db,d.id)
    return {"token":security.issue(owner), "username":"访客", "guest":True}


@router.delete("/auth/guest", status_code=204)
def leave(owner:str=Depends(security.user_id)):
    if not guest(owner):
        raise HTTPException(403, "仅允许清理当前游客空间。")
    from .observability import RunEvent
    with DB.begin() as db:
        db.execute(delete(RunEvent).where(RunEvent.owner==owner))
        db.execute(delete(User).where(User.id==owner))
