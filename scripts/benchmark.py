"""Offline retrieval ablation; uses a temporary SQLite database, never production."""
import json
import os
from pathlib import Path
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
tmp = tempfile.TemporaryDirectory()
os.environ.update(DATA_DIR=tmp.name, EMBEDDING_MODEL="local-hash-v1", MIN_SCORE="0.17")
from app import hybrid, rag
from app.db import Base, DB, User, Library, Document, Chunk, engine


def seed(docs):
    Base.metadata.create_all(engine)
    hybrid.initialize()
    with DB.begin() as db:
        db.add(User(id="u", name="bench", password="disabled"))
        db.flush()
        db.add(Library(id="l", name="bench", owner="u"))
        db.flush()
        for name, body in docs.items():
            db.add(Document(id=name, library="l", name=name, count=1, state="ready", space=rag.SPACE))
            db.flush()
            db.add(Chunk(id=name, doc=name, page=1, seq=1, body=body, vector=rag.local_vector(body)))
            db.flush()
            hybrid.index_doc(db, name)


def run():
    docs, cases = {}, []
    for group in ("rag_v11", "contrast"):
        data=json.loads((root/f"backend/tests/fixtures/{group}.json").read_text(encoding="utf8"))
        assert not docs.keys() & data["documents"].keys()
        docs.update(data["documents"])
        cases.extend((group,q,gold) for q,gold in data["questions"])
        cases.extend((group,q,None) for q in data["unanswerable"])
    seed(docs)
    results=[]
    for group, q, gold in cases:
        assert gold is None or gold in docs
        v=rag.local_vector(q)
        def fetch(mode, limit):
            return hybrid.ranked("u","l",q,v,rag.SPACE,limit,.17,mode)
        pool=fetch("hybrid",12)
        methods={"bm25":fetch("bm25",4), "hash":fetch("vector",4), "rrf":pool[:4],
                 "v1.3":rag.rerank(q,pool,4),
                 "guard":rag.retrieve("u","l",q,v,4,.17)[0]}
        results.append(dict(group=group,query=q,gold=gold,
                            top4={m:[h["source"] for h in hits] for m,hits in methods.items()}))
    for m in methods:
        ranks, rejected=[],[]
        for row in results:
            gold, hits = row["gold"], row["top4"][m]
            if gold is None:
                rejected.append(not hits)
            else:
                ranks.append(hits.index(gold)+1 if gold in hits else 0)
        print(f"{m}: Hit@1 {ranks.count(1)}/{len(ranks)} Hit@4 {sum(bool(r) for r in ranks)}/{len(ranks)} "
              f"MRR@4 {sum(1/r for r in ranks if r)/len(ranks):.3f} empty {sum(rejected)}/{len(rejected)}")
    if len(sys.argv)>1:
        Path(sys.argv[1]).write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    for row in results:
        baseline, guarded = row["top4"]["v1.3"], row["top4"]["guard"]
        if not hybrid.identifiers(row["query"]):
            assert baseline == guarded, row
        elif row["gold"]:
            assert guarded[:1] == [row["gold"]], row
        else:
            assert not guarded, row


if __name__=="__main__":
    try:
        run()
    finally:
        engine.dispose()
        tmp.cleanup()
