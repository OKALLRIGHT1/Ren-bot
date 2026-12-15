import inspect
from datetime import datetime, timezone
from pathlib import Path

import pytest

from modules.conversation_events.models import ConversationEventType
from modules.conversation_events.store import ConversationEventStore
from modules.memory_sqlite import MemorySQLite
from services.chat_support.conversation_event_service import ConversationEventService
from services.chat_support.gateway_context_service import GatewayContextService
from services.chat_support.sensor_event_guard import titles_soft_match
from services.chat_service import ChatService
from services.chat_support.sensor_event_service import (
    SensorEventService,
    SensorGenerationContext,
    run_music_event,
)
from services.chat_support.sensor_reply_service import SensorReplyService


def _service() -> SensorEventService:
    return SensorEventService(
        screen_sensor_ref_getter=lambda: None,
        format_sensor_observations=lambda *args, **kwargs: "",
        build_sensor_usage_context=lambda *args, **kwargs: "",
        build_sensor_interaction_context=lambda: "",
        build_sensor_persona_prompt=lambda *args, **kwargs: "persona",
        format_recent_sensor_reply_block=lambda: "",
        build_sensor_spontaneous_style_block=lambda *args, **kwargs: "",
        build_live2d_self_awareness_hint=lambda *args, **kwargs: "",
        compress_sensor_text=lambda text, max_len=None: str(text)[:max_len],
    )


def _context() -> SensorGenerationContext:
    return SensorGenerationContext(
        context_block="",
        sensor_persona_prompt="persona",
        recent_sensor_reply_block="",
        text_style_block="",
        vision_style_block="",
        record_observation=lambda content, source: None,
    )


def _context_with_observation_id(event_id: str) -> SensorGenerationContext:
    return SensorGenerationContext(
        context_block="",
        sensor_persona_prompt="persona",
        recent_sensor_reply_block="",
        text_style_block="",
        vision_style_block="",
        record_observation=lambda content, source: event_id,
    )


def _assert_conversation_ends_with_user(messages):
    assert messages
    assert messages[-1].get("role") == "user"
    assert str(messages[-1].get("content") or "").strip()


@pytest.mark.asyncio
async def test_self_window_awareness_hint_omits_screenshot_projection():
    service = object.__new__(ChatService)
    self_hint = ChatService._build_live2d_self_awareness_hint(
        service, {"source": "desktop", "sensor_category": "self"}
    )
    other_hint = ChatService._build_live2d_self_awareness_hint(
        service, {"source": "desktop", "sensor_category": "work"}
    )
    assert "实体投影" not in self_hint
    assert "画面边缘" not in self_hint
    assert "Live2D 角色" in self_hint
    assert "画面边缘" in other_hint
    assert "实体投影" not in other_hint
    text_hint = ChatService._build_live2d_self_awareness_hint(
        service, {"source": "text_input"}
    )
    gui_hint = ChatService._build_live2d_self_awareness_hint(
        service, {"source": "tauri_gui"}
    )
    assert "Live2D 角色" in text_hint
    assert "画面边缘" not in text_hint
    assert "画面边缘" not in gui_hint
    shot_hint = ChatService._build_live2d_self_awareness_hint(
        service, {"source": "text_input", "has_screenshot": True}
    )
    assert "画面边缘" in shot_hint


def test_generation_context_passes_self_category_into_persona():
    captured = {}

    def capture_persona(*, ctx=None, extra_context=""):
        captured["ctx"] = dict(ctx or {})
        return "persona"

    service = SensorEventService(
        screen_sensor_ref_getter=lambda: None,
        format_sensor_observations=lambda *args, **kwargs: "",
        build_sensor_usage_context=lambda *args, **kwargs: "",
        build_sensor_interaction_context=lambda: "",
        build_sensor_persona_prompt=capture_persona,
        format_recent_sensor_reply_block=lambda: "",
        build_sensor_spontaneous_style_block=lambda *args, **kwargs: "",
        build_live2d_self_awareness_hint=lambda *args, **kwargs: "",
        compress_sensor_text=lambda text, max_len=None: str(text)[:max_len],
    )
    service.build_generation_context(
        clean_title="Live2D Enhanced",
        display_app="live2d-enhanced.exe",
        category="self",
        count=1,
        reason="switch",
    )
    assert captured["ctx"]["sensor_category"] == "self"


