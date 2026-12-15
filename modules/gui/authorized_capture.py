"""Local, session-only permission for one foreground window per sensor request."""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import io
import os
import platform
import secrets
import threading
import time

from PySide6 import QtCore

from services.gui_api.desktop_capture import MAX_JPEG, MAX_SIDE, TIMEOUT, focus_key


_PRIVATE = (
    "password", "passkey", "keepass", "bitwarden", "1password", "lastpass", "authenticator",
    "incognito", "inprivate", "private browsing", "sign in", "login", "banking", "checkout",
    "密码", "口令", "验证码", "登录", "登陆", "支付", "收银台", "银行", "转账", "钱包", "密钥",
    "无痕", "隐私浏览", "隐私窗口", "私密浏览", "隐身", "身份验证", ".env", "api key",
)
_EXCLUDED = {
    "lockapp.exe", "logonui.exe", "consent.exe", "credentialuibroker.exe", "keepassxc.exe",
    "wechat.exe", "weixin.exe", "qq.exe", "telegram.exe", "mstsc.exe", "windowsterminal.exe",
    "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "applicationframehost.exe",
}


def _interactive(user):
    # Require the normal input desktop. Locked and secure desktops fail closed.
    user.OpenInputDesktop.restype = wintypes.HANDLE
    handle = user.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
    if not handle:
        return False
    desktop = wintypes.HANDLE(handle)
    try:
        name = ctypes.create_unicode_buffer(128)
        needed = wintypes.DWORD()
        ok = user.GetUserObjectInformationW(desktop, 2, name, ctypes.sizeof(name), ctypes.byref(needed))
        return bool(ok and name.value.casefold() == "default")
    finally:
        user.CloseDesktop(desktop)


def foreground():
    """Identify the foreground independently of the server. Never select a monitor."""
    import psutil
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    if not _interactive(user):
        return None
    hwnd = user.GetForegroundWindow()
    window = wintypes.HWND(hwnd)
    pid = wintypes.DWORD()
    if (not hwnd or not user.IsWindowVisible(window) or user.IsIconic(window)
            or not user.GetWindowThreadProcessId(window, ctypes.byref(pid)) or pid.value == os.getpid()):
        return None
    title = ctypes.create_unicode_buffer(4096)
    if not 0 < user.GetWindowTextW(window, title, len(title)) < len(title) - 1:
        return None
    name = psutil.Process(pid.value).name().casefold()
    if not name or user.GetForegroundWindow() != hwnd:
        return None
    return hwnd, pid.value, name, title.value


def _allowed(info):
    if not info or info[2] in _EXCLUDED:
        return False
    text = (info[2] + " " + info[3]).casefold()
    return not any(token in text for token in _PRIVATE)


def grab_window(hwnd):
    """Ask only this HWND to paint into a fresh top-down RGB bitmap."""
    import struct
    from PIL import Image

    user = ctypes.WinDLL("user32")
    gdi = ctypes.WinDLL("gdi32")
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    user.GetWindowDC.restype = wintypes.HDC
    gdi.CreateCompatibleBitmap.restype = gdi.SelectObject.restype = wintypes.HANDLE
    window = wintypes.HWND(hwnd)
    rect = wintypes.RECT()
    if not hwnd or not user.GetWindowRect(window, ctypes.byref(rect)):
        raise OSError("window unavailable")
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if min(width, height) < 1 or width * height > 20_000_000:
        raise ValueError("invalid window dimensions")
    header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    source = wintypes.HDC(user.GetWindowDC(window))
    if not source:
        raise OSError("window DC unavailable")
    dc = bitmap = previous = None
    try:
        dc = wintypes.HDC(gdi.CreateCompatibleDC(source))
        bitmap = wintypes.HANDLE(gdi.CreateCompatibleBitmap(source, width, height))
        if not dc or not bitmap:
            raise OSError("bitmap unavailable")
        previous = wintypes.HANDLE(gdi.SelectObject(dc, bitmap))
        # PW_RENDERFULLCONTENT. Never fall back to a desktop crop or monitor.
        if not previous or not user.PrintWindow(window, dc, 2):
            raise OSError("window did not render")
        gdi.SelectObject(dc, previous)
        previous = None
        pixels = ctypes.create_string_buffer(width * height * 4)
        if gdi.GetDIBits(dc, bitmap, 0, height, pixels, ctypes.create_string_buffer(header), 0) != height:
            raise OSError("incomplete window render")
        return Image.frombytes("RGB", (width, height), pixels.raw, "raw", "BGRX")
    finally:
        if previous:
            gdi.SelectObject(dc, previous)
        if bitmap:
            gdi.DeleteObject(bitmap)
        if dc:
            gdi.DeleteDC(dc)
        user.ReleaseDC(window, source)


