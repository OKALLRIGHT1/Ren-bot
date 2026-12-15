from __future__ import annotations

import launcher
import setup_env


def test_external_process_restores_frozen_dll_search_path(monkeypatch):
    calls = []
    monkeypatch.setattr(launcher, "_frozen_bundle_dir", lambda: r"C:\Temp\_MEI123")
    monkeypatch.setattr(launcher, "_set_dll_directory", calls.append)

    with launcher._external_process_dll_search():
        assert calls == [None]

    assert calls == [None, r"C:\Temp\_MEI123"]


def test_launcher_skips_start_when_setup_fails(monkeypatch):
    started = []
    monkeypatch.setattr(launcher, "_is_core_already_running", lambda: False)
    monkeypatch.setattr(launcher, "_ensure_runtime", lambda: False)
    monkeypatch.setattr(launcher, "_show_error", lambda msg: None)
    monkeypatch.setattr(launcher, "_start_process", lambda: started.append("start") or (None, "x"))
    assert launcher.main() == 1
    assert started == []


def test_ensure_runtime_skips_install_when_ready(monkeypatch):
    monkeypatch.setattr(setup_env, "is_environment_ready", lambda root=None, probe=False: True)
    copied = []
    monkeypatch.setattr(setup_env, "maybe_copy_env_file", lambda root=None: copied.append(True) or False)

    def boom(**kwargs):
        raise AssertionError("should not install")

    monkeypatch.setattr(setup_env, "ensure_environment", boom)
    assert launcher._ensure_runtime() is True
    assert copied == [True]


def test_ensure_runtime_installs_when_missing(monkeypatch):
    monkeypatch.setattr(setup_env, "is_environment_ready", lambda root=None, probe=False: False)
    monkeypatch.setattr(setup_env, "ensure_environment", lambda root=None, **kwargs: True)
    assert launcher._ensure_runtime() is True


def test_candidate_commands_prefer_ready_python(monkeypatch, tmp_path):
    ready = tmp_path / "ready-python.exe"
    ready.write_text("", encoding="utf-8")
    monkeypatch.setattr(setup_env, "ready_python", lambda root=None: str(ready))
    monkeypatch.setattr(setup_env, "venv_python", lambda root=None: tmp_path / "missing.exe")
    monkeypatch.setattr(launcher.shutil, "which", lambda name: None)
    commands = launcher._candidate_commands()
    assert commands[0][0] == str(ready)
    assert commands[0][1] == str(launcher.APP_ENTRY)

def test_is_backend_ready_uses_runtime_settings(monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    settings_file = data_dir / "runtime_settings.json"
    settings_file.write_text('{"gui_http_port": 12345, "gui_http_prefix": "/custom"}', encoding="utf-8")

    polled_urls = []

    class FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    class FakeOpener:
        def open(self, url, timeout=0.3):
            polled_urls.append(url)
            if "12345" in url:
                return FakeResp()
            raise Exception("not ready")

    import urllib.request

    monkeypatch.setattr(urllib.request, "build_opener", lambda *args: FakeOpener())
    assert launcher._is_backend_ready(tmp_path) is True
    assert "http://127.0.0.1:12345/custom/health" in polled_urls


def test_resolve_launch_mode_by_exe_cli_and_config(tmp_path, monkeypatch):
    monkeypatch.delenv("SUZU_LAUNCH_MODE", raising=False)
    assert launcher.resolve_launch_mode([], executable="Live2D-Suzu.exe", root=tmp_path) == ("local", False)
    assert launcher.resolve_launch_mode([], executable="Live2D-Suzu-Brain.exe", root=tmp_path) == ("brain", False)
    assert launcher.resolve_launch_mode([], executable="Live2D-Suzu-Client.exe", root=tmp_path) == ("client", False)
    assert launcher.resolve_launch_mode([], executable="Live2D-Suzu-Setup.exe", root=tmp_path) == ("local", True)
    assert launcher.resolve_launch_mode(["--mode", "split"], executable="Live2D-Suzu.exe", root=tmp_path) == ("split_local", False)
    assert launcher.resolve_launch_mode(["--brain", "--configure"], executable="Live2D-Suzu.exe", root=tmp_path) == ("brain", True)

    launcher.save_launch_config({"mode": "client", "ssh_target": "my-host"}, root=tmp_path)
    assert launcher.resolve_launch_mode([], executable="Live2D-Suzu.exe", root=tmp_path) == ("client", False)


def test_build_mode_args_for_all_modes(tmp_path):
    (tmp_path / "boot.py").write_text("", encoding="utf-8")
    sup = tmp_path / "deploy" / "split" / "client_supervisor.py"
    sup.parent.mkdir(parents=True)
    sup.write_text("", encoding="utf-8")

    args_local, env_local = launcher._build_mode_args("local", dict(launcher.DEFAULT_LAUNCH_CONFIG), tmp_path)
    assert args_local == [str(tmp_path / "boot.py")]
    assert env_local["GUI_BACKEND"] == "qt"

    args_split, _ = launcher._build_mode_args("split_local", dict(launcher.DEFAULT_LAUNCH_CONFIG), tmp_path)
    assert args_split == [str(tmp_path / "boot.py"), "--split-qt"]

    args_brain, env_brain = launcher._build_mode_args("brain", dict(launcher.DEFAULT_LAUNCH_CONFIG), tmp_path)
    assert args_brain == [str(tmp_path / "boot.py"), "--brain-server"]
    assert env_brain["GUI_BACKEND"] == "headless"

    cfg_client = dict(launcher.DEFAULT_LAUNCH_CONFIG, mode="client", ssh_target="my-mini-pc", launch_live2d=True)
    args_client, env_client = launcher._build_mode_args("client", cfg_client, tmp_path)
    assert str(sup) in args_client
    assert "--target" in args_client and "my-mini-pc" in args_client
    assert "--with-live2d" in args_client
    assert env_client["SUZU_REMOTE_WEBUI_URL"].startswith("http://127.0.0.1:")

    cfg_direct = dict(launcher.DEFAULT_LAUNCH_CONFIG, mode="client", ssh_target="", launch_live2d=False)
    args_direct, _ = launcher._build_mode_args("client", cfg_direct, tmp_path)
    assert args_direct == [str(tmp_path / "boot.py"), "--connect-qt"]


