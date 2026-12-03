import asyncio
from datetime import datetime, timedelta

import pytest

from services.info_sources import InfoSourceResult, InfoSourceService
from services.info_sources import factory
from services.info_sources.config_manager import InfoSourceConfigManager
from services.info_sources.providers import public
from services.info_sources.providers.public import PublicSource


def service(*sources):
    return InfoSourceService(
        token_getter=lambda: "", providers=sources, include_default_providers=False
    )


@pytest.fixture
def optional_plugins():
    from tests.helpers.optional_plugins import require_optional_plugins

    require_optional_plugins("info_gateway", "Isuzu_news")


@pytest.mark.asyncio
async def test_weather_after_split_and_legacy_command(
    optional_plugins, tmp_path, monkeypatch
):
    from core.extension_bus import ExtensionBus
    from modules import runtime_settings
    from modules.llm_types import ToolCallRequest
    from modules.plugin_manager import PluginManager

    monkeypatch.setattr(
        runtime_settings, "RUNTIME_SETTINGS_PATH", tmp_path / "runtime.json"
    )
    monkeypatch.setattr(factory, "SOURCE_ROOT", tmp_path)
    monkeypatch.setattr(factory, "provider_token", lambda key: "")
    calls = []

    async def get(url, params):
        calls.append(params)
        if "geocoding" in url:
            return {
                "results": [
                    {
                        "latitude": 31.2,
                        "longitude": 121.5,
                        "name": "上海",
                        "timezone": "Asia/Shanghai",
                    }
                ]
            }
        assert params["timezone"] == "Asia/Shanghai"
        return {
            "timezone": "Asia/Shanghai",
            "daily": {
                "time": ["2026-12-01", "2026-12-02"],
                "weather_code": [0, 63],
                "temperature_2m_min": [1, 8],
                "temperature_2m_max": [2, 12],
                "precipitation_probability_max": [0, 92],
            },
        }

    monkeypatch.setattr(public, "get", get)
    manager = PluginManager(plugin_dir="plugins")
    manager.load_plugins()
    assert manager.disable_plugin("magic_daily")
    plugin = manager.plugins["info_gateway"]
    plugin.settings = {}
    ctx = {"source": "text_input"}
    assert "城市" in await plugin.run("明天出门要不要带伞", ctx)
    assert calls == []
    from services.chat_support.tool_invocation import missing_required_arguments

    routing_args = plugin.collect_invocation_args("明天要带伞吗")
    assert missing_required_arguments(plugin, routing_args) == ["city"]
    plugin.settings = {"default_city": {"default": "上海"}}
    assert not missing_required_arguments(plugin, routing_args)
    handled, text = await manager.execute_direct_commands("/api 明天要带伞吗", ctx)
    assert (
        handled and "2026-12-02" in text and "92%" in text and "2026-12-01" not in text
    )
    assert len(calls) == 2
    bus = ExtensionBus(plugin_manager=manager)
    assert "get_weather" in {
        s.name for s in bus.search_on_demand_tools("明天是否带伞", ctx=ctx)
    }
    assert "天气" in bus.build_on_demand_directory_hint(ctx)
    assert bus.get_tool("info_gateway").exposure == "command_only"
    jobs = [
        ToolCallRequest(
            id="a", name="get_weather", arguments={"city": "上海", "day": "tomorrow"}
        ),
        ToolCallRequest(
            id="b",
            name="info_gateway",
            arguments={"capability": "weather_7d", "city": "上海", "day": "tomorrow"},
        ),
    ]
    answers = await bus.execute_tool_calls(jobs, ctx)
    assert all(out.triggered and "92%" in out.content for out in answers)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_new_show_list_shared_between_chat_and_report(
    optional_plugins, tmp_path, monkeypatch
):
    from plugins.info_gateway.plugin import Plugin as Gateway
    from plugins.Isuzu_news.magic_daily.plugin_impl import Plugin as Daily

    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def anime(capability, *, limit):
        calls.append(limit)
        started.set()
        await release.wait()
        return InfoSourceResult(
            True,
            capability,
            "fake",
            [{"title": str(i), "image": "img"} for i in range(12)],
        )

    async def rest(capability, **params):
        data = {"hitokoto": "一句话"} if capability == "hitokoto" else []
        return InfoSourceResult(True, capability, "fake", data)

    monkeypatch.setattr(factory, "SOURCE_ROOT", tmp_path)
    monkeypatch.setattr(factory, "provider_token", lambda key: "")
    monkeypatch.setattr(factory, "data_path", lambda name: str(tmp_path / "cache"))
    monkeypatch.setattr(
        factory,
        "public_sources",
        lambda: [
            PublicSource(
                "fake",
                {
                    "today_anime": anime,
                    **dict.fromkeys(
                        ("bili_hot", "world_news", "holiday", "it_news", "hitokoto"),
                        rest,
                    ),
                },
            )
        ],
    )
    gateway, daily = Gateway(), Daily()
    assert gateway._get_service({}) is daily._info_service()
    chat = asyncio.create_task(
        gateway.run('{"limit": 2}', {"invoked_tool": "get_today_anime"})
    )
    await asyncio.wait_for(started.wait(), 2)
    report = asyncio.create_task(daily._fetch_all_data(8, 3, 2, 1))
    await asyncio.sleep(0)
    release.set()
    text, sections = await asyncio.gather(chat, report)
    assert text.splitlines() == ["0", "1"]
    assert [r["title"] for r in sections[0]] == [str(i) for i in range(8)]
    assert calls == [50]
    factory.invalidate_info_sources()
    assert len((await daily._info_service().fetch("today_anime", limit=10)).data) == 10
    assert calls == [50]


