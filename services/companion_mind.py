"""Role mood, affect and daily scenes. Heartbeat names remain import-compatible."""
from __future__ import annotations

import json
import random
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from modules.paths import data_path
from services.heartbeat import (
    CompanionSettings,
    HeartbeatDecision,
    HeartbeatEngine,
    is_in_quiet_hours,
    load_companion_settings,
    save_companion_settings,
)


_INNER_LIFE_POOL: Dict[str, List[str]] = {
    "morning": [
        "刚醒透没多久，手边像刚泡了杯温水，精神还算清爽",
        "看着新一天刚开始，心情挺平和",
    ],
    "daytime": [
        "刚安静待了一会儿，随手翻了翻之前的聊天印象",
        "注意力在线，正安静陪在旁边",
    ],
    "evening": [
        "傍晚松快下来了，语气比白天更柔和一点",
        "刚听了一小段舒缓的旋律，整个人很放松",
    ],
    "late_night": [
        "夜深了稍微有点微困，说话轻声细语的",
        "夜里很安静，有点惦记对方怎么还没休息",
    ],
}

_EMO_VALENCE_AROUSAL: Dict[str, tuple[float, float]] = {
    "happy": (0.65, 0.65),
    "shy": (0.45, 0.55),
    "flustered": (0.20, 0.70),
    "gentle": (0.50, 0.35),
    "neutral": (0.10, 0.35),
    "think": (0.05, 0.45),
    "confused": (-0.10, 0.50),
    "sad": (-0.50, 0.30),
    "angry": (-0.60, 0.75),
}


@dataclass
class AffectiveSnapshot:
    valence: float = 0.15       # -1.0 (down) .. +1.0 (warm/happy)
    arousal: float = 0.35       # 0.0 (sleepy/calm) .. 1.0 (animated)
    energy: float = 0.80        # 0.15 .. 1.0
    closeness: float = 0.55     # 0.20 .. 1.0
    emotion: str = "neutral"
    inner_note: str = ""
    inner_note_period: str = ""
    scene_date: str = ""
    daily_scenes: Dict[str, Dict[str, str]] = field(default_factory=dict)
    updated_ts: float = 0.0


