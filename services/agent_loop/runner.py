"""Unified Event-Driven AgentLoop (Turn -> N x Step) with Streaming, Parallel FC, and Cancellation."""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Set, Tuple

from core.extension_bus import ExtensionBus, ToolExecutionOutput
from core.llm.client import AsyncModelClient, get_async_model_client
from core.llm.types import ModelRequest, ToolCallRequest
from core.prompt_composer import ComposedPrompt, PromptComposer
from services.agent_loop.profiles import ChannelProfile, resolve_channel_profile
from services.chat_support import output_coordinator
from services.security.actor import resolve_actor_context

_EMO_TAG_RE = re.compile(r"<\s*emo\s*=\s*([a-zA-Z_]+)\s*>", flags=re.IGNORECASE)
_PURE_GREETING_SET = frozenset(
    {"你好", "嗨", "hi", "hello", "早", "早安", "早上好", "晚安", "在吗", "在不在", "嗯", "哦"}
)
_FLUSH_PUNCT = tuple("。！？!?\n")


def _assistant_tool_call_msg(text: str, calls: Sequence[ToolCallRequest]) -> Dict[str, Any]:
    serialized = []
    for c in calls:
        raw_args = c.raw_arguments or json.dumps(c.arguments or {}, ensure_ascii=False)
        serialized.append(
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": raw_args},
            }
        )
    return {
        "role": "assistant",
        "content": text.strip() or None,
        "tool_calls": serialized,
    }


def _tool_result_msg(out: ToolExecutionOutput) -> Dict[str, Any]:
    content = str(out.content or "")
    if len(content) > 2000:
        content = content[:1980] + "\n...[truncated]"
    return {
        "role": "tool",
        "tool_call_id": out.call_id,
        "content": content,
    }


def _is_instant_greeting(text: str) -> bool:
    clean = re.sub(r"[~!！?？。，,\s]+", "", str(text or "").strip().lower())
    return clean in _PURE_GREETING_SET


@dataclass
class TurnInput:
    user_text: str
    ctx: Dict[str, Any]
    session_key: str
    person_id: str = "owner"
    character_id: str = "default"
    core_persona: str = ""
    character_profile_text: str = ""
    history_messages: Sequence[Dict[str, Any]] = ()
    recalled_memories: str = ""
    active_tasks: str = ""
    knowledge_snippets: str = ""
    channel_context: str = ""
    preface_text: str = ""
    output_profile: Dict[str, Any] = field(default_factory=dict)
    live2d_enabled: bool = False
    pending_images: Sequence[str] = ()
    start_emo: str = "neutral"
    start_intensity: float = 0.4


@dataclass
class AgentTurnOutcome:
    reply: str
    emotion: str = "neutral"
    triggered_tools: bool = False
    used_tools: List[str] = field(default_factory=list)
    steps: int = 1
    streamed_to_presenter: bool = False
    interrupted: bool = False
    requires_confirmation: bool = False
    l0_hash: str = ""
    l1_hash: str = ""
    latency_ms: int = 0
    model_failed: bool = False
    gateway_images: List[Dict[str, Any]] = field(default_factory=list)


