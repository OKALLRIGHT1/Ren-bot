"""
Live2D-Suzu 主程序入口
重构后使用Application类管理整个应用
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

# Force standard streams to use UTF-8 encoding on all platforms to prevent UnicodeEncodeError
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from modules.chroma_runtime import prepare_windows_runtime

prepare_windows_runtime()

if "--connect-qt" in sys.argv[1:]:
    os.environ["CUSTOM_MODELS_ENABLED"] = "0"

import config
from core.process_lifecycle import (
    CORE_ALREADY_RUNNING_EXIT_CODE,
    RESTART_EXIT_CODE,
    WATCHDOG_PID_ENV,
    background_python,
)
from core.single_instance import SingleInstanceLock


ROOT_DIR = os.path.dirname(os.path.abspath(__file__))

# 设置Qt插件路径（动态探测当前 Python 环境中的 PySide6）
pyside6_path = ""
try:
    import importlib.util
    spec = importlib.util.find_spec("PySide6")
    if spec and spec.origin:
        pyside6_path = os.path.dirname(spec.origin)
except Exception:
    pass

if not pyside6_path or not os.path.exists(pyside6_path):
    import site
    try:
        site_dirs = site.getsitepackages()
    except Exception:
        site_dirs = []
    for site_dir in site_dirs:
        test_path = os.path.join(site_dir, "PySide6")
        if os.path.exists(test_path):
            pyside6_path = test_path
            break

if os.path.exists(pyside6_path):
    plugins_path = os.path.join(pyside6_path, "plugins")
    if os.path.exists(plugins_path):
        os.environ["QT_PLUGIN_PATH"] = plugins_path
        # 添加PySide6到PATH
        os.environ["PATH"] = pyside6_path + os.pathsep + os.environ.get("PATH", "")

_desktop_modes = {"--init-desktop-key", "--brain-server", "--connect-qt", "--split-qt", "--qt-brain"}
if len(_desktop_modes.intersection(sys.argv[1:])) > 1:
    raise SystemExit("请只选一个桌面启动模式。")

if __name__ == "__main__" and "--init-desktop-key" in sys.argv[1:]:
    from services.gui_api.desktop_pairing import init_key

    try:
        print(f"已生成本机配对文件 {init_key()}，请勿公开文件内容。")
    except FileExistsError:
        raise SystemExit("配对文件已经存在，未覆盖。")
    raise SystemExit(0)

if __name__ == "__main__" and "--connect-qt" in sys.argv[1:]:
    from services.gui_api.desktop_pairing import endpoint

    try:
        connection = endpoint()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    config.VOICE_PTT_ENABLED = False
    from modules.gui.attached_tray import run_attached_qt

    launch_live2d = (
        "--with-live2d" in sys.argv[1:]
        or os.environ.get("SUZU_ATTACHED_LAUNCH_LIVE2D", "").strip().lower()
        in {"1", "true", "yes", "on"}
    )
    raise SystemExit(
        run_attached_qt(
            ROOT_DIR,
            *connection,
            launch_live2d=launch_live2d,
            webui_url=os.environ.get("SUZU_REMOTE_WEBUI_URL", "").strip(),
            gui_http_url=os.environ.get("SUZU_REMOTE_GUI_HTTP_URL", "").strip(),
        )
    )

# The tray has its own entry point. Keep model, database and plugin imports in the child.
if __name__ == "__main__" and "--split-qt" in sys.argv[1:]:
    from modules.gui.split_launcher import run_split_qt

    raise SystemExit(run_split_qt(ROOT_DIR))

from core.application import Live2DApplication


def acquire_core_lock(seconds: float = 25.0) -> SingleInstanceLock | None:
    deadline = time.time() + max(0.0, seconds)
    while True:
        lock = SingleInstanceLock(ROOT_DIR, "core")
        if lock.acquire():
            return lock
        if time.time() >= deadline:
            return None
        time.sleep(0.5)


def main():
    """应用主函数"""
    supervised = os.environ.pop(WATCHDOG_PID_ENV, "") == str(os.getppid())
    desktop_child = "--qt-brain" in sys.argv[1:]
    server_endpoint = None
    if "--brain-server" in sys.argv[1:]:
        from services.gui_api.desktop_pairing import endpoint

        try:
            server_endpoint = endpoint()
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        config.GUI_BACKEND = "headless"
    lock = acquire_core_lock(3.0) if desktop_child or server_endpoint else acquire_core_lock()
    if lock is None:
        print("⚠️ [核心程序] 已有 Live2D-Suzu 核心实例在运行，本次启动已退出。")
        sys.exit(CORE_ALREADY_RUNNING_EXIT_CODE)

    # 安装版首启迁移（docs/部分重构.md §13/§18）：注入了 SUZU_DATA_DIR 且
    # 用户数据目录还没有配置时，把旧 data/ 的配置带过去。必须在
    # load_custom_models / runtime_settings 读取之前执行。开发模式
    # （未注入）为 no-op，行为零变化。
    try:
        from modules.user_data_migration import maybe_migrate_for_boot

        report = maybe_migrate_for_boot(ROOT_DIR)
        if isinstance(report, dict):
            migrated = len(report.get("files") or []) + len(report.get("dirs") or [])
            errors = len(report.get("errors") or [])
            print(
                f"📦 [首启迁移] 旧数据已迁入用户数据目录：{migrated} 项"
                f"{'，失败 ' + str(errors) + ' 项' if errors else ''}",
                flush=True,
            )
    except Exception as exc:
        # 迁移失败不阻断启动：程序以全新配置起（token 重生成），
        # 旧数据留在原目录的 data/。
        print(f"⚠️ [首启迁移] 跳过（{exc}）", flush=True)

    config.load_custom_models()
    if desktop_child:
        import json
        endpoint = json.loads(sys.stdin.buffer.readline(1024))
        config.GUI_BACKEND = "headless"
    app = Live2DApplication()
    if server_endpoint:
        from integrations.desktop_server import DesktopServer

        app._desktop_server = DesktopServer(app, *server_endpoint)
    if desktop_child:
        app._desktop_endpoint = endpoint
    import __main__

    __main__.app_instance = app
    try:
        exit_code = app.run()
        # Headless control returns its exit code to the owning frontend/service,
        # except standalone --brain-server which self-respawns when unsupervised.
        if (
            exit_code == RESTART_EXIT_CODE
            and not supervised
            and (app._runtime_mode != "headless" or server_endpoint is not None)
        ):
            # Cleanup has finished and ports are freed. Release the single-instance
            # mutex right before spawning so the successor starts immediately.
            lock.release()
            executable = os.environ.get("SUZU_PYTHON") or sys.executable
            if not os.path.isfile(executable):
                executable = sys.executable
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            )
            log_file = None
            try:
                log_dir = os.path.join(ROOT_DIR, "logs")
                os.makedirs(log_dir, exist_ok=True)
                log_file = open(
                    os.path.join(log_dir, "launcher.log"), "ab"
                )
            except OSError:
                log_file = None
            try:
                subprocess.Popen(
                    [background_python(executable), os.path.join(ROOT_DIR, "boot.py"), *sys.argv[1:]],
                    cwd=ROOT_DIR,
                    stdin=subprocess.DEVNULL,
                    stdout=log_file if log_file is not None else subprocess.DEVNULL,
                    stderr=log_file if log_file is not None else subprocess.DEVNULL,
                    creationflags=flags,
                    close_fds=True,
                    start_new_session=os.name != "nt",
                )
            finally:
                if log_file is not None:
                    try:
                        log_file.close()
                    except Exception:
                        pass
            return
    finally:
        lock.release()
    if exit_code:
        raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
