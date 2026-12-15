"""Wire format for a single local Qt window and its own brain child."""
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import date, time
from pathlib import PurePath


# Requests are bounded in UTF-8 bytes, including their JSON envelope.
MAX_REQUEST_BYTES = 1024 * 1024
MAX_SETTINGS_TIMEOUT_MS = 120_000
MAX_ELAPSED_MS = (1 << 53) - 1  # Largest exactly representable JSON integer in JS.
SLOW_SETTINGS = {
    "knowledge": {"import_file", "learn_configured_dirs", "rebuild", "delete_by_dirs", "search"},
    "memory": {"rebuild_vector_index", "query_vector"},
    "store": {"import_expression_patterns"},
}


def is_slow(domain, method):
    return method in SLOW_SETTINGS.get(domain, ())


def settings_deadline(msg, *, online_at, now):
    """Translate relative durations into the receiver's own monotonic clock."""
    if "timeout_ms" not in msg:
        # A tray started before this update can restart just its local brain.
        legacy = msg.get("deadline")
        if type(legacy) in (int, float) and now < legacy <= now + MAX_SETTINGS_TIMEOUT_MS / 1000:
            return legacy
        return now

    budget = msg["timeout_ms"]
    elapsed = msg.get("elapsed_ms")
    if type(budget) is not int or not 0 < budget <= MAX_SETTINGS_TIMEOUT_MS:
        return now
    if type(elapsed) is not int or not 0 <= elapsed <= MAX_ELAPSED_MS:
        return now

    # The brain sent "online" before Qt received it. Capping by time since
    # that handshake also charges transit delays, without comparing epochs.
    return min(now, online_at + elapsed / 1000) + budget / 1000


def _wire_value(value):
    if isinstance(value, PurePath):
        return str(value)
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=str)
    raise TypeError(f"不支持的传输类型 {type(value).__name__}")


def proof(key: str, side: str, nonce: str) -> str:
    return hmac.new(key.encode(), f"{side}:{nonce}".encode(), hashlib.sha256).hexdigest()


def encode(op: str, **fields) -> str:
    return json.dumps({"op": op, **fields}, ensure_ascii=False, separators=(",", ":"),
                      default=_wire_value, allow_nan=False)


def request_packet(op, **fields):
    packet = encode(op, **fields)
    size = len(packet.encode("utf-8"))
    if size > MAX_REQUEST_BYTES:
        raise ValueError(f"请求过大（{size:,} 字节），单次上限为 1 MiB，请拆分后再试。")
    return packet


def decode(message: str) -> dict:
    data = json.loads(message)
    if not isinstance(data, dict) or not isinstance(data.get("op"), str):
        raise ValueError("Invalid desktop message")
    return data


# Compatibility surface for existing, synchronous native settings pages only.
# No arbitrary attribute traversal, service objects, code or callbacks cross the wire.
SETTINGS_METHODS = {
    "app": ("switch_character_runtime", "apply_asr_settings", "apply_saved_external_settings", "load_display_state_config",
            "save_display_state_config", "get_display_mqtt_status_text", "is_display_mqtt_ready",
            "publish_display_state"),
    "plugins": ("get_all_plugins_info", "get_plugin_config_schema", "get_plugin_config",
                "is_plugin_enabled", "enable_plugin", "disable_plugin", "save_plugin_config",
                "_normalize_access_control", "load_plugins", "get_plugin_icon_path"),
    "store": ("list_episodes", "upsert_episode", "delete_episode", "list_qq_user_profiles",
              "get_qq_user_profile", "upsert_qq_user_profile", "delete_qq_user_profile",
              "get_runtime", "save_runtime", "list_expression_patterns", "get_expression_pattern",
              "upsert_expression_pattern", "delete_expression_pattern", "import_expression_patterns"),
    "core": ("list_persons", "list_current_memory_records", "list_memory_records", "get_memory_record",
             "update_memory_record", "upsert_memory_record", "set_memory_category_override",
             "delete_memory_record"),
    "memory": ("list_transcript", "vector_status", "query_vector", "rebuild_vector_index",
               "list_legacy_vectors"),
    "knowledge": ("list_dirs", "save_dirs", "stats", "search", "import_file", "learn_configured_dirs",
                  "rebuild", "delete_by_dirs"),
}
