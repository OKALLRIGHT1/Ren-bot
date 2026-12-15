from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from services.diary_scheduler import DiaryScheduler
from services.desktop_presence import DesktopPresence
from services.companion_mind import CompanionMind, CompanionSettings, HeartbeatEngine


def test_diary_budget_resets_only_on_model_switch(monkeypatch):
    from modules import llm

    clock = [0.0]
    calls = []
    catalog = {k: {"model": k, "api_key": "test", "base_url": "https://invalid.test"}
               for k in ("first", "second", "third")}
    monkeypatch.setattr(llm, "time", SimpleNamespace(monotonic=lambda: clock[0], time=lambda: clock[0]))
    monkeypatch.setattr(llm, "MODELS", catalog)
    monkeypatch.setattr(llm, "LLM_ROUTER", {"summary": ["third"], "daily_summary": list(catalog)})
    monkeypatch.setattr(llm, "LLM_ROUTER_STRICT_ORDER", True)
    assert llm._task_model_keys("heartbeat_eval") == ["third"]
    monkeypatch.setattr(llm, "_build_attempt_order", lambda *_: ["openai_responses", "gemini_native"])
    for name in ("_record_metric", "record_success", "record_task_model_success", "record_failure",
                 "_start_model_cooldown", "_clear_model_cooldown", "_trace_log", "get_preferred_transport"):
        monkeypatch.setattr(llm, name, Mock(return_value=None))
    monkeypatch.setattr(llm, "_model_cooldown_remaining", lambda _: 0)

    def request(messages, config, *, timeout, **kwargs):
        calls.append((config["model"], timeout))
        if len(calls) == 1:
            clock[0] += 8
            raise RuntimeError("unsupported format")
        if config["model"] != "third":
            clock[0] += timeout
            raise TimeoutError("timed out")
        return "ok", {}

    monkeypatch.setattr(llm, "_chat_with_openai_responses", request)
    monkeypatch.setattr(llm, "_chat_with_gemini_native", request)
    text = llm.chat_with_ai([], task_type="daily_summary", caller="daily_summary",
                            timeout_sec=35, per_model_timeout_sec=35)
    assert calls == [("first", 35), ("first", 27), ("second", 35), ("third", 35)]
    assert text == "ok"


@pytest.mark.asyncio
async def test_diary_retries_survive_restart_and_date_rollover(tmp_path):
    now = datetime(2026, 12, 13, 23, 40)
    day = now.date().isoformat()
    store = Mock()
    store.get_daily_screen_stats.return_value = {}
    diary = Mock()
    diary.get_active_character_context.return_value = ("灯", "tomori", "")
    diary.has_owner_activity.side_effect = lambda d: d == day
    archived = set()
    diary.has_archive.side_effect = lambda d, role: (d, role) in archived
    attempts = []

    async def generate(report, *, target_date, **kwargs):
        attempts.append(target_date.isoformat())
        if len(attempts) == 1:
            raise TimeoutError()
        if len(attempts) == 2:
            return ""
        archived.add((day, "tomori"))
        return "archived"

    diary.summarize_day = generate
    def restart():
        return DiaryScheduler(diary, store, None, Mock(), state_path=tmp_path / "retry.json")

    scheduler = restart()
    await scheduler.tick(now - timedelta(minutes=15), "23:30")
    assert not attempts
    await scheduler.tick(now, "23:30")
    assert attempts == [day]
    scheduler = restart()
    for mins, count in ((14, 1), (15, 2), (30, 2), (74, 2), (75, 3), (90, 3)):
        await scheduler.tick(now + timedelta(minutes=mins), "23:30")
        assert attempts == [day] * count
    await restart().tick(now + timedelta(hours=10), "23:30")
    assert len(attempts) == 3


@pytest.mark.asyncio
async def test_heartbeat_backoff_survives_restart_and_new_events_override_it(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "DND_MODE", False)
    now = datetime(2026, 12, 14, 14)
    llm = AsyncMock(return_value='{"action":"SILENT"}')
    summary = ["editor"]
    due = []
    memory = Mock()
    memory.get_due_open_loops.return_value = due
    memory.render_core_memory_block.return_value = ""

    def make_engine():
        engine = HeartbeatEngine(
            mind=CompanionMind(state_path=tmp_path / "mind.json"), smart_memory=memory,
            character_context_getter=lambda: ("角色", "x", ""), is_desktop_online_fn=lambda: True,
            last_user_active_ts_getter=lambda: now.timestamp() - 4 * 3600,
            last_desktop_active_ts_getter=lambda: now.timestamp(),
            recent_screen_summary_getter=lambda: summary[0], llm_async_fn=llm,
            state_path=tmp_path / "hb.json",
        )
        engine.get_settings = lambda: CompanionSettings(heartbeat_qq_fallback_enabled=False)
        return engine

    engine = make_engine()
    await engine.evaluate_and_maybe_speak(now=now)
    engine._save_state()
    engine = make_engine()
    assert (await engine.evaluate_and_maybe_speak(now=now + timedelta(minutes=25))).reason == "silence_backoff"
    await engine.evaluate_and_maybe_speak(now=now + timedelta(minutes=50))
    assert (await engine.evaluate_and_maybe_speak(now=now + timedelta(minutes=100))).reason == "silence_backoff"
    summary[0] = "new window"
    await engine.evaluate_and_maybe_speak(now=now + timedelta(minutes=101))
    due.append(SimpleNamespace(id="important", topic="明天的约定"))
    await engine.evaluate_and_maybe_speak(now=now + timedelta(minutes=102))
    assert llm.await_count == 4
    assert llm.await_args.kwargs["task_type"] == "heartbeat_eval"


