"""No real windows, personal data, model requests or user keystrokes."""
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import io
from queue import Queue
import sys
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image

from services.gui_api.desktop_capture import MAX_JPEG, checked_jpeg, focus_key
from services.gui_api.desktop_link import decode, request_packet

TITLE = "Suzu - fixture"
GRANT = "a" * 32


def sample(size=(120, 80)):
    picture = Image.new("RGB", size, "green")
    picture.paste("orange", (0, 0, 50, 50))
    return picture


def jpeg(size=(120, 80)):
    buf = io.BytesIO()
    sample(size).save(buf, "JPEG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.mark.parametrize("value", ["", "?!", 1, pytest.param("a" * MAX_JPEG * 2, id="size"), pytest.param(jpeg((1025, 60)), id="width"), pytest.param(jpeg()[:-4], id="incomplete")])
def test_invalid_images(value):
    assert not checked_jpeg(value)


@pytest.fixture
def backend(monkeypatch):
    from integrations.desktop_server import DesktopServer
    monkeypatch.setenv("SUZU_VISION_CLIENT_HOST", "GENGAR")
    srv = DesktopServer(Mock(), 0, "test")
    srv._socket = Mock()
    srv.outgoing = Queue()
    srv._socket.send = srv.outgoing.put
    yield srv
    srv.stop()


def permit(srv, grant=GRANT, host="gengar"):
    srv._command(dict(op="capture_permission", host=host, grant=grant))


def answer(srv, request, grant=GRANT, image=None):
    srv._command(dict(op="capture_result", id=request, grant=grant, jpeg=image or jpeg()))


def test_one_shot_host_consent_and_no_replay(backend):
    srv = backend
    assert not srv.request_capture(TITLE)
    permit(srv, host="other")
    assert not srv.request_capture(TITLE)
    assert srv.outgoing.empty()
    permit(srv)
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(srv.request_capture, TITLE)
        msg = decode(srv.outgoing.get(timeout=2))
        assert msg["op"] == "capture_window" and msg["focus"] == focus_key(TITLE, msg["id"])
        assert not srv.request_capture(TITLE)
        answer(srv, "other")
        answer(srv, msg["id"], grant="other")
        assert not job.done()
        answer(srv, msg["id"])
        assert job.result(timeout=2) == jpeg()
        assert not srv._events and not srv._capture
        answer(srv, msg["id"])
        assert not srv._capture


@pytest.mark.parametrize("kind", ["revoke", "disconnect", "timeout", "malformed"])
def test_interrupt_and_late_reply(backend, kind, monkeypatch):
    srv = backend
    permit(srv)
    if kind == "timeout":
        monkeypatch.setattr("integrations.desktop_server.TIMEOUT", .08)
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(srv.request_capture, TITLE)
        msg = decode(srv.outgoing.get(timeout=2))
        if kind == "revoke":
            permit(srv, "")
        if kind == "disconnect":
            srv._disconnected()
        if kind == "malformed":
            answer(srv, msg["id"], image="bad")
        assert job.result(timeout=2) == ""
        answer(srv, msg["id"])
        assert not srv._capture and not srv._events
        if kind in ("disconnect", "revoke"):
            assert not srv.capture_enabled


@pytest.mark.parametrize("case", ["locked", "mismatch", "changed", "sensitive", "chat", "revoked", "black", "success"])
def test_focus_and_private_windows(monkeypatch, case):
    from modules.gui import authorized_capture as client
    info = (123, 456, "editor.exe", TITLE)
    moved = (124, 456, "editor.exe", TITLE)
    if case == "locked":
        info = None
    if case == "mismatch":
        info = moved[:3] + ("other",)
    if case == "sensitive":
        info = info[:3] + ("登录密码",)
    if case == "chat":
        info = (123, 456, "qq.exe", TITLE)
    monkeypatch.setattr(client, "foreground", Mock(side_effect=[info, moved if case == "changed" else info, info]))
    grab = Mock(side_effect=lambda h: Image.new("RGB", (640, 480)) if case == "black" else sample((1680, 860)))
    monkeypatch.setattr(client, "grab_window", grab)
    request = "b" * 32
    title = info[3] if case in ("sensitive", "chat") else TITLE
    value = client.capture_frame(request, focus_key(title, request), lambda: case != "revoked")
    if case == "success":
        assert checked_jpeg(value)
        grab.assert_called_once_with(123)
        request_packet("capture_result", id=request, grant=GRANT, jpeg=value)
    else:
        assert not value
        if case not in ("changed", "black"):
            grab.assert_not_called()


@pytest.mark.parametrize("case", ["success", "reject", "locked", "disabled", "switch", "old_client", "dnd"])
def test_sensor_uses_only_paired_image(monkeypatch, case):
    from modules.vision import capture
    monkeypatch.setattr("config.DND_MODE", case == "dnd")
    from services.chat_support.sensor_event_service import SensorEventService, SensorGatekeeperResult
    monkeypatch.setattr(sys, "argv", ["boot.py", "--brain-server"])
    forbidden = Mock(side_effect=AssertionError("brain screen accessed"))
    monkeypatch.setattr(capture, "get_active_window_title", forbidden)
    monkeypatch.setattr(capture, "take_screenshot_base64", forbidden)
    blank = lambda *a, **kw: ""
    service = SensorEventService(
        screen_sensor_ref_getter=lambda: None, format_sensor_observations=blank,
        build_sensor_usage_context=blank, build_sensor_interaction_context=blank,
        build_sensor_persona_prompt=blank, format_recent_sensor_reply_block=blank,
        build_sensor_spontaneous_style_block=blank, build_live2d_self_awareness_hint=blank,
        compress_sensor_text=blank, desktop_locked=lambda: case == "locked",
    )
    channel = Mock(capture_enabled=case != "disabled")
    channel.request_capture.return_value = "" if case == "reject" else jpeg()
    if case != "old_client":
        service.client_capture = channel
    service.run_gatekeeper = AsyncMock(return_value=SensorGatekeeperResult(False))
    analyze, send = AsyncMock(return_value="green"), AsyncMock(return_value=True)
    ok = asyncio.run(service.handle_window_event(
        window_title=TITLE, category="work", app_name="editor", use_vision=True,
        reason="switch" if case == "switch" else "duration", vision_mode="direct",
        chat_with_ai=forbidden, analyze_image=analyze, send_sensor_reply=send,
    ))
    assert ok == (case == "success")
    if case == "success":
        assert analyze.await_args.args[0] == jpeg()
        assert send.await_args.args[4] is True
    else:
        analyze.assert_not_awaited()
        send.assert_not_awaited()
    if case in ("success", "reject"):
        channel.request_capture.assert_called_once_with(TITLE)
    else:
        channel.request_capture.assert_not_called()
    if case in ("switch", "disabled", "old_client"):
        service.run_gatekeeper.assert_awaited_once()
    forbidden.assert_not_called()


def test_client_permission_is_local_and_revocable(tmp_path):
    import os
    from pathlib import Path
    import subprocess

    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SUZU_DATA_DIR=str(tmp_path),
               PYTHONPATH=os.pathsep.join(filter(None, (str(root), os.getenv("PYTHONPATH")))))
    subprocess.run([sys.executable, "-B", str(Path(__file__).resolve())], cwd=tmp_path,
                   env=env, check=True, timeout=30)


