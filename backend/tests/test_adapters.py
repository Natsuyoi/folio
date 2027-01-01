import asyncio, io, json, threading, unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
from test_platform import agent, rag

class Adapters(unittest.TestCase):
    def test_pdf_text_layer(self):
        w=PdfWriter();page=w.add_blank_page(300,300)
        font=DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),NameObject("/BaseFont"):NameObject("/Helvetica")})
        page[NameObject("/Resources")]=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):w._add_object(font)})})
        stream=DecodedStreamObject();stream.set_data(b"BT /F1 12 Tf 20 70 Td (Orchid Manual) Tj ET")
        page[NameObject("/Contents")]=w._add_object(stream)
        out=io.BytesIO();w.write(out)
        self.assertIn("Orchid Manual",rag.split("demo.pdf",out.getvalue())[0][1])
        self.assertEqual(len(rag.split("demo.txt",b"x"*1000)),2)

    def test_openai_wire_format(self):
        paths=[]
        class Provider(BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_POST(self):
                paths.append(self.path)
                body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(200); self.end_headers()
                if self.path.endswith("/embeddings"):
                    self.wfile.write(json.dumps({"data":[{"index":i,"embedding":[1.,0.]} for i,_ in enumerate(body["input"])]}).encode())
                elif body.get("tools"):
                    self.wfile.write(json.dumps({"choices":[{"message":{"tool_calls":[{"function":{"name":"finish","arguments":"{}"}}]}}],"usage":{"prompt_tokens":5,"completion_tokens":2,"total_tokens":7}}).encode())
                else:
                    self.wfile.write(b'data: {"choices":[{"delta":{"content":"April [1]"}}]}\n\ndata: {"choices":[],"usage":{"prompt_tokens":7,"completion_tokens":3,"total_tokens":10}}\n\ndata: [DONE]\n\n')
        s=ThreadingHTTPServer(("127.0.0.1",0),Provider);th=threading.Thread(target=s.serve_forever,daemon=True);th.start()
        try:
            async def run():
                self.assertEqual(len((await rag.vectors(["a"]))[0]),8)
                self.assertEqual("".join([x async for x in agent.model_tokens("q",[],None,[])]),"April [1]")
            with patch("app.showcase.reserve"),patch.object(rag,"KEY","protocol-fixture"),patch.object(rag,"BASE",f"http://127.0.0.1:{s.server_port}/v1"),patch.object(rag,"EMBED","test"),patch.object(agent.observability,"record") as record:
                asyncio.run(run())
                self.assertEqual(record.call_args.kwargs["data"]["usage"]["total_tokens"],10)
            from app import agent_runtime
            with patch.object(rag,"BASE",f"http://127.0.0.1:{s.server_port}/v1"), patch.object(rag,"KEY","protocol-fixture"), patch.object(agent_runtime.observability,"record") as record:
                self.assertEqual(asyncio.run(agent_runtime.model_action("q", [], [])), ("finish", {}))
                self.assertEqual(record.call_args.kwargs["data"]["usage"]["total_tokens"],7)
            self.assertEqual(paths,["/v1/embeddings","/v1/chat/completions","/v1/chat/completions"])
        finally:s.shutdown();s.server_close();th.join()