def test_self_prompt_uses_own_window_wording_and_recent_replies():
    ctx = SensorGenerationContext(
        context_block="",
        sensor_persona_prompt="persona",
        recent_sensor_reply_block="【最近几次屏幕回应，避免复读】\n- 我的程序在发光呢。",
        text_style_block="",
        vision_style_block="",
        record_observation=lambda content, source: None,
    )
    prompt = _service().build_self_prompt(context=ctx, clean_title="Live2D Enhanced")
    assert "你自己的窗口（Live2D Enhanced）" in prompt
    assert "程序窗口" not in prompt
    assert "发光" not in prompt.split("最近几次屏幕回应")[0]
    assert "我的程序在发光呢。" in prompt


@pytest.mark.asyncio
async def test_self_generation_ends_request_with_user_message():
    captured = {}

    def fake_chat_with_ai(messages, *args, **kwargs):
        captured["messages"] = messages
        return "在看我吗？"

    result = await _service().run_self_generation(
        context=_context(),
        clean_title="Live2D-Suzu",
        count=1,
        chat_with_ai=fake_chat_with_ai,
    )

    assert result.reason == "generated"
    _assert_conversation_ends_with_user(captured["messages"])


@pytest.mark.asyncio
async def test_text_generation_ends_request_with_user_message():
    captured = {}

    def fake_chat_with_ai(messages, *args, **kwargs):
        captured["messages"] = messages
        return "还在忙吗？"

    result = await _service().run_text_generation(
        context=_context(),
        clean_title="Docs",
        category="work",
        count=3,
        chat_with_ai=fake_chat_with_ai,
    )

    assert result.reason == "generated"
    _assert_conversation_ends_with_user(captured["messages"])


@pytest.mark.asyncio
async def test_text_generation_returns_current_observation_event_id():
    result = await _service().run_text_generation(
        context=_context_with_observation_id("obs-current"),
        clean_title="Docs",
        category="work",
        count=3,
        chat_with_ai=lambda *args, **kwargs: "还在忙吗？",
    )

    assert result.observation_event_id == "obs-current"


@pytest.mark.asyncio
async def test_self_generation_never_inherits_previous_observation_event_id():
    # Self-window replies are not observation-linked; no shared last-id fallback.
    result = await _service().run_self_generation(
        context=_context(),
        clean_title="Live2D-Suzu",
        count=1,
        chat_with_ai=lambda *args, **kwargs: "在看我吗？",
    )

    assert result.observation_event_id == ""


@pytest.mark.asyncio
async def test_vision_separate_generation_does_not_send_format_instruction_as_user_message(
    monkeypatch,
):
    captured = {}
    monkeypatch.setattr(
        "modules.model_catalog.chat_route_has_vision",
        lambda **_kwargs: False,
    )

    async def fake_analyze_image(image_base64, prompt, caller=None):
        return "The user is reading a page."

    def fake_chat_with_ai(messages, *args, **kwargs):
        captured["messages"] = messages
        return "<emo=neutral>继续看也可以。"

    result = await _service().run_vision_separate_generation(
        context=_context(),
        image_base64="image",
        analyze_image=fake_analyze_image,
        chat_with_ai=fake_chat_with_ai,
    )

    assert result.reason == "generated"
    _assert_conversation_ends_with_user(captured["messages"])
    user_contents = [
        message.get("content", "")
        for message in captured["messages"]
        if message.get("role") == "user"
    ]
    assert "现在只输出给我的那一句话。" not in user_contents


@pytest.mark.asyncio
async def test_vision_separate_generation_attaches_image_when_chat_has_vision(
    monkeypatch,
):
    captured = {}
    monkeypatch.setattr(
        "modules.model_catalog.chat_route_has_vision",
        lambda **_kwargs: True,
    )

    monkeypatch.setattr("modules.model_catalog.multimodal_chat_chain", lambda: ["vision-a", "vision-b"])

    async def fake_analyze_image(*_args, **_kwargs):
        raise AssertionError("chat-with-vision should skip analyze_image")

    def fake_chat_with_ai(messages, *args, **kwargs):
        captured["messages"] = messages
        captured["task_type"] = kwargs.get("task_type")
        assert kwargs["model_keys_override"] == ["vision-a", "vision-b"]
        return "<emo=neutral>屏幕上还在写代码。"

    result = await _service().run_vision_separate_generation(
        context=_context_with_observation_id("obs-direct"),
        image_base64="abc123",
        analyze_image=fake_analyze_image,
        chat_with_ai=fake_chat_with_ai,
        clean_title="main.py - Visual Studio Code",
    )

    assert result.reason == "generated"
    assert result.observation_event_id == "obs-direct"
    assert captured["task_type"] == "sensor_vision_talk"
    system = captured["messages"][0]["content"]
    assert "main.py - Visual Studio Code" in system
    assert "当前屏幕内容" not in system
    content = captured["messages"][-1]["content"]
    assert isinstance(content, list)
    assert content[1]["type"] == "image_url"
    assert "abc123" in content[1]["image_url"]["url"]