if __name__ == "__main__":
    from modules.gui.attached_chat import AttachedChat
    from modules.gui.attached_tray import AttachedTray
    from PySide6 import QtWidgets

    app = QtWidgets.QApplication([])
    chat = AttachedChat(18098, "fixture")
    chat.connected = True
    chat.post = Mock(return_value=True)
    cap = chat.capture
    monkeypatch = pytest.MonkeyPatch()
    ui = Mock(_chat=chat)
    cap.online("other")
    assert not cap.supported and not cap.set_enabled(True)
    cap.supported = True
    box = QtWidgets.QMessageBox
    monkeypatch.setattr(box, "question", lambda *args: box.No)
    AttachedTray._toggle_capture(ui, True)
    assert not cap.enabled and not chat.post.called
    monkeypatch.setattr(box, "question", lambda *args: box.Yes)
    AttachedTray._toggle_capture(ui, True)
    assert cap.enabled and cap._grant
    grant = cap._grant
    job = cap._pending = ("request", Mock(), float("inf"))
    AttachedTray._toggle_capture(ui, False)
    cap._finish(job, "must_not_send")
    job[1].set.assert_called_once()
    assert not cap.enabled and not cap._grant
    assert [c.kwargs["grant"] for c in chat.post.call_args_list] == [grant, ""]
    cap.set_enabled(True)
    job = cap._pending = ("later", Mock(), float("inf"))
    chat.offline.emit()
    cap._finish(job, "stale_image")
    assert not cap.supported and not cap._grant
    assert not any(c.args[0] == "capture_result" for c in chat.post.call_args_list)
    assert not AttachedChat(18098, "new").capture.enabled
    chat.close()
