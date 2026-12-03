from __future__ import annotations

import asyncio
import inspect
import json
from dataclasses import replace
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Optional

from services.info_sources.cache import QueryCache
from services.info_sources.config_manager import configured_sources
from services.info_sources.providers.public import CHINA_TZ
from services.info_sources.models import InfoSourceProvider, InfoSourceResult
from services.info_sources.providers.alapi import AlapiProvider
from services.info_sources.providers.anilist import AnilistAnimeProvider

Fetcher = Callable[..., Any]

DEFAULT_DAILY_FALLBACKS = {
    "today_anime": [],
    "bili_hot": [],
    "hitokoto": {"hitokoto": "", "from": ""},
    "moyu": [],
    "world_news": [],
    "it_news": [],
}

SOURCE_ALIASES = {"world_news": ("world_news", "zaobao"), "holiday": ("holiday", "moyu")}
LIST_CAPABILITIES = {"today_anime", "world_news", "holiday", "bili_hot", "it_news"}
DEFAULT_TTL = {"weather_now": 600, "weather_7d": 1800, "today_anime": 86400, "world_news": 1800,
               "holiday": 86400, "bili_hot": 600, "it_news": 1800, "exchange_rate": 3600, "hitokoto": 3600}

NUMBER_PREFIX_PATTERN = re.compile(r"^\d+[\.\、\s]*")


