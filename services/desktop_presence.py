"""Desktop activity comes from Tauri samples, independently of chat messages."""
from __future__ import annotations

from datetime import datetime
import time


class DesktopPresence:
    def __init__(self):
        self.last_sample = 0.0
        self.last_active = 0.0
        self.state = ""

    def observe(self, event: dict) -> None:
        state = str(event.get("presence") or "").lower()
        if state not in {"active", "idle", "locked"}:
            return
        try:
            ts = datetime.fromisoformat(str(event.get("ts")).replace("Z", "+00:00")).timestamp()
        except (ValueError, OverflowError, OSError):
            return
        now = time.time()
        if ts < self.last_sample or ts > now + 30 or now - ts > 120:
            return
        self.last_sample = ts
        self.state = state
        if state == "active":
            self.last_active = ts

    @property
    def locked(self) -> bool:
        # Never infer an unlock just because the client stopped sending samples.
        return self.state == "locked"

    def recent_activity(self, last_chat: float) -> float:
        return max(self.last_active, last_chat) if not self.locked else 0.0


def select_heartbeat_channel(*, online, last_active, now, settings, owner_qq) -> str:
    at_desk = online and last_active > 0 and now - last_active < settings.heartbeat_away_minutes * 60
    if online and settings.heartbeat_desktop_enabled and (at_desk or not settings.heartbeat_qq_fallback_enabled):
        return "desktop"
    if not at_desk and settings.heartbeat_qq_fallback_enabled and owner_qq:
        return "qq_private"
    return ""
