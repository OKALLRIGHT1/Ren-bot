"""Characterize costume commands through the same dispatcher used by GUI clients."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.application import Live2DApplication
from modules import character_manager as characters


@pytest.fixture
def scene(monkeypatch):
    events = []
    ws = object()
    app = Live2DApplication.__new__(Live2DApplication)

    async def send(target, packet):
        assert target is ws
        events.append(packet)

    manager = Mock()
    manager.data = {"active_id": "s", "characters": {"s": {"name": "Suzu", "costumes": {
        "summer": {"path": "summer.json"}, "old": "legacy.json", "empty": {},
    }}}}
    manager.get_current_costume_name.return_value = "old"
    manager.get_costume_runtime_config.side_effect = lambda *args: events.append(("config", *args)) or {"lip": 1}
    manager.set_current_costume_name.side_effect = lambda *args: events.append(("select", *args))
    monkeypatch.setattr(characters, "character_manager", manager)
    app.on_gui_change_costume = lambda path, config: events.append(("change", path, config))
    app.gui_ws_server = SimpleNamespace(send=send)
    app.qt_ui = SimpleNamespace(_on_quick_costume_clicked=lambda: events.append("open"))

    async def command(name, **fields):
        await app._on_gui_ws_message({"type": "command", "name": name, **fields}, ws)
        return events

    return command, app, manager


def status(level, text):
    return {"type": "status", "level": level, "text": text}


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "expected"), [
    ({"path": " a ", "config": {"x": 1}}, [("change", "a", {"x": 1})]),
    ({"path": "b", "config": "bad"}, [("change", "b", {})]),
    ({"path": "  "}, []),
])
async def test_direct_change_has_no_reply(scene, fields, expected):
    command, _, _ = scene
    assert await command("change_costume", **fields) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "name", "path"), [
    ({"value": " summer ", "costume": "old"}, "summer", "summer.json"),
    ({"costume": "old"}, "old", "legacy.json"),
])
async def test_named_change_order(scene, fields, name, path):
    command, _, _ = scene
    assert await command(" COSTUME_APPLY ", **fields) == [
        ("config", "s", name), ("select", "s", name), ("change", path, {"lip": 1}),
        status("info", f"Switched to {name}"), {"type": "character", "name": "Suzu", "costume": name},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "text"), [
    ({"value": " "}, "Costume name is empty"), ({}, "Costume not found"),
    ({"value": "missing"}, "Costume not found"), ({"value": "empty"}, "Costume path empty"),
])
async def test_named_change_warnings(scene, fields, text):
    assert await scene[0]("costume_apply", **fields) == [status("warn", text)]


@pytest.mark.asyncio
async def test_change_failure_preserves_selection_order(scene):
    command, app, _ = scene
    app.on_gui_change_costume = Mock(side_effect=ValueError("renderer offline"))
    assert await command("costume_apply", value="old") == [
        ("config", "s", "old"), ("select", "s", "old"),
        status("error", "Switch costume failed: renderer offline"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", [False, True])
async def test_costume_list(scene, broken):
    command, _, manager = scene
    if broken:
        manager.load.side_effect = ValueError()
    items = [] if broken else [{"name": key} for key in ("empty", "old", "summer")]
    assert await command("costume_list") == [
        {"type": "costumes", "items": items, "current": "" if broken else "old"}
    ]
    manager.load.assert_called_once_with()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["ready", "absent", "error", "no_callback"])
async def test_quick_costume(scene, mode):
    command, app, _ = scene
    expected = ["open", status("info", "???????")]
    if mode == "absent":
        app.qt_ui = None
        expected = [status("warn", "Qt GUI ??????????")]
    elif mode == "error":
        app.qt_ui._on_quick_costume_clicked = Mock(side_effect=ValueError("closed"))
        expected = [status("error", "Switch costume failed: closed")]
    elif mode == "no_callback":
        app.qt_ui = SimpleNamespace()
        expected = [status("info", "???????")]
    assert await command("quick_costume") == expected
