"""Low-cost checks before background model requests. Never persist raw window titles."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass


def window_key(title: str) -> str:
    # Browser notification counters and unsaved-file markers are not new work.
    title = re.sub(r"^\s*(?:\(\d+\)|\[\d+\]|[●*])\s*", "", title)
    return " ".join(title.casefold().split())


def activity_key(*parts) -> str:
    return hashlib.blake2s(repr(parts).encode("utf-8"), digest_size=12).hexdigest()


@dataclass
class HeartbeatPacing:
    key: str = ""
    checked_at: float = 0.0
    silences: int = 0
    group_ts: float = 0.0

    def blocked(self, key: str, now: float, interval_minutes: int) -> bool:
        if self.key != key or not self.silences:
            return False
        minutes = min(180, interval_minutes * (2 ** min(3, self.silences)))
        return 0 <= now - self.checked_at < minutes * 60

    def record(self, key: str, now: float, group_ts: float, silent: bool) -> None:
        self.silences = (self.silences + 1 if key == self.key else 1) if silent else 0
        self.key = key
        self.checked_at = now
        self.group_ts = max(self.group_ts, group_ts)