async def _async_identity_polish(**kwargs):
    return kwargs.get("draft_text") or ""


async def _async_none(*args, **kwargs):
    return None


@pytest.mark.asyncio
async def test_sensor_reply_links_to_observation_in_desktop_scope(tmp_path):
    sqlite = MemorySQLite(str(tmp_path / "sensor_events.sqlite"))
    store = ConversationEventStore(sqlite)
    gateway = GatewayContextService(
        qq_remote_sources={"qq_gateway", "napcat_qq"},
        owner_shared_session_id="owner_shared",
        owner_shared_local_sources={"desktop", "text_input"},
    )
    event_service = ConversationEventService(
        store=store,
        gateway_context_service=gateway,
        enabled=True,
    )
    sensor_events = SensorEventService(
        screen_sensor_ref_getter=lambda: None,
        format_sensor_observations=lambda *args, **kwargs: "",
        build_sensor_usage_context=lambda *args, **kwargs: "",
        build_sensor_interaction_context=lambda: "",
        build_sensor_persona_prompt=lambda *args, **kwargs: "persona",
        format_recent_sensor_reply_block=lambda: "",
        build_sensor_spontaneous_style_block=lambda *args, **kwargs: "",
        build_live2d_self_awareness_hint=lambda *args, **kwargs: "",
        compress_sensor_text=lambda text, max_len=None: str(text)[: max_len or 80],
        conversation_event_service=event_service,
    )
    observation_id = sensor_events.record_observation(
        content="DeepSeek 页面中出现了原神",
        source="vision",
        clean_title="DeepSeek",
        category="browser",
        display_app="Chrome",
        reason="switch",
        ctx={"source": "desktop"},
    )
    assert observation_id

    remembered = []

    class _Bus:
        async def emit(self, *args, **kwargs):
            return None

    class _Presenter:
        async def present(self, *args, **kwargs):
            return None

    class _Logger:
        def info(self, *args, **kwargs):
            pass

        def warning(self, *args, **kwargs):
            pass

    reply_service = SensorReplyService(
        event_bus=_Bus(),
        presenter=_Presenter(),
        logger=_Logger(),
        extract_emo_tag=lambda text: (None, text),
        strip_wrapping_quotes=lambda text: text,
        polish_natural_reply=_async_identity_polish,
        apply_character_catchphrase=lambda text: text,
        prepare_reply_for_output=lambda text, *args, **kwargs: text,
        looks_like_sensor_template_reply=lambda text: False,
        rescue_sensor_template_reply=lambda *args, **kwargs: "",
        remember_sensor_reply=lambda text: remembered.append(text),
        update_active_time=lambda: None,
        infer_reply_emotion_with_llm=_async_none,
        get_current_live2d_emotion=lambda: ("neutral", 0.4),
        reset_sensor_motion_after=_async_none,
        add_memory_safe=_async_none,
        last_reply_time_getter=lambda: 0.0,
        conversation_event_service=event_service,
    )

    ok = await reply_service.send_sensor_reply(
        "原神又肝起来了？",
        "vision",
        1,
        "DeepSeek",
        True,
        observation_event_id=observation_id,
        ctx={"source": "desktop"},
    )
    assert ok
    desktop_scope = event_service.resolve_scope(
        {"source": "desktop"}, persona_id="suzu", person_id="owner"
    )
    recent = store.list_recent(
        desktop_scope, now=datetime.now(timezone.utc), limit=5
    )
    assert any(
        e.event_type is ConversationEventType.PROACTIVE_UTTERANCE
        and observation_id in e.causal_parent_ids
        for e in recent
    )
    # Isolation: QQ scopes must not see desktop sensor events.
    for cid in ("private:42", "group:7"):
        qq_scope = event_service.resolve_scope(
            {
                "source": "qq_gateway",
                "channel_meta": {"session_id": cid, "user_id": "1"},
            },
            persona_id="suzu",
            person_id="owner",
        )
        assert store.list_recent(qq_scope, now=datetime.now(timezone.utc), limit=5) == []


