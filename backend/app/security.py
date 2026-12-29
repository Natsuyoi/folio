import logging
import os
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from threading import Lock

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .db import DB, User

SECRET = os.environ.get("JWT_SECRET", "")
if len(SECRET.encode()) < 32:
    raise RuntimeError("JWT_SECRET must contain at least 32 bytes")
hasher = PasswordHasher(memory_cost=32768)
dummy = hasher.hash("dummy verification input")
bearer = HTTPBearer(auto_error=False)

def issue(user_id):
    return jwt.encode({"sub":user_id, "iss":"folio", "exp":datetime.now(timezone.utc)+timedelta(hours=8)},
                      SECRET, algorithm="HS256")

def verify(encoded, plain):
    try:
        return hasher.verify(encoded, plain)
    except VerificationError:
        return False

def user_id(token: HTTPAuthorizationCredentials | None = Depends(bearer)):
    try:
        claims = jwt.decode(token.credentials if token else "", SECRET, algorithms=["HS256"],
                            issuer="folio", options={"require":["exp","sub","iss"]})
        with DB() as db:
            if db.get(User,claims["sub"]):
                return claims["sub"]
    except jwt.InvalidTokenError:
        pass
    raise HTTPException(401,"请先登录，或重新登录以更新凭证。")

buckets = defaultdict(deque)
lock = Lock()
last_cleanup = 0.0
def throttle(key, limit, seconds=60):
    global last_cleanup
    now = time.monotonic()
    with lock:
        if now-last_cleanup >= 60:
            for k in list(buckets):
                if not buckets[k] or buckets[k][-1] <= now-60:
                    del buckets[k]
            last_cleanup = now
        q = buckets[key]
        while q and q[0] <= now-seconds:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(429,"请求过于频繁，请稍后再试。",headers={"Retry-After":str(seconds)})
        q.append(now)
