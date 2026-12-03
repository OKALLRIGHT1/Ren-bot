"""Packaged ALAPI definitions. Files in the user's source directory take precedence."""

from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "data" / "info_sources"

ALAPI_ENDPOINTS = {
    key: {"id": key, "name": label, "method": method, "path": path, "cache_ttl_sec": ttl, "params": {}}
    for key, label, method, path, ttl in (
        ("weather_now", "天气实况", "POST", "/api/tianqi", 600),
        ("weather_7d", "七天天气预报", "POST", "/api/tianqi/seven", 600),
        ("holiday", "放假调休", "GET", "/api/holiday", 21600),
        ("hitokoto", "每日一言", "GET", "/api/hitokoto", 600),
        ("zaobao", "世界早报", "POST", "/api/zaobao", 1800),
        ("lunar", "农历", "GET", "/api/lunar", 86400),
    )
}
for key in ("weather_now", "weather_7d", "zaobao"):
    ALAPI_ENDPOINTS[key]["params"]["format"] = {"type": "string", "default": "json"}
for key in ("weather_now", "weather_7d"):
    ALAPI_ENDPOINTS[key]["params"]["city"] = {"type": "string", "required": False}
