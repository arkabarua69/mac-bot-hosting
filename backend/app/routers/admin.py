import json, os, shutil, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
import psutil
from typing import Any, Literal
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, EmailStr, Field
from ..config import settings
from ..db import q, x, j, log, getc
from ..deps import admin_user
from ..security import hash_password
from ..site_branding import MAX_LOGO_BYTES, detect_logo_type, logo_path
from ..services.bots import LIM, destroy_bot, stop_user_bots
from .auth import make_user

router = APIRouter(prefix="/api/admin", dependencies=[Depends(admin_user)])

@router.post("/branding/logo")
async def upload_site_logo(file: UploadFile = File(...), a=Depends(admin_user)):
    data = await file.read(MAX_LOGO_BYTES + 1)
    if len(data) > MAX_LOGO_BYTES:
        raise HTTPException(413, "Logo file must be 5 MB or smaller")
    image_type = detect_logo_type(data)
    if not image_type:
        raise HTTPException(415, "Upload a PNG, JPEG, or WebP image")

    extension, _ = image_type
    filename = f"{uuid.uuid4().hex}{extension}"
    directory = Path(settings.GUNJON_DATA_DIR).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    destination = logo_path(filename)
    if destination is None:
        raise HTTPException(500, "Could not create the logo destination")
    destination.write_bytes(data)

    previous = await getc("site_logo", {})
    await x("INSERT INTO site_content(`key`,value) VALUES(:k,:v) ON DUPLICATE KEY UPDATE value=VALUES(value)",
            k="site_logo", v=json.dumps({"filename": filename}))
    await log("admin_site_logo_update", a["id"], "Website logo updated")

    previous_path = logo_path(previous.get("filename", "")) if isinstance(previous, dict) else None
    if previous_path and previous_path != destination:
        previous_path.unlink(missing_ok=True)
    return {"ok": True, "logo_url": f"/api/public/logo/{filename}"}

class NewUser(BaseModel):
    email: EmailStr; username: str = Field(pattern=r"^[A-Za-z0-9_]{3,32}$"); password: str = Field(min_length=8, max_length=128)
    role: Literal["admin", "user"] = "user"; plan_id: int | None = None

class UserPatch(BaseModel):
    is_active: bool | None = None; plan_id: int | None = None; role: Literal["admin", "user"] | None = None
    password: str | None = Field(None, min_length=8, max_length=128); limits: dict[str, Any] | None = None

class Plan(BaseModel):
    name: str; price_monthly: float = 0; bot_slots: int = 1; cpu_limit: float = 0.5; ram_mb: int = 256
    storage_mb: int = 512; pids_limit: int = 128; features: list[str] = []; is_active: bool = True; sort_order: int = 0

class GoogleOAuthSettings(BaseModel):
    client_id: str = ""; client_secret: str = ""; redirect_uri: str = ""; enabled: bool = True

@router.get("/integrations/google")
async def google_integration_settings():
    saved = await getc("google_oauth", {})
    secret = saved.get("client_secret") or ""
    return {
        "client_id": saved.get("client_id") or settings.GOOGLE_CLIENT_ID or "",
        "client_secret_masked": "••••••••" if secret or settings.GOOGLE_CLIENT_SECRET else "",
        "redirect_uri": saved.get("redirect_uri") or settings.GOOGLE_REDIRECT_URI or "",
        "enabled": bool(saved.get("enabled", True)),
        "configured": bool(saved.get("client_id") or settings.GOOGLE_CLIENT_ID),
    }

@router.put("/integrations/google")
async def save_google_integration(b: GoogleOAuthSettings, a=Depends(admin_user)):
    saved = await getc("google_oauth", {})
    secret = b.client_secret if b.client_secret else (saved.get("client_secret") or settings.GOOGLE_CLIENT_SECRET or "")
    value = {
        "client_id": b.client_id.strip(),
        "client_secret": secret,
        "redirect_uri": b.redirect_uri.strip(),
        "enabled": b.enabled,
    }
    await x("INSERT INTO site_content(`key`,value) VALUES(:k,:v) ON DUPLICATE KEY UPDATE value=VALUES(value)",
            k="google_oauth", v=json.dumps(value))
    await log("admin_google_oauth_update", a["id"], "Google OAuth settings updated")
    return {"ok": True}

@router.get("/users")
async def users():
    rows = await q(
        "SELECT u.id,u.email,u.username,u.role,u.is_active,u.plan_id,u.created_at,"
        "u.billing_expires_at,p.price_monthly,(SELECT COUNT(*) FROM bots b WHERE b.user_id=u.id) bots "
        "FROM users u LEFT JOIN plans p ON p.id=u.plan_id ORDER BY u.id"
    )
    for r in rows:
        r["created_at"] = str(r["created_at"])
        r["billing_expires_at"] = str(r["billing_expires_at"]) if r["billing_expires_at"] else None
        r["price_monthly"] = float(r["price_monthly"] or 0)
    return rows

