"""Real local Ollama integration against an isolated test DB, never production.

Run from the repository root with .venv/Scripts/python.exe. Model output is
saved under ignored verification/v15, not represented as factual correctness.
"""
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
with tempfile.TemporaryDirectory(prefix="folio-v15-ollama-") as temp:
    os.environ.update(DATA_DIR=temp, JWT_SECRET=secrets.token_urlsafe(48), DEMO_PASSWORD="",
                      MODEL_PROVIDER="ollama", OLLAMA_BASE_URL="http://127.0.0.1:11434",
                      OPENAI_CHAT_MODEL="folio-qwen:latest", EMBEDDING_MODEL="bge-m3:latest",
                      AGENT_PLANNER="true", TOOL_TIMEOUT_SECONDS="20")
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import engine
    from app import rag
    from app.db import DB, Document
    from sqlalchemy import select

    def parse_sse(raw):
        events = []
        for block in raw.split("\n\n"):
            name, data = None, None
            for line in block.splitlines():
                if line.startswith("event:"):
                    name = line[6:].strip()
                elif line.startswith("data:"):
                    data = json.loads(line[5:].strip())
            if name and data is not None:
                events.append((name, data))
        return events

    report = {"provider": "Ollama local", "chat_model": rag.MODEL, "embedding_model": rag.EMBED,
              "model_claim": "transport and behavior only; no semantic correctness claim", "checks": {}}
    with TestClient(app) as client:
        auth = client.post("/api/auth/guest").json()
        headers = {"Authorization": "Bearer " + auth["token"]}
        lid = client.get("/api/libraries", headers=headers).json()[0]["id"]
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            with DB() as db:
                ready = sum(d.space == rag.SPACE for d in db.scalars(select(Document).where(Document.library == lid)))
            if ready == 9:
                break
            time.sleep(.5)
        report["checks"]["embedded_documents"] = ready
        if ready != 9:
            raise RuntimeError(f"Embedding upgrade incomplete: {ready}/9")
        thread = client.post(f"/api/libraries/{lid}/threads", json={"name": "local Ollama smoke"}, headers=headers).json()["id"]
        started = time.perf_counter()
        chunks = []
        with client.stream("POST", f"/api/threads/{thread}/stream", headers=headers,
                           json={"question": "员工满三年享有多少天带薪年假？", "agent_mode": True}) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                chunks.append(line)
        events = parse_sse("\n".join(chunks) + "\n\n")
        done = next((d for e, d in reversed(events) if e == "done"), {})
        history = client.get(f"/api/threads/{thread}/turns", headers=headers).json()[-1]
        trace = client.get(f"/api/monitoring/traces/{history['id']}", headers=headers).json()
        report["checks"].update(mode=done.get("mode"), state=history["state"], answer=history["answer"],
             citations=len(history["refs"]), tool_names=[d.get("tool_name") for e,d in events if e == "tool_end"],
             planner_fallback=any(d.get("code") == "planner_fallback" for e,d in events if e == "notice"),
             model_events=[{"status":e["status"],"duration_ms":e["duration_ms"]} for e in trace["events"] if e["kind"] == "model"],
             stream_wall_ms=round((time.perf_counter()-started)*1000, 2),
             # Starlette TestClient buffers the response; its first yielded line is
             # not a valid network first-token latency measurement.
             ttft_ms=None, ttft_note="not measured: TestClient buffers SSE")
        assert done.get("mode") == "model", report
        assert history["state"] == "complete" and history["refs"] and report["checks"]["model_events"], report
        client.delete("/api/auth/guest", headers=headers)
    engine.dispose()
    out = root / "verification" / "v15" / "ollama-smoke.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
