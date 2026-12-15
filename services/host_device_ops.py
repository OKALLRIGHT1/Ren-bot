"""Shared local host metrics, controls, and screenshot helpers.

Used by both the brain host (system_monitor / vision plugins) and the paired
desktop Qt client agent so both machines report identical structured data.
"""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import io
import os
import platform
from typing import Any, Dict, List, Optional, Tuple

try:
    import psutil
    HAS_PSUTIL = True
except Exception:
    psutil = None  # type: ignore[assignment]
    HAS_PSUTIL = False

try:
    import pynvml
    HAS_NVIDIA = True
except Exception:
    pynvml = None  # type: ignore[assignment]
    HAS_NVIDIA = False

try:
    import screen_brightness_control as sbc
    HAS_BRIGHTNESS = True
except Exception:
    sbc = None  # type: ignore[assignment]
    HAS_BRIGHTNESS = False

try:
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    from comtypes import CLSCTX_ALL
    from ctypes import POINTER, cast
    HAS_AUDIO_CONTROL = True
except Exception:
    AudioUtilities = None  # type: ignore[assignment]
    IAudioEndpointVolume = None  # type: ignore[assignment]
    CLSCTX_ALL = None  # type: ignore[assignment]
    POINTER = None  # type: ignore[assignment]
    cast = None  # type: ignore[assignment]
    HAS_AUDIO_CONTROL = False


DEFAULT_MAX_JPEG_BYTES = 650 * 1024  # Base64 + envelope stays safely under 1 MiB.


def is_interactive_desktop() -> bool:
    """Return True if the Windows session is currently on the unlocked Default desktop."""
    if os.name != "nt":
        return True
    try:
        user = ctypes.windll.user32
        user.OpenInputDesktop.restype = wintypes.HANDLE
        handle = user.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
        if not handle:
            return False
        desktop = wintypes.HANDLE(handle)
        try:
            name = ctypes.create_unicode_buffer(128)
            needed = wintypes.DWORD()
            ok = user.GetUserObjectInformationW(
                desktop, 2, name, ctypes.sizeof(name), ctypes.byref(needed)
            )
            return bool(ok and name.value.casefold() == "default")
        finally:
            user.CloseDesktop(desktop)
    except Exception:
        return False


def is_blank_image(image) -> bool:
    """Return True if an image is uniform (e.g., all-black locked/headless frame)."""
    try:
        rgb = image.convert("RGB") if getattr(image, "mode", "") != "RGB" else image
        extrema = rgb.getextrema()
        return bool(extrema and all(low == high for low, high in extrema))
    except Exception:
        return False


def _get_cpu_temperature() -> Optional[float]:
    if not HAS_PSUTIL:
        return None
    try:
        if hasattr(psutil, "sensors_temperatures"):
            temps = psutil.sensors_temperatures()
            if temps:
                for key in ("coretemp", "cpu_thermal", "cpu", "acpitz"):
                    if key in temps and temps[key]:
                        return float(temps[key][0].current)
                for sensor_list in temps.values():
                    if sensor_list:
                        return float(sensor_list[0].current)
    except Exception:
        pass
    return None


def collect_cpu_info() -> Dict[str, Any]:
    if not HAS_PSUTIL:
        return {"percent": 0.0, "cores": 0, "freq_mhz": 0.0, "temperature": None}
    percent = float(psutil.cpu_percent(interval=0.25))
    cores = int(psutil.cpu_count(logical=True) or 0)
    try:
        freq = psutil.cpu_freq()
        freq_mhz = float(freq.current) if freq else 0.0
    except Exception:
        freq_mhz = 0.0
    return {
        "percent": percent,
        "cores": cores,
        "freq_mhz": freq_mhz,
        "temperature": _get_cpu_temperature(),
    }


def collect_memory_info() -> Dict[str, Any]:
    if not HAS_PSUTIL:
        return {"total_gb": 0.0, "used_gb": 0.0, "available_gb": 0.0, "percent": 0.0}
    mem = psutil.virtual_memory()
    return {
        "total_gb": round(mem.total / (1024**3), 2),
        "used_gb": round(mem.used / (1024**3), 2),
        "available_gb": round(mem.available / (1024**3), 2),
        "percent": float(mem.percent),
    }


