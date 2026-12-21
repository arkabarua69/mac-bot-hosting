import asyncio, io, os, shutil, threading, zipfile
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, UploadFile, WebSocket, Query
from pydantic import BaseModel, Field
from ..db import q, x, log
from ..deps import current_user, user_from_token
from ..security import decrypt_secret, safe_join
from ..services import process_manager as dm
from ..services.bots import billing_active, limits, bot_dir, host_bot_dir, dir_size, destroy_bot, stop_user_bots

router = APIRouter(prefix="/api/bots")
ws_router = APIRouter()
COLS = "id,user_id,name,runtime,library,start_command,container_id,status,auto_restart,max_restarts,restart_count,created_at,(token_encrypted IS NOT NULL) AS has_token"

class NewBot(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    library: Literal["python", "node.js", "other", "discord.py", "pycord", "nextcord", "discord.js"]
    start_command: str = Field(min_length=1, max_length=255)

class EditBot(BaseModel):
    start_command: str | None = Field(None, max_length=255)
    auto_restart: bool | None = None
    max_restarts: int | None = Field(None, ge=0, le=50)

class FileBody(BaseModel):
    path: str
    content: str = Field(max_length=2_000_000)

class CreateFileBody(BaseModel):
    path: str = Field(min_length=1, max_length=500)

async def own(bid, u):
    r = await q("SELECT * FROM bots WHERE id=:i", i=bid)
    if not r or (r[0]["user_id"] != u["id"] and u["role"] != "admin"): raise HTTPException(404, "Bot not found")
    return r[0]

def clean(b): b = dict(b); b.pop("token_encrypted", None); b["created_at"] = str(b["created_at"]); return b

def _status(name):
    try: c = dm.get(name); c.reload()
    except Exception: return None
    st = c.attrs["State"]; rc = c.attrs.get("RestartCount", 0)
    if st["Running"]: return "running", rc
    return ("crashed" if st.get("ExitCode", 0) != 0 else "stopped"), rc

async def refresh(b):
    if b["status"] in ("created", "installing"): return b
    r = await asyncio.to_thread(_status, f"gunjon-bot-{b['id']}")
    if r and (r[0] == "running" or b["status"] == "running") and (r[0] != b["status"] or r[1] != b["restart_count"]):
        await x("UPDATE bots SET status=:s,restart_count=:r WHERE id=:i", s=r[0], r=r[1], i=b["id"])
        b = {**b, "status": r[0], "restart_count": r[1]}
    return b

@router.get("")
async def list_bots(u=Depends(current_user)):
    rows = await q(f"SELECT {COLS} FROM bots WHERE user_id=:u ORDER BY id DESC", u=u["id"])
    return [clean(await refresh(b)) for b in rows]

@router.get("/limits")
async def my_limits(u=Depends(current_user)):
    n = (await q("SELECT COUNT(*) c FROM bots WHERE user_id=:u", u=u["id"]))[0]["c"]
    return {**await limits(u["id"]), "bots_used": n}

@router.post("")
async def create(b: NewBot, u=Depends(current_user)):
    if not await billing_active(u["id"]):
        raise HTTPException(403, "Your 30-day plan has expired. Contact support to renew.")
    lim = await limits(u["id"])
    n = (await q("SELECT COUNT(*) c FROM bots WHERE user_id=:u", u=u["id"]))[0]["c"]
    if n >= lim["bot_slots"]: raise HTTPException(403, f"Bot slot limit reached ({lim['bot_slots']})")
    rt = "node" if b.library in ("node.js", "discord.js") else ("other" if b.library == "other" else "python")
    bid = await x("INSERT INTO bots(user_id,name,runtime,library,start_command,token_encrypted) VALUES(:u,:n,:r,:l,:c,:t)",
                  u=u["id"], n=b.name, r=rt, l=b.library, c=b.start_command, t=None)
    os.makedirs(bot_dir(bid), exist_ok=True)
    await log("bot_create", u["id"], f"bot {bid}")
    return {"id": bid}

@router.get("/{bid}")
async def detail(bid: int, u=Depends(current_user)):
    return clean(await refresh(await own(bid, u)))

@router.patch("/{bid}")
async def edit(bid: int, b: EditBot, u=Depends(current_user)):
    await own(bid, u)
    if b.start_command: await x("UPDATE bots SET start_command=:v WHERE id=:i", v=b.start_command, i=bid)
    if b.auto_restart is not None: await x("UPDATE bots SET auto_restart=:v WHERE id=:i", v=int(b.auto_restart), i=bid)
    if b.max_restarts is not None: await x("UPDATE bots SET max_restarts=:v WHERE id=:i", v=b.max_restarts, i=bid)
    return {"ok": True}

@router.delete("/{bid}")
async def delete(bid: int, u=Depends(current_user)):
    await destroy_bot(await own(bid, u)); await log("bot_delete", u["id"], f"bot {bid}"); return {"ok": True}

async def _start(b):
    if not await billing_active(b["user_id"]):
        raise HTTPException(403, "Your 30-day plan has expired. Contact support to renew.")
    lim = await limits(b["user_id"])
    d = bot_dir(b["id"]); os.makedirs(d, exist_ok=True)
    hd = host_bot_dir(b["id"])
    tok = decrypt_secret(b["token_encrypted"]) if b["token_encrypted"] else ""
    def run():
        c = dm.create_bot_container(b["id"], b["runtime"], b["start_command"], hd, tok, lim, b["max_restarts"] if b["auto_restart"] else 0)
        c.start(); return c.id
    try: cid = await asyncio.to_thread(run)
    except Exception as e: raise HTTPException(500, f"Could not start: {str(e)[:200]}")
    await x("UPDATE bots SET container_id=:c,status='running',restart_count=0 WHERE id=:i", c=cid, i=b["id"])
    if not await billing_active(b["user_id"]):
        failures = await stop_user_bots(b["user_id"])
        if failures: raise HTTPException(503, "Plan expired while starting; could not stop every bot.")
        raise HTTPException(403, "Your 30-day plan has expired. Contact support to renew.")

@router.post("/{bid}/start")
async def start(bid: int, u=Depends(current_user)):
    b = await own(bid, u)
    owner = await q("SELECT is_active FROM users WHERE id=:i", i=b["user_id"])
    if not owner[0]["is_active"]: raise HTTPException(403, "Account suspended")
    await _start(b); await log("bot_start", u["id"], f"bot {bid}"); return {"ok": True}

@router.post("/{bid}/stop")
async def stop(bid: int, u=Depends(current_user)):
    b = await own(bid, u)
    await x("UPDATE bots SET status='stopped' WHERE id=:i", i=bid)
    try: await asyncio.to_thread(lambda: dm.get(f"gunjon-bot-{bid}").stop(timeout=10))
    except Exception: pass
    return {"ok": True}

@router.post("/{bid}/restart")
async def restart(bid: int, u=Depends(current_user)):
    await _start(await own(bid, u)); return {"ok": True}

@router.post("/{bid}/install")
async def install(bid: int, u=Depends(current_user)):
    b = await own(bid, u)
    if not await billing_active(b["user_id"]):
        raise HTTPException(403, "Your 30-day plan has expired. Contact support to renew.")
    if b["status"] == "running": raise HTTPException(400, "Stop the bot first")
    await x("UPDATE bots SET status='installing' WHERE id=:i", i=bid)
    try:
        code, out = await asyncio.to_thread(dm.run_install, b["runtime"], host_bot_dir(bid), await limits(b["user_id"]))
    except Exception as e: code, out = 1, str(e)[:500]
    finally: await x("UPDATE bots SET status='stopped' WHERE id=:i", i=bid)
    return {"exit_code": code, "output": out}

@router.post("/{bid}/upload")
async def upload(bid: int, file: UploadFile, u=Depends(current_user)):
    b = await own(bid, u); lim = await limits(b["user_id"]); d = bot_dir(bid); os.makedirs(d, exist_ok=True)
    data = await file.read(50 * 1024 * 1024 + 1)
    if len(data) > 50 * 1024 * 1024: raise HTTPException(413, "ZIP larger than 50 MB")
    try: z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile: raise HTTPException(400, "Not a valid ZIP file")
    if dir_size(d) + sum(i.file_size for i in z.infolist()) > lim["storage_mb"] * 1048576:
        raise HTTPException(413, "Storage quota exceeded")
    try:
        for i in z.infolist():
            t = safe_join(d, i.filename)
            if i.is_dir(): os.makedirs(t, exist_ok=True); continue
            os.makedirs(os.path.dirname(t), exist_ok=True)
            with z.open(i) as s, open(t, "wb") as o: shutil.copyfileobj(s, o)
    except ValueError: raise HTTPException(400, "ZIP contains unsafe paths")
    return {"ok": True, "files": len(z.infolist())}

def _p(bid, path):
    try: return safe_join(bot_dir(bid), path)
    except ValueError: raise HTTPException(400, "Invalid path")

@router.get("/{bid}/files")
async def files(bid: int, path: str = "", u=Depends(current_user)):
    await own(bid, u); p = _p(bid, path)
    if not os.path.isdir(p): return []
    out = [{"name": n, "is_dir": os.path.isdir(os.path.join(p, n)), "size": os.path.getsize(os.path.join(p, n))} for n in os.listdir(p)]
    return sorted(out, key=lambda e: (not e["is_dir"], e["name"].lower()))

@router.get("/{bid}/files/paths")
async def file_paths(bid: int, u=Depends(current_user)):
    await own(bid, u)
    root = bot_dir(bid)
    hidden = {".venv", "__pycache__", ".git", "node_modules"}
    paths = []
    for current, dirs, files_in in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in hidden)
        rel_dir = os.path.relpath(current, root)
        if rel_dir != ".":
            parts = rel_dir.replace("\\", "/").split("/")
            if not any(part in hidden for part in parts):
                paths.append(rel_dir.replace("\\", "/") + "/")
        for name in sorted(files_in):
            if name.endswith(".pyc"):
                continue
            rel = os.path.relpath(os.path.join(current, name), root).replace("\\", "/")
            if not any(part in hidden for part in rel.split("/")):
                paths.append(rel)
    return sorted(set(paths), key=lambda value: value.lower())

