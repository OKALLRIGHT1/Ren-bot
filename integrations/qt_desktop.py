"""Brain side of the optional, loopback-only desktop session. No Qt imports."""
from __future__ import annotations

from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError
import inspect
import os
import secrets
import threading
import time

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from services.gui_api.desktop_link import (
    MAX_REQUEST_BYTES, SETTINGS_METHODS, decode, encode, is_slow, proof, settings_deadline,
)


class DesktopSession:
    """One ordered stream per brain lifetime. Only display events and receipts survive a gap."""

    def __init__(self, app, port: int, key: str):
        self.app = app
        self.url = f"ws://127.0.0.1:{int(port)}/desktop"
        self.key = key
        self._lock = threading.RLock()
        self._socket = None
        self._online_at = time.monotonic()
        self._events = deque(maxlen=256)
        self._seq = self._last_request = 0
        self._status = "Idle"
        self._ready = self._ptt = False
        self._questions = {}
        self._settings = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qt-settings")
        self._jobs = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qt-import")
        self._controls = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qt-controls")
        self._stopped = threading.Event()

    @property
    def connected(self):
        return self._socket is not None

    def _send(self, packet):
        with self._lock:
            if self._socket is None:
                return False
            try:
                self._socket.send(packet)
                return True
            except (WebSocketException, OSError):
                self._socket = None
                return False

    def _publish(self, op, **fields):
        with self._lock:
            self._seq += 1
            packet = encode(op, seq=self._seq, **fields)
            self._events.append(packet)
            return self._send(packet)

    def publish_line(self, role, text):
        return self._publish("line", role=role, text=text)

    def publish_status(self, text):
        with self._lock:
            self._status = text
            self._publish("status", text=text)

    def _resume(self, ws):
        challenge = decode(ws.recv(timeout=5))
        nonce = secrets.token_hex(16)
        ws.send(encode("hello", nonce=nonce, proof=proof(self.key, "brain", challenge["nonce"])))
        resume = decode(ws.recv(timeout=5))
        if not secrets.compare_digest(resume["proof"], proof(self.key, "qt", nonce)):
            raise ValueError("Desktop authentication failed")
        self._replay(ws, int(resume["seq"]))

    def _replay(self, ws, seen):
        with self._lock:
            expired = self._seq - len(self._events)
            if seen < expired:
                ws.send(encode("gap", seq=expired))
            for packet in list(self._events)[max(0, seen - expired):]:
                ws.send(packet)
            packet = encode("online", status=self._status, **self._state())
            self._online_at = time.monotonic()
            ws.send(packet)
            self._socket = ws

    def _state(self):
        import config

        return dict(tts=bool(getattr(config, "TTS_ENABLED", True)),
                    dnd=bool(getattr(config, "DND_MODE", False)),
                    voice=bool(getattr(self.app.voice_sensor, "running", False)))

    def _active(self, ws):
        return ws is not None and self._socket is ws and not self._stopped.is_set()

    def _settings_call(self, ws, msg, deadline):
        # A long import must not hold up chat, confirmations or reconnect. A queued
        # write from an old socket must never start on a replacement connection.
        if not self._active(ws):
            return
        try:
            if time.monotonic() >= deadline:
                packet = encode("result", id=msg["id"], error="请求已过期，未执行")
            else:
                value = self._handle_settings(msg)
                packet = encode("result", id=msg["id"], value=value)
        except Exception as exc:
            self.app.logger.exception("Desktop settings operation failed")
            packet = encode("result", id=msg["id"], error=type(exc).__name__)
        with self._lock:
            if self._active(ws):
                self._send(packet)

    def _handle_settings(self, msg):
        if msg.get("op") == "catalog":
            from services.gui_api.models_service import save_desktop_catalog

            return save_desktop_catalog(msg["data"], msg["version"], msg.get("rename"), self.app.plugin_manager)
        domain, method = msg["domain"], msg["method"]
        if method not in SETTINGS_METHODS[domain]:
            raise ValueError("Unsupported settings method")
        app = self.app
        if domain == "app" and method in ("switch_character_runtime", "apply_asr_settings"):
            # The native character editor has just saved the shared local catalog.
            from modules.character_manager import character_manager
            character_manager.load()
        if domain == "memory":
            from services.gui_api.memory_service import MemoryGuiService

            target = MemoryGuiService(memory_core=app.brain.memory_core, brain=app.brain)
        elif domain == "knowledge":
            from services.gui_api.knowledge_service import KnowledgeGuiService

            target = KnowledgeGuiService(plugin_manager=app.plugin_manager, brain=app.brain)
        elif domain == "plugins":
            target = app.plugin_manager
        elif domain == "store":
            target = app.brain.sqlite_store
        elif domain == "core":
            target = app.brain.memory_core
        else:
            target = app
        return getattr(target, method)(*msg["args"], **msg["kwargs"])

    def _turn_id(self, request):
        return request

    def _submit_text(self, msg, request):
        return self.app.on_gui_send(msg["text"], msg.get("context"), turn_id=self._turn_id(request))

    def _command(self, msg):
        op = msg["op"]
        app = self.app
        if op in ("settings", "catalog"):
            now = time.monotonic()
            deadline = settings_deadline(msg, online_at=self._online_at, now=now)
            if deadline <= now:
                self._send(encode("result", id=msg["id"], error="请求已过期，未执行"))
                return
            executor = self._jobs if is_slow(msg.get("domain"), msg.get("method")) else self._settings
            executor.submit(self._settings_call, self._socket, msg, deadline)
        elif op == "answer":
            with self._lock:
                pending = self._questions.pop(msg["id"], None)
            if pending:
                pending.set_result(msg["result"])
        elif op == "ready" and not self._ready:
            self._ready = True
            app.brain.prewarm_memory_vector_index()
        elif op in ("send", "topic"):
            request = int(msg["id"])
            if request <= self._last_request:
                return
            self._last_request = request
            ok = False
            try:
                if op == "send":
                    ok = self._submit_text(msg, request)
                else:
                    app.start_gui_new_topic()
                    ok = True
            finally:
                self._publish("receipt", id=request, ok=bool(ok))
        elif op == "cancel":
            app.cancel_gui_chat(turn_id=self._turn_id(msg["id"]))
        elif op == "health":
            work = app.screen_sensor.get_current_work_session() if app.screen_sensor else {}
            self._send(encode("health", snapshot=app.runtime_health.snapshot(), work=work))
        elif op == "control":
            if msg["name"] == "restart":
                app.restart_app()
            else:
                self._controls.submit(self._control, self._socket, msg)

    def _control(self, ws, msg):
        # Preserve ordering between voice, PTT and mode changes without blocking chat.
        if not self._active(ws):
            return
        app = self.app
        try:
            # Never resolve a method name supplied by a peer.
            name = msg["name"]
            handlers = {
                "mode": app._apply_mode_preset, "dnd": app.set_dnd_mode,
                "tts": app.set_tts_enabled, "voice": app.set_voice_sensor_enabled,
                "ptt_start": app.start_push_to_talk, "ptt_stop": app.stop_push_to_talk,
                "costume": app.on_gui_change_costume, "motion": app.on_gui_preview_motion,
                "expression": app.on_gui_preview_expression,
                "display": app._publish_qt_display_state,
            }
            if name == "costume":
                from modules.character_manager import character_manager
                character_manager.load()
            if name in ("ptt_start", "ptt_stop"):
                with self._lock:
                    if not self._active(ws):
                        return
                    self._ptt = name == "ptt_start"
            handlers[name](*msg["args"])
        except Exception:
            app.logger.exception("Qt desktop control failed")
            if self._active(ws):
                self._send(encode("error"))
        finally:
            if msg["name"] in ("mode", "dnd", "tts", "voice") and self._active(ws):
                self._send(encode("state", **self._state()))

    def _disconnected(self):
        with self._lock:
            self._socket = None
            for pending in self._questions.values():
                pending.set_result("cancel")
            self._questions.clear()
            if self._ptt:
                self._ptt = False
                if not self._stopped.is_set():
                    self._controls.submit(self.app.stop_push_to_talk)

    def run(self):
        # The synchronous confirmation hook can block the application loop. Keep
        # transport and its answers on a separate thread, including during restart.
        options = {"proxy": None} if "proxy" in inspect.signature(connect).parameters else {}
        delay = 0.2
        while not self._stopped.is_set():
            try:
                with connect(self.url, open_timeout=4, close_timeout=1, max_size=MAX_REQUEST_BYTES, **options) as ws:
                    self._resume(ws)
                    delay = 0.2
                    for raw in ws:
                        try:
                            self._command(decode(raw))
                        except Exception:
                            self.app.logger.exception("Qt desktop command failed")
                            self._send(encode("error"))
            except (WebSocketException, OSError, TimeoutError, ValueError, KeyError) as exc:
                self.app.logger.debug("Qt desktop disconnected: %s", type(exc).__name__)
            finally:
                self._disconnected()
            self._stopped.wait(delay)
            delay = min(5, delay * 2)

    def stop(self):
        with self._lock:
            self._stopped.set()
            ws = self._socket
            self._disconnected()
        for executor in (self._settings, self._jobs, self._controls):
            executor.shutdown(wait=False, cancel_futures=True)
        if ws is not None:
            ws.close()

    def _ask(self, kind, **fields):
        key = secrets.token_hex(12)
        pending = Future()
        with self._lock:
            self._questions[key] = pending
            if not self._send(encode(kind, id=key, **fields)):
                self._questions.pop(key)
                pending.set_result("cancel")
        return key, pending

    def request_action_confirm(self, title, summary):
        key, reply = self._ask("confirm", title=title, summary=summary)
        try:
            return reply.result(timeout=300) in ("confirm", "yes", "ok", "确认")
        except TimeoutError:
            return False
        finally:
            with self._lock:
                self._questions.pop(key, None)

    def show_sedentary_popup(self, app_name, active_minutes, image_path, on_result, role_message=""):
        _, reply = self._ask("sedentary", app=app_name, minutes=active_minutes,
                             image=image_path, message=role_message)
        if callable(on_result):
            reply.add_done_callback(lambda result: on_result(result.result()))

    def _ui(self, name, *args):
        return self._send(encode("ui", name=name, args=args))

    def request_show_hud(self):
        self._ui("show")

    def request_toggle_show_hide(self):
        self._ui("toggle")

    def request_hud_hotkey(self):
        self._ui("hotkey")

    def request_work_session_status_refresh(self):
        self._ui("work")

    def trigger_costume_by_name(self, name):
        self._ui("costume", name)

    def refresh_character_status(self):
        self._ui("character")

    def toggle_show_hide(self):
        self._ui("toggle")

    def _on_quick_costume_clicked(self):
        self._ui("picker")

    def _on_monitor_clicked(self):
        self._ui("monitor")

    def _on_memory_clicked(self):
        self._ui("memory")

    def _on_plugin_clicked(self):
        self._ui("plugins")

    def _on_settings_clicked(self):
        self._ui("settings")

    def _handle_restart(self):
        self._ui("restart")


def watch_desktop_parent(app):
    def watch_parent():
        # stdin is exclusively the pipe from this child's launcher.
        try:
            os.read(0, 1)
        finally:
            app._headless_stop_event.set()

    threading.Thread(target=watch_parent, daemon=True, name="qt-parent").start()


def run_desktop_session(app, endpoint, *, parent_watched=False):
    session = DesktopSession(app, **endpoint)
    app.desktop_chat = app.qt_ui = session
    if app.plugin_manager:
        app.plugin_manager.local_confirm_handler = session.request_action_confirm
    if app.screen_sensor:
        app.screen_sensor.set_sedentary_popup_callback(app.show_sedentary_popup)
        app.screen_sensor.set_sedentary_meme_selector(app.select_sedentary_meme_image_path)

    if not parent_watched:
        watch_desktop_parent(app)
    threading.Thread(target=session.run, daemon=True, name="qt-link").start()
    try:
        app._headless_stop_event.wait()
    finally:
        session.stop()
        app.desktop_chat = app.qt_ui = None
