"""Companion Mind (Continuous Affective State + Inner Life) & Autonomous Heartbeat Engine."""

from __future__ import annotations

import asyncio
import json
import random
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

import config
from modules.paths import data_path
from modules.runtime_settings import (
    load_runtime_settings,
    runtime_settings_revision,
    update_runtime_settings,
)


@dataclass(frozen=True)
class CompanionSettings:
    heartbeat_enabled: bool = True
    heartbeat_desktop_enabled: bool = True
    heartbeat_qq_fallback_enabled: bool = True
    heartbeat_qq_owner_id: str = ""
    heartbeat_away_minutes: int = 15
    heartbeat_interval_minutes: int = 25
    heartbeat_daily_cap: int = 3
    heartbeat_min_cooldown_minutes: int = 90
    heartbeat_quiet_hours_enabled: bool = True
    heartbeat_quiet_start_hour: int = 23
    heartbeat_quiet_end_hour: int = 8
    sleep_time_consolidation_enabled: bool = True


def _clamp_int(val: Any, default: int, lo: int, hi: int) -> int:
    try:
        parsed = int(val)
    except (TypeError, ValueError):
        parsed = int(default)
    return max(lo, min(hi, parsed))


def load_companion_settings(raw: Optional[Dict[str, Any]] = None) -> CompanionSettings:
    data = raw if isinstance(raw, dict) else load_runtime_settings()
    return CompanionSettings(
        heartbeat_enabled=bool(data.get("heartbeat_enabled", True)),
        heartbeat_desktop_enabled=bool(data.get("heartbeat_desktop_enabled", True)),
        heartbeat_qq_fallback_enabled=bool(data.get("heartbeat_qq_fallback_enabled", True)),
        heartbeat_qq_owner_id=str(data.get("heartbeat_qq_owner_id") or "").strip(),
        heartbeat_away_minutes=_clamp_int(data.get("heartbeat_away_minutes"), 15, 3, 180),
        heartbeat_interval_minutes=_clamp_int(data.get("heartbeat_interval_minutes"), 25, 5, 180),
        heartbeat_daily_cap=_clamp_int(data.get("heartbeat_daily_cap"), 3, 1, 15),
        heartbeat_min_cooldown_minutes=_clamp_int(
            data.get("heartbeat_min_cooldown_minutes"), 90, 15, 720
        ),
        heartbeat_quiet_hours_enabled=bool(data.get("heartbeat_quiet_hours_enabled", True)),
        heartbeat_quiet_start_hour=_clamp_int(data.get("heartbeat_quiet_start_hour"), 23, 0, 23),
        heartbeat_quiet_end_hour=_clamp_int(data.get("heartbeat_quiet_end_hour"), 8, 0, 23),
        sleep_time_consolidation_enabled=bool(
            data.get("sleep_time_consolidation_enabled", True)
        ),
    )


def save_companion_settings(patch: Dict[str, Any]) -> CompanionSettings:
    normalized_patch = dict(patch or {})
    updated = update_runtime_settings(normalized_patch)
    return load_companion_settings(updated)


def is_in_quiet_hours(hour: int, cfg: CompanionSettings) -> bool:
    if not cfg.heartbeat_quiet_hours_enabled:
        return False
    start = int(cfg.heartbeat_quiet_start_hour) % 24
    end = int(cfg.heartbeat_quiet_end_hour) % 24
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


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
        scene = self.scenes_for(character_id, dt).get(self._period_bucket(dt), snap.inner_note)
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


@dataclass
class HeartbeatDecision:
    should_speak: bool
    channel: str = ""       # "desktop" | "qq_private" | ""
    message: str = ""
    emotion: str = "gentle"
    reason: str = ""
    loop_id: str = ""


