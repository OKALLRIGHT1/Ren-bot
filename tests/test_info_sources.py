from tests.helpers.optional_plugins import require_optional_plugins

import json
from datetime import date
from pathlib import Path

import pytest


def test_daily_info_cache_reads_only_today_and_cleans_old_files(tmp_path):
    from services.info_sources.daily_cache import DailyInfoCache

    cache = DailyInfoCache(tmp_path / "cache")
    today = date(2026, 7, 7)
    old_dir = tmp_path / "cache" / "today_anime"
    old_dir.mkdir(parents=True)
    (old_dir / "2026-07-06.json").write_text(
        json.dumps({"date": "2026-07-06", "data": [{"title": "old"}]}),
        encoding="utf-8",
    )

    assert cache.read_today("today_anime", today=today) is None
    assert not (old_dir / "2026-07-06.json").exists()

    cache.write_today("today_anime", [{"title": "today"}], today=today)

    assert cache.read_today("today_anime", today=today) == [{"title": "today"}]


@pytest.mark.asyncio
async def test_alapi_provider_loads_endpoint_json_and_adds_shared_token(tmp_path):
    endpoint_dir = tmp_path / "alapi"
    endpoint_dir.mkdir()
    (endpoint_dir / "weather_7d.json").write_text(
        json.dumps(
            {
                "id": "weather_7d",
                "name": "7天天气查询",
                "method": "POST",
                "path": "/api/tianqi/seven",
                "params": {
                    "city": {"type": "string", "required": False},
                    "format": {"type": "string", "required": False, "default": "json"},
                },
                "cache_ttl_sec": 60,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    calls = []

    async def fake_request(method, url, params, timeout_sec):
        calls.append((method, url, dict(params), timeout_sec))
        return {"code": 200, "data": {"city": "上海", "daily": [{"date": "2026-12-01", "weather": "多云"}]}}

    from services.info_sources.providers.alapi import AlapiProvider

    provider = AlapiProvider(
        endpoint_dir=endpoint_dir,
        token_getter=lambda: "tok_123",
        request_func=fake_request,
    )

    result = await provider.fetch("weather_7d", city="上海")

    assert result.ok is True
    assert result.provider == "alapi"
    assert result.capability == "weather_7d"
    assert result.data["city"] == "上海"
    assert calls == [
        (
            "POST",
            "https://v3.alapi.cn/api/tianqi/seven",
            {"format": "json", "token": "tok_123", "city": "上海"},
            10.0,
        )
    ]


@pytest.mark.asyncio
async def test_alapi_provider_summarizes_nested_current_weather(tmp_path):
    endpoint_dir = tmp_path / "alapi"
    endpoint_dir.mkdir()
    (endpoint_dir / "weather_now.json").write_text(
        json.dumps(
            {
                "id": "weather_now",
                "name": "ALAPI current weather",
                "method": "POST",
                "path": "/api/tianqi",
                "params": {"city": {"type": "string", "required": False}},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    async def fake_request(method, url, params, timeout_sec):
        return {
            "code": 200,
            "data": {
                "city": "上海",
                "data": {
                    "weather": "多云",
                    "temperature": "28",
                    "humidity": "61",
                    "winddirection": "东南",
                    "windpower": "3级",
                },
            },
        }

    from services.info_sources.providers.alapi import AlapiProvider

    provider = AlapiProvider(
        endpoint_dir=endpoint_dir,
        token_getter=lambda: "",
        request_func=fake_request,
    )

    result = await provider.fetch("weather_now", city="上海")

    assert result.summary != "ALAPI current weather"
    assert "上海天气：多云" in result.summary
    assert "28" in result.summary
    assert "湿度61" in result.summary
    assert "东南风3级" in result.summary
    assert "观测" in result.summary


@pytest.mark.asyncio
async def test_info_source_service_fetches_daily_bundle_with_fallbacks():
    from services.info_sources.service import InfoSourceService

    service = InfoSourceService(
        token_getter=lambda: "",
        alapi_provider=None,
        include_default_providers=False,
        daily_fallbacks={
            "hitokoto": {"hitokoto": "fallback", "from": "local"},
            "moyu": [{"name": "休息", "days_left": 1}],
            "world_news": ["World"],
        },
        builtin_fetchers={
            "today_anime": lambda limit=4: [{"title": "A", "image": "img"}],
            "bili_hot": lambda limit=4: ["热点"],
            "it_news": lambda limit=5: ["IT"],
        },
    )

    bundle = await service.fetch_daily_bundle(
        max_anime_count=1,
        max_news_count=1,
        max_hotword_count=1,
        max_holiday_count=1,
    )

    assert set(bundle) == {
        "anime_list",
        "bili_hotwords",
        "hitokoto_data",
        "moyu_list",
        "world_news",
        "it_news",
    }
    assert bundle["anime_list"] == [{"title": "A", "image": "img"}]
    assert bundle["bili_hotwords"] == ["热点"]
    assert bundle["hitokoto_data"] == {"hitokoto": "fallback", "from": "local"}
    assert bundle["moyu_list"] == [{"name": "休息", "days_left": 1}]
    assert bundle["world_news"] == ["World"]
    assert bundle["it_news"] == ["IT"]


@pytest.mark.asyncio
async def test_anilist_provider_exposes_today_anime():
    from services.info_sources.providers.anilist import AnilistAnimeProvider

    calls = []

    async def fake_request(url, payload, timeout_sec):
        calls.append((url, payload, timeout_sec))
        return {
            "data": {
                "Page": {
                    "airingSchedules": [
                        {
                            "media": {
                                "title": {
                                    "native": "测试番剧",
                                    "romaji": "Test Anime",
                                    "english": None,
                                },
                                "coverImage": {
                                    "large": "https://img.example/large.jpg",
                                    "medium": "https://img.example/medium.jpg",
                                },
                            }
                        }
                    ]
                }
            }
        }

    provider = AnilistAnimeProvider(request_func=fake_request)

    result = await provider.fetch("today_anime", limit=1)

    assert result.ok is True
    assert result.provider == "anilist"
    assert result.data == [
        {"title": "测试番剧", "image": "https://img.example/large.jpg"}
    ]
    assert calls[0][0] == "https://graphql.anilist.co"
    assert calls[0][1]["variables"]["perPage"] == 1


@pytest.mark.asyncio
async def test_info_source_service_can_fetch_today_anime_from_provider():
    from services.info_sources.providers.anilist import AnilistAnimeProvider
    from services.info_sources.service import InfoSourceService

    async def fake_request(url, payload, timeout_sec):
        return {
            "data": {
                "Page": {
                    "airingSchedules": [
                        {
                            "media": {
                                "title": {"native": "统一新番"},
                                "coverImage": {"medium": "https://img.example/a.jpg"},
                            }
                        }
                    ]
                }
            }
        }

    service = InfoSourceService(
        token_getter=lambda: "",
        providers=[AnilistAnimeProvider(request_func=fake_request)],
        include_default_providers=False,
    )

    result = await service.fetch("today_anime", limit=1)

    assert result.ok is True
    assert result.provider == "anilist"
    assert result.data == [{"title": "统一新番", "image": "https://img.example/a.jpg"}]


@pytest.mark.asyncio
async def test_info_source_service_fetches_daily_alapi_aliases_without_internal_limits(tmp_path):
    endpoint_dir = tmp_path / "alapi"
    endpoint_dir.mkdir()
    for endpoint_id, path in {
        "zaobao": "/api/zaobao",
        "hitokoto": "/api/hitokoto",
        "holiday": "/api/holiday",
    }.items():
        (endpoint_dir / f"{endpoint_id}.json").write_text(
            json.dumps(
                {
                    "id": endpoint_id,
                    "name": endpoint_id,
                    "method": "GET",
                    "path": path,
                    "params": {"format": {"type": "string", "default": "json"}}
                    if endpoint_id == "zaobao"
                    else {},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    calls = []

    async def fake_request(method, url, params, timeout_sec):
        calls.append((method, url, dict(params), timeout_sec))
        if url.endswith("/api/zaobao"):
            return {"code": 200, "data": {"news": ["1. 世界新闻", "2. 第二条"]}}
        if url.endswith("/api/hitokoto"):
            return {"code": 200, "data": {"hitokoto": "一句话", "from_who": "作者"}}
        if url.endswith("/api/holiday"):
            return {
                "code": 200,
                "data": [
                    {"name": "未来节日", "date": "2999-01-01", "is_off_day": 1},
                    {"name": "工作日", "date": "2999-01-02", "is_off_day": 0},
                ],
            }
        return {"code": 404}

    from services.info_sources.providers.alapi import AlapiProvider
    from services.info_sources.service import InfoSourceService

    provider = AlapiProvider(
        endpoint_dir=endpoint_dir,
        token_getter=lambda: "tok",
        request_func=fake_request,
    )
    service = InfoSourceService(
        token_getter=lambda: "tok",
        alapi_provider=provider,
        include_default_providers=False,
    )

    bundle = await service.fetch_daily_bundle(
        max_anime_count=1,
        max_news_count=1,
        max_hotword_count=1,
        max_holiday_count=1,
    )

    assert bundle["world_news"] == ["世界新闻"]
    assert bundle["hitokoto_data"] == {"hitokoto": "一句话", "from": "作者"}
    assert bundle["moyu_list"][0]["name"] == "未来节日"
    assert isinstance(bundle["moyu_list"][0]["days_left"], int)
    assert bundle["moyu_list"][0]["days_left"] > 0
    params_by_url = {call[1]: call[2] for call in calls}
    assert params_by_url["https://v3.alapi.cn/api/hitokoto"] == {"token": "tok"}
    assert params_by_url["https://v3.alapi.cn/api/holiday"] == {"token": "tok"}
    assert params_by_url["https://v3.alapi.cn/api/zaobao"] == {
        "format": "json",
        "token": "tok",
    }
    assert all("limit" not in call[2] and "max_count" not in call[2] for call in calls)


@pytest.mark.asyncio
async def test_info_source_service_loads_multiple_provider_categories(tmp_path):
    root = tmp_path / "info_sources"
    alapi_dir = root / "alapi"
    weather_dir = root / "weatherapi"
    alapi_dir.mkdir(parents=True)
    weather_dir.mkdir()
    (alapi_dir / "provider.json").write_text(
        json.dumps(
            {"id": "alapi", "name": "ALAPI", "base_url": "https://v3.alapi.cn"},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (weather_dir / "provider.json").write_text(
        json.dumps(
            {
                "id": "weatherapi",
                "name": "天气 API",
                "base_url": "https://weather.example",
                "token_param": "key",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (weather_dir / "now.json").write_text(
        json.dumps(
            {
                "id": "now",
                "name": "实况天气",
                "method": "GET",
                "path": "/now",
                "params": {"city": {"type": "string", "required": False}},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    calls = []

    async def fake_request(method, url, params, timeout_sec):
        calls.append((method, url, dict(params), timeout_sec))
        return {"code": 200, "data": {"city": "上海", "weather": "晴"}}

    from services.info_sources.providers.alapi import AlapiProvider
    from services.info_sources.service import InfoSourceService

    provider = AlapiProvider(
        endpoint_dir=weather_dir,
        token_getter=lambda: "tok",
        request_func=fake_request,
        base_url="https://weather.example",
        name="weatherapi",
        token_param="key",
    )
    service = InfoSourceService(
        token_getter=lambda: "tok",
        providers=[provider],
        include_default_providers=False,
    )

    result = await service.fetch("now", city="上海")

    assert result.ok is True
    assert result.provider == "weatherapi"
    assert calls == [
        (
            "GET",
            "https://weather.example/now",
            {"key": "tok", "city": "上海"},
            10.0,
        )
    ]


@pytest.mark.asyncio
async def test_info_gateway_plugin_calls_service():
    require_optional_plugins('info_gateway')
    from plugins.info_gateway.plugin import Plugin

    class Service:
        def list_capabilities(self):
            return ["weather_7d"]

        async def fetch(self, capability, **params):
            assert capability == "weather_7d"
            assert params == {"city": "上海"}
            from services.info_sources.models import InfoSourceResult

            return InfoSourceResult(
                ok=True,
                capability=capability,
                provider="alapi",
                data={"city": "上海"},
                summary="上海天气：多云",
            )

    plugin = Plugin(service_getter=lambda _ctx: Service())

    result = await plugin.run("weather_7d city=上海", {"source": "text_input"})

    assert "上海天气：多云" in result


@pytest.mark.asyncio
async def test_info_gateway_plugin_strips_command_alias_before_fetching():
    require_optional_plugins('info_gateway')
    from plugins.info_gateway.plugin import Plugin

    class Service:
        def list_capabilities(self):
            return ["weather_now"]

        async def fetch(self, capability, **params):
            assert capability == "weather_now"
            assert params == {"city": "上海"}
            from services.info_sources.models import InfoSourceResult

            return InfoSourceResult(
                ok=True,
                capability=capability,
                provider="alapi",
                summary="上海天气：多云",
            )

    plugin = Plugin(service_getter=lambda _ctx: Service())

    result = await plugin.run("/api weather_now city=上海", {"source": "text_input"})

    assert "上海天气：多云" in result


@pytest.mark.asyncio
async def test_info_gateway_plugin_handles_natural_weather_query():
    require_optional_plugins('info_gateway')
    from plugins.info_gateway.plugin import Plugin

    calls = []

    class Service:
        def list_capabilities(self):
            return ["weather_now", "weather_7d"]

        async def fetch(self, capability, **params):
            calls.append((capability, params))
            from services.info_sources.models import InfoSourceResult

            return InfoSourceResult(
                ok=True,
                capability=capability,
                provider="alapi",
                summary="上海天气：多云",
            )

    plugin = Plugin(service_getter=lambda _ctx: Service())

    result = await plugin.run("上海天气怎么样", {"source": "text_input"})

    assert result == "上海天气：多云"
    assert calls == [("weather_now", {"city": "上海"})]


@pytest.mark.asyncio
async def test_info_gateway_plugin_uses_runtime_secret_settings(monkeypatch):
    require_optional_plugins('info_gateway')
    from plugins.info_gateway import plugin as info_gateway_plugin
    from plugins.info_gateway.plugin import Plugin
    from services.info_sources.models import InfoSourceResult

    tokens = []

    class Service:
        def __init__(self, *, alapi_token):
            self.token = alapi_token

        def list_capabilities(self):
            return ["weather_now"]

        async def fetch(self, capability, **params):
            tokens.append(self.token)
            assert capability == "weather_now"
            assert params == {"city": "上海"}
            return InfoSourceResult(
                ok=True,
                capability=capability,
                provider="alapi",
                summary="上海天气：多云",
            )

    monkeypatch.setattr(info_gateway_plugin, "get_info_sources", Service)
    plugin = Plugin()
    plugin.settings = {"api_token": {"type": "secret", "default": "runtime-token"}}

    result = await plugin.run("上海天气怎么样", {"source": "text_input"})

    assert result == "上海天气：多云"
    assert tokens == ["runtime-token"]


@pytest.mark.asyncio
async def test_info_gateway_plugin_uses_shared_alapi_secret_store(monkeypatch):
    require_optional_plugins('info_gateway')
    from plugins.info_gateway import plugin as info_gateway_plugin
    from plugins.info_gateway.plugin import Plugin
    from services.info_sources.models import InfoSourceResult

    tokens = []

    class SecretStore:
        def get_secret(self, plugin_trigger, secret_key):
            assert (plugin_trigger, secret_key) == ("magic_daily", "api_token")
            return "shared-token"

    class Service:
        def __init__(self, *, alapi_token):
            self.token = alapi_token

        def list_capabilities(self):
            return ["weather_now"]

        async def fetch(self, capability, **params):
            tokens.append(self.token)
            return InfoSourceResult(
                ok=True,
                capability=capability,
                provider="alapi",
                summary="上海天气：多云",
            )

    monkeypatch.setattr(info_gateway_plugin, "get_info_sources", Service)
    plugin = Plugin(alapi_secret_store=SecretStore())

    result = await plugin.run("上海天气怎么样", {"source": "text_input"})

    assert result == "上海天气：多云"
    assert tokens == ["shared-token"]


@pytest.mark.asyncio
async def test_info_gateway_plugin_handles_forecast_weather_query():
    require_optional_plugins('info_gateway')
    from plugins.info_gateway.plugin import Plugin

    calls = []

    class Service:
        def list_capabilities(self):
            return ["weather_now", "weather_7d"]

        async def fetch(self, capability, **params):
            calls.append((capability, params))
            from services.info_sources.models import InfoSourceResult

            return InfoSourceResult(
                ok=True,
                capability=capability,
                provider="alapi",
                summary="上海未来天气：多云转晴",
            )

    plugin = Plugin(service_getter=lambda _ctx: Service())

    result = await plugin.run("上海未来7天天气", {"source": "text_input"})

    assert result == "上海未来天气：多云转晴"
    assert calls == [("weather_7d", {"city": "上海"})]


@pytest.mark.asyncio
async def test_info_gateway_plugin_explains_empty_source_data():
    require_optional_plugins('info_gateway')
    from plugins.info_gateway.plugin import Plugin

    class Service:
        def list_capabilities(self):
            return ["weather_now"]

        async def fetch(self, capability, **params):
            from services.info_sources.models import InfoSourceResult

            return InfoSourceResult(
                ok=True,
                capability=capability,
                provider="alapi",
                data=None,
                summary="",
            )

    plugin = Plugin(service_getter=lambda _ctx: Service())

    result = await plugin.run("上海天气怎么样", {"source": "text_input"})

    assert result
    assert result != "null"
    assert "没有返回可用数据" in result


def test_info_gateway_is_react_tool_for_natural_weather_query():
    require_optional_plugins('info_gateway')
    from modules.tool_router import ToolRouter
    from plugins.info_gateway.plugin import Plugin

    plugin = Plugin()
    plugin.settings = {"api_token": {"type": "secret", "default": "test-token"}}
    assert plugin.type == "react"

    route = ToolRouter(
        react_map={"info_gateway": plugin},
        direct_map={},
        delegate_map={},
    ).route("上海天气怎么样")

    assert route.need_tools is True
    assert route.tool_triggers == ["info_gateway"]
    assert route.reason == "capability:info.weather_now"


def test_info_gateway_capability_does_not_match_weather_config_question():
    require_optional_plugins('info_gateway')
    from modules.tool_router import ToolRouter
    from plugins.info_gateway.plugin import Plugin

    plugin = Plugin()
    plugin.settings = {"api_token": {"type": "secret", "default": "test-token"}}

    route = ToolRouter(
        react_map={"info_gateway": plugin},
        direct_map={},
        delegate_map={},
    ).route("天气接口怎么配置")

    assert route.need_tools is False


def test_info_gateway_capability_prefers_forecast_for_week_weather():
    require_optional_plugins('info_gateway')
    from modules.tool_router import ToolRouter
    from plugins.info_gateway.plugin import Plugin

    plugin = Plugin()
    plugin.settings = {"api_token": {"type": "secret", "default": "test-token"}}

    route = ToolRouter(
        react_map={"info_gateway": plugin},
        direct_map={},
        delegate_map={},
    ).route("上海这周天气怎么样")

    assert route.need_tools is True
    assert route.tool_triggers == ["info_gateway"]
    assert route.reason == "capability:info.weather_7d"


def test_info_gateway_weather_city_extraction_strips_helper_phrase():
    require_optional_plugins('info_gateway')
    from plugins.info_gateway.plugin import Plugin

    plugin = Plugin()

    assert plugin._extract_city("帮我看一下长春今天的天气") == "长春"
    assert plugin._extract_city("请帮我查询一下上海今天的天气") == "上海"


def test_info_gateway_weather_router_reports_unavailable_when_all_sources_are_disabled():
    require_optional_plugins("info_gateway")
    from plugins.info_gateway.plugin import Plugin
    from modules.tool_router import ToolRouter
    from services.info_sources import InfoSourceService

    empty = InfoSourceService(token_getter=lambda: "", include_default_providers=False)
    plugin = Plugin(service_getter=lambda ctx: empty)
    route = ToolRouter(react_map={"info_gateway": plugin}, direct_map={}, delegate_map={}).route("长春今天的天气怎么样")
    assert not route.need_tools
    assert route.reason == "capability_unavailable:info.weather_now"
    assert route.capability_match_reason == "没有可用天气源"


@pytest.mark.asyncio
async def test_info_gateway_direct_manager_ignores_natural_weather_query():
    require_optional_plugins('info_gateway')
    from modules.plugin_manager import PluginManager
    from plugins.info_gateway.plugin import Plugin

    class Service:
        def list_capabilities(self):
            return ["weather_now"]

        async def fetch(self, capability, **params):
            raise AssertionError("natural weather query must not run as direct command")

    plugin = Plugin(service_getter=lambda _ctx: Service())
    plugin.access_control = {
        "allow_local": True,
        "allow_remote_qq": True,
        "allow_qq_owner": True,
        "allow_qq_others": False,
        "allow_group_without_at": True,
    }
    manager = PluginManager(plugin_dir="plugins")
    manager.plugins = {"info_gateway": plugin}
    manager.direct_map = {}

    handled, result = await manager.execute_direct_commands(
        "上海天气怎么样",
        {"source": "text_input"},
    )

    assert handled is False
    assert result is None


@pytest.mark.asyncio
async def test_info_gateway_direct_manager_keeps_api_command_alias():
    require_optional_plugins('info_gateway')
    from modules.plugin_manager import PluginManager
    from plugins.info_gateway.plugin import Plugin

    calls = []

    class Service:
        def list_capabilities(self):
            return ["weather_now"]

        async def fetch(self, capability, **params):
            calls.append((capability, params))
            from services.info_sources.models import InfoSourceResult

            return InfoSourceResult(
                ok=True,
                capability=capability,
                provider="alapi",
                summary="上海天气：多云",
            )

    plugin = Plugin(service_getter=lambda _ctx: Service())
    plugin.access_control = {
        "allow_local": True,
        "allow_remote_qq": True,
        "allow_qq_owner": True,
        "allow_qq_others": False,
        "allow_group_without_at": True,
    }
    manager = PluginManager(plugin_dir="plugins")
    manager.plugins = {"info_gateway": plugin}
    manager._rebuild_plugin_maps()

    handled, result = await manager.execute_direct_commands(
        "/api weather_now city=上海",
        {"source": "text_input"},
    )

    assert handled is True
    assert result == "上海天气：多云"
    assert calls == [("weather_now", {"city": "上海"})]


@pytest.mark.asyncio
async def test_info_sources_gui_service_provider_token_and_quick_query(tmp_path, monkeypatch):
    from services.gui_api import info_sources_service as iss_mod
    from services.gui_api.info_sources_service import InfoSourcesGuiService
    from services.info_sources.models import InfoSourceResult

    class _MemSecrets:
        def __init__(self):
            self.store = {}

        def get_secret(self, owner, key):
            return self.store.get((owner, key), "")

        def set_secret(self, owner, key, value):
            self.store[(owner, key)] = value

    secrets = _MemSecrets()
    svc = InfoSourcesGuiService(source_root=tmp_path, secret_store=secrets)

    # Custom provider + per-provider token check
    p_res = svc.save_provider(
        {"id": "custom_api", "name": "Custom API", "base_url": "https://api.example.com", "token_param": "key"}
    )
    assert p_res["ok"] is True
    assert svc.list_overview("custom_api")["data"]["has_token"] is False

    tok_res = svc.update_token({"provider_id": "custom_api", "api_token": {"action": "replace", "value": "secret-123"}})
    assert tok_res["ok"] is True
    assert tok_res["data"]["has_token"] is True
    assert tok_res["data"]["has_alapi_token"] is False
    assert svc.list_overview("custom_api")["data"]["has_token"] is True

    # Quick query auto-fills default_city for weather_now
    seen = []

    class _FakeInfoService:
        async def fetch(self, capability, **params):
            seen.append((capability, params))
            if capability == "exchange_rate":
                return InfoSourceResult(
                    ok=True,
                    capability=capability,
                    provider="frankfurter",
                    data={"base": params["base"], "target": params["target"], "rate": 7.25, "date": "2026-12-03"},
                )
            return InfoSourceResult(
                ok=True,
                capability=capability,
                provider="alapi",
                data={"city": params.get("city"), "temp": "18"},
                summary=f"{params.get('city')} 晴 18℃",
            )

    monkeypatch.setattr(iss_mod, "get_info_sources", lambda *a, **kw: _FakeInfoService())
    q_res = await svc.quick_query({"capability": "weather_now"}, default_city="杭州")
    assert q_res["ok"] is True
    assert q_res["data"]["ok"] is True
    assert q_res["data"]["summary"] == "杭州 晴 18℃"
    assert seen == [("weather_now", {"city": "杭州"})]

    fx_res = await svc.quick_query(
        {"capability": "exchange_rate", "base": "usd", "target": "cny", "amount": 100}
    )
    assert fx_res["ok"] is True
    assert fx_res["data"]["ok"] is True
    assert "725" in fx_res["data"]["summary"]
    assert seen[-1] == ("exchange_rate", {"base": "USD", "target": "CNY"})


@pytest.mark.asyncio
async def test_gui_http_info_sources_endpoints_end_to_end(tmp_path, monkeypatch):
    import aiohttp
    from integrations.gui_http import GuiHttpServer
    from services.gui_api import info_sources_service as iss_mod
    from services.gui_api.info_sources_service import InfoSourcesGuiService
    from services.info_sources.models import InfoSourceResult

    class _DummyPlugin:
        settings = {"default_city": {"type": "string", "default": "", "value": "上海"}}

    class _DummyPM:
        plugins = {"info_gateway": _DummyPlugin()}
        plugin_configs = {}
        disabled_plugins = set()

    class _DummyApp:
        plugin_manager = _DummyPM()

    class _FakeInfoService:
        def list_capabilities(self):
            return ["weather_now", "holiday"]

        def is_available(self, cap):
            return True

        async def fetch(self, capability, **params):
            return InfoSourceResult(
                ok=True,
                capability=capability,
                provider="alapi",
                data={"city": params.get("city", "")},
                summary=f"{params.get('city', '')} 晴 20℃",
            )

    monkeypatch.setattr(iss_mod, "get_info_sources", lambda *a, **kw: _FakeInfoService())

    server = GuiHttpServer(app_ref=_DummyApp(), host="127.0.0.1", port=0, access_token="test-tok")
    monkeypatch.setattr(
        server,
        "_info_sources_gui_service",
        lambda: InfoSourcesGuiService(source_root=tmp_path, secret_store=None),
    )
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}/gui"
        headers = {"X-GUI-Token": "test-tok"}
        async with aiohttp.ClientSession(headers=headers) as session:
            async with session.get(f"{base}/info-sources/overview") as r:
                assert r.status == 200
                body = await r.json()
                assert body["ok"] is True
                assert body["data"]["default_city"] == "上海"
                assert body["data"]["plugin_enabled"] is True

            async with session.post(f"{base}/info-sources/query", json={"capability": "weather_now"}) as r:
                assert r.status == 200
                body = await r.json()
                assert body["ok"] is True
                assert body["data"]["summary"] == "上海 晴 20℃"
    finally:
        server.stop()