def collect_disk_info() -> List[Dict[str, Any]]:
    if not HAS_PSUTIL:
        return []
    disks: List[Dict[str, Any]] = []
    if platform.system() == "Windows":
        for partition in psutil.disk_partitions():
            try:
                usage = psutil.disk_usage(partition.mountpoint)
                disks.append(
                    {
                        "mount": str(partition.mountpoint),
                        "total_gb": round(usage.total / (1024**3), 1),
                        "used_gb": round(usage.used / (1024**3), 1),
                        "free_gb": round(usage.free / (1024**3), 1),
                        "percent": float(usage.percent),
                    }
                )
            except Exception:
                continue
    else:
        try:
            usage = psutil.disk_usage("/")
            disks.append(
                {
                    "mount": "/",
                    "total_gb": round(usage.total / (1024**3), 1),
                    "used_gb": round(usage.used / (1024**3), 1),
                    "free_gb": round(usage.free / (1024**3), 1),
                    "percent": float(usage.percent),
                }
            )
        except Exception:
            pass
    return disks


def collect_gpu_info() -> List[Dict[str, Any]]:
    if not HAS_NVIDIA:
        return []
    gpus: List[Dict[str, Any]] = []
    initialized = False
    try:
        pynvml.nvmlInit()
        initialized = True
        count = int(pynvml.nvmlDeviceGetCount())
        for idx in range(count):
            handle = pynvml.nvmlDeviceGetHandleByIndex(idx)
            util = pynvml.nvmlDeviceGetUtilizationRates(handle)
            mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
            try:
                temp: Optional[float] = float(
                    pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
                )
            except Exception:
                temp = None
            raw_name = pynvml.nvmlDeviceGetName(handle)
            name = (
                raw_name.decode("utf-8", errors="replace")
                if isinstance(raw_name, (bytes, bytearray))
                else str(raw_name)
            )
            gpus.append(
                {
                    "index": idx,
                    "name": name,
                    "percent": float(util.gpu),
                    "memory_total_mb": round(mem.total / (1024**2), 1),
                    "memory_used_mb": round(mem.used / (1024**2), 1),
                    "temperature": temp,
                }
            )
    except Exception:
        pass
    finally:
        if initialized:
            try:
                pynvml.nvmlShutdown()
            except Exception:
                pass
    return gpus


def collect_host_metrics(scope: str = "all") -> Dict[str, Any]:
    """Collect structured hardware metrics for this host."""
    normalized = str(scope or "all").strip().lower()
    payload: Dict[str, Any] = {
        "host": platform.node(),
        "os": platform.system(),
        "has_psutil": HAS_PSUTIL,
        "has_nvidia": HAS_NVIDIA,
    }
    if normalized in {"all", "check", "cpu", "temp", "temperature"}:
        payload["cpu"] = collect_cpu_info()
    if normalized in {"all", "check", "memory"}:
        payload["memory"] = collect_memory_info()
    if normalized in {"all", "check", "disk"}:
        payload["disks"] = collect_disk_info()
    if normalized in {"all", "check", "gpu", "temp", "temperature"}:
        payload["gpus"] = collect_gpu_info()
    return payload


def _get_volume_interface():
    devices = AudioUtilities.GetSpeakers()
    interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(IAudioEndpointVolume))


