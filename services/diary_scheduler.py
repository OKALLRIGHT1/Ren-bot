"""Schedule current and missed diaries on the existing application event loop."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path

from modules.json_state_store import JsonTaskStore
from modules.paths import data_path


class DiaryScheduler:
    """One writer, with the archived episode as the source of truth after a crash."""

    def __init__(self, diary, store, screen, logger, *, state_path: Path | None = None):
        self.diary = diary
        self.store = store
        self.screen = screen
        self.logger = logger
        self.journal = JsonTaskStore(state_path or data_path("diary_retries.json"))
        self.retries = self.journal.load()["tasks"]
        self.checked = set()
        self.checked_on = None

    async def tick(self, now: datetime, scheduled_time: str) -> bool:
        today = now.date()
        if self.checked_on != today:
            self.checked.clear()
            self.checked_on = today
        role = self.diary.get_active_character_context()[1] or "default_char"
        start = 0 if now.strftime("%H:%M") >= scheduled_time else 1
        for offset in range(start, 8):
            target = today - timedelta(days=offset)
            day = target.isoformat()
            key = f"{day}:{role}"
            retry = self.retries.get(key, {})
            if key in self.checked or retry.get("next_ts", 0) > now.timestamp():
                continue
            if self.diary.has_archive(day, role):
                self._finish(key)
                continue

            stats = self.store.get_daily_screen_stats(day) or {}
            report = str(stats.get("summary_text") or "").strip()
            if not offset and self.screen:
                report = self.screen.get_formatted_report().strip() or report
            if len(report) <= 10:
                if not await asyncio.to_thread(self.diary.has_owner_activity, day):
                    # Late activity can still arrive today. Recheck historical days tomorrow.
                    if offset:
                        self.checked.add(key)
                    else:
                        self.retries[key] = {"next_ts": now.timestamp() + 900}
                    continue
                report = ""
            if (self.diary.get_active_character_context()[1] or "default_char") != role:
                break
            self.logger.info("Generating diary for %s", day)
            try:
                await self.diary.summarize_day(
                    report, auto=True, target_date=target, raw_stats=stats if offset else None
                )
            except Exception:
                self.logger.exception("Diary generation failed for %s", day)
            if self.diary.has_archive(day, role):
                self._finish(key)
                self.logger.info("Diary archived for %s", day)
            else:
                failures = retry.get("failures", 0) + 1
                delay = (15, 60, 24 * 60)[min(failures - 1, 2)]
                self.retries[key] = {
                    "failures": failures,
                    "next_ts": now.timestamp() + delay * 60,
                    "updated_at": now.isoformat(),
                }
                self._save()
                self.logger.warning("Diary %s pending, retry in %s min", day, delay)
            # Space out missed days instead of starting a burst of model requests.
            break
        return f"{today.isoformat()}:{role}" in self.checked

    def _finish(self, key: str) -> None:
        self.checked.add(key)
        if self.retries.pop(key, None) is not None:
            self._save()

    def _save(self) -> None:
        cutoff = (self.checked_on - timedelta(days=7)).isoformat()
        self.retries = {k: v for k, v in self.retries.items() if k[:10] >= cutoff}
        if not self.journal.save({"tasks": self.retries}):
            self.logger.warning("Diary retry state is only available in memory")