def test_titles_soft_match_allows_title_jitter_and_rejects_unrelated():
    assert titles_soft_match(
        "main.py - Visual Studio Code",
        "main.py - Visual Studio Code",
    )
    assert titles_soft_match(
        "main.py - Visual Studio Code",
        "main.py - Visual Studio Code - Insiders",
    )
    assert titles_soft_match(
        "Code.exe",
        "main.py - Visual Studio Code",
        app_name="Code.exe",
    ) or titles_soft_match(
        "Visual Studio Code",
        "main.py - Visual Studio Code",
        app_name="Code",
    )
    assert not titles_soft_match(
        "main.py - Visual Studio Code",
        "Docs - Google Chrome",
        app_name="Code.exe",
    )


@pytest.mark.asyncio
async def test_text_event_generation_skips_vision_when_disabled():
    parameters = inspect.signature(
        SensorEventService.run_event_generation
    ).parameters
    assert "use_vision" in parameters
    assert "analyze_image" in parameters

    def chat_with_ai(messages, *, task_type=None, caller=None, **kwargs):
        if caller == "sensor_gatekeeper":
            return "YES"
        return "只根据 Rust 事件生成的文本回复"

    analyze_calls = []

    async def analyze_image(*args, **kwargs):
        analyze_calls.append((args, kwargs))
        return "should-not-run"

    result = await _service().run_event_generation(
        clean_title="main.py - Code",
        display_app="Code.exe",
        category="coding",
        count=3,
        reason="switch",
        use_vision=False,
        vision_mode="separate",
        app_duration_sec=10,
        current_stay_sec=4,
        chat_with_ai=chat_with_ai,
        analyze_image=analyze_image,
        active_title_getter=lambda: "main.py - Code",
    )

    assert result.branch == "text"
    assert result.reply == "只根据 Rust 事件生成的文本回复"
    assert analyze_calls == []


@pytest.mark.asyncio
async def test_event_generation_uses_vision_when_enabled(monkeypatch):
    monkeypatch.setattr(
        "modules.model_catalog.chat_route_has_vision",
        lambda **_kwargs: False,
    )

    def chat_with_ai(messages, *args, **kwargs):
        return "<emo=neutral>还在抠这里？"

    async def analyze_image(image_base64, prompt, caller=None):
        return "The user is coding."

    result = await _service().run_event_generation(
        clean_title="main.py - Visual Studio Code",
        display_app="Code.exe",
        category="coding",
        count=3,
        reason="duration",
        use_vision=True,
        vision_mode="separate",
        app_duration_sec=120,
        current_stay_sec=90,
        chat_with_ai=chat_with_ai,
        analyze_image=analyze_image,
        take_screenshot_base64=lambda max_size=1024, target="primary", monitor_index=1: "image-bytes",
        active_title_getter=lambda: "main.py - Visual Studio Code",
    )

    assert result.branch == "vision_separate"
    assert result.reason == "generated"
    assert "抠" in result.reply


@pytest.mark.asyncio
async def test_run_vision_generation_uses_active_monitor_and_skips_after_focus_change(
    monkeypatch,
):
    service = _service()
    capture_calls = []

    def fake_capture(max_size=1024, target="primary", monitor_index=1):
        capture_calls.append(
            {"max_size": max_size, "target": target, "monitor_index": monitor_index}
        )
        return "image-bytes"

    titles = iter(
        [
            "main.py - Visual Studio Code",  # before capture
            "Docs - Google Chrome",  # after capture
        ]
    )

    monkeypatch.setattr(
        "config.SENSOR_VISION_CAPTURE_TARGET",
        "active_monitor",
        raising=False,
    )

    result = await service.run_vision_generation(
        context=_context(),
        clean_title="main.py - Visual Studio Code",
        vision_mode="separate",
        analyze_image=lambda *args, **kwargs: "should-not-run",
        chat_with_ai=lambda *args, **kwargs: "should-not-run",
        display_app="Code.exe",
        take_screenshot_base64=fake_capture,
        active_title_getter=lambda: next(titles),
    )

    assert capture_calls
    assert capture_calls[0]["target"] == "active_monitor"
    assert result.reason == "focus_mismatch"
    assert result.branch == "guard"


