from __future__ import annotations

import asyncio
import base64
from collections import deque
import json
import mimetypes
import os
import random
import re
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Deque, Dict, List, Optional, Tuple
from urllib import error, request

from .tracking import onebot_action_success

try:
    from config import (
        NAPCAT_ALLOW_GROUP,
        NAPCAT_ALLOW_PRIVATE,
        NAPCAT_API_BASE,
        NAPCAT_API_TOKEN,
        NAPCAT_GROUP_REQUIRE_AT,
        NAPCAT_REPLY_ENABLED,
    )
except Exception:
    NAPCAT_ALLOW_GROUP = False
    NAPCAT_ALLOW_PRIVATE = True
    NAPCAT_API_BASE = "http://127.0.0.1:3000"
    NAPCAT_API_TOKEN = ""
    NAPCAT_GROUP_REQUIRE_AT = True
    NAPCAT_REPLY_ENABLED = True

try:
    from config import NAPCAT_OWNER_USER_IDS
except Exception:
    NAPCAT_OWNER_USER_IDS = []

try:
    from config import NAPCAT_OWNER_LABEL
except Exception:
    NAPCAT_OWNER_LABEL = "主人"


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ALLOWED_FILE_ROOTS = (
    PROJECT_ROOT / "audio_cache",
    PROJECT_ROOT / "temp_audio",
    PROJECT_ROOT / "data" / "outbound",
    PROJECT_ROOT / "data" / "qq_file_browser",
    PROJECT_ROOT / "plugins" / "meme_pack" / "assets",
)

try:
    from config import NAPCAT_IMAGE_VISION_ENABLED
except Exception:
    NAPCAT_IMAGE_VISION_ENABLED = True

try:
    from config import NAPCAT_IMAGE_PROMPT
except Exception:
    NAPCAT_IMAGE_PROMPT = (
        "请客观详细描述这张QQ图片的内容，并提取其中可用于回复的关键信息。"
    )

from .base import BaseChatAdapter, ChatMessageEvent, ChatNoticeEvent
from .components import component, components_to_dicts
from services.chat_support.qq_card_links import extract_qq_card_links


OUTBOUND_SEND_ACTIONS = frozenset(
    {
        "send_group_msg",
        "send_private_msg",
        "send_group_forward_msg",
        "send_private_forward_msg",
    }
)

_LOCAL_PATH_ERROR_TOKENS = (
    "enoent",
    "no such file",
    "file not found",
    "not found",
    "invalid file",
    "invalid url",
    "file://",
    "download",
    "read file",
    "open file",
    "permission denied",
    "eacces",
    "不存在",
    "找不到文件",
    "无法读取",
    "路径",
)

_UNSUPPORTED_ACTION_TOKENS = (
    "unknown action",
    "not supported",
    "unsupported",
    "invalid action",
    "not found",
    "不支持",
    "未知",
    "404",
)


