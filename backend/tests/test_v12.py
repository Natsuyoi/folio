import time
import unittest
from unittest.mock import patch

import httpx
from sqlalchemy import text
from test_platform import app, TestClient, rag
from app.db import DB, Document, DocumentJob


class Management(unittest.TestCase):
    def test_maintenance_and_scope(self):
        with TestClient(app) as c:
            def account(name):
                r=c.post("/api/auth/register",json={"username":name,"password":"local-test-user"})
                return {"Authorization":"Bearer "+r.json()["token"]}
            a,b=account("books_a"),account("books_b")
            def new(headers):
                lib=c.post("/api/libraries",headers=headers,json={"name":"vault"}).json()
                return "/api/libraries/"+lib["id"]
            lib,other=new(a),new(b)
            def upload(base,headers,body,name="rules.txt"):
                return c.post(base+"/documents",headers=headers,files={"file":(name,body)})
            def wait(did,state="ready"):
                for _ in range(100):
                    rows=c.get(lib+"/documents",headers=a).json()
                    row=next(r for r in rows if r["id"]==did)
                    if row["state"]==state:return row
                    time.sleep(.06)
                self.fail(row)
            payload=b"orchid cabin station 9139"
            did=upload(lib,a,payload).json()["id"]
            path="/api/documents/"+did
            self.assertEqual(upload(lib,a,payload,"other.md").status_code,409)
            self.assertEqual(upload(other,b,payload).status_code,202)
            self.assertEqual(wait(did)["progress"],100)
            for verb,url in [("get","/preview"),("delete",""),("post","/actions/reparse"),("post","/actions/reembed"),("post","/actions/retry")]:
                self.assertEqual(c.request(verb,path+url,headers=b).status_code,403)
            self.assertEqual(c.post(lib+"/probe",headers=b,json={"question":"cabin"}).status_code,403)
            def probe(mode):
                return c.post(lib+"/probe",headers=a,json={"question":"orchid cabin","mode":mode,"floor":0,"k":1}).json()
            for mode,channels in [("hybrid",["vector","bm25"]),("bm25",["bm25"]),("vector",["vector"])]:
                result=probe(mode)
                self.assertEqual(result["results"][0]["channels"],channels)
                self.assertIn("9139",result["context"])
            ref=probe("hybrid")["results"][0]["id"]
            self.assertEqual(c.post(lib+"/probe",headers=a,json={"question":"x","k":50}).status_code,422)
            self.assertEqual(c.post(path+"/actions/retry",headers=a).status_code,409)
            with patch.object(rag,"vectors",side_effect=httpx.ConnectError("offline")):
                self.assertEqual(c.post(path+"/actions/reembed",headers=a).status_code,202)
                self.assertTrue(wait(did,"failed")["indexed"])
                self.assertEqual(probe("bm25")["results"][0]["id"],ref)
            for op in ["retry","reparse","reembed"]:
                r=c.post(path+"/actions/"+op,headers=a)
                self.assertEqual(r.status_code,202)
                self.assertEqual(wait(did)["count"],1)
                self.assertEqual(probe("hybrid")["results"][0]["id"],ref)
            with DB.begin() as db:
                doc=db.get(Document,did)
                doc.raw=None
                db.delete(db.get(DocumentJob,did))
            from app.documents import backfill
            backfill()
            self.assertFalse(wait(did)["original"])
            self.assertEqual(upload(lib,a,payload).status_code,409)
            self.assertEqual(c.post(path+"/actions/reparse",headers=a).status_code,409)
            for raw,status in [(b"wrong",409),(payload,202)]:
                r=c.post(path+"/actions/reparse",headers=a,files={"file":("rules.txt",raw)})
                self.assertEqual(r.status_code,status)
            self.assertTrue(wait(did)["original"])
            self.assertEqual(c.delete(path,headers=a).status_code,204)
            self.assertEqual(probe("hybrid")["results"],[])
            self.assertEqual(c.get("/api/chunks/"+ref+"/source",headers=a).status_code,404)
            self.assertEqual(c.get(path+"/original",headers=a).status_code,404)
            for base,headers in [(lib,a),(other,b)]:c.delete(base,headers=headers)
            with DB() as db:
                self.assertEqual(db.scalar(text("SELECT count(*) FROM folio_fts WHERE rowid NOT IN (SELECT rowid FROM chunks)")),0)
