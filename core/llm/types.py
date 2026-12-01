from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from modules.llm_types import ChatCompletionResult, ToolCallRequest

StreamEventKind = Literal[
    "text_delta",
    "reasoning_delta",
    "tool_calls",
    "usage",
    "finish",
    "error",
]


@dataclass(frozen=True)
class ModelStreamEvent:
    kind: StreamEventKind
    text: str = ""
    tool_calls: Tuple[ToolCallRequest, ...] = ()
    usage: Optional[Dict[str, Any]] = None
    finish_reason: str = ""
    model_key: str = ""
    transport: str = ""
    fc_skipped_reason: str = ""
    error: str = ""


@dataclass
class ModelRequest:
    messages: List[Dict[str, Any]]
    task_type: str = "default"
    caller: str = "unknown"
    request_id: str = ""
    timeout_sec: float = 30.0
    max_tokens: Optional[int] = None
    tools: Optional[Sequence[Dict[str, Any]]] = None
    tool_choice: Optional[str] = "auto"
    model_keys_override: Optional[Sequence[str]] = None
    call_metadata: Optional[Dict[str, Any]] = None
    cancel_event: Optional[asyncio.Event] = None
    temperature: Optional[float] = None


@dataclass
class StreamTurnAggregation:
    text: str = ""
    reasoning: str = ""
    tool_calls: Tuple[ToolCallRequest, ...] = ()
    finish_reason: str = ""
    model_key: str = ""
    transport: str = ""
    fc_skipped_reason: str = ""
    interrupted: bool = False
    usage: Optional[Dict[str, Any]] = None
    extra_meta: Dict[str, Any] = field(default_factory=dict)

    def to_completion_result(self) -> ChatCompletionResult:
        return ChatCompletionResult(
            text=self.text,
            tool_calls=self.tool_calls,
            model_key=self.model_key,
            transport=self.transport,
            finish_reason=self.finish_reason,
            fc_skipped_reason=self.fc_skipped_reason,
        )