def capture_frame(request, focus, valid):
    from PIL import Image
    if not valid():
        return ""
    current = foreground()
    if not _allowed(current) or focus_key(current[3], request) != focus or not valid():
        return ""
    with grab_window(current[0]) as image:
        if not valid() or foreground() != current:
            return ""
        image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
        if image.mode != "RGB" or all(low == high for low, high in image.getextrema()):
            return ""
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=78)
        if buf.tell() > MAX_JPEG or not valid() or foreground() != current:
            return ""
        return base64.b64encode(buf.getvalue()).decode("ascii")


class ClientCapture(QtCore.QObject):
    """All permission and socket changes are serialized by the Qt event loop."""
    completed = QtCore.Signal(object, str)

    def __init__(self, chat):
        super().__init__(chat)
        self.chat = chat
        self.host = platform.node().casefold()
        self.supported = self.enabled = False
        self._grant = ""
        self._pending = None
        self._worker = None
        self._next = 0.0
        self.completed.connect(self._finish, QtCore.Qt.QueuedConnection)
        chat.offline.connect(self.disconnect_session)

    def online(self, host):
        self.supported = bool(os.name == "nt" and host and host == self.host)
        if self.enabled and self.supported:
            self.set_enabled(True)

    def disconnect_session(self):
        self.supported = False
        self._grant = ""
        self._cancel()

    def _cancel(self):
        if self._pending:
            self._pending[1].set()
            self._pending = None

    def set_enabled(self, enabled):
        if enabled and not (self.supported and self.chat.connected):
            return False
        self._cancel()
        self.enabled = bool(enabled)
        self._grant = secrets.token_hex(16) if enabled else ""
        if self.chat.connected and self.supported:
            if not self.chat.post("capture_permission", host=self.host, grant=self._grant):
                self.enabled = False
                self._grant = ""
        return self.enabled

    def receive(self, msg):
        import config
        request, focus = msg.get("id"), msg.get("focus")
        if (not self.supported or not self.enabled or not self._grant or msg.get("grant") != self._grant
                or not isinstance(request, str) or len(request) != 32
                or not isinstance(focus, str) or len(focus) != 64):
            return
        now = time.monotonic()
        if self._pending and now >= self._pending[2]:
            self._cancel()
        busy = self._worker is not None and self._worker.is_alive()
        if busy or self._pending or now < self._next or config.DND_MODE:
            self.chat.post("capture_result", id=request, grant=self._grant)
            return
        self._next = now + 60
        cancelled = threading.Event()
        job = self._pending = (request, cancelled, now + TIMEOUT)

        def valid():
            return not cancelled.is_set() and time.monotonic() < job[2] and not config.DND_MODE

        def work():
            try:
                frame = capture_frame(request, focus, valid)
            except Exception:
                frame = ""
            if not cancelled.is_set():
                try:
                    self.completed.emit(job, frame)
                except RuntimeError:
                    pass  # Qt has already destroyed its receiver during shutdown.

        self._worker = threading.Thread(target=work, daemon=True, name="qt-foreground")
        self._worker.start()

    @QtCore.Slot(object, str)
    def _finish(self, job, frame):
        import config
        if self._pending is not job:
            return
        self._pending = None
        if self._grant and self.chat.connected and time.monotonic() < job[2] and not config.DND_MODE:
            self.chat.post("capture_result", id=job[0], grant=self._grant, jpeg=frame)
