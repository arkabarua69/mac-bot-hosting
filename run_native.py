import os
import secrets
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
DATA = ROOT / "data"
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / "mac-gunjon.sqlite3"

def fernet_key():
    import base64
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()

def native_secret(name, generator):
    existing = os.environ.get(name)
    if existing: return existing
    env_file = DATA / "native.env"
    values = {}
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                k, v = line.split("=", 1); values[k] = v
    if values.get(name): return values[name]
    value = generator()
    values[name] = value
    env_file.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    return value

schema = ROOT / "db" / "native_schema.sql"
con = sqlite3.connect(DB)
con.executescript(schema.read_text(encoding="utf-8"))
for statement in (
    "ALTER TABLE contact_messages ADD COLUMN thread_id TEXT",
    "ALTER TABLE contact_messages ADD COLUMN sender TEXT DEFAULT 'user'",
):
    try: con.execute(statement)
    except sqlite3.OperationalError: pass
con.execute("UPDATE contact_messages SET thread_id=lower(trim(email)) WHERE thread_id IS NULL OR trim(thread_id)=''")
con.execute("UPDATE contact_messages SET sender='user' WHERE sender IS NULL OR trim(sender)=''")
con.commit()
con.close()

os.environ.setdefault("PROCESS_BACKEND", "native")
os.environ.setdefault("DATABASE_URL", f"sqlite+aiosqlite:///{DB.as_posix()}")
os.environ["JWT_SECRET"] = native_secret("JWT_SECRET", lambda: secrets.token_urlsafe(48))
os.environ["FERNET_KEY"] = native_secret("FERNET_KEY", fernet_key)
os.environ.setdefault("ADMIN_EMAIL", "admin@macgunjon.com")
os.environ.setdefault("ADMIN_PASSWORD", "ChangeMe123!")
os.environ.setdefault("GUNJON_DATA_DIR", str(DATA))
os.environ.setdefault("GUNJON_HOST_DATA_DIR", str(DATA))
os.environ.setdefault("FRONTEND_DIR", str(ROOT / "frontend"))

bind_ip = os.getenv("GUNJON_BIND_IP", "0.0.0.0")
port = os.getenv("GUNJON_PORT", "8808")
sys.path.insert(0, str(BACKEND))
subprocess.run([sys.executable, "-m", "uvicorn", "app.main:app", "--host", bind_ip, "--port", port], cwd=BACKEND)
