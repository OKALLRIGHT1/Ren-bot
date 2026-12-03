"""WebUI Observability & Remote Control Service.

Aggregates:
- TokenUsageStore analytics (KPIs, RPM/TPM, traffic trend, 24h x 10m health timeline,
  token breakdown with reasoning & KV Cache, model ranking, recent failures)
- Real-time LLM model health & cooldown state from modules.llm
- RuntimeHealthCenter component states
- CompanionMind affective state, HeartbeatEngine status & remote control actions
- Remote WebUI access token & bind configuration
"""

from __future__ import annotations

import asyncio
import secrets
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Sequence

from core.llm.usage_store import TokenUsageStore, get_token_usage_store
from integrations.gui_access import GUI_ACCESS_TOKEN_KEY, get_or_create_gui_access_token
from modules.runtime_settings import load_runtime_settings, update_runtime_settings
from modules.task_registry import get_caller_description
from services.companion_mind import load_companion_settings, save_companion_settings

WEBUI_REMOTE_ENABLED_KEY = "webui_remote_enabled"
WEBUI_REMOTE_TOKEN_KEY = "webui_remote_token"


def get_effective_webui_remote_token(fallback_gui_token: str = "") -> str:
    """Return custom WebUI remote token if configured, else fallback to gui_access_token."""
    rt = load_runtime_settings()
    custom = str(rt.get(WEBUI_REMOTE_TOKEN_KEY) or "").strip()
    if custom:
        return custom
    if fallback_gui_token:
        return str(fallback_gui_token).strip()
    return get_or_create_gui_access_token()