@router.post("/{bid}/files/create")
async def create_file(bid: int, body: CreateFileBody, u=Depends(current_user)):
    await own(bid, u)
    lim = await limits(u["id"])
    raw = body.path.strip().replace("\\", "/")
    if not raw or raw.startswith("/") or ":" in raw.split("/", 1)[0]:
        raise HTTPException(400, "Absolute paths are not allowed")
    parts = raw.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise HTTPException(400, 'Invalid path; ".." and empty path segments are not allowed')
    if any(part in {".venv", "__pycache__", ".git", "node_modules"} for part in parts):
        raise HTTPException(400, "Generated folders cannot be modified")
    try:
        target = safe_join(bot_dir(bid), raw)
    except ValueError:
        raise HTTPException(400, "Path escapes the bot workspace")
    if os.path.lexists(target):
        raise HTTPException(409, "A file or folder already exists at this path")
    if dir_size(bot_dir(bid)) + 1 > lim["storage_mb"] * 1024 * 1024:
        raise HTTPException(413, "Storage quota exceeded")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    try:
        with open(target, "x", encoding="utf-8") as created:
            created.write("")
    except FileExistsError:
        raise HTTPException(409, "A file or folder already exists at this path")
    return {"ok": True, "path": raw}

@router.get("/{bid}/file")
async def read_file(bid: int, path: str, u=Depends(current_user)):
    await own(bid, u); p = _p(bid, path)
    if not os.path.isfile(p) or os.path.getsize(p) > 1_000_000: raise HTTPException(400, "Not a readable text file (max 1 MB)")
    return {"content": open(p, encoding="utf-8", errors="replace").read()}

