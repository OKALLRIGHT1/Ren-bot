import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest

from modules.gui.sedentary_popup import build_sedentary_popup_options
from modules.memory_core.smart_memory import SmartMemoryManager
from modules.model_catalog import multimodal_chat_chain
from services.companion_mind import CompanionMind, CompanionSettings, HeartbeatEngine


def test_vision_chain_skips_text_and_deduplicates_fallbacks():
    catalog = {k: {"purposes": p} for k, p in {
        "cached-text": ["chat"], "both": ["chat", "vision"], "screens": ["vision"],
    }.items()}
    router = {"default": ["cached-text", "both"], "vision": ["screens", "both", "cached-text"]}
    assert multimodal_chat_chain(catalog, router) == ["both", "screens"]


@pytest.mark.asyncio
async def test_single_pending_turn_survives_restart_failure_and_consolidation(tmp_path):
    path = tmp_path / "core.json"
    def create(reply):
        return SmartMemoryManager(memory_core_getter=lambda: None, storage_path=path,
                                  llm_async_fn=AsyncMock(return_value=reply))
    first = create("")
    first.record_turn_for_sleep(person_id="owner", character_id="suzu",
                                user_text="晚点要去面试", assistant_text="我记下了")
    retry = create('{"error":"unavailable"}')
    assert retry.should_run_sleep_consolidation(now_ts=first._last_interaction_ts + 3601)
    await retry.run_sleep_consolidation(force=True)
    restored = create('{"new_open_loops":[{"topic":"面试结果","after_hours":4}]}')
    await restored.run_sleep_consolidation(force=True)
    final = create("")
    assert not final._dirty_turns.get("owner::suzu")
    assert [loop.topic for loop in final.get_or_bootstrap_block("owner", "suzu").open_loops] == ["面试结果"]


@pytest.mark.asyncio
async def test_silent_heartbeat_prepares_persona_day_without_sending(tmp_path, monkeypatch):
    now = datetime(2026, 12, 3, 14)
    mind_path = tmp_path / "mind.json"
    scenes = dict(morning="捡到一片叶子", daytime="改了一行歌词", evening="收好笔记本", late_night="翻了两页书")
    respond = AsyncMock(return_value=json.dumps({"action": "SILENT", "day_scenes": scenes}))
    deliver = AsyncMock()
    from services import heartbeat
    monkeypatch.setattr(heartbeat.config, "DND_MODE", False)
    engine = HeartbeatEngine(
        mind=CompanionMind(state_path=mind_path), smart_memory=None,
        character_context_getter=lambda: ("灯", "tomori", "喜欢写诗"), is_desktop_online_fn=lambda: True,
        last_user_active_ts_getter=lambda: (now-timedelta(hours=3.6)).timestamp(),
        weather_getter=AsyncMock(return_value="多云"), deliver_desktop_fn=deliver, llm_async_fn=respond,
        state_path=tmp_path/"heartbeat.json",
    )
    monkeypatch.setattr(engine, "get_settings", lambda: CompanionSettings(heartbeat_enabled=True, heartbeat_qq_fallback_enabled=False))
    assert (await engine.evaluate_and_maybe_speak(now=now)).reason == "model_chose_silent"
    assert "多云" in respond.await_args.args[0][0]["content"]
    restored = CompanionMind(state_path=mind_path)
    assert "改了一行歌词" in restored.render_state_for_prompt(character_id="tomori", now=now)
    assert not restored.scenes_for("another", now)
    assert not restored.scenes_for("tomori", now+timedelta(days=1))
    deliver.assert_not_awaited()


def test_muted_tts_records_role_without_probing(monkeypatch):
    from modules.tts.router import TTSRouter
    router = TTSRouter(edge_cfg={"voice": "zh-CN-XiaoxiaoNeural"})
    ensure = Mock()
    monkeypatch.setattr(router, "_ensure_gpt_instance", ensure)
    router.enabled = False
    router.apply_role_tts_config({"enabled": True})
    router.probe_role_tts(force=True)
    ensure.assert_not_called()
    router.enabled = True
    router.probe_role_tts()
    ensure.assert_called_once()


def test_disabled_plugin_metadata_without_loading_code(tmp_path, monkeypatch):
    from modules.plugin_manager import PluginManager
    info = {"name": "Probe", "trigger": "probe", "type": "react"}
    directory = tmp_path / "probe"
    directory.mkdir()
    (directory/"config.json").write_text(json.dumps(info))
    (directory/"plugin.py").write_text("class Plugin: pass")
    manager = PluginManager(plugin_dir=str(tmp_path))
    manager.disabled_plugins.add("probe")
    original = manager._load_plugin_module
    loader = Mock(wraps=original)
    monkeypatch.setattr(manager, "_load_plugin_module", loader)
    monkeypatch.setattr(manager, "_persist_disabled_plugins", lambda: None)
    manager.load_plugins()
    loader.assert_not_called()
    assert any(p["trigger"] == "probe" and not p["enabled"] for p in manager.get_all_plugins_info())
    assert manager.enable_plugin("probe")
    loader.assert_called_once()


