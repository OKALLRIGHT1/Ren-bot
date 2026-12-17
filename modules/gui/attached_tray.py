"""Native UI for an independently managed brain (with optional remote HTTP controls)."""
from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any, Dict, Optional
import urllib.error
import urllib.request

from PySide6 import QtCore, QtGui, QtWidgets

import config
from core.process_lifecycle import (
    CORE_ALREADY_RUNNING_EXIT_CODE,
    RESTART_EXIT_CODE,
    background_python,
)
from core.single_instance import SingleInstanceLock
from modules.gui.app import QtChatTrayApp
from modules.gui.attached_chat import AttachedChat
from modules.gui.config import QtGuiConfig


def resolve_live2d_exe(root: Optional[Path] = None) -> Optional[Path]:
    """Resolve the local Live2D renderer executable path on the client machine."""
    candidates: list[Path] = []
    env_exe = os.environ.get("SUZU_LIVE2D_EXE", "").strip()
    if env_exe:
        candidates.append(Path(env_exe).expanduser())
    try:
        import client_config

        cfg_exe = str(client_config.effective().get("live2d_exe") or "").strip()
        if cfg_exe:
            candidates.append(Path(cfg_exe).expanduser())
    except Exception:
        pass
    for env_key in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env_key, "").strip()
        if base:
            candidates.append(Path(base) / "Live2D Suzu Enhanced" / "live2d-enhanced.exe")
            candidates.append(Path(base) / "Live2D-Suzu" / "live2d-enhanced.exe")
    base_root = Path(root).resolve() if root is not None else Path(__file__).resolve().parents[2]
    candidates.extend(
        [
            base_root / "frontend" / "live2d-enhanced.exe",
            base_root / "live2d-enhanced.exe",
            base_root / "bin" / "live2d-enhanced.exe",
            base_root.parent / "frontend" / "live2d-enhanced.exe",
            base_root.parent / "live2d-enhanced.exe",
        ]
    )
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def is_live2d_running() -> bool:
    """Return True if a local live2d-enhanced.exe process is already active."""
    try:
        import psutil

        return any(
            str(proc.info.get("name") or "").lower() == "live2d-enhanced.exe"
            for proc in psutil.process_iter(["name"])
        )
    except Exception:
        pass
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq live2d-enhanced.exe", "/FO", "CSV"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        ).stdout
        return "live2d-enhanced.exe" in out.lower()
    except Exception:
        return False


def launch_live2d_renderer(
    root: Optional[Path] = None,
    *,
    gui_http_url: str = "",
) -> Optional[subprocess.Popen]:
    """Spawn local live2d-enhanced.exe in renderer-only mode if not already running."""
    if is_live2d_running():
        return None
    exe = resolve_live2d_exe(root)
    if exe is None:
        return None
    env = os.environ.copy()
    env["SUZU_ROLE"] = "renderer"
    env["LIVE2D_ACTIVITY_ENABLED"] = "1"
    base_http = str(gui_http_url or "").strip().rstrip("/")
    if base_http:
        env["LIVE2D_ACTIVITY_ENDPOINT"] = f"{base_http}/gui/activity-ingest"
    kwargs: dict[str, object] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        return subprocess.Popen(
            [str(exe)],
            cwd=str(exe.parent),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            **kwargs,
        )
    except Exception:
        return None


