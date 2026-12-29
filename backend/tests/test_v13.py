import os
import unittest
from unittest.mock import patch
from test_platform import app, TestClient, rag
from app import planner


class Showcase(unittest.TestCase):
    def test_isolated_guests_and_budget(self):
        with TestClient(app) as c, patch.dict(os.environ,GUEST_DAILY_LIMIT="1"):
            def enter():
                a=c.post("/api/auth/guest").json()
                return {"Authorization":"Bearer "+a["token"]}
            a,b=enter(),enter()
            lib="/api/libraries/"+c.get("/api/libraries",headers=a).json()[0]["id"]
            self.assertEqual(c.get(lib,headers=b).status_code,403)
            self.assertEqual(len(c.get(lib+"/documents",headers=a).json()),9)
            self.assertEqual(c.post("/api/libraries",headers=b,json={"name":"no"}).status_code,403)
            t=c.post(lib+"/threads",headers=a,json={"name":"guest"}).json()
            path="/api/threads/"+t["id"]+"/stream"
            data={"question":"列出当前知识库有哪些文件"}
            body = c.post(path,json=data,headers=a).text
            self.assertIn("list_documents",body)
            turns = path.removesuffix("stream")+"turns"
            steps = c.get(turns,headers=a).json()[-1]["steps"]
            self.assertEqual([s["stage"] for s in steps], ["规划","检索","工具","回答"])
            self.assertTrue(all(s["ms"] >= 0 for s in steps))
            self.assertEqual(body.count("event: step"),len(steps))
            self.assertEqual(c.get(turns,headers=b).status_code,403)
            self.assertEqual(c.post(path,json=data,headers=a).status_code,429)
            self.assertEqual(c.post(path,json=data,headers=b).status_code,403)
            for hdr in (a,b):
                self.assertEqual(c.delete("/api/auth/guest",headers=hdr).status_code,204)
                self.assertEqual(c.get("/api/libraries",headers=hdr).status_code,401)

    def test_validate(self):
        def call(name,args):
            return planner.validate({"function":{"name":name,"arguments":args}})
        self.assertEqual(call("search_knowledge",'{"query":"Folio"}')[1]["query"],"Folio")
        for name,args in [("unknown","{}"),("library_stats",'{"owner":"someone"}'),("search_knowledge",'{"query":""}')]:
            with self.assertRaises(ValueError):
                call(name,args)

    def test_rerank(self):
        rows=[dict(text=t,rrf=.015,score=.71) for t in ("unrelated","release notes","Release notes")]
        results=rag.rerank("release",rows,4)
        self.assertEqual(len(results),2)
        self.assertEqual(results[0]["text"],"release notes")
