from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import setup_env
from core.process_lifecycle import background_python

CONDA_ENV = setup_env.CONDA_ENV
LAUNCH_CONFIG_NAME = "launch_mode.json"
VALID_LAUNCH_MODES = ("local", "split_local", "brain", "client")

DEFAULT_LAUNCH_CONFIG: dict[str, Any] = {
    "mode": "local",
    "ssh_target": "",
    "desktop_port": 18098,
    "brain_port": 18098,
    "webui_port": 18097,
    "brain_webui_port": 8097,
    "gui_ws_port": 18096,
    "brain_gui_ws_port": 18096,
    "key_file": "data/desktop.key",
    "launch_live2d": True,
}


def _resolve_root() -> Path:
    candidates: list[Path] = []
    env_root = os.environ.get("LIVE2D_SUZU_ROOT")
    if env_root:
        candidates.append(Path(env_root))
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent)
    candidates.append(Path.cwd())
    candidates.append(Path(__file__).resolve().parent)
    for candidate in candidates:
        try:
            root = candidate.resolve()
        except Exception:
            root = candidate
        if (root / "main.py").exists() and (root / "boot.py").exists():
            return root
        parent = root.parent
        if (parent / "main.py").exists() and (parent / "boot.py").exists():
            return parent
    return Path.cwd().resolve()


ROOT = _resolve_root()
APP_ENTRY = ROOT / "boot.py"
LOG_PATH = ROOT / "logs" / "launcher.log"


def _read_dotenv_values(root: Path | None = None) -> dict[str, str]:
    base = root or ROOT
    env_file = base / ".env"
    values: dict[str, str] = {}
    if not env_file.is_file():
        return values
    try:
        for raw in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                values[key] = val
    except OSError:
        pass
    return values


def _normalize_mode(value: Any, *, default: str = "local") -> str:
    raw = str(value or "").strip().lower().replace("-", "_")
    aliases = {
        "local": "local",
        "all_in_one": "local",
        "single": "local",
        "default": "local",
        "split": "split_local",
        "split_local": "split_local",
        "split_qt": "split_local",
        "brain": "brain",
        "brain_server": "brain",
        "server": "brain",
        "client": "client",
        "remote_client": "client",
        "connect_qt": "client",
    }
    return aliases.get(raw, default)


def load_launch_config(root: Path | None = None) -> dict[str, Any]:
    base = root or ROOT
    cfg = dict(DEFAULT_LAUNCH_CONFIG)
    cfg_path = base / LAUNCH_CONFIG_NAME
    if cfg_path.is_file():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    dotenv = _read_dotenv_values(base)

    def _env_or_dot(name: str) -> str:
        return (os.environ.get(name) or dotenv.get(name) or "").strip()

    if _env_or_dot("SUZU_LAUNCH_MODE"):
        cfg["mode"] = _normalize_mode(_env_or_dot("SUZU_LAUNCH_MODE"), default=cfg["mode"])
    else:
        cfg["mode"] = _normalize_mode(cfg.get("mode"), default="local")

    if _env_or_dot("SUZU_REMOTE_SSH_TARGET"):
        cfg["ssh_target"] = _env_or_dot("SUZU_REMOTE_SSH_TARGET")
    if _env_or_dot("SUZU_DESKTOP_KEY_FILE"):
        cfg["key_file"] = _env_or_dot("SUZU_DESKTOP_KEY_FILE")
    for env_key, cfg_key in (
        ("SUZU_DESKTOP_PORT", "desktop_port"),
        ("SUZU_REMOTE_BRAIN_PORT", "brain_port"),
        ("SUZU_REMOTE_WEBUI_PORT", "webui_port"),
        ("SUZU_REMOTE_BRAIN_WEBUI_PORT", "brain_webui_port"),
        ("SUZU_REMOTE_GUI_WS_PORT", "gui_ws_port"),
        ("SUZU_REMOTE_BRAIN_GUI_WS_PORT", "brain_gui_ws_port"),
    ):
        raw_port = _env_or_dot(env_key)
        if raw_port.isdigit():
            cfg[cfg_key] = int(raw_port)
    raw_l2d = _env_or_dot("SUZU_ATTACHED_LAUNCH_LIVE2D")
    if raw_l2d:
        cfg["launch_live2d"] = raw_l2d.lower() in {"1", "true", "yes", "on"}
    return cfg


