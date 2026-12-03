from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from services.gui_api.settings_apply import settings_apply_response
from services.gui_api.models_service import SecretUpdate


from modules.external_settings import QQ_DEFAULTS as DEFAULTS, normalize_qq


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


class QqGatewayGuiService:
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
        self.defaults = {**DEFAULTS, **_as_dict(defaults)}

    def _runtime(self) -> Dict[str, Any]:
        if self._load_runtime is None:
            return {}
        try:
            return _as_dict(self._load_runtime())
        except Exception:
            return {}

    def _normalize(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        return normalize_qq(raw, self.defaults)

    def _client(self, settings: Dict[str, Any]) -> Dict[str, Any]:
        data = dict(settings)
        data["napcat_voice_reply_probability"] /= 100
        access = str(data.pop("napcat_access_token") or "")
        api = str(data.pop("napcat_api_token") or "")
        data["has_access_token"] = bool(access.strip())
        data["has_api_token"] = bool(api.strip())
        data["napcat_access_token"] = "********" if access.strip() else ""
        data["napcat_api_token"] = "********" if api.strip() else ""
        return data

    def get_settings(self) -> Dict[str, Any]:
        settings = self._normalize(self._runtime())
        return {"ok": True, "data": self._client(settings)}

    def save_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = _as_dict(payload)
        if not body:
            return {"ok": False, "error": "empty_payload"}
        if self._update_runtime is None:
            return {"ok": False, "error": "runtime_store_unavailable"}
        values = {key: body[key] for key in DEFAULTS if key in body}
        for key in ("napcat_access_token", "napcat_api_token"):
            if key in values:
                secret = SecretUpdate.parse(values[key])
                if secret.action == "keep":
                    del values[key]
                else:
                    values[key] = secret.apply("")
        # The HTTP contract represents probability as a fraction.
        if "napcat_voice_reply_probability" in values:
            try:
                fraction = float(values["napcat_voice_reply_probability"])
                values["napcat_voice_reply_probability"] = round(100 * max(0.0, min(1.0, fraction)))
            except (TypeError, ValueError, OverflowError):
                return {"ok": False, "error": "invalid_probability"}
        normalized = self._normalize(values)
        patch = {key: normalized[key] for key in values}
        try:
            settings = self._normalize(self._update_runtime(patch))
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "save_failed"}
        return settings_apply_response(self._client(settings), patch, self._apply_settings, "napcat_live_applied")
