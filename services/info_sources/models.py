from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Protocol


@dataclass
class InfoSourceResult:
    ok: bool
    capability: str
    provider: str = ""
    data: Any = None
    summary: str = ""
    error: str = ""
    cached: bool = False
    raw: Any = None
    meta: Dict[str, Any] = field(default_factory=dict)


class InfoSourceProvider(Protocol):
    name: str

    def list_capabilities(self) -> list[str]: ...
    def is_available(self, capability: str) -> bool: ...
    async def fetch(self, capability: str, **params: Any) -> InfoSourceResult: ...
