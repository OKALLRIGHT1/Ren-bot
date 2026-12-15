"""Exercise the production boot and watchdog entry points with a small core fixture."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.application import Live2DApplication
from core.process_lifecycle import RESTART_EXIT_CODE, WATCHDOG_PID_ENV


def test_qt_restart_requests_gui_exit_and_preserves_external_services():
    app = Live2DApplication.__new__(Live2DApplication)
    app._runtime_mode = "qt"
    app.qt_ui = SimpleNamespace(request_quit=Mock())
    app.restart_app()
    app.qt_ui.request_quit.assert_called_once_with()
    assert app._skip_external_stop_on_cleanup
    assert app._requested_exit_code == RESTART_EXIT_CODE


def make_core_fixture(root):
    # Keep the real entry points and OS locks; substitute only the application
    # workload so these tests never start a renderer, network service or real UI.
    source = Path(__file__).resolve().parents[1]
    (root / "core").mkdir()
    (root / "modules").mkdir()
    (root / "core/__init__.py").touch()
    (root / "modules/__init__.py").touch()
    for name in (
        "main.py", "boot.py", "core/process_lifecycle.py", "core/single_instance.py",
        "modules/chroma_runtime.py",
    ):
        shutil.copyfile(source / name, root / name)
    (root / "config.py").write_text("def load_custom_models(): pass", encoding="utf-8")
    (root / "modules/user_data_migration.py").write_text(
        "def maybe_migrate_for_boot(root): pass", encoding="utf-8"
    )
    (root / "core/application.py").write_text("""
import ctypes, json, os, subprocess, sys
from pathlib import Path

class Live2DApplication:
    _runtime_mode = "qt"

    def run(self):
        # Probe an ordinary console child with no special launch flags.
        hwnd = None
        state = Path("generations.jsonl")
        if sys.platform == "win32" and (state.exists() or os.environ.get("TEST_CRASH_AFTER_RESTART")):
            child = Path(sys.executable).with_name("python.exe")
            probe = "import ctypes;print(int(bool(ctypes.windll.kernel32.GetConsoleWindow())))"
            hwnd = int(subprocess.check_output([str(child), "-c", probe], text=True))
        generation = len(state.read_text().splitlines()) if state.exists() else 0
        with state.open("a") as f:
            print(json.dumps([os.getpid(), os.getppid(), hwnd, sys.argv[1:]]), file=f)
        if generation == 0:
            return 100
        if generation == 1 and os.environ.get("TEST_CRASH_AFTER_RESTART"):
            os._exit(7)
        return 0
""", encoding="utf-8")


@pytest.mark.parametrize("supervised", [True, False])
def test_restart_process_tree_and_child_console(tmp_path, supervised):
    make_core_fixture(tmp_path)
    interpreter = Path(sys.executable)
    if os.name == "nt":
        # Exercise the pythonw launch used by existing packaged launchers.
        interpreter = interpreter.with_name("pythonw.exe")
    env = {**os.environ, "PYTHONUTF8": "1"}
    env.pop(WATCHDOG_PID_ENV, None)
    env.pop("SUZU_PYTHON", None)
    env.pop("TEST_CRASH_AFTER_RESTART", None)
    if supervised:
        env["TEST_CRASH_AFTER_RESTART"] = "1"
    entry = ["main.py"] if supervised else ["boot.py", "--fixture-argument"]
    log = tmp_path / "output.log"
    with log.open("wb") as output:
        parent = subprocess.Popen([str(interpreter), *entry], cwd=tmp_path, env=env,
                                  stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            assert parent.wait(timeout=40) == 0, log.read_text("utf-8", errors="replace")
        finally:
            if parent.poll() is None:
                parent.kill()
                parent.wait()

    count = 3 if supervised else 2
    path = tmp_path / "generations.jsonl"
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        lines = path.read_text().splitlines() if path.exists() else []
        if len(lines) >= count:
            break
        time.sleep(0.05)
    assert len(lines) == count
    rows = [json.loads(line) for line in lines]
    assert len({row[0] for row in rows}) == count
    if supervised:
        assert all(row[1] == parent.pid for row in rows)
    else:
        assert rows[1][1] == rows[0][0]
        assert rows[1][3] == ["--fixture-argument"]
    if os.name == "nt":
        restarted = rows if supervised else rows[1:]
        assert all(row[2] == 0 for row in restarted)


def test_headless_restart_remains_owned_by_external_controller(tmp_path, monkeypatch):
    import boot

    lock = Mock()
    monkeypatch.setattr(boot, "acquire_core_lock", lambda: lock)
    monkeypatch.delenv(WATCHDOG_PID_ENV, raising=False)
    monkeypatch.setattr(boot, "ROOT_DIR", str(tmp_path))
    monkeypatch.setattr(boot.config, "load_custom_models", lambda: None)
    monkeypatch.setattr("modules.user_data_migration.maybe_migrate_for_boot", lambda root: None)
    application = SimpleNamespace(_runtime_mode="headless", run=lambda: RESTART_EXIT_CODE)
    monkeypatch.setattr(boot, "Live2DApplication", lambda: application)
    monkeypatch.setattr(sys.modules["__main__"], "app_instance", None, raising=False)
    spawn = Mock(side_effect=AssertionError("unexpected competing core"))
    monkeypatch.setattr(boot.subprocess, "Popen", spawn)
    with pytest.raises(SystemExit) as stopped:
        boot.main()
    assert stopped.value.code == RESTART_EXIT_CODE
    spawn.assert_not_called()
    lock.release.assert_called_once_with()
