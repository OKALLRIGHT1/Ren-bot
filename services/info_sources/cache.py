"""Share successful results and in-flight read requests within one runtime."""

import asyncio
from collections import OrderedDict
from concurrent.futures import Future
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, time, timedelta
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo


class QueryCache:
    def __init__(self):
        self.entries = OrderedDict()
        self.pending = {}
        self.lock = Lock()

    async def read(self, key, fetch):
        with self.lock:
            entry = self.entries.get(key)
            if entry and entry[0] > monotonic():
                self.entries.move_to_end(key)
                return replace(deepcopy(entry[1]), cached=True)
            future = self.pending.get(key)
            owner = future is None
            if owner:
                future = self.pending[key] = Future()
        if not owner:
            return deepcopy(await asyncio.shield(asyncio.wrap_future(future)))
        try:
            result, ttl = await fetch()
            if result.ok and ttl > 0:
                zone = result.meta.get("timezone")
                if zone:
                    now = datetime.now(ZoneInfo(zone))
                    midnight = datetime.combine(now.date() + timedelta(days=1), time.min, now.tzinfo)
                    ttl = min(ttl, midnight.timestamp() - now.timestamp())
                with self.lock:
                    self.entries[key] = (monotonic() + ttl, result)
                    if len(self.entries) > 256:
                        self.entries.popitem(last=False)
            future.set_result(result)
            return deepcopy(result)
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self.lock:
                self.pending.pop(key, None)
