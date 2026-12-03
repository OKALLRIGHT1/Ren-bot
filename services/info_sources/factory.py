import json
import sqlite3
from hashlib import sha256
from functools import lru_cache
from pathlib import Path
from time import monotonic

from modules.paths import data_path
from services.info_sources.config_manager import configured_sources
from services.info_sources.daily_cache import DailyInfoCache
from services.info_sources.defaults import SOURCE_ROOT
from services.info_sources.providers.anilist import AnilistAnimeProvider
from services.info_sources.providers.public import public_sources
from services.info_sources.service import InfoSourceService


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def secret_store():
    from modules.plugin_secret_store import PluginSecretStore

    return PluginSecretStore()


def setting_value(settings, key):
    value = (settings or {}).get(key, "")
    if isinstance(value, dict):
        value = value.get("value") or value.get("default") or ""
    return str(value or "").strip()


def secret_owner(provider):
    return "magic_daily" if provider == "alapi" else f"info_source.{provider}"


def provider_token(provider, store=None):
    try:
        token = (store if store is not None else secret_store()).get_secret(
            secret_owner(provider), "api_token"
        )
    except (OSError, RuntimeError, sqlite3.Error):
        token = ""
    if token or provider != "alapi":
        return str(token or "").strip()
    # Older installs kept the shared ALAPI key in the daily plugin manifest.
    try:
        config = json.loads((PROJECT_ROOT / "plugins/Isuzu_news/config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ""
    return setting_value(config.get("settings"), "api_token")


def get_info_sources(source_root=None, *, alapi_token=None):
    return _current(Path(source_root or SOURCE_ROOT).resolve(), alapi_token or "", int(monotonic()))


@lru_cache(maxsize=8)
def _current(root, alapi_token, tick):
    # A discovery pass asks about several tools; read configuration once for that pass.
    revision = []
    for path in sorted(root.glob("*/*.json")):
        if path.parent.name != "cache":
            stat = path.stat()
            revision.append((path.relative_to(root).as_posix(), stat.st_mtime_ns, stat.st_size))
    token = provider_token("alapi") or alapi_token
    return _shared(root, tuple(revision), token)


def invalidate_info_sources():
    _current.cache_clear()
    _shared.cache_clear()


@lru_cache(maxsize=4)
def _shared(root, revision, token):
    native = [*public_sources(), AnilistAnimeProvider()]
    sources = configured_sources(root, lambda key: token if key == "alapi" else provider_token(key), native)
    service = InfoSourceService(
        token_getter=lambda: token, providers=sources, include_default_providers=False
    )
    cache_dir = Path(data_path("info_sources/cache")) if root == SOURCE_ROOT else root / "cache"
    service.daily_cache = DailyInfoCache(cache_dir)
    # Persist only public catalog pages. A configured/private catalog uses its own TTL.
    anime_sources = [p.name for p in sources if "today_anime" in p.list_capabilities()]
    if any(p not in native and "today_anime" in p.list_capabilities() for p in sources):
        service.daily_cache = None
    service.catalog_signature = sha256(repr((revision, anime_sources)).encode()).hexdigest()
    return service
