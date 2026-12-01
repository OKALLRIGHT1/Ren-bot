# main.py (守护进程版)
import sys

# Force standard streams to use UTF-8 encoding on Windows to prevent UnicodeEncodeError with emojis
if sys.platform.startswith('win'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass

import subprocess
import time
import os
from core.single_instance import SingleInstanceLock

from core.process_lifecycle import (
    CORE_ALREADY_RUNNING_EXIT_CODE,
    RESTART_EXIT_CODE,
    WATCHDOG_PID_ENV,
    background_python,
)

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))


def classify_worker_exit(exit_code):
    if exit_code == 0:
        return "stop"
    if exit_code == RESTART_EXIT_CODE:
        return "restart"
    if exit_code == CORE_ALREADY_RUNNING_EXIT_CODE:
        return "wait_for_core"
    return "recover"

def run_worker():
    """启动子进程运行 boot.py"""
    python_exe = background_python(os.environ.get("SUZU_PYTHON") or sys.executable)
    # 获取 boot.py 的绝对路径
    script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "boot.py")
    
    print(f"🚀 [守护进程] 正在启动核心: {script_path}")
    
    # 启动子进程
    env = os.environ.copy()
    env[WATCHDOG_PID_ENV] = str(os.getpid())
    env["GUI_BACKEND"] = "qt"
    env["SUZU_AUTOSTART_LIVE2D"] = "1"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = subprocess.Popen(
        [python_exe, script_path],
        env=env,
        creationflags=flags,
    )
    
    # 等待子进程结束
    process.wait()
    
    return process.returncode

def main():
    lock = SingleInstanceLock(ROOT_DIR, "watchdog")
    if not lock.acquire():
        print("⚠️ [守护进程] 已有 Live2D-Suzu 实例在运行，本次启动已退出。")
        return

    print("🛡️ [守护进程] Live2D-Suzu 崩溃守护已启动")
    
    while True:
        try:
            exit_code = run_worker()
            
            action = classify_worker_exit(exit_code)

            # 情况1: 正常退出 (Exit Code 0)
            if action == "stop":
                print("👋 [守护进程] 核心程序正常退出，即将关闭。")
                break
                
            # 情况2: 要求立刻重启 (Exit Code 100)
            # 比如你在聊天框输入 /reload 时，可以让程序 sys.exit(100)
            elif action == "restart":
                print("♻️ [守护进程] 接收到重启指令，正在立即重载...")
                time.sleep(1) # 稍微歇一下防止IO冲突
                continue

            # 情况3: 已有核心进程，但当前守护进程还没有接管；等待核心退出后重试
            elif action == "wait_for_core":
                print("⏳ [守护进程] 已有核心实例在运行，等待接管...")
                time.sleep(5)
                continue
                
            # 情况4: 异常崩溃 (Exit Code != 0)
            else:
                print(f"❌ [守护进程] 核心程序异常退出 (代码: {exit_code})")
                print("⚠️ [守护进程] 3秒后尝试自动复活...")
                time.sleep(3) # 冷却时间，防止无限快速重启卡死电脑
                
        except KeyboardInterrupt:
            print("\n🛑 [守护进程] 收到键盘中断，停止守护。")
            break
        except Exception as e:
            print(f"☠️ [守护进程] 守护进程本身发生错误: {e}")
            break

if __name__ == "__main__":
    main()
