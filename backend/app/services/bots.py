import os, shutil, asyncio, subprocess
from datetime import datetime, timezone
from docker.errors import DockerException
from ..config import settings
from ..db import q, x
from . import docker_manager as dm

LIM = ("bot_slots", "cpu_limit", "ram_mb", "storage_mb", "pids_limit")
DEFAULT = dict(bot_slots=1, cpu_limit=0.25, ram_mb=256, storage_mb=512, pids_limit=128)

def bot_dir(i): return os.path.join(settings.GUNJON_DATA_DIR, "bots", str(i))

def host_bot_dir(i): return os.path.join(settings.GUNJON_HOST_DATA_DIR, "bots", str(i)).replace("\\", "/")

def dir_size(d):
    t = 0
    for r, _, fs in os.walk(d):
        for f in fs:
            try: t += os.lstat(os.path.join(r, f)).st_size
            except OSError: pass
    return t

async def limits(uid):
    r = await q("""SELECT p.bot_slots,p.cpu_limit,p.ram_mb,p.storage_mb,p.pids_limit,
        o.bot_slots o_bot_slots,o.cpu_limit o_cpu_limit,o.ram_mb o_ram_mb,o.storage_mb o_storage_mb,o.pids_limit o_pids_limit
        FROM users u LEFT JOIN plans p ON p.id=u.plan_id LEFT JOIN user_limits o ON o.user_id=u.id WHERE u.id=:i""", i=uid)
    r = r[0] if r else {}
    out = {}
    for k in LIM:
        v = r.get("o_" + k)
        if v is None: v = r.get(k)
        if v is None: v = DEFAULT[k]
        out[k] = float(v) if k == "cpu_limit" else int(v)
    return out

async def billing_active(uid):
    rows = await q("SELECT is_active,plan_id,billing_expires_at FROM users WHERE id=:i", i=uid)
    if not rows or not rows[0]["is_active"] or rows[0]["plan_id"] is None or not rows[0]["billing_expires_at"]:
        return False
    expires = datetime.fromisoformat(str(rows[0]["billing_expires_at"]))
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    else:
        expires = expires.astimezone(timezone.utc)
    return expires > datetime.now(timezone.utc)

async def destroy_bot(b):
    await asyncio.to_thread(dm.remove_container, f"gunjon-bot-{b['id']}")
    shutil.rmtree(bot_dir(b["id"]), ignore_errors=True)
    await x("DELETE FROM bots WHERE id=:i", i=b["id"])

async def stop_user_bots(uid):
    failures = []
    for b in await q("SELECT id FROM bots WHERE user_id=:u AND (status IS NULL OR status!='stopped')", u=uid):
        try:
            await asyncio.to_thread(dm.stop_bot_container, b["id"], timeout=5)
        except (DockerException, OSError, subprocess.SubprocessError, TimeoutError) as error:
            failures.append(f"bot {b['id']}: {error}")
            continue
        await x("UPDATE bots SET status='stopped' WHERE id=:i", i=b["id"])
    return failures
