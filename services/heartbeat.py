"""Schedule proactive check-ins and memory consolidation, independently of mood state."""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Dict, Optional

import config
from modules.paths import data_path
from services.background_policy import HeartbeatPacing, activity_key, window_key
from services.desktop_presence import select_heartbeat_channel
from modules.runtime_settings import (
    load_runtime_settings,
    runtime_settings_revision,
    update_runtime_settings,
)


if TYPE_CHECKING:
    from services.companion_mind import CompanionMind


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


@dataclass
class HeartbeatDecision:
    should_speak: bool
    channel: str = ""       # "desktop" | "qq_private" | ""
    message: str = ""
    emotion: str = "gentle"
    reason: str = ""
    loop_id: str = ""


def _normalize_proactive_text(text: str) -> str:
    cleaned = str(text or "").strip().lower()
    cleaned = re.sub(r"^(?:master酱?|主人)[\s,，。…!！~～、:：]*", "", cleaned)
    return re.sub(r"[\s\W_]+", "", cleaned)


def _text_bigrams(text: str) -> set[str]:
    norm = _normalize_proactive_text(text)
    if not norm:
        return set()
    if len(norm) == 1:
        return {norm}
    return {norm[i : i + 2] for i in range(len(norm) - 1)}


def _proactive_similarity(a: str, b: str) -> float:
    na = _normalize_proactive_text(a)
    nb = _normalize_proactive_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ga = _text_bigrams(na)
    gb = _text_bigrams(nb)
    if not ga or not gb:
        return 0.0
    overlap = len(ga & gb)
    return (2.0 * overlap) / float(len(ga) + len(gb))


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
        self.pacing = HeartbeatPacing()

        self.last_evaluation_ts = 0.0
        self.last_decision_reason = ""
        self.last_proactive_ts: float = 0.0
        self.proactive_day: str = ""
        self.proactive_count_today: int = 0
        self.recent_proactive_messages: list[dict[str, Any]] = []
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
                saved = raw.get("pacing")
                if isinstance(saved, dict):
                    self.pacing = HeartbeatPacing(
                        key=str(saved.get("key") or ""),
                        checked_at=float(saved.get("checked_at") or 0),
                        silences=max(0, int(saved.get("silences") or 0)),
                        group_ts=float(saved.get("group_ts") or 0),
                    )
                recent = raw.get("recent_proactive_messages")
                if isinstance(recent, list):
                    self.recent_proactive_messages = [
                        {
                            "ts": float(item.get("ts") or 0.0),
                            "channel": str(item.get("channel") or ""),
                            "text": str(item.get("text") or "").strip()[:240],
                            "loop_id": str(item.get("loop_id") or ""),
                        }
                        for item in recent[-8:]
                        if isinstance(item, dict) and str(item.get("text") or "").strip()
                    ]
        except Exception:
            pass

    def _save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(
                    {
                        "pacing": asdict(self.pacing),
                        "last_evaluation_ts": self.last_evaluation_ts,
                        "last_decision_reason": self.last_decision_reason,
                        "last_proactive_ts": self.last_proactive_ts,
                        "proactive_day": self.proactive_day,
                        "proactive_count_today": self.proactive_count_today,
                        "recent_proactive_messages": self.recent_proactive_messages[-8:],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            tmp.replace(self.state_path)
        except Exception:
            pass

    def _recent_proactive_window(self, now_ts: float, *, max_age_hours: float = 72.0) -> list[dict[str, Any]]:
        cutoff = float(now_ts) - max_age_hours * 3600.0
        return [
            item
            for item in self.recent_proactive_messages
            if float(item.get("ts") or 0.0) >= cutoff and str(item.get("text") or "").strip()
        ]

    def _is_repetitive_proactive(self, message: str, now_ts: float) -> bool:
        candidate = str(message or "").strip()
        if not candidate:
            return False
        for item in self._recent_proactive_window(now_ts, max_age_hours=72.0):
            prev = str(item.get("text") or "").strip()
            if _proactive_similarity(candidate, prev) >= 0.42:
                return True
        return False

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
        return select_heartbeat_channel(
            online=self.is_desktop_online_fn(),
            last_active=float(self.last_desktop_active_ts_getter() or 0.0),
            now=time.time() if now_ts is None else float(now_ts),
            settings=settings,
            owner_qq=self.resolve_owner_qq_id(settings) if settings.heartbeat_qq_fallback_enabled else "",
        )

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
        # One timely follow-up is enough. Rotate by due time after delivery.
        due_loops = sorted(due_loops, key=lambda item: item.check_after_ts)[:1]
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
                    group_latest_ts = 0.0
            except Exception:
                group_summary = ""
                group_latest_ts = 0.0
        last_chat = float(self.last_user_active_ts_getter() or 0.0)
        hours_since_chat = (now_ts - last_chat) / 3600 if last_chat > 0 else 0.0
        first_check_in = self.proactive_count_today == 0 and hours_since_chat >= 3.5
        key = activity_key(
            today_str, char_id, target_channel, last_chat, window_key(screen_summary),
            group_latest_ts or group_summary, tuple(lp.id for lp in due_loops), first_check_in,
        )
        new_group = bool(group_summary) and (
            group_latest_ts > self.pacing.group_ts or (not group_latest_ts and key != self.pacing.key)
        )
        if not force:
            if self.pacing.blocked(key, now_ts, cfg.heartbeat_interval_minutes):
                return HeartbeatDecision(False, channel=target_channel, reason="silence_backoff")
            if not (due_loops or screen_summary or new_group or first_check_in or hours_since_chat >= 4):
                # With no known chat, allow one daily scene preparation, not an invented six-hour absence.
                if last_chat or self.mind.scenes_for(char_id, dt) or self.pacing.key == key:
                    return HeartbeatDecision(False, channel=target_channel, reason="nothing_notable")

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
                "daytime、evening、late_night，各写一句符合角色人设的日常小事。让其中一件在稍晚的时段自然有个后续。它们属于角色，"
                "不要编造用户的经历。即使选择 SILENT 也请提供。"
                + (f"实况天气供参考：{weather[:120]}。" if weather else "当天没有实况天气资料。")
            )
        # The full owner block can include future reminders. Only the due
        # item below may seed proactive contact.
        core_mem = (core_mem or "").split("【心里记挂的事】", 1)[0]
        due_desc = (
            "\n".join(f"- [id={lp.id}] {lp.topic}" for lp in due_loops)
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

        recent_sent = self._recent_proactive_window(now_ts, max_age_hours=72.0)
        recent_sent_desc = (
            "\n".join(
                f"- ({datetime.fromtimestamp(float(item['ts'])).strftime('%m-%d %H:%M')}) {item['text']}"
                for item in recent_sent[-5:]
            )
            if recent_sent
            else ""
        )

        chat_age = f"距上次聊天约 {hours_since_chat:.1f} 小时" if last_chat else "上次聊天时间未知"
        eval_prompt = (
            f"你是角色「{char_name or '怜'}」的自主心跳决策器。请判断是否要在此时主动跟 Master 搭一句话（直接叫 Master，不要翻译成中文）。\n"
            "原则：宁缺毋滥！如果没有自然的由头（如到期的挂念事项、深夜还在忙、或好几个小时没动静想自然问候），请选择 SILENT。\n"
            "防复读硬规则：绝对不要重复【近期已发过的主动搭话】里已经提过或问过的旧事、主题或相似句式！如果除了已经问过的旧事之外没有新的自然话题，直接输出 SILENT。\n"
            "若对方已经交代结果或没有回应上次追问，就别再追问。不要把窗口标题、私聊或群聊原文带到另一个渠道。如果选择 SPEAK，只说 1~2 句非常自然、简短、符合角色性格的日常话（严禁客服腔、严禁说“系统提醒”）。\n"
            '严格只输出 JSON：{"action":"SILENT"|"SPEAK","emotion":"gentle|happy|shy|sad|neutral","loop_id":"若回应某条挂念则填id否则空","message":"要发的话"}\n\n'
            f"【角色人设摘录】\n{str(char_prompt or '')[:350]}\n\n"
            f"【当前时间与投递渠道】{dt.strftime('%Y-%m-%d %H:%M')} · {channel_hint} · {chat_age}\n"
            f"【{affect_line}】\n"
            + (scenes_request + "\n" if scenes_request else "")
            + ("今天还没有主动搭话，可以用当前时段的小事或一件到期挂念轻轻问候。\n" if first_check_in else "")
            + f"【到期挂念清单】\n{due_desc}\n"
            + (
                f"【近期已发过的主动搭话（严禁重复这些内容或旧话题）】\n{recent_sent_desc}\n"
                if recent_sent_desc
                else ""
            )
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
            task_type="heartbeat_eval",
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
            self.pacing.record(key, now_ts, group_latest_ts, silent=True)
            return HeartbeatDecision(False, channel=target_channel, reason="model_chose_silent")

        if not force and self._is_repetitive_proactive(message, now_ts):
            self.pacing.record(key, now_ts, group_latest_ts, silent=True)
            if self.logger:
                self.logger.info(f"[Heartbeat] 拦截重复主动话题: {message[:60]}")
            return HeartbeatDecision(False, channel=target_channel, reason="repetitive_topic")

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

        self.pacing.record(key, now_ts, group_latest_ts, silent=False)
        self.last_proactive_ts = now_ts
        self.proactive_count_today += 1
        self.recent_proactive_messages.append(
            {
                "ts": now_ts,
                "channel": target_channel,
                "text": message[:240],
                "loop_id": loop_id,
            }
        )
        self.recent_proactive_messages = self.recent_proactive_messages[-8:]
        self._save_state()

        if self.smart_memory is not None and due_loops:
            notified_ids: set[str] = set()
            if loop_id and any(lp.id == loop_id for lp in due_loops):
                notified_ids.add(loop_id)
            for lp in due_loops:
                if lp.id not in notified_ids and _proactive_similarity(message, lp.topic) >= 0.30:
                    notified_ids.add(lp.id)
            for lid in notified_ids:
                self.smart_memory.mark_open_loop_notified(
                    lid, person_id="owner", character_id=char_id or "default"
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