@pytest.mark.asyncio
async def test_run_vision_generation_proceeds_when_focus_matches(monkeypatch):
    service = _service()
    capture_calls = []

    def fake_capture(max_size=1024, target="primary", monitor_index=1):
        capture_calls.append(target)
        return "image-bytes"

    async def fake_analyze_image(image_base64, prompt, caller=None):
        return "The user is coding."

    def fake_chat_with_ai(messages, *args, **kwargs):
        return "<emo=neutral>还在抠这里？"

    monkeypatch.setattr(
        "config.SENSOR_VISION_CAPTURE_TARGET",
        "active_monitor",
        raising=False,
    )
    monkeypatch.setattr(
        "modules.model_catalog.chat_route_has_vision",
        lambda **_kwargs: False,
    )

    result = await service.run_vision_generation(
        context=_context(),
        clean_title="main.py - Visual Studio Code",
        vision_mode="separate",
        analyze_image=fake_analyze_image,
        chat_with_ai=fake_chat_with_ai,
        display_app="Code.exe",
        take_screenshot_base64=fake_capture,
        active_title_getter=lambda: "main.py - Visual Studio Code",
    )

    assert capture_calls == ["active_monitor"]
    assert result.reason == "generated"
    assert "抠" in result.reply


@pytest.mark.asyncio
async def test_gatekeeper_skips_only_first_non_work_session():
    service = _service()
    first = await service.run_gatekeeper(
        context=_context(),
        clean_title="Docs - Chrome",
        display_app="chrome.exe",
        category="browser",
        count=1,
        chat_with_ai=lambda *args, **kwargs: "YES",
    )
    second = await service.run_gatekeeper(
        context=_context(),
        clean_title="Docs - Chrome",
        display_app="chrome.exe",
        category="browser",
        count=2,
        chat_with_ai=lambda *args, **kwargs: "YES",
    )
    coding = await service.run_gatekeeper(
        context=_context(),
        clean_title="main.py - Code",
        display_app="Code.exe",
        category="coding",
        count=1,
        chat_with_ai=lambda *args, **kwargs: "YES",
    )
    assert first.allowed is False
    assert first.reason == "low_intensity"
    assert second.allowed is True
    assert coding.allowed is True


@pytest.mark.asyncio
async def test_gatekeeper_cooldown_reuses_rejection_without_llm_call():
    service = _service()
    calls = []

    def chat_with_ai(*args, **kwargs):
        calls.append(1)
        return "NO"

    first = await service.run_gatekeeper(
        context=_context(),
        clean_title="bilibili - Chrome",
        display_app="chrome.exe",
        category="browser",
        count=2,
        chat_with_ai=chat_with_ai,
    )
    soon = await service.run_gatekeeper(
        context=_context(),
        clean_title="bilibili - Chrome",
        display_app="chrome.exe",
        category="browser",
        count=3,
        chat_with_ai=chat_with_ai,
    )
    assert first.allowed is False
    assert first.reason == "gatekeeper_rejected"
    assert soon.allowed is False
    assert soon.reason == "gatekeeper_cooldown"
    assert len(calls) == 1  # 冷却期内不再烧 gatekeeper LLM 调用


@pytest.mark.asyncio
async def test_gatekeeper_cooldown_expires_and_yes_clears_cache():
    import time as _time

    service = _service()
    service._gatekeeper_cache["chrome.exe"] = (
        _time.monotonic() - service._gatekeeper_cooldown_sec - 1,
        True,
    )
    allowed = await service.run_gatekeeper(
        context=_context(),
        clean_title="bilibili - Chrome",
        display_app="chrome.exe",
        category="browser",
        count=2,
        chat_with_ai=lambda *args, **kwargs: "YES",
    )
    assert allowed.allowed is True
    assert service._gatekeeper_cache.get("chrome.exe") is None  # YES 清缓存


def test_text_prompt_distinguishes_duration_from_switch():
    service = _service()
    switch_prompt = service.build_text_prompt(
        context=_context(),
        clean_title="Docs",
        category="browser",
        count=3,
        reason="switch",
    )
    duration_prompt = service.build_text_prompt(
        context=_context(),
        clean_title="Docs",
        category="browser",
        count=3,
        reason="duration",
    )
    assert "刚切换到窗口" in switch_prompt
    assert "停留了一段时间" in duration_prompt
    assert "刚切换到窗口" not in duration_prompt
    assert "像五十铃怜" not in service.build_vision_direct_prompt(
        context=_context(),
        clean_title="Docs",
    )
    assert switch_prompt.count("【说话】") == 1
    assert duration_prompt.count("【说话】") == 1


@pytest.mark.asyncio
async def test_text_generation_forwards_duration_reason():
    captured = {}

    def fake_chat_with_ai(messages, *args, **kwargs):
        captured["messages"] = messages
        return "还挂着啊。"

    result = await _service().run_text_generation(
        context=_context(),
        clean_title="Docs",
        category="work",
        count=3,
        chat_with_ai=fake_chat_with_ai,
        reason="duration",
    )
    assert result.reason == "generated"
    system = captured["messages"][0]["content"]
    assert "停留了一段时间" in system


