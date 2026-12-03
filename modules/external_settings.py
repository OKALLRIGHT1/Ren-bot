"""Shared runtime values for Qt, HTTP and the application."""
import re
from typing import Any

import config


QQ_DEFAULTS = {
    "napcat_enabled": config.NAPCAT_ENABLED,
    "napcat_webhook_host": config.NAPCAT_WEBHOOK_HOST,
    "napcat_webhook_port": config.NAPCAT_WEBHOOK_PORT,
    "napcat_webhook_path": config.NAPCAT_WEBHOOK_PATH,
    "napcat_access_token": config.NAPCAT_ACCESS_TOKEN,
    "napcat_api_base": config.NAPCAT_API_BASE,
    "napcat_api_token": config.NAPCAT_API_TOKEN,
    "napcat_reply_enabled": config.NAPCAT_REPLY_ENABLED,
    "napcat_allow_private": config.NAPCAT_ALLOW_PRIVATE,
    "napcat_allow_group": config.NAPCAT_ALLOW_GROUP,
    "napcat_group_require_at": config.NAPCAT_GROUP_REQUIRE_AT,
    "napcat_owner_user_ids": [],
    "napcat_owner_label": "主人",
    "napcat_image_vision_enabled": True,
    "napcat_image_prompt": "请客观详细描述这张 QQ 图片的内容，并提取可用于回复的关键信息。",
    "napcat_voice_reply_enabled": config.NAPCAT_VOICE_REPLY_ENABLED,
    "napcat_voice_reply_probability": config.NAPCAT_VOICE_REPLY_PROBABILITY,
    "napcat_filter_mode": "off",
    "napcat_user_whitelist": [],
    "napcat_user_blacklist": [],
    "napcat_group_whitelist": [],
    "napcat_group_blacklist": [],
}


SEDENTARY_DEFAULTS = {
    "sedentary_reminder_minutes": config.SEDENTARY_REMINDER_MINUTES,
    "sedentary_break_minutes": config.SEDENTARY_BREAK_MINUTES,
    "sedentary_cooldown_minutes": config.SEDENTARY_REMINDER_COOLDOWN_MINUTES,
    "sedentary_popup_enabled": config.SEDENTARY_POPUP_ENABLED,
    "sedentary_status_visible": True,
    "sedentary_popup_title": config.SEDENTARY_POPUP_TITLE,
    "sedentary_popup_message": config.SEDENTARY_POPUP_MESSAGE,
    "sedentary_popup_image_path": config.SEDENTARY_POPUP_IMAGE_PATH,
    "sedentary_popup_snooze_minutes": config.SEDENTARY_POPUP_SNOOZE_MINUTES,
    "sedentary_popup_auto_close_seconds": config.SEDENTARY_POPUP_AUTO_CLOSE_SECONDS,
}

ACTIVITY_DEFAULTS = {
    "activity_monitor_enabled": True,
    "activity_include_process_path": False,
    "activity_include_window_title": True,
    "activity_include_browser_context": True,
    **{key: SEDENTARY_DEFAULTS[key] for key in (
        "sedentary_reminder_minutes", "sedentary_break_minutes", "sedentary_cooldown_minutes"
    )},
}


def as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return bool(default)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    return bool(value)


def as_int(value, default, minimum=0):
    try:
        return max(minimum, int(value))
    except (ValueError, TypeError, OverflowError):
        return default


def activity_values(raw):
    values = {}
    for key, default in ACTIVITY_DEFAULTS.items():
        if isinstance(default, bool):
            values[key] = as_bool(raw.get(key), default)
        else:
            values[key] = as_int(raw.get(key), default, 1)
    return values


def activity_client_config(settings):
    return {"revision": as_int(settings.get("activity_config_revision"), 0),
            **{key.removeprefix("activity_"): value for key, value in activity_values(settings).items()}}


def normalize_sedentary(raw, defaults=None):
    result = dict(SEDENTARY_DEFAULTS)
    result.update(defaults or {})
    for key, default in result.items():
        value = raw.get(key)
        if isinstance(default, bool):
            result[key] = as_bool(value, default)
        elif isinstance(default, int):
            result[key] = as_int(value, default, 0 if key == "sedentary_popup_auto_close_seconds" else 1)
        else:
            result[key] = str(value or default).strip() or default
    return result


def normalize_qq(raw, defaults=None):
    result = dict(QQ_DEFAULTS)
    result.update(defaults or {})
    for key, default in result.items():
        value = raw.get(key, default)
        if isinstance(default, bool):
            result[key] = as_bool(value, default)
        elif isinstance(default, list):
            parts = value if isinstance(value, list) else re.split(r"[,，\s]+", str(value or ""))
            result[key] = list(dict.fromkeys(str(v).strip() for v in parts if str(v).strip()))
        elif key == "napcat_voice_reply_probability":
            try:
                number = float(value)
                # Some older Web settings stored fractions, Qt uses integer percentages.
                percent = round(number * 100) if 0 < number < 1 else int(number)
                result[key] = max(0, min(100, percent))
            except (ValueError, TypeError, OverflowError):
                result[key] = default
        elif key == "napcat_webhook_port":
            result[key] = min(65535, as_int(value, default, 1))
        elif key in ("napcat_access_token", "napcat_api_token"):
            result[key] = str(value or "")
        else:
            result[key] = str(value or default).strip() or default
    result["napcat_filter_mode"] = result["napcat_filter_mode"].lower()
    return result