class CompanionMind:
    """Persistent continuous affective state + lightweight 'Inner Life' slice."""

    def __init__(self, *, state_path: Optional[Path] = None) -> None:
        self.state_path = Path(state_path or data_path("companion_mind_state.json"))
        self._lock = threading.RLock()
        self.state = AffectiveSnapshot(updated_ts=time.time())
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self.state_path.exists():
                return
            try:
                raw = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.state = AffectiveSnapshot(
                        valence=max(-1.0, min(1.0, float(raw.get("valence", 0.15)))),
                        arousal=max(0.0, min(1.0, float(raw.get("arousal", 0.35)))),
                        energy=max(0.15, min(1.0, float(raw.get("energy", 0.80)))),
                        closeness=max(0.20, min(1.0, float(raw.get("closeness", 0.55)))),
                        emotion=str(raw.get("emotion") or "neutral"),
                        inner_note=str(raw.get("inner_note") or ""),
                        scene_date=str(raw.get("scene_date") or ""),
                        daily_scenes=raw["daily_scenes"] if isinstance(raw.get("daily_scenes"), dict) else {},
                        inner_note_period=str(raw.get("inner_note_period") or ""),
                        updated_ts=float(raw.get("updated_ts") or time.time()),
                    )
            except Exception:
                pass

    def _save(self) -> None:
        with self._lock:
            try:
                self.state_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.state_path.with_suffix(".tmp")
                tmp.write_text(
                    json.dumps(asdict(self.state), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                tmp.replace(self.state_path)
            except Exception:
                pass

    @staticmethod
    def _period_bucket(now: Optional[datetime] = None) -> str:
        h = (now or datetime.now()).hour
        if 5 <= h < 10:
            return "morning"
        if 10 <= h < 18:
            return "daytime"
        if 18 <= h < 23:
            return "evening"
        return "late_night"

    def refresh_natural_drift(self, now: Optional[datetime] = None) -> AffectiveSnapshot:
        dt = now or datetime.now()
        now_ts = dt.timestamp()
        with self._lock:
            elapsed_hours = max(0.0, (now_ts - float(self.state.updated_ts or now_ts)) / 3600.0)
            # Slow multi-hour half-life drift instead of 5-minute hard wipe
            decay = 0.5 ** (elapsed_hours / 3.0) if elapsed_hours > 0 else 1.0
            self.state.valence = 0.12 + (self.state.valence - 0.12) * decay
            self.state.arousal = 0.35 + (self.state.arousal - 0.35) * decay

            bucket = self._period_bucket(dt)
            if bucket == "late_night":
                target_energy = 0.42
            elif bucket == "morning":
                target_energy = 0.75
            elif bucket == "evening":
                target_energy = 0.68
            else:
                target_energy = 0.85
            self.state.energy = round(self.state.energy * 0.65 + target_energy * 0.35, 2)

            if self.state.inner_note_period != bucket or not self.state.inner_note:
                candidates = _INNER_LIFE_POOL.get(bucket, _INNER_LIFE_POOL["daytime"])
                self.state.inner_note = random.choice(candidates)
                self.state.inner_note_period = bucket

            self.state.updated_ts = now_ts
            return self.state

    def on_turn_completed(
        self, *, user_text: str, reply_text: str, reply_emotion: str
    ) -> AffectiveSnapshot:
        del user_text, reply_text
        emo = str(reply_emotion or "neutral").strip().lower()
        target_v, target_a = _EMO_VALENCE_AROUSAL.get(emo, (0.10, 0.35))
        with self._lock:
            self.refresh_natural_drift()
            # Smooth momentum blend
            self.state.valence = round(max(-1.0, min(1.0, self.state.valence * 0.65 + target_v * 0.35)), 3)
            self.state.arousal = round(max(0.0, min(1.0, self.state.arousal * 0.60 + target_a * 0.40)), 3)
            self.state.closeness = round(min(1.0, self.state.closeness + 0.008), 3)
            self.state.emotion = emo
            self.state.updated_ts = time.time()
            self._save()
            return self.state

    def scenes_for(self, character_id: str, now: datetime) -> Dict[str, str]:
        with self._lock:
            if self.state.scene_date != now.date().isoformat():
                return {}
            return dict(self.state.daily_scenes.get(character_id or "default") or {})

    def remember_scenes(self, character_id: str, now: datetime, scenes: Any) -> None:
        if not isinstance(scenes, dict):
            return
        cleaned = {k: scenes[k].strip()[:100] for k in _INNER_LIFE_POOL
                   if isinstance(scenes.get(k), str) and scenes[k].strip()}
        if len(cleaned) != len(_INNER_LIFE_POOL):
            return
        with self._lock:
            day = now.date().isoformat()
            if self.state.scene_date != day:
                self.state.daily_scenes.clear()
                self.state.scene_date = day
            self.state.daily_scenes[character_id or "default"] = cleaned
            self._save()

    def render_state_for_prompt(self, *, user_text: str = "", character_id: str = "default",
                                now: Optional[datetime] = None) -> str:
        del user_text
        dt = now or datetime.now()
        snap = self.refresh_natural_drift(dt)
        scenes = self.scenes_for(character_id, dt)
        period = self._period_bucket(dt)
        scene = scenes.get(period, snap.inner_note)
        previous = {"daytime": "morning", "evening": "daytime", "late_night": "evening"}.get(period)
        earlier = scenes.get(previous, "") if previous and dt.hour >= 5 else ""
        if earlier and earlier != scene:
            scene += f"。之前的小事是{earlier}。话题相关时才接着聊，这是你自己的经历"
        if snap.valence >= 0.45:
            mood_desc = "心情偏愉悦温和"
        elif snap.valence <= -0.25:
            mood_desc = "语气偏心疼/低缓"
        else:
            mood_desc = "心情平稳自然"

        if snap.energy <= 0.50:
            energy_desc = "略微有点困倦放松，句子偏轻短"
        elif snap.arousal >= 0.60:
            energy_desc = "精神挺足，反应轻快"
        else:
            energy_desc = "节奏舒缓"

        return f"你的当下状态：{mood_desc}，{energy_desc}（{scene}）。"
