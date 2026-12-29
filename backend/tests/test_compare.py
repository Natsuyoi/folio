import json
import unittest
from unittest.mock import patch

from test_platform import TestClient, app, rag
from app import compare


class CompareTests(unittest.TestCase):
    def test_scoped_report(self):
        with TestClient(app) as client:
            def guest():
                token=client.post("/api/auth/guest").json()["token"]
                headers={"Authorization":"Bearer "+token}
                library=client.get("/api/libraries",headers=headers).json()[0]["id"]
                path="/api/libraries/"+library
                docs=client.get(path+"/documents",headers=headers).json()
                return headers,path,[x["id"] for x in docs if "采购方案" in x["name"]]
            a,path,docs=guest()
            b,other,foreign=guest()
            def post(ids,fields,assist=False,headers=a):
                return client.post(path+"/compare",headers=headers,json={
                    "documents":ids, "fields":fields,"assist":assist})
            def report(response):
                self.assertEqual(response.status_code,200)
                self.assertIn("event: step",response.text)
                return json.loads(response.text.split("event: done\ndata: ")[1])["rows"]
            fields=["交付周期","质保期","违约责任"]
            self.assertEqual(post(docs,fields,headers=b).status_code,403)
            self.assertEqual(post([docs[0],foreign[0]],fields).status_code,404)
            self.assertEqual(post(docs[:1]*2,fields).status_code,422)
            self.assertEqual(post(docs,["  "]).status_code,422)
            rows=report(post(docs,fields))
            self.assertEqual([r["status"] for r in rows],["不同","相同","不同"])
            self.assertEqual(rows[2]["cells"].count(None),1)
            for cell in rows[0]["cells"]:
                source=client.get("/api/chunks/"+cell["id"]+"/source",headers=a).json()
                self.assertIn(cell["quote"],source["chunks"][0]["body"])
            with patch.object(rag,"KEY","fixture"):
                with patch.object(compare,"select_indices",return_value=[0,100,False]):
                    cells=report(post(docs,["付款安排"],True))[0]["cells"]
                    self.assertEqual(cells[0]["method"],"模型选句")
                    self.assertIsNone(cells[1])
                    self.assertIsNone(cells[2])
                with patch.object(compare,"select_indices",side_effect=TimeoutError):
                    res=post(docs,["质保期","付款安排"],True)
                    self.assertIn("辅助选句失败",res.text)
                    self.assertEqual(report(res)[0]["status"],"相同")
            for h in (a,b):
                client.delete("/api/auth/guest",headers=h)
