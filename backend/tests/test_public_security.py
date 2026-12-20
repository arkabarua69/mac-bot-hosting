import atexit
import asyncio
import base64
import json
import os
import secrets
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request

_TEMP = tempfile.TemporaryDirectory(prefix="macbot-public-tests-")
atexit.register(_TEMP.cleanup)
_DB_PATH = Path(_TEMP.name) / "test.sqlite3"
_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))
os.environ.update({
    "DATABASE_URL": "sqlite+aiosqlite:///" + _DB_PATH.as_posix(),
    "FERNET_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
    "JWT_SECRET": secrets.token_urlsafe(48),
    "ADMIN_EMAIL": "test@example.invalid",
    "ADMIN_PASSWORD": secrets.token_urlsafe(24),
    "GUNJON_DATA_DIR": _TEMP.name,
    "PROCESS_BACKEND": "native",
})

connection = sqlite3.connect(_DB_PATH)
connection.executescript("""
    CREATE TABLE contact_messages (
        id INTEGER PRIMARY KEY,
        name TEXT,
        email TEXT,
        message TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE plans (
        id INTEGER PRIMARY KEY,
        name TEXT,
        price_monthly REAL,
        bot_slots INTEGER,
        cpu_limit REAL,
        ram_mb INTEGER,
        storage_mb INTEGER,
        pids_limit INTEGER,
        features TEXT,
        is_active INTEGER,
        sort_order INTEGER
    );
    CREATE TABLE user_limits (
        user_id INTEGER PRIMARY KEY,
        bot_slots INTEGER,
        cpu_limit REAL,
        ram_mb INTEGER,
        storage_mb INTEGER,
        pids_limit INTEGER
    );
    CREATE TABLE bots (
        id INTEGER PRIMARY KEY,
        user_id INTEGER,
        name TEXT,
        status TEXT DEFAULT 'stopped'
    );
    CREATE TABLE site_content (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE users (
        id INTEGER PRIMARY KEY,
        email TEXT,
        username TEXT,
        password_hash TEXT,
        role TEXT,
        is_active INTEGER,
        email_verified INTEGER DEFAULT 1,
        plan_id INTEGER,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE system_logs (
        id INTEGER PRIMARY KEY,
        user_id INTEGER,
        action TEXT,
        detail TEXT,
        ip TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    INSERT INTO site_content VALUES
        ('settings', '{"site_name":"Test"}'),
        ('google_oauth', '{"client_secret":"must-not-be-public"}');
    INSERT INTO plans VALUES
        (1,'Starter',0,1,0.25,256,512,128,'[]',1,1),
        (2,'Pro',4.99,3,0.5,512,2048,128,'["Priority support"]',1,2);
""")
connection.close()

from app import db
from app.routers.auth import GoogleCredential, Login, billing, fails, google_login, login, make_user
from app.routers.bots import NewBot, _start, create
from app.routers.public import ChatMessage, chat, chat_messages, site
from app.db import ensure_billing_schema
from app.security import hash_password, verify_password
from app.services.bots import bot_dir
from app.routers.admin import UserPatch, patch_user, renew_user_billing
from app.main import enforce_expired_billing_once


class PublicSecurityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncTearDown(self):
        await db.engine.dispose()

    async def test_google_login_rotates_legacy_placeholder_password(self):
        stored_hash = hash_password("GoogleOAuth1!")
        await db.x(
            "INSERT INTO users(id,email,password_hash,role,is_active) "
            "VALUES(9001,:e,:p,'user',1)",
            e="google@example.com",
            p=stored_hash,
        )
        await db.x(
            "INSERT INTO site_content(key,value) VALUES(:k,:v) "
            "ON DUPLICATE KEY UPDATE value=VALUES(value)",
            k="google_oauth",
            v=json.dumps({"client_id": "test-client"}),
        )

        class TokenInfoResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def read(self):
                return json.dumps({
                    "aud": "test-client",
                    "iss": "accounts.google.com",
                    "email": "google@example.com",
                    "email_verified": True,
                }).encode()

        with patch("app.routers.auth.urlopen", return_value=TokenInfoResponse()):
            result = await google_login(GoogleCredential(credential="test-token"))
        self.assertEqual(result["role"], "user")
        updated_hash = (await db.q("SELECT password_hash FROM users WHERE id=9001"))[0]["password_hash"]
        self.assertFalse(verify_password("GoogleOAuth1!", updated_hash))

    async def test_known_legacy_google_password_is_rejected(self):
        stored_hash = hash_password("GoogleOAuth1!")
        await db.x(
            "INSERT INTO users(id,email,password_hash,role,is_active) "
            "VALUES(9002,:e,:p,'user',1)",
            e="legacy@example.com",
            p=stored_hash,
        )
        request = Request({
            "type": "http",
            "method": "POST",
            "path": "/api/auth/login",
            "headers": [],
            "client": ("127.0.0.1", 1234),
            "server": ("test", 80),
            "scheme": "http",
            "query_string": b"",
            "root_path": "",
            "http_version": "1.1",
        })
        fails.clear()
        with self.assertRaises(HTTPException) as error:
            await login(Login(email="legacy@example.com", password="GoogleOAuth1!"), request)
        self.assertEqual(error.exception.status_code, 401)
        updated_hash = (await db.q("SELECT password_hash FROM users WHERE id=9002"))[0]["password_hash"]
        self.assertTrue(verify_password("GoogleOAuth1!", updated_hash))

    async def test_schema_migration_and_public_chat_privacy(self):
        await db.ensure_contact_message_schema()
        await ensure_billing_schema()
        columns = {row["name"] for row in await db.q("PRAGMA table_info(contact_messages)")}
        self.assertTrue({"thread_id", "sender"} <= columns)
        user_columns = {row["name"] for row in await db.q("PRAGMA table_info(users)")}
        self.assertTrue({"billing_started_at", "billing_expires_at"} <= user_columns)
        indexes = {row["name"] for row in await db.q("PRAGMA index_list(contact_messages)")}
        self.assertIn("ix_contact_messages_thread_id", indexes)

        public_site = await site()
        self.assertNotIn("google_oauth", public_site["content"])

        with self.assertRaises(ValidationError):
            ChatMessage(email="victim@example.com", message="hello", thread_id="victim@example.com")
        with self.assertRaises(HTTPException) as error:
            await chat_messages("victim@example.com")
        self.assertEqual(error.exception.status_code, 404)

        created = await chat(ChatMessage(message="hello"))
        thread_id = created["thread_id"]
        self.assertRegex(thread_id, r"^[0-9a-f]{64}$")
        await db.x(
            "INSERT INTO contact_messages(name,email,message,thread_id,sender) "
            "VALUES(:n,:e,:m,:t,'admin')",
            n="Visitor",
            e="visitor@example.invalid",
            m="reply",
            t=thread_id,
        )
        replies = await chat_messages(thread_id)
        self.assertEqual(len(replies), 1)
        self.assertEqual(set(replies[0]), {"id", "message", "sender", "created_at"})

    async def test_paid_billing_cycle_usage_and_manual_renewal(self):
        await ensure_billing_schema()
        user_id = await make_user("billing@example.com", "billing_user", "Testing123!", plan_id=2)
        bot_id = await db.x("INSERT INTO bots(user_id,name) VALUES(:u,:n)", u=user_id, n="billing bot")
        bot_path = Path(bot_dir(bot_id))
        bot_path.mkdir(parents=True, exist_ok=True)
        (bot_path / "main.py").write_bytes(b"x" * 1048576)

        details = await billing({"id": user_id})
        self.assertEqual(details["plan"]["name"], "Pro")
        self.assertEqual(details["plan"]["features"], ["Priority support"])
        self.assertEqual(details["cycle"]["status"], "active")
        self.assertEqual(details["cycle"]["days_total"], 30)
        self.assertIn(details["cycle"]["days_remaining"], range(29, 31))
        self.assertEqual(details["usage"]["bots_used"], 1)
        self.assertEqual(details["usage"]["storage_used_mb"], 1.0)
        self.assertEqual(details["limits"]["bot_slots"], 3)

        await db.x(
            "UPDATE users SET billing_expires_at=:e WHERE id=:i",
            e=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
            i=user_id,
        )
        expired = await billing({"id": user_id})
        self.assertEqual(expired["cycle"]["status"], "expired")
        self.assertEqual(expired["cycle"]["days_remaining"], 0)

        renewed = await renew_user_billing(user_id, {"id": 99})
        self.assertEqual(renewed["expires_at"], (datetime.fromisoformat(renewed["started_at"]) + timedelta(days=30)).isoformat())
        self.assertEqual((await billing({"id": user_id}))["cycle"]["days_remaining"], 30)

        free_user_id = await make_user("free@example.com", "free_user", "Testing123!", plan_id=1)
        free_billing = await billing({"id": free_user_id})
        self.assertEqual(free_billing["cycle"]["status"], "active")
        self.assertEqual(free_billing["cycle"]["days_total"], 30)
        self.assertIn(free_billing["cycle"]["days_remaining"], range(29, 31))
        with self.assertRaises(HTTPException):
            await renew_user_billing(free_user_id, {"id": 99})
        await patch_user(free_user_id, UserPatch(plan_id=2), {"id": 99})
        assigned_billing = await billing({"id": free_user_id})
        self.assertEqual(assigned_billing["plan"]["name"], "Pro")
        self.assertEqual(assigned_billing["cycle"]["days_remaining"], 30)

    async def test_existing_plan_gets_grace_and_expiry_stops_bot_actions(self):
        await ensure_billing_schema()
        user_id = await make_user("grace@example.com", "grace_user", "Testing123!", plan_id=1)
        await db.x(
            "UPDATE users SET billing_started_at=NULL,billing_expires_at=NULL WHERE id=:i",
            i=user_id,
        )
        await ensure_billing_schema()
        grace = await billing({"id": user_id})
        self.assertEqual(grace["cycle"]["status"], "active")
        self.assertIn(grace["cycle"]["days_remaining"], range(29, 31))

        await db.x(
            "UPDATE users SET billing_expires_at=:e WHERE id=:i",
            e=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
            i=user_id,
        )
        bot_id = await db.x(
            "INSERT INTO bots(user_id,name,status) VALUES(:u,:n,'running')",
            u=user_id,
            n="expired bot",
        )
        request_user = {"id": user_id, "role": "user"}
        with self.assertRaises(HTTPException) as create_error:
            await create(NewBot(name="blocked", library="discord.py", start_command="main.py"), request_user)
        self.assertEqual(create_error.exception.status_code, 403)
        with self.assertRaises(HTTPException) as start_error:
            await _start({"id": 1, "user_id": user_id})
        self.assertEqual(start_error.exception.status_code, 403)

        with patch("app.services.bots.dm.stop_bot_container", return_value=True) as stop:
            await enforce_expired_billing_once()
        stop.assert_called_once_with(bot_id, timeout=5)
        stopped = await db.q("SELECT status FROM bots WHERE id=:i", i=bot_id)
        self.assertEqual(stopped[0]["status"], "stopped")


if __name__ == "__main__":
    unittest.main()
