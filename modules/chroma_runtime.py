"""Keep Qt and Chroma on a compatible MSVC runtime in the same process."""

from __future__ import annotations

import sys
from functools import cache
from pathlib import Path
from typing import Optional


# VS 2022 17.10 changed std::mutex initialization. Older MSVCP140 can crash
# inside a native Chroma worker on the first upsert. See microsoft/STL 17.10.
_MIN_MSVC = (14, 40)
_SYSTEM32 = 0x800  # LOAD_LIBRARY_SEARCH_SYSTEM32


def _version(path: str) -> tuple[int, int]:
    import ctypes as c
    from ctypes.wintypes import DWORD

    api = c.WinDLL("version.dll", winmode=_SYSTEM32)
    size = api.GetFileVersionInfoSizeW(path, None)
    if not size:
        return (0, 0)
    buf = c.create_string_buffer(size)
    fixed = c.POINTER(DWORD)()
    length = DWORD()
    if not api.GetFileVersionInfoW(path, 0, size, buf):
        return (0, 0)
    if not api.VerQueryValueW(buf, "\\", c.byref(fixed), c.byref(length)) or length.value < 12:
        return (0, 0)
    major_minor = fixed[2]  # VS_FIXEDFILEINFO.dwFileVersionMS
    return major_minor >> 16, major_minor & 0xFFFF


@cache
def prepare_windows_runtime() -> Optional[tuple[str, tuple[int, int]]]:
    """Run before PySide6/shiboken6. Never unload a DLL or change the search path."""
    if sys.platform != "win32":
        return None
    import ctypes as c

    name = "msvcp140.dll"
    kernel = c.WinDLL("kernel32.dll", winmode=_SYSTEM32)
    kernel.GetModuleHandleW.restype = c.c_void_p
    handle = kernel.GetModuleHandleW(name)
    if not handle:
        # Prefer the interpreter's own runtime when suitable, otherwise System32.
        local = Path(sys.executable).parent / name
        try:
            if local.is_file() and _version(str(local)) >= _MIN_MSVC:
                handle = c.WinDLL(str(local))._handle
            else:
                handle = c.WinDLL(name, winmode=_SYSTEM32)._handle
        except OSError:
            # Qt may still have its own redistributable. Keep text-only use available.
            return None
    path = c.create_unicode_buffer(32768)
    if not kernel.GetModuleFileNameW(c.c_void_p(handle), path, len(path)):
        raise c.WinError()
    return path.value, _version(path.value)


def open_chroma_client(path):
    """Refuse a known-unsafe native write path if an external host imported Qt first."""
    runtime = prepare_windows_runtime()
    if sys.platform == "win32" and (not runtime or runtime[1] < _MIN_MSVC):
        source = f"{runtime[0]}, {runtime[1][0]}.{runtime[1][1]}" if runtime else "未找到可用运行库"
        raise RuntimeError(
            f"无法打开向量索引，需要 MSVCP140 14.40 或更高版本（{source}）。"
            "请先通过 boot.py 重新启动，若仍失败请更新 Microsoft Visual C++ 运行库。"
        )
    import chromadb

    return chromadb.PersistentClient(path=path)
