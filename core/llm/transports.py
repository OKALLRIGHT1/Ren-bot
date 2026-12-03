"""Multi-protocol async transports: OpenAI Chat, OpenAI Responses, and Gemini Native.

All three protocols support:
- Persistent HTTP connection pooling
- Native Function Calling (tools + tool_calls + tool result messages)
- True async SSE streaming (both text deltas and tool call deltas)
- Cancellation via asyncio.Event
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, AsyncGenerator, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlencode

from core.llm.pool import default_http_headers, get_async_http_client
from core.llm.types import ChatCompletionResult, ModelStreamEvent, ToolCallRequest


def parse_tool_arguments(raw: Any) -> tuple[dict[str, Any], str]:
    if isinstance(raw, dict):
        return dict(raw), json.dumps(raw, ensure_ascii=False)
    text = str(raw or "").strip()
    if not text:
        return {}, ""
    try:
        parsed = json.loads(text)
    except Exception:
        return {}, text
    if isinstance(parsed, dict):
        return dict(parsed), text
    return {}, text


def extract_text_content(raw_content: Any) -> str:
    if isinstance(raw_content, str):
        return raw_content.strip()
    if isinstance(raw_content, list):
        parts: list[str] = []
        for item in raw_content:
            if not isinstance(item, dict):
                continue
            text = item.get("text")
            if isinstance(text, str) and text.strip():
                parts.append(text.strip())
        return "\n".join(parts).strip()
    return ""


def build_openai_compat_url(base_url: str, endpoint: str) -> str:
    try:
        from modules.model_catalog import join_openai_compat_url

        return join_openai_compat_url(base_url, endpoint)
    except Exception:
        base = str(base_url or "").strip().rstrip("/")
        if not base:
            raise ValueError("openai compatible call missing base_url")
        ep = str(endpoint or "").strip().lstrip("/")
        if not ep:
            raise ValueError("openai compatible call missing endpoint")
        if re.search(r"/v\d+$", base, re.IGNORECASE):
            return f"{base}/{ep}"
        return f"{base}/v1/{ep}"


def _auth_headers(api_key: str, *, sse: bool = False) -> dict[str, str]:
    headers = dict(default_http_headers())
    headers["Content-Type"] = "application/json"
    if sse:
        headers["Accept"] = "text/event-stream, application/json"
    key = str(api_key or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def is_tools_client_error(exc: BaseException) -> bool:
    status = getattr(exc, "status_code", None)
    resp = getattr(exc, "response", None)
    if status is None and resp is not None:
        status = getattr(resp, "status_code", None)
    if status in {401, 403, 408, 429}:
        return False
    if isinstance(status, int) and 400 <= status < 500:
        return True
    text = str(exc or "").lower()
    return any(
        token in text
        for token in (
            "tool_choice",
            "tool_calls",
            "function calling",
            "function_declarations",
            "unknown field",
            "unexpected keyword",
            "extra property",
            "does not support tool",
            "tools is not supported",
        )
    )


class _HttpStatusError(RuntimeError):
    def __init__(self, status_code: int, message: str, body: Any = None):
        super().__init__(message)
        self.status_code = int(status_code)
        self.body = body


# ---------------------------------------------------------------------------
# 1. OpenAI Chat Completions (Async + Stream + Tool Calls)
# ---------------------------------------------------------------------------


def _accumulate_delta_tool_calls(
    acc: dict[int, dict[str, str]], delta_calls: Any
) -> None:
    if not delta_calls:
        return
    for item in delta_calls:
        if isinstance(item, dict):
            idx = int(item.get("index", len(acc)))
            call_id = str(item.get("id") or "")
            fn = item.get("function") or {}
            fn_name = str(fn.get("name") or "") if isinstance(fn, dict) else ""
            fn_args = str(fn.get("arguments") or "") if isinstance(fn, dict) else ""
        else:
            idx = int(getattr(item, "index", len(acc)) or 0)
            call_id = str(getattr(item, "id", "") or "")
            fn = getattr(item, "function", None)
            fn_name = str(getattr(fn, "name", "") or "") if fn is not None else ""
            fn_args = str(getattr(fn, "arguments", "") or "") if fn is not None else ""

        slot = acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
        if call_id:
            slot["id"] = call_id
        if fn_name and not (slot["arguments"] and fn_name == slot["name"]):
            slot["name"] += fn_name
        if fn_args:
            slot["arguments"] += fn_args


def _finalize_accumulated_tool_calls(
    acc: dict[int, dict[str, str]]
) -> Tuple[ToolCallRequest, ...]:
    calls: list[ToolCallRequest] = []
    for idx in sorted(acc.keys()):
        slot = acc[idx]
        name = str(slot.get("name") or "").strip()
        if not name:
            continue
        call_id = str(slot.get("id") or "").strip() or f"call_{idx}"
        args_dict, raw_args = parse_tool_arguments(slot.get("arguments") or "")
        calls.append(
            ToolCallRequest(
                id=call_id,
                name=name,
                arguments=args_dict,
                raw_arguments=raw_args,
            )
        )
    return tuple(calls)


async def stream_openai_chat(
    messages: Sequence[Dict[str, Any]],
    config: Dict[str, Any],
    *,
    async_openai_cls: Callable[..., Any],
    timeout_sec: float = 25.0,
    max_tokens: Optional[int] = None,
    tools: Optional[Sequence[Dict[str, Any]]] = None,
    tool_choice: Optional[str] = "auto",
    cancel_event: Optional[asyncio.Event] = None,
    model_key: str = "",
) -> AsyncGenerator[ModelStreamEvent, None]:
    api_key = str(config.get("api_key") or "")
    base_url = str(config.get("base_url") or "")
    model_name = str(config.get("model") or "")
    pooled_http = get_async_http_client(base_url, timeout_sec)
    client = async_openai_cls(
        api_key=api_key,
        base_url=base_url,
        default_headers=default_http_headers(),
        http_client=pooled_http,
    )

    create_kwargs: Dict[str, Any] = {
        "model": model_name,
        "messages": list(messages),
        "stream": True,
        "timeout": float(timeout_sec),
        "stream_options": {"include_usage": True},
    }
    if max_tokens and int(max_tokens) > 0:
        create_kwargs["max_tokens"] = int(max_tokens)
    use_tools = bool(tools)
    if use_tools:
        create_kwargs["tools"] = list(tools or [])
        if tool_choice:
            create_kwargs["tool_choice"] = tool_choice

    fc_skipped = ""
    try:
        response = await client.chat.completions.create(**create_kwargs)
    except Exception as exc:
        if use_tools and is_tools_client_error(exc):
            fallback_kwargs = dict(create_kwargs)
            fallback_kwargs.pop("tools", None)
            fallback_kwargs.pop("tool_choice", None)
            fallback_kwargs.pop("stream_options", None)
            response = await client.chat.completions.create(**fallback_kwargs)
            fc_skipped = "tools_unsupported"
        elif "stream_options" in str(exc or "").lower():
            fallback_kwargs = dict(create_kwargs)
            fallback_kwargs.pop("stream_options", None)
            response = await client.chat.completions.create(**fallback_kwargs)
        else:
            raise

    tool_acc: dict[int, dict[str, str]] = {}
    finish_reason = ""
    stream_usage = None

    async for chunk in response:
        if cancel_event is not None and cancel_event.is_set():
            close_stream = getattr(response, "close", None)
            if callable(close_stream):
                res = close_stream()
                if asyncio.iscoroutine(res):
                    await res
            yield ModelStreamEvent(
                kind="finish",
                finish_reason="cancelled",
                model_key=model_key,
                transport="openai",
                fc_skipped_reason=fc_skipped,
            )
            return

        choices = getattr(chunk, "choices", None)
        if choices:
            first = choices[0]
            fr = getattr(first, "finish_reason", None)
            if fr:
                finish_reason = str(fr)
            delta = getattr(first, "delta", None)
            if delta is not None:
                reasoning = getattr(delta, "reasoning_content", None)
                if isinstance(reasoning, str) and reasoning:
                    yield ModelStreamEvent(
                        kind="reasoning_delta",
                        text=reasoning,
                        model_key=model_key,
                        transport="openai",
                    )
                content = getattr(delta, "content", None)
                if isinstance(content, str) and content:
                    yield ModelStreamEvent(
                        kind="text_delta",
                        text=content,
                        model_key=model_key,
                        transport="openai",
                    )
                delta_tc = getattr(delta, "tool_calls", None)
                if delta_tc:
                    _accumulate_delta_tool_calls(tool_acc, delta_tc)

        cu = getattr(chunk, "usage", None)
        if cu is not None:
            stream_usage = cu

    parsed_calls = _finalize_accumulated_tool_calls(tool_acc)
    if parsed_calls:
        yield ModelStreamEvent(
            kind="tool_calls",
            tool_calls=parsed_calls,
            model_key=model_key,
            transport="openai",
            fc_skipped_reason=fc_skipped,
        )
    if stream_usage is not None:
        yield ModelStreamEvent(
            kind="usage",
            usage={"usage": stream_usage},
            model_key=model_key,
            transport="openai",
        )
    yield ModelStreamEvent(
        kind="finish",
        finish_reason=finish_reason or ("tool_calls" if parsed_calls else "stop"),
        model_key=model_key,
        transport="openai",
        fc_skipped_reason=fc_skipped,
    )


# ---------------------------------------------------------------------------
# 2. OpenAI Responses API (Async + SSE Stream + Function Tools)
# ---------------------------------------------------------------------------


def messages_to_responses_payload(
    messages: Sequence[Dict[str, Any]],
    *,
    include_tool_items: bool = True,
) -> tuple[str, list[dict[str, Any]]]:
    instructions_parts: list[str] = []
    items: list[dict[str, Any]] = []
    seen_non_system = False
    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user").strip().lower()
        if role == "system":
            text = extract_text_content(msg.get("content", ""))
            if text:
                if not seen_non_system:
                    instructions_parts.append(text)
                else:
                    # Keep mid-conversation system context inline so prefix cache stays intact
                    items.append({"role": "user", "content": text})
            continue
        seen_non_system = True
        if role == "assistant" and include_tool_items and msg.get("tool_calls"):
            text = extract_text_content(msg.get("content", ""))
            if text:
                items.append({"role": "assistant", "content": text})
            for tc in msg.get("tool_calls") or ():
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                name = str(fn.get("name") or "").strip()
                if not name:
                    continue
                items.append(
                    {
                        "type": "function_call",
                        "call_id": str(tc.get("id") or "call_0"),
                        "name": name,
                        "arguments": str(fn.get("arguments") or "{}"),
                    }
                )
            continue
        if role == "tool" and include_tool_items:
            items.append(
                {
                    "type": "function_call_output",
                    "call_id": str(msg.get("tool_call_id") or "call_0"),
                    "output": str(msg.get("content") or ""),
                }
            )
            continue
        safe_role = role if role in {"user", "assistant"} else "user"
        content = msg.get("content", "")
        if safe_role == "user" and isinstance(content, list):
            parts = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "text" and part.get("text"):
                    parts.append({"type": "input_text", "text": part["text"]})
                elif part.get("type") == "image_url":
                    image = part.get("image_url") or {}
                    if isinstance(image, dict) and image.get("url"):
                        parts.append({"type": "input_image", "image_url": image["url"],
                                      **({"detail": image["detail"]} if image.get("detail") else {})})
            if any(part["type"] == "input_image" for part in parts):
                items.append({"role": safe_role, "content": parts})
                continue
        text = extract_text_content(content)
        if text:
            items.append({"role": safe_role, "content": text})

    if not items:
        items = [{"role": "user", "content": "你好"}]
    return "\n\n".join(instructions_parts).strip(), items


def openai_tools_to_responses_tools(
    tools: Optional[Sequence[Dict[str, Any]]]
) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for item in tools or ():
        if not isinstance(item, dict):
            continue
        fn = item.get("function") if isinstance(item.get("function"), dict) else item
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        converted.append(
            {
                "type": "function",
                "name": name,
                "description": str(fn.get("description") or ""),
                "parameters": fn.get("parameters")
                if isinstance(fn.get("parameters"), dict)
                else {"type": "object", "properties": {}},
            }
        )
    return converted


def parse_responses_json(data: Dict[str, Any]) -> tuple[str, Tuple[ToolCallRequest, ...], dict]:
    if not isinstance(data, dict):
        return "", (), {}
    texts: list[str] = []
    calls: list[ToolCallRequest] = []

    direct = data.get("output_text")
    if isinstance(direct, str) and direct.strip():
        texts.append(direct.strip())

    output = data.get("output")
    if isinstance(output, list):
        for idx, item in enumerate(output):
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type") or "").lower()
            if item_type == "function_call":
                name = str(item.get("name") or "").strip()
                if name:
                    args_dict, raw_args = parse_tool_arguments(item.get("arguments"))
                    calls.append(
                        ToolCallRequest(
                            id=str(item.get("call_id") or item.get("id") or f"call_{idx}"),
                            name=name,
                            arguments=args_dict,
                            raw_arguments=raw_args,
                        )
                    )
                continue
            if not texts:
                for part in item.get("content") or ():
                    if not isinstance(part, dict):
                        continue
                    for field_name in ("text", "output_text"):
                        val = part.get(field_name)
                        if isinstance(val, str) and val.strip():
                            texts.append(val.strip())

    if not texts and isinstance(data.get("choices"), list) and data["choices"]:
        first = data["choices"][0] if isinstance(data["choices"][0], dict) else {}
        msg = first.get("message") if isinstance(first.get("message"), dict) else {}
        plain = extract_text_content(msg.get("content", ""))
        if plain:
            texts.append(plain)

    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return "\n".join(texts).strip(), tuple(calls), usage


async def complete_openai_responses_async(
    messages: Sequence[Dict[str, Any]],
    config: Dict[str, Any],
    *,
    timeout_sec: float = 30.0,
    max_tokens: Optional[int] = None,
    tools: Optional[Sequence[Dict[str, Any]]] = None,
    tool_choice: Optional[str] = "auto",
    model_key: str = "",
    usage_out: Optional[Dict[str, Any]] = None,
) -> ChatCompletionResult:
    model_name = str(config.get("model") or "").strip()
    api_key = str(config.get("api_key") or "").strip()
    base_url = str(config.get("base_url") or "").strip()
    if not model_name or not base_url:
        raise ValueError("openai_responses missing model or base_url")

    url = build_openai_compat_url(base_url, "responses")
    client = get_async_http_client(base_url, timeout_sec)
    headers = _auth_headers(api_key)

    instructions, items = messages_to_responses_payload(messages, include_tool_items=True)
    payload: Dict[str, Any] = {"model": model_name, "input": items}
    if instructions:
        payload["instructions"] = instructions
    if max_tokens and int(max_tokens) > 0:
        payload["max_output_tokens"] = int(max_tokens)
    resp_tools = openai_tools_to_responses_tools(tools)
    fc_skipped = ""
    if resp_tools:
        payload["tools"] = resp_tools
        if tool_choice:
            payload["tool_choice"] = tool_choice

    resp = await client.post(url, headers=headers, json=payload, timeout=timeout_sec)
    if resp.status_code >= 400 and resp_tools and resp.status_code not in {401, 403, 408, 429}:
        # Retry without tools if upstream Responses proxy rejects function tools
        _, plain_items = messages_to_responses_payload(messages, include_tool_items=False)
        fallback_payload: Dict[str, Any] = {"model": model_name, "input": plain_items}
        if instructions:
            fallback_payload["instructions"] = instructions
        if max_tokens and int(max_tokens) > 0:
            fallback_payload["max_output_tokens"] = int(max_tokens)
        resp = await client.post(url, headers=headers, json=fallback_payload, timeout=timeout_sec)
        fc_skipped = "tools_unsupported"

    if resp.status_code >= 400:
        raise _HttpStatusError(
            resp.status_code,
            f"openai_responses HTTP {resp.status_code}: {resp.text[:280]}",
            body=resp.text,
        )

    data = resp.json()
    text, calls, parsed_usage = parse_responses_json(data)
    if isinstance(usage_out, dict) and parsed_usage:
        usage_out["usage"] = parsed_usage
    if not text and not calls:
        raise RuntimeError("openai_responses returned empty content")
    return ChatCompletionResult(
        text=text,
        tool_calls=calls,
        model_key=model_key,
        transport="openai_responses",
        finish_reason="tool_calls" if calls else "stop",
        fc_skipped_reason=fc_skipped,
    )


async def stream_openai_responses(
    messages: Sequence[Dict[str, Any]],
    config: Dict[str, Any],
    *,
    timeout_sec: float = 25.0,
    max_tokens: Optional[int] = None,
    tools: Optional[Sequence[Dict[str, Any]]] = None,
    tool_choice: Optional[str] = "auto",
    cancel_event: Optional[asyncio.Event] = None,
    model_key: str = "",
) -> AsyncGenerator[ModelStreamEvent, None]:
    model_name = str(config.get("model") or "").strip()
    api_key = str(config.get("api_key") or "").strip()
    base_url = str(config.get("base_url") or "").strip()
    if not model_name or not base_url:
        raise ValueError("openai_responses missing model or base_url")

    url = build_openai_compat_url(base_url, "responses")
    client = get_async_http_client(base_url, timeout_sec)
    headers = _auth_headers(api_key, sse=True)
    instructions, items = messages_to_responses_payload(messages, include_tool_items=True)
    payload: Dict[str, Any] = {"model": model_name, "input": items, "stream": True}
    if instructions:
        payload["instructions"] = instructions
    if max_tokens and int(max_tokens) > 0:
        payload["max_output_tokens"] = int(max_tokens)
    resp_tools = openai_tools_to_responses_tools(tools)
    if resp_tools:
        payload["tools"] = resp_tools
        if tool_choice:
            payload["tool_choice"] = tool_choice

    calls: list[ToolCallRequest] = []
    yielded_text = False
    fc_skipped = ""

    async def _run_responses_stream(active_payload: Dict[str, Any]):
        nonlocal yielded_text
        async with client.stream(
            "POST", url, headers=headers, json=active_payload, timeout=timeout_sec
        ) as resp:
            if resp.status_code >= 400:
                body_bytes = await resp.aread()
                body_text = body_bytes.decode("utf-8", errors="replace")
                raise _HttpStatusError(
                    resp.status_code,
                    f"openai_responses HTTP {resp.status_code}: {body_text[:280]}",
                    body=body_text,
                )

            ctype = str(resp.headers.get("content-type") or "").lower()
            if "event-stream" not in ctype:
                raw_bytes = await resp.aread()
                data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                text, parsed_calls, usage = parse_responses_json(data)
                if text:
                    yielded_text = True
                    yield ModelStreamEvent(
                        kind="text_delta",
                        text=text,
                        model_key=model_key,
                        transport="openai_responses",
                    )
                if parsed_calls:
                    calls.extend(parsed_calls)
                if usage:
                    yield ModelStreamEvent(
                        kind="usage",
                        usage={"usage": usage},
                        model_key=model_key,
                        transport="openai_responses",
                    )
                return

            async for line in resp.aiter_lines():
                if cancel_event is not None and cancel_event.is_set():
                    yield ModelStreamEvent(
                        kind="finish",
                        finish_reason="cancelled",
                        model_key=model_key,
                        transport="openai_responses",
                        fc_skipped_reason=fc_skipped,
                    )
                    return
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if not data_str or data_str == "[DONE]":
                    continue
                try:
                    evt = json.loads(data_str)
                except Exception:
                    continue
                if not isinstance(evt, dict):
                    continue
                evt_type = str(evt.get("type") or "")
                if evt_type == "response.output_text.delta":
                    delta = str(evt.get("delta") or "")
                    if delta:
                        yielded_text = True
                        yield ModelStreamEvent(
                            kind="text_delta",
                            text=delta,
                            model_key=model_key,
                            transport="openai_responses",
                        )
                elif evt_type == "response.output_item.done":
                    item = evt.get("item")
                    if isinstance(item, dict) and item.get("type") == "function_call":
                        name = str(item.get("name") or "").strip()
                        if name:
                            args_dict, raw_args = parse_tool_arguments(item.get("arguments"))
                            calls.append(
                                ToolCallRequest(
                                    id=str(
                                        item.get("call_id")
                                        or item.get("id")
                                        or f"call_{len(calls)}"
                                    ),
                                    name=name,
                                    arguments=args_dict,
                                    raw_arguments=raw_args,
                                )
                            )
                elif evt_type == "response.completed":
                    resp_obj = evt.get("response")
                    if isinstance(resp_obj, dict):
                        full_text, done_calls, usage = parse_responses_json(resp_obj)
                        if full_text and not yielded_text:
                            yielded_text = True
                            yield ModelStreamEvent(
                                kind="text_delta",
                                text=full_text,
                                model_key=model_key,
                                transport="openai_responses",
                            )
                        if done_calls and not calls:
                            calls.extend(done_calls)
                        if usage:
                            yield ModelStreamEvent(
                                kind="usage",
                                usage={"usage": usage},
                                model_key=model_key,
                                transport="openai_responses",
                            )

    try:
        async for ev in _run_responses_stream(payload):
            yield ev
            if ev.kind == "finish":
                return
    except _HttpStatusError as exc:
        if resp_tools and is_tools_client_error(exc):
            _, plain_items = messages_to_responses_payload(messages, include_tool_items=False)
            fallback_payload: Dict[str, Any] = {
                "model": model_name,
                "input": plain_items,
                "stream": True,
            }
            if instructions:
                fallback_payload["instructions"] = instructions
            if max_tokens and int(max_tokens) > 0:
                fallback_payload["max_output_tokens"] = int(max_tokens)
            fc_skipped = "tools_unsupported"
            async for ev in _run_responses_stream(fallback_payload):
                yield ev
                if ev.kind == "finish":
                    return
        else:
            raise

    if calls:
        yield ModelStreamEvent(
            kind="tool_calls",
            tool_calls=tuple(calls),
            model_key=model_key,
            transport="openai_responses",
            fc_skipped_reason=fc_skipped,
        )
    yield ModelStreamEvent(
        kind="finish",
        finish_reason="tool_calls" if calls else "stop",
        model_key=model_key,
        transport="openai_responses",
        fc_skipped_reason=fc_skipped,
    )


# ---------------------------------------------------------------------------
# 3. Gemini Native v1beta (Async + SSE Stream + systemInstruction + Tools)
# ---------------------------------------------------------------------------


def build_gemini_native_url(
    base_url: str, model_name: str, api_key: str, *, stream: bool = False
) -> tuple[str, dict[str, str]]:
    base = str(base_url or "").strip().rstrip("/")
    base = re.sub(r"/v\d+(?:beta)?$", "", base, flags=re.IGNORECASE)
    if not base:
        base = "https://generativelanguage.googleapis.com"
    action = "streamGenerateContent" if stream else "generateContent"
    url = f"{base}/v1beta/models/{model_name}:{action}"
    query_params: dict[str, str] = {}
    if stream:
        query_params["alt"] = "sse"
    use_query_key = bool(api_key and api_key.startswith("AIza"))
    if use_query_key:
        query_params["key"] = api_key
    if query_params:
        url = f"{url}?{urlencode(query_params)}"
    headers = _auth_headers("" if use_query_key else api_key, sse=stream)
    return url, headers


def _sanitize_gemini_schema(schema: Any) -> Any:
    """Strip JSON Schema keywords rejected by Gemini v1beta functionDeclarations."""
    if isinstance(schema, dict):
        cleaned: dict[str, Any] = {}
        for k, v in schema.items():
            if k in {"additionalProperties", "$schema", "strict", "default"}:
                continue
            cleaned[k] = _sanitize_gemini_schema(v)
        return cleaned
    if isinstance(schema, list):
        return [_sanitize_gemini_schema(item) for item in schema]
    return schema


def openai_tools_to_gemini_tools(
    tools: Optional[Sequence[Dict[str, Any]]]
) -> list[dict[str, Any]]:
    declarations: list[dict[str, Any]] = []
    for item in tools or ():
        if not isinstance(item, dict):
            continue
        fn = item.get("function") if isinstance(item.get("function"), dict) else item
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        decl: dict[str, Any] = {
            "name": name,
            "description": str(fn.get("description") or ""),
        }
        params = fn.get("parameters")
        if isinstance(params, dict) and params.get("properties"):
            decl["parameters"] = _sanitize_gemini_schema(params)
        declarations.append(decl)
    return [{"functionDeclarations": declarations}] if declarations else []


def _content_to_gemini_parts(raw_content: Any) -> list[dict[str, Any]]:
    if isinstance(raw_content, str):
        text = raw_content.strip()
        return [{"text": text}] if text else []
    if isinstance(raw_content, list):
        parts: list[dict[str, Any]] = []
        for item in raw_content:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type") or "")
            if item_type == "text":
                t = str(item.get("text") or "").strip()
                if t:
                    parts.append({"text": t})
            elif item_type == "image_url":
                img_url = str((item.get("image_url") or {}).get("url") or "")
                m = re.match(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.+)$", img_url, re.S)
                if m:
                    parts.append(
                        {
                            "inlineData": {
                                "mimeType": m.group(1),
                                "data": m.group(2),
                            }
                        }
                    )
        return parts
    return []


def messages_to_gemini_payload(
    messages: Sequence[Dict[str, Any]],
    *,
    tools: Optional[Sequence[Dict[str, Any]]] = None,
    max_tokens: Optional[int] = None,
    temperature: float = 0.7,
) -> Dict[str, Any]:
    system_parts: list[dict[str, str]] = []
    contents: list[dict[str, Any]] = []
    call_id_to_name: dict[str, str] = {}
    seen_non_system = False

    for msg in messages or ():
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user").strip().lower()
        if role == "system":
            sys_text = extract_text_content(msg.get("content", ""))
            if sys_text:
                if not seen_non_system:
                    system_parts.append({"text": sys_text})
                else:
                    # Never hoist mid-conversation system context into cached systemInstruction
                    contents.append({"role": "user", "parts": [{"text": sys_text}]})
            continue
        seen_non_system = True
        if role == "assistant":
            parts = _content_to_gemini_parts(msg.get("content"))
            for tc in msg.get("tool_calls") or ():
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                fn_name = str(fn.get("name") or "").strip()
                tc_id = str(tc.get("id") or "")
                if fn_name:
                    if tc_id:
                        call_id_to_name[tc_id] = fn_name
                    args_dict, _ = parse_tool_arguments(fn.get("arguments"))
                    parts.append({"functionCall": {"name": fn_name, "args": args_dict}})
            if parts:
                contents.append({"role": "model", "parts": parts})
            continue
        if role == "tool":
            tc_id = str(msg.get("tool_call_id") or "")
            fn_name = call_id_to_name.get(tc_id) or str(msg.get("name") or "tool")
            parts = [
                {
                    "functionResponse": {
                        "name": fn_name,
                        "response": {"result": str(msg.get("content") or "")},
                    }
                }
            ]
            contents.append({"role": "user", "parts": parts})
            continue

        parts = _content_to_gemini_parts(msg.get("content"))
        if parts:
            contents.append({"role": "user", "parts": parts})

    if not contents:
        contents = [{"role": "user", "parts": [{"text": "你好"}]}]

    gen_cfg: dict[str, Any] = {"temperature": float(temperature)}
    if max_tokens and int(max_tokens) > 0:
        gen_cfg["maxOutputTokens"] = int(max_tokens)

    payload: dict[str, Any] = {
        "contents": contents,
        "generationConfig": gen_cfg,
    }
    if system_parts:
        payload["systemInstruction"] = {"parts": system_parts}
    gemini_tools = openai_tools_to_gemini_tools(tools)
    if gemini_tools:
        payload["tools"] = gemini_tools
    return payload


def parse_gemini_candidate_parts(
    data: Dict[str, Any], *, call_offset: int = 0
) -> tuple[str, Tuple[ToolCallRequest, ...], Optional[dict]]:
    if not isinstance(data, dict):
        return "", (), None
    cands = data.get("candidates") or []
    texts: list[str] = []
    calls: list[ToolCallRequest] = []
    if cands and isinstance(cands[0], dict):
        content = cands[0].get("content") or {}
        parts = content.get("parts") if isinstance(content, dict) else []
        for idx, part in enumerate(parts or ()):
            if not isinstance(part, dict):
                continue
            if part.get("thought") is True:
                continue
            t = part.get("text")
            if isinstance(t, str) and t:
                texts.append(t)
            fc = part.get("functionCall")
            if isinstance(fc, dict):
                name = str(fc.get("name") or "").strip()
                if name:
                    args_dict, raw_args = parse_tool_arguments(fc.get("args") or {})
                    calls.append(
                        ToolCallRequest(
                            id=f"gemini_call_{call_offset + idx}",
                            name=name,
                            arguments=args_dict,
                            raw_arguments=raw_args,
                        )
                    )
    usage = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else None
    return "".join(texts), tuple(calls), usage


async def complete_gemini_native_async(
    messages: Sequence[Dict[str, Any]],
    config: Dict[str, Any],
    *,
    timeout_sec: float = 30.0,
    max_tokens: Optional[int] = None,
    tools: Optional[Sequence[Dict[str, Any]]] = None,
    model_key: str = "",
    usage_out: Optional[Dict[str, Any]] = None,
) -> ChatCompletionResult:
    model_name = str(config.get("model") or "").strip()
    api_key = str(config.get("api_key") or "").strip()
    base_url = str(config.get("base_url") or "").strip()
    if not model_name:
        raise ValueError("gemini_native call missing model")

    url, headers = build_gemini_native_url(base_url, model_name, api_key, stream=False)
    client = get_async_http_client(base_url or "https://generativelanguage.googleapis.com", timeout_sec)
    payload = messages_to_gemini_payload(messages, tools=tools, max_tokens=max_tokens)
    fc_skipped = ""

    resp = await client.post(url, headers=headers, json=payload, timeout=timeout_sec)
    if resp.status_code >= 400 and tools and resp.status_code not in {401, 403, 408, 429}:
        fallback_payload = messages_to_gemini_payload(messages, tools=None, max_tokens=max_tokens)
        resp = await client.post(url, headers=headers, json=fallback_payload, timeout=timeout_sec)
        fc_skipped = "tools_unsupported"

    if resp.status_code >= 400:
        raise _HttpStatusError(
            resp.status_code,
            f"gemini_native HTTP {resp.status_code}: {resp.text[:280]}",
            body=resp.text,
        )

    data = resp.json()
    text, calls, parsed_usage = parse_gemini_candidate_parts(data)
    if isinstance(usage_out, dict) and parsed_usage:
        usage_out["usageMetadata"] = parsed_usage
    text = text.strip()
    if not text and not calls:
        raise RuntimeError("gemini_native returned empty content")
    return ChatCompletionResult(
        text=text,
        tool_calls=calls,
        model_key=model_key,
        transport="gemini_native",
        finish_reason="tool_calls" if calls else "stop",
        fc_skipped_reason=fc_skipped,
    )


async def stream_gemini_native(
    messages: Sequence[Dict[str, Any]],
    config: Dict[str, Any],
    *,
    timeout_sec: float = 25.0,
    max_tokens: Optional[int] = None,
    tools: Optional[Sequence[Dict[str, Any]]] = None,
    cancel_event: Optional[asyncio.Event] = None,
    model_key: str = "",
) -> AsyncGenerator[ModelStreamEvent, None]:
    model_name = str(config.get("model") or "").strip()
    api_key = str(config.get("api_key") or "").strip()
    base_url = str(config.get("base_url") or "").strip()
    if not model_name:
        raise ValueError("gemini_native call missing model")

    url, headers = build_gemini_native_url(base_url, model_name, api_key, stream=True)
    client = get_async_http_client(base_url or "https://generativelanguage.googleapis.com", timeout_sec)
    payload = messages_to_gemini_payload(messages, tools=tools, max_tokens=max_tokens)

    all_calls: list[ToolCallRequest] = []
    last_usage: Optional[dict] = None
    fc_skipped = ""

    async def _run_gemini_stream(active_payload: Dict[str, Any]):
        nonlocal last_usage
        async with client.stream(
            "POST", url, headers=headers, json=active_payload, timeout=timeout_sec
        ) as resp:
            if resp.status_code >= 400:
                body_bytes = await resp.aread()
                body_text = body_bytes.decode("utf-8", errors="replace")
                raise _HttpStatusError(
                    resp.status_code,
                    f"gemini_native HTTP {resp.status_code}: {body_text[:280]}",
                    body=body_text,
                )

            ctype = str(resp.headers.get("content-type") or "").lower()
            if "event-stream" not in ctype:
                raw_bytes = await resp.aread()
                parsed_json = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                frames = parsed_json if isinstance(parsed_json, list) else [parsed_json]
                for frame in frames:
                    text, calls, usage = parse_gemini_candidate_parts(
                        frame, call_offset=len(all_calls)
                    )
                    if text:
                        yield ModelStreamEvent(
                            kind="text_delta",
                            text=text,
                            model_key=model_key,
                            transport="gemini_native",
                        )
                    if calls:
                        all_calls.extend(calls)
                    if usage:
                        last_usage = usage
            else:
                async for line in resp.aiter_lines():
                    if cancel_event is not None and cancel_event.is_set():
                        yield ModelStreamEvent(
                            kind="finish",
                            finish_reason="cancelled",
                            model_key=model_key,
                            transport="gemini_native",
                            fc_skipped_reason=fc_skipped,
                        )
                        return
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        frame = json.loads(data_str)
                    except Exception:
                        continue
                    text, calls, usage = parse_gemini_candidate_parts(
                        frame, call_offset=len(all_calls)
                    )
                    if text:
                        yield ModelStreamEvent(
                            kind="text_delta",
                            text=text,
                            model_key=model_key,
                            transport="gemini_native",
                        )
                    if calls:
                        all_calls.extend(calls)
                    if usage:
                        last_usage = usage

    try:
        async for ev in _run_gemini_stream(payload):
            yield ev
            if ev.kind == "finish":
                return
    except _HttpStatusError as exc:
        if tools and is_tools_client_error(exc):
            fallback_payload = messages_to_gemini_payload(
                messages, tools=None, max_tokens=max_tokens
            )
            fc_skipped = "tools_unsupported"
            async for ev in _run_gemini_stream(fallback_payload):
                yield ev
                if ev.kind == "finish":
                    return
        else:
            raise

    if all_calls:
        yield ModelStreamEvent(
            kind="tool_calls",
            tool_calls=tuple(all_calls),
            model_key=model_key,
            transport="gemini_native",
            fc_skipped_reason=fc_skipped,
        )
    if last_usage:
        yield ModelStreamEvent(
            kind="usage",
            usage={"usageMetadata": last_usage},
            model_key=model_key,
            transport="gemini_native",
        )
    yield ModelStreamEvent(
        kind="finish",
        finish_reason="tool_calls" if all_calls else "stop",
        model_key=model_key,
        transport="gemini_native",
        fc_skipped_reason=fc_skipped,
    )
