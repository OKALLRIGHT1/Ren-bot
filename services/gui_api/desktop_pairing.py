"""Configuration shared by the two optional, independently started processes."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

PORT = 18098
ATTACH_PATH = "/desktop/v1"


def key_path() -> Path:
    override = os.getenv("SUZU_DESKTOP_KEY_FILE", "").strip()
    return Path(override).expanduser() if override else Path.home() / ".suzu" / "desktop.key"


def init_key() -> Path:
    path = key_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as out:
        out.write(secrets.token_hex(32) + "\n")
    return path


def configured_port() -> int:
    try:
        port = int(os.getenv("SUZU_DESKTOP_PORT", str(PORT)))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise ValueError("SUZU_DESKTOP_PORT 应为 1 至 65535 的端口号。") from None
    return port


def endpoint() -> tuple[int, str]:
    port = configured_port()
    path = key_path()
    try:
        key = path.read_text(encoding="ascii").strip()
        if len(key) != 64 or len(bytes.fromhex(key)) != 32:
            raise ValueError
    except (OSError, ValueError):
        raise ValueError(f"请检查配对文件 {path}。首次使用时在大脑端运行 python boot.py --init-desktop-key，再将同一文件安全复制到 Qt 端。") from None
    return port, key
