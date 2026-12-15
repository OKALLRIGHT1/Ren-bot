"""The same desktop conversation contract is used by Qt and the in-process core."""
from concurrent.futures import ThreadPoolExecutor
import asyncio
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from PySide6 import QtCore, QtWidgets

from core.application import Live2DApplication
from modules.gui.app import QtChatTrayApp
from modules.gui.config import QtGuiConfig
from modules.gui.widgets import hud_window
from services.gui_api.desktop_chat import DesktopChat, LocalDesktopChat


def pump():
    for _ in range(5):
        QtWidgets.QApplication.processEvents()


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setattr(hud_window, "data_path", lambda name: str(tmp_path / name))
    monkeypatch.setattr(QtChatTrayApp, "_build_tray", lambda self: Mock())
    monkeypatch.setattr(QtChatTrayApp, "_maybe_hint_setup", lambda self: None)
    monkeypatch.setattr(QtChatTrayApp, "sync_active_character_visual", lambda self: None)
    windows = []

    def create(chat):
        ui = QtChatTrayApp(chat=chat, cfg=QtGuiConfig(start_minimized_to_tray=False))
        windows.append(ui)
        return ui

    yield create, windows
    for ui in windows:
        ui._work_session_timer.stop()
        ui._runtime_health_timer.stop()
        ui._win.close()
        ui._win.deleteLater()
        ui.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_chat_window_works_without_loading_the_brain(tmp_path):
    script = """
import sys
from unittest.mock import Mock
from modules.qt_gui import QtChatTrayApp, QtGuiConfig
from services.gui_api.desktop_chat import DesktopChat
QtChatTrayApp._start_global_listeners = lambda self: None
QtChatTrayApp._build_tray = lambda self: Mock()
QtChatTrayApp._maybe_hint_setup = lambda self: None
app = QtChatTrayApp(chat=Mock(spec=DesktopChat), cfg=QtGuiConfig(start_minimized_to_tray=False))
app._switch_to_panel()
app._app.processEvents()
app._input.setPlainText('draft')
assert app._input.isVisible() and app._input.toPlainText() == 'draft'
assert not {'chromadb', 'modules.advanced_memory', 'core.application', 'services.chat_service'} & sys.modules.keys()
app._win.close()
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SUZU_DATA_DIR=str(tmp_path))
    root = str(Path(__file__).resolve().parents[1])
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (root, env.get("PYTHONPATH"))))
    subprocess.run([sys.executable, "-B", "-c", script], env=env, cwd=tmp_path, check=True, timeout=45)


def test_panel_uses_only_the_injected_chat_contract(desktop):
    create, _ = desktop
    chat = Mock(spec=DesktopChat)
    chat.send.return_value = True
    ui = create(chat)
    assert not {"brain", "loop", "app", "chat_service", "tts"}.intersection(vars(ui))
    chat.panel_ready.assert_not_called()
    ui._switch_to_panel()
    pump()
    ui._input.setPlainText("第一条")
    ui._input.sendRequested.emit()
    assert ui._chat_busy
    ui._input.setPlainText("暂存")
    ui._btn_send.click()
    assert ui._input.toPlainText() == "暂存"
    chat.cancel.assert_called_once_with()
    ui._on_regenerate()
    ui._bridge.sig_send_text.emit("语音")
    ui._send_react_command("[CMD: health]", "")
    assert chat.send.call_args_list == [
        call("第一条", None), call("第一条", None), call("语音", None), call("[CMD: health]", None),
    ]
    assert ui._history.last_user_text() == "第一条"
    ui._on_new_topic()
    chat.new_topic.assert_called_once_with()
    assert ui._history.last_user_text() == ""
    ui._switch_to_ball()
    ui._switch_to_panel()
    pump()
    chat.panel_ready.assert_called_once_with()
    assert ui._input.toPlainText() == "暂存"


def test_disconnect_never_removes_a_newer_panel():
    chat = LocalDesktopChat(Mock())
    old, new = Mock(), Mock(return_value=True)
    disconnect_old = chat.subscribe(old, Mock())
    disconnect_new = chat.subscribe(new, Mock())
    disconnect_old()
    assert chat.publish_line("assistant", "切换后")
    new.assert_called_once_with("assistant", "切换后")
    old.assert_not_called()
    disconnect_new()
    disconnect_new()
    assert not chat.connected
    assert not chat.publish_line("assistant", "离线")


def test_unavailable_loop_keeps_draft_and_does_not_echo(desktop):
    create, _ = desktop
    app = Live2DApplication.__new__(Live2DApplication)
    ui = create(LocalDesktopChat(app.on_gui_send))
    ui._switch_to_panel()
    closed = asyncio.new_event_loop()
    closed.close()
    for loop in (None, closed):
        app.loop = loop
        ui._input.setPlainText("保留草稿")
        ui._on_send_clicked()
        assert ui._input.toPlainText() == "保留草稿"
        assert ui._history.last_user_text() == ""
        assert not ui._chat_busy


def test_real_wiring_preserves_queued_delivery_and_settings(desktop, monkeypatch):
    _, windows = desktop
    app = Live2DApplication.__new__(Live2DApplication)
    app.brain = Mock()
    app.screen_sensor = app.runtime_health = app.plugin_manager = None
    app.emotion_controller = SimpleNamespace(current_emotion="smile")
    app.logger = Mock()
    app.gui_ws_server = Mock()
    app._record_recent_chat_log = Mock()
    app.publish_display_state = Mock()
    app._sync_qt_gui_visibility = Mock()
    app._sync_live2d_frontend_health = Mock()
    app.on_gui_send = Mock(return_value=True)
    app.cancel_gui_chat = Mock()
    app.start_gui_new_topic = Mock()
    app.set_dnd_mode = Mock()
    app._apply_mode_preset = Mock(return_value="完成")
    app.set_tts_enabled = Mock()
    handles = []

    def exercise():
        ui, chat = app.qt_ui, app.desktop_chat
        windows.append(ui)
        handles.append(chat)
        assert chat.connected
        assert not {"brain", "loop", "app", "chat_service", "tts"}.intersection(vars(ui))
        host = ui._settings_host_factory(ui)
        assert host.app is app and host.brain is app.brain
        assert host.plugin_manager is app.plugin_manager
        assert host.apply_asr_settings == app.apply_asr_settings
        assert host.apply_external_settings == ui.apply_external_settings
        ui.toggle_hotkey()
        pump()
        app.brain.prewarm_memory_vector_index.assert_called_once_with()
        ui._input.setPlainText("测试")
        ui._on_send_clicked()
        app.on_gui_send.assert_called_once_with("测试", None)
        assert ui._history.last_user_text() == "测试"
        assert ui._chat_busy
        ui._append_history_message = Mock(wraps=ui._append_history_message)

        def reply():
            app._on_ui_append({"role": "assistant", "text": "收到"})
            app._on_ui_status({"text": "Idle"})

        with ThreadPoolExecutor(max_workers=1) as worker:
            worker.submit(reply).result(timeout=5)
        ui._append_history_message.assert_not_called()
        assert ui._chat_busy
        pump()
        ui._append_history_message.assert_called_once_with("assistant", "收到")
        assert not ui._chat_busy
        assert app.publish_display_state.call_args.args[0]["emotion"] == "[smile]"
        app._record_recent_chat_log.assert_called_once_with("assistant", "收到")
        assert app.gui_ws_server.emit.call_args_list == [
            call({"type": "log", "role": "assistant", "text": "收到"}),
            call({"type": "status", "text": "Idle", "level": "info"}),
        ]
        ui._on_stop_clicked()
        ui._on_new_topic()
        app.cancel_gui_chat.assert_called_once_with()
        app.start_gui_new_topic.assert_called_once_with()
        ui._toggle_dnd()
        app.set_dnd_mode.assert_called_once()
        ui._apply_mode_preset("companion")
        app._apply_mode_preset.assert_called_once_with("companion")

    monkeypatch.setattr(QtWidgets.QApplication, "exec", staticmethod(exercise))
    app._run_qt_gui()
    assert app.desktop_chat is None
    assert not handles[0].connected


@pytest.mark.asyncio
async def test_heartbeat_records_once_only_after_delivery():
    app = Live2DApplication.__new__(Live2DApplication)
    app.desktop_chat = LocalDesktopChat(Mock())
    app._record_recent_chat_log = Mock()
    app.gui_ws_server = None
    line = Mock(return_value=False)
    detach = app.desktop_chat.subscribe(line, Mock())
    assert not await app.deliver_heartbeat_text("收到了吗")
    app._record_recent_chat_log.assert_not_called()
    line.return_value = True
    assert await app.deliver_heartbeat_text("收到了吗")
    app._record_recent_chat_log.assert_called_once_with("assistant", "收到了吗")
    detach()
    assert not await app.deliver_heartbeat_text("离线")
    assert line.call_count == 2
    assert app._record_recent_chat_log.call_count == 1
