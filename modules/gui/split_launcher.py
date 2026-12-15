"""Optional native tray plus one supervised, headless Python process on this PC."""
from __future__ import annotations

import json
import logging
from pathlib import Path
import subprocess
import sys
import time

from PySide6 import QtCore, QtWidgets

import config
from core.process_lifecycle import CORE_ALREADY_RUNNING_EXIT_CODE, RESTART_EXIT_CODE, background_python
from core.single_instance import SingleInstanceLock
from modules.gui.split_chat import SplitDesktopChat


class BrainProcess:
    def __init__(self, root, chat, ui):
        self.root, self.chat, self.ui = Path(root), chat, ui
        self.child = None
        self.failures = 0
        self.next_start = 0
        self.initialized = False
        chat.online.connect(self._online)
        self.timer = QtCore.QTimer(ui)
        self.timer.timeout.connect(self.poll)

    def _online(self, first):
        self.initialized = True

    def start(self):
        self.initialized = False
        endpoint = self.chat.begin_child()
        self.ui.set_status("大脑启动中…")
        logs = self.root / "logs"
        logs.mkdir(exist_ok=True)
        with (logs / "launcher.log").open("ab") as log:
            self.child = subprocess.Popen(
                [background_python(sys.executable), str(self.root / "boot.py"), "--qt-brain"],
                cwd=self.root, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        self.started = time.monotonic()
        try:
            self.child.stdin.write((json.dumps(endpoint) + "\n").encode())
            self.child.stdin.flush()
        except BrokenPipeError:
            pass  # poll reports an early startup failure
        self.timer.start(250)

    def poll(self):
        now = time.monotonic()
        if self.child is None:
            if now >= self.next_start:
                self.start()
            return
        code = self.child.poll()
        if code is None:
            return
        self.child.stdin.close()
        self.child = None
        if code == CORE_ALREADY_RUNNING_EXIT_CODE:
            # A competing core owns the lock. Keep the current window and draft.
            self.timer.stop()
            close_progress(self.ui)
            self.ui.set_status("离线，大脑已被占用")
            self.ui.append("system", "已有另一个大脑在运行。退出该实例后可从托盘重启，草稿已保留。")
            return
        if code == 0:
            self.timer.stop()
            self.ui.request_quit()
            return
        if code != RESTART_EXIT_CODE:
            self.failures = 1 if now - self.started > 60 else self.failures + 1
            if self.failures > 3:
                self.timer.stop()
                close_progress(self.ui)
                self.ui.set_status("离线，启动失败")
                self.ui.append("system", "大脑连续启动失败，请查看 logs/launcher.log 后从托盘重启。")
                return
            self.next_start = now + self.failures
        else:
            self.failures = 0
            self.next_start = now

    def restart(self):
        if self.child is None:
            self.failures = 0
            self.start()
        elif not self.chat.post("control", name="restart", args=[]):
            self.ui.append("system", "大脑尚未连接，请稍后重试。")
            close_progress(self.ui)

    def shutdown(self):
        self.timer.stop()
        self.chat.close()
        child = self.child
        if child is None:
            return
        child.stdin.close()
        try:
            # Startup may still be waiting on a lock or importing a backend.
            child.wait(timeout=25 if self.initialized else 5)
        except subprocess.TimeoutExpired:
            try:
                child.terminate()
                child.wait(timeout=5)
            except (subprocess.TimeoutExpired, OSError):
                # kill() uses the same Windows API as terminate().
                logging.exception("Desktop child %s failed to exit", child.pid)
                if sys.platform != "win32" and child.poll() is None:
                    child.kill()
                    try:
                        child.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        logging.error("Child %s still running", child.pid)


def close_progress(ui):
    box = getattr(ui, "_restart_progress_box", None)
    if box is not None:
        box.close()
        ui._restart_progress_box = None


class DesktopControls:
    """Adapt tray callbacks and read-only health snapshots without importing the brain."""

    def __init__(self, chat):
        self.chat = chat
        self.health = self.work = {}
        chat.control.connect(self.receive)
        chat.online.connect(self.online)
        chat.failed.connect(self.failed)

    def snapshot(self):
        return self.health

    def get_current_work_session(self):
        return self.work

    def call(self, name, *args):
        if self.chat.post("control", name=name, args=args):
            return True
        if name != "display":
            self.ui.append("system", "大脑暂时离线，操作未发送。")
        return False

    def toggle(self, name, enabled):
        if not self.call(name, enabled):
            raise RuntimeError("大脑暂时离线")
        if name == "dnd":
            config.DND_MODE = enabled

    def mode(self, name):
        from modules.companion_mode import resolve_preset

        preset = resolve_preset(name)
        if not preset or not self.call("mode", name):
            return "模式未切换"
        config.DND_MODE, config.TTS_ENABLED = preset.dnd_mode, preset.tts_enabled
        return f"已切换到{preset.label}模式"

    def online(self, first):
        close_progress(self.ui)
        self.chat.post("health")
        self.ui.publish_display_snapshot()
        if first:
            QtCore.QTimer.singleShot(400, self.ui.sync_active_character_visual)
        else:
            from modules.character_manager import character_manager
            character_manager.load()
            self.ui.refresh_character_status()

    def failed(self, text, uncertain):
        self.ui.set_status("Idle")
        if text and not text.startswith("[CMD:") and not self.ui._input.toPlainText():
            self.ui._input.setPlainText(text)
        message = "操作结果未确认，未自动重发。" if uncertain else "大脑未接受这次操作。"
        self.ui.append("system", message)

    def receive(self, msg):
        op, ui = msg["op"], self.ui
        if op in ("online", "state"):
            config.TTS_ENABLED = msg["tts"]
            config.DND_MODE = msg["dnd"]
            config.VOICE_SENSOR_ENABLED = msg["voice"]
            ui._sync_mode_status_buttons(notify=False)
            ui._btn_voice.setText("🎙️" if msg["voice"] else "🔇")
            ui._btn_voice.setToolTip("语音唤醒 (当前: 开启 - 监听中)" if msg["voice"] else "语音唤醒 (当前: 关闭 - 停止监听)")
            ui._refresh_companion_summary()
        elif op == "health":
            self.health, self.work = msg["snapshot"], msg["work"]
            ui.refresh_runtime_health_status()
            ui.refresh_work_session_status()
        elif op == "confirm":
            ui._emit_bridge_signal("sig_action_confirm", msg["title"], msg["summary"], msg["answer"])
        elif op == "sedentary":
            ui.show_sedentary_popup(msg["app"], msg["minutes"], msg["image"], msg["answer"], msg["message"])
        elif op == "error":
            ui.append("system", "大脑执行操作失败，详情见日志。")
        elif op == "ui":
            if msg["name"] in ("character", "costume"):
                from modules.character_manager import character_manager
                character_manager.load()
            actions = {
                "show": ui.request_show_hud, "toggle": ui.request_toggle_show_hide,
                "hotkey": ui.request_hud_hotkey, "picker": ui._on_quick_costume_clicked,
                "costume": ui.trigger_costume_by_name, "character": ui.refresh_character_status,
                "settings": ui._on_settings_clicked, "monitor": ui._on_monitor_clicked,
                "memory": ui._on_memory_clicked, "plugins": ui._on_plugin_clicked,
                "restart": ui._handle_restart, "work": lambda: self.chat.post("health"),
            }
            actions[msg["name"]](*msg["args"])

    def create_tray(self):
        from functools import partial
        from modules.qt_gui import QtChatTrayApp, QtGuiConfig
        from modules.gui.split_settings import SettingsCalls, SplitSettingsHost

        calls = SettingsCalls(self.chat)

        self.ui = QtChatTrayApp(
            chat=self.chat, runtime_health=self,
            settings_host_factory=lambda window: SplitSettingsHost(window, calls),
            cfg=QtGuiConfig(title="Live2D-Suzu", start_minimized_to_tray=bool(
                getattr(config, "START_MINIMIZED_TO_TRAY", True))),
            on_mode_preset=self.mode, on_dnd_changed=partial(self.toggle, "dnd"),
            on_tts_toggle_callback=partial(self.toggle, "tts"),
            on_voice_toggle_callback=partial(self.call, "voice"),
            on_ptt_start_callback=partial(self.call, "ptt_start"),
            on_ptt_stop_callback=partial(self.call, "ptt_stop"),
            on_costume_callback=partial(self.call, "costume"),
            on_preview_motion_callback=partial(self.call, "motion"),
            on_preview_expression_callback=partial(self.call, "expression"),
            on_apply_external_settings_callback=partial(calls.call, "app", "apply_saved_external_settings"),
            on_display_state_callback=partial(self.call, "display"),
            on_restart_callback=lambda: self.process.restart(),
        )
        calls.tray = self.ui
        self.ui.set_screen_sensor(self)
        self.ui._runtime_health_timer.timeout.connect(lambda: self.chat.post("health"))
        return self.ui


def run_split_qt(root):
    lock = SingleInstanceLock(root, "split_qt")
    if not lock.acquire():
        return CORE_ALREADY_RUNNING_EXIT_CODE
    try:
        # The child takes the definitive core lock. Avoid opening a second tray
        # or touching settings when a regular single-process instance is active.
        check = SingleInstanceLock(root, "core")
        if not check.acquire():
            print("已有大脑在运行，请先退出原程序再启动双进程模式。")
            return CORE_ALREADY_RUNNING_EXIT_CODE
        check.release()
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
        chat = SplitDesktopChat()
        controls = DesktopControls(chat)
        ui = controls.create_tray()
        process = controls.process = BrainProcess(root, chat, ui)
        try:
            process.start()
            ui.run()
        finally:
            process.shutdown()
        return 0
    finally:
        lock.release()