def save_launch_config(cfg: dict[str, Any], root: Path | None = None) -> Path:
    base = root or ROOT
    merged = dict(DEFAULT_LAUNCH_CONFIG)
    merged.update(cfg or {})
    merged["mode"] = _normalize_mode(merged.get("mode"), default="local")
    path = base / LAUNCH_CONFIG_NAME
    path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def resolve_launch_mode(
    argv: list[str] | None = None,
    *,
    executable: str | None = None,
    root: Path | None = None,
) -> tuple[str, bool]:
    """Return (mode, open_wizard) based on CLI flags, exe filename, env, and launch_mode.json."""
    args = list(sys.argv[1:] if argv is None else argv)
    open_wizard = any(flag in args for flag in ("--configure", "--setup", "--mode-wizard"))

    for idx, tok in enumerate(args):
        if tok == "--mode" and idx + 1 < len(args):
            return _normalize_mode(args[idx + 1]), open_wizard
        if tok.startswith("--mode="):
            return _normalize_mode(tok.split("=", 1)[1]), open_wizard
    if "--brain" in args or "--brain-server" in args:
        return "brain", open_wizard
    if "--client" in args or "--connect-qt" in args:
        return "client", open_wizard
    if "--split" in args or "--split-qt" in args:
        return "split_local", open_wizard
    if "--local" in args:
        return "local", open_wizard

    exe_name = Path(executable or sys.executable).stem.lower()
    if getattr(sys, "frozen", False) or executable is not None:
        if "setup" in exe_name or "config" in exe_name:
            return load_launch_config(root)["mode"], True
        if "brain" in exe_name:
            return "brain", open_wizard
        if "client" in exe_name:
            return "client", open_wizard

    cfg = load_launch_config(root)
    return cfg["mode"], open_wizard


def _supervisor_script(root: Path | None = None) -> Path | None:
    base = root or ROOT
    for rel in (
        Path("deploy") / "split" / "client_supervisor.py",
        Path("deploy") / "m720q" / "client_supervisor.py",
    ):
        cand = base / rel
        if cand.is_file():
            return cand
    return None


def _build_mode_args(mode: str, cfg: dict[str, Any], root: Path | None = None) -> tuple[list[str], dict[str, str]]:
    """Build boot/supervisor script arguments and extra environment variables for the launch mode."""
    base = root or ROOT
    entry = base / "boot.py"
    extra_env: dict[str, str] = {}

    if mode == "split_local":
        extra_env["GUI_BACKEND"] = "qt"
        extra_env["SUZU_AUTOSTART_LIVE2D"] = "1"
        return [str(entry), "--split-qt"], extra_env

    if mode == "brain":
        extra_env["GUI_BACKEND"] = "headless"
        extra_env["SUZU_AUTOSTART_LIVE2D"] = "0"
        if cfg.get("desktop_port"):
            extra_env.setdefault("SUZU_DESKTOP_PORT", str(int(cfg["desktop_port"])))
        if cfg.get("key_file"):
            extra_env.setdefault("SUZU_DESKTOP_KEY_FILE", str(cfg["key_file"]))
        return [str(entry), "--brain-server"], extra_env

    if mode == "client":
        desktop_port = int(cfg.get("desktop_port") or 18098)
        brain_port = int(cfg.get("brain_port") or 18098)
        webui_port = int(cfg.get("webui_port") or 18097)
        brain_webui_port = int(cfg.get("brain_webui_port") or 8097)
        gui_ws_port = int(cfg.get("gui_ws_port") or 18096)
        brain_gui_ws_port = int(cfg.get("brain_gui_ws_port") or 18096)
        ssh_target = str(cfg.get("ssh_target") or "").strip()
        launch_l2d = bool(cfg.get("launch_live2d", True))

        extra_env["GUI_BACKEND"] = "qt"
        extra_env["SUZU_DESKTOP_PORT"] = str(desktop_port)
        if cfg.get("key_file"):
            extra_env["SUZU_DESKTOP_KEY_FILE"] = str(cfg["key_file"])
        extra_env["SUZU_REMOTE_WEBUI_URL"] = f"http://127.0.0.1:{webui_port}/webui/"
        extra_env["SUZU_REMOTE_GUI_HTTP_URL"] = f"http://127.0.0.1:{webui_port}"
        extra_env["SUZU_ATTACHED_LAUNCH_LIVE2D"] = "1" if launch_l2d else "0"

        supervisor = _supervisor_script(base)
        if ssh_target and supervisor is not None:
            args = [
                "-B",
                str(supervisor),
                "--target",
                ssh_target,
                "--forward",
                str(desktop_port),
                str(brain_port),
                "--forward",
                str(webui_port),
                str(brain_webui_port),
                "--forward",
                str(gui_ws_port),
                str(brain_gui_ws_port),
            ]
            if launch_l2d:
                args.append("--with-live2d")
            return args, extra_env

        args = [str(entry), "--connect-qt"]
        if launch_l2d:
            args.append("--with-live2d")
        return args, extra_env

    # Default: local all-in-one
    extra_env["GUI_BACKEND"] = "qt"
    extra_env["SUZU_AUTOSTART_LIVE2D"] = "1"
    return [str(entry)], extra_env


