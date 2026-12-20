import re
from pathlib import Path

from .config import settings

MAX_LOGO_BYTES = 5 * 1024 * 1024
LOGO_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
}


def detect_logo_type(data: bytes) -> tuple[str, str] | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", LOGO_MEDIA_TYPES[".png"]
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg", LOGO_MEDIA_TYPES[".jpg"]
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp", LOGO_MEDIA_TYPES[".webp"]
    return None


def logo_path(filename: str) -> Path | None:
    if not isinstance(filename, str) or not re.fullmatch(r"[a-f0-9]{32}\.(?:png|jpg|webp)", filename):
        return None
    root = Path(settings.GUNJON_DATA_DIR).resolve()
    path = (root / filename).resolve()
    return path if path.parent == root else None