@pytest.mark.asyncio
async def test_configured_source_failure_falls_back_but_point_test_shows_error(
    tmp_path,
):
    from services.info_sources.providers.alapi import AlapiProvider

    manager = InfoSourceConfigManager.for_root(tmp_path, "local")
    manager.save_provider_config(
        {"id": "local", "base_url": "https://feed.example", "token_param": ""}
    )
    manager.save_endpoint({"id": "it_news", "path": "/tech", "cache_ttl_sec": 45})
    calls = []

    async def failing(method, url, params, timeout):
        calls.append((url, params))
        return {"code": 503, "data": [], "msg": "maintenance"}

    source = manager.build_provider(lambda: "unused-fixture", request_func=failing)
    assert isinstance(source, AlapiProvider) and source.is_available("it_news")
    assert manager.load_provider_config()["token_param"] == ""

    async def other(capability):
        return InfoSourceResult(True, capability, "backup", ["科技新闻"])

    result = await service(source, PublicSource("backup", {"it_news": other})).fetch(
        "it_news"
    )
    assert result.provider == "backup" and result.data == ["科技新闻"]
    saved = await manager.test_endpoint(
        "it_news", token="unused-fixture", request_func=failing
    )
    draft = await manager.test_endpoint_config(
        {"id": "draft", "path": "/draft"}, request_func=failing
    )
    assert not saved.ok and not draft.ok and "maintenance" in saved.error
    assert calls == [
        ("https://feed.example/tech", {}),
        ("https://feed.example/tech", {}),
        ("https://feed.example/draft", {}),
    ]


@pytest.mark.asyncio
async def test_configured_ttl_expires_and_does_not_cache_errors(tmp_path, monkeypatch):
    from services.info_sources import cache

    now = [10.0]
    monkeypatch.setattr(cache, "monotonic", lambda: now[0])
    manager = InfoSourceConfigManager.for_root(tmp_path, "forecast")
    manager.save_provider_config(
        {"id": "forecast", "base_url": "https://unit.example", "token_param": ""}
    )
    manager.save_endpoint({"id": "custom", "path": "/query", "cache_ttl_sec": 2})
    calls = []

    async def upstream(method, url, params, timeout):
        calls.append(params)
        if len(calls) == 1:
            return {"code": 503}
        return {"code": 200, "data": len(calls)}

    query = service(manager.build_provider(lambda: "", request_func=upstream))
    assert not (await query.fetch("custom", site="a")).ok
    assert (await query.fetch("custom", site="a")).data == 2
    assert (await query.fetch("custom", site="a")).cached
    assert (await query.fetch("custom", site="b")).data == 3
    now[0] += 2.1
    assert (await query.fetch("custom", site="a")).data == 4


