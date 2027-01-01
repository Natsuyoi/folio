"""Network SSE timing for a local server configured with Ollama; uses a temporary guest."""
import json
import os
from pathlib import Path
import time
import httpx

origin = os.getenv("FOLIO_ORIGIN", "http://127.0.0.1:18316")
results = {"origin": origin, "transport": "real HTTP SSE", "provider": "local Ollama"}
with httpx.Client(base_url=origin + "/api", timeout=180, trust_env=False) as client:
    auth = client.post("/auth/guest", json={}).raise_for_status().json()
    client.headers["Authorization"] = "Bearer " + auth["token"]
    try:
        lid = client.get("/libraries").raise_for_status().json()[0]["id"]
        thread = client.post(f"/libraries/{lid}/threads", json={"name": "local SSE timing"}).raise_for_status().json()["id"]
        started = time.perf_counter()
        first_delta = None
        event = ""
        events = []
        with client.stream("POST", f"/threads/{thread}/stream", json={"question":"员工满三年享有多少天带薪年假？", "agent_mode":True}) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    data = json.loads(line[5:].strip())
                    if event == "delta" and first_delta is None and data.get("text"):
                        first_delta = time.perf_counter()
                    events.append((event, data))
        completed = time.perf_counter()
        done = next((d for e,d in reversed(events) if e == "done"), {})
        history = client.get(f"/threads/{thread}/turns").raise_for_status().json()[-1]
        results.update(mode=done.get("mode"), first_delta_ms=round((first_delta-started)*1000,2) if first_delta else None,
                       total_ms=round((completed-started)*1000,2),
                       answer=history["answer"], refs=len(history["refs"]),
                       tool_names=[d.get("tool_name") for e,d in events if e=="tool_end"],
                       note="Single cold/warm local sample, not a percentile or answer-quality benchmark.")
        assert done.get("mode") == "model", results
        assert first_delta is not None and history["refs"], results
        path = Path("verification/v15/ollama-network.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
        print(json.dumps(results, ensure_ascii=False, indent=2))
    finally:
        client.delete("/auth/guest")
