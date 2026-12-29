import os, sys, secrets, tempfile, time, unittest, asyncio
from pathlib import Path
from unittest.mock import patch
tmp=tempfile.TemporaryDirectory()
os.environ.update(NO_PROXY="127.0.0.1,localhost", DATA_DIR=tmp.name, JWT_SECRET=secrets.token_urlsafe(40), DEMO_PASSWORD="", OPENAI_API_KEY="", EMBEDDING_MODEL="local-hash-v1", MIN_SCORE="0.17")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app.main import app
from app import rag, agent
from app.db import engine

import atexit

# Shared by test_adapters and test_v12; do not remove their database mid-suite.
@atexit.register
def cleanup_database():
    engine.dispose()
    tmp.cleanup()

class Platform(unittest.TestCase):
    def test_rewrite(self):
        h=[{"q":"入职满一年有几天假？","a":"五天"}]
        self.assertEqual(agent.rewrite("那三年呢？",h),"入职满三年有几天假？")
        self.assertEqual(agent.rewrite("报销截止日期是什么？",h),"报销截止日期是什么？")
        self.assertEqual(agent.focus_evidence("满三年有几天假？",[{"text":"满十三年有二十天，满三年有十天。"}]),"满三年有十天")

    def test_end_to_end(self):
        with TestClient(app) as c:
            def ok(r,code=200):
                self.assertEqual(r.status_code,code,r.text[:240])
                return r.json() if r.content else None
            def fail(r,code):
                self.assertEqual(r.status_code,code)
                self.assertTrue(r.json()["error"]["code"])
            def signup(name):
                return {"Authorization":"Bearer "+ok(c.post("/api/auth/register",json=dict(username=name,password="test-password")),201)["token"]}
            fail(c.get("/api/libraries"),401)
            a,b=signup("alice"),signup("bobby")
            ok(c.post("/api/auth/login",json=dict(username="alice",password="test-password")))
            p="/api/libraries/"+ok(c.post("/api/libraries",json={"name":"manual"},headers=a),201)["id"]
            ok(c.patch(p,json={"name":"renamed"},headers=a))
            self.assertEqual(ok(c.get("/api/libraries",headers=b)),[])
            fail(c.get(p,headers=b),403); fail(c.get("/api/libraries/missing",headers=a),404)
            for name,body in [("a.md",b"orchids bloom in April"),("b.txt",b"equipment desk on floor three"),("bad.pdf",b"not a pdf")]:
                self.assertEqual(ok(c.post(p+"/documents",headers=a,files={"file":(name,body)}),202)["state"],"pending")
            for _ in range(80):
                docs=ok(c.get(p+"/documents",headers=a))
                if all(d["state"] in ("ready","failed") for d in docs):break
                time.sleep(.1)
            self.assertEqual(sorted(d["state"] for d in docs),["failed","ready","ready"])
            path="/api/threads/"+ok(c.post(p+"/threads",headers=a,json={"name":"First"}),201)["id"]
            fail(c.get(path+"/turns",headers=b),403)
            fail(c.post(path+"/stream",headers=b,json={"question":"hello"}),403)
            def ask(q,tool=False):
                r=c.post(path+"/stream",headers=a,json={"question":q,"use_tool":tool})
                self.assertIn("event: done",r.text)
                return ok(c.get(path+"/turns",headers=a))[-1],r.text
            t,events=ask("orchids bloom",True)
            self.assertIn("[1]",t["answer"]);self.assertEqual(t["refs"][0]["source"],"a.md")
            src="/api/chunks/"+t["refs"][0]["id"]+"/source"
            original="/api/documents/"+ok(c.get(src,headers=a))["doc_id"]+"/original"
            self.assertEqual(c.get(original,headers=a).content,b"orchids bloom in April")
            fail(c.get(src,headers=b),403)
            fail(c.get(original,headers=b),403)
            fail(c.post(p+"/search",headers=b,json={"question":"orchids"}),403)
            fail(c.post("/api/turns/"+t["id"]+"/stop",headers=b),403)
            with patch.object(rag,"vectors",side_effect=RuntimeError):
                matches=ok(c.post(p+"/search",headers=a,json={"question":"orchids"}))
                self.assertEqual(matches[0]["channels"],["bm25"])
            fail(c.post(path+"/stream",headers=a,json={"question":"not the same","retry_of":t["id"]}),404)
            self.assertEqual(t["trace"]["result"]["documents"],3)
            self.assertLess(events.index("tool_start"),events.index("tool_end"))
            self.assertEqual(ask("zzzzzz")[0]["mode"],"low_score")
            with patch.object(agent,"TOOL_TIMEOUT",0.01),patch.object(agent,"query_stats",side_effect=lambda *_:time.sleep(.05)):
                self.assertEqual(ask("count")[0]["trace"]["error"],"timeout")
            with patch.object(agent,"query_stats",side_effect=RuntimeError):
                self.assertEqual(ask("count")[0]["trace"]["error"],"query_failed")
            with patch.object(rag,"KEY","mock"),patch.object(rag,"BASE","http://127.0.0.1:1/v1"):
                self.assertEqual(ask("orchids")[0]["mode"],"fallback")
            with patch("app.main.engine.connect",side_effect=RuntimeError):
                fail(c.get("/api/health"),500)
            for _ in range(21):r=c.post("/api/auth/login",json=dict(username="alice",password="bad-password"))
            fail(r,429)
        with TestClient(app) as c:
            self.assertEqual(ok(c.get(path+"/turns",headers=a))[0]["trace"]["result"]["ready"],2)
            ok(c.delete(p,headers=a),204);fail(c.get(path+"/turns",headers=a),404)
