"""Regression tests for the shared Qt, GUI HTTP and core settings writer."""
import asyncio
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PySide6 import QtWidgets

from core.application import Live2DApplication
from integrations.gui_http import GuiHttpServer
from modules import runtime_settings as store
from modules.gui.settings_pages.sedentary_page import SedentarySettingsPage


@pytest.fixture
def settings_file(tmp_path, monkeypatch):
    path = tmp_path / "runtime_settings.json"
    monkeypatch.setattr(store, "RUNTIME_SETTINGS_PATH", path)
    store.update_runtime_settings({"old": True, "gui_access_token": "test-token"})
    return path


def http_client(path, app_ref=None):
    server = GuiHttpServer(access_token="test", app_ref=app_ref)
    server._build_paths = lambda root: {
        "runtimeSettings": str(path), "customModels": str(path.parent / "models.json"),
        "characters": str(path.parent / "chars.json"), "mcpConfig": str(path.parent / "mcp.json"),
    }
    app = web.Application(middlewares=[server._cors_middleware, server._auth_middleware])
    app.router.add_get("/gui/settings", server._handle_settings_get)

    async def save(request):
        return await server._handle_settings_save(request, "runtimeSettings")

    app.router.add_post("/gui/settings/runtime", save)
    return TestClient(TestServer(app), headers={"X-GUI-Token": "test"})


def test_concurrent_qt_http_and_core_save(settings_file, monkeypatch):
    page = SedentarySettingsPage()
    page.sedentary_reminder_minutes.setValue(35)
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *args: None)
    core = Live2DApplication.__new__(Live2DApplication)
    core.runtime_settings_path = settings_file
    start = Barrier(3, timeout=10)

    async def http_write():
        async with http_client(settings_file) as client:
            start.wait()
            response = await client.post("/gui/settings/runtime", json={
                "sedentary_break_minutes": 17, "gui_access_token": GuiHttpServer.SECRET_MASK,
            })
            assert response.status == 200

    def core_write():
        start.wait()
        core._save_runtime_settings({"dnd_mode": True})

    with ThreadPoolExecutor(max_workers=2) as pool:
        http = pool.submit(asyncio.run, http_write())
        core_task = pool.submit(core_write)
        start.wait()
        page.save_state()
        http.result(timeout=15)
        core_task.result(timeout=15)

    assert json.loads(settings_file.read_text("utf-8")) == {
        "old": True, "gui_access_token": "test-token", "dnd_mode": True,
        "sedentary_reminder_minutes": 35, "sedentary_break_minutes": 17, "activity_config_revision": 2,
    }


@pytest.mark.asyncio
async def test_snapshot_save_checks_version_under_lock(settings_file):
    async with http_client(settings_file) as client:
        snapshot = (await (await client.get("/gui/settings")).json())["data"]
        assert snapshot["runtimeSettings"]["gui_access_token"] == GuiHttpServer.SECRET_MASK
        store.update_runtime_settings({"dnd_mode": True})
        response = await client.post("/gui/settings/runtime", json=snapshot["runtimeSettings"],
            headers={"X-Runtime-Settings-Version": snapshot["runtimeSettingsVersion"]})
        assert response.status == 409
        assert store.load_runtime_settings()["dnd_mode"] is True
        fresh = (await (await client.get("/gui/settings")).json())["data"]
        response = await client.post("/gui/settings/runtime", json={"gui_access_token": GuiHttpServer.SECRET_MASK},
            headers={"X-Runtime-Settings-Version": fresh["runtimeSettingsVersion"]})
        assert response.status == 200
        assert store.load_runtime_settings() == {"gui_access_token": "test-token"}


@pytest.mark.asyncio
async def test_replace_failure_propagates_at_all_three_entries(settings_file, monkeypatch):
    core = Live2DApplication.__new__(Live2DApplication)
    core.runtime_settings_path = settings_file
    core.tts_enabled = False
    app_ref = Mock()
    page = SedentarySettingsPage(main_app=app_ref)
    page.sedentary_reminder_minutes.setValue(41)
    warning = Mock()
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", warning)
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", Mock(side_effect=AssertionError))
    before = settings_file.read_bytes()
    revision = store.runtime_settings_revision()
    with monkeypatch.context() as patch:
        patch.setattr(store.os, "replace", Mock(side_effect=PermissionError("read only")))
        page.save_state()
        warning.assert_called_once()
        assert "read only" in warning.call_args.args[-1]
        with pytest.raises(PermissionError):
            core.set_tts_enabled(True)
        assert core.tts_enabled is False
        async with http_client(settings_file, app_ref) as client:
            response = await client.post("/gui/settings/runtime", json={"other": 1})
            assert response.status == 500
            assert (await response.json())["error"] == "write_failed"

    app_ref.apply_external_settings.assert_not_called()
    assert settings_file.read_bytes() == before
    assert store.runtime_settings_revision() == revision
    assert not list(settings_file.parent.glob("*.tmp"))
    store.update_runtime_settings({"recovered": True})
    assert store.load_runtime_settings()["recovered"] is True


def test_concurrent_processes_serialize_read_modify_write(settings_file):
    worker = """
import sys, time
from pathlib import Path
from modules.runtime_settings import edit_runtime_settings
def increment(current):
    count = current.get("count", 0)
    time.sleep(0.01)
    return {**current, "count": count + 1}
for _ in range(10):
    edit_runtime_settings(increment, path=Path(sys.argv[1]))
"""
    processes = [subprocess.Popen([sys.executable, "-B", "-c", worker, str(settings_file)],
                 cwd=Path(__file__).resolve().parents[1]) for _ in range(3)]
    try:
        assert [p.wait(timeout=30) for p in processes] == [0, 0, 0]
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait()
    assert store.load_runtime_settings()["count"] == 30

@pytest.mark.asyncio
async def test_http_patch_applies_only_the_saved_domain(settings_file, monkeypatch):
    from tests.test_sedentary_runtime_settings import _make_app, FakeGuiWs

    app = _make_app(settings_file.parent)
    app.runtime_settings_path = settings_file
    app.gui_ws_server = FakeGuiWs()
    app.chat_gateway_server = Mock()
    monkeypatch.setattr(app, "_apply_sedentary_settings", Mock())
    monkeypatch.setattr(app, "_sync_live2d_activity_settings", Mock())
    store.update_runtime_settings({"napcat_access_token": "fixture", "napcat_enabled": True})
    async with http_client(settings_file, app) as client:
        response = await client.post("/gui/settings/runtime", json={"sedentary_break_minutes": 6})
        assert response.status == 200
    assert app.get_activity_client_config()["sedentary_break_minutes"] == 6
    assert app.gui_ws_server.capability_emitted == [
        ("activity.config.v1", {"type": "activity_config_changed", "revision": 1})]
    app.chat_gateway_server.stop.assert_not_called()