def _prune_launcher_log() -> None:
    try:
        if not LOG_PATH.exists() or LOG_PATH.stat().st_size <= 2 * 1024 * 1024:
            return
        with LOG_PATH.open("rb") as fh:
            fh.seek(-(1024 * 1024), os.SEEK_END)
            tail = fh.read()
        LOG_PATH.write_bytes(tail)
    except OSError:
        return


def _log(message: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {message}\n"
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        _prune_launcher_log()
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass
    try:
        debug_log = Path(os.environ.get("TEMP", ".")) / "suzu_launcher_debug.log"
        with debug_log.open("a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def _startupinfo():
    if os.name != "nt":
        return None
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = 0
    return info


def _creationflags() -> int:
    if os.name != "nt":
        return 0
    return subprocess.CREATE_NO_WINDOW


def _frozen_bundle_dir() -> str:
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return ""
    return str(getattr(sys, "_MEIPASS", "") or "")


def _set_dll_directory(path: str | None) -> None:
    import ctypes

    if not ctypes.windll.kernel32.SetDllDirectoryW(path):
        raise ctypes.WinError()


@contextmanager
def _external_process_dll_search():
    """Prevent external children from loading DLLs out of PyInstaller's _MEI dir."""
    bundle_dir = _frozen_bundle_dir()
    if not bundle_dir:
        yield
        return
    try:
        _set_dll_directory(None)
    except OSError as exc:
        _log(f"could not clear frozen DLL directory: {exc}")
        yield
        return
    try:
        yield
    finally:
        try:
            _set_dll_directory(bundle_dir)
        except OSError as exc:
            _log(f"could not restore frozen DLL directory: {exc}")


def _candidate_commands(script_args: list[str] | None = None) -> list[list[str]]:
    commands: list[list[str]] = []
    seen: set[str] = set()
    tail = list(script_args) if script_args is not None else [str(APP_ENTRY)]

    def add(cmd: list[str]) -> None:
        key = os.path.normcase(" ".join(cmd))
        if key in seen:
            return
        seen.add(key)
        commands.append(cmd)

    def add_python(python_exe: str) -> None:
        exe = Path(python_exe)
        add([background_python(str(exe)), *tail])
        if os.name == "nt":
            pythonw = exe.with_name("pythonw.exe")
            if pythonw.is_file():
                add([str(pythonw), *tail])

    ready = setup_env.ready_python(ROOT)
    if ready:
        add_python(ready)

    # 优先检测自带便携运行时 (runtime / python_env / python)
    for sub in ("runtime", "python_env", "python"):
        p = ROOT / sub
        for cand in (
            p / "pythonw.exe",
            p / "python.exe",
            p / "Scripts" / "pythonw.exe",
            p / "Scripts" / "python.exe",
        ):
            if cand.is_file():
                add_python(str(cand))

    local_venv = setup_env.venv_python(ROOT)
    if local_venv.exists():
        add_python(str(local_venv))

    conda_python = setup_env.conda_env_python(CONDA_ENV)
    if conda_python:
        add_python(conda_python)
    else:
        conda_exe = shutil.which("conda")
        if conda_exe:
            add([conda_exe, "run", "-n", CONDA_ENV, "python", *tail])

    py_exe = shutil.which("python") or shutil.which("pythonw")
    if py_exe:
        add_python(py_exe)

    return commands


def _show_error(message: str) -> None:
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, "Ren-bot", 0x10)
            return
        except Exception:
            pass


def _start_process(mode: str = "local", cfg: dict[str, Any] | None = None) -> tuple[subprocess.Popen | None, str]:
    launch_cfg = cfg if cfg is not None else load_launch_config(ROOT)
    script_args, mode_env = _build_mode_args(mode, launch_cfg, ROOT)
    env = os.environ.copy()
    env.setdefault("PYTHONUNBUFFERED", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.update(mode_env)

    for sub in ("runtime", "python_env", "python"):
        p = ROOT / sub
        if p.is_dir():
            lib_bin = p / "Library" / "bin"
            scripts = p / "Scripts"
            extra = [str(p)]
            if lib_bin.is_dir():
                extra.append(str(lib_bin))
            if scripts.is_dir():
                extra.append(str(scripts))
            env["PATH"] = os.pathsep.join(extra) + os.pathsep + env.get("PATH", "")
            pyside_plugins = p / "Lib" / "site-packages" / "PySide6" / "plugins"
            if pyside_plugins.is_dir():
                env.setdefault("QT_PLUGIN_PATH", str(pyside_plugins))
            break

    last_error = ""
    candidates = _candidate_commands() if mode == "local" else _candidate_commands(script_args)
    for cmd in candidates:
        try:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            log_fp = LOG_PATH.open("ab")
            _log(f"try start ({mode}): {cmd!r} cwd={ROOT}")
            with _external_process_dll_search():
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(ROOT),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log_fp,
                    stderr=subprocess.STDOUT,
                    startupinfo=_startupinfo(),
                    creationflags=_creationflags(),
                    close_fds=True,
                )
            _log(f"started pid={proc.pid}")
            return proc, ""
        except Exception as exc:
            last_error = f"{cmd!r}: {exc}"
            _log(f"start failed: {last_error}")
    return None, last_error or "未找到可用 Python/Conda。"


def _monitor_startup(proc: subprocess.Popen) -> None:
    started_at = time.time()
    while time.time() - started_at < 3.0:
        code = proc.poll()
        if code is not None and code != 0:
            _show_error(
                f"启动失败，退出码：{code}\n\n"
                f"可双击「安装环境.bat」修复依赖。\n"
                f"启动日志：{LOG_PATH}\n"
                f"安装日志：{setup_env.log_path(ROOT)}"
            )
            return
        time.sleep(0.2)


def _is_backend_ready(root: Path | None = None, *, extra_urls: list[str] | None = None) -> bool:
    base_root = root or ROOT
    urls = list(extra_urls or [])
    settings_path = base_root / "data" / "runtime_settings.json"
    if settings_path.is_file():
        try:
            data = json.loads(settings_path.read_text(encoding="utf-8"))
            host = str(data.get("gui_http_host") or "127.0.0.1")
            if host in {"0.0.0.0", "::", ""}:
                host = "127.0.0.1"
            port = data.get("gui_http_port")
            prefix = str(data.get("gui_http_prefix") or "/gui").rstrip("/")
            if port:
                urls.append(f"http://{host}:{port}{prefix}/health")
        except Exception:
            pass
    urls.append("http://127.0.0.1:8097/gui/health")

    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for url in urls:
        try:
            with opener.open(url, timeout=0.3) as resp:
                if 200 <= int(resp.status) < 300:
                    return True
        except Exception:
            pass
    return False


def _run_mode_wizard(initial_cfg: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """Visual Tkinter mode picker so users can switch between single-PC and split deployment."""
    try:
        import tkinter as tk
        from tkinter import filedialog, ttk
    except Exception:
        return None

    result: dict[str, Any] = {"action": "cancel", "cfg": dict(initial_cfg)}
    win = tk.Tk()
    win.title("Live2D-Suzu v2.0 — 启动模式设置")
    win.resizable(False, False)
    w, h = 500, 440
    try:
        x = max(0, (win.winfo_screenwidth() - w) // 2)
        y = max(0, (win.winfo_screenheight() - h) // 2)
        win.geometry(f"{w}x{h}+{x}+{y}")
    except Exception:
        win.geometry(f"{w}x{h}")

    icon = ROOT / "assets" / "icon.ico"
    if icon.is_file():
        try:
            win.iconbitmap(str(icon))
        except Exception:
            pass

    frame = ttk.Frame(win, padding=16)
    frame.pack(fill="both", expand=True)

    ttk.Label(frame, text="选择运行模式（随时可带 --configure 重新打开）", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w")

    mode_var = tk.StringVar(value=str(initial_cfg.get("mode") or "local"))
    modes = (
        ("local", "单机一体模式（推荐大多数人：大脑 + 客户端 + Live2D 同机）"),
        ("split_local", "单机双进程模式（同台电脑上 Qt 与大脑分离进程，更流畅）"),
        ("brain", "独立大脑服务器（后台无头运行，适合 24×7 小主机 / NAS）"),
        ("client", "独立远程客户端（连接远程大脑 + 自动 SSH 隧道 + Live2D）"),
    )
    for key, label in modes:
        ttk.Radiobutton(frame, text=label, value=key, variable=mode_var).pack(anchor="w", pady=2)

    remote_box = ttk.LabelFrame(frame, text="跨机分离参数（仅 brain / client 模式使用）", padding=10)
    remote_box.pack(fill="x", pady=(10, 8))

    ssh_var = tk.StringVar(value=str(initial_cfg.get("ssh_target") or ""))
    key_var = tk.StringVar(value=str(initial_cfg.get("key_file") or "data/desktop.key"))
    port_var = tk.StringVar(value=str(initial_cfg.get("desktop_port") or 18098))
    webui_var = tk.StringVar(value=str(initial_cfg.get("webui_port") or 18097))
    l2d_var = tk.BooleanVar(value=bool(initial_cfg.get("launch_live2d", True)))

    def _row(parent, label_text, var, browse=False):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label_text, width=16).pack(side="left")
        ttk.Entry(row, textvariable=var).pack(side="left", fill="x", expand=True)
        if browse:
            def _pick():
                picked = filedialog.askopenfilename(title="选择配对密钥 desktop.key")
                if picked:
                    var.set(picked)
            ttk.Button(row, text="浏览…", width=7, command=_pick).pack(side="left", padx=(6, 0))

    _row(remote_box, "SSH 主机别名：", ssh_var)
    _row(remote_box, "配对密钥路径：", key_var, browse=True)
    _row(remote_box, "桌面通道端口：", port_var)
    _row(remote_box, "远程 WebUI 端口：", webui_var)
    ttk.Checkbutton(remote_box, text="客户端启动时自动拉起本机 Live2D 桌宠", variable=l2d_var).pack(anchor="w", pady=(4, 0))

    def _collect() -> dict[str, Any]:
        updated = dict(initial_cfg)
        updated["mode"] = _normalize_mode(mode_var.get())
        updated["ssh_target"] = ssh_var.get().strip()
        updated["key_file"] = key_var.get().strip() or "data/desktop.key"
        if port_var.get().strip().isdigit():
            updated["desktop_port"] = int(port_var.get().strip())
        if webui_var.get().strip().isdigit():
            updated["webui_port"] = int(webui_var.get().strip())
        updated["launch_live2d"] = bool(l2d_var.get())
        return updated

    btns = ttk.Frame(frame)
    btns.pack(fill="x", pady=(10, 0))

    def _on_save_launch():
        result["cfg"] = _collect()
        save_launch_config(result["cfg"], ROOT)
        result["action"] = "launch"
        win.destroy()

    def _on_save_only():
        result["cfg"] = _collect()
        save_launch_config(result["cfg"], ROOT)
        result["action"] = "save"
        win.destroy()

    ttk.Button(btns, text="保存并立即启动", command=_on_save_launch).pack(side="right", padx=(6, 0))
    ttk.Button(btns, text="仅保存配置", command=_on_save_only).pack(side="right", padx=(6, 0))
    ttk.Button(btns, text="取消", command=win.destroy).pack(side="right")

    win.mainloop()
    if result["action"] == "cancel":
        return None
    return result["action"], result["cfg"]


def _run_splash(proc: subprocess.Popen, *, mode: str = "local", cfg: dict[str, Any] | None = None) -> None:
    _log("entering _run_splash")
    try:
        import tkinter as tk
        from tkinter import ttk
        _log("tkinter and ttk imported successfully")
    except Exception as exc:
        _log(f"tkinter import failed: {exc}")
        _monitor_startup(proc)
        return

    try:
        root = tk.Tk()
        _log("tk.Tk() instance created successfully")
    except Exception as exc:
        _log(f"tk.Tk() init failed: {exc}")
        _monitor_startup(proc)
        return

    mode_titles = {
        "local": "Live2D-Suzu",
        "split_local": "Live2D-Suzu（双进程）",
        "brain": "Live2D-Suzu 独立大脑",
        "client": "Live2D-Suzu 远程客户端",
    }
    app_title = mode_titles.get(mode, "Live2D-Suzu")
    extra_urls: list[str] = []
    if mode == "client":
        webui_port = int((cfg or {}).get("webui_port") or 18097)
        extra_urls.append(f"http://127.0.0.1:{webui_port}/gui/health")
    root.title(app_title)
    root.resizable(False, False)
    width, height = 380, 130
    try:
        ws = root.winfo_screenwidth()
        hs = root.winfo_screenheight()
        x = max(0, (ws - width) // 2)
        y = max(0, (hs - height) // 2)
        root.geometry(f"{width}x{height}+{x}+{y}")
    except Exception:
        root.geometry(f"{width}x{height}")

    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    try:
        root.lift()
        root.focus_force()
    except Exception:
        pass

    icon = ROOT / "assets" / "icon.ico"
    if icon.is_file():
        try:
            root.iconbitmap(str(icon))
        except Exception:
            pass

    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    label = ttk.Label(frame, text=f"正在启动 {app_title}…")
    label.pack(anchor="w")
    hint = ttk.Label(frame, text="首次启动或环境加载较慢时，请稍候。")
    hint.pack(anchor="w", pady=(6, 8))
    bar = ttk.Progressbar(frame, mode="indeterminate", length=340)
    bar.pack(fill="x")
    bar.start(12)

    started_at = time.time()

    def tick():
        code = proc.poll()
        elapsed = time.time() - started_at
        if code is not None and code != 0:
            _log(f"child process exited with code {code}")
            root.destroy()
            _show_error(
                f"{app_title} 启动失败，退出码：{code}\n\n"
                f"可双击「安装环境.bat」修复依赖。\n"
                f"启动日志：{LOG_PATH}\n"
                f"安装日志：{setup_env.log_path(ROOT)}"
            )
            return
        # 后端健康检查就绪且展示满至少 1.0 秒，平滑过渡并立即关闭
        ready_now = (
            _is_backend_ready(extra_urls=extra_urls)
            if extra_urls
            else _is_backend_ready()
        )
        if elapsed >= 1.0 and ready_now:
            _log(f"backend ready after {elapsed:.2f}s, closing splash")
            root.destroy()
            return
        if mode == "client" and elapsed >= 5.0:
            _log(f"client splash handoff after {elapsed:.2f}s")
            root.destroy()
            return
        if elapsed >= 8.0:
            label.configure(text="启动指令已发出，主窗口仍在加载中。")
            hint.configure(text="如果没有出现窗口，请查看 logs\\launcher.log。")
        if elapsed >= 25.0:
            _log(f"splash timeout after {elapsed:.2f}s, closing splash")
            root.destroy()
            return
        root.after(200, tick)

    root.after(200, tick)
    root.mainloop()


def _unpack_bundled_runtime() -> bool:
    zip_path = ROOT / "runtime.zip"
    if not zip_path.is_file():
        return False
    _log("found runtime.zip, unpacking...")
    try:
        code = subprocess.call(
            ["tar", "-xf", str(zip_path), "-C", str(ROOT)],
            cwd=str(ROOT),
            startupinfo=_startupinfo(),
            creationflags=_creationflags(),
        )
        if code == 0:
            try:
                zip_path.unlink()
            except Exception:
                pass
            _log("unpacked runtime.zip via tar successfully")
            return True
    except Exception as exc:
        _log(f"tar unpack failed: {exc}, fallback to zipfile")
    try:
        import zipfile
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(ROOT)
        try:
            zip_path.unlink()
        except Exception:
            pass
        _log("unpacked runtime.zip via zipfile successfully")
        return True
    except Exception as exc:
        _log(f"zipfile unpack failed: {exc}")
        return False


def _ensure_runtime() -> bool:
    _unpack_bundled_runtime()
    for sub in ("runtime", "python_env", "python"):
        p = ROOT / sub
        for cand in (
            p / "pythonw.exe",
            p / "python.exe",
            p / "Scripts" / "pythonw.exe",
            p / "Scripts" / "python.exe",
        ):
            if cand.is_file():
                setup_env.maybe_copy_env_file(ROOT)
                return True

    if setup_env.is_environment_ready(ROOT):
        setup_env.maybe_copy_env_file(ROOT)
        return True
    _log("runtime not ready, installing environment")
    setup_script = ROOT / "setup_env.py"
    if getattr(sys, "frozen", False) and setup_script.exists():
        host = setup_env.find_host_python()
        if host:
            _log(f"frozen launcher running {setup_script} with {host}")
            flags = 0
            if os.name == "nt":
                flags = int(getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
            code = subprocess.call(
                [host, str(setup_script), "--ensure", "--console"],
                cwd=str(ROOT),
                creationflags=flags,
            )
            return code == 0 and setup_env.is_environment_ready(ROOT)
    return setup_env.ensure_environment(ROOT)


def _is_mutex_held(role: str) -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes
        import hashlib
        normalized_root = str(ROOT.resolve()).lower()
        digest = hashlib.sha1(normalized_root.encode("utf-8")).hexdigest()
        lock_name = f"Local\\Live2D_Suzu_{role}_{digest}"
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel32.CloseHandle.restype = ctypes.c_bool
        kernel32.GetLastError.argtypes = ()
        kernel32.GetLastError.restype = ctypes.c_ulong

        handle = kernel32.CreateMutexW(None, False, lock_name)
        if not handle:
            return False
        last_err = kernel32.GetLastError()
        kernel32.CloseHandle(handle)
        return last_err == 183
    except Exception as exc:
        _log(f"mutex check error: {exc}")
        return False


def _is_core_already_running() -> bool:
    return _is_mutex_held("core")


def main() -> int:
    os.chdir(ROOT)
    _log(f"launcher main() started. frozen={getattr(sys, 'frozen', False)} exe={sys.executable}")
    if not APP_ENTRY.exists():
        msg = f"找不到 boot.py。\n\n当前识别的项目目录：{ROOT}"
        _log(msg)
        _show_error(msg)
        return 1

    mode, open_wizard = resolve_launch_mode(root=ROOT)
    cfg = load_launch_config(ROOT)
    cfg["mode"] = mode

    if open_wizard:
        outcome = _run_mode_wizard(cfg)
        if outcome is None:
            return 0
        action, cfg = outcome
        mode = cfg["mode"]
        if action != "launch":
            return 0

    already_running = (
        _is_mutex_held("split_qt") if mode == "client" else _is_core_already_running()
    )
    if already_running:
        _log(f"an instance ({mode}) of Live2D-Suzu is already running, exiting duplicate launcher")
        _show_error("Live2D-Suzu 已经在运行中。\n\n如需重新启动，请先在任务栏右下角托盘区点击「重启」或「退出」。")
        return 0

    if not _ensure_runtime():
        msg = (
            "运行环境未就绪，无法启动。\n\n"
            "请先安装 Python 3.10+ 并安装依赖（单机：pip install -r requirements.txt；"
            "大脑：requirements-brain.txt；客户端：requirements-client.txt）。\n\n"
            f"安装日志：{setup_env.log_path(ROOT)}"
        )
        _log(msg)
        _show_error(msg)
        return 1

    if mode == "local":
        proc, error = _start_process()
    else:
        proc, error = _start_process(mode=mode, cfg=cfg)
    if proc is None:
        _show_error(
            f"无法启动 Ren-bot ({mode})。\n\n{error}\n\n"
            f"启动日志：{LOG_PATH}\n"
            f"安装日志：{setup_env.log_path(ROOT)}"
        )
        return 1

    if "--headless" in sys.argv or mode == "brain":
        _monitor_startup(proc)
    else:
        _run_splash(proc, mode=mode, cfg=cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