def test_popup_role_copy_keeps_custom_template():
    from types import SimpleNamespace
    args = dict(app_name="编辑器", active_minutes=65, role_message="这行写完，陪我走走？")
    assert build_sedentary_popup_options(SimpleNamespace(), **args).message == args["role_message"]
    cfg = SimpleNamespace(SEDENTARY_POPUP_MESSAGE="{active_minutes} 分钟，休息")
    assert build_sedentary_popup_options(cfg, **args).message == "65 分钟，休息"


@pytest.mark.asyncio
async def test_heartbeat_meme_only_follows_successful_private_text():
    from services.chat_service import ChatService
    svc = ChatService.__new__(ChatService)
    svc.chat_gateway = object()
    svc._send_gateway_reply = AsyncMock(side_effect=[False, True])
    from services.plugin_ports import resolve_gateway
    svc._send_gateway_image_reply = AsyncMock(return_value=True)

    async def send_selected_image(**kwargs):
        ctx = kwargs["ctx"]
        return await resolve_gateway(ctx).send_image("fixture.png", ctx)

    svc._maybe_send_auto_meme_reply = AsyncMock(side_effect=send_selected_image)
    assert not await svc._deliver_heartbeat_qq_private("fixture-owner", "下雨了", "gentle")
    svc._maybe_send_auto_meme_reply.assert_not_awaited()
    assert await svc._deliver_heartbeat_qq_private("fixture-owner", "下雨了", "gentle")
    ctx = svc._maybe_send_auto_meme_reply.await_args.kwargs["ctx"]
    assert ctx["channel_meta"]["session_id"] == "private:fixture-owner"
    assert ctx["channel_meta"]["message_type"] == "private"
    svc._send_gateway_image_reply.assert_awaited_once_with("fixture.png", ctx, caption="")