class InfoSourceService:
    def __init__(
        self,
        token_getter: Callable[[], str],
        alapi_provider: Optional[AlapiProvider] = None,
        providers: Optional[Iterable[InfoSourceProvider]] = None,
        builtin_fetchers: Optional[Dict[str, Fetcher]] = None,
        endpoint_dir: str | Path | None = None,
        source_root: str | Path | None = None,
        daily_fallbacks: Optional[Dict[str, Any]] = None,
        include_default_providers: bool = True,
    ):
        self.providers = list(providers or [])
        if alapi_provider is None and endpoint_dir is not None:
            alapi_provider = AlapiProvider(endpoint_dir, token_getter)
        if alapi_provider is not None and alapi_provider not in self.providers:
            self.providers.insert(0, alapi_provider)
        if source_root is not None:
            self.providers[:0] = configured_sources(source_root, lambda name: token_getter() if name == "alapi" else "")
        self.builtin_fetchers = dict(builtin_fetchers or {})
        if include_default_providers and "today_anime" not in self.builtin_fetchers and not any(
            p.name == "anilist" for p in self.providers
        ):
            self.providers.append(AnilistAnimeProvider())
        self.daily_fallbacks = {**DEFAULT_DAILY_FALLBACKS, **dict(daily_fallbacks or {})}
        self.cache = QueryCache()
        self.daily_cache = None
        self.catalog_signature = ""

    def list_capabilities(self) -> list[str]:
        capabilities = set(self.builtin_fetchers)
        for provider in self.providers:
            capabilities.update(provider.list_capabilities())
        capabilities.update(name for name, aliases in SOURCE_ALIASES.items() if capabilities.intersection(aliases))
        return sorted(capabilities)

    def _sources(self, capability):
        for provider in self.providers:
            available = getattr(provider, "is_available", None) or provider.has_capability
            for name in SOURCE_ALIASES.get(capability, (capability,)):
                if available(name):
                    yield provider, name
                    break

    def is_available(self, capability):
        return capability in self.builtin_fetchers or next(self._sources(capability), None) is not None

    async def fetch(self, capability: str, **params: Any) -> InfoSourceResult:
        capability = str(capability).strip()
        if capability in ("weather_now", "weather_7d") and not has_weather_location(params):
            return InfoSourceResult(False, capability, error="请告诉我要查询哪个城市的天气。")
        limit = None
        if capability in LIST_CAPABILITIES:
            limit = self._param_limit(params, 5)
            params.pop("limit", None)
            params.pop("max_count", None)
        if capability == "today_anime":
            # Both consumers fetch the same page, then select their own display length.
            params["limit"] = max(50, limit)
        key = (capability, json.dumps(params, ensure_ascii=False, sort_keys=True))
        result = await self.cache.read(key, lambda: self._fetch_source(capability, params))
        if limit and isinstance(result.data, list):
            return replace(result, data=result.data[:limit], summary="")
        return result

    async def _fetch_source(self, capability, params):
        today = datetime.now(CHINA_TZ).date()
        if self.daily_cache and capability == "today_anime" and params["limit"] == 50:
            saved = self.daily_cache.read_today("today_anime_full", today)
            if isinstance(saved, dict) and saved.get("signature") == self.catalog_signature and saved.get("data"):
                return InfoSourceResult(True, capability, saved["provider"], saved["data"], cached=True,
                                        meta={"timezone": "Asia/Shanghai"}), 86400
        errors = []
        for provider, source in self._sources(capability):
            try:
                result = await provider.fetch(source, **params)
                if result.ok:
                    data = result.data
                    if capability == "holiday":
                        data = self._holiday_rows(data, today)
                    elif capability == "world_news":
                        data = self._normalize_world_news(data, 200)
                    elif capability == "hitokoto":
                        data = self._normalize_hitokoto(data)
                    if data is not None and (capability not in LIST_CAPABILITIES or data):
                        result = replace(result, capability=capability, data=data)
                        ttl = result.meta.get("cache_ttl_sec", DEFAULT_TTL.get(capability, 0))
                        if capability in {"today_anime", "holiday", "world_news"}:
                            result.meta["timezone"] = "Asia/Shanghai"
                        if self.daily_cache and capability == "today_anime" and params["limit"] == 50 and ttl == 86400:
                            try:
                                self.daily_cache.write_today("today_anime_full", {"provider": result.provider, "data": data, "signature": self.catalog_signature}, today)
                            except OSError:
                                pass  # The query succeeded even if the disk cache is unavailable.
                        return result, ttl
                errors.append(f"{provider.name}: {result.error or '没有可用数据'}")
            except Exception as exc:
                errors.append(f"{provider.name}: {exc}")
        fetcher = self.builtin_fetchers.get(capability)
        if fetcher is not None:
            try:
                data = await self._call_fetcher(fetcher, **params)
                return InfoSourceResult(self._has_value(data), capability, "builtin", data), 0
            except Exception as exc:
                errors.append(str(exc))
        return InfoSourceResult(False, capability, error=" / ".join(errors) or f"没有可用数据源：{capability}"), 0

    @staticmethod
    def _holiday_rows(data, today):
        if isinstance(data, dict):
            data = data.get("days") or data.get("list")
        rows = []
        for entry in data or []:
            if not isinstance(entry, dict) or entry.get("is_off_day") not in (0, 1, "0", "1"):
                continue
            try:
                stamp = date.fromisoformat(entry.get("date", ""))
            except (ValueError, TypeError):
                continue
            if stamp >= today and entry.get("name"):
                rows.append({"name": entry["name"], "date": stamp.isoformat(),
                             "is_off_day": int(entry["is_off_day"]), "days_left": (stamp - today).days})
        return sorted(rows, key=lambda item: item["date"])

    async def fetch_daily_bundle(
        self,
        max_anime_count: int,
        max_news_count: int,
        max_hotword_count: int,
        max_holiday_count: int,
    ) -> Dict[str, Any]:
        specs = [
            (
                "today_anime",
                {"limit": max_anime_count, "max_count": max_anime_count},
                self._slice_fallback("today_anime", max_anime_count),
            ),
            (
                "bili_hot",
                {"limit": max_hotword_count, "max_count": max_hotword_count},
                self._slice_fallback("bili_hot", max_hotword_count),
            ),
            ("hitokoto", {}, self.daily_fallbacks["hitokoto"]),
            (
                "moyu",
                {"limit": max_holiday_count, "max_count": max_holiday_count},
                self._slice_fallback("moyu", max_holiday_count),
            ),
            (
                "world_news",
                {"limit": max_news_count, "max_count": max_news_count},
                self._slice_fallback("world_news", max_news_count),
            ),
            (
                "it_news",
                {"limit": max_news_count, "max_count": max_news_count},
                self._slice_fallback("it_news", max_news_count),
            ),
        ]
        results = await self._fetch_with_retry(specs)
        return {
            "anime_list": results[0],
            "bili_hotwords": results[1],
            "hitokoto_data": results[2],
            "moyu_list": results[3],
            "world_news": results[4],
            "it_news": results[5],
        }

    async def _fetch_with_retry(self, specs: Iterable[tuple[str, Dict[str, Any], Any]]) -> list[Any]:
        spec_list = list(specs)
        best_results: list[Any] = [None for _ in spec_list]
        pending = list(range(len(spec_list)))
        for _attempt in range(2):
            round_results = await asyncio.gather(
                *[
                    self._fetch_daily_source(spec_list[idx][0], spec_list[idx][1])
                    for idx in pending
                ]
            )
            next_pending = []
            for pos, result in enumerate(round_results):
                source_idx = pending[pos]
                if self._has_value(result):
                    best_results[source_idx] = result
                else:
                    next_pending.append(source_idx)
            pending = next_pending
            if not pending:
                break
        final = []
        for idx, result in enumerate(best_results):
            fallback = spec_list[idx][2]
            final.append(result if self._has_value(result) else fallback)
        return final

    async def _fetch_daily_source(self, capability: str, params: Dict[str, Any]) -> Any:
        if capability == "moyu":
            # The report shows one countdown per holiday. The query tool also exposes makeup workdays.
            result = await self.fetch("holiday", limit=366)
            if result.ok:
                return self._normalize_holidays(result.data, self._param_limit(params, 3))
            if "moyu" not in self.builtin_fetchers:
                return None
        result = await self.fetch(capability, **params)
        return result.data if result.ok else None

    def _param_limit(self, params: Dict[str, Any], default: int) -> int:
        for key in ("limit", "max_count"):
            try:
                value = int(params.get(key))
            except Exception:
                continue
            if value > 0:
                return value
        return default

    def _normalize_world_news(self, data: Any, max_count: int) -> list[str]:
        news_data = data.get("news") if isinstance(data, dict) else data
        if not isinstance(news_data, list):
            return []
        result: list[str] = []
        for item in news_data:
            if not isinstance(item, str):
                continue
            cleaned = NUMBER_PREFIX_PATTERN.sub("", item.strip())
            if cleaned:
                result.append(cleaned)
            if len(result) >= max_count:
                break
        return result

    def _normalize_hitokoto(self, data: Any) -> Dict[str, str]:
        if not isinstance(data, dict):
            return {}
        from_value = data.get("from") or data.get("from_who") or ""
        from_text = str(from_value or "").strip()
        if not from_text or from_text == "网络":
            from_text = "佚名"
        return {
            "hitokoto": str(data.get("hitokoto") or "").strip(),
            "from": from_text,
        }

    def _normalize_holidays(self, data: Any, max_count: int) -> list[Dict[str, Any]]:
        if not isinstance(data, list):
            return []
        days = {}
        for item in data:
            if item["is_off_day"]:
                days.setdefault(item["name"], item["days_left"])
        return [{"name": name, "days_left": count} for name, count in list(days.items())[:max_count]]

    async def _call_fetcher(self, fetcher: Fetcher, **params: Any) -> Any:
        kwargs = self._filter_kwargs(fetcher, params)
        value = fetcher(**kwargs)
        if inspect.isawaitable(value):
            return await value
        return value

    def _filter_kwargs(self, fetcher: Fetcher, params: Dict[str, Any]) -> Dict[str, Any]:
        try:
            signature = inspect.signature(fetcher)
        except (TypeError, ValueError):
            return params
        if any(
            param.kind == inspect.Parameter.VAR_KEYWORD
            for param in signature.parameters.values()
        ):
            return params
        return {
            key: value
            for key, value in params.items()
            if key in signature.parameters
        }

    def _has_value(self, value: Any) -> bool:
        if value is None:
            return False
        if isinstance(value, (list, tuple, dict, set)) and not value:
            return False
        return True

    def _slice_fallback(self, key: str, limit: int) -> Any:
        value = self.daily_fallbacks.get(key)
        if isinstance(value, list):
            return value[:limit]
        return value



def has_weather_location(params):
    return any(str(params.get(key) or "").strip() for key in ("city", "city_id", "ip")) or all(
        params.get(key) is not None and str(params[key]).strip() for key in ("lat", "lon")
    )