class HeartbeatEngine:
    """Autonomous background companion impulse + Sleep-Time memory scheduler."""

    def __init__(
        self,
        *,
        mind: CompanionMind,
        smart_memory: Any,
        character_context_getter: Callable[[], tuple[str, str, str]],
        is_desktop_online_fn: Callable[[], bool],
        last_user_active_ts_getter: Callable[[], float],
        last_desktop_active_ts_getter: Optional[Callable[[], float]] = None,
        weather_getter: Optional[Callable[[], Awaitable[str]]] = None,
        recent_screen_summary_getter: Optional[Callable[[], str]] = None,
        recent_group_summary_getter: Optional[Callable[[], Any]] = None,
        deliver_desktop_fn: Optional[Callable[[str, str], Awaitable[bool]]] = None,
        deliver_qq_private_fn: Optional[Callable[[str, str, str], Awaitable[bool]]] = None,
        record_proactive_memory_fn: Optional[Callable[[str, str, str], Awaitable[None]]] = None,
        llm_async_fn: Optional[Callable[..., Awaitable[str]]] = None,
        state_path: Optional[Path] = None,
        logger: Any = None,
    ) -> None:
        self.mind = mind
        self.smart_memory = smart_memory
        self.character_context_getter = character_context_getter
        self.is_desktop_online_fn = is_desktop_online_fn
        self.last_user_active_ts_getter = last_user_active_ts_getter
        self.last_desktop_active_ts_getter = last_desktop_active_ts_getter or last_user_active_ts_getter
        self.weather_getter = weather_getter
        self.recent_screen_summary_getter = recent_screen_summary_getter
        self.recent_group_summary_getter = recent_group_summary_getter
        self.deliver_desktop_fn = deliver_desktop_fn
        self.deliver_qq_private_fn = deliver_qq_private_fn
        self.record_proactive_memory_fn = record_proactive_memory_fn
        self.llm_async_fn = llm_async_fn
        self.state_path = Path(state_path or data_path("heartbeat_runtime_state.json"))
        self.logger = logger

        self._settings_rev = -1
        self._cached_settings: CompanionSettings = load_companion_settings()
        self._task: Optional[asyncio.Task] = None
        self._stopping = False
        self._last_evaluated_group_ts: float = 0.0

        self.last_evaluation_ts = 0.0
        self.last_decision_reason = ""
        self.last_proactive_ts: float = 0.0
        self.proactive_day: str = ""
        self.proactive_count_today: int = 0
        self._load_state()

    def _load_state(self) -> None:
        if not self.state_path.exists():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self.last_evaluation_ts = float(raw.get("last_evaluation_ts") or 0.0)
                self.last_decision_reason = str(raw.get("last_decision_reason") or "")
                self.last_proactive_ts = float(raw.get("last_proactive_ts") or 0.0)
                self.proactive_day = str(raw.get("proactive_day") or "")
                self.proactive_count_today = int(raw.get("proactive_count_today") or 0)
        except Exception:
            pass

    def _save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(
                    {
                        "last_evaluation_ts": self.last_evaluation_ts,
                        "last_decision_reason": self.last_decision_reason,
                        "last_proactive_ts": self.last_proactive_ts,
                        "proactive_day": self.proactive_day,
                        "proactive_count_today": self.proactive_count_today,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            tmp.replace(self.state_path)
        except Exception:
            pass

    def get_settings(self) -> CompanionSettings:
        rev = runtime_settings_revision()
        if rev != self._settings_rev:
            self._cached_settings = load_companion_settings()
            self._settings_rev = rev
        return self._cached_settings

    def resolve_owner_qq_id(self, cfg: Optional[CompanionSettings] = None) -> str:
        settings = cfg or self.get_settings()
        if settings.heartbeat_qq_owner_id:
            return settings.heartbeat_qq_owner_id
        rt = load_runtime_settings()
        rt_owners = rt.get("napcat_owner_user_ids")
        if isinstance(rt_owners, list) and rt_owners:
            first = str(rt_owners[0] or "").strip()
            if first:
                return first
        elif isinstance(rt_owners, str) and rt_owners.strip():
            first = rt_owners.replace(";", ",").split(",")[0].strip()
            if first:
                return first
        try:
            from config import NAPCAT_OWNER_USER_IDS

            if NAPCAT_OWNER_USER_IDS:
                return str(NAPCAT_OWNER_USER_IDS[0] or "").strip()
        except Exception:
            pass
        return ""

    def resolve_target_channel(
        self, cfg: Optional[CompanionSettings] = None, *, now_ts: Optional[float] = None
    ) -> str:
        settings = cfg or self.get_settings()
        now_val = time.time() if now_ts is None else float(now_ts)
        last_desktop_active = float(self.last_desktop_active_ts_getter() or 0.0)
        idle_minutes = (now_val - last_desktop_active) / 60.0 if last_desktop_active > 0 else 9999.0
        desktop_online = bool(self.is_desktop_online_fn())
        user_at_desk = desktop_online and idle_minutes < float(settings.heartbeat_away_minutes)

        if user_at_desk and settings.heartbeat_desktop_enabled:
            return "desktop"
        if not user_at_desk and settings.heartbeat_qq_fallback_enabled:
            if self.resolve_owner_qq_id(settings):
                return "qq_private"
        # Fallback if desktop is online, QQ fallback is off, and desktop is enabled
        if desktop_online and settings.heartbeat_desktop_enabled and not settings.heartbeat_qq_fallback_enabled:
            return "desktop"
        return ""

    def start(self, loop: Optional[asyncio.AbstractEventLoop] = None) -> None:
        self._stopping = False
        if self._task is not None and not self._task.done():
            return
        target_loop = loop or asyncio.get_running_loop()
        self._task = target_loop.create_task(self._run_loop())

    async def stop(self) -> None:
        self._stopping = True
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def _run_loop(self) -> None:
        last_evaluation = time.monotonic()
        while not self._stopping:
            cfg = self.get_settings()
            due_at = last_evaluation + cfg.heartbeat_interval_minutes * 60
            await asyncio.sleep(max(0.0, min(300.0, due_at - time.monotonic())))
            if self._stopping:
                break

            cfg = self.get_settings()
            # 1. Opportunistic Sleep-Time Memory Consolidation when idle
            if cfg.sleep_time_consolidation_enabled and self.smart_memory is not None:
                try:
                    if self.smart_memory.should_run_sleep_consolidation():
                        await self.smart_memory.run_sleep_consolidation()
                except Exception as exc:
                    if self.logger:
                        self.logger.debug(f"[Heartbeat] sleep consolidation skipped: {exc}")

            # 2. Periodic Heartbeat Evaluation
            now = time.monotonic()
            if now - last_evaluation < cfg.heartbeat_interval_minutes * 60:
                continue
            last_evaluation = now
            try:
                decision = await self.evaluate_and_maybe_speak()
                self.last_decision_reason = decision.reason
            except Exception as exc:
                self.last_decision_reason = "evaluation_error"
                if self.logger:
                    self.logger.warning(f"[Heartbeat] tick error: {exc}")
            finally:
                self.last_evaluation_ts = time.time()
                self._save_state()

    async def evaluate_and_maybe_speak(
        self,
        *,
        force: bool = False,
        now: Optional[datetime] = None,
    ) -> HeartbeatDecision:
        cfg = self.get_settings()
        dt = now or datetime.now()
        now_ts = dt.timestamp()
        today_str = dt.date().isoformat()

        if self.proactive_day != today_str:
            self.proactive_day = today_str
            self.proactive_count_today = 0

        if not force:
            if config.DND_MODE:
                return HeartbeatDecision(False, reason="dnd")
            if not cfg.heartbeat_enabled:
                return HeartbeatDecision(False, reason="disabled")
            if is_in_quiet_hours(dt.hour, cfg):
                return HeartbeatDecision(False, reason="quiet_hours")
            if self.proactive_count_today >= cfg.heartbeat_daily_cap:
                return HeartbeatDecision(False, reason="daily_cap_reached")
            if (
                self.last_proactive_ts > 0
                and (now_ts - self.last_proactive_ts) < cfg.heartbeat_min_cooldown_minutes * 60.0
            ):
                return HeartbeatDecision(False, reason="cooldown")
            last_chat = float(self.last_user_active_ts_getter() or 0.0)
            if last_chat > 0 and (now_ts - last_chat) < 12 * 60.0:
                # Never interrupt while user was just chatting <12 mins ago
                return HeartbeatDecision(False, reason="recently_chatting")

        target_channel = self.resolve_target_channel(cfg, now_ts=now_ts)
        if not target_channel:
            return HeartbeatDecision(False, reason="no_target_channel")

        char_name, char_id, char_prompt = self.character_context_getter()
        due_loops = (
            self.smart_memory.get_due_open_loops(
                person_id="owner", character_id=char_id or "default", now_ts=now_ts
            )
            if self.smart_memory is not None
            else []
        )
        screen_summary = ""
        if target_channel == "desktop" and callable(self.recent_screen_summary_getter):
            try:
                screen_summary = str(self.recent_screen_summary_getter() or "").strip()
            except Exception:
                screen_summary = ""

        group_summary = ""
        group_latest_ts = 0.0
        if callable(self.recent_group_summary_getter):
            try:
                raw_grp = self.recent_group_summary_getter()
                if isinstance(raw_grp, tuple) and len(raw_grp) >= 2:
                    group_summary = str(raw_grp[0] or "").strip()
                    group_latest_ts = float(raw_grp[1] or 0.0)
                else:
                    group_summary = str(raw_grp or "").strip()
                    group_latest_ts = now_ts if group_summary else 0.0
            except Exception:
                group_summary = ""
                group_latest_ts = 0.0
        has_new_group_activity = bool(group_summary) and (
            group_latest_ts > self._last_evaluated_group_ts
        )

        last_chat = float(self.last_user_active_ts_getter() or 0.0)
        hours_since_chat = (now_ts - last_chat) / 3600.0 if last_chat > 0 else 6.0

        first_check_in = self.proactive_count_today == 0 and last_chat > 0 and hours_since_chat >= 3.5

        # Fast local gate: don't even call LLM if there's no due open loop, no notable screen/new group state, and <4h since last chat
        if (
            not force
            and not due_loops
            and not screen_summary
            and not has_new_group_activity
            and not first_check_in
            and hours_since_chat < 4.0
        ):
            return HeartbeatDecision(False, channel=target_channel, reason="nothing_notable")

        if group_latest_ts > self._last_evaluated_group_ts:
            self._last_evaluated_group_ts = group_latest_ts

        llm_fn = self.llm_async_fn
        if llm_fn is None:
            from modules.llm import achat_with_ai

            llm_fn = achat_with_ai

        core_mem = (
            self.smart_memory.render_core_memory_block("owner", char_id or "default")
            if self.smart_memory is not None
            else ""
        )
        affect_line = self.mind.render_state_for_prompt(character_id=char_id, now=dt)
        scenes_request = ""
        if not self.mind.scenes_for(char_id, dt):
            weather = ""
            if self.weather_getter is not None:
                try:
                    weather = await asyncio.wait_for(self.weather_getter(), timeout=2.0)
                except Exception as exc:
                    if self.logger:
                        self.logger.debug("[Heartbeat] Weather unavailable: %s", exc)
            scenes_request = (
                f"星期{'一二三四五六日'[dt.weekday()]}。在 JSON 中增加 day_scenes 对象，键为 morning、"
                "daytime、evening、late_night，各写一句符合角色人设的日常小事。它们属于角色，"
                "不要编造用户的经历。即使选择 SILENT 也请提供。"
                + (f"实况天气供参考：{weather[:120]}。" if weather else "当天没有实况天气资料。")
            )
        due_desc = (
            "\n".join(f"- [id={lp.id}] {lp.topic}" for lp in due_loops[:3])
            if due_loops
            else "无特定到期挂念"
        )
        channel_hint = (
            "Master 当前在电脑前（桌面气泡+语音）"
            if target_channel == "desktop"
            else "Master 当前不在电脑前（将通过 QQ 私聊发给 Master）"
        )

        if target_channel == "qq_private":
            last_desktop = float(self.last_desktop_active_ts_getter() or 0.0)
            away_minutes = int((now_ts - last_desktop) / 60) if last_desktop else 0
            if 0 < away_minutes <= 240:
                channel_hint += f"，桌面上次活跃约在 {away_minutes} 分钟前"

        eval_prompt = (
            f"你是角色「{char_name or '怜'}」的自主心跳决策器。请判断是否要在此时主动跟 Master 搭一句话（直接叫 Master，不要翻译成中文）。\n"
            "原则：宁缺毋滥！如果没有自然的由头（如到期的挂念事项、深夜还在忙、或好几个小时没动静想自然问候），请选择 SILENT。\n"
            "如果选择 SPEAK，只说 1~2 句非常自然、简短、符合角色性格的日常话（严禁客服腔、严禁说“系统提醒”）。\n"
            '严格只输出 JSON：{"action":"SILENT"|"SPEAK","emotion":"gentle|happy|shy|sad|neutral","loop_id":"若回应某条挂念则填id否则空","message":"要发的话"}\n\n'
            f"【角色人设摘录】\n{str(char_prompt or '')[:350]}\n\n"
            f"【当前时间与投递渠道】{dt.strftime('%Y-%m-%d %H:%M')} · {channel_hint} · 距上次聊天约 {hours_since_chat:.1f} 小时\n"
            f"【{affect_line}】\n"
            + (scenes_request + "\n" if scenes_request else "")
            + ("今天还没有主动搭话，可以用当前时段的小事或一件到期挂念轻轻问候。\n" if first_check_in else "")
            + f"【到期挂念清单】\n{due_desc}\n"
            + (f"【桌面近期画面线索】\n{screen_summary[:240]}\n" if screen_summary else "")
            + (
                f"【近期群聊旁听动态（仅供参考；回复仍只发给 Master 桌面或私聊，绝不发到群里）】\n{group_summary[:480]}\n"
                if group_summary
                else ""
            )
            + (f"【共同记忆摘要】\n{core_mem[:350]}\n" if core_mem else "")
        )

        raw = await llm_fn(
            [{"role": "user", "content": eval_prompt}],
            task_type="summary",
            caller="heartbeat_eval",
            timeout_sec=18.0,
        )
        match = re.search(r"\{[\s\S]*\}", str(raw or ""))
        if not match:
            return HeartbeatDecision(False, channel=target_channel, reason="invalid_json")
        try:
            data = json.loads(match.group(0))
        except Exception:
            return HeartbeatDecision(False, channel=target_channel, reason="invalid_json")

        if scenes_request:
            self.mind.remember_scenes(char_id, dt, data.get("day_scenes"))
        action = str(data.get("action") or "SILENT").strip().upper()
        message = str(data.get("message") or "").strip()
        emotion = str(data.get("emotion") or "gentle").strip().lower() or "gentle"
        loop_id = str(data.get("loop_id") or "").strip()

        if action != "SPEAK" or not message:
            return HeartbeatDecision(False, channel=target_channel, reason="model_chose_silent")

        if not force:
            if config.DND_MODE:
                return HeartbeatDecision(False, channel=target_channel, reason="dnd")
            fresh_cfg = self.get_settings()
            if not fresh_cfg.heartbeat_enabled:
                return HeartbeatDecision(False, channel=target_channel, reason="disabled")
            check_dt = datetime.now() if now is None else now
            if is_in_quiet_hours(check_dt.hour, fresh_cfg):
                return HeartbeatDecision(False, channel=target_channel, reason="quiet_hours")
            if self.resolve_target_channel(fresh_cfg, now_ts=check_dt.timestamp()) != target_channel:
                return HeartbeatDecision(False, reason="channel_changed")
            cfg = fresh_cfg
            fresh_last_chat = float(self.last_user_active_ts_getter() or 0.0)
            if fresh_last_chat > 0 and (check_dt.timestamp() - fresh_last_chat) < 12 * 60.0:
                return HeartbeatDecision(False, channel=target_channel, reason="recently_chatting")

        delivered = False
        if target_channel == "desktop" and callable(self.deliver_desktop_fn):
            delivered = bool(await self.deliver_desktop_fn(message, emotion))
        elif target_channel == "qq_private" and callable(self.deliver_qq_private_fn):
            owner_qq = self.resolve_owner_qq_id(cfg)
            if owner_qq:
                delivered = bool(await self.deliver_qq_private_fn(owner_qq, message, emotion))

        if not delivered:
            return HeartbeatDecision(False, channel=target_channel, reason="delivery_failed")

        self.last_proactive_ts = now_ts
        self.proactive_count_today += 1
        self._save_state()

        if loop_id and any(lp.id == loop_id for lp in due_loops):
            self.smart_memory.mark_open_loop_notified(
                loop_id, person_id="owner", character_id=char_id or "default"
            )
        if callable(self.record_proactive_memory_fn):
            await self.record_proactive_memory_fn(target_channel, message, emotion)

        return HeartbeatDecision(
            should_speak=True,
            channel=target_channel,
            message=message,
            emotion=emotion,
            reason="spoken",
            loop_id=loop_id,
        )
