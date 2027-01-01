"""Isolated local visual/E2E server. No production data or provider keys are loaded."""
import os
from pathlib import Path
import secrets
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.update(DATA_DIR=str(ROOT / ".run" / "v15-smoke-data"), JWT_SECRET=secrets.token_urlsafe(48),
                  OPENAI_API_KEY="", MODEL_PROVIDER="openai", EMBEDDING_MODEL="local-hash-v1",
                  DEMO_PASSWORD="", AGENT_PLANNER="false")
from fastapi.staticfiles import StaticFiles
from app.main import app
import uvicorn

app.mount("/", StaticFiles(directory=str(ROOT / "frontend" / "out"), html=True), name="local-ui")
if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=18315, log_level="warning")