@router.post("/users")
async def create_user(b: NewUser, a=Depends(admin_user)):
    uid = await make_user(b.email, b.username, b.password, b.role, b.plan_id); await log("admin_create_user", a["id"], b.username); return {"id": uid}

@router.patch("/users/{uid}")
async def patch_user(uid: int, b: UserPatch, a=Depends(admin_user)):
    if uid == a["id"] and (b.is_active is False or (b.role and b.role != "admin")): raise HTTPException(400, "You cannot lock yourself out")
    sets, p = [], {"i": uid}
    for k in ("is_active", "plan_id", "role"):
        if k in b.model_fields_set: sets.append(f"{k}=:{k}"); p[k] = getattr(b, k)
    if "plan_id" in b.model_fields_set:
        current = await q("SELECT plan_id FROM users WHERE id=:i", i=uid)
        if not current:
            raise HTTPException(404, "User not found")
        if current[0]["plan_id"] != b.plan_id:
            plan = await q("SELECT id FROM plans WHERE id=:i", i=b.plan_id) if b.plan_id is not None else []
            if plan:
                started = datetime.now(timezone.utc)
                p["billing_started_at"] = started.isoformat()
                p["billing_expires_at"] = (started + timedelta(days=30)).isoformat()
            else:
                p["billing_started_at"] = None
                p["billing_expires_at"] = None
            sets.extend(("billing_started_at=:billing_started_at", "billing_expires_at=:billing_expires_at"))
    if b.password: sets.append("password_hash=:ph"); p["ph"] = hash_password(b.password)
    if sets: await x(f"UPDATE users SET {','.join(sets)} WHERE id=:i", **p)
    if b.is_active is False or ("plan_id" in b.model_fields_set and b.plan_id is None):
        failures = await stop_user_bots(uid)
        if failures: raise HTTPException(503, "Could not stop every bot; check the runtime and retry.")
    if b.limits is not None:
        L = {k: b.limits.get(k) for k in LIM}
        if any(not isinstance(v, (int, float, type(None))) for v in L.values()): raise HTTPException(400, "Limits must be numbers or null")
        await x("INSERT INTO user_limits(user_id,bot_slots,cpu_limit,ram_mb,storage_mb,pids_limit) VALUES(:u,:bot_slots,:cpu_limit,:ram_mb,:storage_mb,:pids_limit) "
                "ON DUPLICATE KEY UPDATE bot_slots=VALUES(bot_slots),cpu_limit=VALUES(cpu_limit),ram_mb=VALUES(ram_mb),storage_mb=VALUES(storage_mb),pids_limit=VALUES(pids_limit)", u=uid, **L)
    await log("admin_patch_user", a["id"], f"user {uid}"); return {"ok": True}

@router.post("/users/{uid}/billing/renew")
async def renew_user_billing(uid: int, a=Depends(admin_user)):
    rows = await q(
        "SELECT u.plan_id,p.price_monthly FROM users u LEFT JOIN plans p ON p.id=u.plan_id WHERE u.id=:i",
        i=uid,
    )
    if not rows:
        raise HTTPException(404, "User not found")
    if rows[0]["plan_id"] is None or float(rows[0]["price_monthly"] or 0) <= 0:
        raise HTTPException(400, "Only paid plans can be renewed")
    started = datetime.now(timezone.utc)
    expires = started + timedelta(days=30)
    await x(
        "UPDATE users SET billing_started_at=:s,billing_expires_at=:e WHERE id=:i",
        s=started.isoformat(), e=expires.isoformat(), i=uid,
    )
    await log("admin_billing_renew", a["id"], f"user {uid}: 30 days")
    return {"started_at": started.isoformat(), "expires_at": expires.isoformat()}

@router.delete("/users/{uid}")
async def del_user(uid: int, a=Depends(admin_user)):
    if uid == a["id"]: raise HTTPException(400, "You cannot delete yourself")
    for b in await q("SELECT id FROM bots WHERE user_id=:u", u=uid): await destroy_bot(b)
    await x("DELETE FROM users WHERE id=:i", i=uid); await log("admin_delete_user", a["id"], f"user {uid}"); return {"ok": True}

@router.get("/bots")
async def all_bots():
    rows = await q("SELECT b.id,b.name,b.library,b.status,b.restart_count,u.username FROM bots b JOIN users u ON u.id=b.user_id ORDER BY b.id DESC"); return rows