@pytest.mark.asyncio
async def test_holiday_news_and_reference_rate(optional_plugins, monkeypatch):
    from plugins.info_gateway.plugin import Plugin

    today = datetime.now(public.CHINA_TZ).date()
    counts = []

    async def get(url, params=None, *, xml=False):
        counts.append(url)
        if "frankfurter" in url:
            return {"base": "USD", "quote": "CNY", "date": "2026-11-30", "rate": 7.25}
        if "holiday-cn" in url:
            return {
                "days": [
                    {"name": "示例节日", "date": today.isoformat(), "isOffDay": False},
                    {
                        "name": "示例节日",
                        "date": (today + timedelta(days=1)).isoformat(),
                        "isOffDay": True,
                    },
                ]
            }
        if "ithome" in url:
            import xml.etree.ElementTree as ET

            return ET.fromstring(
                "<rss><channel><item><title>科技新闻</title></item></channel></rss>"
            )
        if "bilibili" in url:
            return {"code": 0, "list": [{"show_name": "今日热搜"}]}
        raise AssertionError(url)

    monkeypatch.setattr(public, "get", get)
    query = service(*public.public_sources())
    gateway = Plugin(service_getter=lambda ctx: query)
    dates = await gateway.run("{}", {"invoked_tool": "get_holiday"})
    assert "补班" in dates and "放假" in dates and today.isoformat() in dates
    report = await query._fetch_daily_source("moyu", {"limit": 2})
    assert report == [{"name": "示例节日", "days_left": 1}]
    news = await gateway.run("{}", {"invoked_tool": "get_news_brief"})
    assert (
        "科技新闻" in news
        and "今日热搜" in news
        and "世界早报" in news
        and "没有可用数据源" in news
    )
    for amount in (2, 3):
        text = await gateway.run(
            f'{{"base":"usd","target":"cny","amount":{amount}}}',
            {"invoked_tool": "get_exchange_rate"},
        )
        assert (
            str(7.25 * amount) in text
            and "2026-11-30" in text
            and "frankfurter" in text
        )
    assert sum("frankfurter" in u for u in counts) == 1


@pytest.mark.asyncio
async def test_holiday_retries_mirror_and_distinguishes_network_failure(monkeypatch):
    from aiohttp import ClientResponseError
    from types import SimpleNamespace

    today = datetime.now(public.CHINA_TZ).date()
    next_year = f"{today.year + 1}-01-01"
    calls = []

    async def fetch(url):
        calls.append(url)
        if "fastly" in url:
            raise OSError("offline")
        if url.endswith(f"{today.year}.json"):
            return {"days": []}
        return {"days": [{"date": next_year, "name": "元旦", "isOffDay": True}]}

    monkeypatch.setattr(public, "get", fetch)
    result = await public.holiday("holiday")
    assert result.ok and result.data[0]["date"] == next_year and len(calls) == 4

    async def offline(url):
        raise OSError("offline")

    monkeypatch.setattr(public, "get", offline)
    result = await public.holiday("holiday")
    assert not result.ok and "连接失败" in result.error

    async def unpublished(url):
        raise ClientResponseError(SimpleNamespace(real_url=url), (), status=404)

    monkeypatch.setattr(public, "get", unpublished)
    result = await public.holiday("holiday")
    assert not result.ok and "暂无已公布" in result.error


@pytest.mark.asyncio
async def test_forecast_falls_back_when_preferred_source_has_only_today(tmp_path):
    manager = InfoSourceConfigManager.for_root(tmp_path, "alapi")
    manager.save_endpoint({"id": "weather_7d", "path": "/forecast"})
    today = datetime.now(public.CHINA_TZ).date()
    upstream_payloads = [[{"date": today.isoformat(), "weather": "晴"}]]

    async def preferred(*args):
        return {"code": 200, "data": {"daily": upstream_payloads[0]}}

    calls = []

    async def backup(capability, *, city, day):
        calls.append((city, day))
        return InfoSourceResult(
            True, capability, "fallback", {"day": day}, "明天的预报"
        )

    primary = manager.build_provider(lambda: "test-key", request_func=preferred)
    fallback = PublicSource("fallback", {"weather_7d": backup})
    answer = await service(primary, fallback).fetch(
        "weather_7d", city="上海", day="tomorrow"
    )
    assert answer.provider == "fallback" and calls == [("上海", "tomorrow")]
    stamp = (today + timedelta(days=1)).isoformat()
    upstream_payloads[0].append({"date": stamp, "weather": "大雨"})
    answer = await service(primary, fallback).fetch(
        "weather_7d", city="上海", day="tomorrow"
    )
    assert (
        answer.provider == "alapi"
        and stamp in answer.summary
        and "大雨" in answer.summary
    )
    assert today.isoformat() not in answer.summary and len(calls) == 1