@pytest.mark.asyncio
async def test_presence_and_delivery_require_a_real_desktop(tmp_path):
    from services.chat_service import ChatService
    from core.application import Live2DApplication
    from integrations.gui_ws import GuiWebSocketServer

    now = datetime.now()
    presence = DesktopPresence()
    app = Live2DApplication.__new__(Live2DApplication)
    app.desktop_chat = None
    app._record_recent_chat_log = Mock()
    app.gui_ws_server = server = GuiWebSocketServer()
    svc = ChatService.__new__(ChatService)
    svc.desktop_presence = presence
    svc._app_ref = app
    svc.presenter = SimpleNamespace(present=AsyncMock())
    assert not svc._is_desktop_companion_online()
    assert not await svc._deliver_heartbeat_desktop("hi", "gentle")
    ws = Mock(send=AsyncMock())
    server._clients.add(ws)
    server._client_capabilities[ws] = {"live2d.protocol.v1"}
    presence.observe({"presence": "active", "ts": now.isoformat()})
    assert presence.recent_activity(1) == now.timestamp()
    assert await svc._deliver_heartbeat_desktop("hi", "gentle")
    assert ws.send.await_count == 1
    ws.send.side_effect = ConnectionError()
    assert not await svc._deliver_heartbeat_desktop("hello", "gentle")
    assert not svc._is_desktop_companion_online()
    assert svc.presenter.present.await_count == 1
    from services.gui_api.desktop_chat import LocalDesktopChat
    app.desktop_chat = LocalDesktopChat(Mock())
    append = Mock(return_value=True)
    assert not svc._is_desktop_companion_online()
    disconnect = app.desktop_chat.subscribe(append, Mock())
    assert svc._is_desktop_companion_online()
    presence.observe({"presence": "locked", "ts": (now + timedelta(seconds=1)).isoformat()})
    presence.observe({"presence": "active", "ts": now.isoformat()})
    assert not svc._is_desktop_companion_online()
    assert presence.recent_activity(now.timestamp()) == 0
    assert not await svc._deliver_heartbeat_desktop("locked", "gentle")
    append.assert_not_called()
    disconnect()
    assert not app.desktop_chat.connected


@pytest.mark.asyncio
async def test_activity_ingest_changes_target_without_any_chat_and_stale_events_are_ignored(tmp_path):
    from integrations.gui_http import GuiHttpServer

    now = datetime.now()
    presence = DesktopPresence()
    app = SimpleNamespace(chat_service=SimpleNamespace(desktop_presence=presence))
    server = GuiHttpServer(app_ref=app)
    store = Mock()
    store.ingest_activity_event.return_value = {"latest": True, "historized": False}
    server._get_memory_store = lambda: store
    settings = CompanionSettings(heartbeat_qq_owner_id="10001", heartbeat_away_minutes=20)
    hb = HeartbeatEngine(
        mind=CompanionMind(state_path=tmp_path / "m.json"), smart_memory=None,
        character_context_getter=lambda: ("", "", ""), is_desktop_online_fn=lambda: not presence.locked,
        last_user_active_ts_getter=lambda: 0, last_desktop_active_ts_getter=lambda: presence.recent_activity(0),
        state_path=tmp_path / "hb.json",
    )

    async def receive(state, when):
        event = {"source": "live2d-tauri", "presence": state, "ts": when.isoformat()}
        req = SimpleNamespace(json=AsyncMock(return_value=event))
        assert (await server._handle_activity_ingest(req)).status == 200

    await receive("active", now - timedelta(hours=5))
    assert hb.resolve_target_channel(settings, now_ts=now.timestamp()) == "qq_private"
    await receive("active", now)
    await receive("idle", now + timedelta(seconds=1))
    assert hb.resolve_target_channel(settings, now_ts=now.timestamp() + 300) == "desktop"
    assert hb.resolve_target_channel(settings, now_ts=now.timestamp() + 1200) == "qq_private"
    await receive("locked", now + timedelta(seconds=2))
    assert hb.resolve_target_channel(settings, now_ts=now.timestamp() + 3) == "qq_private"


@pytest.mark.asyncio
async def test_archived_day_and_role_use_exact_tags_and_serialize_concurrent_auto_jobs():
    import asyncio
    import json
    import sqlite3
    from services.chat_support.diary_service import DiaryService

    day = datetime(2026, 12, 14).date()
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE episodes(id TEXT, tags_json TEXT, status TEXT, updated_at INT)")
    def archive(role):
        tags = json.dumps(["daily_log", "date:" + day.isoformat(), "role:" + role], ensure_ascii=False)
        conn.execute("INSERT INTO episodes VALUES (?, ?, 'active', 1)", (role, tags))
        conn.commit()

    diary = DiaryService.__new__(DiaryService)
    diary.brain = SimpleNamespace(sqlite_store=SimpleNamespace(_connect=lambda: conn))
    diary._archive_lock = asyncio.Lock()
    diary.get_active_character_context = lambda: ("灯", "灯", "")
    archive("灯2")
    assert not diary.has_archive(day.isoformat(), "灯")
    async def generate(*args):
        await asyncio.sleep(0)
        archive("灯")
        return "ok"
    diary._generate_diary = generate
    results = await asyncio.gather(*(diary.summarize_day(auto=True, target_date=day) for _ in range(2)))
    assert sorted(results) == ["", "ok"]
    assert conn.execute("SELECT count(*) FROM episodes").fetchone()[0] == 2
    conn.close()
