"""Global device routing policy for cross-PC metrics, controls, and screenshots.

Supports a single persisted global default target (`auto` | `client` | `brain`)
plus per-request natural-language overrides (e.g. "看看小主机内存" / "截主电脑屏幕").
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import platform
import re
import threading
from typing import Any, Dict, Optional

from modules.paths import data_path
from modules.vision.device_policy import independent_brain


VALID_TARGETS = ("auto", "client", "brain")

TARGET_LABELS = {
    "auto": "自动（优先主电脑）",
    "client": "主电脑",
    "brain": "小主机",
}

_BRAIN_HINTS = (
    "小主机",
    "迷你主机",
    "mini主机",
    "大脑电脑",
    "大脑主机",
    "大脑那台",
    "大脑机器",
    "小电脑",
    "服务器",
    "服务端",
)

_CLIENT_HINTS = (
    "主电脑",
    "台式机",
    "桌面电脑",
    "桌面机",
    "本地电脑",
    "我的电脑",
    "这台电脑",
    "客户端电脑",
    "客户端",
)

_LOCK = threading.RLock()
_ACTIVE_BRIDGE: Any = None


@dataclass(frozen=True)
class DeviceResolution:
    target: str  # "client" | "brain"
    host_label: str
    error: str = ""
    fallback_note: str = ""
    bridge: Any = None


def _config_file() -> Path:
    return Path(data_path("device_routing.json"))


def normalize_target(value: Any, *, default: str = "auto") -> str:
    raw = str(value or "").strip().lower()
    if raw in {"auto", "自动", "default"}:
        return "auto"
    if raw in {"client", "main", "pc", "main_pc", "desktop", "主电脑", "客户端"}:
        return "client"
    if raw in {"brain", "server", "mini", "local", "小主机", "大脑"}:
        return "brain"
    return default


def get_default_device_target() -> str:
    path = _config_file()
    with _LOCK:
        try:
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return normalize_target(data.get("default_target"), default="auto")
        except Exception:
            pass
    return "auto"


def set_default_device_target(target: str) -> str:
    normalized = normalize_target(target, default="")
    if normalized not in VALID_TARGETS:
        raise ValueError(f"invalid device target: {target}")
    path = _config_file()
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"default_target": normalized}
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    return normalized


def register_device_bridge(bridge: Any) -> None:
    global _ACTIVE_BRIDGE
    with _LOCK:
        _ACTIVE_BRIDGE = bridge


def unregister_device_bridge(bridge: Any) -> None:
    global _ACTIVE_BRIDGE
    with _LOCK:
        if _ACTIVE_BRIDGE is bridge:
            _ACTIVE_BRIDGE = None


def get_device_bridge() -> Any:
    with _LOCK:
        return _ACTIVE_BRIDGE


def parse_device_override(*texts: Any) -> Optional[str]:
    """Detect explicit per-request target device override from user text or tool args."""
    combined = " ".join(str(t or "") for t in texts if t).strip()
    if not combined:
        return None
    lowered = combined.lower()

    explicit = re.search(r"\b(?:device|target)\s*[:=]\s*(auto|client|brain|main)\b", lowered)
    if explicit:
        val = normalize_target(explicit.group(1), default="")
        return val if val in {"client", "brain"} else None

    # Dynamically honor configured client hostname and local brain hostname.
    configured_client = os.getenv("SUZU_VISION_CLIENT_HOST", "").strip().lower()
    local_brain = platform.node().strip().lower()
    if local_brain and local_brain in lowered and local_brain != configured_client:
        return "brain"
    if configured_client and configured_client in lowered:
        return "client"

    # Check brain hints BEFORE client hints so "小主机" doesn't collide with generic "主机".
    if any(hint in lowered for hint in _BRAIN_HINTS):
        return "brain"
    if any(hint in lowered for hint in _CLIENT_HINTS):
        return "client"
    return None


def _bridge_capabilities(bridge: Any) -> Dict[str, Any]:
    if bridge is None:
        return {
            "connected": False,
            "host": "",
            "metrics": False,
            "control": False,
            "screen": False,
        }
    getter = getattr(bridge, "device_capabilities", None)
    if callable(getter):
        try:
            info = getter()
            if isinstance(info, dict):
                return info
        except Exception:
            pass
    return {
        "connected": bool(getattr(bridge, "connected", False)),
        "host": str(getattr(bridge, "device_host", "") or ""),
        "metrics": False,
        "control": False,
        "screen": False,
    }


def _client_label(caps: Dict[str, Any]) -> str:
    host = str(caps.get("host") or os.getenv("SUZU_VISION_CLIENT_HOST", "")).strip()
    return f"主电脑 · {host}" if host else "主电脑"


def _brain_label() -> str:
    host = platform.node()
    if independent_brain():
        return f"小主机 · {host}" if host else "小主机"
    return f"本机 · {host}" if host else "本机"


def resolve_device_target(
    override: Optional[str] = None,
    *,
    capability: str = "metrics",
) -> DeviceResolution:
    """Resolve whether to run on the paired client PC or the brain host.

    capability: "metrics" | "control" | "screen"
    """
    cap_key = capability if capability in {"metrics", "control", "screen"} else "metrics"
    bridge = get_device_bridge()
    caps = _bridge_capabilities(bridge)
    connected = bool(caps.get("connected"))
    permitted = bool(connected and caps.get(cap_key))

    wanted = override if override in {"client", "brain"} else get_default_device_target()
    client_name = _client_label(caps)
    brain_name = _brain_label()

    # Non-independent single-machine mode: run locally unless explicitly paired.
    if not independent_brain() and not connected:
        return DeviceResolution(target="brain", host_label=brain_name, bridge=None)

    if wanted == "brain":
        return DeviceResolution(target="brain", host_label=brain_name, bridge=bridge)

    if wanted == "client":
        if permitted:
            return DeviceResolution(target="client", host_label=client_name, bridge=bridge)
        if not connected:
            return DeviceResolution(
                target="client",
                host_label=client_name,
                error="主电脑客户端当前未连接或已关机，无法操作主电脑。如需查看小主机，可直接说“看看小主机”或在客户端/WebUI切换默认设备。",
                bridge=bridge,
            )
        perm_label = "远程主动截屏" if cap_key == "screen" else "本机硬件与控制"
        return DeviceResolution(
            target="client",
            host_label=client_name,
            error=f"主电脑客户端已连接，但尚未开启「{perm_label}」授权（可在主电脑托盘右键或 `...` 菜单开启）。",
            bridge=bridge,
        )

    # wanted == "auto"
    if permitted:
        return DeviceResolution(target="client", host_label=client_name, bridge=bridge)
    reason = (
        "主电脑客户端未开启该项授权"
        if connected
        else "主电脑客户端当前离线"
    )
    return DeviceResolution(
        target="brain",
        host_label=brain_name,
        fallback_note=f"{reason}，已自动回退到{brain_name}",
        bridge=bridge,
    )


def get_device_routing_status() -> Dict[str, Any]:
    bridge = get_device_bridge()
    caps = _bridge_capabilities(bridge)
    default_target = get_default_device_target()
    metrics_res = resolve_device_target(capability="metrics")
    screen_res = resolve_device_target(capability="screen")
    configured_host = str(os.getenv("SUZU_VISION_CLIENT_HOST", "") or "").strip()
    return {
        "default_target": default_target,
        "default_target_label": TARGET_LABELS.get(default_target, default_target),
        "independent_brain": independent_brain(),
        "brain_host": platform.node(),
        "brain_label": _brain_label(),
        "configured_client_host": configured_host,
        "client_connected": bool(caps.get("connected")),
        "client_host": str(caps.get("host") or configured_host),
        "client_metrics_enabled": bool(caps.get("metrics")),
        "client_control_enabled": bool(caps.get("control")),
        "client_screen_enabled": bool(caps.get("screen")),
        "effective_metrics_target": metrics_res.target,
        "effective_metrics_available": not bool(metrics_res.error),
        "effective_screen_target": screen_res.target,
        "effective_screen_available": not bool(screen_res.error),
    }