@router.put("/{bid}/file")
async def write_file(bid: int, f: FileBody, u=Depends(current_user)):
    b = await own(bid, u); p = _p(bid, f.path); lim = await limits(b["user_id"])
    if dir_size(bot_dir(bid)) + len(f.content.encode()) > lim["storage_mb"] * 1048576: raise HTTPException(413, "Storage quota exceeded")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(f.content); return {"ok": True}

@router.delete("/{bid}/file")
async def del_file(bid: int, path: str, u=Depends(current_user)):
    await own(bid, u); p = _p(bid, path)
    if p == os.path.realpath(bot_dir(bid)): raise HTTPException(400, "Cannot delete root")
    shutil.rmtree(p) if os.path.isdir(p) else os.path.exists(p) and os.remove(p); return {"ok": True}

@router.get("/{bid}/logs")
async def logs(bid: int, tail: int = Query(200, le=2000), u=Depends(current_user)):
    await own(bid, u)
    try: return {"logs": (await asyncio.to_thread(lambda: dm.get(f"gunjon-bot-{bid}").logs(tail=tail))).decode(errors="replace")}
    except Exception: return {"logs": ""}

@router.get("/{bid}/stats")
async def stats(bid: int, u=Depends(current_user)):
    b = await own(bid, u); lim = await limits(b["user_id"])
    base = {"cpu_pct": 0, "ram_mb": 0, "ram_limit_mb": lim["ram_mb"], "storage_mb": round(dir_size(bot_dir(bid)) / 1048576, 1), "storage_limit_mb": lim["storage_mb"]}
    def get():
        s = dm.get(f"gunjon-bot-{bid}").stats(stream=False); c, p = s["cpu_stats"], s["precpu_stats"]
        dc = c["cpu_usage"]["total_usage"] - p["cpu_usage"]["total_usage"]; ds = c.get("system_cpu_usage", 0) - p.get("system_cpu_usage", 0)
        return round(dc / ds * c.get("online_cpus", 1) * 100, 1) if ds > 0 else 0, round(s["memory_stats"].get("usage", 0) / 1048576, 1)
    if b["status"] == "running":
        try: base["cpu_pct"], base["ram_mb"] = await asyncio.to_thread(get)
        except Exception: pass
    return base

@ws_router.websocket("/ws/bots/{bid}/console")
async def console(ws: WebSocket, bid: int):
    await ws.accept()
    try:
        token = await asyncio.wait_for(ws.receive_text(), timeout=5)
        u = await user_from_token(token)
        await own(bid, u)
    except Exception: await ws.close(4401); return
    loop, qu, stop = asyncio.get_running_loop(), asyncio.Queue(), threading.Event()
    def pump():
        try:
            for chunk in dm.get(f"gunjon-bot-{bid}").logs(stream=True, follow=True, tail=200):
                if stop.is_set(): break
                loop.call_soon_threadsafe(qu.put_nowait, chunk)
        except Exception: loop.call_soon_threadsafe(qu.put_nowait, b"[no running container - start the bot]\n")
        loop.call_soon_threadsafe(qu.put_nowait, None)
    threading.Thread(target=pump, daemon=True).start()
    try:
        while (chunk := await qu.get()) is not None: await ws.send_text(chunk.decode(errors="replace"))
    except Exception: pass
    finally: stop.set()
