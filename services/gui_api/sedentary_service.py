from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from modules.external_settings import SEDENTARY_DEFAULTS as DEFAULT_SEDENTARY, normalize_sedentary
from services.gui_api.settings_apply import settings_apply_response

SEDENTARY_KEYS = tuple(DEFAULT_SEDENTARY)


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _int_value(value: Any, default: int, *, minimum: int = 0) -> int:
    try:
        number = int(value if value is not None else default)
    except Exception:
        number = int(default)
    return max(minimum, number)




def _str_value(value: Any, default: str = "") -> str:
    text = str(value if value is not None else default).strip()
    return text or str(default or "")


def render_sedentary_message(
    template: str,
    *,
    app_name: str = "电脑",
    active_minutes: int = 60,
) -> str:
    text = str(template or "")
    return (
        text.replace("{app_name}", str(app_name or "电脑"))
        .replace("{active_minutes}", str(max(0, int(active_minutes or 0))))
    )


class SedentaryGuiService:
    """Client-safe sedentary settings for Qt and /gui HTTP."""

    def __init__(
        self,
        *,
        load_runtime: Optional[Callable[[], Dict[str, Any]]] = None,
        update_runtime: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        apply_settings: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        defaults: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._load_runtime = load_runtime
        self._update_runtime = update_runtime
        self._apply_settings = apply_settings
        self.defaults = {**DEFAULT_SEDENTARY, **_as_dict(defaults)}

    def _runtime(self) -> Dict[str, Any]:
        if self._load_runtime is None:
            return {}
        try:
            data = self._load_runtime()
        except Exception:
            return {}
        return _as_dict(data)

    def _normalize(self, raw=None):
        return normalize_sedentary(raw or {}, self.defaults)

    def _client_payload(self, settings: Dict[str, Any]) -> Dict[str, Any]:
        data = dict(settings)
        reminder = int(data["sedentary_reminder_minutes"])
        data["preview"] = {
            "title": data["sedentary_popup_title"],
            "message": render_sedentary_message(
                data["sedentary_popup_message"],
                app_name="电脑",
                active_minutes=reminder,
            ),
            "image_path": data["sedentary_popup_image_path"],
            "snooze_minutes": data["sedentary_popup_snooze_minutes"],
            "auto_close_seconds": data["sedentary_popup_auto_close_seconds"],
            "app_name": "电脑",
            "active_minutes": reminder,
        }
        return data

    def get_settings(self) -> Dict[str, Any]:
        settings = self._normalize(self._runtime())
        return {"ok": True, "data": self._client_payload(settings)}

    def save_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = _as_dict(payload)
        if not body:
            return {"ok": False, "error": "empty_payload"}
        normalized = self._normalize(body)
        patch = {key: normalized[key] for key in SEDENTARY_KEYS if key in body}
        if self._update_runtime is None:
            return {"ok": False, "error": "runtime_store_unavailable"}
        try:
            settings = self._normalize(self._update_runtime(patch))
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "save_failed"}
        return settings_apply_response(self._client_payload(settings), patch, self._apply_settings, "sedentary_live_applied")

    def preview(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        body = _as_dict(payload)
        base = self._normalize({**self._runtime(), **body})
        app_name = _str_value(body.get("app_name"), "电脑") or "电脑"
        active_minutes = _int_value(
            body.get("active_minutes"),
            int(base["sedentary_reminder_minutes"]),
            minimum=0,
        )
        return {
            "ok": True,
            "data": {
                "title": base["sedentary_popup_title"],
                "message": render_sedentary_message(
                    base["sedentary_popup_message"],
                    app_name=app_name,
                    active_minutes=active_minutes,
                ),
                "image_path": base["sedentary_popup_image_path"],
                "snooze_minutes": base["sedentary_popup_snooze_minutes"],
                "auto_close_seconds": base["sedentary_popup_auto_close_seconds"],
                "app_name": app_name,
                "active_minutes": active_minutes,
                "settings": base,
            },
        }
