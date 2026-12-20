import time
import asyncio
import json
import math
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import urlopen
from urllib.error import URLError
from typing import Literal
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel, EmailStr, Field
from ..db import q, x, getc, j, log
from ..security import hash_password, verify_password, create_token
from ..deps import current_user
from ..config import settings
from ..services.bots import bot_dir, dir_size, limits

router = APIRouter(prefix="/api/auth")
fails: dict[str, list[float]] = {}

class Reg(BaseModel):
    email: EmailStr
    username: str = Field(pattern=r"^[A-Za-z0-9_]{3,32}$")
    password: str = Field(min_length=8, max_length=128)

class Login(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)

class Pw(BaseModel):
    old: str = Field(max_length=128)
    new: str = Field(min_length=8, max_length=128)

class GoogleCredential(BaseModel):
    credential: str = Field(min_length=1, max_length=8192)

@router.get("/google/config")
async def google_config():
    configured = await getc("google_oauth", {})
    if configured and not configured.get("enabled", True): return {"client_id": ""}
    return {"client_id": configured.get("client_id") or settings.GOOGLE_CLIENT_ID or ""}

@router.post("/google")
async def google_login(b: GoogleCredential):
    configured = await getc("google_oauth", {})
    if configured and not configured.get("enabled", True): raise HTTPException(503, "Google sign-in is disabled")
    client_id = configured.get("client_id") or settings.GOOGLE_CLIENT_ID or ""
    if not client_id:
        raise HTTPException(503, "Google sign-in is not configured")
    def verify():
        try:
            with urlopen("https://oauth2.googleapis.com/tokeninfo?" + urlencode({"id_token": b.credential}), timeout=8) as r:
                return json.loads(r.read().decode())
        except (URLError, TimeoutError, Exception):
            return None
    payload = await asyncio.to_thread(verify)
    if not payload or payload.get("aud") != client_id or payload.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise HTTPException(401, "Google token could not be verified")
    email = (payload.get("email") or "").lower()
    if not email or payload.get("email_verified") not in (True, "true"): raise HTTPException(401, "Verified Google email required")
    rows = await q("SELECT id,password_hash,role,is_active FROM users WHERE email=:e", e=email)
    if rows:
        u = rows[0]
        if not u["is_active"]: raise HTTPException(403, "Account suspended")
        uid, role = u["id"], u["role"]
        if verify_password("GoogleOAuth1!", u["password_hash"]):
            await x("UPDATE users SET password_hash=:p WHERE id=:i",
                    p=hash_password(secrets.token_urlsafe(48)), i=uid)
    else:
        base = "".join(ch for ch in (payload.get("name") or email.split("@")[0]) if ch.isalnum() or ch == "_")[:32]
        username = base or "google_user"
        suffix = 1
        while await q("SELECT id FROM users WHERE username=:u", u=username):
            username = f"{base[:28]}{suffix}"; suffix += 1
        uid = await make_user(email, username, secrets.token_urlsafe(48), "user")
        role = "user"
    return {"token": create_token(uid, role), "role": role}

async def make_user(email, username, password, role="user", plan_id=None):
    if await q("SELECT id FROM users WHERE email=:e OR username=:u", e=email.lower(), u=username):
        raise HTTPException(409, "Email or username already taken")
    if plan_id is None:
        p = await q("SELECT id FROM plans WHERE is_active=1 ORDER BY price_monthly, sort_order LIMIT 1")
        plan_id = p[0]["id"] if p else None
    started_at = expires_at = None
    if plan_id is not None:
        p = await q("SELECT id FROM plans WHERE id=:i", i=plan_id)
        if p:
            started = datetime.now(timezone.utc)
            started_at = started.isoformat()
            expires_at = (started + timedelta(days=30)).isoformat()
    return await x(
        "INSERT INTO users(email,username,password_hash,role,email_verified,plan_id,billing_started_at,billing_expires_at) "
        "VALUES(:e,:u,:p,:r,1,:pl,:bs,:be)",
        e=email.lower(), u=username, p=hash_password(password), r=role, pl=plan_id,
        bs=started_at, be=expires_at,
    )