def execute_host_control(action: str, value: str = "") -> Tuple[bool, str]:
    """Execute a local OS control (volume / mute / brightness / lock_screen)."""
    op = str(action or "").strip().lower()
    val = str(value or "").replace("%", "").strip()

    if op == "set_volume":
        if not HAS_AUDIO_CONTROL:
            return False, "⚠️ 目标电脑缺少音量控制依赖（pycaw/comtypes）"
        if not val:
            return False, "❌ 未提供音量数值"
        try:
            volume = _get_volume_interface()
            current = volume.GetMasterVolumeLevelScalar() * 100.0
            target = current + int(val) if val.startswith(("+", "-")) else float(int(val))
            target = max(0.0, min(100.0, target))
            volume.SetMasterVolumeLevelScalar(target / 100.0, None)
            return True, f"✅ 音量已调整至 {int(target)}%"
        except Exception as exc:
            return False, f"❌ 音量调整失败: {exc}"

    if op == "mute":
        if not HAS_AUDIO_CONTROL:
            return False, "⚠️ 目标电脑缺少音量控制依赖（pycaw/comtypes）"
        try:
            volume = _get_volume_interface()
            next_state = not bool(volume.GetMute())
            volume.SetMute(next_state, None)
            return True, f"✅ 已{'静音' if next_state else '取消静音'}"
        except Exception as exc:
            return False, f"❌ 静音切换失败: {exc}"

    if op == "set_brightness":
        if not HAS_BRIGHTNESS:
            return False, "⚠️ 目标电脑缺少亮度控制依赖（screen_brightness_control）"
        if not val:
            return False, "❌ 未提供亮度数值"
        try:
            current_list = sbc.get_brightness()
            current = int(current_list[0]) if isinstance(current_list, list) and current_list else int(current_list)
            target = current + int(val) if val.startswith(("+", "-")) else int(val)
            target = max(0, min(100, target))
            sbc.set_brightness(target)
            return True, f"✅ 屏幕亮度已调整为 {target}%"
        except Exception as exc:
            return False, f"❌ 亮度调整失败: {exc}"

    if op == "lock_screen":
        if os.name != "nt":
            return False, "⚠️ 锁屏仅支持 Windows 设备"
        try:
            ctypes.windll.user32.LockWorkStation()
            return True, "✅ 已锁定屏幕。"
        except Exception as exc:
            return False, f"❌ 锁屏失败: {exc}"

    return False, f"❌ 不支持的设备控制操作：{op}"


def encode_bounded_jpeg(image, *, max_size: int = 1440, max_bytes: int = DEFAULT_MAX_JPEG_BYTES) -> str:
    """Resize and JPEG-encode an image so raw JPEG bytes stay <= max_bytes."""
    from PIL import Image

    img = image.convert("RGB") if getattr(image, "mode", "") != "RGB" else image.copy()
    side = max(320, int(max_size or 1440))
    for _ in range(4):
        if max(img.size) > side:
            img.thumbnail((side, side), Image.Resampling.LANCZOS)
        for quality in (84, 74, 64, 52):
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            if buf.tell() <= max_bytes:
                return base64.b64encode(buf.getvalue()).decode("ascii")
        side = max(480, int(side * 0.78))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=45)
    if buf.tell() > max_bytes:
        return ""
    return base64.b64encode(buf.getvalue()).decode("ascii")


def capture_host_screenshot(
    *,
    target: str = "primary",
    monitor_index: int = 1,
    max_size: int = 1440,
    include_window_title: bool = True,
    max_bytes: int = DEFAULT_MAX_JPEG_BYTES,
    allow_brain_host: bool = False,
    require_interactive: bool = False,
) -> Dict[str, Any]:
    """Capture a screenshot on the current machine and return structured metadata + base64 JPEG."""
    from modules.vision.capture import (
        _grab_screenshot_image,
        get_active_window_title,
        get_display_regions,
    )

    host = platform.node()
    if require_interactive and not is_interactive_desktop():
        return {
            "ok": False,
            "host": host,
            "error": "目标电脑当前已锁屏或处于非交互桌面，已按隐私保护跳过截屏。",
        }

    displays = get_display_regions(allow_brain_host=allow_brain_host)
    display_count = len(displays)
    norm_target = str(target or "primary").strip().lower()
    idx = max(1, int(monitor_index or 1))
    if norm_target == "monitor" and display_count and idx > display_count:
        return {
            "ok": False,
            "host": host,
            "display_count": display_count,
            "error": f"当前只检测到 {display_count} 块屏，没找到第 {idx} 块。",
        }

    image, _selected, displays = _grab_screenshot_image(
        target=norm_target,
        monitor_index=idx,
        allow_brain_host=allow_brain_host,
    )
    if image is None:
        return {
            "ok": False,
            "host": host,
            "display_count": len(displays),
            "error": "截屏失败（可能未接显示器、无活动桌面会话或当前系统环境不允许截图）。",
        }

    if is_blank_image(image):
        return {
            "ok": False,
            "host": host,
            "display_count": len(displays) or 1,
            "error": "截取到的画面为纯黑/空白（可能未接显示器、屏幕已熄灭或处于锁屏状态），已自动跳过。",
        }

    jpeg_b64 = encode_bounded_jpeg(image, max_size=max_size, max_bytes=max_bytes)
    if not jpeg_b64:
        return {
            "ok": False,
            "host": host,
            "display_count": len(displays) or 1,
            "error": "截图体积超过传输上限，编码失败。",
        }

    active_title = (
        get_active_window_title(allow_brain_host=allow_brain_host)
        if include_window_title
        else ""
    )
    return {
        "ok": True,
        "host": host,
        "jpeg": jpeg_b64,
        "display_count": len(displays) or 1,
        "active_title": active_title,
        "target": norm_target,
        "monitor_index": idx,
    }


