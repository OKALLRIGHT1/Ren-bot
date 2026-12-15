"""Independent owner-paired chat with opt-in, non-replayable foreground captures."""
from __future__ import annotations

from concurrent.futures import Future, TimeoutError as FutureTimeout
import os
import time
import secrets
import threading

from websockets.exceptions import WebSocketException
from websockets.sync.server import serve

from integrations.qt_desktop import DesktopSession
from services.device_routing import register_device_bridge, unregister_device_bridge
from services.gui_api.desktop_capture import TIMEOUT, checked_jpeg, focus_key
from services.gui_api.desktop_link import MAX_REQUEST_BYTES, decode, encode, proof
from services.gui_api.desktop_pairing import ATTACH_PATH

DEVICE_REQUEST_TIMEOUT = 10.0
_MAX_DEVICE_PENDING = 4
_MAX_DEVICE_JPEG_BYTES = 700 * 1024


def _valid_device_jpeg(value) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= 4 * ((_MAX_DEVICE_JPEG_BYTES + 2) // 3):
        return ""
    import base64
    import io
    from PIL import Image
    try:
        raw = base64.b64decode(value, validate=True)
        if len(raw) > _MAX_DEVICE_JPEG_BYTES or not raw.endswith(b"\xff\xd9"):
            return ""
        with Image.open(io.BytesIO(raw), formats=("JPEG",)) as image:
            if max(image.size) > 2560 or image.mode != "RGB":
                return ""
            image.load()
        return value
    except Exception:
        return ""


class DesktopServer(DesktopSession):
    def __init__(self, app, port, key):
        super().__init__(app, port, key)
        self.port = port
        self.instance = secrets.token_hex(16)
        self._client = ""
        self._owner = threading.Lock()
        self.capture_host = os.getenv("SUZU_VISION_CLIENT_HOST", "").strip().casefold()
        self._permit = ""
        self._capture = None
        self._device_grant = ""
        self._device_host = ""
        self._device_caps = {"metrics": False, "control": False, "screen": False}
        self._device_pending = {}

    @property
    def capture_enabled(self):
        return bool(self._permit and self.connected and not self._stopped.is_set())

    def _reset_capture(self):
        self._permit = ""
        pending, self._capture = self._capture, None
        if pending and not pending[1].done():
            pending[1].set_result("")

    def _reset_device(self):
        self._device_grant = ""
        self._device_host = ""
        self._device_caps = {"metrics": False, "control": False, "screen": False}
        pending = list(self._device_pending.values())
        self._device_pending.clear()
        for future in pending:
            if not future.done():
                future.set_result({"ok": False, "data": {}, "error": "主电脑客户端连接已断开。"})

    def _disconnected(self):
        with self._lock:
            self._reset_capture()
            self._reset_device()
            super()._disconnected()

    def device_capabilities(self):
        with self._lock:
            alive = bool(self.connected and not self._stopped.is_set())
            has_grant = bool(alive and self._device_grant)
            return {
                "connected": alive,
                "host": self._device_host if alive else "",
                "metrics": bool(has_grant and self._device_caps.get("metrics")),
                "control": bool(has_grant and self._device_caps.get("control")),
                "screen": bool(has_grant and self._device_caps.get("screen")),
            }

    def _device_message(self, msg):
        with self._lock:
            if msg["op"] == "device_capabilities":
                self._reset_device()
                host = str(msg.get("host") or "").strip().casefold()
                display_host = str(msg.get("display_host") or msg.get("host") or "").strip()
                grant = msg.get("grant")
                host_ok = bool(host and (not self.capture_host or host == self.capture_host))
                if host_ok:
                    self._device_host = display_host or host
                    if isinstance(grant, str) and len(grant) == 32:
                        self._device_grant = grant
                        self._device_caps = {
                            "metrics": bool(msg.get("metrics")),
                            "control": bool(msg.get("control")),
                            "screen": bool(msg.get("screen")),
                        }
            elif msg["op"] == "device_response":
                if not self._device_grant or msg.get("grant") != self._device_grant:
                    return
                req_id = msg.get("id")
                future = self._device_pending.get(req_id)
                if future is not None and not future.done():
                    data = msg.get("data") if isinstance(msg.get("data"), dict) else {}
                    future.set_result(
                        {
                            "ok": bool(msg.get("ok")),
                            "data": data,
                            "error": str(msg.get("error") or ""),
                        }
                    )

    def request_device(self, kind: str, params: dict | None = None, *, timeout: float = DEVICE_REQUEST_TIMEOUT) -> dict:
        """Send a one-shot, non-replayable device RPC to the paired desktop client."""
        op_kind = str(kind or "").strip().lower()
        cap_key = "screen" if op_kind == "screenshot" else op_kind
        if cap_key not in {"metrics", "control", "screen"}:
            return {"ok": False, "data": {}, "error": f"不支持的设备请求类型：{op_kind}"}
        req_id = secrets.token_hex(16)
        future: Future = Future()
        deadline = time.monotonic() + max(1.0, float(timeout or DEVICE_REQUEST_TIMEOUT))
        with self._lock:
            alive = bool(self.connected and not self._stopped.is_set())
            if not alive:
                return {"ok": False, "data": {}, "error": "主电脑客户端当前未连接。"}
            if not self._device_grant or not self._device_caps.get(cap_key):
                return {"ok": False, "data": {}, "error": "主电脑客户端未开启该项远程授权。"}
            if len(self._device_pending) >= _MAX_DEVICE_PENDING:
                return {"ok": False, "data": {}, "error": "主电脑设备通道繁忙，请稍后再试。"}
            self._device_pending[req_id] = future
            sent = self._send(
                encode(
                    "device_request",
                    id=req_id,
                    grant=self._device_grant,
                    kind=op_kind,
                    params=dict(params or {}),
                )
            )
        try:
            if not sent:
                return {"ok": False, "data": {}, "error": "主电脑连接发送失败。"}
            result = future.result(timeout=max(0.1, deadline - time.monotonic()))
            if not isinstance(result, dict):
                return {"ok": False, "data": {}, "error": "主电脑返回格式异常。"}
            if op_kind == "screenshot" and result.get("ok"):
                data = dict(result.get("data") or {})
                jpeg = _valid_device_jpeg(data.get("jpeg", ""))
                if not jpeg:
                    return {"ok": False, "data": {}, "error": "主电脑返回的截图校验未通过。"}
                data["jpeg"] = jpeg
                return {"ok": True, "data": data, "error": ""}
            return result
        except FutureTimeout:
            return {"ok": False, "data": {}, "error": "主电脑响应超时，请确认客户端运行正常。"}
        finally:
            with self._lock:
                self._device_pending.pop(req_id, None)

    def _capture_message(self, msg):
        with self._lock:
            if msg["op"] == "capture_permission":
                self._reset_capture()
                grant = msg.get("grant")
                if (self.capture_host and msg.get("host") == self.capture_host
                        and isinstance(grant, str) and len(grant) == 32):
                    self._permit = grant
            elif self._capture and self.capture_enabled and msg.get("grant") == self._permit:
                request, future = self._capture
                if msg.get("id") == request and not future.done():
                    future.set_result(msg.get("jpeg", ""))

    def request_capture(self, title):
        """Called on the sensor worker. Never enqueue an image or request for replay."""
        request = secrets.token_hex(16)
        focus = focus_key(title, request)
        deadline = time.monotonic() + TIMEOUT
        future = Future()
        with self._lock:
            if not focus or not self.capture_enabled or self._capture is not None:
                return ""
            self._capture = (request, future)
            sent = self._send(encode("capture_window", id=request, grant=self._permit, focus=focus))
        try:
            if not sent:
                return ""
            value = future.result(timeout=max(0, deadline - time.monotonic()))
            image = checked_jpeg(value)
            with self._lock:
                if self._capture and self._capture[1] is future and self.capture_enabled and time.monotonic() < deadline:
                    return image
            return ""
        except FutureTimeout:
            return ""
        finally:
            with self._lock:
                if self._capture and self._capture[1] is future:
                    self._capture = None

    def _state(self):
        return {"character": self.app._build_gui_character(), "capture_host": self.capture_host}

    def _turn_id(self, request):
        # A fresh Qt process may start counting requests at 1 again.
        return (self._client, request)

    def _publish(self, op, **fields):
        if op == "receipt":
            fields["client"] = self._client
        return super()._publish(op, **fields)

    def _submit_text(self, msg, request):
        # The sending tray already displays its own line. A fresh Qt process
        # needs both halves of the conversation when it replays this stream.
        with self._lock:
            accepted = super()._submit_text(msg, request)
            if accepted:
                self._publish("line", role="user", text=msg["text"], client=self._client)
            return accepted

    def _pair(self, ws):
        hello = decode(ws.recv(timeout=5))
        if hello["op"] != "challenge":
            raise ValueError
        nonce = secrets.token_hex(16)
        challenge = f"{hello['nonce']}/{nonce}/{self.instance}"
        ws.send(encode("hello", nonce=nonce, instance=self.instance,
                       proof=proof(self.key, "server-v1", challenge)))
        resume = decode(ws.recv(timeout=5))
        client, seen = resume["client"], int(resume["seq"])
        response = proof(self.key, "client-v1", f"{challenge}/{client}/{seen}")
        if (resume["op"] != "resume" or len(client) != 32 or seen < 0
                or not secrets.compare_digest(response, resume["proof"])):
            raise ValueError
        return client, seen

    def handle(self, ws):
        if ws.request.path != ATTACH_PATH or ws.request.headers.get_all("Origin"):
            ws.close(1008, "desktop_only")
            return
        try:
            client, seen = self._pair(ws)
            if not self._owner.acquire(blocking=False):
                ws.close(1008, "already_connected")
                return
            try:
                if self._stopped.is_set():
                    return
                if client != self._client:
                    self._client, self._last_request = client, 0
                self._replay(ws, seen)
                for raw in ws:
                    self._command(decode(raw))
            finally:
                try:
                    self._disconnected()
                finally:
                    self._owner.release()
        except (ValueError, TypeError, KeyError, TimeoutError):
            ws.close(1008, "invalid_session")
        except (WebSocketException, OSError):
            pass

    def _command(self, msg):
        op = msg["op"]
        if op in ("capture_permission", "capture_result"):
            self._capture_message(msg)
            return
        if op in ("device_capabilities", "device_response"):
            self._device_message(msg)
            return
        if op not in ("send", "topic", "cancel", "ready"):
            self._send(encode("error", error="该连接不支持此操作。"))
            return
        if op == "send":
            # Channel, identity and action confirmations cannot be set by a client.
            text = msg["text"]
            if not isinstance(text, str) or not text.strip() or text.lstrip().startswith("[CMD:"):
                self._publish("receipt", id=msg["id"], ok=False)
                return
            msg = dict(op=op, text=text, id=msg["id"])
        super()._command(msg)

    def run(self):
        # Bind only to loopback. For another PC, forward this port over SSH.
        with serve(self.handle, "127.0.0.1", self.port, origins=[None],
                   max_size=MAX_REQUEST_BYTES, open_timeout=5, close_timeout=2) as server:
            self.app.desktop_chat = self
            register_device_bridge(self)
            thread = threading.Thread(target=server.serve_forever, daemon=True, name="desktop-listener")
            thread.start()
            self.app.logger.info("Independent desktop ready on 127.0.0.1:%s", server.socket.getsockname()[1])
            try:
                self.app._headless_stop_event.wait()
            finally:
                unregister_device_bridge(self)
                server.shutdown()
                self.stop()
                thread.join(timeout=3)
                self.app.desktop_chat = None