@router.get("/plans")
async def plans():
    rows = await q("SELECT * FROM plans ORDER BY sort_order")
    for p in rows: p["price_monthly"] = float(p["price_monthly"]); p["cpu_limit"] = float(p["cpu_limit"]); p["features"] = j(p["features"]) or []
    return rows

_PF = "name=:name,price_monthly=:price_monthly,bot_slots=:bot_slots,cpu_limit=:cpu_limit,ram_mb=:ram_mb,storage_mb=:storage_mb,pids_limit=:pids_limit,features=:f,is_active=:is_active,sort_order=:sort_order"

@router.post("/plans")
async def add_plan(p: Plan):
    d = p.model_dump(); d["f"] = json.dumps(d.pop("features"))
    cols = "name,price_monthly,bot_slots,cpu_limit,ram_mb,storage_mb,pids_limit,features,is_active,sort_order"
    return {"id": await x(f"INSERT INTO plans({cols}) VALUES(:name,:price_monthly,:bot_slots,:cpu_limit,:ram_mb,:storage_mb,:pids_limit,:f,:is_active,:sort_order)", **d)}

@router.put("/plans/{pid}")
async def put_plan(pid: int, p: Plan):
    d = p.model_dump(); d["f"] = json.dumps(d.pop("features")); await x(f"UPDATE plans SET {_PF} WHERE id=:id", id=pid, **d); return {"ok": True}

@router.delete("/plans/{pid}")
async def del_plan(pid: int):
    assigned = await q("SELECT id FROM users WHERE plan_id=:i", i=pid)
    for user in assigned:
        failures = await stop_user_bots(user["id"])
        if failures: raise HTTPException(503, "Could not stop every bot; check the runtime and retry.")
    await x("UPDATE users SET plan_id=NULL,billing_started_at=NULL,billing_expires_at=NULL WHERE plan_id=:i", i=pid); await x("DELETE FROM plans WHERE id=:i", i=pid); return {"ok": True}

@router.get("/content")
async def content(): return {r["key"]: j(r["value"]) for r in await q("SELECT `key`,value FROM site_content")}

class Content(BaseModel): value: Any

@router.put("/content/{key}")
async def put_content(key: str, b: Content, a=Depends(admin_user)):
    if not key.replace("_", "").isalnum() or len(key) > 60: raise HTTPException(400, "Bad key")
    await x("INSERT INTO site_content(`key`,value) VALUES(:k,:v) ON DUPLICATE KEY UPDATE value=VALUES(value)", k=key, v=json.dumps(b.value))
    await log("content_update", a["id"], key); return {"ok": True}

@router.get("/logs")
async def logs(): 
    rows = await q("SELECT id,user_id,action,detail,ip,created_at FROM system_logs ORDER BY id DESC LIMIT 300")
    for r in rows: r["created_at"] = str(r["created_at"])
    return rows

@router.get("/messages")
async def messages():
    rows = await q("SELECT * FROM contact_messages ORDER BY id DESC LIMIT 200")
    for r in rows: r["created_at"] = str(r["created_at"])
    return rows

class ChatReply(BaseModel):
    thread_id: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=3000)

@router.post("/messages/reply")
async def reply_message(b: ChatReply, a=Depends(admin_user)):
    thread = b.thread_id.lower()
    row = await q("SELECT name,email FROM contact_messages WHERE lower(thread_id)=:t LIMIT 1", t=thread)
    email = row[0]["email"] if row else thread
    name = row[0]["name"] if row else "Guest"
    await x("INSERT INTO contact_messages(name,email,message,thread_id,sender) VALUES(:n,:e,:m,:t,'admin')",
            n=name, e=email, m=b.message, t=thread)
    await log("admin_chat_reply", a["id"], f"{thread}: {b.message[:120]}")
    return {"ok": True}

@router.get("/server")
async def server():
    mem = psutil.virtual_memory()
    du = shutil.disk_usage(settings.GUNJON_DATA_DIR if os.path.isdir(settings.GUNJON_DATA_DIR) else (os.path.abspath(os.sep)))
    try: load = list(os.getloadavg())
    except (AttributeError, OSError): load = [0.0, 0.0, 0.0]
    return {"load_avg": load, "cpus": psutil.cpu_count() or 1, "ram_total_mb": round(mem.total / 1048576), "ram_available_mb": round(mem.available / 1048576),
            "disk_total_gb": round(du.total / 1e9, 1), "disk_free_gb": round(du.free / 1e9, 1),
            "bots_running": (await q("SELECT COUNT(*) c FROM bots WHERE status='running'"))[0]["c"],
            "bots_total": (await q("SELECT COUNT(*) c FROM bots"))[0]["c"],
            "users": (await q("SELECT COUNT(*) c FROM users"))[0]["c"],
            "messages": (await q("SELECT COUNT(*) c FROM contact_messages"))[0]["c"]}
