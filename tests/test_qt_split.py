"""Exercise the local transport with a real child, Qt event loop and no live services."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
import time
from unittest.mock import Mock

import pytest
from PySide6 import QtCore, QtWidgets

from integrations.qt_desktop import DesktopSession
from modules.gui.app import QtChatTrayApp
from modules.gui.split_chat import SplitDesktopChat
from modules.gui.split_launcher import BrainProcess, DesktopControls
from modules.gui.widgets import hud_window


def until(condition, timeout=20):
    end = time.monotonic() + timeout
    while not condition():
        QtWidgets.QApplication.processEvents()
        if time.monotonic() > end:
            pytest.fail("Timeout waiting for local Qt session")
        time.sleep(.005)
    QtWidgets.QApplication.processEvents()


CHILD = """
import json, logging, os, sys, threading
from pathlib import Path
from unittest.mock import Mock
from integrations.qt_desktop import run_desktop_session
from core.process_lifecycle import RESTART_EXIT_CODE

assert sys.argv[1:] == ["--qt-brain"]
app = Mock()
app.logger = logging.getLogger("fixture")
app._headless_stop_event = threading.Event()
app.screen_sensor = app.voice_sensor = None
app.runtime_health.snapshot.return_value = {"components": {}}
app.plugin_manager.get_all_plugins_info.return_value = [{"trigger": "fixture"}]
app.brain.sqlite_store.list_episodes.return_value = [{"title": "fixture"}]
def restart():
    Path("restart").touch()
    app._headless_stop_event.set()
app.restart_app = restart
def mark(event):
    with open("events", "a", encoding="utf8") as log:
        print(os.getpid(), event, file=log)
import config, time
import integrations.qt_desktop as desktop
from types import SimpleNamespace
offset = int(os.environ.get("TEST_BRAIN_CLOCK_OFFSET", "0"))
desktop.time = SimpleNamespace(monotonic=lambda: time.monotonic() + offset)
config.CUSTOM_MODELS_ENABLED = config.CUSTOM_ROUTER_OVERRIDE = True
config.CUSTOM_MODELS_PATH = "fixture-models.json"
config.load_custom_models(force=True)
def wait_on(name):
    mark(name)
    deadline = time.monotonic() + 4
    while not Path("release-" + name).exists() and time.monotonic() < deadline:
        time.sleep(.005)
    mark("done-" + name)
    return []
app.set_voice_sensor_enabled = lambda enabled: wait_on("voice-block")
app.brain.sqlite_store.list_qq_user_profiles = lambda: wait_on("read-block")
app.brain.sqlite_store.save_runtime = lambda data: mark("write-committed") or True
app.brain.sqlite_store.get_runtime = lambda: dict(
    route=config.LLM_ROUTER["default"], models=list(config.MODELS), providers=list(config.PROVIDERS))
def batch(rows, replace=False):
    mark("batch-size-" + str(len(rows)))
    if Path("patterns.db").exists():
        from modules.memory_sqlite import MemorySQLite
        return MemorySQLite("patterns.db").import_expression_patterns(rows, replace=replace)
    return dict(inserted=len(rows), skipped=0)
app.brain.sqlite_store.import_expression_patterns = batch
from services.gui_api.knowledge_service import KnowledgeGuiService
KnowledgeGuiService.import_file = lambda self, path: wait_on("import-block")
app.switch_character_runtime = lambda name: mark("character "+name) or True
app.start_push_to_talk = lambda: mark("ptt_start")
app.stop_push_to_talk = lambda: mark("ptt_stop")
app.start_gui_new_topic = lambda: mark("topic")
app.brain.prewarm_memory_vector_index = lambda: mark("ready")
app.cancel_gui_chat = lambda turn_id: mark("cancel "+str(turn_id))
def send(text, context, turn_id):
    mark(text)
    if text == 'crash':
        os._exit(2)
    if text == 'reject':
        return False
    link = app.desktop_chat
    link.publish_status("Thinking")
    if text == 'gap':
        # Drop the connection before the receipt and reply. Both must be replayed.
        link._socket.close()
        mark("dropped")
    if text != 'slow':
        link.publish_line("assistant", "reply "+text)
        link.publish_status("Idle")
    return True