class NapCatOneBotAdapter(BaseChatAdapter):
    name = "napcat_qq"

    def __init__(
        self,
        *,
        api_base: str = NAPCAT_API_BASE,
        api_token: str = NAPCAT_API_TOKEN,
        reply_enabled: bool = NAPCAT_REPLY_ENABLED,
        allow_group: bool = NAPCAT_ALLOW_GROUP,
        allow_private: bool = NAPCAT_ALLOW_PRIVATE,
        group_require_at: bool = NAPCAT_GROUP_REQUIRE_AT,
        owner_user_ids: Optional[List[str]] = None,
        owner_label: str = NAPCAT_OWNER_LABEL,
        image_vision_enabled: bool = NAPCAT_IMAGE_VISION_ENABLED,
        image_prompt: str = NAPCAT_IMAGE_PROMPT,
        filter_mode: str = "off",
        user_whitelist: Optional[List[str]] = None,
        user_blacklist: Optional[List[str]] = None,
        group_whitelist: Optional[List[str]] = None,
        group_blacklist: Optional[List[str]] = None,
        group_no_at_keywords: Optional[List[str]] = None,
        passive_group_observer: Optional[Callable[[Dict[str, Any]], None]] = None,
        ws_action_sender: Optional[
            Callable[[str, Dict[str, Any], float], Awaitable[Dict[str, Any]]]
        ] = None,
        min_send_interval_sec: float = 0.65,
        send_jitter_max_sec: float = 0.35,
        group_rate_limit_count: int = 5,
        group_rate_limit_window_sec: float = 15.0,
        private_rate_limit_count: int = 8,
        private_rate_limit_window_sec: float = 15.0,
        global_rate_limit_count: int = 12,
        global_rate_limit_window_sec: float = 15.0,
        circuit_breaker_threshold: int = 3,
        circuit_breaker_cooldown_sec: float = 60.0,
        circuit_breaker_max_cooldown_sec: float = 300.0,
        history_cache_ttl_sec: float = 15.0,
        message_cache_ttl_sec: float = 120.0,
        forward_cache_ttl_sec: float = 180.0,
        input_status_cooldown_sec: float = 8.0,
        mark_read_cooldown_sec: float = 3.0,
        online_status_cooldown_sec: float = 30.0,
        media_send_timeout_sec: float = 20.0,
        clock_fn: Optional[Callable[[], float]] = None,
        sleep_fn: Optional[Callable[[float], Awaitable[None]]] = None,
        rng: Optional[random.Random] = None,
    ):
        self.api_base = str(api_base or "").rstrip("/")
        self.api_token = str(api_token or "").strip()
        self.reply_enabled = bool(reply_enabled)
        self.allow_group = bool(allow_group)
        self.allow_private = bool(allow_private)
        self.group_require_at = bool(group_require_at)
        raw_owner_ids = (
            owner_user_ids
            if isinstance(owner_user_ids, list)
            else NAPCAT_OWNER_USER_IDS
        )
        self.owner_user_ids = {
            str(item).strip() for item in (raw_owner_ids or []) if str(item).strip()
        }
        self.owner_label = str(owner_label or "主人").strip() or "主人"
        self.image_vision_enabled = bool(image_vision_enabled)
        self.image_prompt = (
            str(image_prompt or "").strip()
            or "请客观详细描述这张QQ图片的内容，并提取其中可用于回复的关键信息。"
        )
        self.filter_mode = str(filter_mode or "off").strip().lower()
        if self.filter_mode not in {"off", "whitelist", "blacklist"}:
            self.filter_mode = "off"
        self.user_whitelist = {
            str(item).strip() for item in (user_whitelist or []) if str(item).strip()
        }
        self.user_blacklist = {
            str(item).strip() for item in (user_blacklist or []) if str(item).strip()
        }
        self.group_whitelist = {
            str(item).strip() for item in (group_whitelist or []) if str(item).strip()
        }
        self.group_blacklist = {
            str(item).strip() for item in (group_blacklist or []) if str(item).strip()
        }
        self.group_no_at_keywords = [
            str(item).strip()
            for item in (group_no_at_keywords or [])
            if str(item).strip()
        ]
        self.passive_group_observer = passive_group_observer
        self.ws_action_sender = ws_action_sender
        self.allowed_file_roots = self._build_allowed_file_roots()

        # Anti-risk guardrails: outbound pacing, sliding-window throttling,
        # consecutive-failure circuit breaker, single-flight query cache, and
        # status-action cooldowns.
        self.min_send_interval_sec = max(0.0, float(min_send_interval_sec))
        self.send_jitter_max_sec = max(0.0, float(send_jitter_max_sec))
        self.group_rate_limit_count = max(0, int(group_rate_limit_count))
        self.group_rate_limit_window_sec = max(0.0, float(group_rate_limit_window_sec))
        self.private_rate_limit_count = max(0, int(private_rate_limit_count))
        self.private_rate_limit_window_sec = max(0.0, float(private_rate_limit_window_sec))
        self.global_rate_limit_count = max(0, int(global_rate_limit_count))
        self.global_rate_limit_window_sec = max(0.0, float(global_rate_limit_window_sec))
        self.circuit_breaker_threshold = max(0, int(circuit_breaker_threshold))
        self.circuit_breaker_cooldown_sec = max(0.0, float(circuit_breaker_cooldown_sec))
        self.circuit_breaker_max_cooldown_sec = max(
            self.circuit_breaker_cooldown_sec, float(circuit_breaker_max_cooldown_sec)
        )
        self.history_cache_ttl_sec = max(0.0, float(history_cache_ttl_sec))
        self.message_cache_ttl_sec = max(0.0, float(message_cache_ttl_sec))
        self.forward_cache_ttl_sec = max(0.0, float(forward_cache_ttl_sec))
        self.input_status_cooldown_sec = max(0.0, float(input_status_cooldown_sec))
        self.mark_read_cooldown_sec = max(0.0, float(mark_read_cooldown_sec))
        self.online_status_cooldown_sec = max(0.0, float(online_status_cooldown_sec))
        self.media_send_timeout_sec = max(5.0, float(media_send_timeout_sec))

        self._clock: Callable[[], float] = clock_fn or time.monotonic
        self._sleep: Callable[[float], Awaitable[None]] = sleep_fn or asyncio.sleep
        self._rng: random.Random = rng or random.Random()

        self._session_send_locks: Dict[Tuple[int, str], asyncio.Lock] = {}
        self._last_session_send_at: Dict[str, float] = {}
        self._session_send_times: Dict[str, Deque[float]] = {}
        self._global_send_times: Deque[float] = deque()

        self._consecutive_send_failures: int = 0
        self._circuit_open_until: float = 0.0
        self._circuit_trip_count: int = 0
        self._last_send_error: str = ""

        self._query_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        self._query_inflight: Dict[str, asyncio.Future] = {}
        self._query_cache_max_entries: int = 256
        self._preferred_history_action: Dict[str, Tuple[str, str]] = {}
        self._preferred_voice_variant: Optional[str] = None

        self._input_status_last_at: Dict[Tuple[str, int], float] = {}
        self._mark_read_last: Dict[str, Tuple[str, float]] = {}
        self._online_status_last: Optional[Tuple[Tuple[int, int, int], float]] = None

    def get_risk_guard_status(self) -> Dict[str, Any]:
        now = self._clock()
        remaining = max(0.0, self._circuit_open_until - now)
        return {
            "circuit_open": remaining > 0.0,
            "retry_after_sec": round(remaining, 2),
            "consecutive_send_failures": self._consecutive_send_failures,
            "circuit_trip_count": self._circuit_trip_count,
            "last_send_error": self._last_send_error,
            "cached_queries": len(self._query_cache),
        }

    def reset_risk_circuit(self) -> None:
        self._consecutive_send_failures = 0
        self._circuit_open_until = 0.0
        self._circuit_trip_count = 0
        self._last_send_error = ""

    @staticmethod
    def _extract_response_error_text(result: Any) -> str:
        if not isinstance(result, dict):
            return ""
        parts: List[str] = []
        for key in ("reason", "message", "wording", "body"):
            val = result.get(key)
            if val:
                parts.append(str(val))
        response = result.get("response")
        if isinstance(response, dict):
            for key in ("message", "wording", "msg", "error"):
                val = response.get(key)
                if val:
                    parts.append(str(val))
            data = response.get("data")
            if isinstance(data, dict):
                for key in ("message", "wording", "msg", "error"):
                    val = data.get(key)
                    if val:
                        parts.append(str(val))
        return " ".join(parts).strip().lower()

    def _is_upstream_business_rejection(self, result: Any) -> bool:
        if not isinstance(result, dict) or result.get("ok"):
            return False
        if self._ws_send_never_dispatched(result) or self._is_probable_ws_delivery(result):
            return False
        reason = str(result.get("reason") or "").strip().lower()
        if reason.startswith("retcode:") or reason.startswith("onebot_action_failed:"):
            return True
        response = result.get("response")
        if isinstance(response, dict):
            retcode = response.get("retcode")
            if isinstance(retcode, (int, float)) and int(retcode) != 0:
                return True
            if str(response.get("status") or "").strip().lower() == "failed":
                return True
        return False

    def _is_local_path_error(self, result: Any) -> bool:
        text = self._extract_response_error_text(result)
        if not text:
            return False
        return any(token in text for token in _LOCAL_PATH_ERROR_TOKENS)

    def _is_unsupported_action_error(self, result: Any) -> bool:
        text = self._extract_response_error_text(result)
        if not text:
            return False
        if any(token in text for token in _UNSUPPORTED_ACTION_TOKENS):
            return True
        if isinstance(result, dict):
            response = result.get("response")
            if isinstance(response, dict):
                retcode = response.get("retcode")
                if isinstance(retcode, (int, float)) and int(retcode) in {1404, 404}:
                    return True
        return False

    def _get_session_lock(self, session_key: str) -> asyncio.Lock:
        try:
            loop_id = id(asyncio.get_running_loop())
        except RuntimeError:
            loop_id = 0
        key = (loop_id, session_key)
        lock = self._session_send_locks.get(key)
        if lock is None:
            if len(self._session_send_locks) > 512:
                self._session_send_locks = {
                    k: v for k, v in self._session_send_locks.items() if k[0] == loop_id and v.locked()
                }
            lock = asyncio.Lock()
            self._session_send_locks[key] = lock
        return lock

    async def _acquire_outbound_slot(self, session_id: str, action: str) -> None:
        session_key = str(session_id or action or "default").strip() or "default"
        chat_type, _ = self._parse_session(session_id) if session_id else ("unknown", "")
        if chat_type == "group" or action in {"send_group_msg", "send_group_forward_msg"}:
            limit_count = self.group_rate_limit_count
            limit_window = self.group_rate_limit_window_sec
        else:
            limit_count = self.private_rate_limit_count
            limit_window = self.private_rate_limit_window_sec

        session_times = self._session_send_times.setdefault(session_key, deque())

        while True:
            now = self._clock()
            wait_sec = 0.0

            last_at = self._last_session_send_at.get(session_key)
            if last_at is not None and self.min_send_interval_sec > 0.0:
                jitter = self._rng.uniform(0.0, self.send_jitter_max_sec) if self.send_jitter_max_sec > 0 else 0.0
                target_gap = self.min_send_interval_sec + jitter
                elapsed = now - last_at
                if elapsed < target_gap:
                    wait_sec = max(wait_sec, target_gap - elapsed)

            if limit_count > 0 and limit_window > 0.0:
                while session_times and now - session_times[0] >= limit_window:
                    session_times.popleft()
                if len(session_times) >= limit_count:
                    window_wait = limit_window - (now - session_times[0]) + 0.05
                    wait_sec = max(wait_sec, window_wait)

            if self.global_rate_limit_count > 0 and self.global_rate_limit_window_sec > 0.0:
                while self._global_send_times and now - self._global_send_times[0] >= self.global_rate_limit_window_sec:
                    self._global_send_times.popleft()
                if len(self._global_send_times) >= self.global_rate_limit_count:
                    global_wait = self.global_rate_limit_window_sec - (now - self._global_send_times[0]) + 0.05
                    wait_sec = max(wait_sec, global_wait)

            if wait_sec <= 0.0:
                stamp = self._clock()
                self._last_session_send_at[session_key] = stamp
                session_times.append(stamp)
                self._global_send_times.append(stamp)
                return

            await self._sleep(wait_sec)

    def _record_outbound_outcome(self, result: Any) -> None:
        if isinstance(result, dict) and result.get("ok"):
            self._consecutive_send_failures = 0
            self._circuit_trip_count = 0
            self._circuit_open_until = 0.0
            self._last_send_error = ""
            return
        if self.circuit_breaker_threshold <= 0:
            return
        if not self._is_upstream_business_rejection(result):
            return
        if self._is_local_path_error(result):
            return
        self._consecutive_send_failures += 1
        self._last_send_error = self._extract_response_error_text(result)[:240]
        if self._consecutive_send_failures >= self.circuit_breaker_threshold:
            cooldown = min(
                self.circuit_breaker_max_cooldown_sec,
                self.circuit_breaker_cooldown_sec * (2 ** self._circuit_trip_count),
            )
            self._circuit_open_until = self._clock() + cooldown
            self._circuit_trip_count += 1
            self._consecutive_send_failures = 0

    async def _single_flight_cached(
        self,
        cache_key: str,
        ttl_sec: float,
        loader: Callable[[], Awaitable[Dict[str, Any]]],
        *,
        force: bool = False,
    ) -> Dict[str, Any]:
        now = self._clock()
        if not force and ttl_sec > 0.0:
            cached = self._query_cache.get(cache_key)
            if cached is not None:
                cached_at, cached_value = cached
                if now - cached_at < ttl_sec:
                    copied = dict(cached_value)
                    copied["cached"] = True
                    return copied
                self._query_cache.pop(cache_key, None)

        inflight = self._query_inflight.get(cache_key)
        if inflight is not None and not inflight.done():
            shared = await inflight
            if isinstance(shared, dict):
                copied = dict(shared)
                copied["deduped"] = True
                return copied
            return shared

        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._query_inflight[cache_key] = future
        try:
            result = await loader()
            if isinstance(result, dict) and result.get("ok") and ttl_sec > 0.0:
                if len(self._query_cache) >= self._query_cache_max_entries:
                    expired = [
                        k for k, (ts, _) in self._query_cache.items() if now - ts >= ttl_sec
                    ]
                    for k in expired:
                        self._query_cache.pop(k, None)
                    if len(self._query_cache) >= self._query_cache_max_entries:
                        oldest_key = next(iter(self._query_cache), None)
                        if oldest_key is not None:
                            self._query_cache.pop(oldest_key, None)
                self._query_cache[cache_key] = (self._clock(), dict(result))
            if not future.done():
                future.set_result(result)
            return result
        except BaseException as exc:
            if not future.done():
                future.set_exception(exc)
            raise
        finally:
            if self._query_inflight.get(cache_key) is future:
                self._query_inflight.pop(cache_key, None)

    def _build_allowed_file_roots(self) -> List[Path]:
        roots = list(DEFAULT_ALLOWED_FILE_ROOTS)
        extra = str(os.getenv("NAPCAT_ALLOWED_FILE_ROOTS", "") or "").strip()
        if extra:
            for item in re.split(r"[;\n]+", extra):
                text = item.strip()
                if text:
                    roots.append(Path(text).expanduser())

        resolved: List[Path] = []
        for root in roots:
            try:
                candidate = root.resolve()
            except Exception:
                candidate = root.absolute()
            if candidate not in resolved:
                resolved.append(candidate)
        return resolved

    @staticmethod
    def _is_relative_to(path: Path, base: Path) -> bool:
        try:
            return path.is_relative_to(base)
        except AttributeError:
            return path == base or base in path.parents

    def _file_allowed(self, path: Path) -> bool:
        return any(self._is_relative_to(path, root) for root in self.allowed_file_roots)

    def _file_blocked_result(self, session_id: str, path: Path, kind: str) -> Dict[str, Any]:
        return {
            "ok": False,
            "reason": f"{kind}_path_not_allowed",
            "session_id": session_id,
            f"{kind}_path": str(path),
            "allowed_roots": [str(root) for root in self.allowed_file_roots],
        }

    def set_ws_action_sender(
        self,
        sender: Optional[
            Callable[[str, Dict[str, Any], float], Awaitable[Dict[str, Any]]]
        ],
    ) -> None:
        self.ws_action_sender = sender

    def set_group_no_at_keywords(self, keywords: Optional[List[str]]) -> None:
        self.group_no_at_keywords = [
            str(item).strip() for item in (keywords or []) if str(item).strip()
        ]

    def _passes_filter(self, message_type: str, user_id: str, group_id: Any) -> bool:
        mode = self.filter_mode
        if mode == "off":
            return True

        user_key = str(user_id or "").strip()
        group_key = str(group_id or "").strip()

        if user_key and user_key in self.owner_user_ids:
            return True

        if mode == "whitelist":
            if message_type == "group":
                return (group_key and group_key in self.group_whitelist) or (
                    user_key and user_key in self.user_whitelist
                )
            return bool(user_key and user_key in self.user_whitelist)

        if mode == "blacklist":
            if message_type == "group":
                if group_key and group_key in self.group_blacklist:
                    return False
                if user_key and user_key in self.user_blacklist:
                    return False
                return True
            return not bool(user_key and user_key in self.user_blacklist)

        return True

    @staticmethod
    def _strip_leading_command_wrappers(text: str) -> str:
        """Strip leading reply/at CQ codes or @qq mentions injected by QQ replies."""
        return re.sub(
            r"^(?:\s*(?:\[CQ:(?:reply|at)[^\]]*\]|@\d+))+\s*",
            "",
            str(text or "").strip(),
            flags=re.IGNORECASE,
        ).strip()

    @classmethod
    def _strip_reply_prefix_for_command(cls, text: str, reply_meta: Dict[str, Any]) -> str:
        """When a QQ reply auto-prepends @<replied_user> before a slash/bang/dice command,
        strip the leading reply mention so Direct plugins can match the command."""
        raw = str(text or "").strip()
        if not raw or not reply_meta:
            return raw
        unwrapped = cls._strip_leading_command_wrappers(raw)
        if unwrapped and unwrapped != raw:
            if unwrapped.startswith(("/", "!", "！")) or re.match(
                r"^\.(?:r|ra|rc|sc)(?:\s|$)", unwrapped, flags=re.IGNORECASE
            ):
                return unwrapped
        return raw

    def _allow_group_without_at(self, raw_message: str) -> bool:
        text = str(raw_message or "").strip()
        if not text:
            return False
        # Explicit slash/bang commands should not require @ in group chat.
        # NapCat/QQ replies may prepend [CQ:reply,...], [CQ:at,...], or @<qq>; strip them first.
        probe = self._strip_leading_command_wrappers(text)
        if probe.startswith(("/", "!", "！")):
            return True
        if not self.group_no_at_keywords:
            return False
        low = text.lower()
        for key in self.group_no_at_keywords:
            if key.startswith("re:"):
                pattern = key[3:]
                try:
                    if re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL):
                        return True
                except re.error:
                    continue
            elif key.lower() in low:
                return True
        return False

    def _message_targets_self(self, payload: Dict[str, Any], self_id: str) -> bool:
        if not self_id:
            return False
        message = payload.get("message")
        if isinstance(message, list):
            for seg in message:
                if not isinstance(seg, dict):
                    continue
                if str(seg.get("type") or "").lower() != "at":
                    continue
                data = seg.get("data") or {}
                qq = str(data.get("qq") or "").strip()
                if qq == self_id or qq == "all":
                    return True
        raw_text = str(payload.get("raw_message") or payload.get("message") or "")
        return f"[CQ:at,qq={self_id}]" in raw_text or "[CQ:at,qq=all]" in raw_text

    def _strip_self_mentions(self, text: str, self_id: str) -> str:
        cleaned = str(text or "")
        if self_id:
            cleaned = cleaned.replace(f"[CQ:at,qq={self_id}]", " ")
        cleaned = cleaned.replace("[CQ:at,qq=all]", " ")
        return " ".join(cleaned.split())

    def _extract_image_segment(self, seg: Dict[str, Any]) -> Dict[str, Any]:
        data = seg.get("data") or {}
        image = {
            "url": str(data.get("url") or "").strip(),
            "file": str(data.get("file") or "").strip(),
            "summary": str(data.get("summary") or "").strip(),
            "name": str(data.get("name") or "").strip(),
        }
        return {key: value for key, value in image.items() if value}

    def _extract_file_segment(self, seg: Dict[str, Any]) -> Dict[str, Any]:
        data = seg.get("data") or {}
        file_payload = {
            "file": str(data.get("file") or "").strip(),
            "name": str(data.get("name") or "").strip(),
            "url": str(data.get("url") or "").strip(),
            "size": data.get("size"),
            "id": str(data.get("id") or data.get("file_id") or "").strip(),
        }
        return {
            key: value
            for key, value in file_payload.items()
            if value not in (None, "", [])
        }

    def _extract_reply_segment(self, seg: Dict[str, Any]) -> Dict[str, Any]:
        data = seg.get("data") or {}
        reply_payload = {
            "message_id": str(
                data.get("id") or data.get("message_id") or data.get("msg_id") or ""
            ).strip(),
            "user_id": str(data.get("user_id") or "").strip(),
            "text": str(data.get("text") or "").strip(),
        }
        return {
            key: value
            for key, value in reply_payload.items()
            if value not in (None, "", [])
        }

    def _extract_reply_from_raw_message(self, raw_text: str) -> Dict[str, Any]:
        text = str(raw_text or "")
        if not text:
            return {}
        match = re.search(r"\[CQ:reply,([^\]]+)\]", text, flags=re.IGNORECASE)
        if not match:
            return {}
        attrs_text = match.group(1)
        attrs: Dict[str, str] = {}
        for part in attrs_text.split(","):
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            key = str(key or "").strip().lower()
            value = str(value or "").strip()
            if key:
                attrs[key] = value
        reply_payload = {
            "message_id": str(
                attrs.get("id") or attrs.get("message_id") or attrs.get("msg_id") or ""
            ).strip(),
            "user_id": str(attrs.get("user_id") or "").strip(),
        }
        return {
            key: value
            for key, value in reply_payload.items()
            if value not in (None, "", [])
        }

    def _segment_to_text(self, seg: Dict[str, Any], self_id: str) -> str:
        seg_type = str(seg.get("type") or "").strip().lower()
        data = seg.get("data") or {}
        if seg_type == "text":
            return str(data.get("text") or "")
        if seg_type == "at":
            qq = str(data.get("qq") or "").strip()
            if qq == "all":
                return "@全体成员"
            if self_id and qq == self_id:
                return ""
            return f"@{qq}" if qq else ""
        if seg_type == "json":
            links = extract_qq_card_links(data)
            if links:
                return " ".join(links)
        placeholders = {
            "image": "[图片]",
            "face": "[表情]",
            "file": "[文件]",
            "video": "[视频]",
            "record": "[语音]",
            "reply": "",
            "json": "[卡片消息]",
            "xml": "[卡片消息]",
        }
        return placeholders.get(seg_type, "")

    def _extract_message_components(
        self, payload: Dict[str, Any], self_id: str
    ) -> List[Dict[str, Any]]:
        message = payload.get("message")
        items = []
        if isinstance(message, list):
            for seg in message:
                if not isinstance(seg, dict):
                    continue
                seg_type = str(seg.get("type") or "").strip().lower() or "unknown"
                data = seg.get("data") if isinstance(seg.get("data"), dict) else {}
                text = self._segment_to_text(seg, self_id)
                if seg_type == "image":
                    img = self._extract_image_segment(seg)
                    items.append(component("image", text or "[图片]", img or data))
                elif seg_type == "file":
                    file_payload = self._extract_file_segment(seg)
                    items.append(component("file", text or "[文件]", file_payload or data))
                elif seg_type == "reply":
                    reply_payload = self._extract_reply_segment(seg)
                    items.append(component("reply", "", reply_payload or data))
                elif seg_type == "at":
                    items.append(component("at", text, data))
                elif seg_type == "text":
                    items.append(component("text", text, data))
                else:
                    items.append(component(seg_type, text, data))
        else:
            raw_text = str(payload.get("raw_message") or payload.get("message") or "")
            if raw_text:
                items.append(component("text", raw_text, {}))
            reply_payload = self._extract_reply_from_raw_message(raw_text)
            if reply_payload:
                items.append(component("reply", "", reply_payload))
        return components_to_dicts(items)

    def _extract_message_payload(
        self,
        payload: Dict[str, Any],
        self_id: str,
    ) -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
        message = payload.get("message")
        images: List[Dict[str, Any]] = []
        files: List[Dict[str, Any]] = []
        reply_meta: Dict[str, Any] = {}
        if isinstance(message, list):
            parts: List[str] = []
            for seg in message:
                if not isinstance(seg, dict):
                    continue
                seg_type = str(seg.get("type") or "").strip().lower()
                if seg_type == "image":
                    image_payload = self._extract_image_segment(seg)
                    if image_payload:
                        images.append(image_payload)
                elif seg_type == "file":
                    file_payload = self._extract_file_segment(seg)
                    if file_payload:
                        files.append(file_payload)
                elif seg_type == "reply":
                    reply_payload = self._extract_reply_segment(seg)
                    if reply_payload:
                        reply_meta = reply_payload
                elif seg_type == "json":
                    parts.extend(extract_qq_card_links(seg.get("data") or {}))
                text = self._segment_to_text(seg, self_id)
                if text:
                    parts.append(text)
            if parts or images or files:
                return " ".join(" ".join(parts).split()), images, files, reply_meta
        raw_text = str(payload.get("raw_message") or payload.get("message") or "")
        if not reply_meta:
            reply_meta = self._extract_reply_from_raw_message(raw_text)
        return " ".join(raw_text.split()), images, files, reply_meta

    def _parse_session(self, session_id: str) -> Tuple[str, str]:
        session_text = str(session_id or "").strip()
        if ":" not in session_text:
            raise ValueError(f"Invalid session id: {session_id}")
        chat_type, peer_id = session_text.split(":", 1)
        chat_type = chat_type.strip().lower()
        peer_id = peer_id.strip()
        if not peer_id:
            raise ValueError(f"Invalid session id: {session_id}")
        return chat_type, peer_id

    def _build_send_action(self, session_id: str, message: Any) -> Dict[str, Any]:
        chat_type, peer_id = self._parse_session(session_id)
        if chat_type == "group":
            if not self.allow_group:
                return {
                    "ok": False,
                    "reason": "group_disabled",
                    "session_id": session_id,
                }
            return {
                "ok": True,
                "action": "send_group_msg",
                "payload": {"group_id": int(peer_id), "message": message},
            }
        if chat_type == "private":
            if not self.allow_private:
                return {
                    "ok": False,
                    "reason": "private_disabled",
                    "session_id": session_id,
                }
            return {
                "ok": True,
                "action": "send_private_msg",
                "payload": {"user_id": int(peer_id), "message": message},
            }
        return {
            "ok": False,
            "reason": f"unsupported_session_type:{chat_type}",
            "session_id": session_id,
        }

    async def _send_action(
        self, session_id: str, action: str, payload: Dict[str, Any], **kwargs: Any
    ) -> Any:
        is_outbound_send = action in OUTBOUND_SEND_ACTIONS
        if not is_outbound_send:
            return await self._dispatch_action_raw(session_id, action, payload, **kwargs)

        session_key = str(session_id or action or "default").strip() or "default"
        lock = self._get_session_lock(session_key)
        async with lock:
            now = self._clock()
            if self._circuit_open_until > now:
                remaining = max(0.0, self._circuit_open_until - now)
                return {
                    "ok": False,
                    "reason": "risk_circuit_open",
                    "circuit_open": True,
                    "retry_after_sec": round(remaining, 2),
                    "session_id": session_id,
                    "action": action,
                }
            await self._acquire_outbound_slot(session_id, action)
            result = await self._dispatch_action_raw(session_id, action, payload, **kwargs)
            self._record_outbound_outcome(result)
            return result

    async def _dispatch_action_raw(
        self, session_id: str, action: str, payload: Dict[str, Any], **kwargs: Any
    ) -> Any:
        timeout = float(kwargs.get("timeout") or 8)
        skip_http_fallback = bool(kwargs.get("skip_http_fallback"))
        ws_result = None

        if self.ws_action_sender is not None:
            try:
                ws_result = await self.ws_action_sender(action, payload, timeout)
            except Exception as exc:
                ws_result = {
                    "ok": False,
                    "reason": str(exc),
                    "transport": "websocket",
                    "session_id": session_id,
                }
            if isinstance(ws_result, dict):
                ws_result.setdefault("session_id", session_id)
                ws_result.setdefault("transport", "websocket")
            if isinstance(ws_result, dict) and ws_result.get("ok"):
                return ws_result
            # 帧已送出但回执空/超时：可能已经发出去了，不要再用 HTTP 补发。
            if isinstance(ws_result, dict) and self._is_probable_ws_delivery(ws_result):
                assumed = dict(ws_result)
                assumed["ok"] = True
                assumed["transport"] = "websocket_assumed"
                assumed["assumed_success"] = True
                assumed["reason"] = str(ws_result.get("reason") or "timeout")
                return assumed
            if skip_http_fallback and isinstance(ws_result, dict):
                return ws_result
            # 没连上 / 服务未启动：帧没发出去，这时才允许 HTTP 兜底。
            if isinstance(ws_result, dict) and not self._ws_send_never_dispatched(ws_result):
                return ws_result

        if skip_http_fallback:
            return {
                "ok": False,
                "reason": "ws_unavailable",
                "transport": "websocket",
                "session_id": session_id,
            }

        if not self.api_base:
            if isinstance(ws_result, dict):
                return ws_result
            return {"ok": False, "reason": "api_base_missing", "session_id": session_id}

        url = f"{self.api_base}/{action}"

        def _post() -> Dict[str, Any]:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = request.Request(url, data=raw, method="POST")
            req.add_header("Content-Type", "application/json; charset=utf-8")
            if self.api_token:
                req.add_header("Authorization", f"Bearer {self.api_token}")
            with request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                status = getattr(resp, "status", 200)
            try:
                parsed = json.loads(body) if body else {}
            except Exception:
                parsed = {"raw": body}
            ok = onebot_action_success(parsed)
            return {
                "ok": ok,
                "status": status,
                "session_id": session_id,
                "response": parsed,
                "transport": "http",
                "reason": "" if ok else f"onebot_action_failed:{parsed.get('retcode', 'invalid_response') if isinstance(parsed, dict) else 'invalid_response'}",
            }

        try:
            http_result = await asyncio.to_thread(_post)
            if isinstance(ws_result, dict) and not ws_result.get("ok"):
                http_result["ws_fallback"] = ws_result
            return http_result
        except error.HTTPError as exc:
            body = (
                exc.read().decode("utf-8", errors="replace")
                if hasattr(exc, "read")
                else ""
            )
            result = {
                "ok": False,
                "reason": f"http_error:{exc.code}",
                "session_id": session_id,
                "body": body,
                "transport": "http",
            }
            if isinstance(ws_result, dict):
                result["ws_fallback"] = ws_result
            return result
        except Exception as exc:
            result = {
                "ok": False,
                "reason": str(exc),
                "session_id": session_id,
                "transport": "http",
            }
            if isinstance(ws_result, dict):
                result["ws_fallback"] = ws_result
            return result

    async def call_action(
        self,
        action: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        timeout: float = 8.0,
        skip_http_fallback: bool = False,
    ) -> Any:
        action_name = str(action or "").strip()
        if not action_name:
            return {"ok": False, "reason": "empty_action"}
        payload = params if isinstance(params, dict) else {}
        return await self._send_action(
            "",
            action_name,
            payload,
            timeout=timeout,
            skip_http_fallback=skip_http_fallback,
        )

    def _private_user_id(self, session_id: str) -> Optional[int]:
        try:
            chat_type, peer_id = self._parse_session(session_id)
        except Exception:
            return None
        if chat_type != "private":
            return None
        try:
            return int(peer_id)
        except Exception:
            return None

    async def set_input_status(
        self, session_id: str, event_type: int = 1, **kwargs: Any
    ) -> Any:
        user_id = self._private_user_id(session_id)
        if user_id is None:
            return {"ok": False, "reason": "not_private", "session_id": session_id}
        event_code = int(event_type)
        force = bool(kwargs.get("force"))
        now = self._clock()
        cooldown_key = (session_id, event_code)
        if not force and self.input_status_cooldown_sec > 0.0:
            last_at = self._input_status_last_at.get(cooldown_key)
            if last_at is not None and now - last_at < self.input_status_cooldown_sec:
                return {
                    "ok": True,
                    "skipped": True,
                    "reason": "cooldown",
                    "session_id": session_id,
                }
        result = await self.call_action(
            "set_input_status",
            {"user_id": user_id, "event_type": event_code},
            timeout=float(kwargs.get("timeout") or 8.0),
            skip_http_fallback=bool(kwargs.get("skip_http_fallback")),
        )
        if isinstance(result, dict) and result.get("ok"):
            self._input_status_last_at[cooldown_key] = self._clock()
        return result

    async def mark_private_read(
        self, session_id: str, message_id: str = "", **kwargs: Any
    ) -> Any:
        user_id = self._private_user_id(session_id)
        if user_id is None:
            return {"ok": False, "reason": "not_private", "session_id": session_id}
        msg_id = str(message_id or "").strip()
        force = bool(kwargs.get("force"))
        now = self._clock()
        if not force and self.mark_read_cooldown_sec > 0.0:
            prev = self._mark_read_last.get(session_id)
            if prev is not None:
                prev_msg_id, prev_at = prev
                if (msg_id and msg_id == prev_msg_id) or (
                    now - prev_at < self.mark_read_cooldown_sec
                ):
                    return {
                        "ok": True,
                        "skipped": True,
                        "reason": "cooldown",
                        "session_id": session_id,
                    }
        timeout = float(kwargs.get("timeout") or 8.0)
        skip_http_fallback = bool(kwargs.get("skip_http_fallback"))
        if msg_id:
            result = await self.call_action(
                "mark_msg_as_read",
                {"message_id": msg_id},
                timeout=timeout,
                skip_http_fallback=skip_http_fallback,
            )
            if isinstance(result, dict) and result.get("ok"):
                self._mark_read_last[session_id] = (msg_id, self._clock())
                return result
        result = await self.call_action(
            "mark_private_msg_as_read",
            {"user_id": user_id},
            timeout=timeout,
            skip_http_fallback=skip_http_fallback,
        )
        if isinstance(result, dict) and result.get("ok"):
            self._mark_read_last[session_id] = (msg_id, self._clock())
        return result

    async def set_online_status(
        self,
        status: int = 10,
        ext_status: int = 0,
        battery_status: int = 0,
        **kwargs: Any,
    ) -> Any:
        signature = (int(status), int(ext_status), int(battery_status))
        force = bool(kwargs.get("force"))
        now = self._clock()
        if (
            not force
            and self.online_status_cooldown_sec > 0.0
            and self._online_status_last is not None
        ):
            last_sig, last_at = self._online_status_last
            if last_sig == signature and now - last_at < self.online_status_cooldown_sec:
                return {"ok": True, "skipped": True, "reason": "cooldown"}
        result = await self.call_action(
            "set_online_status",
            {
                "status": signature[0],
                "ext_status": signature[1],
                "battery_status": signature[2],
            },
            timeout=float(kwargs.get("timeout") or 8.0),
            skip_http_fallback=bool(kwargs.get("skip_http_fallback")),
        )
        if isinstance(result, dict) and result.get("ok"):
            self._online_status_last = (signature, self._clock())
        return result

    def normalize_notice(self, payload: Dict[str, Any]) -> Optional[ChatNoticeEvent]:
        if str(payload.get("post_type") or "").strip().lower() != "notice":
            return None
        notice_type = str(payload.get("notice_type") or "").strip().lower()
        user_id = str(payload.get("user_id") or "").strip()
        if not user_id:
            return None
        session_id = f"private:{user_id}"
        if notice_type in {"friend_recall", "private_recall"}:
            message_id = str(
                payload.get("message_id")
                or payload.get("msg_id")
                or payload.get("id")
                or ""
            ).strip()
            if not message_id:
                return None
            return ChatNoticeEvent(
                source="qq_gateway",
                channel="qq",
                event_type="qq_private_recall",
                user_id=user_id,
                session_id=session_id,
                metadata={
                    "adapter": "napcat_qq",
                    "notice_type": notice_type,
                    "message_id": message_id,
                    "raw": payload,
                },
            )
        if notice_type in {"input_status", "typing", "private_input_status"}:
            status = str(
                payload.get("status")
                or payload.get("event")
                or payload.get("state")
                or payload.get("sub_type")
                or ""
            ).strip().lower()
            is_typing = status in {"typing", "input", "start", "1", "true", "yes"}
            if not status and "is_typing" in payload:
                is_typing = bool(payload.get("is_typing"))
            return ChatNoticeEvent(
                source="qq_gateway",
                channel="qq",
                event_type="qq_private_typing",
                user_id=user_id,
                session_id=session_id,
                metadata={
                    "adapter": "napcat_qq",
                    "notice_type": notice_type,
                    "is_typing": is_typing,
                    "status": status,
                    "raw": payload,
                },
            )
        return None

    def normalize_event(self, payload: Dict[str, Any]) -> Optional[ChatMessageEvent]:
        post_type = str(payload.get("post_type") or "")
        message_type = str(payload.get("message_type") or "")
        self_id = str(payload.get("self_id") or "")
        raw_message, images, files, reply_meta = self._extract_message_payload(
            payload, self_id
        )
        components = self._extract_message_components(payload, self_id)
        qq_card_links = extract_qq_card_links(payload.get("message"))
        if post_type != "message" or not raw_message:
            return None

        user_id = str(payload.get("user_id") or "")
        if self_id and user_id and self_id == user_id:
            return None

        if not self._passes_filter(message_type, user_id, payload.get("group_id")):
            return None

        sender = payload.get("sender") or {}
        sender_name = str(sender.get("card") or sender.get("nickname") or user_id)
        is_owner = bool(user_id and user_id in self.owner_user_ids)

        targets_self = False
        if message_type == "group":
            if not self.allow_group:
                return None
            targets_self = self._message_targets_self(payload, self_id)
            stripped_group_text = self._strip_self_mentions(raw_message, self_id).strip()
            observer = getattr(self, "passive_group_observer", None)
            if callable(observer) and stripped_group_text:
                try:
                    observer(
                        {
                            "group_id": str(payload.get("group_id") or ""),
                            "session_id": f"group:{payload.get('group_id')}",
                            "user_id": user_id,
                            "sender_name": sender_name,
                            "is_owner": is_owner,
                            "text": stripped_group_text,
                            "targets_self": bool(targets_self),
                            "ts": time.time(),
                        }
                    )
                except Exception:
                    pass
            if self.group_require_at and not targets_self:
                if not self._allow_group_without_at(raw_message):
                    return None
            session_id = f"group:{payload.get('group_id')}"
            # 展示文本去掉 @，但必须把“已@我”写进 metadata，
            # 否则下游插件 access_control 会误判为未 @。
            raw_message = self._strip_reply_prefix_for_command(
                stripped_group_text, reply_meta
            )
            if not raw_message:
                return None
        else:
            if not self.allow_private:
                return None
            session_id = f"private:{user_id}"
            raw_message = self._strip_reply_prefix_for_command(raw_message, reply_meta)
            if not raw_message:
                return None

        metadata: Dict[str, Any] = {
            "adapter": "napcat_qq",
            "message_type": message_type,
            "group_id": payload.get("group_id"),
            "self_id": self_id,
            "message_id": payload.get("message_id"),
            "sender_name": sender_name,
            "sender": sender,
            "is_owner": is_owner,
            "owner_label": self.owner_label,
            "sender_role": "owner" if is_owner else "contact",
            "images": images,
            "has_image": bool(images),
            "image_count": len(images),
            "files": files,
            "has_file": bool(files),
            "file_count": len(files),
            "reply": reply_meta,
            "components": components,
            "qq_card_links": qq_card_links,
            "has_links": bool(qq_card_links),
            "image_vision_enabled": self.image_vision_enabled,
            "image_prompt": self.image_prompt,
            "filter_mode": self.filter_mode,
        }
        if message_type == "group":
            metadata.update(
                {
                    "targets_self": bool(targets_self),
                    "mentioned": bool(targets_self),
                    "is_mentioned": bool(targets_self),
                    "is_at": bool(targets_self),
                    "at_me": bool(targets_self),
                    "to_me": bool(targets_self),
                }
            )

        return ChatMessageEvent(
            source="qq_gateway",
            channel="qq",
            user_id=user_id,
            session_id=session_id,
            text=raw_message,
            metadata=metadata,
        )

    async def fetch_message_by_id(self, session_id: str, message_id: str, **kwargs: Any) -> Any:
        msg_id = str(message_id or "").strip()
        if not msg_id:
            return {
                "ok": False,
                "reason": "empty_message_id",
                "session_id": session_id,
            }
        force = bool(kwargs.get("force"))
        timeout = float(kwargs.get("timeout") or 10)
        cache_key = f"msg:{session_id}:{msg_id}"

        async def _load() -> Dict[str, Any]:
            payload: Dict[str, Any] = (
                {"message_id": int(msg_id)} if msg_id.isdigit() else {"message_id": msg_id}
            )
            result = await self._send_action(
                session_id,
                "get_msg",
                payload,
                timeout=timeout,
            )
            if not isinstance(result, dict) or not result.get("ok"):
                return result
            response = result.get("response")
            raw_item = response.get("data") if isinstance(response, dict) else response
            if not isinstance(raw_item, dict):
                result["item"] = None
                return result
            normalized = self._normalize_history_item(session_id, raw_item)
            result["item"] = normalized
            return result

        return await self._single_flight_cached(
            cache_key, self.message_cache_ttl_sec, _load, force=force
        )

    def _extract_forward_items(self, response: Any) -> List[Dict[str, Any]]:
        data = response.get("data") if isinstance(response, dict) else response
        if isinstance(data, dict):
            raw_items = data.get("messages") or data.get("items") or data.get("list") or []
        elif isinstance(data, list):
            raw_items = data
        else:
            raw_items = []
        items: List[Dict[str, Any]] = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            sender = raw.get("sender") if isinstance(raw.get("sender"), dict) else {}
            sender_name = str(
                sender.get("card") or sender.get("nickname") or raw.get("user_id") or ""
            ).strip()
            text, images, _files, _reply = self._extract_message_payload(
                raw, str(raw.get("self_id") or "")
            )
            if text or images:
                items.append(
                    {
                        "sender_name": sender_name or "unknown",
                        "text": text,
                        "images": images,
                    }
                )
        return items

    async def fetch_forward_message(
        self, session_id: str, forward_id: str, **kwargs: Any
    ) -> Any:
        fid = str(forward_id or "").strip()
        if not fid:
            return {"ok": False, "reason": "empty_forward_id", "session_id": session_id}
        force = bool(kwargs.get("force"))
        timeout = float(kwargs.get("timeout") or 10)
        cache_key = f"forward:{fid}"

        async def _load() -> Dict[str, Any]:
            result = await self._send_action(
                session_id,
                "get_forward_msg",
                {"message_id": fid},
                timeout=timeout,
            )
            if not isinstance(result, dict) or not result.get("ok"):
                return result
            items = self._extract_forward_items(result.get("response"))
            result["items"] = items
            return result

        return await self._single_flight_cached(
            cache_key, self.forward_cache_ttl_sec, _load, force=force
        )

    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> Any:
        text = str(text or "").strip()
        if not text:
            return {"ok": False, "reason": "empty_text", "session_id": session_id}
        if not self.reply_enabled:
            return {
                "ok": False,
                "reason": "reply_disabled",
                "session_id": session_id,
                "text": text,
            }
        action_info = self._build_send_action(session_id, text)
        if not action_info.get("ok"):
            action_info.setdefault("text", text)
            return action_info
        result = await self._send_action(
            session_id, action_info["action"], action_info["payload"], **kwargs
        )
        if isinstance(result, dict):
            result.setdefault("text", text)
        return result

    def _extract_history_items(self, response: Any) -> List[Dict[str, Any]]:
        if isinstance(response, list):
            return [item for item in response if isinstance(item, dict)]
        if isinstance(response, dict):
            for key in ("messages", "records", "data", "list"):
                value = response.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
                if isinstance(value, dict):
                    nested = self._extract_history_items(value)
                    if nested:
                        return nested
        return []

    def _normalize_history_item(
        self, session_id: str, item: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        if not isinstance(item, dict):
            return None
        chat_type, peer_id = self._parse_session(session_id)
        self_id = str(item.get("self_id") or "").strip()
        text, images, files, reply_meta = self._extract_message_payload(item, self_id)
        components = self._extract_message_components(item, self_id)
        text = str(text or "").strip()
        if not text:
            return None

        sender = item.get("sender") or {}
        user_id = str(
            item.get("user_id")
            or sender.get("user_id")
            or sender.get("uin")
            or peer_id
            or ""
        ).strip()
        sender_name = str(
            sender.get("card") or sender.get("nickname") or user_id or peer_id
        ).strip()
        is_owner = bool(user_id and user_id in self.owner_user_ids)
        is_self = bool(self_id and user_id and self_id == user_id)
        ts_value = item.get("time")
        try:
            ts = int(float(ts_value))
        except Exception:
            ts = 0

        return {
            "ts": ts,
            "session_id": session_id,
            "role": "assistant" if is_self else "user",
            "content": text,
            "meta": {
                "adapter": "napcat_qq",
                "source": "qq_gateway",
                "message_type": "group" if chat_type == "group" else "private",
                "group_id": int(peer_id) if chat_type == "group" and peer_id.isdigit() else peer_id,
                "user_id": user_id,
                "sender_name": sender_name,
                "sender": sender,
                "is_owner": is_owner,
                "owner_label": self.owner_label,
                "sender_role": "owner" if is_owner else "contact",
                "message_id": item.get("message_id"),
                "images": images,
                "has_image": bool(images),
                "image_count": len(images),
                "files": files,
                "has_file": bool(files),
                "file_count": len(files),
                "reply": reply_meta,
                "components": components,
                "history_imported": True,
            },
        }

    async def fetch_recent_history(self, session_id: str, **kwargs: Any) -> Any:
        limit = max(1, min(200, int(kwargs.get("limit") or 80)))
        chat_type, peer_id = self._parse_session(session_id)
        timeout = float(kwargs.get("timeout") or 10)
        force = bool(kwargs.get("force"))

        if chat_type == "group":
            group_id: Any = int(peer_id) if peer_id.isdigit() else peer_id
            candidates: List[Tuple[str, str, Dict[str, Any]]] = [
                ("get_group_msg_history", "count", {"group_id": group_id, "count": limit}),
                ("get_group_msg_history", "limit", {"group_id": group_id, "limit": limit}),
            ]
        elif chat_type == "private":
            user_id: Any = int(peer_id) if peer_id.isdigit() else peer_id
            candidates = [
                ("get_friend_msg_history", "count", {"user_id": user_id, "count": limit}),
                ("get_private_msg_history", "count", {"user_id": user_id, "count": limit}),
                ("get_friend_msg_history", "limit", {"user_id": user_id, "limit": limit}),
            ]
        else:
            return {
                "ok": False,
                "reason": f"unsupported_session_type:{chat_type}",
                "session_id": session_id,
                "items": [],
            }

        preferred = self._preferred_history_action.get(chat_type)
        if preferred is not None:
            candidates.sort(key=lambda item: 0 if (item[0], item[1]) == preferred else 1)

        cache_key = f"history:{session_id}:{limit}"

        async def _load() -> Dict[str, Any]:
            last_failure: Dict[str, Any] = {
                "ok": False,
                "reason": "history_fetch_failed",
                "session_id": session_id,
                "items": [],
            }
            for idx, (action, param_key, payload) in enumerate(candidates):
                result = await self._send_action(
                    session_id, action, payload, timeout=timeout
                )
                if not isinstance(result, dict) or not result.get("ok"):
                    last_failure = (
                        result
                        if isinstance(result, dict)
                        else {
                            "ok": False,
                            "reason": "invalid_history_response",
                            "session_id": session_id,
                            "items": [],
                        }
                    )
                    # Only probe fallback action names when the failure looks like
                    # an unsupported action/schema error, not a timeout or upstream block.
                    if idx + 1 < len(candidates) and self._is_unsupported_action_error(
                        last_failure
                    ):
                        continue
                    break
                response = result.get("response")
                items = self._extract_history_items(response)
                normalized = []
                for item in items:
                    row = self._normalize_history_item(session_id, item)
                    if row:
                        normalized.append(row)
                self._preferred_history_action[chat_type] = (action, param_key)
                result["items"] = normalized
                result["history_action"] = action
                return result
            last_failure.setdefault("items", [])
            return last_failure

        return await self._single_flight_cached(
            cache_key, self.history_cache_ttl_sec, _load, force=force
        )

    async def send_voice(self, session_id: str, voice_path: str, **kwargs: Any) -> Any:
        path_text = str(voice_path or "").strip()
        if not path_text:
            return {"ok": False, "reason": "empty_voice_path", "session_id": session_id}
        if not self.reply_enabled:
            return {
                "ok": False,
                "reason": "reply_disabled",
                "session_id": session_id,
                "voice_path": path_text,
            }

        voice_file = Path(path_text).expanduser()
        try:
            voice_file = voice_file.resolve()
        except Exception:
            voice_file = voice_file.absolute()
        if not voice_file.exists() or not voice_file.is_file():
            return {
                "ok": False,
                "reason": "voice_file_missing",
                "session_id": session_id,
                "voice_path": str(voice_file),
            }
        if not self._file_allowed(voice_file):
            return self._file_blocked_result(session_id, voice_file, "voice")

        # Keep voice upload timeout generous (avoid false 3s timeouts causing duplicate sends),
        # and try at most one path-format fallback only when NapCat reports a local path error.
        send_kwargs = dict(kwargs)
        if "timeout" not in send_kwargs or send_kwargs.get("timeout") is None:
            send_kwargs["timeout"] = self.media_send_timeout_sec

        all_variants = self._build_voice_message_variants(voice_file)
        primary_variants = [v for v in all_variants if v[0] in {"record_file_uri", "record_absolute_path"}]
        if self._preferred_voice_variant:
            primary_variants.sort(
                key=lambda item: 0 if item[0] == self._preferred_voice_variant else 1
            )

        last_result: Any = None
        for idx, (variant_name, message) in enumerate(primary_variants):
            action_info = self._build_send_action(session_id, message)
            if not action_info.get("ok"):
                action_info.setdefault("voice_path", str(voice_file))
                action_info.setdefault("voice_variant", variant_name)
                return action_info
            result = await self._send_action(
                session_id,
                action_info["action"],
                action_info["payload"],
                **send_kwargs,
            )
            if isinstance(result, dict):
                result.setdefault("voice_path", str(voice_file))
                result.setdefault("voice_variant", variant_name)
            if isinstance(result, dict) and result.get("ok"):
                self._preferred_voice_variant = variant_name
                return result
            if self._is_probable_ws_delivery(result):
                return {
                    "ok": True,
                    "transport": "websocket_assumed",
                    "session_id": session_id,
                    "voice_path": str(voice_file),
                    "voice_variant": variant_name,
                    "response": result,
                    "assumed_success": True,
                }
            last_result = result
            # Never auto-retry on circuit open or QQ-side business rejection.
            if isinstance(result, dict) and result.get("circuit_open"):
                return result
            if idx + 1 < len(primary_variants) and self._is_local_path_error(result):
                continue
            return result
        return last_result

    def _build_voice_message_variants(self, voice_file: Path) -> List[Tuple[str, Any]]:
        absolute_path = str(voice_file)
        posix_path = voice_file.as_posix()
        file_uri = voice_file.as_uri()
        cq_uri = f"[CQ:record,file={file_uri}]"
        cq_path = f"[CQ:record,file={absolute_path}]"
        cq_posix = f"[CQ:record,file={posix_path}]"
        return [
            (
                "record_file_uri",
                [{"type": "record", "data": {"file": file_uri}}],
            ),
            (
                "record_absolute_path",
                [{"type": "record", "data": {"file": absolute_path}}],
            ),
            (
                "record_posix_path",
                [{"type": "record", "data": {"file": posix_path}}],
            ),
            ("cq_record_file_uri", cq_uri),
            ("cq_record_absolute_path", cq_path),
            ("cq_record_posix_path", cq_posix),
        ]

    def _ws_send_never_dispatched(self, result: Any) -> bool:
        """True when the WS frame was never written, so HTTP fallback is safe."""
        if not isinstance(result, dict):
            return True
        reason = str(result.get("reason") or "").strip().lower()
        return any(
            token in reason
            for token in (
                "ws_not_connected",
                "ws_unavailable",
                "ws_server_not_started",
                "not_connected",
            )
        )

    def _is_probable_ws_delivery(self, result: Any) -> bool:
        if not isinstance(result, dict):
            return False
        if result.get("ok"):
            return False
        if self._ws_send_never_dispatched(result):
            return False
        transport = str(result.get("transport") or "").strip().lower()
        if transport not in {"websocket", "websocket_assumed"}:
            return False
        reason = str(result.get("reason") or "").strip().lower()
        if "timeout" in reason or reason in {"", "cancelled", "canceled"}:
            return True
        return False

    def _is_probable_ws_voice_delivery(self, result: Any) -> bool:
        return self._is_probable_ws_delivery(result)

    async def send_image(self, session_id: str, image_path: str, **kwargs: Any) -> Any:
        path_text = str(image_path or "").strip()
        if not path_text:
            return {"ok": False, "reason": "empty_image_path", "session_id": session_id}
        if not self.reply_enabled:
            return {
                "ok": False,
                "reason": "reply_disabled",
                "session_id": session_id,
                "image_path": path_text,
            }

        image_file = Path(path_text).expanduser()
        try:
            image_file = image_file.resolve()
        except Exception:
            image_file = image_file.absolute()
        if not image_file.exists() or not image_file.is_file():
            return {
                "ok": False,
                "reason": "image_file_missing",
                "session_id": session_id,
                "image_path": str(image_file),
            }
        if not self._file_allowed(image_file):
            return self._file_blocked_result(session_id, image_file, "image")

        caption = str(kwargs.get("caption") or "").strip()
        message = [
            {
                "type": "image",
                "data": {
                    "file": image_file.as_uri(),
                },
            }
        ]
        if caption:
            message.append(
                {
                    "type": "text",
                    "data": {
                        "text": caption,
                    },
                }
            )

        action_info = self._build_send_action(session_id, message)
        if not action_info.get("ok"):
            action_info.setdefault("image_path", str(image_file))
            action_info.setdefault("caption", caption)
            return action_info
        send_kwargs = dict(kwargs)
        if "timeout" not in send_kwargs or send_kwargs.get("timeout") is None:
            send_kwargs["timeout"] = self.media_send_timeout_sec

        result = await self._send_action(
            session_id, action_info["action"], action_info["payload"], **send_kwargs
        )
        if isinstance(result, dict) and result.get("assumed_success"):
            result.setdefault("image_path", str(image_file))
            result.setdefault("caption", caption)
            return result
        # Only fall back to base64 when file:// failed due to local path/read issues,
        # never retry an identical image after an upstream QQ rejection or open circuit.
        if (
            isinstance(result, dict)
            and not result.get("ok")
            and not result.get("circuit_open")
            and self._is_local_path_error(result)
        ):
            data_uri = self._image_file_to_data_uri(image_file)
            if data_uri:
                fallback_message = [
                    {
                        "type": "image",
                        "data": {
                            "file": data_uri,
                        },
                    }
                ]
                if caption:
                    fallback_message.append(
                        {
                            "type": "text",
                            "data": {
                                "text": caption,
                            },
                        }
                    )
                fallback_action = self._build_send_action(session_id, fallback_message)
                if fallback_action.get("ok"):
                    fallback_result = await self._send_action(
                        session_id,
                        fallback_action["action"],
                        fallback_action["payload"],
                        **send_kwargs,
                    )
                    if isinstance(fallback_result, dict):
                        fallback_result.setdefault("image_path", str(image_file))
                        fallback_result.setdefault("caption", caption)
                        fallback_result.setdefault("image_transport", "base64")
                    if isinstance(fallback_result, dict) and fallback_result.get("ok"):
                        return fallback_result
        if isinstance(result, dict):
            result.setdefault("image_path", str(image_file))
            result.setdefault("caption", caption)
            result.setdefault("message_id", self._extract_message_id(result))
        return result

    def _image_file_to_data_uri(self, image_file: Path) -> str:
        try:
            raw = image_file.read_bytes()
        except Exception:
            return ""
        if not raw:
            return ""
        mime = mimetypes.guess_type(str(image_file))[0] or "image/jpeg"
        encoded = base64.b64encode(raw).decode("ascii")
        return f"data:{mime};base64,{encoded}"

    async def send_file(self, session_id: str, file_path: str, **kwargs: Any) -> Any:
        path_text = str(file_path or "").strip()
        if not path_text:
            return {"ok": False, "reason": "empty_file_path", "session_id": session_id}
        if not self.reply_enabled:
            return {
                "ok": False,
                "reason": "reply_disabled",
                "session_id": session_id,
                "file_path": path_text,
            }

        file_item = Path(path_text).expanduser()
        try:
            file_item = file_item.resolve()
        except Exception:
            file_item = file_item.absolute()
        if not file_item.exists() or not file_item.is_file():
            return {
                "ok": False,
                "reason": "file_missing",
                "session_id": session_id,
                "file_path": str(file_item),
            }
        if not self._file_allowed(file_item):
            return self._file_blocked_result(session_id, file_item, "file")

        file_name = str(kwargs.get("name") or "").strip() or file_item.name
        message = [
            {
                "type": "file",
                "data": {
                    "file": file_item.as_uri(),
                    "name": file_name,
                },
            }
        ]
        action_info = self._build_send_action(session_id, message)
        if not action_info.get("ok"):
            action_info.setdefault("file_path", str(file_item))
            action_info.setdefault("file_name", file_name)
            return action_info
        send_kwargs = dict(kwargs)
        if "timeout" not in send_kwargs or send_kwargs.get("timeout") is None:
            send_kwargs["timeout"] = self.media_send_timeout_sec
        result = await self._send_action(
            session_id, action_info["action"], action_info["payload"], **send_kwargs
        )
        if isinstance(result, dict):
            result.setdefault("file_path", str(file_item))
            result.setdefault("file_name", file_name)
        return result

    @staticmethod
    def _extract_message_id(result: Any) -> str:
        if not isinstance(result, dict):
            return ""
        response = result.get("response")
        data = response.get("data") if isinstance(response, dict) else {}
        if not isinstance(data, dict):
            data = {}
        for source in (result, response if isinstance(response, dict) else {}, data):
            if not isinstance(source, dict):
                continue
            value = source.get("message_id")
            if value not in (None, "", 0, "0"):
                return str(value)
        return ""

    async def delete_message(self, message_id: str, **kwargs: Any) -> Any:
        msg_id = str(message_id or "").strip()
        if not msg_id:
            return {"ok": False, "reason": "empty_message_id"}
        payload: Dict[str, Any] = {"message_id": int(msg_id) if msg_id.isdigit() else msg_id}
        return await self._send_action(
            "",
            "delete_msg",
            payload,
            timeout=float(kwargs.get("timeout") or 8),
        )

    async def send_forward(self, session_id: str, messages: List[Dict[str, Any]], **kwargs: Any) -> Any:
        nodes = [item for item in (messages or []) if isinstance(item, dict)]
        if not nodes:
            return {"ok": False, "reason": "empty_forward", "session_id": session_id}
        if not self.reply_enabled:
            return {"ok": False, "reason": "reply_disabled", "session_id": session_id}
        prepared = []
        for node in nodes:
            content = node.get("content") if isinstance(node.get("content"), list) else node.get("message")
            data = node.get("data") if isinstance(node.get("data"), dict) else {}
            if not isinstance(data, dict):
                data = {}
            if isinstance(data.get("content"), list) and not isinstance(content, list):
                content = data.get("content")
            message_id = str(node.get("id") or data.get("id") or data.get("message_id") or "").strip()
            if message_id:
                node_id: Any = int(message_id) if message_id.isdigit() else message_id
                prepared.append({"type": "node", "data": {"id": node_id}})
                continue
            if isinstance(content, str) and content.strip():
                content = [{"type": "text", "data": {"text": content.strip()}}]
            if not isinstance(content, list) or not content:
                return {"ok": False, "reason": "invalid_forward_node", "session_id": session_id}
            sender = str(node.get("name") or data.get("name") or self.owner_label or "机器人")[:40]
            prepared.append(
                {
                    "type": "node",
                    "data": {
                        "name": sender,
                        "uin": str(node.get("uin") or data.get("uin") or "10000"),
                        "content": content,
                    },
                }
            )
        chat_type, peer_id = self._parse_session(session_id)
        peer: Any = int(peer_id) if str(peer_id).isdigit() else peer_id
        title = str(kwargs.get("title") or "").strip()
        if not title:
            prompt = str(kwargs.get("prompt") or "").strip()
            if prompt and prompt not in {"qq_gateway", "napcat_qq", "[聊天记录]"}:
                title = prompt
        title = title or "聊天记录"
        summary = str(kwargs.get("summary") or "").strip() or f"查看{len(prepared)}条转发消息"
        news_raw = kwargs.get("news")
        if isinstance(news_raw, list) and news_raw:
            news = news_raw
        else:
            news = self._forward_news_preview(prepared)
        payload: Dict[str, Any] = {
            "messages": prepared,
            "prompt": "[聊天记录]",
            "summary": summary,
            "source": title,
            "news": news,
        }
        if chat_type == "group":
            payload["group_id"] = peer
            action = "send_group_forward_msg"
        elif chat_type == "private":
            payload["user_id"] = peer
            action = "send_private_forward_msg"
        else:
            return {"ok": False, "reason": f"unsupported_session_type:{chat_type}", "session_id": session_id}
        send_kwargs = dict(kwargs)
        if "timeout" not in send_kwargs or send_kwargs.get("timeout") is None:
            send_kwargs["timeout"] = self.media_send_timeout_sec
        result = await self._send_action(session_id, action, payload, **send_kwargs)
        if isinstance(result, dict):
            result.setdefault("forward_count", len(prepared))
        return result

    @staticmethod
    def _forward_part_preview(part: Dict[str, Any]) -> str:
        kind = str(part.get("type") or "").strip().lower()
        data = part.get("data") if isinstance(part.get("data"), dict) else {}
        if kind == "text":
            return str(data.get("text") or "").replace("\n", " ").strip()
        if kind == "image":
            return "[图片]"
        if kind == "video":
            return "[视频]"
        if kind == "file":
            return "[文件]"
        if kind == "share":
            return str(data.get("title") or data.get("url") or "[分享]").strip()
        return ""

    @classmethod
    def _forward_news_preview(cls, nodes: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        lines: List[Dict[str, str]] = []
        for node in nodes:
            data = node.get("data") if isinstance(node.get("data"), dict) else {}
            name = str(data.get("name") or "铃").strip() or "铃"
            content = data.get("content") if isinstance(data.get("content"), list) else []
            parts = [
                cls._forward_part_preview(part)
                for part in content
                if isinstance(part, dict)
            ]
            preview = "".join(item for item in parts if item).strip() or "[图片]"
            lines.append({"text": f"{name}: {preview}"})
            if len(lines) >= 4:
                break
        return lines or [{"text": "[图片]"}]

    def _check_forward_file(self, session_id: str, part: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not isinstance(part, dict):
            return {"ok": False, "reason": "invalid_forward_node", "session_id": session_id}
        data = part.get("data") if isinstance(part.get("data"), dict) else {}
        file_value = str(data.get("file") or "")
        if not file_value.lower().startswith("file:"):
            return None
        from urllib.parse import unquote, urlparse

        parsed = urlparse(file_value)
        local = unquote(parsed.path or "")
        if local.startswith("/") and len(local) > 2 and local[2] == ":":
            local = local[1:]
        file_item = Path(local)
        try:
            file_item = file_item.resolve()
        except Exception:
            file_item = file_item.absolute()
        if not file_item.exists() or not file_item.is_file():
            return {"ok": False, "reason": "forward_file_missing", "session_id": session_id}
        if not self._file_allowed(file_item):
            return self._file_blocked_result(session_id, file_item, "file")
        return None

    async def send_share(self, session_id: str, url: str, **kwargs: Any) -> Any:
        url_text = str(url or "").strip()
        if not url_text:
            return {"ok": False, "reason": "empty_share_url", "session_id": session_id}
        if not self.reply_enabled:
            return {
                "ok": False,
                "reason": "reply_disabled",
                "session_id": session_id,
                "url": url_text,
            }

        title = str(kwargs.get("title") or "").strip() or url_text
        content = str(kwargs.get("content") or "").strip()
        image = str(kwargs.get("image") or "").strip()

        data = {"url": url_text, "title": title}
        if content:
            data["content"] = content
        if image:
            data["image"] = image

        message = [
            {
                "type": "share",
                "data": data,
            }
        ]
        action_info = self._build_send_action(session_id, message)
        if not action_info.get("ok"):
            action_info.setdefault("url", url_text)
            action_info.setdefault("title", title)
            return action_info
        result = await self._send_action(
            session_id, action_info["action"], action_info["payload"], **kwargs
        )
        if isinstance(result, dict):
            result.setdefault("url", url_text)
            result.setdefault("title", title)
        return result