class UnifiedAgentLoop:
    """Single event-driven loop handling Companion chat, Utility group chat, Native FC, and SubAgents."""

    def __init__(
        self,
        *,
        extension_bus: ExtensionBus,
        model_client: Optional[AsyncModelClient] = None,
        smart_memory: Any = None,
        companion_mind: Any = None,
        event_bus: Any = None,
        deliver_image_fn: Optional[Callable[..., Awaitable[bool]]] = None,
        schedule_image_cleanup: Optional[Callable[[str], None]] = None,
        clean_text_fn: Optional[Callable[[str], str]] = None,
        apply_catchphrase_fn: Optional[Callable[[str], str]] = None,
        normalize_emo_fn: Optional[Callable[[str], Optional[str]]] = None,
        logger: Any = None,
    ) -> None:
        self.deliver_image_fn = deliver_image_fn
        self.schedule_image_cleanup = schedule_image_cleanup
        self.extension_bus = extension_bus
        self.model_client = model_client or get_async_model_client()
        self.smart_memory = smart_memory
        self.companion_mind = companion_mind
        self.event_bus = event_bus
        self.clean_text_fn = clean_text_fn or (lambda s: s)
        self.apply_catchphrase_fn = apply_catchphrase_fn or (lambda s: s)
        self.normalize_emo_fn = normalize_emo_fn or (lambda s: str(s or "").lower() or "neutral")
        self.logger = logger

        # Active cancellation tokens per session for steering/barge-in on rapid follow-up messages
        self._active_turns: Dict[str, Tuple[str, asyncio.Event]] = {}

    def cancel_session_turn(self, session_key: str) -> bool:
        key = str(session_key or "").strip()
        if not key:
            return False
        existing = self._active_turns.get(key)
        if existing is None:
            return False
        _turn_id, cancel_ev = existing
        cancel_ev.set()
        return True

    async def _emit(self, event_name: str, **payload: Any) -> None:
        if self.event_bus is not None and hasattr(self.event_bus, "emit"):
            try:
                await self.event_bus.emit(event_name, **payload)
            except Exception:
                pass

    def _extract_leading_emo(self, text: str, fallback: str) -> Tuple[str, str, bool]:
        m = _EMO_TAG_RE.search(text or "")
        if not m:
            return fallback, _EMO_TAG_RE.sub("", text or ""), False
        norm = self.normalize_emo_fn(m.group(1)) or fallback
        cleaned = _EMO_TAG_RE.sub("", text or "").strip()
        return norm, cleaned, True

    async def run_turn(
        self,
        turn_in: TurnInput,
        *,
        profile: Optional[ChannelProfile] = None,
    ) -> AgentTurnOutcome:
        t0 = time.perf_counter()
        turn_id = uuid.uuid4().hex[:10]
        prof = profile or resolve_channel_profile(
            turn_in.ctx, output_profile=turn_in.output_profile
        )

        # Cancel any stale in-flight turn in the same session (conversational steering)
        cancel_event = asyncio.Event()
        if turn_in.session_key:
            self.cancel_session_turn(turn_in.session_key)
            self._active_turns[turn_in.session_key] = (turn_id, cancel_event)

        gateway_images: List[Dict[str, Any]] = []
        try:
            return await self._execute_turn_steps(
                gateway_images=gateway_images,
                turn_id=turn_id,
                turn_in=turn_in,
                prof=prof,
                cancel_event=cancel_event,
                t0=t0,
            )
        finally:
            if turn_in.session_key:
                current = self._active_turns.get(turn_in.session_key)
                if current and current[0] == turn_id:
                    self._active_turns.pop(turn_in.session_key, None)
            if self.schedule_image_cleanup:
                paths = dict.fromkeys(img["image_path"] for img in gateway_images if img.get("cleanup"))
                for path in paths:
                    try:
                        self.schedule_image_cleanup(path)
                    except Exception:
                        if self.logger:
                            self.logger.warning("Could not schedule image cleanup", exc_info=True)

    async def _image_delivery_failures(
        self, images: List[Dict[str, Any]], ctx: Dict[str, Any], cancel_event: asyncio.Event
    ) -> List[str]:
        failures = []
        if not images or self.deliver_image_fn is None or not resolve_actor_context(ctx).is_remote_qq:
            return failures
        for image in images:
            if cancel_event.is_set():
                break
            try:
                sent = await self.deliver_image_fn(image["image_path"], ctx, caption="")
            except Exception:
                sent = False
                if self.logger:
                    self.logger.warning("QQ image delivery failed", exc_info=True)
            if not sent:
                fallback = str(image.get("fallback_text") or "").strip()
                failures.append("图片发送失败。" + fallback)
        return failures

    async def _execute_turn_steps(
        self,
        *,
        turn_id: str,
        turn_in: TurnInput,
        prof: ChannelProfile,
        cancel_event: asyncio.Event,
        t0: float,
        gateway_images: List[Dict[str, Any]],
    ) -> AgentTurnOutcome:
        # 1. Assemble 4-layer byte-stable prompt
        core_mem_block = ""
        if prof.enable_core_memory and self.smart_memory is not None:
            core_mem_block = self.smart_memory.render_core_memory_block(
                turn_in.person_id, turn_in.character_id
            )

        affective_summary = ""
        if prof.enable_affective_state and self.companion_mind is not None:
            affective_summary = self.companion_mind.render_state_for_prompt(
                user_text=turn_in.user_text, character_id=turn_in.character_id
            )

        ext_snippets = (
            self.extension_bus.collect_context_snippets(turn_in.ctx)
            if prof.allow_owner_private_context
            else []
        )
        dir_hint = (
            ""
            if _is_instant_greeting(turn_in.user_text)
            else self.extension_bus.build_on_demand_directory_hint(turn_in.ctx)
        )
        channel_meta = (
            turn_in.ctx.get("channel_meta")
            if isinstance(turn_in.ctx, dict) and isinstance(turn_in.ctx.get("channel_meta"), dict)
            else {}
        )
        speaker_name = str(
            channel_meta.get("sender_name") or channel_meta.get("user_id") or ""
        ).strip()

        composed: ComposedPrompt = PromptComposer.compose(
            user_text=turn_in.user_text,
            core_persona=turn_in.core_persona,
            mode=prof.mode,
            is_owner=prof.is_owner_speaker,
            speaker_name=speaker_name,
            core_memory_block=core_mem_block,
            character_profile_text=turn_in.character_profile_text,
            history_messages=turn_in.history_messages,
            affective_summary=affective_summary,
            recalled_memories=turn_in.recalled_memories,
            active_tasks=turn_in.active_tasks if prof.allow_owner_private_context else "",
            knowledge_snippets=turn_in.knowledge_snippets,
            channel_context=turn_in.channel_context,
            extension_snippets=ext_snippets,
            tool_catalog_hint=dir_hint,
            pending_images=turn_in.pending_images,
        )

        messages = list(composed.messages)
        admitted_names: Set[str] = set()
        used_tools: List[str] = []
        triggered_any = False
        last_signature = ""

        await self._emit(
            "agent.turn.start",
            turn_id=turn_id,
            mode=prof.mode,
            channel=prof.channel_kind,
            l0_hash=composed.l0_hash,
            l1_hash=composed.l1_hash,
        )

        skip_tools_first_step = _is_instant_greeting(turn_in.user_text) and prof.mode == "companion"
        curr_emo = turn_in.start_emo or "neutral"
        final_reply = ""
        streamed_presenter = False

        # A final answer-only request can summarize the last allowed tool batch.
        for step_idx in range(1, prof.max_steps + 2):
            answer_only = step_idx > prof.max_steps
            if cancel_event.is_set():
                return AgentTurnOutcome(
                    reply="",
                    emotion=curr_emo,
                    triggered_tools=triggered_any,
                    used_tools=used_tools,
                    steps=step_idx,
                    interrupted=True,
                    l0_hash=composed.l0_hash,
                    l1_hash=composed.l1_hash,
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                )

            if answer_only or (skip_tools_first_step and step_idx == 1):
                step_specs = []
            else:
                step_specs = self.extension_bus.get_core_tools_for_turn(
                    ctx=turn_in.ctx,
                    mode=prof.mode,
                    extra_admitted_names=admitted_names,
                )
            openai_tools = [s.to_openai_tool() for s in step_specs] or None
            allowed_names = {s.name for s in step_specs}

            caller = prof.caller_name if step_idx == 1 else f"agent_loop_step_{step_idx}"
            req = ModelRequest(
                messages=messages,
                task_type="default",
                caller=caller,
                request_id=turn_id,
                timeout_sec=28.0,
                tools=openai_tools,
                tool_choice="auto" if openai_tools else None,
                cancel_event=cancel_event,
            )

            # Stream tokens incrementally while watching for tool calls
            step_text, step_calls, curr_emo, step_streamed, stop_reason = (
                await self._stream_single_step(
                    req=req,
                    turn_in=turn_in,
                    prof=prof,
                    curr_emo=curr_emo,
                    can_stream_ui=prof.stream_to_presenter,
                    already_started=streamed_presenter,
                )
            )
            streamed_presenter = streamed_presenter or step_streamed

            if cancel_event.is_set():
                stop_reason = "cancelled"
            if stop_reason:
                if step_streamed:
                    await self._emit(
                        "assistant.stream.end",
                        emotion=curr_emo,
                        speak=turn_in.output_profile.get("speak", True),
                        show_bubble=turn_in.output_profile.get("show_bubble", True),
                    )
                return AgentTurnOutcome(
                    reply=step_text,
                    emotion=curr_emo,
                    triggered_tools=triggered_any,
                    used_tools=used_tools,
                    steps=step_idx,
                    streamed_to_presenter=streamed_presenter,
                    interrupted=True,
                    model_failed=stop_reason == "error",
                    l0_hash=composed.l0_hash,
                    l1_hash=composed.l1_hash,
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                )

            # No tool calls -> final natural reply ready!
            if answer_only or not step_calls:
                final_reply = step_text.strip()
                if answer_only and not final_reply:
                    final_reply = "本轮工具调用次数已用完，暂时未能整理出最终答复。"
                    if streamed_presenter:
                        await self._emit(
                            "assistant.stream.feed",
                            chunk=final_reply,
                            emotion=curr_emo,
                            speak=turn_in.output_profile.get("speak", True),
                            show_bubble=turn_in.output_profile.get("show_bubble", True),
                        )
                break

            # Prevent identical repeated tool call loop
            sig = "|".join(
                f"{c.name}:{json.dumps(c.arguments or {}, sort_keys=True, ensure_ascii=False)}"
                for c in step_calls
            )
            if sig == last_signature:
                final_reply = step_text.strip() or "我已经查过同一项内容啦。"
                break
            last_signature = sig

            await self._emit("ui.status", text="Using capabilities...")
            outputs = await self.extension_bus.execute_tool_calls(
                step_calls,
                turn_in.ctx,
                allowed_tool_names=allowed_names,
            )

            messages.append(_assistant_tool_call_msg(step_text, step_calls))
            for out in outputs:
                messages.append(_tool_result_msg(out))
                if out.triggered:
                    triggered_any = True
                    used_tools.append(out.plugin_trigger or out.name)
                gw_img = (out.meta or {}).get("gateway_image")
                if isinstance(gw_img, dict) and gw_img.get("image_path"):
                    gateway_images.append(dict(gw_img, image_path=str(gw_img["image_path"]).strip()))
                admitted_from_search = (out.meta or {}).get("admitted_names") or []
                for adm in admitted_from_search:
                    admitted_names.add(str(adm))

            await self._emit(
                "agent.tool.executed",
                turn_id=turn_id,
                step=step_idx,
                tools=[o.name for o in outputs],
            )

            # High-risk confirmation required -> pause turn and surface prompt immediately
            confirm_hit = next((o for o in outputs if o.requires_confirmation), None)
            if confirm_hit is not None:
                if streamed_presenter:
                    await self._emit(
                        "assistant.stream.end",
                        emotion="neutral",
                        speak=turn_in.output_profile.get("speak", True),
                        show_bubble=turn_in.output_profile.get("show_bubble", True),
                    )
                failures = await self._image_delivery_failures(gateway_images, turn_in.ctx, cancel_event)
                if cancel_event.is_set():
                    return AgentTurnOutcome(reply="", interrupted=True, steps=step_idx)
                final_reply = "\n".join([*failures, confirm_hit.confirmation_prompt or confirm_hit.content])
                return AgentTurnOutcome(
                    reply=final_reply,
                    emotion="neutral",
                    triggered_tools=True,
                    used_tools=used_tools,
                    steps=step_idx,
                    streamed_to_presenter=False,
                    requires_confirmation=True,
                    l0_hash=composed.l0_hash,
                    l1_hash=composed.l1_hash,
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                    gateway_images=gateway_images,
                )

        failures = await self._image_delivery_failures(gateway_images, turn_in.ctx, cancel_event)
        if failures:
            final_reply = "\n".join(failures)
        if cancel_event.is_set():
            if streamed_presenter:
                await self._emit("assistant.stream.end", emotion=curr_emo,
                                 speak=turn_in.output_profile.get("speak", True),
                                 show_bubble=turn_in.output_profile.get("show_bubble", True))
            return AgentTurnOutcome(reply="", interrupted=True, steps=step_idx)
        # Post-process reply (strip residual tags, apply character catchphrase)
        curr_emo, cleaned_reply, _seen = self._extract_leading_emo(final_reply, curr_emo)
        cleaned_reply = self.clean_text_fn(cleaned_reply).strip()
        if turn_in.preface_text and turn_in.preface_text not in cleaned_reply:
            cleaned_reply = f"{turn_in.preface_text.strip()}||{cleaned_reply}" if cleaned_reply else turn_in.preface_text.strip()
        if cleaned_reply:
            with_cp = self.apply_catchphrase_fn(cleaned_reply)
            if streamed_presenter and with_cp != cleaned_reply and with_cp.startswith(cleaned_reply):
                tail_cp = with_cp[len(cleaned_reply) :]
                if tail_cp:
                    await self._emit(
                        "assistant.stream.feed",
                        chunk=tail_cp,
                        emotion=curr_emo,
                        speak=turn_in.output_profile.get("speak", True),
                        show_bubble=turn_in.output_profile.get("show_bubble", True),
                    )
            cleaned_reply = with_cp

        if streamed_presenter:
            await self._emit(
                "assistant.stream.end",
                emotion=curr_emo,
                speak=turn_in.output_profile.get("speak", True),
                show_bubble=turn_in.output_profile.get("show_bubble", True),
            )

        # Update Companion Mind affective state ONLY for Master-synced channels;
        # Queue turn for Sleep-Time consolidation strictly scoped by person_id
        if cleaned_reply:
            if (
                prof.sync_with_desktop
                and prof.enable_affective_state
                and self.companion_mind is not None
            ):
                self.companion_mind.on_turn_completed(
                    user_text=turn_in.user_text,
                    reply_text=cleaned_reply,
                    reply_emotion=curr_emo,
                )
            if prof.enable_core_memory and self.smart_memory is not None:
                self.smart_memory.record_turn_for_sleep(
                    person_id=turn_in.person_id,
                    character_id=turn_in.character_id,
                    user_text=turn_in.user_text,
                    assistant_text=cleaned_reply,
                    emotion=curr_emo,
                )

        latency_ms = int((time.perf_counter() - t0) * 1000)
        await self._emit(
            "agent.turn.end",
            turn_id=turn_id,
            emotion=curr_emo,
            used_tools=used_tools,
            latency_ms=latency_ms,
        )
        return AgentTurnOutcome(
            reply=cleaned_reply,
            emotion=curr_emo,
            triggered_tools=triggered_any,
            used_tools=used_tools,
            steps=step_idx,
            streamed_to_presenter=streamed_presenter,
            l0_hash=composed.l0_hash,
            l1_hash=composed.l1_hash,
            latency_ms=latency_ms,
            gateway_images=gateway_images,
        )

    async def _stream_single_step(
        self,
        *,
        req: ModelRequest,
        turn_in: TurnInput,
        prof: ChannelProfile,
        curr_emo: str,
        can_stream_ui: bool,
        already_started: bool = False,
    ) -> Tuple[str, Tuple[ToolCallRequest, ...], str, bool, str]:
        """Stream a single step; emit live text/TTS chunks on Desktop when no tool call is in progress."""
        raw_buffer = ""
        emitted_parts: List[str] = []
        calls: List[ToolCallRequest] = []
        stream_started = bool(already_started)
        emo_resolved = False
        stop_reason = ""

        async def _ensure_stream_started() -> None:
            nonlocal stream_started
            if stream_started:
                return
            stream_started = True
            await self._emit("ui.status", text="Streaming...")
            await self._emit(
                "assistant.stream.start",
                interrupt=True,
                speak=turn_in.output_profile.get("speak", True),
                show_bubble=turn_in.output_profile.get("show_bubble", True),
                append_ui=output_coordinator.should_pace_assistant_ui(
                    turn_in.output_profile
                ),
            )
            if turn_in.preface_text:
                await self._emit(
                    "assistant.stream.feed",
                    chunk=turn_in.preface_text.strip() + "\n",
                    emotion=curr_emo,
                    speak=turn_in.output_profile.get("speak", True),
                    show_bubble=turn_in.output_profile.get("show_bubble", True),
                )

        async def _flush_chunk(piece: str, *, bubble_break: bool = False) -> None:
            clean_piece = piece.replace("||", "\n").strip()
            clean_piece = self.clean_text_fn(clean_piece)
            if not clean_piece:
                return
            await _ensure_stream_started()
            emitted_parts.append(clean_piece + ("\n" if bubble_break else ""))
            await self._emit(
                "assistant.stream.feed",
                chunk=clean_piece + ("\n" if bubble_break else ""),
                emotion=curr_emo,
                speak=turn_in.output_profile.get("speak", True),
                show_bubble=turn_in.output_profile.get("show_bubble", True),
            )

        async for evt in self.model_client.astream(req):
            if evt.kind == "tool_calls" and evt.tool_calls:
                calls.extend(evt.tool_calls)
                continue
            if evt.kind == "finish":
                if evt.finish_reason in {"cancelled", "error"}:
                    stop_reason = evt.finish_reason
                break
            if evt.kind == "error":
                stop_reason = "error"
                break
            if evt.kind != "text_delta" or not evt.text:
                continue

            raw_buffer += evt.text

            # Detect leading <emo=xxx> as soon as `>` arrives
            if not emo_resolved and ">" in raw_buffer:
                detected_emo, stripped, found = self._extract_leading_emo(raw_buffer, curr_emo)
                if found:
                    curr_emo = detected_emo
                    raw_buffer = stripped
                    emo_resolved = True
                    if turn_in.live2d_enabled:
                        await self._emit(
                            "live2d.emotion",
                            emotion=curr_emo,
                            intensity=0.55,
                            prefer_motion=False,
                            reason="agent_loop_stream_emo",
                        )
                elif len(raw_buffer) > 28 and "<" not in raw_buffer:
                    emo_resolved = True

            if not can_stream_ui or calls:
                continue

            # Wait until leading <emo=...> tag finishes before flushing first characters
            if not emo_resolved and raw_buffer.lstrip().startswith("<") and len(raw_buffer) < 28:
                continue

            # Flush on natural sentence punctuation or explicit `||` bubble boundary
            if "||" in raw_buffer:
                head, tail = raw_buffer.split("||", 1)
                raw_buffer = tail
                await _flush_chunk(head, bubble_break=True)
            elif len(raw_buffer) >= 12 and any(p in raw_buffer for p in _FLUSH_PUNCT):
                last_idx = max(raw_buffer.rfind(p) for p in _FLUSH_PUNCT)
                if last_idx >= 0:
                    head = raw_buffer[: last_idx + 1]
                    raw_buffer = raw_buffer[last_idx + 1 :]
                    await _flush_chunk(head)

        full_emitted = "".join(emitted_parts)
        if calls:
            # Tool step: return full raw text + tool calls without prematurely ending UI stream
            return (full_emitted + raw_buffer).strip(), tuple(calls), curr_emo, stream_started, stop_reason

        if can_stream_ui and raw_buffer.strip() and not stop_reason:
            curr_emo, rem, found = self._extract_leading_emo(raw_buffer, curr_emo)
            if found and turn_in.live2d_enabled and not emo_resolved:
                await self._emit(
                    "live2d.emotion",
                    emotion=curr_emo,
                    intensity=0.55,
                    prefer_motion=False,
                    reason="agent_loop_stream_emo",
                )
            await _flush_chunk(rem)
            return "".join(emitted_parts).strip(), (), curr_emo, stream_started, stop_reason

        return (full_emitted + raw_buffer).strip(), (), curr_emo, stream_started, stop_reason