def test_vision_direct_prompt_uses_current_character_not_hardcoded_name():
    prompt = _service().build_vision_direct_prompt(
        context=_context(),
        clean_title="Live2D Agent",
    )
    assert "五十铃怜" not in prompt
    assert "【说话】" in prompt


@pytest.mark.asyncio
async def test_focus_revalidate_accepts_rust_alternate_title():
    class _Sensor:
        last_window_title = "main.py - Visual Studio Code"
        last_app_name = "Code.exe"

    service = SensorEventService(
        screen_sensor_ref_getter=lambda: _Sensor(),
        format_sensor_observations=lambda *args, **kwargs: "",
        build_sensor_usage_context=lambda *args, **kwargs: "",
        build_sensor_interaction_context=lambda: "",
        build_sensor_persona_prompt=lambda *args, **kwargs: "persona",
        format_recent_sensor_reply_block=lambda: "",
        build_sensor_spontaneous_style_block=lambda *args, **kwargs: "",
        build_live2d_self_awareness_hint=lambda *args, **kwargs: "",
        compress_sensor_text=lambda text, max_len=None: str(text)[: max_len or 80],
    )
    result = await service.run_event_generation(
        clean_title="main.py - Visual Studio Code",
        display_app="Code.exe",
        category="coding",
        count=3,
        reason="switch",
        use_vision=False,
        vision_mode="separate",
        app_duration_sec=10,
        current_stay_sec=4,
        chat_with_ai=lambda *args, **kwargs: (
            "YES" if kwargs.get("caller") == "sensor_gatekeeper" else "还在抠这里？"
        ),
        active_title_getter=lambda: "Unrelated Popup",
    )
    assert result.branch == "text"
    assert result.reply == "还在抠这里？"


@pytest.mark.asyncio
async def test_handle_window_event_skips_system_window():
    service = _service()
    sent = []

    async def send_reply(*args, **kwargs):
        sent.append((args, kwargs))
        return True

    ok = await service.handle_window_event(
        window_title="Live2D Agent",
        category="self",
        last_reply_time=0,
        min_reply_interval_sec=0,
        chat_with_ai=lambda *args, **kwargs: "不该生成",
        analyze_image=lambda *args, **kwargs: "",
        send_sensor_reply=send_reply,
    )
    assert ok is False
    assert sent == []


@pytest.mark.asyncio
async def test_run_music_event_respects_cooldown():
    class _Bus:
        async def emit(self, *args, **kwargs):
            raise AssertionError("cooldown should skip music")

    await run_music_event(
        title="Song",
        artist="Artist",
        last_reply_time=10_000_000_000,
        min_reply_interval_sec=45,
        event_bus=_Bus(),
        presenter=None,
        logger=None,
        extract_emo_tag=lambda text: (None, text),
        apply_character_catchphrase=lambda text: text,
        observe_final_reply_emotion=lambda emo: None,
        update_active_time=lambda: None,
        add_memory_safe=lambda *args, **kwargs: None,
        default_persona="persona",
        chat_with_ai=lambda *args, **kwargs: "不该调用",
    )


@pytest.mark.asyncio
async def test_repeated_window_skips_model_after_yes_but_new_title_passes():
    service = _service()
    calls = []
    async def check(title):
        return await service.run_gatekeeper(
            context=_context(), clean_title=title, display_app="editor.exe",
            category="coding", count=2,
            chat_with_ai=lambda *args, **kwargs: calls.append(title) or "YES",
        )

    assert (await check("editor.py")).allowed
    assert (await check("(12) EDITOR.py")).reason == "duplicate_window"
    assert (await check("other.py")).allowed
    assert calls == ["editor.py", "other.py"]


@pytest.mark.asyncio
async def test_locked_desktop_never_captures_or_falls_back_to_text():
    service = _service()
    service.desktop_locked = lambda: True
    def unexpected(*args, **kwargs):
        pytest.fail("device and model calls must be skipped")
    result = await service.run_event_generation(
        clean_title="private", display_app="editor.exe", category="coding",
        count=2, reason="timer", use_vision=True, app_duration_sec=120,
        current_stay_sec=90, chat_with_ai=unexpected, analyze_image=unexpected,
        take_screenshot_base64=unexpected,
    )
    assert result.reason == "desktop_locked"
