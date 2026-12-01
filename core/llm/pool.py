"""Persistent HTTP/1.1 & HTTP/2 connection pools for sync and async LLM calls."""

from __future__ import annotations

import asyncio
import threading
from typing import Dict, Tuple

import httpx

_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)

_POOL_LOCK = threading.RLock()
_SYNC_CLIENTS: Dict[Tuple[str, float], httpx.Client] = {}
_ASYNC_CLIENTS: Dict[Tuple[int, str, float], httpx.AsyncClient] = {}


def _check_http2_available() -> bool:
    try:
        import h2  # noqa: F401

        return True
    except Exception:
        return False


_HTTP2_AVAILABLE = _check_http2_available()


def default_http_headers() -> dict[str, str]:
    return {
        "User-Agent": _BROWSER_USER_AGENT,
        "Accept": "application/json",
    }


def drop_sdk_fingerprint_headers(request: httpx.Request) -> None:
    headers = getattr(request, "headers", None)
    if headers is None:
        return
    for key in list(headers.keys()):
        if str(key).lower().startswith("x-stainless"):
            try:
                del headers[key]
            except Exception:
                try:
                    headers.pop(key, None)
                except Exception:
                    pass


async def _async_drop_sdk_fingerprint_headers(request: httpx.Request) -> None:
    drop_sdk_fingerprint_headers(request)


def _pool_limits() -> httpx.Limits:
    return httpx.Limits(
        max_keepalive_connections=24,
        max_connections=64,
        keepalive_expiry=60.0,
    )


def _normalize_pool_base(base_url: str) -> str:
    return str(base_url or "default").strip().rstrip("/").lower() or "default"


def get_sync_http_client(base_url: str = "", timeout_sec: float = 30.0) -> httpx.Client:
    key = (_normalize_pool_base(base_url), round(max(1.0, float(timeout_sec or 30.0)), 1))
    with _POOL_LOCK:
        existing = _SYNC_CLIENTS.get(key)
        if existing is not None and not existing.is_closed:
            return existing
        client = httpx.Client(
            timeout=httpx.Timeout(key[1], connect=min(10.0, key[1])),
            limits=_pool_limits(),
            headers=default_http_headers(),
            event_hooks={"request": [drop_sdk_fingerprint_headers]},
            http2=_HTTP2_AVAILABLE,
            trust_env=False,
        )
        _SYNC_CLIENTS[key] = client
        return client


def get_async_http_client(base_url: str = "", timeout_sec: float = 30.0) -> httpx.AsyncClient:
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        loop_id = 0
    key = (
        loop_id,
        _normalize_pool_base(base_url),
        round(max(1.0, float(timeout_sec or 30.0)), 1),
    )
    with _POOL_LOCK:
        existing = _ASYNC_CLIENTS.get(key)
        if existing is not None and not existing.is_closed:
            return existing
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(key[2], connect=min(10.0, key[2])),
            limits=_pool_limits(),
            headers=default_http_headers(),
            event_hooks={"request": [_async_drop_sdk_fingerprint_headers]},
            http2=_HTTP2_AVAILABLE,
            trust_env=False,
        )
        _ASYNC_CLIENTS[key] = client
        return client


def close_all_pools() -> None:
    with _POOL_LOCK:
        clients = list(_SYNC_CLIENTS.values())
        _SYNC_CLIENTS.clear()
    for client in clients:
        try:
            if not client.is_closed:
                client.close()
        except Exception:
            pass


async def aclose_all_pools() -> None:
    with _POOL_LOCK:
        async_clients = list(_ASYNC_CLIENTS.values())
        _ASYNC_CLIENTS.clear()
    for client in async_clients:
        try:
            if not client.is_closed:
                await client.aclose()
        except Exception:
            pass
    close_all_pools()