class MonitorService:
    """Backend service powering the React WebUI observability & remote control console."""

    def __init__(
        self,
        *,
        app_ref: Any = None,
        store: Optional[TokenUsageStore] = None,
        configured_models_getter: Optional[Callable[[], Sequence[str]]] = None,
        started_ts: Optional[float] = None,
    ) -> None:
        self.app_ref = app_ref
        self.store = store or get_token_usage_store()
        self._configured_models_getter = configured_models_getter or self._default_configured_models
        self._started_ts = float(started_ts or time.time())

    @staticmethod
    def _default_configured_models() -> List[str]:
        try:
            from config import MODELS

            if isinstance(MODELS, dict):
                return [str(k) for k in MODELS.keys() if str(k).strip()]
        except Exception:
            pass
        return []

    def _resolve_model_keys_filter(self, model_filter: str) -> Optional[List[str]]:
        raw = str(model_filter or "__all__").strip()
        if not raw or raw == "__all__":
            return None
        if raw == "__configured__":
            return list(dict.fromkeys(self._configured_models_getter() or []))
        if raw.startswith("model:"):
            target = raw[len("model:") :].strip()
            return [target] if target else None
        return [raw]

    def _collect_model_health(self, analytics_by_model: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        try:
            import config
            import modules.llm as llm_mod

            models_cfg = getattr(config, "MODELS", {}) or {}
        except Exception:
            models_cfg = {}
            llm_mod = None

        stats_map = {str(r["model_key"]): r for r in analytics_by_model or []}
        all_keys = list(dict.fromkeys([*list(models_cfg.keys()), *list(stats_map.keys())]))
        rows: List[Dict[str, Any]] = []
        for mkey in all_keys:
            cfg = models_cfg.get(mkey) if isinstance(models_cfg, dict) else {}
            cfg = cfg if isinstance(cfg, dict) else {}
            cooldown_sec = 0.0
            if llm_mod is not None and hasattr(llm_mod, "_model_cooldown_remaining"):
                try:
                    cooldown_sec = float(llm_mod._model_cooldown_remaining(mkey) or 0.0)
                except Exception:
                    cooldown_sec = 0.0
            st = stats_map.get(mkey) or {}
            calls = int(st.get("calls") or 0)
            ok_calls = int(st.get("ok_calls") or 0)
            fail_calls = int(st.get("fail_calls") or 0)
            rate = float(st.get("success_rate") or (1.0 if calls == 0 else 0.0))
            if cooldown_sec > 0:
                health_status = "cooldown"
            elif calls > 0 and rate < 0.5:
                health_status = "error"
            elif calls > 0 and fail_calls > 0:
                health_status = "degraded"
            else:
                health_status = "healthy"
            rows.append(
                {
                    "model_key": str(mkey),
                    "model_name": str(cfg.get("model") or ""),
                    "provider": str(cfg.get("provider") or cfg.get("api_style") or "custom"),
                    "configured": mkey in models_cfg,
                    "status": health_status,
                    "cooldown_remaining_sec": int(round(cooldown_sec)),
                    "calls": calls,
                    "ok_calls": ok_calls,
                    "fail_calls": fail_calls,
                    "success_rate": round(rate, 4),
                    "avg_duration_ms": int(st.get("avg_duration_ms") or 0),
                }
            )
        return rows

    def _collect_system_health(self) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        health_center = getattr(self.app_ref, "runtime_health", None) if self.app_ref is not None else None
        if health_center is None:
            try:
                from services.runtime_health import get_runtime_health

                health_center = get_runtime_health()
            except Exception:
                health_center = None
        if health_center is not None and hasattr(health_center, "snapshot"):
            try:
                snap = health_center.snapshot() or {}
                comps = snap.get("components") if isinstance(snap, dict) else None
                if isinstance(comps, dict):
                    for cid, info in list(comps.items())[:8]:
                        if not isinstance(info, dict):
                            continue
                        items.append(
                            {
                                "id": str(cid),
                                "label": str(info.get("label") or cid),
                                "state": str(info.get("state") or "unknown"),
                                "summary": str(info.get("summary") or ""),
                            }
                        )
            except Exception:
                pass
        if not items:
            items.append(
                {
                    "id": "usage_store",
                    "label": "Token 账本",
                    "state": "healthy",
                    "summary": "SQLite WAL 正常",
                }
            )
        return items

    def _collect_companion_state(self) -> Dict[str, Any]:
        try:
            import config

            dnd = bool(getattr(config, "DND_MODE", False))
        except Exception:
            dnd = False

        hb_cfg = load_companion_settings()
        rt_settings = load_runtime_settings()
        napcat_owners = rt_settings.get("napcat_owner_user_ids")
        canonical_qq = ""
        if isinstance(napcat_owners, list) and napcat_owners:
            canonical_qq = str(napcat_owners[0] or "").strip()
        elif isinstance(napcat_owners, str) and napcat_owners.strip():
            canonical_qq = napcat_owners.replace(";", ",").split(",")[0].strip()
        if not canonical_qq:
            try:
                from config import NAPCAT_OWNER_USER_IDS

                if NAPCAT_OWNER_USER_IDS:
                    canonical_qq = str(NAPCAT_OWNER_USER_IDS[0] or "").strip()
            except Exception:
                pass
        resolved_qq_owner = canonical_qq or hb_cfg.heartbeat_qq_owner_id
        mind_state: Dict[str, Any] = {}
        open_loops: List[Dict[str, Any]] = []
        proactive_today = 0

        active_char = {
            "id": "default",
            "name": "Suzu",
            "user_address": "Master",
            "current_costume": "",
        }
        try:
            from modules.character_manager import character_manager

            ch = character_manager.get_active_character() or {}
            if isinstance(ch, dict):
                active_char = {
                    "id": str(ch.get("id") or "default"),
                    "name": str(ch.get("name") or "Suzu"),
                    "user_address": str(ch.get("user_address") or "Master"),
                    "current_costume": str(ch.get("current_costume") or ""),
                }
        except Exception:
            pass

        core_memory_preview = ""
        plugin_stats = {"total": 0, "enabled": 0}
        if self.app_ref is not None:
            pm = getattr(self.app_ref, "plugin_manager", None)
            if pm is not None and isinstance(getattr(pm, "plugins", None), dict):
                total_p = len(pm.plugins)
                disabled_p = len(getattr(pm, "disabled_plugins", set()) or set())
                plugin_stats = {"total": total_p, "enabled": max(0, total_p - disabled_p)}

        chat_svc = getattr(self.app_ref, "chat_service", None) if self.app_ref is not None else None
        if chat_svc is not None:
            mind = getattr(chat_svc, "companion_mind", None)
            if mind is not None and hasattr(mind, "refresh_natural_drift"):
                try:
                    now_dt = datetime.now()
                    snap = mind.refresh_natural_drift(now_dt)
                    daily_scene = ""
                    if hasattr(mind, "scenes_for") and hasattr(mind, "_period_bucket"):
                        scenes = mind.scenes_for(active_char["id"] or "default", now_dt)
                        daily_scene = str(scenes.get(mind._period_bucket(now_dt), "") or "")
                    mind_state = {
                        "valence": round(float(snap.valence), 3),
                        "arousal": round(float(snap.arousal), 3),
                        "energy": round(float(snap.energy), 3),
                        "closeness": round(float(snap.closeness), 3),
                        "emotion": str(snap.emotion or "neutral"),
                        "inner_note": str(daily_scene or snap.inner_note or ""),
                        "daily_scene": daily_scene,
                    }
                except Exception:
                    pass
            smart = getattr(chat_svc, "smart_memory", None)
            if smart is not None and hasattr(smart, "get_or_bootstrap_block"):
                try:
                    blk = smart.get_or_bootstrap_block("owner", active_char["id"] or "default")
                    core_memory_preview = blk.render_for_prompt(max_chars=420)
                    for lp in getattr(blk, "open_loops", []) or []:
                        if not getattr(lp, "resolved", False):
                            open_loops.append(
                                {
                                    "id": str(lp.id),
                                    "topic": str(lp.topic),
                                    "emotion_tone": str(lp.emotion_tone or "gentle"),
                                    "notified_count": int(lp.notified_count or 0),
                                }
                            )
                except Exception:
                    pass
            hb = getattr(chat_svc, "heartbeat_engine", None)
            if hb is not None:
                proactive_today = int(getattr(hb, "proactive_count_today", 0) or 0)

        return {
            "dnd_mode": dnd,
            "active_character": active_char,
            "core_memory_preview": core_memory_preview,
            "plugin_stats": plugin_stats,
            "heartbeat": {
                "enabled": hb_cfg.heartbeat_enabled,
                "desktop_enabled": hb_cfg.heartbeat_desktop_enabled,
                "qq_fallback_enabled": hb_cfg.heartbeat_qq_fallback_enabled,
                "qq_owner_id": resolved_qq_owner,
                "away_minutes": hb_cfg.heartbeat_away_minutes,
                "interval_minutes": hb_cfg.heartbeat_interval_minutes,
                "daily_cap": hb_cfg.heartbeat_daily_cap,
                "min_cooldown_minutes": hb_cfg.heartbeat_min_cooldown_minutes,
                "proactive_count_today": proactive_today,
                "quiet_hours_enabled": hb_cfg.heartbeat_quiet_hours_enabled,
                "quiet_start_hour": hb_cfg.heartbeat_quiet_start_hour,
                "quiet_end_hour": hb_cfg.heartbeat_quiet_end_hour,
                "sleep_time_consolidation_enabled": hb_cfg.sleep_time_consolidation_enabled,
            },
            "mind": mind_state,
            "open_loops": open_loops[:8],
        }

    def get_overview(
        self,
        *,
        days: Optional[int] = 1,
        model_filter: str = "__all__",
        task_type: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        model_keys = self._resolve_model_keys_filter(model_filter)
        analytics = self.store.query_dashboard_analytics(
            days=days,
            model_keys=model_keys,
            task_type=task_type or None,
            now=now,
        )
        summary = analytics["summary"]
        for row in summary["by_caller"]:
            row["description"] = get_caller_description(row["caller"]) or row["task_type"]

        configured = list(dict.fromkeys(self._configured_models_getter() or []))
        seen_models = self.store.list_seen_models()
        seen_tasks = self.store.list_seen_task_types()
        rt = load_runtime_settings()

        return {
            "ok": True,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "system": {
                "name": "Suzu V2 Micro-Kernel",
                "uptime_sec": int(max(0.0, time.time() - self._started_ts)),
                "db_path": str(self.store.db_path),
                "remote_enabled": bool(rt.get(WEBUI_REMOTE_ENABLED_KEY, False)),
                "configured_model_count": len(configured),
            },
            "health": self._collect_system_health(),
            "kpi": analytics["kpi"],
            "traffic_series": analytics["traffic_series"],
            "health_timeline": analytics["health_timeline"],
            "token_breakdown": analytics["token_breakdown"],
            "by_model": summary["by_model"],
            "by_caller": summary["by_caller"],
            "by_day": summary["by_day"],
            "model_health": self._collect_model_health(summary["by_model"]),
            "recent_failures": analytics["recent_failures"],
            "companion": self._collect_companion_state(),
            "filters": {
                "configured_models": configured,
                "seen_models": seen_models,
                "seen_task_types": seen_tasks,
            },
        }

    def get_recent(
        self,
        *,
        limit: int = 120,
        days: Optional[int] = 7,
        model_filter: str = "__all__",
        task_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        model_keys = self._resolve_model_keys_filter(model_filter)
        rows = self.store.query_recent(
            limit=limit,
            days=days,
            model_keys=model_keys,
            task_type=task_type or None,
        )
        return {"ok": True, "items": rows}

    def get_pricing(self) -> Dict[str, Any]:
        configured = list(dict.fromkeys(self._configured_models_getter() or []))
        seen = self.store.list_seen_models()
        pricing = self.store.get_pricing()
        all_keys = list(dict.fromkeys([*configured, *seen, *pricing.keys()]))
        items = []
        for k in all_keys:
            row = pricing.get(k) or {
                "model_key": k,
                "input_per_1m": 0.0,
                "cached_input_per_1m": 0.0,
                "output_per_1m": 0.0,
                "currency": "CNY",
                "updated_at": "",
            }
            items.append({**row, "configured": k in configured})
        return {"ok": True, "items": items}

    def save_pricing(self, items: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        saved = 0
        for item in items or ():
            if not isinstance(item, dict):
                continue
            mkey = str(item.get("model_key") or "").strip()
            if not mkey:
                continue
            self.store.set_model_pricing(
                mkey,
                input_per_1m=float(item.get("input_per_1m") or 0.0),
                cached_input_per_1m=float(item.get("cached_input_per_1m") or 0.0),
                output_per_1m=float(item.get("output_per_1m") or 0.0),
                currency=str(item.get("currency") or "CNY"),
            )
            saved += 1
        return {"ok": True, "saved": saved}

    def clear_usage(self) -> Dict[str, Any]:
        removed = self.store.clear_usage()
        return {"ok": True, "removed": removed}

    def apply_remote_control(self, action: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        act = str(action or "").strip().lower()
        data = payload if isinstance(payload, dict) else {}

        if act == "set_dnd":
            enabled = bool(data.get("enabled"))
            if self.app_ref is not None and hasattr(self.app_ref, "set_dnd_mode"):
                self.app_ref.set_dnd_mode(enabled)
            else:
                try:
                    import config

                    config.DND_MODE = enabled
                except Exception:
                    pass
                update_runtime_settings({"dnd_mode": enabled})
            return {"ok": True, "dnd_mode": enabled}

        if act == "update_heartbeat":
            allowed = {
                "heartbeat_enabled",
                "heartbeat_desktop_enabled",
                "heartbeat_qq_fallback_enabled",
                "heartbeat_qq_owner_id",
                "heartbeat_away_minutes",
                "heartbeat_interval_minutes",
                "heartbeat_daily_cap",
                "heartbeat_min_cooldown_minutes",
                "heartbeat_quiet_hours_enabled",
                "heartbeat_quiet_start_hour",
                "heartbeat_quiet_end_hour",
                "sleep_time_consolidation_enabled",
            }
            patch = {k: v for k, v in data.items() if k in allowed}
            cfg = save_companion_settings(patch)
            return {
                "ok": True,
                "heartbeat_enabled": cfg.heartbeat_enabled,
                "sleep_time_consolidation_enabled": cfg.sleep_time_consolidation_enabled,
            }

        if act == "trigger_heartbeat":
            chat_svc = getattr(self.app_ref, "chat_service", None) if self.app_ref is not None else None
            hb = getattr(chat_svc, "heartbeat_engine", None) if chat_svc is not None else None
            loop = getattr(self.app_ref, "loop", None) if self.app_ref is not None else None
            if hb is None or loop is None:
                return {"ok": False, "error": "heartbeat_engine_not_running"}
            asyncio.run_coroutine_threadsafe(hb.evaluate_and_maybe_speak(force=True), loop)
            return {"ok": True, "message": "已提交实时心跳评估任务"}

        if act == "trigger_sleep_consolidation":
            chat_svc = getattr(self.app_ref, "chat_service", None) if self.app_ref is not None else None
            smart = getattr(chat_svc, "smart_memory", None) if chat_svc is not None else None
            loop = getattr(self.app_ref, "loop", None) if self.app_ref is not None else None
            if smart is None or loop is None:
                return {"ok": False, "error": "smart_memory_not_running"}
            asyncio.run_coroutine_threadsafe(smart.run_sleep_consolidation(force=True), loop)
            return {"ok": True, "message": "已提交后台记忆反刍任务"}

        return {"ok": False, "error": f"unknown_action:{act}"}

    def get_remote_access_config(self, *, host: str = "127.0.0.1", port: int = 8097, fallback_token: str = "") -> Dict[str, Any]:
        rt = load_runtime_settings()
        token = get_effective_webui_remote_token(fallback_token)
        custom_set = bool(str(rt.get(WEBUI_REMOTE_TOKEN_KEY) or "").strip())
        return {
            "ok": True,
            "remote_enabled": bool(rt.get(WEBUI_REMOTE_ENABLED_KEY, False)),
            "custom_token_set": custom_set,
            "token": token,
            "token_preview": (token[:6] + "…" + token[-4:]) if len(token) > 12 else token,
            "listen_host": host,
            "listen_port": port,
            "local_url": f"http://127.0.0.1:{port}/webui/",
        }

    def save_remote_access_config(self, payload: Dict[str, Any], *, fallback_token: str = "") -> Dict[str, Any]:
        data = payload if isinstance(payload, dict) else {}
        patch: Dict[str, Any] = {}
        if "remote_enabled" in data:
            patch[WEBUI_REMOTE_ENABLED_KEY] = bool(data["remote_enabled"])
        if data.get("regenerate_token"):
            patch[WEBUI_REMOTE_TOKEN_KEY] = secrets.token_urlsafe(24)
        elif "custom_token" in data:
            tok = str(data.get("custom_token") or "").strip()
            if tok and len(tok) < 8:
                return {"ok": False, "error": "token_too_short_min_8_chars"}
            patch[WEBUI_REMOTE_TOKEN_KEY] = tok
        if patch:
            update_runtime_settings(patch)
        return self.get_remote_access_config(fallback_token=fallback_token)
