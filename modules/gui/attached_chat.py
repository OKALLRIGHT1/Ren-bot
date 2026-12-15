"""Outbound Qt chat. An independent brain can outlive both Qt and the tunnel."""
from __future__ import annotations

import secrets
from PySide6 import QtCore, QtNetwork, QtWebSockets

from modules.gui.authorized_capture import ClientCapture
from modules.gui.client_device import ClientDeviceAgent
from modules.gui.split_chat import SplitDesktopChat
from services.gui_api.desktop_link import decode, encode, proof
from services.gui_api.desktop_pairing import ATTACH_PATH


class AttachedChat(SplitDesktopChat):
    def __init__(self, port, key):
        super().__init__(listen=False)
        self.url = QtCore.QUrl(f"ws://127.0.0.1:{port}{ATTACH_PATH}")
        self._key = key
        self._client = secrets.token_hex(16)
        self.capture = ClientCapture(self)
        self.device_agent = ClientDeviceAgent(self)
        self._instance = None
        self._current = None
        self._delay = 300
        self._retry = QtCore.QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self.connect_brain)

    def connect_brain(self):
        if self._current is not None or not self._key:
            return
        self._retry.stop()
        ws = self._current = QtWebSockets.QWebSocket()
        ws.setParent(self)
        ws.setProxy(QtNetwork.QNetworkProxy(QtNetwork.QNetworkProxy.NoProxy))
        nonce = secrets.token_hex(16)
        timer = QtCore.QTimer(ws)
        timer.setSingleShot(True)
        timer.timeout.connect(ws.abort)

        def receive(raw):
            if ws is not self._current:
                return
            try:
                msg = decode(raw)
                if self._socket is not ws:
                    self._authenticate(ws, msg, nonce)
                    return
                op = msg["op"]
                if op == "online":
                    timer.stop()
                    self._delay = 300
                    self._waiting_pong = False
                    self._pulse.start()
                if ((op == "line" and msg.get("client") == self._client)
                        or (op == "receipt" and msg.get("client") != self._client)):
                    self._seq = max(self._seq, msg["seq"])
                elif op in ("online", "receipt", "gap", "line", "status"):
                    self._receive(msg)
                    if op == "online":
                        self.capture.online(msg.get("capture_host"))
                        self.device_agent.online(msg.get("capture_host"))
                elif op == "capture_window" and self.connected:
                    self.capture.receive(msg)
                elif op == "device_request" and self.connected:
                    self.device_agent.receive(msg)
            except (ValueError, KeyError, TypeError):
                ws.abort()
                self._status("离线，检查配对文件")

        def lost():
            if self._current is not ws:
                return
            self._current = None
            timer.stop()
            self._lost(ws)
            if self._key:
                busy = ws.closeReason() == "already_connected"
                self._status("离线，另一客户端已连接" if busy else "离线，重连中…")
                self._retry.start(self._delay)
                self._delay = min(5000, self._delay * 2)
            ws.deleteLater()

        def alive(*_):
            if self._socket is ws:
                self._waiting_pong = False

        ws.connected.connect(lambda: ws.sendTextMessage(encode("challenge", nonce=nonce)))
        ws.textMessageReceived.connect(receive)
        ws.pong.connect(alive)
        ws.disconnected.connect(lost)
        ws.errorOccurred.connect(lambda *_: ws.abort() if self._current is ws else None)
        timer.start(6000)
        ws.open(self.url)

    def _authenticate(self, ws, msg, nonce):
        instance = msg["instance"]
        challenge = f"{nonce}/{msg['nonce']}/{instance}"
        if msg["op"] != "hello" or not secrets.compare_digest(
            proof(self._key, "server-v1", challenge), msg["proof"]
        ):
            raise ValueError("Desktop pairing failed")
        if instance != self._instance:
            if self._instance is not None:
                self._finish_pending()
            self._seq = self._turn = 0
            self._seen = False
            self._instance = instance
        self._socket = ws
        signature = proof(self._key, "client-v1", f"{challenge}/{self._client}/{self._seq}")
        ws.sendTextMessage(encode("resume", client=self._client, seq=self._seq, proof=signature))

    def close(self):
        self.capture.disconnect_session()
        self.device_agent.disconnect_session()
        self._retry.stop()
        self._key = ""
        if self._current is not None:
            self._current.abort()
