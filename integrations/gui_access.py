from __future__ import annotations

import secrets

from modules.runtime_settings import edit_runtime_settings, load_runtime_settings


GUI_ACCESS_TOKEN_KEY = "gui_access_token"


def get_or_create_gui_access_token() -> str:
    settings = load_runtime_settings()
    token = str(settings.get(GUI_ACCESS_TOKEN_KEY) or "").strip()
    if token:
        return token

    def ensure_token(current):
        if str(current.get(GUI_ACCESS_TOKEN_KEY) or "").strip():
            return None
        return {**current, GUI_ACCESS_TOKEN_KEY: secrets.token_urlsafe(32)}

    saved = edit_runtime_settings(ensure_token)
    return str(saved[GUI_ACCESS_TOKEN_KEY]).strip()