app.on_gui_send = send
run_desktop_session(app, json.loads(sys.stdin.buffer.readline()))
mark("exit")
sys.exit(RESTART_EXIT_CODE if Path("restart").exists() else 0)
"""


@pytest.fixture
def split(tmp_path, monkeypatch, request):
    monkeypatch.setenv("TEST_BRAIN_CLOCK_OFFSET", str(getattr(request, "param", 0)))
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, (str(root), os.getenv("PYTHONPATH")))))
    monkeypatch.setenv("SUZU_DATA_DIR", str(tmp_path / "testdata"))
    monkeypatch.setenv("PYTHONUTF8", "1")
    monkeypatch.setattr(hud_window, "data_path", lambda name: str(tmp_path / name))
    monkeypatch.setattr(QtChatTrayApp, "_build_tray", lambda self: Mock())
    monkeypatch.setattr(QtChatTrayApp, "_maybe_hint_setup", lambda self: None)
    monkeypatch.setattr(QtChatTrayApp, "sync_active_character_visual", lambda self: None)
    import config
    for key in ("DND_MODE", "VOICE_SENSOR_ENABLED", "TTS_ENABLED"):
        monkeypatch.setattr(config, key, False, raising=False)
    (tmp_path / "boot.py").write_text(CHILD, encoding="utf8")
    chat = SplitDesktopChat()
    controls = DesktopControls(chat)
    ui = controls.create_tray()
    process = controls.process = BrainProcess(tmp_path, chat, ui)
    messages = []
    append = ui._append_history_message

    def record(role, text):
        messages.append((role, text))
        append(role, text)

    def trace():
        path = tmp_path / "events"
        return path.read_text(encoding="utf8") if path.exists() else ""

    ui._append_history_message = record
    try:
        process.start()
        ui._switch_to_panel()
        until(lambda: chat.connected and "ready" in trace())
        yield ui, chat, process, messages, trace
    finally:
        process.shutdown()
        ui._unsubscribe_chat()
        ui._work_session_timer.stop()
        ui._runtime_health_timer.stop()
        ui._win.close()
        ui._win.deleteLater()
        ui.deleteLater()
        chat.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)


def enter(ui, text):
    ui._input.setPlainText(text)
    ui._input.sendRequested.emit()


def test_reconnect_recovers_missed_receipt_and_reply_once(split):
    ui, chat, process, messages, trace = split
    assert process.child.pid != os.getpid()
    assert chat.server.serverAddress().toString() == "127.0.0.1"
    enter(ui, "你好")
    until(lambda: ("assistant", "reply 你好") in messages and not chat._pending)
    session = chat._socket
    enter(ui, "gap")
    until(lambda: not chat.connected)
    enter(ui, "未发草稿")
    ui._on_new_topic()
    assert ui._input.toPlainText() == "未发草稿"
    assert ui._history.last_user_text() == "gap"
    until(lambda: chat.connected and chat._socket is not session and not chat._pending)
    assert [row for row in messages if row[0] != "system"] == [
        ("user", "你好"), ("assistant", "reply 你好"), ("user", "gap"), ("assistant", "reply gap")
    ]
    assert trace().count("gap") == trace().count("ready") == 1
    assert "未发草稿" not in trace() and "topic" not in trace()
    assert not ui._chat_busy
    assert ui._settings_host_factory(ui).memory_store.list_episodes() == [{"title": "fixture"}]
    enter(ui, "slow")
    until(lambda: "slow" in trace())
    ui._btn_send.click()
    until(lambda: f"cancel {chat._turn}" in trace())
    ui._on_new_topic()
    until(lambda: "topic" in trace())
    assert not ui._history.last_user_text()


def test_restart_and_crash_do_not_resubmit_or_replace_new_draft(split, tmp_path):
    ui, chat, process, messages, trace = split
    first = process.child.pid
    ui._input.setPlainText("暂存")
    process.restart()
    until(lambda: chat.connected and trace().count("ready") == 2)
    assert process.child.pid != first and ui._input.toPlainText() == "暂存"
    (tmp_path / "restart").unlink()
    enter(ui, "crash")
    ui._input.setPlainText("后来编辑的文本")
    until(lambda: chat.connected and trace().count("ready") == 3)
    assert ui._input.toPlainText() == "后来编辑的文本"
    assert trace().count("crash") == 1
    assert any("未自动重发" in text for _, text in messages)
    enter(ui, "重启后")
    until(lambda: ("assistant", "reply 重启后") in messages)
    process.shutdown()
    assert process.child.returncode == 0


def test_rejection_and_settings_use_the_live_child(split):
    ui, chat, process, messages, trace = split
    enter(ui, "reject")
    until(lambda: not chat._pending)
    assert ui._input.toPlainText() == "reject" and not ui._chat_busy
    host = ui._settings_host_factory(ui)
    assert host.memory_store.list_episodes(limit=10) == [{"title": "fixture"}]
    assert host.plugin_manager.get_all_plugins_info() == [{"trigger": "fixture"}]
    assert not hasattr(host.plugin_manager, "execute_plugin")
    assert not hasattr(host, "brain")
    assert host.app.switch_character_runtime("fixture") is True
    assert trace().count("character fixture") == 1


def test_duplicate_requests_and_events_are_ignored():
    app = Mock()
    session = DesktopSession(app, 1, "key")
    msg = {"op": "send", "text": "hello", "id": 1}
    session._command(msg)
    session._command(msg)
    app.on_gui_send.assert_called_once_with("hello", None, turn_id=1)
    session.stop()
    chat = SplitDesktopChat()
    line = Mock()
    chat.subscribe(line, Mock())
    event = dict(op="line", seq=1, role="assistant", text="ok")
    chat._receive(event)
    chat._receive(event)
    line.assert_called_once_with("assistant", "ok")
    chat.close()
    chat.deleteLater()


def test_wrong_peer_cannot_resume_or_execute_settings():
    app = Mock()
    session = DesktopSession(app, 1, "actual key")
    ws = Mock()
    ws.recv.side_effect = ['{"nonce":"hello","op":"challenge"}', '{"op":"resume","proof":"bad","seq":0}']
    with pytest.raises(ValueError):
        session._resume(ws)
    assert not session.connected
    session._socket = ws
    session._settings_call(ws, dict(id="1", domain="app", method="restart_app", args=[], kwargs={}),
                           time.monotonic() + 1)
    app.restart_app.assert_not_called()
    assert json.loads(ws.send.call_args.args[0])["error"] == "ValueError"
    session.stop()


def test_timeout_releases_ptt_and_never_replays_hotkeys(split):
    ui, chat, process, messages, trace = split
    ui._on_ptt_start()
    until(lambda: "ptt_start" in trace())
    chat._check_connection()
    until(lambda: not chat._waiting_pong)
    first = chat._socket
    chat._waiting_pong = True
    chat._check_connection()
    until(lambda: chat.connected and chat._socket is not first)
    assert trace().count("ptt_start") == trace().count("ptt_stop") == 1


def test_disconnection_cancels_local_approvals_and_replay_is_bounded():
    app = Mock()
    session = DesktopSession(app, 1, "key")
    session._socket = Mock()
    _, reply = session._ask("confirm", title="test", summary="test")
    session._disconnected()
    assert reply.result(timeout=1) == "cancel"
    assert not session.connected
    for i in range(300):
        session.publish_line("assistant", str(i))
    assert len(session._events) == 256
    assert json.loads(session._events[0])["seq"] == 45
    session.stop()


def test_long_control_and_import_do_not_block_chat_or_quick_settings(split, tmp_path):
    from modules.gui.page_tasks import run_page_task
    from modules.gui.split_settings import SettingsCalls

    ui, chat, _, messages, trace = split
    calls = chat.findChild(SettingsCalls)
    page = QtWidgets.QWidget()
    done = []
    try:
        ui._toggle_voice()
        until(lambda: "voice-block" in trace())
        run_page_task(page, calls.service("knowledge").import_file, done.append, "fixture")
        until(lambda: "import-block" in trace())
        assert not page.isEnabled()
        enter(ui, "parallel")
        until(lambda: ("assistant", "reply parallel") in messages)
        assert calls.call("store", "save_runtime", {"value": 1})
        assert "done-" not in trace()
    finally:
        for name in ("voice-block", "import-block"):
            (tmp_path / f"release-{name}").touch()
    until(lambda: bool(done))
    assert page.isEnabled()
    page.deleteLater()


@pytest.mark.parametrize("split", [0, 3600, -3600], indirect=True)
def test_expired_queued_save_never_starts(split, tmp_path):
    from modules.gui.split_settings import SettingsCalls

    _, chat, _, _, trace = split
    calls = chat.findChild(SettingsCalls)
    assert "route" in calls.call("store", "get_runtime")
    first = calls.submit("store", "list_qq_user_profiles")
    until(lambda: "read-block" in trace())
    calls.timeout_sec = .12
    try:
        with pytest.raises(RuntimeError, match="超时"):
            calls.call("store", "save_runtime", {"value": "too late"})
    finally:
        calls.timeout_sec = 15
        (tmp_path / "release-read-block").touch()
    until(first.done)
    calls.call("store", "get_runtime")  # barrier on the same single writer
    assert "write-committed" not in trace()


def test_catalog_save_refreshes_child_and_rejects_stale_snapshot(split, tmp_path, monkeypatch):
    import config
    from modules.gui.settings_pages.catalog_io import save_model_catalog

    ui, chat, _, _, _ = split
    page = QtWidgets.QWidget()
    page.main_app = ui._settings_host_factory(ui)
    path = tmp_path / "fixture-models.json"
    monkeypatch.setattr(config, "CUSTOM_MODELS_PATH", str(path))
    monkeypatch.setattr(config, "CUSTOM_MODELS_VERSION", "")
    monkeypatch.setattr(config, "CUSTOM_MODELS_ENABLED", True)
    monkeypatch.setattr(config, "CUSTOM_ROUTER_OVERRIDE", True)
    monkeypatch.setattr(config, "_CUSTOM_MODELS_LOADED", False)
    for name in ("MODELS", "PROVIDERS", "LLM_ROUTER"):
        monkeypatch.setattr(config, name, {})
    alert = Mock()
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical", alert)
    for name in ("first", "second"):
        config.MODELS.clear()
        config.MODELS[name] = {"model": name, "provider": name}
        config.PROVIDERS.clear()
        config.PROVIDERS[name] = {"base_url": "http://127.0.0.1"}
        config.LLM_ROUTER["default"] = [name]
        assert save_model_catalog(page)
        active = page.main_app.memory_store.get_runtime()
        assert active["route"] == active["providers"] == [name]
        assert name in active["models"]
    assert "first" not in active["models"]
    alert.assert_not_called()
    changed = dict(models={"newer": {}}, providers={}, router={"default": ["newer"]})
    path.write_text(json.dumps(changed), encoding="utf-8")
    assert not save_model_catalog(page)
    assert json.loads(path.read_text(encoding="utf-8")) == changed
    assert config.LLM_ROUTER["default"] == ["newer"]
    alert.assert_called_once()
    page.deleteLater()


def test_native_save_http_edit_and_reload_share_one_lock(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    import config
    from modules.gui.settings_pages.catalog_io import save_model_catalog
    from services.gui_api.models_service import ModelsCatalogService

    path = tmp_path / "custom_models.json"
    monkeypatch.setattr(config, "CUSTOM_MODELS_PATH", str(path))
    monkeypatch.setattr(config, "CUSTOM_MODELS_ENABLED", True)
    monkeypatch.setattr(config, "CUSTOM_MODELS_VERSION", "")
    monkeypatch.setattr(config, "_CUSTOM_MODELS_LOADED", False)
    monkeypatch.setattr(config, "MODELS", {"native": {"model": "native"}})
    monkeypatch.setattr(config, "PROVIDERS", {})
    monkeypatch.setattr(config, "LLM_ROUTER", {})
    service = ModelsCatalogService(path)
    staged, release, editing, reloading = Event(), Event(), Event(), Event()
    replace = Path.replace

    def pause_first_replace(source, target):
        if target == path and not staged.is_set():
            staged.set()
            assert release.wait(5)
        return replace(source, target)

    def http_edit():
        editing.set()
        return service.upsert_provider({"id": "web", "base_url": "https://example.test"})

    def reload_config():
        reloading.set()
        return config.load_custom_models(force=True)

    monkeypatch.setattr(Path, "replace", pause_first_replace)
    with ThreadPoolExecutor(max_workers=3) as pool:
        native = pool.submit(save_model_catalog)
        try:
            assert staged.wait(3)
            http = pool.submit(http_edit)
            reload = pool.submit(reload_config)
            assert editing.wait(2) and reloading.wait(2)
            time.sleep(.05)
            assert not http.done() and not reload.done()
        finally:
            release.set()
        assert native.result() and http.result()["ok"] and reload.result()
    assert config.load_custom_models(force=True)
    assert "native" in config.MODELS and "web" in config.PROVIDERS
    assert not path.with_suffix(".json.tmp").exists()


def test_batched_import_checks_utf8_size_before_first_write(split):
    from modules.gui.split_settings import SettingsCalls

    _, chat, _, _, trace = split
    calls = chat.findChild(SettingsCalls)
    rows = [{"example": "好" * 200, "id": str(i)} for i in range(2000)]
    with pytest.raises(RuntimeError, match="1 MiB"):
        calls.call("store", "import_expression_patterns", rows + [{"text": "大" * 350000}])
    assert "batch-size" not in trace()
    assert calls.call("store", "import_expression_patterns", rows) == {"inserted": 2000, "skipped": 0}
    assert trace().count("batch-size-200") == 10


def test_json_conversion_and_unknown_type():
    from datetime import datetime
    from services.gui_api.desktop_link import encode

    data = json.loads(encode("result", path=Path("file"), moment=datetime(2026, 1, 1), tags={"z", "a"}))
    assert data["path"] == "file" and data["moment"] == "2026-01-01T00:00:00"
    assert data["tags"] == ["a", "z"]
    with pytest.raises(TypeError):
        encode("result", value=object())


def test_shutdown_unwinds_pending_settings_call(tmp_path):
    # A dedicated process lets us actually quit QApplication without killing pytest.
    code = """
