"""Ephemeral, read-only sample data for the public demo, never the Compose entrypoint."""
import re
from fastapi.staticfiles import StaticFiles
from .main import app, problem

ALLOWED = re.compile(
    r"/api/(auth/guest|libraries/[a-f0-9]{32}/(threads|search|probe|compare)|"
    r"threads/[a-f0-9]{32}/stream|turns/[a-f0-9]{32}/stop)/?"
)


@app.middleware("http")
async def demo_only(request, call_next):
    path = request.url.path
    if request.method not in {"GET", "HEAD"}:
        if not (request.method == "POST" and ALLOWED.fullmatch(path)
                or request.method == "DELETE" and path == "/api/auth/guest"):
            return problem(403, "演示站仅开放临时会话与示例资料。")
        # An empty HTTP/2 DELETE can arrive without Content-Length.
        size = request.headers.get("content-length", "0" if request.method == "DELETE" else "")
        if not size.isdecimal() or len(size)>6 or int(size)>32768:
            return problem(413, "请使用小于 32 KiB 的请求。")
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


app.mount("/", StaticFiles(directory="static", html=True), name="website")
