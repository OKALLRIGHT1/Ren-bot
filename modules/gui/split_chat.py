"""Qt end of the local desktop link. All socket callbacks run on the Qt thread."""
from __future__ import annotations

import secrets

from PySide6 import QtCore, QtNetwork, QtWebSockets

from services.gui_api.desktop_link import decode, encode, proof, request_packet


class SplitDesktopChat(QtCore.QObject):
    online = QtCore.Signal(bool)
    offline = QtCore.Signal()
    control = QtCore.Signal(dict)
    failed = QtCore.Signal(str, bool)

    def __init__(self, *, listen=True):
        super().__init__()
        self.server = None
        if listen:
            self.server = QtWebSockets.QWebSocketServer(
                "Suzu", QtWebSockets.QWebSocketServer.SslMode.NonSecureMode, self
            )
            self.server.setProxy(QtNetwork.QNetworkProxy(QtNetwork.QNetworkProxy.NoProxy))
            if not self.server.listen(QtNetwork.QHostAddress("127.0.0.1"), 0):
                raise OSError(self.server.errorString())
            self.server.newConnection.connect(self._accept)
        self._socket = None
        self._listener = None
        self._key = ""
        self._pending = {}
        self._seq = self._request = self._turn = 0
        self._ready = self.connected = self._seen = False
        self._pulse = QtCore.QTimer(self)
        self._pulse.timeout.connect(self._check_connection)
        self._pulse.setInterval(10000)
        self._waiting_pong = False

    def begin_child(self):
        """Only the new subprocess receives this capability, on its private stdin."""
        self._key = secrets.token_hex(32)
        if self._socket is not None:
            self._socket.abort()
        self._finish_pending()
        self._seq = self._turn = 0
        self._seen = False
        return dict(port=self.server.serverPort(), key=self._key)

    def subscribe(self, on_line, on_status):
        self._listener = handlers = (on_line, on_status)

        def unsubscribe():
            if self._listener is handlers:
                self._listener = None

        return unsubscribe

    def _status(self, value):
        if self._listener:
            self._listener[1](value)

    def _check_connection(self):
        if self._waiting_pong:
            self._socket.abort()
        else:
            self._waiting_pong = True
            self._socket.ping()

    def _accept(self):
        ws = self.server.nextPendingConnection()
        if ws is None:
            return
        ws.setParent(self)
        ws.disconnected.connect(ws.deleteLater)
        if ws.origin() or ws.requestUrl().path() != "/desktop" or not self._key:
            ws.close()
            return
        key = self._key
        nonce = secrets.token_hex(16)
        timer = QtCore.QTimer(ws)
        timer.setSingleShot(True)
        timer.timeout.connect(ws.abort)
        timer.start(5000)

        def receive(raw):
            try:
                msg = decode(raw)
                if self._socket is ws:
                    self._receive(msg)
                elif (key == self._key and msg["op"] == "hello"
                      and secrets.compare_digest(msg["proof"], proof(key, "brain", nonce))):
                    if self._socket is not None:
                        self._socket.abort()
                    timer.stop()
                    self._socket = ws
                    self._waiting_pong = False
                    self._pulse.start()
                    ws.sendTextMessage(encode("resume", seq=self._seq, proof=proof(key, "qt", msg["nonce"])))
                else:
                    ws.abort()
            except (TypeError, KeyError, ValueError):
                ws.abort()

        def alive(*_):
            if self._socket is ws:
                self._waiting_pong = False

        ws.pong.connect(alive)
        ws.textMessageReceived.connect(receive)
        ws.disconnected.connect(lambda: self._lost(ws))
        ws.sendTextMessage(encode("challenge", nonce=nonce))

    def _lost(self, ws):
        if self._socket is ws:
            self._pulse.stop()
            self._socket = None
            self.connected = False
            self.offline.emit()
            self._status("离线，重连中…")

    def _finish_pending(self):
        pending, self._pending = self._pending, {}
        for text in pending.values():
            self.failed.emit(text, True)

    def _receive(self, msg):
        op = msg["op"]
        if "seq" in msg:
            if msg["seq"] <= self._seq:
                return
            self._seq = msg["seq"]
        if op == "online":
            # Receipts missed on the old connection have already arrived. Never
            # re-execute uncertain submissions, tool actions or microphone events.
            self._finish_pending()
            self.connected = True
            self._status(msg["status"])
            self.control.emit(msg)
            if self._ready:
                self.panel_ready()
            self.online.emit(not self._seen)
            self._seen = True
        elif op == "receipt":
            text = self._pending.pop(msg["id"], None)
            if not msg["ok"] and text is not None:
                self.failed.emit(text, False)
        elif op == "status":
            self._status(msg["text"])
        elif op == "line" and self._listener:
            self._listener[0](msg["role"], msg["text"])
        elif op == "gap" and self._listener:
            self._listener[0]("system", "断线较久，部分较早的消息未能恢复。")
        elif op in ("confirm", "sedentary"):
            socket = self._socket

            def answer(result):
                if self._socket is socket:
                    self.post("answer", id=msg["id"], result=result)

            self.control.emit(dict(msg, answer=answer))
        elif op == "ui":
            # Opening a native settings page can itself issue settings calls.
            socket = self._socket
            QtCore.QTimer.singleShot(0, lambda: self._socket is socket and self.control.emit(msg))
        else:
            self.control.emit(msg)

    def post(self, op, **fields):
        if not self.connected:
            return False
        try:
            packet = request_packet(op, **fields)
        except (TypeError, ValueError) as exc:
            if op in ("settings", "catalog"):
                raise
            if self._listener:
                self._listener[0]("system", str(exc))
            return False
        return self._socket.sendTextMessage(packet) > 0

    def send(self, text, context=None):
        self._request += 1
        if not self.post("send", id=self._request, text=text, context=context):
            return False
        self._pending[self._request] = text
        if not text.startswith("[CMD:"):
            self._turn = self._request
        return True

    def cancel(self):
        if self._turn:
            self.post("cancel", id=self._turn)

    def new_topic(self):
        self._request += 1
        if not self.post("topic", id=self._request):
            return False
        self._pending[self._request] = ""
        return True

    def panel_ready(self):
        self._ready = True
        self.post("ready")

    def close(self):
        if self.server is not None:
            self.server.close()
        self._key = ""
        if self._socket is not None:
            self._socket.abort()
