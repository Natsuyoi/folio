"""Run against the deployed Nginx origin. Only the new temporary library is deleted."""
import json, os, secrets, subprocess, time
from pathlib import Path
import httpx

root=Path(__file__).resolve().parents[1]
case=json.loads((root/"backend/tests/fixtures/rag_v11.json").read_text(encoding="utf8"))
with httpx.Client(base_url=os.getenv("FOLIO_ORIGIN","http://127.0.0.1:8080")+"/api",timeout=150,trust_env=False) as c:
    auth=c.post("/auth/login",json={"username":"demo","password":os.environ["DEMO_PASSWORD"]}).raise_for_status().json()
    c.headers["Authorization"]="Bearer "+auth["token"]
    name="v11-eval-"+secrets.token_hex(3)
    lib="/libraries/"+c.post("/libraries",json={"name":name}).raise_for_status().json()["id"]
    try:
        for fname,body in case["documents"].items():
            c.post(lib+"/documents",files={"file":(fname,body.encode())}).raise_for_status()
        for _ in range(150):
            docs=c.get(lib+"/documents").raise_for_status().json()
            if all(d["state"]=="ready" for d in docs):break
            assert not any(d["state"]=="failed" for d in docs)
            time.sleep(.5)
        else: raise RuntimeError("embedding timeout")
        ranked=[]
        def search(q):
            return c.post(lib+"/search",json={"question":q}).raise_for_status().json()
        for q,gold in case["questions"]:
            refs=search(q);rank=next((i for i,r in enumerate(refs,1) if r["source"]==gold),0)
            ranked.append(rank);print(q, gold, "rank",rank,flush=True)
        abstain=sum(not search(q) for q in case["unanswerable"])
        print(f"Hit@1={ranked.count(1)}/{len(ranked)} Hit@4={sum(bool(r) for r in ranked)}/{len(ranked)} MRR={sum(1/r for r in ranked if r)/len(ranked):.3f} abstain={abstain}/2")
        assert ranked.count(1)>=9 and sum(bool(r) for r in ranked)>=11 and abstain==2
        tid=c.post(lib+"/threads",json={"name":"V1.1 模型实测"}).raise_for_status().json()["id"]
        path="/threads/"+tid
        def ask(q):
            events=[]; arrivals=[]
            with c.stream("POST",path+"/stream",json={"question":q,"use_tool":True}) as r:
                r.raise_for_status()
                assert "nginx" in r.headers["server"] and r.headers["content-type"].startswith("text/event-stream")
                for line in r.iter_lines():
                    if line.startswith("event: "): event=line[7:]
                    if line.startswith("data: "):
                        events.append((event,json.loads(line[6:])))
                        if event=="delta": arrivals.append(time.monotonic())
            assert len(arrivals)>1 and events[-1][0]=="done"
            print("Nginx SSE delta count",len(arrivals),"span ms",round(1000*(arrivals[-1]-arrivals[0]),1))
            assert events[-1][1]["mode"]=="model",events[-1]
            assert any(e=="delta" for e,_ in events)
            return dict(events)
        a=ask("入职满一年有几天带薪假？");b=ask("那三年呢？")
        assert "三年" in b["retrieval"]["query"] and "带薪假" in b["retrieval"]["query"]
        hist=c.get(path+"/turns").raise_for_status().json();ref=hist[-1]["refs"][0]
        assert set(ref["channels"])=={"vector","bm25"} and hist[-1]["trace"]["result"]["ready"]==6
        src=c.get("/chunks/"+ref["id"]+"/source").raise_for_status().json()
        assert any(x["id"]==ref["id"] for x in src["chunks"])
        assert c.get("/documents/"+src["doc_id"]+"/original").content==case["documents"][src["name"]].encode()
        print("PASS real chat stream, semantic embeddings, rewrite, original bytes and history; answer:",hist[-1]["answer"][:240],flush=True)
        assert any(x in hist[0]["answer"] for x in ("五天","5天","5 天")),hist[0]["answer"]
        assert any(x in hist[1]["answer"] for x in ("十天","10天","10 天")),hist[1]["answer"]
        assert "五天" not in hist[1]["answer"] and "[1]" in hist[1]["answer"]
        subprocess.run(["node","scripts/v11_browser.mjs"],cwd=root,env=dict(os.environ,TEST_LIB=name),check=True)
        replay=c.get(path+"/turns").raise_for_status().json()
        assert [t["state"] for t in replay]==["complete","complete","interrupted","complete"]
        assert replay[-1]["mode"]=="model" and replay[-1]["question"]==hist[-1]["question"]
        print("PASS persisted cancellation and regenerated answer:",replay[-1]["answer"][:120])
    finally:
        c.delete(lib).raise_for_status()