from modules.chroma_runtime import prepare_windows_runtime
prepare_windows_runtime()
from PySide6 import QtCore, QtWidgets
from modules.gui.split_chat import SplitDesktopChat
from modules.gui.split_settings import SettingsCalls
app = QtWidgets.QApplication([])
chat = SplitDesktopChat()
chat.post = lambda *a, **kw: True
calls = SettingsCalls(chat)
released = []
def request():
    QtCore.QTimer.singleShot(25, app.quit)
    try:
        calls.call("store", "get_runtime")
    except RuntimeError:
        released.append(True)
QtCore.QTimer.singleShot(0, request)
app.exec()
assert released and not calls.waiting
chat.close()
"""
    env = dict(os.environ, SUZU_DATA_DIR=str(tmp_path), QT_QPA_PLATFORM="offscreen")
    subprocess.run([sys.executable, "-B", "-c", code], env=env, check=True, timeout=20)


def test_restart_budget_conflict_and_bounded_shutdown():
    from core.process_lifecycle import CORE_ALREADY_RUNNING_EXIT_CODE, RESTART_EXIT_CODE

    ui = QtCore.QObject()
    ui.request_quit, ui.append, ui.set_status = Mock(), Mock(), Mock()
    proc = BrainProcess(".", Mock(), ui)
    proc.failures = 3
    proc.child = Mock()
    proc.child.poll.return_value = RESTART_EXIT_CODE
    proc.poll()
    assert proc.failures == 0
    proc.child = Mock()
    proc.child.poll.return_value = CORE_ALREADY_RUNNING_EXIT_CODE
    proc.poll()
    ui.request_quit.assert_not_called()
    ui.append.assert_called_once()
    assert not proc.timer.isActive()
    proc.child = Mock()
    proc.child.wait.side_effect = subprocess.TimeoutExpired("fixture", 5)
    proc.shutdown()
    proc.child.terminate.assert_called_once()
    assert proc.child.wait.call_args_list[0].kwargs["timeout"] == 5


def test_slow_legacy_call_keeps_the_chat_editable(split, tmp_path):
    from PySide6.QtTest import QTest
    from modules.gui.split_settings import SettingsCalls

    ui, chat, _, _, trace = split
    calls = chat.findChild(SettingsCalls)
    form = ui._settings_dialog = QtWidgets.QDialog()
    observed = []

    def type_during_read():
        observed.append((form.isEnabled(), ui._input.isEnabled()))
        QTest.keyClicks(ui._input, "draft")
        (tmp_path / "release-read-block").touch()

    QtCore.QTimer.singleShot(300, type_during_read)
    calls.call("store", "list_qq_user_profiles")
    assert "done-read-block" in trace()
    assert observed == [(False, True)]
    assert ui._input.toPlainText() == "draft" and form.isEnabled()
    ui._settings_dialog = None
    form.deleteLater()


def test_settings_reentry_keeps_form_and_page_during_both_waits(split, tmp_path):
    from shiboken6 import isValid
    from modules.gui.split_settings import SettingsCalls

    ui, chat, _, _, _ = split
    calls = chat.findChild(SettingsCalls)
    form = ui._settings_dialog = QtWidgets.QDialog()
    form.open_page = Mock()
    form.show()
    observed = []

    def reopen():
        ui._btn_settings.click()
        ui._on_diary_clicked()
        observed.append((ui._settings_dialog is form, isValid(form) and form.isEnabled()))

    def retry_after_grace():
        try:
            reopen()
        finally:
            (tmp_path / "release-read-block").touch()

    # A brain UI message runs on a queued signal even while user input is excluded.
    chat._receive(dict(op="ui", name="settings", args=[]))
    QtCore.QTimer.singleShot(10, reopen)
    QtCore.QTimer.singleShot(300, retry_after_grace)
    try:
        calls.call("store", "list_qq_user_profiles")
        assert observed == [(True, True), (True, False)]
        assert isValid(form) and form.isEnabled()
        form.open_page.assert_not_called()
    finally:
        ui._settings_dialog.close()
        ui._settings_dialog.deleteLater()
        ui._settings_dialog = None


def test_replace_import_updates_matching_ids_in_every_batch(split, tmp_path):
    import sqlite3
    from modules.gui.split_settings import SettingsCalls

    _, chat, _, _, trace = split
    calls = chat.findChild(SettingsCalls)
    db = tmp_path / "patterns.db"
    db.touch()
    seed = [{"id": key, "example": "old"} for key in ("keep", "id250", "id425")]
    rows = [{"id": f"id{i}", "example": f"new{i}"} for i in range(451)]
    rows.append({"id": "id0", "example": "last"})
    load = calls.service("store").import_expression_patterns
    assert load(seed)["inserted"] == 3
    assert load(rows, replace=True) == {"inserted": 452, "skipped": 0}
    assert trace().count("batch-size-200") == 2 and "batch-size-52" in trace()
    assert load(seed, replace=False) == {"inserted": 0, "skipped": 3}
    with sqlite3.connect(db) as conn:
        saved = dict(conn.execute("SELECT id, example FROM expression_patterns"))
    assert saved == {item["id"]: item["example"] for item in seed + rows}


def test_transport_delay_does_not_renew_budget(split, monkeypatch):
    from modules.gui.split_settings import SettingsCalls

    _, chat, _, _, trace = split
    calls = chat.findChild(SettingsCalls)
    post = chat.post

    sent = []

    def delayed_post(op, **fields):
        if op == "settings" and fields.get("method") == "save_runtime":
            sent.append(fields)
            time.sleep(.25)
        return post(op, **fields)

    monkeypatch.setattr(chat, "post", delayed_post)
    calls.timeout_sec = .1
    with pytest.raises(RuntimeError):
        calls.call("store", "save_runtime", {"value": "late"})
    calls.timeout_sec = 15
    calls.call("store", "get_runtime")
    assert len(sent) == 1 and "deadline" not in sent[0]
    assert 0 < sent[0]["timeout_ms"] <= 100 and sent[0]["elapsed_ms"] >= 0
    assert "write-committed" not in trace()
    assert split[0]._settings_wait_depth == 0


def test_settings_timeout_uses_relative_time_and_rejects_invalid_budgets():
    from services.gui_api.desktop_link import settings_deadline

    def deadline(**fields):
        return settings_deadline(fields, online_at=1000, now=1002)

    # Elapsed and remaining time are independent of the peer's clock origin.
    assert deadline(elapsed_ms=1500, timeout_ms=3000) == 1004.5
    assert deadline(elapsed_ms=4000, timeout_ms=3000) == 1005
    assert deadline(deadline=1004) == 1004  # Already running local tray
    for invalid in [0, -1, False, "1000", 120001]:
        assert deadline(elapsed_ms=2000, timeout_ms=invalid, deadline=1004) <= 1002
    assert deadline() <= 1002
    assert deadline(timeout_ms=2000, elapsed_ms=-1) <= 1002
    assert deadline(deadline=999) <= 1002