class RemoteBrainBridge(QtCore.QObject):
    """Non-blocking loopback HTTP bridge for health, sedentary session, avatar, mode and costume."""

    statusUpdated = QtCore.Signal(dict)
    avatarUpdated = QtCore.Signal(object)
    actionCompleted = QtCore.Signal(bool, str)

    def __init__(self, base_http_url: str, cache_dir: Path, parent: Optional[QtCore.QObject] = None):
        super().__init__(parent)
        self._base = str(base_http_url or "").strip().rstrip("/")
        self._cache_dir = Path(cache_dir)
        self._cookies = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(self._cookies),
        )
        self._bootstrapped = False
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="remote-gui-http")
        self._closed = False
        self._health_snapshot: Dict[str, Any] = {}
        self._work_session: Dict[str, Any] = {}
        self._companion_state: Dict[str, Any] = {}
        self._last_avatar_key = ""

    def close(self) -> None:
        self._closed = True
        try:
            self._pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass

    def snapshot(self) -> Dict[str, Any]:
        return dict(self._health_snapshot)

    def get_current_work_session(self) -> Dict[str, Any]:
        return dict(self._work_session)

    @property
    def companion_state(self) -> Dict[str, Any]:
        return dict(self._companion_state)

    def _ensure_auth(self) -> None:
        if self._bootstrapped or not self._base:
            return
        req = urllib.request.Request(
            f"{self._base}/gui/auth/local-bootstrap",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self._opener.open(req, timeout=3.0) as resp:
            resp.read()
        self._bootstrapped = True

    def _request_json(
        self, path: str, *, method: str = "GET", payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        if not self._base:
            return {}
        for attempt in range(2):
            self._ensure_auth()
            body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8") if method == "POST" else None
            headers = {"Content-Type": "application/json"} if method == "POST" else {}
            req = urllib.request.Request(
                f"{self._base}{path}", data=body, headers=headers, method=method
            )
            try:
                with self._opener.open(req, timeout=4.0) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code == 401 and attempt == 0:
                    self._bootstrapped = False
                    continue
                raise
        return {}

    def refresh_status_async(self) -> None:
        if self._closed or not self._base:
            return
        self._pool.submit(self._fetch_status_worker)

    def _fetch_status_worker(self) -> None:
        if self._closed:
            return
        try:
            resp = self._request_json("/gui/runtime/status")
            data = resp.get("data") if isinstance(resp, dict) else None
            if isinstance(data, dict) and not self._closed:
                self._health_snapshot = {
                    "overall": data.get("overall") or "healthy",
                    "components": data.get("components") or {},
                }
                work = data.get("work_session")
                self._work_session = dict(work) if isinstance(work, dict) else {}
                comp = data.get("companion_state")
                self._companion_state = dict(comp) if isinstance(comp, dict) else {}
                self.statusUpdated.emit(data)
                avatar_key = (
                    f"{self._companion_state.get('character_id', '')}:"
                    f"{self._companion_state.get('current_costume', '')}"
                )
                if avatar_key != self._last_avatar_key:
                    self._last_avatar_key = avatar_key
                    self._fetch_avatar_worker()
        except Exception:
            pass

    def refresh_avatar_async(self) -> None:
        if self._closed or not self._base:
            return
        self._pool.submit(self._fetch_avatar_worker)

    def _fetch_avatar_worker(self) -> None:
        if self._closed:
            return
        try:
            resp = self._request_json("/gui/characters/badge/current")
            data = resp.get("data") if isinstance(resp, dict) else None
            if not isinstance(data, dict):
                return
            data_url = str(data.get("image_data_url") or "").strip()
            badge = data.get("badge") if isinstance(data.get("badge"), dict) else {}
            if data_url.startswith("data:image/") and ";base64," in data_url:
                header, b64 = data_url.split(";base64,", 1)
                ext = ".png"
                if "jpeg" in header or "jpg" in header:
                    ext = ".jpg"
                elif "webp" in header:
                    ext = ".webp"
                raw = base64.b64decode(b64)
                digest = hashlib.sha256(raw).hexdigest()[:16]
                self._cache_dir.mkdir(parents=True, exist_ok=True)
                img_path = self._cache_dir / f"avatar_{digest}{ext}"
                if not img_path.exists():
                    img_path.write_bytes(raw)
                avatar_payload: Any = dict(badge) if badge else {}
                if isinstance(avatar_payload, dict) and avatar_payload:
                    avatar_payload["path"] = str(img_path)
                else:
                    avatar_payload = str(img_path)
                if not self._closed:
                    self.avatarUpdated.emit(avatar_payload)
        except Exception:
            pass

    def send_companion_action_async(self, payload: Dict[str, Any], ok_message: str = "") -> None:
        if self._closed or not self._base:
            self.actionCompleted.emit(False, "远程控制通道未就绪。")
            return
        self._pool.submit(self._companion_action_worker, dict(payload), ok_message)

    def _companion_action_worker(self, payload: Dict[str, Any], ok_message: str) -> None:
        if self._closed:
            return
        try:
            resp = self._request_json("/gui/runtime/companion", method="POST", payload=payload)
            if isinstance(resp, dict) and resp.get("ok"):
                data = resp.get("data")
                if isinstance(data, dict):
                    self._health_snapshot = {
                        "overall": data.get("overall") or "healthy",
                        "components": data.get("components") or {},
                    }
                    work = data.get("work_session")
                    self._work_session = dict(work) if isinstance(work, dict) else {}
                    comp = data.get("companion_state")
                    self._companion_state = dict(comp) if isinstance(comp, dict) else {}
                    self.statusUpdated.emit(data)
                if payload.get("action") == "costume":
                    self._last_avatar_key = ""
                    self._fetch_avatar_worker()
                msg = str(resp.get("message") or ok_message or "").strip()
                self.actionCompleted.emit(True, msg)
            else:
                err = str((resp or {}).get("error") or "操作失败")
                self.actionCompleted.emit(False, f"远程操作失败：{err}")
        except Exception as exc:
            self.actionCompleted.emit(False, f"远程操作失败：{exc}")

    def send_runtime_control_async(self, action: str, ok_message: str = "") -> None:
        if self._closed or not self._base:
            self.actionCompleted.emit(False, "远程控制通道未就绪。")
            return
        self._pool.submit(self._runtime_control_worker, str(action or "").strip().lower(), ok_message)

    def _runtime_control_worker(self, action: str, ok_message: str) -> None:
        if self._closed:
            return
        try:
            resp = self._request_json(
                "/gui/runtime/control",
                method="POST",
                payload={"action": action},
            )
            if isinstance(resp, dict) and resp.get("ok"):
                self.actionCompleted.emit(True, ok_message or f"已发送远程指令：{action}")
            else:
                err = str((resp or {}).get("error") or "操作失败")
                self.actionCompleted.emit(False, f"远程大脑控制失败：{err}")
        except Exception as exc:
            self.actionCompleted.emit(False, f"远程大脑控制失败：{exc}")


class LocalClientVoiceBridge(QtCore.QObject):
    """Run local microphone ASR on the client PC and forward recognized text to remote chat."""

    recognized = QtCore.Signal(str)
    statusNotice = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtCore.QObject] = None):
        super().__init__(parent)
        self._sensor = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._running = False

    @property
    def running(self) -> bool:
        return bool(self._sensor is not None and getattr(self._sensor, "running", False))

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is not None and self._loop.is_running():
            return self._loop
        ready = threading.Event()
        holder: dict[str, asyncio.AbstractEventLoop] = {}

        def _worker() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            holder["loop"] = loop
            ready.set()
            try:
                loop.run_forever()
            finally:
                loop.close()

        self._thread = threading.Thread(target=_worker, daemon=True, name="client-voice-asr")
        self._thread.start()
        ready.wait(timeout=3.0)
        self._loop = holder.get("loop")
        if self._loop is None:
            raise RuntimeError("client voice loop failed to start")
        return self._loop

    def _ensure_sensor(self):
        if self._sensor is not None:
            return self._sensor
        from modules.asr.adapter import build_voice_sensor

        bridge = self

        class _ForwardChatService:
            async def process(self, text: str, ctx: Optional[Dict[str, Any]] = None) -> None:
                del ctx
                cleaned = str(text or "").strip()
                if cleaned:
                    bridge.recognized.emit(cleaned)

        sensor = build_voice_sensor(_ForwardChatService())
        if sensor is None:
            raise RuntimeError("本地 ASR 语音模型未就绪（检查 sherpa_model 目录）")
        self._sensor = sensor
        return sensor

    def set_enabled(self, enabled: bool) -> bool:
        with self._lock:
            want = bool(enabled)
            if want:
                sensor = self._ensure_sensor()
                loop = self._ensure_loop()
                sensor.start(loop, capture=True)
                self._running = True
                return True
            if self._sensor is not None:
                try:
                    self._sensor.stop()
                except Exception:
                    pass
            self._running = False
            return False

    def start_ptt(self) -> None:
        with self._lock:
            sensor = self._ensure_sensor()
            loop = self._ensure_loop()
            if not getattr(sensor, "running", False):
                sensor.start(loop, capture=True)
            sensor.start_ptt()

    def stop_ptt(self) -> None:
        with self._lock:
            if self._sensor is not None:
                try:
                    self._sensor.stop_ptt()
                except Exception:
                    pass

    def close(self) -> None:
        with self._lock:
            if self._sensor is not None:
                try:
                    self._sensor.stop()
                except Exception:
                    pass
                self._sensor = None
            if self._loop is not None and self._loop.is_running():
                try:
                    self._loop.call_soon_threadsafe(self._loop.stop)
                except Exception:
                    pass
            self._loop = None
            self._running = False


