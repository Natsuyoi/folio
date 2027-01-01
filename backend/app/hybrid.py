"""FTS5 and vector candidates are scoped before ranking. Index upgrades retain chunk IDs."""
import logging
import re
import time
from sqlalchemy import or_, select, text
from .db import DB, Chunk, Document

def terms(s):
    out=[]
    for t in re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]+",s.lower()):
        out.extend([t[i:i+2] for i in range(len(t)-1)] if len(t)>1 and ord(t[0])>127 else [t])
    return " ".join(out)

def initialize():
    with DB.begin() as db:
        db.execute(text("CREATE VIRTUAL TABLE IF NOT EXISTS folio_fts USING fts5(tokens)"))
        db.execute(text("CREATE TRIGGER IF NOT EXISTS folio_fts_delete AFTER DELETE ON chunks BEGIN DELETE FROM folio_fts WHERE rowid=old.rowid; END"))
        rows=db.execute(text("SELECT rowid,body FROM chunks WHERE rowid NOT IN (SELECT rowid FROM folio_fts)")).all()
        for rid,body in rows:
            db.execute(text("INSERT INTO folio_fts(rowid,tokens) VALUES(:r,:t)"),dict(r=rid,t=terms(body)))

def index_doc(db,did):
    for rid,body in db.execute(text("SELECT rowid,body FROM chunks WHERE doc=:d"),{"d":did}):
        db.execute(text("INSERT INTO folio_fts(rowid,tokens) VALUES(:r,:t)"),dict(r=rid,t=terms(body)))

# Process-local retry deadlines. Restarting resets them; workers do not share them.
_upgrade_failures = {}

async def upgrade_one(space,embed):
    columns=(Chunk.id,Chunk.created,Chunk.seq,Chunk.page,Chunk.body,Chunk.vector)
    with DB() as db:
        # SQLite's legacy transaction mode does not begin a transaction for SELECT.
        # Read the document and its complete chunk set from the same snapshot.
        db.execute(text("BEGIN"))
        now=time.monotonic()
        blocked=[did for (target,did), (_,until) in _upgrade_failures.items()
                 if target == space and until > now]
        stmt=select(Document).where(Document.state=="ready",
                      or_(Document.space!=space,Document.space.is_(None)))
        if blocked:
            stmt=stmt.where(Document.id.not_in(blocked))
        doc=db.scalar(stmt.order_by(Document.created,Document.id).limit(1))
        if not doc:return False
        did=doc.id
        snapshot=(doc.created,doc.space,doc.count)
        rows=db.execute(select(*columns).where(Chunk.doc==did).order_by(Chunk.id)).all()
    pairs=[]
    try:
        for i in range(0,len(rows),16):
            batch=rows[i:i+16]
            pairs.extend(zip((r.id for r in batch),await embed([r.body for r in batch]),strict=True))
    except Exception:
        key=(space,did)
        failures=min(_upgrade_failures.get(key,(0,0))[0]+1,7)
        _upgrade_failures[key]=(failures,time.monotonic()+min(300,5*2**(failures-1)))
        # No raw provider exception or document text in logs.
        logging.getLogger("folio").warning("embedding upgrade deferred")
        return True
    _upgrade_failures.pop((space,did),None)
    with DB.begin() as db:
        # Lock out writers before checking; the check and every update are atomic.
        db.execute(text("BEGIN IMMEDIATE"))
        doc=db.get(Document,did)
        if not doc or doc.state!="ready" or (doc.created,doc.space,doc.count)!=snapshot:
            return True
        current=db.execute(select(*columns).where(Chunk.doc==did).order_by(Chunk.id)).all()
        if current!=rows:
            return True
        for cid,v in pairs:
            db.execute(text("UPDATE chunks SET vector=:v WHERE id=:id AND doc=:d"),dict(v=v,id=cid,d=did))
        doc.space=space
    return True

_CODE = re.compile(r"(?<![a-z0-9_-])[a-z][a-z0-9]*-[0-9]+(?:-[a-z0-9]+)*(?![a-z0-9_-])", re.I | re.ASCII)


def identifiers(value):
    return set(_CODE.findall(value.lower()))


def ranked(owner,lib,query,vector,space,k,floor,mode="hybrid",*,strict=False,
           document_ids=None, page_min=None, page_max=None):
    cols="c.id,c.doc,d.name,c.seq,c.page,c.body"
    joins=" FROM chunks c JOIN documents d ON d.id=c.doc JOIN libraries l ON l.id=d.library "
    where=" WHERE l.owner=:o AND l.id=:l AND d.count>0 "
    args=dict(o=owner,l=lib,n=k*4,v=vector,space=space)
    if document_ids is not None:
        if not document_ids:
            return []
        placeholders = []
        for i, did in enumerate(document_ids):
            args[f"doc{i}"] = did
            placeholders.append(f":doc{i}")
        where += " AND c.doc IN (" + ",".join(placeholders) + ") "
    if page_min is not None:
        where += " AND c.page>=:page_min "
        args["page_min"] = page_min
    if page_max is not None:
        where += " AND c.page<=:page_max "
        args["page_max"] = page_max
    hits={}
    def merge(rows,channel):
        for rank,r in enumerate(rows,1):
            item=hits.setdefault(r.id,dict(id=r.id,doc_id=r.doc,source=r.name,chunk=r.seq,page=r.page,text=r.body,score=0.,rrf=0.,channels=[]))
            item["rrf"]+=1/(60+rank)
            item["channels"].append(channel)
            item[channel+"_rank"]=rank
            if channel=="bm25":item["bm25"]=r.lexical
            if channel=="vector":item["score"]=round(r.sim,4)
    with DB() as db:
        codes = identifiers(query) if strict else set()
        if codes:
            # Filter before either channel's LIMIT, not just on the fused top K.
            # Bind each code separately so the SQLite statement cache stays bounded.
            conn = db.connection().connection.driver_connection
            conn.create_function("folio_has_code", 2, lambda body, code: int(code in identifiers(body)))
            if len(codes) > 8:
                return []
            clauses = []
            for i, code in enumerate(sorted(codes)):
                args[f"code{i}"] = code
                clauses.append(f"folio_has_code(c.body,:code{i})")
            where += " AND (" + " OR ".join(clauses) + ") "
        if mode!="bm25" and vector is not None:
            sql="SELECT "+cols+",CASE WHEN d.space=:space AND length(c.vector)=length(:v) THEN 1-vec_distance_cosine(c.vector,:v) END AS sim"+joins+where+"AND sim>=:floor ORDER BY sim DESC,c.id LIMIT :n"
            merge(db.execute(text(sql),dict(args,floor=floor)),"vector")
        toks=list(dict.fromkeys(terms(query).split()))[:60]
        if mode!="vector" and toks:
            sql="SELECT "+cols+",bm25(folio_fts) AS lexical"+joins+"JOIN folio_fts ON folio_fts.rowid=c.rowid "+where+"AND folio_fts MATCH :expr ORDER BY lexical,c.id LIMIT :n"
            merge(db.execute(text(sql),dict(args,expr=" OR ".join('"'+t+'"' for t in toks))),"bm25")
    return sorted(hits.values(),key=lambda r:(-r["rrf"],-r["score"],r["id"]))[:k]
