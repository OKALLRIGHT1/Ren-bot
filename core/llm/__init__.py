"""Async LLM transport, connection pooling, and multi-protocol client."""

from core.llm.client import AsyncModelClient, get_async_model_client
from core.llm.pool import aclose_all_pools, close_all_pools, get_async_http_client, get_sync_http_client
from core.llm.types import (
    ChatCompletionResult,
    ModelRequest,
    ModelStreamEvent,
    StreamTurnAggregation,
    ToolCallRequest,
)

__all__ = [
    "AsyncModelClient",
    "ChatCompletionResult",
    "ModelRequest",
    "ModelStreamEvent",
    "StreamTurnAggregation",
    "ToolCallRequest",
    "aclose_all_pools",
    "close_all_pools",
    "get_async_http_client",
    "get_async_model_client",
    "get_sync_http_client",
]
