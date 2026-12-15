"""Adapt legacy native dialogs to the local session without opening a second memory store."""
from __future__ import annotations

from concurrent.futures import Future
from functools import partial
import secrets
import math
import time
from types import SimpleNamespace

from PySide6 import QtCore
from shiboken6 import isValid

from services.gui_api.desktop_link import (
    MAX_ELAPSED_MS, MAX_SETTINGS_TIMEOUT_MS, SETTINGS_METHODS, is_slow, request_packet,
)


class SettingsCalls(QtCore.QObject):
    requested = QtCore.Signal(object, object, object)
    timeout_sec = 15
    job_timeout_sec = MAX_SETTINGS_TIMEOUT_MS / 1000

    def __init__(self, chat):
        super().__init__(chat)
        self.chat = chat
        self.tray = None
        self.waiting = {}
        self._closing = False
        self._online_at = time.monotonic()
        QtCore.QCoreApplication.instance().aboutToQuit.connect(self.close)
        self.requested.connect(self._start)
        chat.control.connect(self._receive)
        chat.offline.connect(self._disconnect)

    def close(self):
        self._closing = True
        self._disconnect()

    def _disconnect(self):
        waiting, self.waiting = self.waiting, {}
        for future in waiting.values():
            if not future.done():
                future.set_exception(RuntimeError("大脑已断开，操作结果未确认，请刷新后检查。"))

    def _receive(self, msg):
        if msg["op"] == "online":
            self._online_at = time.monotonic()
        if msg["op"] != "result":
            return
        future = self.waiting.pop(msg["id"], None)
        if future is not None and not future.done():
            if "error" in msg:
                future.set_exception(RuntimeError(f"设置操作失败（{msg['error']}）"))
            else:
                future.set_result(msg["value"])

    @QtCore.Slot(object, object, object)
    def _start(self, socket, future, fields):
        if future.done():
            return
        # The local deadline stays on this side of the socket. Subtract time
        # queued on the GUI thread before sending the remaining budget.
        deadline = fields.pop("deadline")
        now = time.monotonic()
        remaining_ms = int((deadline - now) * 1000)
        try:
            if self._closing or socket is not self.chat._socket or remaining_ms <= 0:
                raise RuntimeError("连接已断开或请求已过期，未提交。")
            elapsed_ms = int((now - self._online_at) * 1000)
            if not self.chat.post(**fields, timeout_ms=remaining_ms, elapsed_ms=elapsed_ms):
                raise RuntimeError("大脑未连接，未提交设置。")
        except (RuntimeError, ValueError, TypeError) as exc:
            future.set_exception(RuntimeError(str(exc)))
            return
        key = fields["id"]
        self.waiting[key] = future

        def timeout():
            if self.waiting.pop(key, None) and not future.done():
                future.set_exception(RuntimeError("设置请求超时，结果未确认。请刷新核对后再试。"))

        timer = QtCore.QTimer(self)
        timer.setTimerType(QtCore.Qt.TimerType.PreciseTimer)
        timer.setSingleShot(True)
        timer.timeout.connect(timeout)
        timer.start(max(0, math.ceil((deadline - time.monotonic()) * 1000)))
        future.add_done_callback(lambda _: timer.deleteLater())

    def _submit(self, op, **fields):
        future = Future()
        if self._closing:
            future.set_exception(RuntimeError("程序正在退出，未提交设置。"))
            return future
        slow = is_slow(fields.get("domain"), fields.get("method"))
        seconds = self.job_timeout_sec if slow else self.timeout_sec
        fields.update(op=op, id=secrets.token_hex(12), deadline=time.monotonic() + seconds)
        self.requested.emit(self.chat._socket, future, fields)
        return future

    def _sync(self, submit, *args, **kwargs):
        # A nested Qt event loop may process another settings request before
        # the first one returns. Keep the original form alive through both.
        tray = self.tray if QtCore.QThread.currentThread() == self.thread() else None
        if tray is not None:
            tray._settings_wait_depth += 1
        try:
            return self._wait(submit(*args, **kwargs))
        finally:
            if tray is not None:
                tray._settings_wait_depth -= 1

    def _wait(self, future):
        if QtCore.QThread.currentThread() != self.thread():
            return future.result(timeout=self.job_timeout_sec + 5)
        if not future.done():
            loop = QtCore.QEventLoop()
            future.add_done_callback(lambda _: loop.quit())
            # Most local reads finish within a single frame. For a slow legacy
            # call, keep only its settings form disabled and let chat accept input.
            grace = QtCore.QTimer(loop)
            grace.setSingleShot(True)
            grace.timeout.connect(loop.quit)
            grace.start(100)
            loop.exec(QtCore.QEventLoop.ExcludeUserInputEvents)
            if not future.done() and not grace.isActive() and not self._closing:
                dialog = getattr(self.tray, "_settings_dialog", None)
                disable = dialog is not None and isValid(dialog) and dialog.isEnabled()
                if disable:
                    dialog.setEnabled(False)
                try:
                    if not future.done():
                        loop.exec()
                finally:
                    if disable and isValid(dialog):
                        dialog.setEnabled(True)
        if not future.done():
            # Qt can unwind a nested event loop before aboutToQuit is delivered.
            self.close()
            raise RuntimeError("程序正在退出，设置结果未确认。")
        return future.result(timeout=0)

    def save_catalog(self, data, version, rename=None):
        return self._sync(self._submit, "catalog", data=data, version=version, rename=rename)

    def submit(self, domain, method, *args, **kwargs):
        kwargs.pop("progress_callback", None)
        if domain == "store" and method == "import_expression_patterns":
            return self._import_patterns(*args, **kwargs)
        return self._submit("settings", domain=domain, method=method, args=args, kwargs=kwargs)

    def call(self, domain, method, *args, **kwargs):
        return self._sync(self.submit, domain, method, *args, **kwargs)

    def _import_patterns(self, rows, *, replace=False):
        result = Future()
        try:
            batches = iter(_pattern_batches(rows, replace))
        except (TypeError, ValueError) as exc:
            result.set_exception(RuntimeError(str(exc)))
            return result
        totals = {"inserted": 0, "skipped": 0}
        socket = self.chat._socket

        def advance(previous=None):
            if previous is not None:
                try:
                    stats = previous.result()
                    for key in totals:
                        totals[key] += stats[key]
                except Exception as exc:
                    count = sum(totals.values())
                    result.set_exception(RuntimeError(f"已有 {count} 条确认处理。{exc}"))
                    return
            batch = next(batches, None)
            if batch is None:
                result.set_result(totals)
            elif self.chat._socket is not socket or self._closing:
                result.set_exception(RuntimeError(f"已有 {sum(totals.values())} 条确认处理，剩余批次未提交。"))
            else:
                # replace applies to matching IDs, including duplicates in later batches.
                request = self._submit("settings", domain="store", method="import_expression_patterns",
                                       args=[batch], kwargs={"replace": replace})
                request.add_done_callback(advance)

        advance()
        return result

    def service(self, domain, **fields):
        for name in SETTINGS_METHODS[domain]:
            action = partial(self.call, domain, name)
            if is_slow(domain, name):
                action.submit = partial(self.submit, domain, name)
            fields[name] = action
        return SimpleNamespace(**fields)