class AttachedTray(QtChatTrayApp):
    """Keep native gestures and history. Uses loopback HTTP bridge when available."""

    def __init__(
        self,
        chat,
        *,
        root: Optional[Path] = None,
        launch_live2d: bool = False,
        webui_url: str = "",
        gui_http_url: str = "",
    ):
        self._peer_name = ""
        self._root = Path(root).resolve() if root is not None else Path(__file__).resolve().parents[2]
        self._webui_url = str(webui_url or "").strip()
        self._gui_http_url = str(gui_http_url or "").strip().rstrip("/")
        self._live2d_proc: Optional[subprocess.Popen] = None
        self._remote_avatar_data: Any = None
        self._remote_costumes: list[str] = []
        self._remote_current_costume: str = ""
        self._remote_qq_voice: bool = False
        self._remote_qq_voice_prob: int = 5
        self._remote_device_routing: Dict[str, Any] = {}
        self._restart_requested: bool = False
        self._remote_bridge: Optional[RemoteBrainBridge] = None
        self._voice_bridge: Optional[LocalClientVoiceBridge] = None
        if self._gui_http_url:
            self._remote_bridge = RemoteBrainBridge(
                self._gui_http_url,
                self._root / "data" / "remote_avatar_cache",
            )
            self._voice_bridge = LocalClientVoiceBridge()

        super().__init__(
            chat=chat,
            runtime_health=self._remote_bridge,
            cfg=QtGuiConfig(title="Live2D-Suzu · 远程大脑"),
            on_mode_preset=self._remote_apply_mode if self._remote_bridge else None,
            on_dnd_changed=self._remote_toggle_dnd if self._remote_bridge else None,
            on_tts_toggle_callback=self._remote_toggle_tts if self._remote_bridge else None,
            on_voice_toggle_callback=self._client_toggle_voice if self._voice_bridge else None,
            on_ptt_start_callback=self._client_ptt_start if self._voice_bridge else None,
            on_ptt_stop_callback=self._client_ptt_stop if self._voice_bridge else None,
            on_costume_callback=self._remote_change_costume if self._remote_bridge else None,
        )

        if self._remote_bridge is not None:
            self.set_screen_sensor(self._remote_bridge)
            self._btn_settings.setToolTip("打开 Web 控制台" if self._webui_url else "连接信息")
            self._dot.setToolTip("运行健康状态（点击查看详情）")
            self._btn_voice.setText("🔇")
            self._btn_voice.setToolTip("本机麦克风语音输入（当前：关闭）")
            if self._voice_bridge is not None:
                self._voice_bridge.recognized.connect(self._on_client_voice_recognized)
            self._remote_bridge.statusUpdated.connect(self._on_remote_status_updated)
            self._remote_bridge.avatarUpdated.connect(self._on_remote_avatar_updated)
            self._remote_bridge.actionCompleted.connect(self._on_remote_action_completed)
            self._runtime_health_timer.timeout.connect(self._remote_bridge.refresh_status_async)
            self._work_session_timer.timeout.connect(self._remote_bridge.refresh_status_async)
            self._remote_bridge.refresh_status_async()
        else:
            self._btn_settings.setToolTip("连接信息")
            self._dot.setToolTip("连接信息")
            for button in (
                self._btn_voice,
                self._btn_tts,
                self._btn_dnd,
                self._btn_costume,
                self._btn_mode,
                self._btn_runtime_health,
            ):
                button.hide()
            self._runtime_health_timer.stop()
            self._work_session_timer.stop()

        chat.control.connect(self._session_state)
        chat.failed.connect(self._submission_failed)
        self.set_status("离线，等待大脑…")
        if launch_live2d:
            self._ensure_live2d_started()

    def _on_remote_status_updated(self, data: Dict[str, Any]) -> None:
        comp = data.get("companion_state") if isinstance(data, dict) else None
        routing = data.get("device_routing") if isinstance(data, dict) else None
        if isinstance(routing, dict):
            self._remote_device_routing = dict(routing)
        if isinstance(comp, dict):
            if comp.get("character_name"):
                self._peer_name = str(comp["character_name"])
            config.DND_MODE = bool(comp.get("dnd", False))
            config.TTS_ENABLED = bool(comp.get("tts", False))
            self._remote_qq_voice = bool(comp.get("qq_voice", False))
            try:
                self._remote_qq_voice_prob = int(comp.get("qq_voice_probability", 5) or 0)
            except Exception:
                self._remote_qq_voice_prob = 5
            agent = getattr(self._chat, "device_agent", None)
            if agent is not None:
                agent.set_dnd(config.DND_MODE)
            self._remote_current_costume = str(comp.get("current_costume") or "").strip()
            costumes = comp.get("costumes")
            self._remote_costumes = list(costumes) if isinstance(costumes, list) else []
            self._sync_mode_status_buttons(notify=False)
            self._refresh_character_status()
            self._refresh_companion_summary()
        self.refresh_runtime_health_status()
        self.refresh_work_session_status()

    def _on_remote_avatar_updated(self, avatar_data: Any) -> None:
        self._remote_avatar_data = avatar_data
        self._sync_transcript_identity()

    def _on_remote_action_completed(self, ok: bool, message: str) -> None:
        if message:
            self.append("system", message)

    def _remote_apply_mode(self, name: str) -> str:
        if not self._remote_bridge:
            return "远程控制未就绪"
        self._remote_bridge.send_companion_action_async({"action": "mode", "mode": name})
        return f"正在切换模式：{name}…"

    def _remote_toggle_dnd(self, enabled: bool) -> None:
        if not self._remote_bridge:
            return
        config.DND_MODE = bool(enabled)
        agent = getattr(self._chat, "device_agent", None)
        if agent is not None:
            agent.set_dnd(bool(enabled))
        self._remote_bridge.send_companion_action_async(
            {"action": "dnd", "enabled": bool(enabled)},
            ok_message="已开启勿扰模式" if enabled else "已关闭勿扰模式",
        )

    def _remote_set_device_target(self, target: str) -> None:
        if not self._remote_bridge:
            self.append("system", "远程控制通道未就绪，无法切换默认设备。")
            return
        self._remote_bridge.send_companion_action_async(
            {"action": "device_target", "target": str(target)},
        )

    def _remote_quick_metrics(self, target: str = "") -> None:
        if not self._remote_bridge:
            self.append("system", "远程控制通道未就绪，无法查询硬件状态。")
            return
        try:
            self._win.show()
            self._win.raise_()
            self._win.activateWindow()
        except Exception:
            pass
        self._remote_bridge.send_companion_action_async(
            {"action": "device_metrics", "target": str(target or "")},
        )

    def _quick_send_prompt(self, prompt: str) -> None:
        text = str(prompt or "").strip()
        if not text:
            return
        try:
            self._win.show()
            self._win.raise_()
            self._win.activateWindow()
        except Exception:
            pass
        self._bridge.sig_send_text.emit(text)

    def _toggle_client_device_perm(self, checked: bool) -> None:
        agent = getattr(self._chat, "device_agent", None)
        if agent is None:
            return
        enabled = agent.set_device_enabled(bool(checked))
        self.append(
            "system",
            "已开启本机硬件监控与控制授权（已持久化保存）。"
            if enabled
            else "已关闭本机硬件监控与控制授权（已持久化保存）。",
        )
        if self._remote_bridge is not None:
            QtCore.QTimer.singleShot(300, self._remote_bridge.refresh_status_async)

    def _toggle_client_screen_perm(self, checked: bool) -> None:
        agent = getattr(self._chat, "device_agent", None)
        if agent is None:
            return
        enabled = agent.set_screen_enabled(bool(checked))
        self.append(
            "system",
            "已开启本机远程主动截屏授权（已持久化保存，锁屏/勿扰自动跳过）。"
            if enabled
            else "已关闭本机远程主动截屏授权（已持久化保存）。",
        )
        if self._remote_bridge is not None:
            QtCore.QTimer.singleShot(300, self._remote_bridge.refresh_status_async)

    def _remote_toggle_tts(self, enabled: bool) -> None:
        if not self._remote_bridge:
            return
        config.TTS_ENABLED = bool(enabled)
        self._remote_bridge.send_companion_action_async(
            {"action": "tts", "enabled": bool(enabled)},
            ok_message=(
                "已开启桌面 Live2D 语音（QQ 线上语音独立控制）"
                if enabled
                else "已静音桌面 Live2D 语音（不影响 QQ 线上语音）"
            ),
        )

    def _remote_toggle_qq_voice(self, enabled: bool) -> None:
        if not self._remote_bridge:
            return
        self._remote_qq_voice = bool(enabled)
        self._remote_bridge.send_companion_action_async(
            {"action": "qq_voice", "enabled": bool(enabled)},
        )

    def _client_toggle_voice(self, enabled: bool) -> None:
        if self._voice_bridge is None:
            return
        try:
            active = self._voice_bridge.set_enabled(bool(enabled))
            config.VOICE_SENSOR_ENABLED = active
            self._btn_voice.setText("🎙️" if active else "🔇")
            self._btn_voice.setToolTip(
                "本机麦克风语音输入（当前：开启 - 监听中）"
                if active
                else "本机麦克风语音输入（当前：关闭）"
            )
            self.append("system", "已开启本机麦克风语音输入" if active else "已关闭本机麦克风语音输入")
        except Exception as exc:
            config.VOICE_SENSOR_ENABLED = False
            self._btn_voice.setText("🔇")
            self.append("system", f"语音输入启动失败：{exc}")

    def _client_ptt_start(self) -> None:
        if self._voice_bridge is None:
            return
        try:
            self._voice_bridge.start_ptt()
        except Exception as exc:
            self.append("system", f"按键说话启动失败：{exc}")

    def _client_ptt_stop(self) -> None:
        if self._voice_bridge is None:
            return
        self._voice_bridge.stop_ptt()

    def _on_client_voice_recognized(self, text: str) -> None:
        cleaned = str(text or "").strip()
        if cleaned:
            self._bridge.sig_send_text.emit(cleaned)

    def _remote_change_costume(self, costume_name: str) -> None:
        if not self._remote_bridge:
            return
        self._remote_bridge.send_companion_action_async(
            {"action": "costume", "costume": str(costume_name)},
            ok_message=f"已切换服装：{costume_name}",
        )

    def _on_quick_costume_clicked(self):
        if self._remote_bridge is None:
            return
        menu = QtWidgets.QMenu(self._win)
        if not self._remote_costumes:
            empty = menu.addAction("（当前角色暂无可切换服装）")
            empty.setEnabled(False)
        else:
            for name in self._remote_costumes:
                label = f"✓ {name}" if name == self._remote_current_costume else name
                act = menu.addAction(label)
                act.triggered.connect(
                    lambda _checked=False, target=name: self._remote_change_costume(target)
                )
        anchor = self._btn_costume if not self._btn_costume.isHidden() else self._btn_more
        pos = (
            anchor.mapToGlobal(QtCore.QPoint(0, anchor.height()))
            if hasattr(anchor, "mapToGlobal")
            else QtGui.QCursor.pos()
        )
        menu.exec(pos)
        menu.deleteLater()

    def _ensure_live2d_started(self, *, notify: bool = False) -> None:
        if self._live2d_proc is not None and self._live2d_proc.poll() is None:
            if notify:
                self.append("system", "Live2D 桌宠已在运行中。")
            return
        if is_live2d_running():
            if notify:
                self.append("system", "检测到本机已有 Live2D 桌宠在运行，未重复启动。")
            return
        proc = launch_live2d_renderer(self._root, gui_http_url=self._gui_http_url)
        if proc is not None:
            self._live2d_proc = proc
            if self._remote_bridge is not None:
                # Live2D renderer typically finishes booting & WS handshake in 4-10s;
                # refresh status promptly so the health dot turns green without waiting 30s.
                QtCore.QTimer.singleShot(4500, self._remote_bridge.refresh_status_async)
                QtCore.QTimer.singleShot(10000, self._remote_bridge.refresh_status_async)
            if notify:
                self.append("system", "已启动本机 Live2D 桌宠（渲染模式）。")
        elif notify:
            self.append("system", "未找到 live2d-enhanced.exe，请检查 SUZU_LIVE2D_EXE 或 client_settings.json。")

    def _stop_owned_live2d(self, *, keep_live2d: bool = False) -> None:
        if self._voice_bridge is not None:
            self._voice_bridge.close()
        if self._remote_bridge is not None:
            self._remote_bridge.close()
        proc = self._live2d_proc
        self._live2d_proc = None
        if keep_live2d or proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _request_client_restart(self) -> None:
        self._restart_requested = True
        self.append("system", "正在重启本机客户端（Live2D 桌宠与远程大脑保持运行）…")
        QtCore.QTimer.singleShot(0, self._quit)

    def _request_remote_brain_restart(self) -> None:
        if self._remote_bridge is None:
            self.append("system", "远程控制通道未就绪，无法重启远程大脑。")
            return
        answer = QtWidgets.QMessageBox.question(
            self._win,
            "重启远程大脑",
            "确定要重启远程大脑进程吗？\n\n重启期间会短暂断开约 5–10 秒，随后本机客户端与 Live2D 会自动重连。",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if answer != QtWidgets.QMessageBox.Yes:
            return
        self._remote_bridge.send_runtime_control_async(
            "restart",
            ok_message="已向远程大脑发送重启指令，连接将在数秒后自动恢复…",
        )

    def _open_remote_webui(self) -> None:
        if not self._webui_url:
            return
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(self._webui_url))

    def _session_state(self, msg):
        if msg["op"] == "online":
            self._peer_name = str(msg["character"].get("name") or "助手")
            self._refresh_character_status()
            if self._remote_bridge is not None:
                self._remote_bridge.refresh_status_async()
                self._remote_bridge.refresh_avatar_async()

    def _submission_failed(self, text, uncertain):
        if text and not self._input.toPlainText():
            self._input.setPlainText(text)
        self.set_status("Idle")
        self.append("system", "结果未确认，未自动重发。" if uncertain else "大脑未接受这次操作。")

    def _refresh_character_status(self):
        costume_suffix = (
            f" · {self._remote_current_costume}" if self._remote_current_costume else ""
        )
        self._character_full_text = f"远程大脑 · {self._peer_name or '等待连接'}{costume_suffix}"
        if getattr(getattr(self, "_chat", None), "capture", None) and self._chat.capture.enabled:
            self._character_full_text += " · 视觉已授权"
        self._lbl_character.setText(self._character_full_text)
        self._sync_transcript_identity()

    def _sync_transcript_identity(self):
        if hasattr(self, "_history"):
            avatar = self._remote_avatar_data
            if not avatar:
                fallback = self._root / "assets" / "avatar.png"
                if fallback.is_file():
                    avatar = str(fallback)
            self._history.set_assistant_identity(self._peer_name or "助手", avatar)

    def _refresh_companion_summary(self, status_text=None):
        if hasattr(self, "_input"):
            self._input.setPlaceholderText("发送给远程大脑…" if self._chat.connected else "离线时可以继续编辑草稿…")

    def _adapt_panel_for_width(self, width):
        super()._adapt_panel_for_width(width)
        if self._remote_bridge is None:
            self._btn_mode.hide()
            self._lbl_work_session.hide()

    def _maybe_hint_setup(self):
        # Model configuration belongs to the brain.
        pass

    def _toggle_capture(self, checked):
        capture = self._chat.capture
        if checked:
            answer = QtWidgets.QMessageBox.question(
                self._win, "允许本次运行期间视觉查岗？",
                f"允许这台电脑（{capture.host}）在长时间停留时截取当前前台窗口？\n\n"
                "画面将发送至配对大脑，并可能交给外部视觉模型分析。窗口可能包含私人信息。"
                "锁屏、勿扰或检测到敏感窗口时跳过。\n\n"
                "只在本次 Qt 运行期间有效，断线重连后继续。可随时在此取消。",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No,
            )
            if answer != QtWidgets.QMessageBox.Yes:
                return
        enabled = capture.set_enabled(checked)
        if checked and not enabled:
            QtWidgets.QMessageBox.information(self._win, "视觉查岗", "当前连接不可用，请重连后再试。")
        self._refresh_character_status()

    def _show_connection_info(self):
        state = "已连接" if self._chat.connected else "离线，正在自动重连"
        webui_note = (
            f"\nWeb 控制台：{self._webui_url}\n"
            if self._webui_url
            else "\n请在大脑所在电脑或通过 Web 控制台管理模型和记忆。\n"
        )
        agent = getattr(self._chat, "device_agent", None)
        routing = self._remote_device_routing or {}
        target_label = str(routing.get("default_target_label") or "自动（优先主电脑）")
        device_perm = "已开启" if (agent and agent.device_enabled) else "已关闭"
        screen_perm = "已开启" if (agent and agent.screen_enabled) else "已关闭"
        QtWidgets.QMessageBox.information(
            self._win, "独立大脑连接",
            f"{state}  ·  127.0.0.1:{self._chat.url.port()}\n"
            f"{webui_note}\n"
            f"默认设备目标：{target_label}\n"
            f"本机设备代理：硬件与控制 {device_perm}  /  远程主动截屏 {screen_perm}（持久化）\n"
            f"视觉查岗  {'本次运行已授权' if self._chat.capture.enabled else '未授权'}"
            f"（{'设备匹配' if self._chat.capture.supported else '等待匹配的配对连接'}）\n"
            "支持文字聊天、停止生成、新话题、运行健康、久坐计时、模式与换装、跨机硬件与截图调用。退出此客户端后，大脑仍会运行。\n\n"
            "连接失败时，请核对大脑进程、SSH 隧道、配对文件和其他已连接的 Qt 客户端。",
        )

    def _on_settings_clicked(self):
        if self._webui_url:
            self._open_remote_webui()
            return
        self._show_connection_info()

    def _on_runtime_health_clicked(self):
        if self._remote_bridge is not None:
            self._remote_bridge.refresh_status_async()
            super()._on_runtime_health_clicked()
            return
        self._show_connection_info()

    def _actions(self, menu):
        if self._webui_url:
            menu.addAction("🌐 打开 Web 控制台", self._open_remote_webui)
        if self._remote_bridge is not None:
            menu.addAction("🩺 运行健康中心", self._on_runtime_health_clicked)
            tts_menu = menu.addMenu("🔊 语音开关（桌面 / QQ 独立）")
            act_desk_tts = tts_menu.addAction("🔊 桌面 Live2D 语音")
            act_desk_tts.setCheckable(True)
            act_desk_tts.setChecked(bool(config.TTS_ENABLED))
            act_desk_tts.triggered.connect(self._remote_toggle_tts)
            act_qq_tts = tts_menu.addAction(
                f"🐧 QQ 线上语音回复（{self._remote_qq_voice_prob}%）"
            )
            act_qq_tts.setCheckable(True)
            act_qq_tts.setChecked(bool(self._remote_qq_voice))
            act_qq_tts.triggered.connect(self._remote_toggle_qq_voice)
            if self._webui_url:
                tts_menu.addSeparator()
                tts_menu.addAction("🎛️ 在 Web 控制台配置 TTS 模型", self._open_remote_webui)
            if self._remote_costumes:
                sub = menu.addMenu("👗 切换服装")
                for name in self._remote_costumes:
                    label = f"✓ {name}" if name == self._remote_current_costume else name
                    act = sub.addAction(label)
                    act.triggered.connect(
                        lambda _checked=False, target=name: self._remote_change_costume(target)
                    )
        menu.addAction("🎭 启动 Live2D 桌宠", lambda: self._ensure_live2d_started(notify=True))
        device_menu = menu.addMenu("🖥️ 默认设备与快捷调用")
        routing = self._remote_device_routing or {}
        current_target = str(routing.get("default_target") or "auto").strip().lower()
        agent = getattr(self._chat, "device_agent", None)
        client_host = str(
            routing.get("client_host")
            or (agent.display_host if agent is not None else "主电脑")
        ).strip()
        brain_host = str(routing.get("brain_host") or "小主机").strip()
        status_header = device_menu.addAction(
            f"当前默认：{routing.get('default_target_label') or '自动（优先主电脑）'}"
        )
        status_header.setEnabled(False)
        if self._remote_bridge is not None:
            for key, label in (
                ("auto", f"自动（{client_host} 在线优先，离线切小主机）"),
                ("client", f"主电脑（{client_host}）"),
                ("brain", f"小主机（{brain_host}）"),
            ):
                act = device_menu.addAction(label)
                act.setCheckable(True)
                act.setChecked(current_target == key)
                act.triggered.connect(
                    lambda _checked=False, target=key: self._remote_set_device_target(target)
                )
        if agent is not None:
            device_menu.addSeparator()
            act_dev = device_menu.addAction("允许读取本机硬件与控制（音量/亮度/锁屏）")
            act_dev.setCheckable(True)
            act_dev.setChecked(agent.device_enabled)
            act_dev.triggered.connect(self._toggle_client_device_perm)
            act_scr = device_menu.addAction("允许远程主动截屏（锁屏/勿扰自动跳过）")
            act_scr.setCheckable(True)
            act_scr.setChecked(agent.screen_enabled)
            act_scr.triggered.connect(self._toggle_client_screen_perm)
        if self._remote_bridge is not None:
            device_menu.addSeparator()
            device_menu.addAction(
                "📊 查看默认电脑硬件状态", lambda: self._remote_quick_metrics("")
            )
            device_menu.addAction(
                f"🖥️ 查看主电脑硬件（{client_host}）",
                lambda: self._remote_quick_metrics("client"),
            )
            device_menu.addAction(
                f"📦 查看小主机硬件（{brain_host}）",
                lambda: self._remote_quick_metrics("brain"),
            )
        device_menu.addSeparator()
        device_menu.addAction(
            "📸 截屏让助手看默认电脑",
            lambda: self._quick_send_prompt("帮我看看当前屏幕"),
        )
        device_menu.addAction(
            f"📸 截屏让助手看主电脑（{client_host}）",
            lambda: self._quick_send_prompt("帮我看看主电脑屏幕"),
        )
        device_menu.addAction(
            f"📸 截屏让助手看小主机（{brain_host}）",
            lambda: self._quick_send_prompt("帮我看看小主机屏幕"),
        )
        capture = self._chat.capture
        action = menu.addAction("允许视觉查岗（本次运行）")
        action.setCheckable(True)
        action.setChecked(capture.enabled)
        action.setEnabled(capture.enabled or (capture.supported and self._chat.connected))
        action.triggered.connect(self._toggle_capture)
        menu.addAction("连接信息", self._show_connection_info)
        if not self._chat.connected:
            menu.addAction("立即重连", self._chat.connect_brain)
        menu.addAction("🔄 重启客户端", self._request_client_restart)
        if self._remote_bridge is not None:
            menu.addAction("🧠 重启远程大脑", self._request_remote_brain_restart)
        menu.addAction("新话题", self._on_new_topic)
        position = menu.addAction("独立记住聊天窗口位置")
        position.setCheckable(True)
        position.setChecked(self._win.prefs.value("independent_position", False, type=bool))
        position.toggled.connect(lambda v: self._win.prefs.setValue("independent_position", v))

    def _refresh_tray_menu(self):
        menu = self._tray_menu
        menu.clear()
        menu.addAction("显示/隐藏遥控窗", self.toggle_show_hide)
        self._actions(menu)
        menu.addSeparator()
        menu.addAction("退出客户端", lambda: QtCore.QTimer.singleShot(0, self._quit))

    def _show_more_menu(self):
        menu = QtWidgets.QMenu(self._btn_more)
        self._actions(menu)
        menu.exec(self._btn_more.mapToGlobal(self._btn_more.rect().bottomLeft()))
        menu.deleteLater()

    def _show_costume_menu_from_ball(self, pos):
        menu = QtWidgets.QMenu(self._ball_btn)
        self._actions(menu)
        menu.exec(self._ball_btn.mapToGlobal(pos))
        menu.deleteLater()


