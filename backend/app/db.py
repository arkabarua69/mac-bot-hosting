import json
import re
from datetime import datetime, timedelta, timezone
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from .config import settings

engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
Session = async_sessionmaker(engine, expire_on_commit=False)

def _portable_sql(sql):
    if settings.DATABASE_URL.startswith("sqlite"):
        sql = re.sub(r"\bINSERT\s+IGNORE\s+INTO\b", "INSERT OR IGNORE INTO", sql, flags=re.I)
        sql = re.sub(r"\s+ON\s+DUPLICATE\s+KEY\s+UPDATE\s+value\s*=\s*VALUES\s*\(\s*value\s*\)", " ON CONFLICT(`key`) DO UPDATE SET value=excluded.value", sql, flags=re.I)
        if re.search(r"\bON\s+DUPLICATE\s+KEY\s+UPDATE\b", sql, flags=re.I):
            sql = re.sub(r"\s+ON\s+DUPLICATE\s+KEY\s+UPDATE\s+bot_slots\s*=\s*VALUES\s*\(bot_slots\)\s*,cpu_limit\s*=\s*VALUES\s*\(cpu_limit\)\s*,ram_mb\s*=\s*VALUES\s*\(ram_mb\)\s*,storage_mb\s*=\s*VALUES\s*\(storage_mb\)\s*,pids_limit\s*=\s*VALUES\s*\(pids_limit\)",
                          " ON CONFLICT(user_id) DO UPDATE SET bot_slots=excluded.bot_slots,cpu_limit=excluded.cpu_limit,ram_mb=excluded.ram_mb,storage_mb=excluded.storage_mb,pids_limit=excluded.pids_limit", sql, flags=re.I)
    return sql

async def q(sql, **p):
    async with Session() as s:
        r = await s.execute(text(_portable_sql(sql)), p)
        return [dict(i._mapping) for i in r]

async def x(sql, **p):
    async with Session() as s:
        r = await s.execute(text(_portable_sql(sql)), p)
        await s.commit()
        return getattr(r, "lastrowid", None)

async def ensure_contact_message_schema():
    if settings.DATABASE_URL.startswith("sqlite"):
        columns = {row["name"] for row in await q("PRAGMA table_info(contact_messages)")}
        if "thread_id" not in columns:
            await x("ALTER TABLE contact_messages ADD COLUMN thread_id TEXT")
        if "sender" not in columns:
            await x("ALTER TABLE contact_messages ADD COLUMN sender TEXT NOT NULL DEFAULT 'user'")
        indexes = {row["name"] for row in await q("PRAGMA index_list(contact_messages)")}
    else:
        columns = {row["Field"] for row in await q("SHOW COLUMNS FROM contact_messages")}
        if "thread_id" not in columns:
            await x("ALTER TABLE contact_messages ADD COLUMN thread_id VARCHAR(120) NULL")
        if "sender" not in columns:
            await x("ALTER TABLE contact_messages ADD COLUMN sender VARCHAR(16) NOT NULL DEFAULT 'user'")
        indexes = {row["Key_name"] for row in await q("SHOW INDEX FROM contact_messages")}
    if "ix_contact_messages_thread_id" not in indexes:
        await x("CREATE INDEX ix_contact_messages_thread_id ON contact_messages(thread_id)")

async def ensure_billing_schema():
    if settings.DATABASE_URL.startswith("sqlite"):
        columns = {row["name"] for row in await q("PRAGMA table_info(users)")}
        column_type = "TEXT"
    else:
        columns = {row["Field"] for row in await q("SHOW COLUMNS FROM users")}
        column_type = "VARCHAR(32)"
    for column in ("billing_started_at", "billing_expires_at"):
        if column not in columns:
            await x(f"ALTER TABLE users ADD COLUMN {column} {column_type} NULL")
    started = datetime.now(timezone.utc)
    await x(
        "UPDATE users SET billing_started_at=:s,billing_expires_at=:e "
        "WHERE plan_id IS NOT NULL AND (billing_started_at IS NULL OR billing_expires_at IS NULL)",
        s=started.isoformat(),
        e=(started + timedelta(days=30)).isoformat(),
    )

def j(v): return json.loads(v) if isinstance(v, (str, bytes)) else v

async def getc(key, default=None):
    r = await q("SELECT value FROM site_content WHERE `key`=:k", k=key)
    return j(r[0]["value"]) if r else default

async def log(action, uid=None, detail="", ip=None):
    await x("INSERT INTO system_logs(user_id,action,detail,ip) VALUES(:u,:a,:d,:ip)", u=uid, a=action, d=detail[:1000], ip=ip)
