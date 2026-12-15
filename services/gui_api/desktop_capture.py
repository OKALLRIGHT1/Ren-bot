"""One-use foreground captures on the paired desktop stream, never in chat history."""
from __future__ import annotations

import base64
import hashlib
import io

MAX_SIDE = 1024
MAX_JPEG = 512 * 1024
TIMEOUT = 5.0


def focus_key(title: str, request: str) -> str:
    clean = "".join(c for c in title if c.isprintable()).strip()
    return hashlib.sha256(f"{request}/{clean}".encode()).hexdigest() if clean else ""


def checked_jpeg(value) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= 4 * ((MAX_JPEG + 2) // 3):
        return ""
    from PIL import Image
    try:
        raw = base64.b64decode(value, validate=True)
        if len(raw) > MAX_JPEG or not raw.endswith(b"\xff\xd9"):
            return ""
        with Image.open(io.BytesIO(raw), formats=("JPEG",)) as image:
            if max(image.size) > MAX_SIDE or image.mode != "RGB":
                return ""
            image.load()
        return value
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        return ""