def run_attached_qt(
    root,
    port,
    key,
    *,
    launch_live2d: bool = False,
    webui_url: str = "",
    gui_http_url: str = "",
):
    lock = SingleInstanceLock(root, "split_qt")
    acquired = lock.acquire()
    if not acquired:
        # Allow a brief handoff window right after a client self-restart.
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            time.sleep(0.15)
            if lock.acquire():
                acquired = True
                break
    if not acquired:
        print("当前项目目录已有 Qt 托盘在运行，请从托盘退出或改用独立副本目录。", flush=True)
        return CORE_ALREADY_RUNNING_EXIT_CODE
    restart_requested = False
    rc = 0
    try:
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        chat = AttachedChat(port, key)
        ui = None
        try:
            ui = AttachedTray(
                chat,
                root=root,
                launch_live2d=launch_live2d,
                webui_url=webui_url,
                gui_http_url=gui_http_url,
            )
            chat.connect_brain()
            rc = ui.run()
            restart_requested = bool(getattr(ui, "_restart_requested", False))
        finally:
            if ui is not None:
                ui._stop_owned_live2d(keep_live2d=restart_requested)
            chat.close()
    finally:
        lock.release()

    if restart_requested:
        if os.environ.get("SUZU_CLIENT_SUPERVISED") == "1":
            return RESTART_EXIT_CODE
        executable = os.environ.get("SUZU_PYTHON") or sys.executable
        if not os.path.isfile(executable):
            executable = sys.executable
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        subprocess.Popen(
            [background_python(executable), *sys.argv],
            cwd=str(Path(root).resolve()),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
            start_new_session=os.name != "nt",
        )
        return 0
    return rc
