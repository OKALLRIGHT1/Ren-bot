"""AsyncModelClient: unified async routing, cooldowns, streaming & native FC."""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional, Sequence, Tuple

from core.llm.pool import default_http_headers, get_async_http_client
from core.llm.transports import (
    complete_gemini_native_async,
    complete_openai_responses_async,
    is_tools_client_error,
    stream_gemini_native,
    stream_openai_chat,
    stream_openai_responses,
)
from core.llm.types import (
    ChatCompletionResult,
    ModelRequest,
    ModelStreamEvent,
    StreamTurnAggregation,
    ToolCallRequest,
)
from modules.security_redaction import redact_sensitive_text
from services.chat_support.snapshot import extract_usage

_LEGACY_CMD_RE = re.compile(
    r"\[CMD:\s*([A-Za-z0-9_\-]+)\s*(?:[\|／/]\s*|\s+)(.*?)\]",
    flags=re.IGNORECASE | re.DOTALL,
)


def parse_legacy_cmd_fallback(text: str) -> tuple[str, Tuple[ToolCallRequest, ...]]:
    """Adapter-only optional shim when legacy cmd fallback is explicitly enabled."""
    raw = str(text or "")
    matches = list(_LEGACY_CMD_RE.finditer(raw))
    if not matches:
        return raw, ()
    calls: list[ToolCallRequest] = []
    cleaned_parts: list[str] = []
    last = 0
    for idx, match in enumerate(matches):
        cleaned_parts.append(raw[last : match.start()])
        last = match.end()
        name = str(match.group(1) or "").strip()
        arg_str = re.sub(r"\s+", " ", str(match.group(2) or "")).strip()
        if not name:
            continue
        calls.append(
            ToolCallRequest(
                id=f"legacy_cmd_{idx}",
                name=name,
                arguments={"query": arg_str, "raw_args": arg_str} if arg_str else {},
                raw_arguments=arg_str,
            )
        )
    cleaned_parts.append(raw[last:])
    cleaned = "".join(cleaned_parts).strip()
    return cleaned, tuple(calls)


