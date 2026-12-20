import hashlib, secrets
from datetime import datetime, timedelta, timezone
import jwt
from cryptography.fernet import Fernet
from passlib.context import CryptContext
from .config import settings

pwd = CryptContext(schemes=["argon2"], deprecated="auto")
fernet = Fernet(settings.FERNET_KEY.encode())

def hash_password(p: str) -> str: return pwd.hash(p)
def verify_password(p: str, h: str) -> bool: return pwd.verify(p, h)

def create_token(user_id: int, role: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    return jwt.encode({"sub": str(user_id), "role": role, "exp": exp}, settings.JWT_SECRET, algorithm="HS256")

def decode_token(t: str) -> dict:
    return jwt.decode(t, settings.JWT_SECRET, algorithms=["HS256"])

def encrypt_secret(s: str) -> str: return fernet.encrypt(s.encode()).decode()
def decrypt_secret(s: str) -> str: return fernet.decrypt(s.encode()).decode()

def new_email_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(32)
    return raw, hashlib.sha256(raw.encode()).hexdigest()

def safe_join(base: str, rel: str) -> str:
    """Path-traversal guard for the file manager and ZIP extraction."""
    import os
    p = os.path.realpath(os.path.join(base, rel.lstrip("/")))
    if p != os.path.realpath(base) and not p.startswith(os.path.realpath(base) + os.sep):
        raise ValueError("path escapes bot directory")
    return p
