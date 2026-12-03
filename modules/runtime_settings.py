import json
import os
import tempfile
import threading
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict

from modules.paths import data_path

# 路径锚定（docs/部分重构.md §13.1）：环境变量注入时走用户数据目录，
# 否则保持 './data/runtime_settings.json' 相对路径（开发模式行为不变）。
RUNTIME_SETTINGS_PATH = Path(data_path("runtime_settings.json"))
_settings_revision = 0
_settings_lock = threading.Lock()
EMBEDDING_MODEL_ID_KEY = "embedding_model_id"
EMBEDDING_MODEL_IDS_KEY = "embedding_model_ids"
OLLAMA_AUTOSTART_KEY = "ollama_autostart_enabled"


class RuntimeSettingsError(RuntimeError):
    pass


def _read_runtime_settings(*, strict: bool, path: Path | None = None) -> Dict[str, Any]:
    path = RUNTIME_SETTINGS_PATH if path is None else path
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as exc:
        if strict:
            raise RuntimeSettingsError(f"无法读取运行时设置：{path}") from exc
        return {}
    if isinstance(data, dict):
        return data
    if strict:
        raise RuntimeSettingsError(f"运行时设置必须是 JSON 对象：{path}")
    return {}


def load_runtime_settings() -> Dict[str, Any]:
    return _read_runtime_settings(strict=False)


def load_runtime_settings_strict(*, path: Path | None = None) -> Dict[str, Any]:
    return _read_runtime_settings(strict=True, path=path)


def runtime_settings_revision() -> int:
    """Successful in-process saves, for consumers that cache parsed settings."""
    return _settings_revision


@contextmanager
def _writer_lock(path: Path):
    # Lock a stable sibling; replacing the JSON changes its file identity.
    with _settings_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_name(path.name + ".lock").open("a+b") as lock_file:
            if os.name == "nt":
                import msvcrt

                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_file, fcntl.LOCK_EX)
            yield  # Closing the handle releases the OS lock, including on error.


def _write_settings(path: Path, settings: Dict[str, Any]) -> None:
    global _settings_revision
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=path.name + ".", suffix=".tmp", delete=False,
        ) as stream:
            temp_path = Path(stream.name)
            json.dump(settings, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temp_path, path)
        if path.absolute() == RUNTIME_SETTINGS_PATH.absolute():
            _settings_revision += 1
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _with_activity_revision(before, after):
    from modules.external_settings import activity_values, as_int

    previous = as_int(before.get("activity_config_revision"), 0)
    changed = activity_values(before) != activity_values(after)
    if not changed and not previous:
        return after
    revision = max(previous + int(changed), as_int(after.get("activity_config_revision"), 0))
    return {**after, "activity_config_revision": revision}


def save_runtime_settings(settings: Dict[str, Any], *, path: Path | None = None) -> bool:
    """Explicit whole-file replacement for existing callers."""
    target = RUNTIME_SETTINGS_PATH if path is None else path
    try:
        with _writer_lock(target):
            current = _read_runtime_settings(strict=False, path=target)
            _write_settings(target, _with_activity_revision(current, settings))
    except (OSError, TypeError, ValueError):
        return False
    return True


def edit_runtime_settings(
    edit: Callable[[Dict[str, Any]], Dict[str, Any] | None], *, path: Path | None = None,
) -> Dict[str, Any]:
    """Read, edit and commit under one lock. Returning None skips the write."""
    target = RUNTIME_SETTINGS_PATH if path is None else path
    with _writer_lock(target):
        current = _read_runtime_settings(strict=True, path=target)
        updated = edit(dict(current))
        if updated is None:
            return current
        updated = _with_activity_revision(current, updated)
        _write_settings(target, updated)
        return updated


def update_runtime_settings(patch: Dict[str, Any], *, path: Path | None = None) -> Dict[str, Any]:
    return edit_runtime_settings(lambda current: {**current, **(patch or {})}, path=path)


def _normalize_embedding_ids(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        parts = [part.strip() for part in text.replace(";", ",").split(",")]
        items = [part for part in parts if part]
    elif isinstance(value, (list, tuple)):
        items = [str(item or "").strip() for item in value if str(item or "").strip()]
    else:
        text = str(value or "").strip()
        items = [text] if text else []
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def save_embedding_model_selection(model_id: str = "", model_ids: Any = None) -> Dict[str, Any]:
    """Persist ordered embedding model queue.

    Accepts either a single model_id (legacy) or an ordered model_ids list.
    Empty selection clears both keys so runtime falls back to EMBEDDING_CONFIG.
    """
    if model_ids is not None:
        chain = _normalize_embedding_ids(model_ids)
    else:
        chain = _normalize_embedding_ids(model_id)

    def select(settings):
        if chain:
            settings[EMBEDDING_MODEL_IDS_KEY] = chain
            settings[EMBEDDING_MODEL_ID_KEY] = chain[0]
        else:
            settings.pop(EMBEDDING_MODEL_IDS_KEY, None)
            settings.pop(EMBEDDING_MODEL_ID_KEY, None)
        return settings

    return edit_runtime_settings(select)


def save_ollama_autostart(enabled: bool) -> Dict[str, Any]:
    return update_runtime_settings({OLLAMA_AUTOSTART_KEY: bool(enabled)})
