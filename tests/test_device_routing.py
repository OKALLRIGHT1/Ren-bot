"""Unit tests for cross-PC device routing, DesktopServer device RPC, and plugins."""
from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import io
from queue import Queue
import sys
from unittest.mock import Mock

from PIL import Image
import pytest

from services.device_routing import (
    get_default_device_target,
    get_device_routing_status,
    parse_device_override,
    register_device_bridge,
    resolve_device_target,
    set_default_device_target,
    unregister_device_bridge,
)
from services.gui_api.desktop_link import decode
from services.host_device_ops import is_blank_image


GRANT = "b" * 32


def _sample_jpeg(size=(160, 90)) -> str:
    img = Image.new("RGB", size, "navy")
    img.paste("gold", (10, 10, 80, 60))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("SUZU_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def desktop_server(monkeypatch):
    from integrations.desktop_server import DesktopServer

    monkeypatch.setenv("SUZU_VISION_CLIENT_HOST", "CLIENT-PC")
    srv = DesktopServer(Mock(), 0, "test-key")
    srv._socket = Mock()
    srv.outgoing = Queue()
    srv._socket.send = srv.outgoing.put
    register_device_bridge(srv)
    try:
        yield srv
    finally:
        unregister_device_bridge(srv)
        srv.stop()


def test_default_target_persistence_and_overrides(isolated_data_dir):
    assert get_default_device_target() == "auto"
    assert set_default_device_target("client") == "client"
    assert get_default_device_target() == "client"
    assert set_default_device_target("brain") == "brain"
    assert get_default_device_target() == "brain"
    assert set_default_device_target("auto") == "auto"

    with pytest.raises(ValueError):
        set_default_device_target("unknown_host")

    assert parse_device_override("看看小主机内存") == "brain"
    assert parse_device_override("截一下服务器的屏幕") == "brain"
    assert parse_device_override("看看主电脑显卡温度") == "client"
    assert parse_device_override("check device=brain") == "brain"
    assert parse_device_override("帮我看看CPU使用率") is None


def test_desktop_server_device_rpc_and_host_pinning(desktop_server, isolated_data_dir, monkeypatch):
    srv = desktop_server
    monkeypatch.setattr(sys, "argv", ["boot.py", "--brain-server"])

    # Wrong host must be rejected.
    srv._command(
        dict(
            op="device_capabilities",
            host="other-pc",
            display_host="OTHER-PC",
            grant=GRANT,
            metrics=True,
            control=True,
            screen=True,
        )
    )
    caps = srv.device_capabilities()
    assert caps["connected"] is True
    assert caps["metrics"] is False
    assert caps["screen"] is False

    # Matching host enables all capabilities.
    srv._command(
        dict(
            op="device_capabilities",
            host="client-pc",
            display_host="CLIENT-PC",
            grant=GRANT,
            metrics=True,
            control=True,
            screen=True,
        )
    )
    caps = srv.device_capabilities()
    assert caps["metrics"] is True
    assert caps["control"] is True
    assert caps["screen"] is True
    assert caps["host"] == "CLIENT-PC"

    # Auto mode resolves to client when connected & permitted.
    res = resolve_device_target(capability="metrics")
    assert res.target == "client"
    assert "CLIENT-PC" in res.host_label
    assert res.error == ""

    # One-shot screenshot RPC with JPEG validation and zero replay history.
    sample = _sample_jpeg()
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(srv.request_device, "screenshot", {"target": "primary"})
        msg = decode(srv.outgoing.get(timeout=2))
        assert msg["op"] == "device_request"
        assert msg["kind"] == "screenshot"
        assert msg["grant"] == GRANT
        # Wrong grant is ignored.
        srv._command(dict(op="device_response", id=msg["id"], grant="0" * 32, ok=True, data={"jpeg": sample}))
        assert not job.done()
        srv._command(
            dict(
                op="device_response",
                id=msg["id"],
                grant=GRANT,
                ok=True,
                data={"jpeg": sample, "display_count": 2, "active_title": "VS Code"},
            )
        )
        result = job.result(timeout=2)
        assert result["ok"] is True
        assert result["data"]["jpeg"] == sample
        assert not srv._events

    # Disconnect resets device grant cleanly and auto falls back to brain.
    srv._disconnected()
    assert srv.device_capabilities()["metrics"] is False
    fallback = resolve_device_target(capability="metrics")
    assert fallback.target == "brain"
    assert "自动回退" in fallback.fallback_note

    # Explicit client mode returns clear error when offline.
    set_default_device_target("client")
    err_res = resolve_device_target(capability="screen")
    assert err_res.target == "client"
    assert "未连接" in err_res.error


def test_system_monitor_and_vision_routing(desktop_server, isolated_data_dir, monkeypatch):
    from plugins.system_monitor.plugin import Plugin as SystemMonitorPlugin
    from plugins.vision.plugin import Plugin as VisionPlugin

    srv = desktop_server
    monkeypatch.setattr(sys, "argv", ["boot.py", "--brain-server"])
    srv._command(
        dict(
            op="device_capabilities",
            host="client-pc",
            display_host="CLIENT-PC",
            grant=GRANT,
            metrics=True,
            control=True,
            screen=True,
        )
    )

    # 1. system_monitor routes default check to main PC.
    sysmon = SystemMonitorPlugin()

    def _fake_request_device(kind, params=None, timeout=10.0):
        if kind == "metrics":
            return {
                "ok": True,
                "data": {
                    "host": "CLIENT-PC",
                    "cpu": {"percent": 22.5, "cores": 16, "freq_mhz": 4200, "temperature": 55.0},
                    "memory": {"total_gb": 32.0, "used_gb": 12.0, "available_gb": 20.0, "percent": 37.5},
                    "disks": [{"mount": "C:\\", "total_gb": 500.0, "used_gb": 200.0, "free_gb": 300.0, "percent": 40.0}],
                    "gpus": [{"index": 0, "name": "RTX 4070", "percent": 15.0, "memory_total_mb": 12288.0, "memory_used_mb": 2048.0, "temperature": 48.0}],
                },
                "error": "",
            }
        if kind == "control":
            return {"ok": True, "data": {"message": "✅ 音量已调整至 60%"}, "error": ""}
        if kind == "screenshot":
            return {
                "ok": True,
                "data": {"jpeg": _sample_jpeg(), "display_count": 1, "active_title": "Browser"},
                "error": "",
            }
        return {"ok": False, "data": {}, "error": "bad"}

    monkeypatch.setattr(srv, "request_device", _fake_request_device)

    out_client = asyncio.run(sysmon.run("check", {"raw_text": "看看电脑状态"}))
    assert "CLIENT-PC" in out_client
    assert "RTX 4070" in out_client

    out_ctrl = asyncio.run(sysmon.run("set_volume ||| 60", {"raw_text": "把音量调到60"}))
    assert "音量已调整至 60%" in out_ctrl
    assert "CLIENT-PC" in out_ctrl

    # Per-request override routes to brain even when client is online.
    out_brain = asyncio.run(sysmon.run("cpu", {"raw_text": "看看小主机CPU"}))
    assert "小主机" in out_brain

    # 2. vision & qq_screenshot expose screen capability in --brain-server and route to client.
    vision = VisionPlugin()
    cap_ids = [c.id for c in vision.get_capabilities()]
    assert "vision.screen" in cap_ids
    assert "vision.camera" not in cap_ids

    img_payload = asyncio.run(vision.run("帮我看看屏幕", {"raw_text": "帮我看看屏幕"}))
    assert isinstance(img_payload, dict)
    assert img_payload["__type__"] == "image_payload"
    assert "CLIENT-PC" in img_payload["text"]

    qq_payload = asyncio.run(
        vision.run(
            "截图发我",
            {"source": "qq_gateway", "invoked_tool": "qq_screenshot", "raw_text": "截图发我"},
        )
    )
    assert isinstance(qq_payload, dict)
    assert qq_payload["__type__"] == "gateway_image"
    assert "CLIENT-PC" in qq_payload["caption"]

    # Blank image detection guard
    assert is_blank_image(Image.new("RGB", (64, 64), (0, 0, 0))) is True
    assert is_blank_image(Image.open(io.BytesIO(base64.b64decode(_sample_jpeg())))) is False

    status = get_device_routing_status()
    assert status["default_target"] == "auto"
    assert status["client_connected"] is True
    assert status["client_metrics_enabled"] is True
    assert status["client_screen_enabled"] is True


def test_client_supervisor_respawns_qt_inside_live_tunnel():
    from deploy.split import client_supervisor as s

    ports = {18098, 18097, 18096}
    ssh = Mock(pid=10)
    ssh.poll.return_value = None
    qt1 = Mock()
    qt1.poll.return_value = None
    qt1.wait.return_value = s.RESTART_EXIT_CODE
    qt2 = Mock()
    qt2.poll.return_value = None
    qt2.wait.return_value = 0

    spawn = Mock(side_effect=[ssh, qt1, qt2])
    cmd = s.forwarding_args("brain-host", [(p, p) for p in sorted(ports)])
    rc = s.run(cmd, ports, ["qt"], spawn=spawn, listeners=lambda _pid: ports)
    assert rc == 0
    assert [c.args[0] for c in spawn.call_args_list] == [cmd, ["qt"], ["qt"]]
    # SSH tunnel stayed up during Qt restart and was only terminated on final exit.
    ssh.terminate.assert_called_once()

