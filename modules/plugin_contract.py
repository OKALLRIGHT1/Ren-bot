"""Compatibility for keyword arguments added to plugin hooks."""
import inspect
from functools import lru_cache


class PluginAccessDenied(PermissionError):
    pass


def _inspect_keywords(callback):
    params = inspect.signature(callback).parameters.values()
    if any(p.kind == p.VAR_KEYWORD for p in params):
        return None
    return frozenset(p.name for p in params if p.kind in (p.KEYWORD_ONLY, p.POSITIONAL_OR_KEYWORD))


_cached_keywords = lru_cache(maxsize=256)(_inspect_keywords)


def _keywords(callback):
    target = getattr(callback, "__func__", callback)
    return _cached_keywords(target) if inspect.isfunction(target) else _inspect_keywords(target)


def prepare_plugin_hooks(plugin):
    for name in ("format_invocation", "resolve_access_control"):
        callback = getattr(plugin, name, None)
        if callable(callback):
            _keywords(callback)


def call_plugin_hook(callback, value, **kwargs):
    accepted = _keywords(callback)
    if accepted is not None:
        kwargs = {key: item for key, item in kwargs.items() if key in accepted}
    return callback(value, **kwargs)