def test_sync_vision_fallback_never_contacts_stale_text_model(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from modules import llm
    from modules.model_catalog import attach_images_to_last_user_message

    from modules import model_transport_state
    monkeypatch.setattr(model_transport_state, "STATE_PATH", tmp_path / "transport.json")
    catalog = {k: {"model": k, "purposes": tags, "api_key": "fixture", "base_url": "https://fixture.invalid"}
               for k, tags in {"old-text": ["chat"], "primary": ["chat", "vision"], "backup": ["vision"]}.items()}
    router = {"default": ["old-text", "primary"], "vision": ["backup"]}
    calls = []
    def create(client, kwargs):
        calls.append(kwargs["model"])
        assert kwargs["messages"][-1]["content"][-1]["image_url"]["url"].startswith("data:image/png;base64,")
        if kwargs["model"] == "primary":
            raise RuntimeError("fixture provider unavailable")
        message = SimpleNamespace(content="一张测试图")
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")])

    monkeypatch.setattr(llm, "MODELS", catalog)
    monkeypatch.setattr(llm, "get_preferred_model", lambda key: "old-text")
    monkeypatch.setattr(llm, "_build_attempt_order", lambda *_: ["openai"])
    monkeypatch.setattr(llm, "_build_openai_client", lambda **_: Mock())
    monkeypatch.setattr(llm, "_openai_chat_create", create)
    # Single opaque pixel, generated fixture. No desktop capture or network.
    png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8a8AAAAASUVORK5CYII="
    messages = attach_images_to_last_user_message([{"role": "user", "content": "画面"}], [png])
    text = llm.chat_with_ai(messages, task_type="sensor_vision_talk", caller="sensor_vision_talk",
                            model_keys_override=multimodal_chat_chain(catalog, router))
    assert calls == ["primary", "backup"]
    assert text == "一张测试图"


@pytest.mark.parametrize("transport", ["gemini_native", "openai_responses"])
def test_native_transport_delivers_image_and_records_its_own_usage(monkeypatch, tmp_path, transport):
    from types import SimpleNamespace
    from modules import llm, model_transport_state
    from modules.model_catalog import attach_images_to_last_user_message

    monkeypatch.setattr(model_transport_state, "STATE_PATH", tmp_path / "transport.json")
    monkeypatch.setattr(llm, "MODELS", {"fixture": {"model": "fixture", "api_key": "fixture", "base_url": "https://fixture.invalid"}})
    monkeypatch.setattr(llm, "_build_attempt_order", lambda *_: [transport])
    metrics = []
    monkeypatch.setattr(llm, "_record_metric", metrics.append)
    seen = []
    def post(url, **kwargs):
        payload = kwargs["json"]
        seen.append(payload)
        if transport == "gemini_native":
            assert payload["contents"][0]["parts"][-1]["inlineData"]["data"] == "YWJj"
            reply = {"candidates": [{"content": {"parts": [{"text": "fixture reply"}]}}],
                     "usageMetadata": {"promptTokenCount": 6, "candidatesTokenCount": 4, "totalTokenCount": 10}}
        else:
            assert payload["input"][0]["content"][-1]["image_url"] == "data:image/png;base64,YWJj"
            reply = {"output_text": "fixture reply", "usage": {"input_tokens": 6, "output_tokens": 4, "total_tokens": 10}}
        return SimpleNamespace(status_code=200, json=lambda: reply)

    monkeypatch.setattr(llm.requests, "post", post)
    messages = attach_images_to_last_user_message([{"role": "user", "content": "fixture"}], ["data:image/png;base64,YWJj"])
    result = llm.chat_with_ai(messages, caller="sensor_vision_talk", task_type="sensor_vision_talk", model_keys_override=["fixture"])
    assert len(seen) == 1 and result == "fixture reply"
    assert metrics[-1]["success"] and metrics[-1]["total_tokens"] == 10


@pytest.mark.asyncio
async def test_heartbeat_blocks_repetitive_proactive_topics_and_notifies_loop_once(tmp_path, monkeypatch):
    from services import heartbeat

    monkeypatch.setattr(heartbeat.config, "DND_MODE", False)
    mem = SmartMemoryManager(memory_core_getter=lambda: None, storage_path=tmp_path / "core.json")
    loop_item = mem.add_open_loop(
        person_id="owner",
        character_id="tomori",
        topic="那张图如果还想要可以再试一次，不想画就看抽卡统计",
        check_after_hours=0.2,
    )
    # Paraphrased duplicate should not create a second loop
    dup = mem.add_open_loop(
        person_id="owner",
        character_id="tomori",
        topic="若还想要那张图可再试一次，不想画就改看抽卡统计",
        check_after_hours=0.2,
    )
    assert dup.id == loop_item.id

    t1 = datetime(2026, 12, 5, 11, 0)
    t2 = datetime(2026, 12, 6, 10, 45)
    loop_item.check_after_ts = t1.timestamp() - 60

    msg1 = "Master……那张图如果还想要，我可以再试一次。不想画的话，就看抽卡统计也行。"
    msg2 = "Master……那张图上次还是没发出去。还想要的话我再试一次；不想画的话，抽卡统计也还在。"
    llm_mock = AsyncMock(
        side_effect=[
            json.dumps({"action": "SPEAK", "emotion": "shy", "loop_id": "", "message": msg1}),
            json.dumps({"action": "SPEAK", "emotion": "shy", "loop_id": "", "message": msg2}),
        ]
    )
    deliver_qq = AsyncMock(return_value=True)
    engine = HeartbeatEngine(
        mind=CompanionMind(state_path=tmp_path / "mind.json"),
        smart_memory=mem,
        character_context_getter=lambda: ("高松灯", "tomori", "安静温柔"),
        is_desktop_online_fn=lambda: False,
        last_user_active_ts_getter=lambda: (t1 - timedelta(hours=5)).timestamp(),
        deliver_qq_private_fn=deliver_qq,
        llm_async_fn=llm_mock,
        state_path=tmp_path / "hb.json",
    )
    monkeypatch.setattr(
        engine,
        "get_settings",
        lambda: CompanionSettings(
            heartbeat_enabled=True,
            heartbeat_desktop_enabled=False,
            heartbeat_qq_fallback_enabled=True,
            heartbeat_qq_owner_id="10001",
        ),
    )

    first = await engine.evaluate_and_maybe_speak(now=t1)
    assert first.should_speak is True
    assert deliver_qq.await_count == 1
    # One notification suppresses repeats without inventing a resolution.
    assert loop_item.notified_count == 1 and not loop_item.resolved
    assert not mem.get_due_open_loops(person_id="owner", character_id="tomori", now_ts=t2.timestamp())

    second = await engine.evaluate_and_maybe_speak(now=t2)
    assert second.should_speak is False
    assert second.reason == "repetitive_topic"
    assert deliver_qq.await_count == 1
    # Prompt on second evaluation must include recent proactive message warning
    second_prompt = llm_mock.await_args_list[1].args[0][0]["content"]
    assert "近期已发过的主动搭话" in second_prompt
    assert "那张图如果还想要" in second_prompt
