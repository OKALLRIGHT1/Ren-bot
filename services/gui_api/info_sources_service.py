from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from services.gui_api.models_service import SecretUpdate
from services.info_sources.factory import (
    get_info_sources,
    invalidate_info_sources,
    provider_token,
    secret_owner,
)
from services.info_sources.service import has_weather_location

ALAPI_SECRET_PLUGIN_TRIGGER = "magic_daily"
ALAPI_SECRET_KEY = "api_token"


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _client_endpoint_summary(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(row.get("id") or ""),
        "name": str(row.get("name") or row.get("id") or ""),
        "method": str(row.get("method") or "GET").upper(),
        "path": str(row.get("path") or ""),
    }


def _client_endpoint(row: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(row or {})
    return {
        "id": str(data.get("id") or ""),
        "name": str(data.get("name") or data.get("id") or ""),
        "method": str(data.get("method") or "GET").upper(),
        "path": str(data.get("path") or ""),
        "params": _as_dict(data.get("params")),
        "cache_ttl_sec": int(data.get("cache_ttl_sec") or 0),
    }


def _client_provider(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(row.get("id") or ""),
        "name": str(row.get("name") or row.get("id") or ""),
        "base_url": str(row.get("base_url") or ""),
        "token_param": str(row.get("token_param", "token")),
    }


class InfoSourcesGuiService:
    """Structured info-source endpoints/token management for Qt and /gui HTTP."""

    def __init__(
        self,
        *,
        source_root: str | Path,
        secret_store: Any = None,
        manager: Any = None,
        provider_id: str = "alapi",
    ) -> None:
        self.source_root = Path(source_root)
        self.secret_store = secret_store
        self.provider_id = str(provider_id or "alapi")
        if manager is not None:
            self.manager = manager
        else:
            from services.info_sources.config_manager import InfoSourceConfigManager

            self.manager = InfoSourceConfigManager.for_root(
                self.source_root, provider_id=self.provider_id
            )

    def _has_token(self, provider_id: str = "alapi"):
        provider = str(provider_id or "alapi").strip() or "alapi"
        if self.secret_store is None:
            return False
        try:
            owner = secret_owner(provider)
            if self.secret_store.get_secret(owner, ALAPI_SECRET_KEY):
                return True
        except Exception:
            pass
        return False

    def _list_capabilities(self) -> list[Dict[str, Any]]:
        try:
            service = get_info_sources(self.source_root)
            return [
                {"id": cap, "available": bool(service.is_available(cap))}
                for cap in service.list_capabilities()
            ]
        except Exception:
            return []

    def list_overview(self, provider_id: str = "") -> Dict[str, Any]:
        provider = str(provider_id or self.provider_id or "alapi").strip() or "alapi"
        try:
            self.manager.set_provider(provider)
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "invalid_provider"}
        try:
            providers = [_client_provider(item) for item in self.manager.list_providers()]
            endpoints = [
                _client_endpoint_summary(item) for item in self.manager.list_endpoints()
            ]
            provider_config = _client_provider(self.manager.load_provider_config(provider))
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        has_token = self._has_token(provider)
        has_alapi = has_token if provider == "alapi" else self._has_token("alapi")
        return {
            "ok": True,
            "data": {
                "provider_id": provider,
                "providers": providers,
                "provider": provider_config,
                "endpoints": endpoints,
                "capabilities": self._list_capabilities(),
                "has_token": has_token,
                "has_alapi_token": has_alapi,
            },
        }

    def get_endpoint(self, endpoint_id: str, *, provider_id: str = "") -> Dict[str, Any]:
        provider = str(provider_id or self.provider_id or "alapi").strip() or "alapi"
        endpoint_id = str(endpoint_id or "").strip()
        if not endpoint_id:
            return {"ok": False, "error": "invalid_id"}
        try:
            self.manager.set_provider(provider)
            data = self.manager.load_endpoint(endpoint_id)
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "not_found"}
        return {"ok": True, "data": _client_endpoint(data)}

    def save_endpoint(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = _as_dict(payload)
        provider = str(body.get("provider_id") or self.provider_id or "alapi").strip() or "alapi"
        try:
            self.manager.set_provider(provider)
            path = self.manager.save_endpoint(body)
            saved = self.manager.load_endpoint(str(body.get("id") or ""))
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "save_failed"}
        invalidate_info_sources()
        data = _client_endpoint(saved)
        data["file"] = str(path)
        data["provider_id"] = provider
        return {"ok": True, "data": data}

    def save_provider(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = _as_dict(payload)
        try:
            path = self.manager.save_provider_config(body)
            saved = self.manager.load_provider_config(str(body.get("id") or ""))
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "provider_save_failed"}
        invalidate_info_sources()
        data = _client_provider(saved)
        data["file"] = str(path)
        return {"ok": True, "data": data}

    def build_draft(self, text: str) -> Dict[str, Any]:
        raw = str(text or "").strip()
        if not raw:
            return {"ok": False, "error": "empty_text"}
        try:
            draft = self.manager.build_alapi_draft_from_text(raw)
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "draft_failed"}
        return {"ok": True, "data": _client_endpoint(draft)}

    def update_token(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = _as_dict(payload)
        provider = str(body.get("provider_id") or "alapi").strip() or "alapi"
        secret = SecretUpdate.parse(body.get("api_token", body.get("token")))
        if secret.action == "keep":
            has_token = self._has_token(provider)
            return {
                "ok": True,
                "data": {
                    "provider_id": provider,
                    "has_token": has_token,
                    "has_alapi_token": has_token if provider == "alapi" else self._has_token("alapi"),
                    "updated": False,
                },
            }
        if self.secret_store is None or not hasattr(self.secret_store, "set_secret"):
            return {"ok": False, "error": "secret_store_unavailable"}
        value = "" if secret.action == "clear" else str(secret.value or "").strip()
        try:
            self.secret_store.set_secret(
                secret_owner(provider), ALAPI_SECRET_KEY, value
            )
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "token_save_failed"}
        invalidate_info_sources()
        has_token = self._has_token(provider)
        return {
            "ok": True,
            "data": {
                "provider_id": provider,
                "has_token": has_token,
                "has_alapi_token": has_token if provider == "alapi" else self._has_token("alapi"),
                "updated": True,
            },
        }

    @staticmethod
    def _friendly_summary(capability: str, summary: str, data: Any) -> str:
        raw_summary = str(summary or "").strip()
        looks_json = raw_summary.startswith("{") or raw_summary.startswith("[")
        if raw_summary and not looks_json:
            return raw_summary
        if isinstance(data, dict):
            if capability == "hitokoto":
                quote = str(data.get("hitokoto") or "").strip()
                src = str(data.get("from") or data.get("from_who") or "").strip()
                if quote:
                    return f"「{quote}」" + (f" —— {src}" if src else "")
            if capability == "lunar":
                parts = []
                lunar_cn = "".join(
                    str(data.get(k) or "")
                    for k in ("lunar_year_chinese", "lunar_month_chinese", "lunar_day_chinese")
                ).strip()
                if lunar_cn:
                    parts.append(f"农历：{lunar_cn}")
                gz = " ".join(
                    str(data.get(k) or "")
                    for k in ("ganzhi_year", "ganzhi_month", "ganzhi_day")
                    if data.get(k)
                ).strip()
                if gz:
                    parts.append(f"干支：{gz}")
                zodiac = str(data.get("animal") or data.get("shengxiao") or "").strip()
                if zodiac:
                    parts.append(f"生肖：{zodiac}")
                for k, label in (("suit", "宜"), ("avoid", "忌"), ("yi", "宜"), ("ji", "忌")):
                    val = data.get(k)
                    if isinstance(val, list) and val:
                        parts.append(f"{label}：{'、'.join(str(x) for x in val[:8])}")
                    elif isinstance(val, str) and val.strip():
                        parts.append(f"{label}：{val.strip()}")
                if parts:
                    return "\n".join(parts)
        return "" if looks_json else raw_summary

    async def quick_query(
        self,
        payload: Dict[str, Any],
        *,
        default_city: str = "",
    ) -> Dict[str, Any]:
        from decimal import Decimal, InvalidOperation

        body = _as_dict(payload)
        capability = str(body.get("capability") or "").strip()
        if not capability:
            return {"ok": False, "error": "missing_capability"}
        params = dict(_as_dict(body.get("params")))
        for key in ("city", "day", "limit", "base", "target", "amount"):
            if key in body and key not in params and body.get(key) not in (None, ""):
                params[key] = body[key]

        if capability == "exchange_rate":
            base = str(params.pop("base", "USD") or "USD").strip().upper()
            target = str(params.pop("target", "CNY") or "CNY").strip().upper()
            raw_amount = params.pop("amount", 1)
            try:
                amount = Decimal(str(raw_amount if raw_amount not in (None, "") else 1))
                if not amount.is_finite() or amount <= 0:
                    raise InvalidOperation
            except InvalidOperation:
                return {"ok": False, "error": "换算金额必须是大于 0 的有效数字"}
            if base == target:
                return {
                    "ok": True,
                    "data": {
                        "ok": True,
                        "provider": "local",
                        "capability": "exchange_rate",
                        "cached": True,
                        "summary": f"{amount:f} {base} = {amount:f} {target}（同币种）",
                        "error": "",
                        "data": {"base": base, "target": target, "rate": 1.0, "amount": float(amount), "converted": float(amount)},
                        "meta": {},
                    },
                }
            params = {"base": base, "target": target}
        else:
            params.pop("amount", None)
            amount = None

        if capability in {"weather_now", "weather_7d"} and not has_weather_location(params):
            if str(default_city or "").strip():
                params["city"] = str(default_city).strip()
        if "limit" in params:
            try:
                params["limit"] = max(1, min(50, int(params["limit"])))
            except (TypeError, ValueError):
                params.pop("limit", None)
        try:
            token = provider_token("alapi", self.secret_store)
            service = get_info_sources(self.source_root, alapi_token=token)
            result = await service.fetch(capability, **params)
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "query_failed"}

        res_data = getattr(result, "data", None)
        res_summary = str(getattr(result, "summary", "") or "")
        if capability == "exchange_rate" and getattr(result, "ok", False) and isinstance(res_data, dict):
            try:
                rate = Decimal(str(res_data.get("rate")))
                amt = amount if amount is not None else Decimal("1")
                converted = (amt * rate).quantize(Decimal("0.0001")).normalize()
                res_data = {**res_data, "amount": float(amt), "converted": float(converted)}
                date_str = str(res_data.get("date") or "")
                res_summary = (
                    f"{amt.normalize():f} {res_data.get('base')} ≈ {converted:f} {res_data.get('target')}"
                    f"（参考汇率 {rate}，日期 {date_str}）"
                )
            except Exception:
                pass
        else:
            res_summary = self._friendly_summary(capability, res_summary, res_data)

        return {
            "ok": True,
            "data": {
                "ok": bool(getattr(result, "ok", False)),
                "provider": str(getattr(result, "provider", "") or ""),
                "capability": str(getattr(result, "capability", capability) or capability),
                "cached": bool(getattr(result, "cached", False)),
                "summary": res_summary,
                "error": str(getattr(result, "error", "") or ""),
                "data": res_data,
                "meta": dict(getattr(result, "meta", {}) or {}),
            },
        }

    async def test_endpoint(
        self,
        payload: Dict[str, Any],
        *,
        request_func: Any = None,
    ) -> Dict[str, Any]:
        body = _as_dict(payload)
        provider = str(body.get("provider_id") or self.provider_id or "alapi").strip() or "alapi"
        endpoint_id = str(body.get("id") or body.get("endpoint_id") or "").strip()
        params = _as_dict(body.get("params"))
        token = provider_token(provider, self.secret_store)
        override = body.get("token")
        if isinstance(override, str) and override.strip():
            token = override.strip()
        try:
            self.manager.set_provider(provider)
            if body.get("endpoint") and isinstance(body.get("endpoint"), dict):
                result = await self.manager.test_endpoint_config(
                    body["endpoint"],
                    token=token,
                    params=params,
                    request_func=request_func,
                )
            else:
                if not endpoint_id:
                    return {"ok": False, "error": "invalid_id"}
                result = await self.manager.test_endpoint(
                    endpoint_id,
                    token=token,
                    params=params,
                    request_func=request_func,
                )
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "test_failed"}
        return {
            "ok": True,
            "data": {
                "ok": bool(getattr(result, "ok", False)),
                "provider": str(getattr(result, "provider", provider) or provider),
                "capability": str(getattr(result, "capability", endpoint_id) or endpoint_id),
                "summary": str(getattr(result, "summary", "") or ""),
                "error": str(getattr(result, "error", "") or ""),
                "data": getattr(result, "data", None),
            },
        }