def format_metrics_report(
    scope: str,
    metrics: Dict[str, Any],
    *,
    host_label: str,
    cpu_threshold: float = 80,
    memory_threshold: float = 85,
    disk_threshold: float = 90,
    cpu_temp_threshold: float = 75,
    gpu_threshold: float = 85,
    gpu_temp_threshold: float = 80,
    fallback_note: str = "",
) -> str:
    """Format a structured metrics dict into a readable Chinese Markdown summary."""
    op = str(scope or "all").strip().lower()
    cpu_info = metrics.get("cpu") or {}
    mem_info = metrics.get("memory") or {}
    disk_info = metrics.get("disks") or []
    gpu_info = metrics.get("gpus") or []
    note_prefix = f"> ℹ️ {fallback_note}\n\n" if fallback_note else ""

    if op == "cpu":
        lines = [
            f"## 🖥️ CPU状态（{host_label}）",
            "",
            f"**使用率**: {cpu_info.get('percent', 0)}%",
            f"**核心数**: {cpu_info.get('cores', 0)}",
            f"**频率**: {float(cpu_info.get('freq_mhz') or 0):.0f} MHz",
        ]
        temp = cpu_info.get("temperature")
        if temp is not None:
            status = (
                "⚠️ 过高"
                if temp >= cpu_temp_threshold
                else ("⚡ 偏高" if temp >= cpu_temp_threshold - 10 else "正常")
            )
            lines.append(f"**温度**: {temp}℃ ({status})")
        lines.append("")
        pct = float(cpu_info.get("percent") or 0)
        if pct >= cpu_threshold:
            lines.append(f"⚠️ CPU使用率超过阈值（{cpu_threshold}%）！")
        elif pct >= cpu_threshold - 10:
            lines.append(f"⚡ CPU使用率较高（{cpu_threshold - 10}%-{cpu_threshold}%）")
        if temp is not None and temp >= cpu_temp_threshold:
            lines.append(f"⚠️ CPU温度过高（{temp}℃）！")
        return note_prefix + "\n".join(lines)

    if op == "memory":
        pct = float(mem_info.get("percent") or 0)
        lines = [
            f"## 💾 内存状态（{host_label}）",
            "",
            f"**已使用**: {float(mem_info.get('used_gb') or 0):.2f}GB",
            f"**总容量**: {float(mem_info.get('total_gb') or 0):.2f}GB",
            f"**可用**: {float(mem_info.get('available_gb') or 0):.2f}GB",
            f"**使用率**: {pct}%",
            "",
        ]
        if pct >= memory_threshold:
            lines.append(f"⚠️ 内存使用率超过阈值（{memory_threshold}%）！")
        elif pct >= memory_threshold - 10:
            lines.append(f"⚡ 内存使用率较高（{memory_threshold - 10}%-{memory_threshold}%）")
        return note_prefix + "\n".join(lines)

    if op == "disk":
        lines = [f"## 💿 磁盘状态（{host_label}）", ""]
        for d in disk_info:
            pct = float(d.get("percent") or 0)
            icon = "⚠️" if pct >= disk_threshold else ("⚡" if pct >= disk_threshold - 10 else "✅")
            lines.append(f"### {icon} {d.get('mount', '')}")
            lines.append(
                f"已使用: {float(d.get('used_gb') or 0):.1f}GB / {float(d.get('total_gb') or 0):.1f}GB ({pct}%)"
            )
            lines.append(f"可用: {float(d.get('free_gb') or 0):.1f}GB")
            lines.append("")
        return note_prefix + "\n".join(lines)

    if op in {"temp", "temperature"}:
        lines = [f"## 🌡️ 硬件温度（{host_label}）", ""]
        temp = cpu_info.get("temperature")
        if temp is not None:
            icon = "⚠️" if temp >= cpu_temp_threshold else ("⚡" if temp >= cpu_temp_threshold - 10 else "✅")
            lines.append(f"**CPU温度**: {icon} {temp}℃")
        else:
            lines.append("**CPU温度**: 无法获取（Windows 通常需额外硬件传感器驱动）")
        if gpu_info:
            lines.append("")
            for i, gpu in enumerate(gpu_info):
                gt = gpu.get("temperature")
                if gt is not None:
                    icon = "⚠️" if gt >= gpu_temp_threshold else ("⚡" if gt >= gpu_temp_threshold - 10 else "✅")
                    lines.append(f"**GPU {i} ({gpu.get('name', '')})**: {icon} {gt}℃")
        return note_prefix + "\n".join(lines)

    if op == "gpu":
        if not gpu_info:
            return note_prefix + f"⚠️ {host_label} 未检测到可用的 NVIDIA GPU（或未安装 pynvml）。"
        lines = [f"## 🎮 GPU状态（{host_label}）", ""]
        for i, gpu in enumerate(gpu_info):
            pct = float(gpu.get("percent") or 0)
            lines.append(f"### GPU {i}: {gpu.get('name', '')}")
            lines.append(f"**使用率**: {pct}%")
            lines.append(
                f"**显存**: {float(gpu.get('memory_used_mb') or 0):.0f}MB / {float(gpu.get('memory_total_mb') or 0):.0f}MB"
            )
            gt = gpu.get("temperature")
            if gt is not None:
                icon = "⚠️" if gt >= gpu_temp_threshold else ("⚡" if gt >= gpu_temp_threshold - 10 else "✅")
                lines.append(f"**温度**: {icon} {gt}℃")
            if pct >= gpu_threshold:
                lines.append(f"⚠️ GPU使用率超过阈值（{gpu_threshold}%）")
            lines.append("")
        return note_prefix + "\n".join(lines)

    # Default: all / check
    lines = [
        f"## 💻 系统硬件状态（{host_label}）",
        "",
        "### CPU",
        f"使用率: {cpu_info.get('percent', 0)}%",
        f"核心数: {cpu_info.get('cores', 0)}",
    ]
    if cpu_info.get("temperature") is not None:
        lines.append(f"温度: {cpu_info['temperature']}℃")
    lines.extend(
        [
            "",
            "### 内存",
            f"使用: {float(mem_info.get('used_gb') or 0):.2f}GB / {float(mem_info.get('total_gb') or 0):.2f}GB",
            f"使用率: {mem_info.get('percent', 0)}%",
            "",
            "### 磁盘",
        ]
    )
    for d in disk_info:
        lines.append(
            f"{d.get('mount', '')}: {float(d.get('used_gb') or 0):.1f}GB / {float(d.get('total_gb') or 0):.1f}GB ({d.get('percent', 0)}%)"
        )
    if gpu_info:
        lines.append("")
        lines.append("### GPU")
        for i, gpu in enumerate(gpu_info):
            lines.append(f"GPU {i}: {gpu.get('name', '')}")
            lines.append(f"  使用率: {gpu.get('percent', 0)}%")
            lines.append(
                f"  显存: {float(gpu.get('memory_used_mb') or 0):.0f}MB / {float(gpu.get('memory_total_mb') or 0):.0f}MB"
            )
            if gpu.get("temperature") is not None:
                lines.append(f"  温度: {gpu['temperature']}℃")

    issues: List[str] = []
    if float(cpu_info.get("percent") or 0) >= cpu_threshold:
        issues.append(f"CPU使用率{cpu_info['percent']}%")
    if cpu_info.get("temperature") is not None and float(cpu_info["temperature"]) >= cpu_temp_threshold:
        issues.append(f"CPU温度{cpu_info['temperature']}℃")
    if float(mem_info.get("percent") or 0) >= memory_threshold:
        issues.append(f"内存使用率{mem_info['percent']}%")
    for d in disk_info:
        if float(d.get("percent") or 0) >= disk_threshold:
            issues.append(f"{d.get('mount', '')}磁盘{d['percent']}%")

    lines.extend(["", "---"])
    if issues:
        lines.append("### 整体状态: ⚠️ 需要关注")
        lines.append(f"发现以下问题：{', '.join(issues)}")
    else:
        lines.append("### 整体状态: ✅ 正常")
        lines.append("所有硬件指标都在正常范围内。")
    return note_prefix + "\n".join(lines)