class AsyncModelClient:
    """Unified async LLM client backed by persistent HTTP pools and router state."""

    def __init__(self, *, allow_legacy_cmd_shim: bool = False) -> None:
        self.allow_legacy_cmd_shim = bool(allow_legacy_cmd_shim)

    async def acomplete(self, request: ModelRequest) -> ChatCompletionResult:
        import modules.llm as llm_mod

        req_id = request.request_id or uuid.uuid4().hex[:8]
        caller = request.caller or "unknown"
        check = llm_mod.check_caller_task(caller, request.task_type)
        llm_mod._warn_caller_task_check(check, prefix="[LLM Async]")

        model_keys = llm_mod._task_model_keys(request.task_type, request.model_keys_override)
        preferred_model = (
            None
            if request.model_keys_override is not None or llm_mod.LLM_ROUTER_STRICT_ORDER
            else llm_mod.get_preferred_model(request.task_type)
        )
        if preferred_model and preferred_model in model_keys:
            model_keys = [preferred_model] + [m for m in model_keys if m != preferred_model]

        tools_payload = list(request.tools) if request.tools else None
        busy = ChatCompletionResult(text="❌ 系统繁忙，无法连接 AI。")

        for key in model_keys:
            if request.cancel_event is not None and request.cancel_event.is_set():
                return ChatCompletionResult(text="", finish_reason="cancelled")

            remaining = llm_mod._model_cooldown_remaining(key)
            if remaining > 0:
                continue
            raw_cfg = llm_mod.MODELS.get(key)
            if not raw_cfg:
                continue
            config = llm_mod._resolve_model_config(raw_cfg)
            attempts = llm_mod._build_attempt_order(config, key)
            t0 = time.time()

            for method_idx, method in enumerate(attempts):
                try:
                    usage_dict = None
                    if method == "openai":
                        result, usage_dict = await self._complete_openai_async(
                            request.messages,
                            config,
                            llm_mod=llm_mod,
                            timeout_sec=request.timeout_sec,
                            max_tokens=request.max_tokens,
                            tools=tools_payload,
                            tool_choice=request.tool_choice,
                            model_key=str(key),
                        )
                    elif method == "openai_responses":
                        raw_usage: dict[str, Any] = {}
                        result = await complete_openai_responses_async(
                            request.messages,
                            config,
                            timeout_sec=request.timeout_sec,
                            max_tokens=request.max_tokens,
                            tools=tools_payload,
                            tool_choice=request.tool_choice,
                            model_key=str(key),
                            usage_out=raw_usage,
                        )
                        if raw_usage:
                            usage_dict = extract_usage(raw_usage, method)
                    elif method == "gemini_native":
                        raw_usage = {}
                        result = await complete_gemini_native_async(
                            request.messages,
                            config,
                            timeout_sec=request.timeout_sec,
                            max_tokens=request.max_tokens,
                            tools=tools_payload,
                            model_key=str(key),
                            usage_out=raw_usage,
                        )
                        if raw_usage:
                            usage_dict = extract_usage(None, method, raw_json=raw_usage)
                    else:
                        raise RuntimeError(f"unsupported transport: {method}")

                    if (
                        self.allow_legacy_cmd_shim
                        and tools_payload
                        and not result.tool_calls
                        and "[CMD:" in result.text
                    ):
                        clean_txt, shim_calls = parse_legacy_cmd_fallback(result.text)
                        if shim_calls:
                            result = ChatCompletionResult(
                                text=clean_txt,
                                tool_calls=shim_calls,
                                model_key=result.model_key,
                                transport=result.transport,
                                finish_reason="tool_calls",
                                fc_skipped_reason=result.fc_skipped_reason,
                            )

                    llm_mod._clear_model_cooldown(key, summary="模型调用恢复")
                    llm_mod.record_success(key, method)
                    llm_mod.record_task_model_success(request.task_type, key)
                    metric_entry = {
                        "ts": time.time(),
                        "mode": "async",
                        "task_type": request.task_type,
                        "caller": caller,
                        "model_key": key,
                        "model_name": str(config.get("model") or ""),
                        "transport": method,
                        "success": True,
                        "duration_ms": int((time.time() - t0) * 1000),
                        "error": "",
                        "request_id": req_id,
                    }
                    if isinstance(usage_dict, dict):
                        metric_entry.update(
                            {
                                "prompt_tokens": usage_dict.get("prompt_tokens") or 0,
                                "cached_tokens": usage_dict.get("cached_tokens") or 0,
                                "reasoning_tokens": usage_dict.get("reasoning_tokens") or 0,
                                "completion_tokens": usage_dict.get("completion_tokens") or 0,
                                "total_tokens": usage_dict.get("total_tokens") or 0,
                            }
                        )
                    llm_mod._record_metric(metric_entry)
                    if isinstance(request.call_metadata, dict):
                        req_ctx = request.call_metadata.get("_request_context")
                        if req_ctx is not None and usage_dict is not None:
                            req_ctx.record_usage(usage_dict)
                        request.call_metadata.update(
                            {
                                "model_key": str(key),
                                "transport": str(method),
                                "fc_skipped_reason": result.fc_skipped_reason,
                            }
                        )
                    return result
                except Exception as exc:
                    safe_error = redact_sensitive_text(exc)
                    llm_mod.record_failure(key, method, safe_error)
                    llm_mod._record_metric(
                        {
                            "ts": time.time(),
                            "mode": "async",
                            "task_type": request.task_type,
                            "caller": caller,
                            "model_key": key,
                            "transport": method,
                            "success": False,
                            "duration_ms": int((time.time() - t0) * 1000),
                            "error": safe_error[:300],
                            "request_id": req_id,
                        }
                    )
                    cooldown_delay = llm_mod._start_model_cooldown(
                        key,
                        exc,
                        all_transports_failed=method_idx >= len(attempts) - 1,
                    )
                    if cooldown_delay is not None:
                        break
                    continue

        return busy

    async def _complete_openai_async(
        self,
        messages: Sequence[Dict[str, Any]],
        config: Dict[str, Any],
        *,
        llm_mod: Any,
        timeout_sec: float,
        max_tokens: Optional[int],
        tools: Optional[List[Dict[str, Any]]],
        tool_choice: Optional[str],
        model_key: str,
    ) -> tuple[ChatCompletionResult, Optional[dict]]:
        pooled_http = get_async_http_client(config.get("base_url", ""), timeout_sec)
        client = llm_mod.AsyncOpenAI(
            api_key=config["api_key"],
            base_url=config["base_url"],
            default_headers=default_http_headers(),
            http_client=pooled_http,
        )
        create_kwargs: Dict[str, Any] = {
            "model": config["model"],
            "messages": list(messages),
            "timeout": float(timeout_sec),
        }
        if max_tokens and int(max_tokens) > 0:
            create_kwargs["max_tokens"] = int(max_tokens)
        use_tools = bool(tools)
        fc_skipped = ""
        if use_tools:
            create_kwargs["tools"] = tools
            if tool_choice:
                create_kwargs["tool_choice"] = tool_choice

        try:
            response = await client.chat.completions.create(**create_kwargs)
        except Exception as tools_exc:
            if use_tools and is_tools_client_error(tools_exc):
                fallback_kwargs = dict(create_kwargs)
                fallback_kwargs.pop("tools", None)
                fallback_kwargs.pop("tool_choice", None)
                response = await client.chat.completions.create(**fallback_kwargs)
                fc_skipped = "tools_unsupported"
                use_tools = False
            else:
                raise

        message = response.choices[0].message
        content, tool_calls, _ = llm_mod._result_from_openai_message(
            message,
            allow_empty_text=bool(tools) and not fc_skipped,
            transport="openai",
        )
        finish_reason = str(getattr(response.choices[0], "finish_reason", "") or "")
        usage = extract_usage(response, "openai")
        return (
            ChatCompletionResult(
                text=str(content or ""),
                tool_calls=tool_calls,
                model_key=model_key,
                transport="openai",
                finish_reason=finish_reason,
                fc_skipped_reason=fc_skipped,
            ),
            usage,
        )

    async def astream(
        self, request: ModelRequest
    ) -> AsyncGenerator[ModelStreamEvent, None]:
        import modules.llm as llm_mod

        req_id = request.request_id or uuid.uuid4().hex[:8]
        caller = request.caller or "unknown"
        check = llm_mod.check_caller_task(caller, request.task_type)
        llm_mod._warn_caller_task_check(check, prefix="[LLM Stream]")

        model_keys = llm_mod._task_model_keys(request.task_type, request.model_keys_override)
        if not model_keys:
            yield ModelStreamEvent(kind="error", error="（配置错误：无可用模型）")
            return

        preferred_model = (
            None
            if request.model_keys_override is not None or llm_mod.LLM_ROUTER_STRICT_ORDER
            else llm_mod.get_preferred_model(request.task_type)
        )
        if preferred_model and preferred_model in model_keys:
            model_keys = [preferred_model] + [m for m in model_keys if m != preferred_model]

        tools_payload = list(request.tools) if request.tools else None

        for key in model_keys:
            if request.cancel_event is not None and request.cancel_event.is_set():
                yield ModelStreamEvent(kind="finish", finish_reason="cancelled")
                return

            remaining = llm_mod._model_cooldown_remaining(key)
            if remaining > 0:
                continue
            raw_cfg = llm_mod.MODELS.get(key)
            if not raw_cfg:
                continue
            config = llm_mod._resolve_model_config(raw_cfg)
            attempts = llm_mod._build_attempt_order(config, key)
            t0 = time.time()

            for method_idx, method in enumerate(attempts):
                emitted_output = False
                stream_usage_raw = None
                try:
                    if method == "openai":
                        gen = stream_openai_chat(
                            request.messages,
                            config,
                            async_openai_cls=llm_mod.AsyncOpenAI,
                            timeout_sec=request.timeout_sec,
                            max_tokens=request.max_tokens,
                            tools=tools_payload,
                            tool_choice=request.tool_choice,
                            cancel_event=request.cancel_event,
                            model_key=str(key),
                        )
                    elif method == "openai_responses":
                        gen = stream_openai_responses(
                            request.messages,
                            config,
                            timeout_sec=request.timeout_sec,
                            max_tokens=request.max_tokens,
                            tools=tools_payload,
                            tool_choice=request.tool_choice,
                            cancel_event=request.cancel_event,
                            model_key=str(key),
                        )
                    elif method == "gemini_native":
                        gen = stream_gemini_native(
                            request.messages,
                            config,
                            timeout_sec=request.timeout_sec,
                            max_tokens=request.max_tokens,
                            tools=tools_payload,
                            cancel_event=request.cancel_event,
                            model_key=str(key),
                        )
                    else:
                        raise RuntimeError(f"unsupported transport: {method}")

                    finish_event = None
                    async for evt in gen:
                        if evt.kind == "finish":
                            finish_event = evt
                            continue
                        if evt.kind in {"text_delta", "tool_calls"}:
                            emitted_output = True
                        if evt.kind == "usage":
                            stream_usage_raw = evt.usage
                        yield evt

                    if finish_event is None:
                        raise RuntimeError("Model stream ended without a finish event")
                    if finish_event.finish_reason == "cancelled":
                        yield finish_event
                        return

                    parsed_usage: Optional[dict] = None
                    if stream_usage_raw is not None:
                        if method == "gemini_native":
                            parsed_usage = extract_usage(
                                None, method, raw_json=stream_usage_raw
                            )
                        else:
                            parsed_usage = extract_usage(stream_usage_raw, method)

                    llm_mod._clear_model_cooldown(key, summary="模型调用恢复")
                    llm_mod.record_success(key, method)
                    llm_mod.record_task_model_success(request.task_type, key)
                    stream_metric = {
                        "ts": time.time(),
                        "mode": "stream",
                        "task_type": request.task_type,
                        "caller": caller,
                        "model_key": key,
                        "model_name": str(config.get("model") or ""),
                        "transport": method,
                        "success": True,
                        "duration_ms": int((time.time() - t0) * 1000),
                        "error": "",
                        "request_id": req_id,
                    }
                    if isinstance(parsed_usage, dict):
                        stream_metric.update(
                            {
                                "prompt_tokens": parsed_usage.get("prompt_tokens") or 0,
                                "cached_tokens": parsed_usage.get("cached_tokens") or 0,
                                "reasoning_tokens": parsed_usage.get("reasoning_tokens") or 0,
                                "completion_tokens": parsed_usage.get("completion_tokens") or 0,
                                "total_tokens": parsed_usage.get("total_tokens") or 0,
                            }
                        )
                    llm_mod._record_metric(stream_metric)
                    if isinstance(request.call_metadata, dict):
                        req_ctx = request.call_metadata.get("_request_context")
                        if req_ctx is not None and parsed_usage is not None:
                            req_ctx.record_usage(parsed_usage)
                    yield finish_event
                    return
                except Exception as exc:
                    safe_error = redact_sensitive_text(exc)
                    llm_mod.record_failure(key, method, safe_error)
                    llm_mod._record_metric(
                        {
                            "ts": time.time(),
                            "mode": "stream",
                            "task_type": request.task_type,
                            "caller": caller,
                            "model_key": key,
                            "transport": method,
                            "success": False,
                            "duration_ms": int((time.time() - t0) * 1000),
                            "error": safe_error[:300],
                            "request_id": req_id,
                        }
                    )
                    cooldown_delay = llm_mod._start_model_cooldown(
                        key,
                        exc,
                        all_transports_failed=method_idx >= len(attempts) - 1,
                    )
                    if emitted_output:
                        yield ModelStreamEvent(
                            kind="finish",
                            finish_reason="error",
                            error=safe_error[:300],
                            model_key=str(key),
                            transport=str(method),
                        )
                        return
                    if cooldown_delay is not None:
                        break
                    continue

        yield ModelStreamEvent(
            kind="error",
            error="（所有模型连接失败，请检查网络或 Key）",
        )

    async def collect_stream(
        self,
        request: ModelRequest,
        *,
        on_text_delta: Optional[Any] = None,
    ) -> StreamTurnAggregation:
        agg = StreamTurnAggregation()
        text_chunks: list[str] = []
        reasoning_chunks: list[str] = []
        calls: list[ToolCallRequest] = []

        async for evt in self.astream(request):
            if evt.model_key:
                agg.model_key = evt.model_key
            if evt.transport:
                agg.transport = evt.transport
            if evt.fc_skipped_reason:
                agg.fc_skipped_reason = evt.fc_skipped_reason

            if evt.kind == "text_delta" and evt.text:
                text_chunks.append(evt.text)
                if callable(on_text_delta):
                    res = on_text_delta(evt.text)
                    if asyncio.iscoroutine(res):
                        await res
            elif evt.kind == "reasoning_delta" and evt.text:
                reasoning_chunks.append(evt.text)
            elif evt.kind == "tool_calls" and evt.tool_calls:
                calls.extend(evt.tool_calls)
            elif evt.kind == "usage":
                agg.usage = evt.usage
            elif evt.kind == "finish":
                agg.finish_reason = evt.finish_reason
                if evt.finish_reason == "cancelled":
                    agg.interrupted = True
            elif evt.kind == "error" and evt.error and not text_chunks and not calls:
                text_chunks.append(evt.error)

        full_text = "".join(text_chunks)
        if (
            self.allow_legacy_cmd_shim
            and request.tools
            and not calls
            and "[CMD:" in full_text
        ):
            full_text, shim_calls = parse_legacy_cmd_fallback(full_text)
            calls.extend(shim_calls)

        agg.text = full_text
        agg.reasoning = "".join(reasoning_chunks)
        agg.tool_calls = tuple(calls)
        return agg


_DEFAULT_CLIENT: Optional[AsyncModelClient] = None


def get_async_model_client(*, allow_legacy_cmd_shim: bool = False) -> AsyncModelClient:
    global _DEFAULT_CLIENT
    if _DEFAULT_CLIENT is None or _DEFAULT_CLIENT.allow_legacy_cmd_shim != bool(
        allow_legacy_cmd_shim
    ):
        _DEFAULT_CLIENT = AsyncModelClient(allow_legacy_cmd_shim=allow_legacy_cmd_shim)
    return _DEFAULT_CLIENT
