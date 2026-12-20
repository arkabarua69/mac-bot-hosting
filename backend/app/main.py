import asyncio, json, logging
from datetime import datetime, timezone
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError
from .config import settings
from .db import ensure_billing_schema, ensure_contact_message_schema, q, x
from .routers import auth, bots, public, admin
from .services import docker_manager as dm
from .services.bots import stop_user_bots

logger = logging.getLogger(__name__)

DEFAULTS = {
 "settings": {"registration_enabled": True, "site_name": "Mac Bot Hosting"},
 "hero": {"title": "Discord Bot Hosting, Built Right", "subtitle": "Isolated, fast and secure hosting for Python and Node.js Discord bots. Upload, click start, done."},
 "features": [{"title": "Isolated Containers", "text": "Every bot runs in its own locked-down Docker container."}, {"title": "Live Console", "text": "Real-time logs and status in your browser."},
              {"title": "File Manager", "text": "Upload ZIPs and edit code online."}, {"title": "Auto Restart", "text": "Crash recovery with sane restart limits."},
              {"title": "Python & Node.js", "text": "discord.py, Pycord, nextcord and discord.js."}, {"title": "Resource Monitoring", "text": "CPU, RAM and storage at a glance."}],
 "steps": ["Create an account", "Create a bot project and upload your ZIP", "Install dependencies and press Start"],
 "why": [{"title": "Self-hosted & private", "text": "Your code and tokens stay on our own servers."}, {"title": "Fair limits", "text": "Clear CPU, RAM and storage per plan."}],
 "reviews": [], "faqs": [{"q": "Which bot libraries are supported?", "a": "discord.py, Pycord, nextcord and discord.js."}, {"q": "Is my bot token safe?", "a": "Tokens are encrypted at rest and only passed to your container as an environment variable."}],
 "contact": {"email": "support@example.com"},
}

async def seed():
    for _ in range(30):
        try: await q("SELECT 1"); break
        except Exception: await asyncio.sleep(2)
    await ensure_contact_message_schema()
    await ensure_billing_schema()
    for k, v in DEFAULTS.items():
        await x("INSERT IGNORE INTO site_content(`key`,value) VALUES(:k,:v)", k=k, v=json.dumps(v))
    if not await q("SELECT id FROM users WHERE role='admin' LIMIT 1"):
        await auth.make_user(settings.ADMIN_EMAIL, "admin", settings.ADMIN_PASSWORD, "admin")
    try: await asyncio.to_thread(dm.ensure_bot_network)
    except Exception as e: print("WARN docker:", e)

async def enforce_expired_billing_once():
    rows = await q(
        "SELECT DISTINCT u.id,u.is_active,u.plan_id,u.billing_expires_at "
        "FROM users u JOIN bots b ON b.user_id=u.id"
    )
    now = datetime.now(timezone.utc)
    for user in rows:
        expires_at = user["billing_expires_at"]
        expired = not user["is_active"] or user["plan_id"] is None or not expires_at
        if expires_at:
            expires = datetime.fromisoformat(str(expires_at))
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            else:
                expires = expires.astimezone(timezone.utc)
            expired = expired or expires <= now
        if expired:
            for failure in await stop_user_bots(user["id"]):
                logger.error("Billing enforcement could not stop %s", failure)

async def billing_enforcement_loop():
    while True:
        try:
            await enforce_expired_billing_once()
        except SQLAlchemyError:
            logger.exception("Could not check expired billing; will retry.")
        await asyncio.sleep(30)

@asynccontextmanager
async def lifespan(app):
    await seed()
    enforcement_task = asyncio.create_task(billing_enforcement_loop())
    try:
        yield
    finally:
        enforcement_task.cancel()
        try:
            await enforcement_task
        except asyncio.CancelledError:
            pass

app = FastAPI(title="Mac Bot Hosting", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

@app.get("/healthz", include_in_schema=False)
async def healthz():
    await q("SELECT 1")
    return {"status": "ok"}

@app.middleware("http")
async def headers(req: Request, call_next):
    r = await call_next(req)
    r.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin",
        "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://accounts.google.com; style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://accounts.google.com; connect-src 'self' ws: wss: https://accounts.google.com; frame-src https://accounts.google.com; img-src 'self' data: https://accounts.google.com"})
    return r

for r in (auth.router, bots.router, bots.ws_router, public.router, admin.router): app.include_router(r)
F = settings.FRONTEND_DIR or str((Path(__file__).resolve().parents[2] / "frontend").resolve())
app.mount("/assets", StaticFiles(directory=f"{F}/assets"), name="assets")
app.mount("/panel", StaticFiles(directory=f"{F}/panel", html=True), name="panel")
app.mount("/admin", StaticFiles(directory=f"{F}/admin", html=True), name="admin")
app.mount("/", StaticFiles(directory=f"{F}/public", html=True), name="public")