@pytest.mark.asyncio
async def test_bus_starts_different_read_tools_concurrently_and_hides_unavailable(
    optional_plugins,
):
    from core.extension_bus import ExtensionBus
    from modules.llm_types import ToolCallRequest
    from plugins.info_gateway.plugin import Plugin
    from types import SimpleNamespace

    entered = set()
    both_entered = asyncio.Event()

    async def read(capability, **params):
        entered.add(capability)
        if len(entered) == 2:
            both_entered.set()
        await asyncio.wait_for(both_entered.wait(), 2)
        data = [{"title": "新番"}] if capability == "today_anime" else ["科技"]
        return InfoSourceResult(True, capability, "test", data)

    query = service(PublicSource("test", {"today_anime": read, "it_news": read}))
    gateway = Plugin(service_getter=lambda ctx: query)
    gateway.plugin_trigger = "info_gateway"

    async def execute(plugin, args, context, **kwargs):
        return await plugin.run(args, context)

    manager = SimpleNamespace(
        plugins={"info_gateway": gateway},
        disabled_plugins=set(),
        execute_plugin=execute,
    )
    bus = ExtensionBus(plugin_manager=manager)
    assert not bus.search_on_demand_tools("汇率", ctx={})
    assert "资讯" in bus.build_on_demand_directory_hint(
        {}
    ) and "汇率" not in bus.build_on_demand_directory_hint({})
    out = await bus.execute_tool_calls(
        [
            ToolCallRequest("1", "get_today_anime", {"limit": 1}),
            ToolCallRequest("2", "get_news_brief", {"category": "tech"}),
        ],
        {"source": "text_input"},
    )
    assert all(item.triggered for item in out)
    assert "新番" in out[0].content and "科技" in out[1].content


def test_split_inherits_old_disable_once(optional_plugins, tmp_path, monkeypatch):
    from modules import runtime_settings
    from modules.plugin_manager import PluginManager

    monkeypatch.setattr(
        runtime_settings, "RUNTIME_SETTINGS_PATH", tmp_path / "runtime.json"
    )
    runtime_settings.update_runtime_settings({"disabled_plugins": ["magic_daily"]})
    manager = PluginManager(plugin_dir="plugins")
    manager.load_plugins()
    assert not manager.is_plugin_enabled("info_gateway")
    assert manager.enable_plugin("info_gateway")
    manager = PluginManager(plugin_dir="plugins")
    manager.load_plugins()
    assert not manager.is_plugin_enabled("magic_daily")
    assert manager.is_plugin_enabled("info_gateway") and "/api" in manager.direct_map


@pytest.mark.asyncio
async def test_bundled_endpoints_and_saved_override_use_the_same_config(
    tmp_path, monkeypatch
):
    from services.info_sources import config_manager

    monkeypatch.setattr(config_manager, "SOURCE_ROOT", tmp_path)
    manager = InfoSourceConfigManager.for_root(tmp_path)
    names = {entry["id"] for entry in manager.list_endpoints()}
    assert {"weather_now", "weather_7d", "zaobao", "holiday", "hitokoto"}.issubset(
        names
    )
    first = manager.load_endpoint("weather_now")
    first["path"] = "/my-weather"
    first["cache_ttl_sec"] = 0
    manager.save_endpoint(first)
    calls = []

    async def upstream(method, url, params, timeout):
        calls.append((url, params))
        return {"code": 200, "data": {"city": "上海", "weather": "晴"}}

    query = service(manager.build_provider(lambda: "fake", request_func=upstream))
    for _ in range(2):
        result = await query.fetch("weather_now", city_id="310000")
        assert result.ok and not result.cached
    assert len(calls) == 2
    assert all(
        url.endswith("/my-weather") and params["city_id"] == "310000"
        for url, params in calls
    )
    assert manager.load_endpoint("weather_7d")["path"] == "/api/tianqi/seven"


@pytest.mark.asyncio
async def test_http_point_test_reads_selected_provider_credential(tmp_path):
    from services.gui_api.info_sources_service import InfoSourcesGuiService

    manager = InfoSourceConfigManager.for_root(tmp_path, "partner")
    manager.save_provider_config(
        {"id": "partner", "base_url": "https://source.example", "token_param": "key"}
    )
    manager.save_endpoint({"id": "forecast", "path": "/forecast"})

    class Secrets:
        def __init__(self):
            self.values = {("magic_daily", "api_token"): "legacy-fixture"}

        def set_secret(self, group, key, value):
            self.values[group, key] = value

        def get_secret(self, group, key):
            return self.values.get((group, key), "")

    gui = InfoSourcesGuiService(source_root=tmp_path, secret_store=Secrets())
    saved = gui.update_token(
        {
            "provider_id": "partner",
            "token": {"action": "replace", "value": "partner-fixture"},
        }
    )
    assert saved["ok"]
    calls = []

    async def request(method, url, params, timeout):
        calls.append((url, params))
        return {"code": 503, "msg": "maintenance"}

    tested = await gui.test_endpoint(
        {"provider_id": "partner", "id": "forecast"}, request_func=request
    )
    assert not tested["data"]["ok"] and tested["data"]["error"] == "maintenance"
    assert calls == [("https://source.example/forecast", {"key": "partner-fixture"})]
