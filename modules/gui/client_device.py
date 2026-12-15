"""Persistent client-side device proxy for paired independent brain sessions.

Runs on the desktop Qt client (main PC) and handles on-demand, grant-checked
requests over the existing authenticated DesktopServer WebSocket:
- hardware metrics (CPU / RAM / disk / GPU / temperature)
- local controls (volume / mute / brightness / lock_screen)
- active screenshots (primary / monitor N / all monitors; skips locked / DND)
"""
from __future__ import annotations

import os
import platform
import secrets
import threading
import time
from typing import Any, Dict, Optional

from PySide6 import QtCore

from services.host_device_ops import (
    capture_host_screenshot,
    collect_host_metrics,
    execute_host_control,
)

DEVICE_REQUEST_TIMEOUT = 10.0
_MAX_INFLIGHT = 4


class ClientDeviceAgent(QtCore.QObject):
    """Persisted permission manager and background worker for remote device RPC."""

    completed = QtCore.Signal(str, str, bool, object, str)
    stateChanged = QtCore.Signal()

    def __init__(self, chat, settings: Optional[QtCore.QSettings] = None):
        super().__init__(chat)
        self.chat = chat
        self.display_host = platform.node() or "Client"
        self.host = self.display_host.casefold()
        self._settings = settings or QtCore.QSettings("Live2D-Suzu", "AttachedClient")
        self.supported = False
        self._grant = ""
        self._remote_dnd = False
        self._inflight = 0
        self._lock = threading.Lock()
        self._device_enabled = bool(
            self._settings.value("remote_device_enabled", True, type=bool)
        )
        self._screen_enabled = bool(
            self._settings.value("remote_screen_enabled", True, type=bool)
        )
        self.completed.connect(self._finish, QtCore.Qt.QueuedConnection)
        chat.offline.connect(self.disconnect_session)

    @property
    def device_enabled(self) -> bool:
        return self._device_enabled

    @property
    def screen_enabled(self) -> bool:
        return self._screen_enabled

    def set_dnd(self, enabled: bool) -> None:
        self._remote_dnd = bool(enabled)

    def _is_dnd(self) -> bool:
        try:
            import config

            if getattr(config, "DND_MODE", False):
                return True
        except Exception:
            pass
        return bool(self._remote_dnd)

    def online(self, capture_host: Optional[str]) -> None:
        expected = str(capture_host or "").strip().casefold()
        self.supported = bool(not expected or expected == self.host)
        if self.supported:
            self._publish_capabilities()
        else:
            self._grant = ""
        self.stateChanged.emit()

    def disconnect_session(self) -> None:
        self.supported = False
        self._grant = ""
        self.stateChanged.emit()

    def set_device_enabled(self, enabled: bool) -> bool:
        self._device_enabled = bool(enabled)
        try:
            self._settings.setValue("remote_device_enabled", self._device_enabled)
            self._settings.sync()
        except Exception:
            pass
        self._publish_capabilities()
        self.stateChanged.emit()
        return self._device_enabled

    def set_screen_enabled(self, enabled: bool) -> bool:
        self._screen_enabled = bool(enabled)
        try:
            self._settings.setValue("remote_screen_enabled", self._screen_enabled)
            self._settings.sync()
        except Exception:
            pass
        self._publish_capabilities()
        self.stateChanged.emit()
        return self._screen_enabled

    def _publish_capabilities(self) -> None:
        if not (self.supported and getattr(self.chat, "connected", False)):
            return
        any_enabled = self._device_enabled or self._screen_enabled
        if any_enabled:
            if not self._grant:
                self._grant = secrets.token_hex(16)
        else:
            self._grant = ""
        self.chat.post(
            "device_capabilities",
            host=self.host,
            display_host=self.display_host,
            grant=self._grant,
            metrics=bool(self._device_enabled and self._grant),
            control=bool(self._device_enabled and self._grant),
            screen=bool(self._screen_enabled and self._grant),
        )

    def receive(self, msg: Dict[str, Any]) -> None:
        req_id = msg.get("id")
        grant = msg.get("grant")
        kind = str(msg.get("kind") or "").strip().lower()
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

        if (
            not self.supported
            or not self._grant
            or grant != self._grant
            or not isinstance(req_id, str)
            or len(req_id) != 32
            or kind not in {"metrics", "control", "screenshot"}
        ):
            return

        if kind in {"metrics", "control"} and not self._device_enabled:
            self._post_response(req_id, grant, False, {}, "主电脑客户端未开启硬件监控与控制授权。")
            return
        if kind == "screenshot" and not self._screen_enabled:
            self._post_response(req_id, grant, False, {}, "主电脑客户端未开启远程主动截屏授权。")
            return
        if kind == "screenshot" and self._is_dnd():
            self._post_response(req_id, grant, False, {}, "当前处于勿扰模式，已自动跳过主电脑截屏。")
            return

        with self._lock:
            if self._inflight >= _MAX_INFLIGHT:
                self._post_response(req_id, grant, False, {}, "主电脑设备代理正忙，请稍后重试。")
                return
            self._inflight += 1

        deadline = time.monotonic() + DEVICE_REQUEST_TIMEOUT

        def _worker() -> None:
            ok = False
            data: Dict[str, Any] = {}
            error = ""
            try:
                if kind == "metrics":
                    scope = str(params.get("scope") or "all")
                    data = collect_host_metrics(scope=scope)
                    ok = True
                elif kind == "control":
                    action = str(params.get("action") or "")
                    value = str(params.get("value") or "")
                    ok, message = execute_host_control(action, value)
                    data = {"host": self.display_host, "message": message}
                    if not ok:
                        error = message
                elif kind == "screenshot":
                    if self._is_dnd():
                        ok = False
                        error = "当前处于勿扰模式，已自动跳过主电脑截屏。"
                    else:
                        res = capture_host_screenshot(
                            target=str(params.get("target") or "primary"),
                            monitor_index=int(params.get("monitor_index") or 1),
                            max_size=int(params.get("max_size") or 1440),
                            include_window_title=bool(params.get("include_window_title", True)),
                            allow_brain_host=True,
                            require_interactive=True,
                        )
                        ok = bool(res.get("ok"))
                        if ok:
                            data = res
                        else:
                            error = str(res.get("error") or "主电脑截屏失败。")
            except Exception as exc:
                ok = False
                error = f"主电脑执行设备操作失败：{exc}"
            finally:
                with self._lock:
                    self._inflight = max(0, self._inflight - 1)

            if time.monotonic() <= deadline + 1.0:
                try:
                    self.completed.emit(req_id, grant, ok, data, error)
                except RuntimeError:
                    pass

        threading.Thread(
            target=_worker,
            daemon=True,
            name=f"qt-device-{kind}",
        ).start()

    @QtCore.Slot(str, str, bool, object, str)
    def _finish(self, req_id: str, grant: str, ok: bool, data: object, error: str) -> None:
        if not self._grant or grant != self._grant or not getattr(self.chat, "connected", False):
            return
        payload = data if isinstance(data, dict) else {}
        self._post_response(req_id, grant, ok, payload, error)

    def _post_response(
        self, req_id: str, grant: str, ok: bool, data: Dict[str, Any], error: str
    ) -> None:
        self.chat.post(
            "device_response",
            id=req_id,
            grant=grant,
            ok=bool(ok),
            data=data,
            error=str(error or ""),
        )
