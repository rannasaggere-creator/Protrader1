"""
Minimal single-user authentication.

This is a website meant for exactly one person (you) — so there's no user database,
just a username/password checked against environment variables, and a signed,
expiring session cookie. Good enough to keep random internet visitors out once this
is deployed publicly; not a substitute for proper multi-user auth if you ever add
other people.

Set these as environment variables wherever you deploy:
  APP_USERNAME=yourname
  APP_PASSWORD=a-strong-password
  SESSION_SECRET=a-long-random-string   (generate once, keep it secret)
"""
from __future__ import annotations
import os
import time
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from fastapi import Request, HTTPException

APP_USERNAME = os.getenv("APP_USERNAME", "admin")
APP_PASSWORD = os.getenv("APP_PASSWORD", "")  # must be set in deployment — empty = login disabled, dev only
SESSION_SECRET = os.getenv("SESSION_SECRET", "dev-secret-change-me")
SESSION_MAX_AGE = 60 * 60 * 12  # 12 hours

_serializer = URLSafeTimedSerializer(SESSION_SECRET)
COOKIE_NAME = "protrader_session"


def check_credentials(username: str, password: str) -> bool:
    if not APP_PASSWORD:
        # Local dev fallback: if no password is set at all, don't lock the owner out.
        return True
    return username == APP_USERNAME and password == APP_PASSWORD


def create_session_token(username: str) -> str:
    return _serializer.dumps({"user": username, "ts": time.time()})


def verify_session_token(token: str) -> bool:
    try:
        _serializer.loads(token, max_age=SESSION_MAX_AGE)
        return True
    except (BadSignature, SignatureExpired):
        return False


def require_login(request: Request):
    """FastAPI dependency — raises 401 if there's no valid session cookie."""
    token = request.cookies.get(COOKIE_NAME)
    if not token or not verify_session_token(token):
        raise HTTPException(status_code=401, detail="Not logged in")