@router.post("/register")
async def register(b: Reg, req: Request):
    if not (await getc("settings", {})).get("registration_enabled", True):
        raise HTTPException(403, "Registration is disabled. Contact the administrator.")
    uid = await make_user(b.email, b.username, b.password)
    await log("register", uid, b.username, req.client.host)
    return {"token": create_token(uid, "user")}

@router.post("/login")
async def login(b: Login, req: Request):
    ip = req.client.host if req.client else "?"
    now = time.time()
    fails[ip] = [t for t in fails.get(ip, []) if now - t < 900]
    if len(fails[ip]) >= 10: raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
    r = await q("SELECT id,password_hash,role,is_active FROM users WHERE email=:e", e=b.email.lower())
    valid_password = bool(r and verify_password(b.password, r[0]["password_hash"]))
    if valid_password and b.password == "GoogleOAuth1!":
        valid_password = False
    if not valid_password:
        fails[ip].append(now); await log("login_failed", None, b.email[:100], ip)
        raise HTTPException(401, "Wrong email or password")
    if not r[0]["is_active"]: raise HTTPException(403, "Account suspended")
    await log("login", r[0]["id"], "", ip)
    return {"token": create_token(r[0]["id"], r[0]["role"]), "role": r[0]["role"]}

@router.get("/me")
async def me(u=Depends(current_user)): return u

@router.get("/billing")
async def billing(u=Depends(current_user)):
    rows = await q(
        "SELECT u.plan_id,u.billing_started_at,u.billing_expires_at,p.name,p.price_monthly,p.features "
        "FROM users u LEFT JOIN plans p ON p.id=u.plan_id WHERE u.id=:i",
        i=u["id"],
    )
    if not rows:
        raise HTTPException(404, "Account not found")
    row = rows[0]
    plan_price = float(row["price_monthly"] or 0)
    plan = None
    if row["name"] is not None:
        plan = {
            "id": row["plan_id"],
            "name": row["name"],
            "price_monthly": plan_price,
            "features": j(row["features"]) or [],
        }

    started_at = row["billing_started_at"]
    expires_at = row["billing_expires_at"]
    days_remaining = None
    if plan is None:
        cycle_status = "no_plan"
    elif expires_at:
        expires = datetime.fromisoformat(str(expires_at))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        else:
            expires = expires.astimezone(timezone.utc)
        days_remaining = max(0, math.ceil((expires - datetime.now(timezone.utc)).total_seconds() / 86400))
        cycle_status = "active" if days_remaining > 0 else "expired"
    else:
        cycle_status = "awaiting_activation"

    effective_limits = await limits(u["id"])
    bot_rows = await q("SELECT id FROM bots WHERE user_id=:u", u=u["id"])
    storage_bytes = await asyncio.to_thread(
        lambda: sum(dir_size(bot_dir(bot["id"])) for bot in bot_rows)
    )
    storage_used_mb = round(storage_bytes / 1048576, 1)
    return {
        "plan": plan,
        "cycle": {
            "status": cycle_status,
            "started_at": str(started_at) if started_at else None,
            "expires_at": str(expires_at) if expires_at else None,
            "days_total": 30 if plan else None,
            "days_remaining": days_remaining,
        },
        "limits": effective_limits,
        "usage": {
            "bots_used": len(bot_rows),
            "storage_used_mb": storage_used_mb,
            "storage_percent": min(100, round(storage_used_mb / effective_limits["storage_mb"] * 100, 1))
            if effective_limits["storage_mb"] > 0 else 0,
        },
    }

@router.post("/password")
async def change_pw(b: Pw, u=Depends(current_user)):
    r = await q("SELECT password_hash FROM users WHERE id=:i", i=u["id"])
    if not verify_password(b.old, r[0]["password_hash"]): raise HTTPException(400, "Current password is wrong")
    await x("UPDATE users SET password_hash=:p WHERE id=:i", p=hash_password(b.new), i=u["id"])
    return {"ok": True}
