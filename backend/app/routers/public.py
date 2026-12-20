import re
import secrets
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, EmailStr, Field
from ..db import q, x, j
from ..site_branding import LOGO_MEDIA_TYPES, logo_path

router = APIRouter(prefix="/api/public")
PUBLIC_CONTENT_KEYS = frozenset({
    "settings", "hero", "features", "steps", "why", "reviews", "faqs", "contact", "site_logo",
})

class Contact(BaseModel):
    name: str = Field(max_length=80); email: EmailStr; message: str = Field(min_length=3, max_length=3000)

class ChatMessage(BaseModel):
    name: str = Field(default="Guest", max_length=80)
    email: str = Field(default="guest@local", max_length=255)
    message: str = Field(min_length=1, max_length=3000)
    thread_id: str | None = Field(default=None, max_length=120, pattern=r"^[0-9a-fA-F]{32,64}$")

@router.get("/site")
async def site():
    c = {r["key"]: j(r["value"]) for r in await q("SELECT `key`,value FROM site_content")
         if r["key"] in PUBLIC_CONTENT_KEYS}
    plans = await q("SELECT id,name,price_monthly,bot_slots,cpu_limit,ram_mb,storage_mb,features FROM plans WHERE is_active=1 ORDER BY sort_order")
    for p in plans: p["price_monthly"] = float(p["price_monthly"]); p["cpu_limit"] = float(p["cpu_limit"]); p["features"] = j(p["features"]) or []
    logo = c.get("site_logo")
    logo_filename = logo.get("filename") if isinstance(logo, dict) else None
    logo_url = f"/api/public/logo/{logo_filename}" if logo_filename and logo_path(logo_filename) else None
    return {"content": c, "plans": plans, "logo_url": logo_url}

@router.get("/logo/{filename}")
async def site_logo(filename: str):
    path = logo_path(filename)
    if not path or not path.is_file():
        raise HTTPException(404, "Site logo not found")
    media_type = LOGO_MEDIA_TYPES[path.suffix]
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "public, max-age=31536000, immutable"})

@router.post("/contact")
async def contact(b: Contact):
    await x("INSERT INTO contact_messages(name,email,message) VALUES(:n,:e,:m)", n=b.name, e=b.email, m=b.message); return {"ok": True}

@router.post("/chat")
async def chat(b: ChatMessage):
    thread = (b.thread_id or secrets.token_hex(32)).lower()
    await x("INSERT INTO contact_messages(name,email,message,thread_id,sender) VALUES(:n,:e,:m,:t,'user')", n=b.name or "Guest", e=b.email or "guest@local", m=b.message, t=thread)
    return {"ok": True, "thread_id": thread}

@router.get("/chat/{thread_id}/messages")
async def chat_messages(thread_id: str):
    if not re.fullmatch(r"[0-9a-fA-F]{32,64}", thread_id):
        raise HTTPException(404, "Chat not found")
    rows = await q("SELECT id,message,sender,created_at FROM contact_messages WHERE thread_id=:t ORDER BY id", t=thread_id.lower())
    for r in rows: r["created_at"] = str(r["created_at"])
    return [r for r in rows if r["sender"] == "admin"]