def _pattern_batches(rows, replace):
    """Check every batch before sending the first. Never silently truncate a row."""
    batches = []

    def add(batch):
        try:
            request_packet("settings", domain="store", method="import_expression_patterns",
                           args=[batch], kwargs={"replace": replace}, id="0" * 24,
                           timeout_ms=MAX_SETTINGS_TIMEOUT_MS, elapsed_ms=MAX_ELAPSED_MS)
        except ValueError:
            if len(batch) == 1:
                raise
            middle = len(batch) // 2
            add(batch[:middle])
            add(batch[middle:])
        else:
            batches.append(batch)

    for i in range(0, len(rows), 200):
        add(rows[i:i + 200])
    return batches


class SplitSettingsHost:
    def __init__(self, window, calls):
        from modules.memory_core.repository import MemoryCoreRepository

        self._window = window
        self.app = calls.service("app", qt_ui=window)
        self.apply_asr_settings = self.app.apply_asr_settings
        self.save_catalog = calls.save_catalog
        self.plugin_manager = calls.service("plugins", plugins={})
        self.memory_store = calls.service("store")
        self.memory_core = calls.service("core", store=self.memory_store, _initialized=True,
                                         repository=MemoryCoreRepository)
        self.memory_gui = calls.service("memory")
        self.knowledge_gui = calls.service("knowledge", brain=True, plugin_manager=self.plugin_manager)

    def __getattr__(self, name):
        return getattr(self._window, name)
