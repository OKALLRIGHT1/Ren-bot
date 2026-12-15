"""Isolate Qt, its owner and its independently restarted brain from real user data."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from unittest.mock import Mock


def test_independent_qt(tmp_path):
    root = Path(__file__).resolve().parents[1]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    sys_path = [p for p in os.getenv("PYTHONPATH", "").split(os.pathsep) if p]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), str(root), *sys_path]),
               SUZU_DATA_DIR=str(tmp_path / "user"), SUZU_DESKTOP_PORT=str(port),
               SUZU_DESKTOP_KEY_FILE=str(tmp_path / "desktop.key"),
               QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
    for name in ("boot.py", "config.py"):
        shutil.copyfile(root / name, tmp_path / name)
    (tmp_path / ".env").touch()
    subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--probe"], cwd=tmp_path,
                   env=env, check=True, timeout=100)


def test_attached_channel_rejects_device_control_and_configuration():
    from integrations.desktop_server import DesktopServer

    app = Mock()
    backend = DesktopServer(app, 18098, "fixture")
    backend._socket = Mock()
    try:
        for op in ("settings", "catalog", "control", "answer", "health"):
            backend._command(dict(op=op, name="restart", id=1, args=[]))
        backend._command(dict(op="send", id=2, text="[CMD: hidden]"))
        assert not app.mock_calls
        assert backend._socket.send.call_count == 6
    finally:
        backend.stop()


def test_pairing_requires_a_valid_local_file(tmp_path, monkeypatch):
    import pytest
    from services.gui_api.desktop_pairing import endpoint, init_key

    path = tmp_path / "pairing.key"
    monkeypatch.setenv("SUZU_DESKTOP_KEY_FILE", str(path))
    monkeypatch.setenv("SUZU_DESKTOP_PORT", "18098")
    with pytest.raises(ValueError):
        endpoint()
    assert init_key() == path
    port, key = endpoint()
    assert port == 18098 and len(key) == 64
    with pytest.raises(FileExistsError):
        init_key()
    path.write_text("bad-key", encoding="ascii")
    with pytest.raises(ValueError):
        endpoint()
    monkeypatch.setenv("SUZU_DESKTOP_PORT", "65536")
    with pytest.raises(ValueError, match="SUZU_DESKTOP_PORT"):
        endpoint()


def test_brain_server_never_opens_a_local_window_or_microphone(monkeypatch):
    import core.application as runtime

    app = runtime.Live2DApplication.__new__(runtime.Live2DApplication)
    app._desktop_server = Mock()
    app._requested_exit_code = 0
    app.logger = Mock()
    app.initialize = app.start_async_loop = app.cleanup = Mock()
    app._run_qt_gui = app._run_tk_gui = Mock()
    monkeypatch.setattr(runtime.config, "GUI_BACKEND", "qt")
    assert app.run() == 0
    app._run_qt_gui.assert_not_called()
    app._desktop_server.run.assert_called_once()
    app._configure_asr_settings = Mock()
    assert app._ensure_voice_sensor_loaded() is None
    app._configure_asr_settings.assert_not_called()
    app._live2d_exe_candidates = Mock()
    app.start_live2d_renderer(force=True)
    app._live2d_exe_candidates.assert_not_called()
    assert not app._sync_live2d_activity_settings({})


def _brain():
    import asyncio
    import logging
    import threading
    import boot
    assert Path(boot.ROOT_DIR).resolve() == Path.cwd().resolve(), boot.ROOT_DIR
    from core.application import Live2DApplication as App

    def record(line):
        with Path("trace").open("a", encoding="utf8") as out:
            print(line, file=out)

    def init(self):
        assert self._desktop_server is not None
        assert self._ensure_voice_sensor_loaded() is None
        self.logger = logging.getLogger("test")
        self.brain = Mock()
        self.brain.clear_short_term.side_effect = lambda: record("topic")
        self._build_gui_character = lambda: {"name": "测试角色"}
        self.chat_service = Mock()

        async def reply(text, ctx):
            record(ctx["source"] + " " + text)
            self._on_ui_status({"text": "Thinking"})
            if text == "stop":
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    record("cancel")
                    raise
            if text == "during":
                await asyncio.sleep(.15)
            self._on_ui_append({"role": "assistant", "text": "回 " + text})
            self._on_ui_status({"text": "Idle"})

        self.chat_service.process = reply

    def start(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

        def end():
            until = time.monotonic() + 70
            while not Path("exit").exists() and time.monotonic() < until:
                time.sleep(.02)
            self._headless_stop_event.set()

        threading.Thread(target=end, daemon=True).start()

    App.initialize, App.start_async_loop = init, start
    App.cleanup = lambda self, **kwargs: self.loop.call_soon_threadsafe(self.loop.stop)
    boot.main()


def _client():
    import runpy
    from modules.chroma_runtime import prepare_windows_runtime
    prepare_windows_runtime()
    from PySide6 import QtWidgets
    from modules.gui.attached_chat import AttachedChat
    from modules.gui.attached_tray import AttachedTray
    from services.gui_api.desktop_pairing import endpoint

    cmd = [sys.executable, "-B", "boot.py", "--init-desktop-key"]
    subprocess.run(cmd, check=True)
    port, key = endpoint()
    assert subprocess.run(cmd).returncode and endpoint() == (port, key)
    # A busy tray must explain the conflict without opening a second window.
    from core.single_instance import SingleInstanceLock
    from core.process_lifecycle import CORE_ALREADY_RUNNING_EXIT_CODE
    guard = SingleInstanceLock(Path.cwd(), "split_qt")
    assert guard.acquire()
    try:
        busy = subprocess.run([sys.executable, "-B", "boot.py", "--connect-qt"],
                              capture_output=True, timeout=15)
        assert busy.returncode == CORE_ALREADY_RUNNING_EXIT_CODE
        assert "独立副本" in busy.stdout.decode("utf8")
    finally:
        guard.release()
    qt = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    AttachedTray._start_global_listeners = lambda self: None

    def wait(condition, seconds=15):
        until = time.monotonic() + seconds
        while not condition():
            qt.processEvents()
            assert time.monotonic() < until, "waiting for independent Qt"
            time.sleep(.004)
        qt.processEvents()

    def trace():
        return Path("trace").read_text(encoding="utf8") if Path("trace").exists() else ""

    def start():
        Path("exit").unlink(missing_ok=True)
        return subprocess.Popen([sys.executable, "-B", __file__, "--brain-server"],
                                stdin=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def stop(brain):
        Path("exit").touch()
        assert brain.wait(12) == 0

    def check(ui):
        chat = ui._chat
        assert chat.server is None
        assert not {"core.application", "chromadb", "services.chat_service"}.intersection(sys.modules)
        ui._ball_btn.click()
        assert ui._btn_voice.isHidden() and ui._btn_mode.isHidden()
        ui._refresh_tray_menu()
        tray_texts = [a.text() for a in ui._tray_menu.actions()]
        assert any("重启客户端" in t for t in tray_texts)
        assert not any("重启远程大脑" in t or "重启后端" in t for t in tray_texts)
        lines = []
        append = ui._append_history_message

        def capture(role, text):
            lines.append((role, text))
            append(role, text)

        def send(text):
            ui._input.setPlainText(text)
            ui._input.sendRequested.emit()

        ui._append_history_message = capture
        wait(chat._retry.isActive)
        send("离线草稿")
        assert ui._input.toPlainText() == "离线草稿"
        brain = start()
        try:
            wait(lambda: chat.connected)
            assert ui._peer_name == "测试角色"
            print("PROBE independent paired", flush=True)
            send("during")
            wait(lambda: "text_input during" in trace())
            first = chat._socket
            first.abort()
            wait(lambda: chat.connected and chat._socket is not first and ("assistant", "回 during") in lines)
            assert trace().count("during") == lines.count(("assistant", "回 during")) == 1
            assert lines.count(("user", "during")) == 1
            send("stop")
            wait(lambda: "text_input stop" in trace())
            ui._btn_send.click()
            wait(lambda: "cancel" in trace())
            ui._on_new_topic()
            wait(lambda: "topic" in trace())
            for secret in ("x" * 64, key):
                extra = AttachedChat(port, secret)
                extra.connect_brain()
                wait(extra._retry.isActive)
                assert not extra.connected and chat.connected
                extra.close()
            print("PROBE no duplicate, cancel/new topic, unpaired and competing clients denied", flush=True)
            ui._input.setPlainText("未提交")
            old = chat._instance
            stop(brain)
            wait(lambda: not chat.connected)
            brain = start()
            wait(lambda: chat.connected and chat._instance != old)
            assert ui._input.toPlainText() == "未提交"
            send("again")
            wait(lambda: ("assistant", "回 again") in lines)
            print("PROBE brain restart, seq reset and draft retained", flush=True)
            chat.close()
            assert brain.poll() is None
            fresh = AttachedChat(port, key)
            replies = []
            fresh.subscribe(lambda *args: replies.append(args), lambda *_: None)
            fresh.connect_brain()
            wait(lambda: fresh.connected)
            assert replies == [("user", "again"), ("assistant", "回 again")]
            assert fresh.send("new client", {"source": "qq_gateway"})
            wait(lambda: ("assistant", "回 new client") in replies)
            assert "text_input new client" in trace()
            fresh.close()
            assert brain.poll() is None
            print("PROBE independent Qt reattach and source isolation", flush=True)
        finally:
            if brain.poll() is None:
                stop(brain)
            ui._tray.hide()
            ui._win.close()
        return 0

    AttachedTray.run = check
    sys.argv = ["boot.py", "--connect-qt"]
    runpy.run_path("boot.py", run_name="__main__")


if __name__ == "__main__":
    if "--brain-server" in sys.argv:
        _brain()
    else:
        _client()
