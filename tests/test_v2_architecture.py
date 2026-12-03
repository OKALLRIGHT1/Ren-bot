"""Comprehensive tests for V2 Micro-Kernel Architecture:
- 4-Layer Byte-Stable PromptComposer (KV Prefix Cache guarantee)
- Multi-protocol AsyncModelClient & transports (OpenAI Chat, Responses, Gemini Native)
- ExtensionBus (Parallel read-only FC, progressive tool_search, MCP projection, SubAgents, ActionGate)
- UnifiedAgentLoop (Desktop streaming, multi-step FC, Companion vs Utility profile, cancellation)
- SmartMemoryManager (Core Memory Block, bi-temporal note invalidation, Open Loops, Sleep-Time consolidation)
- CompanionMind, HeartbeatEngine (Desktop vs Away-to-QQ fallback, quiet hours, daily cap) & HeartbeatSettingsPage GUI
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.extension_bus import ExtensionBus, SubAgentReceipt, SubAgentSpec, ToolExecutionOutput, ToolSpec, sanitize_tool_name
from core.llm.pool import get_async_http_client, get_sync_http_client
from core.llm.transports import (
    _accumulate_delta_tool_calls,
    _finalize_accumulated_tool_calls,
    messages_to_gemini_payload,
    messages_to_responses_payload,
    openai_tools_to_gemini_tools,
    openai_tools_to_responses_tools,
    parse_gemini_candidate_parts,
    parse_responses_json,
)
from core.llm.types import ModelRequest, ModelStreamEvent, ToolCallRequest
from core.prompt_composer import PromptComposer
from modules.memory_core import MemoryCoreService
from modules.memory_core.smart_memory import SmartMemoryManager
from modules.memory_sqlite import MemorySQLite
from services.agent_loop import TurnInput, UnifiedAgentLoop, resolve_channel_profile
from services.chat_support.gateway_sender import split_gateway_text_parts
from services.chat_support.text_splitter import split_chat_text_parts
from services.companion_mind import (
    CompanionMind,
    CompanionSettings,
    HeartbeatEngine,
    is_in_quiet_hours,
    load_companion_settings,
)


# ---------------------------------------------------------------------------
# 1. PromptComposer: Byte-Stable Prefix Cache Guarantee
# ---------------------------------------------------------------------------


def test_prompt_composer_l0_and_l1_stay_byte_identical_across_time_and_mood():
    t1 = datetime(2026, 11, 25, 10, 15)
    t2 = datetime(2026, 11, 25, 10, 47)

    p1 = PromptComposer.compose(
        user_text="今天事情好多啊",
        core_persona="你是五十铃怜。",
        mode="companion",
        core_memory_block="称呼：Master\n喜好：乌龙茶",
        history_messages=[{"role": "user", "content": "早安"}, {"role": "assistant", "content": "早呀"}],
        now=t1,
        affective_summary="心情平稳",
        recalled_memories="上周也在忙项目",
        extension_snippets=["桌面状态：VS Code"],
    )
    p2 = PromptComposer.compose(
        user_text="刚终于忙完了",
        core_persona="你是五十铃怜。",
        mode="companion",
        core_memory_block="称呼：Master\n喜好：乌龙茶",
        history_messages=[
            {"role": "user", "content": "早安"},
            {"role": "assistant", "content": "早呀"},
            {"role": "user", "content": "今天事情好多啊"},
            {"role": "assistant", "content": "先喝口水慢慢来"},
        ],
        now=t2,
        affective_summary="心情偏愉悦温和",
        recalled_memories="完全不同的召回内容",
        extension_snippets=["桌面状态：音乐播放器"],
    )

    assert p1.l0_hash == p2.l0_hash
    assert p1.l1_hash == p2.l1_hash
    assert p1.messages[0]["content"] == p2.messages[0]["content"]
    assert p1.messages[1]["content"] == p2.messages[1]["content"]
    # Zero system messages appear after L2 history (strict DeepSeek/Grok alternation)
    non_leading_roles = [m["role"] for m in p1.messages[2:]]
    assert "system" not in non_leading_roles
    # Dynamic fields live exclusively inside the final user turn (never hoisted into prefix!)
    assert "2026-11-25" not in p1.messages[0]["content"]
    assert "2026-11-25" in p1.messages[-1]["content"]
    assert "[Master 本轮消息]" in p1.messages[-1]["content"]
    # Gemini systemInstruction and OpenAI Responses instructions stay 100% identical across turns!
    g1 = messages_to_gemini_payload(p1.messages)
    g2 = messages_to_gemini_payload(p2.messages)
    assert g1["systemInstruction"] == g2["systemInstruction"]
    r1_inst, _ = messages_to_responses_payload(p1.messages)
    r2_inst, _ = messages_to_responses_payload(p2.messages)
    assert r1_inst == r2_inst


def test_prompt_composer_utility_group_excludes_private_core_memory():
    composed = PromptComposer.compose(
        user_text="帮我算一下",
        core_persona="你是五十铃怜。",
        mode="utility",
        is_owner=False,
        speaker_name="小明",
        core_memory_block="非常私密的个人记忆",
        affective_summary="微困撒娇",
        recalled_memories="小明上次聊过吉他",
    )
    joined = "\n".join(str(m.get("content", "")) for m in composed.messages)
    assert "非常私密的个人记忆" not in joined
    assert "微困撒娇" not in joined
    assert "小明上次聊过吉他" in joined
    assert "[小明 群聊消息]" in composed.messages[-1]["content"]
    assert "群聊互动与工具协议" in composed.messages[0]["content"]


def test_multi_bubble_delimiter_splitting():
    raw = "诶？真的假的||那今晚总算能松口气了吧"
    assert split_chat_text_parts(raw) == ["诶？真的假的", "那今晚总算能松口气了吧"]
    assert split_gateway_text_parts(raw) == ["诶？真的假的", "那今晚总算能松口气了吧"]


# ---------------------------------------------------------------------------
# 2. Async Connection Pool & Multi-Protocol Transports
# ---------------------------------------------------------------------------


def test_http_pool_reuses_clients():
    c1 = get_sync_http_client("https://api.deepseek.com/v1", 30.0)
    c2 = get_sync_http_client("https://api.deepseek.com/v1/", 30.0)
    assert c1 is c2

    async def _check_async():
        a1 = get_async_http_client("https://api.x.ai/v1", 25.0)
        a2 = get_async_http_client("https://api.x.ai/v1", 25.0)
        assert a1 is a2

    asyncio.run(_check_async())


def test_gemini_native_payload_supports_system_instruction_and_tools():
    tools = [
        {
            "type": "function",
            "function": {
                "name": "search",
                "description": "联网搜索",
                "parameters": {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
        }
    ]
    messages = [
        {"role": "system", "content": "人设段落"},
        {"role": "user", "content": "搜一下金价"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "search", "arguments": '{"query":"金价"}'}}
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "金价 680 元/克"},
    ]
    payload = messages_to_gemini_payload(messages, tools=tools, max_tokens=300)
    assert payload["systemInstruction"]["parts"][0]["text"] == "人设段落"
    decl = payload["tools"][0]["functionDeclarations"][0]
    assert decl["name"] == "search"
    assert "additionalProperties" not in decl["parameters"]
    assert payload["contents"][1]["parts"][0]["functionCall"]["name"] == "search"
    assert payload["contents"][2]["parts"][0]["functionResponse"]["name"] == "search"

    text, calls, _usage = parse_gemini_candidate_parts(
        {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"functionCall": {"name": "search", "args": {"query": "今日汇率"}}}
                        ]
                    }
                }
            ]
        }
    )
    assert text == ""
    assert len(calls) == 1
    assert calls[0].name == "search"
    assert calls[0].arguments == {"query": "今日汇率"}


def test_openai_responses_payload_and_tool_parsing():
    tools = [{"type": "function", "function": {"name": "memory_recall", "parameters": {"type": "object", "properties": {}}}}]
    resp_tools = openai_tools_to_responses_tools(tools)
    assert resp_tools[0]["name"] == "memory_recall"

    instructions, items = messages_to_responses_payload(
        [
            {"role": "system", "content": "核心人设"},
            {"role": "user", "content": "还记得吗"},
        ]
    )
    assert instructions == "核心人设"
    assert items == [{"role": "user", "content": "还记得吗"}]

    text, calls, _ = parse_responses_json(
        {
            "output": [
                {
                    "type": "function_call",
                    "call_id": "call_99",
                    "name": "memory_recall",
                    "arguments": '{"query":"耳机"}',
                }
            ]
        }
    )
    assert text == ""
    assert calls[0].id == "call_99"
    assert calls[0].arguments["query"] == "耳机"


# ---------------------------------------------------------------------------
# 3. ExtensionBus: Parallel Execution, tool_search, MCP Projection, SubAgents
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_extension_bus_runs_readonly_tools_in_parallel():
    bus = ExtensionBus()

    async def _slow_read_a(args, ctx):
        await asyncio.sleep(0.08)
        return ToolExecutionOutput(call_id="", name="read_a", content=f"A:{args.get('x')}")

    async def _slow_read_b(args, ctx):
        await asyncio.sleep(0.08)
        return ToolExecutionOutput(call_id="", name="read_b", content=f"B:{args.get('y')}")

    bus.register_builtin_tool(
        ToolSpec(name="read_a", description="A", parameters={}, handler=_slow_read_a, concurrency_safe=True)
    )
    bus.register_builtin_tool(
        ToolSpec(name="read_b", description="B", parameters={}, handler=_slow_read_b, concurrency_safe=True)
    )

    t0 = time.perf_counter()
    outputs = await bus.execute_tool_calls(
        [
            ToolCallRequest(id="1", name="read_a", arguments={"x": 1}),
            ToolCallRequest(id="2", name="read_b", arguments={"y": 2}),
        ],
        {"source": "desktop"},
    )
    elapsed = time.perf_counter() - t0
    assert [o.content for o in outputs] == ["A:1", "B:2"]
    assert elapsed < 0.145, f"Expected parallel execution <0.145s, took {elapsed:.3f}s"


@pytest.mark.asyncio
async def test_extension_bus_tool_search_and_mcp_name_sanitization():
    assert sanitize_tool_name("mcp.github.list_issues") == "mcp__github__list_issues"

    bus = ExtensionBus()

    async def _weather(args, ctx):
        return ToolExecutionOutput(call_id="", name="weather_now", content=f"{args.get('city')} 22°C")

    bus.register_builtin_tool(
        ToolSpec(
            name="weather_now",
            description="查询城市实时天气与温度",
            parameters={"type": "object", "properties": {"city": {"type": "string"}}},
            handler=_weather,
            exposure="on_demand",
        )
    )

    search_out = await bus.execute_tool_calls(
        [ToolCallRequest(id="s1", name="tool_search", arguments={"query": "天气"})],
        {"source": "desktop"},
    )
    assert "weather_now" in search_out[0].meta["admitted_names"]

    # Admitted tool becomes part of core+admitted tools on next step
    step2_specs = bus.get_core_tools_for_turn(
        ctx={"source": "desktop"},
        mode="companion",
        extra_admitted_names=search_out[0].meta["admitted_names"],
    )
    assert any(s.name == "weather_now" for s in step2_specs)


@pytest.mark.asyncio
async def test_extension_bus_subagent_dispatch():
    bus = ExtensionBus()

    async def _fake_submit(goal, extra, ctx):
        return SubAgentReceipt(
            accepted=True,
            task_id="job_42",
            agent_id="research_brain",
            message=f"正在研究：{goal}",
        )

    bus.register_subagent(
        SubAgentSpec(
            agent_id="research_brain",
            name="研究副脑",
            description="深度调研",
            submit_fn=_fake_submit,
            gated_action="",
        )
    )
    out = await bus.execute_tool_calls(
        [
            ToolCallRequest(
                id="sub1",
                name="delegate_subagent",
                arguments={"agent_id": "research_brain", "goal": "对比两个框架"},
            )
        ],
        {"source": "desktop"},
    )
    assert out[0].triggered is True
    assert "job_42" in out[0].content


# ---------------------------------------------------------------------------
# 4. UnifiedAgentLoop: Streaming, Progressive FC, Profiles
# ---------------------------------------------------------------------------


class _FakeModelClient:
    def __init__(self, steps):
        self.steps = list(steps)
        self.requests = []

    async def astream(self, req: ModelRequest):
        self.requests.append(req)
        events = self.steps.pop(0)
        for ev in events:
            yield ev


@pytest.mark.asyncio
async def test_unified_agent_loop_streams_desktop_and_extracts_emotion():
    bus_events = []

    class _EvBus:
        async def emit(self, name, **kwargs):
            bus_events.append((name, kwargs))

    ext_bus = ExtensionBus()
    fake_llm = _FakeModelClient(
        [
            [
                ModelStreamEvent(kind="text_delta", text="<emo=happy>今天"),
                ModelStreamEvent(kind="text_delta", text="心情超好呀！||去喝杯奶茶吧"),
                ModelStreamEvent(kind="finish", finish_reason="stop"),
            ]
        ]
    )
    loop = UnifiedAgentLoop(
        extension_bus=ext_bus,
        model_client=fake_llm,
        event_bus=_EvBus(),
    )
    outcome = await loop.run_turn(
        TurnInput(
            user_text="终于发工资啦",
            ctx={"source": "desktop"},
            session_key="desk_1",
            core_persona="你是五十铃怜。",
            output_profile={"speak": True, "show_bubble": True, "ui_append": True},
            live2d_enabled=True,
        )
    )
    assert outcome.emotion == "happy"
    assert outcome.streamed_to_presenter is True
    assert "今天心情超好呀！\n去喝杯奶茶吧" in outcome.reply
    event_names = [n for n, _ in bus_events]
    assert "assistant.stream.start" in event_names
    assert "live2d.emotion" in event_names
    assert "assistant.stream.end" in event_names


def test_streamed_tool_name_chunk_accumulation_and_mid_system_non_hoisting():
    acc = {}
    _accumulate_delta_tool_calls(
        acc, [{"index": 0, "id": "call_1", "function": {"name": "memory_", "arguments": ""}}]
    )
    _accumulate_delta_tool_calls(
        acc, [{"index": 0, "function": {"name": "recall", "arguments": '{"query":'}}]
    )
    _accumulate_delta_tool_calls(
        acc, [{"index": 0, "function": {"name": "", "arguments": '"咖啡"}'}}]
    )
    calls = _finalize_accumulated_tool_calls(acc)
    assert len(calls) == 1
    assert calls[0].name == "memory_recall"
    assert calls[0].arguments == {"query": "咖啡"}

    # Even if a legacy caller passes a mid-conversation system message, transports must not hoist it
    msgs = [
        {"role": "system", "content": "STATIC_PREFIX"},
        {"role": "user", "content": "hi"},
        {"role": "system", "content": "DYNAMIC_SNAPSHOT"},
        {"role": "user", "content": "next"},
    ]
    gem = messages_to_gemini_payload(msgs)
    assert gem["systemInstruction"]["parts"] == [{"text": "STATIC_PREFIX"}]
    resp_inst, resp_items = messages_to_responses_payload(msgs)
    assert resp_inst == "STATIC_PREFIX"
    assert any("DYNAMIC_SNAPSHOT" in str(it.get("content", "")) for it in resp_items)


@pytest.mark.asyncio
async def test_smart_memory_tools_execute_cleanly_via_extension_bus(tmp_path):
    store = MemorySQLite(str(tmp_path / "bus_mem.sqlite"))
    core = MemoryCoreService(store)
    core.initialize()
    smart = SmartMemoryManager(memory_core_getter=lambda: core, storage_path=tmp_path / "cb.json")
    bus = ExtensionBus()
    smart.register_tools_on_bus(bus)

    ctx = {"source": "desktop", "memory_person_id": "owner", "character_id": "suzu"}
    note_out = await bus.execute_tool_calls(
        [
            ToolCallRequest(
                id="n1",
                name="memory_note",
                arguments={"content": "Master 喜欢喝冷萃咖啡", "category": "preference"},
            )
        ],
        ctx,
    )
    assert note_out[0].triggered is True
    assert "冷萃咖啡" in note_out[0].content

    recall_out = await bus.execute_tool_calls(
        [
            ToolCallRequest(
                id="r1",
                name="memory_recall",
                arguments={"query": "冷萃咖啡", "kind": "auto"},
            )
        ],
        ctx,
    )
    assert recall_out[0].triggered is True
    assert "冷萃咖啡" in recall_out[0].content


@pytest.mark.asyncio
async def test_unified_agent_loop_progressive_tool_search_then_call():
    ext_bus = ExtensionBus()

    async def _music_handler(args, ctx):
        return ToolExecutionOutput(call_id="", name="play_music", content=f"已播放 {args.get('song')}")

    ext_bus.register_builtin_tool(
        ToolSpec(
            name="play_music",
            description="播放音乐歌曲",
            parameters={"type": "object", "properties": {"song": {"type": "string"}}},
            handler=_music_handler,
            exposure="on_demand",
        )
    )

    fake_llm = _FakeModelClient(
        [
            # Step 1: discover music tool
            [
                ModelStreamEvent(
                    kind="tool_calls",
                    tool_calls=(ToolCallRequest(id="c1", name="tool_search", arguments={"query": "音乐"}),),
                ),
                ModelStreamEvent(kind="finish", finish_reason="tool_calls"),
            ],
            # Step 2: invoke newly unlocked play_music
            [
                ModelStreamEvent(
                    kind="tool_calls",
                    tool_calls=(ToolCallRequest(id="c2", name="play_music", arguments={"song": "迷星叫"}),),
                ),
                ModelStreamEvent(kind="finish", finish_reason="tool_calls"),
            ],
            # Step 3: persona reply
            [
                ModelStreamEvent(kind="text_delta", text="<emo=happy>给你放上迷星叫啦"),
                ModelStreamEvent(kind="finish", finish_reason="stop"),
            ],
        ]
    )

    loop = UnifiedAgentLoop(extension_bus=ext_bus, model_client=fake_llm)
    outcome = await loop.run_turn(
        TurnInput(
            user_text="帮我放首迷星叫",
            ctx={"source": "napcat_qq", "channel_meta": {"adapter": "napcat_qq", "message_type": "private"}},
            session_key="priv_1",
            core_persona="你是五十铃怜。",
        )
    )
    assert outcome.triggered_tools is True
    assert "play_music" in outcome.used_tools
    assert outcome.reply == "给你放上迷星叫啦"
    assert outcome.emotion == "happy"
    # Verify play_music was NOT in step 1 tools, and WAS in step 2 tools
    step1_names = [t["function"]["name"] for t in (fake_llm.requests[0].tools or [])]
    step2_names = [t["function"]["name"] for t in (fake_llm.requests[1].tools or [])]
    assert "play_music" not in step1_names
    assert "play_music" in step2_names


# ---------------------------------------------------------------------------
# 5. Smart Memory 2.0: Bi-Temporal Note, Open Loops & Sleep-Time Consolidation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_smart_memory_bitemporal_supersede_and_sleep_consolidation(tmp_path):
    store = MemorySQLite(str(tmp_path / "mem.sqlite"))
    core = MemoryCoreService(store)
    core.initialize()

    # Old status: sick with fever
    core.upsert_memory_record(
        kind="fact",
        key="status.health",
        subject_id="owner",
        content="正在发烧感冒，头很痛",
        source_type="test",
        source_id="s1",
    )

    async def _fake_sleep_llm(messages, **kwargs):
        return json.dumps(
            {
                "identity_and_preferences": "称呼：阿哲；喜欢手冲咖啡",
                "recent_life_arc": "感冒已经完全康复，正准备周五的项目演示",
                "shared_bond": "经常深夜一起聊音乐",
                "superseded_topics": ["发烧感冒"],
                "resolved_loop_ids": [],
                "new_open_loops": [{"topic": "周五项目演示顺不顺利", "after_hours": 2, "tone": "gentle"}],
            },
            ensure_ascii=False,
        )

    smart = SmartMemoryManager(
        memory_core_getter=lambda: core,
        storage_path=tmp_path / "core_blocks.json",
        llm_async_fn=_fake_sleep_llm,
        idle_threshold_sec=0.0,
        min_dirty_turns_for_sleep=1,
    )

    # Agentic note supersedes fever and adds immediate open loop
    note_res = await smart.note(
        "感冒已经退烧痊愈了",
        person_id="owner",
        category="status",
        supersede_topic="发烧感冒",
        followup_after_hours=1.0,
    )
    assert "归档为历史" in note_res

    # Old fever record is no longer in active current records!
    current_rows = core.list_current_memory_records(subject_id="owner")
    assert not any("正在发烧感冒" in r.get("content", "") for r in current_rows)
    assert any("退烧痊愈" in r.get("content", "") for r in current_rows)

    # Sleep-Time consolidation updates L1 Core Memory Block & extracts new open loops
    smart.record_turn_for_sleep(
        person_id="owner",
        character_id="suzu",
        user_text="退烧啦，周五还要做演示",
        assistant_text="太好了，周五加油",
        emotion="happy",
    )
    sleep_res = await smart.run_sleep_consolidation(force=True)
    assert sleep_res["ok"] is True
    rendered = smart.render_core_memory_block("owner", "suzu")
    assert "手冲咖啡" in rendered
    assert "周五的项目演示" in rendered
    assert "周五项目演示顺不顺利" in rendered


# ---------------------------------------------------------------------------
# 6. CompanionMind, Heartbeat Routing & GUI Settings Page
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_heartbeat_routes_desktop_when_present_and_qq_when_away(tmp_path, monkeypatch):
    from modules import runtime_settings as rs_mod

    settings_file = tmp_path / "runtime_settings.json"
    monkeypatch.setattr(rs_mod, "RUNTIME_SETTINGS_PATH", settings_file)
    rs_mod.save_runtime_settings(
        {
            "heartbeat_enabled": True,
            "heartbeat_desktop_enabled": True,
            "heartbeat_qq_fallback_enabled": True,
            "heartbeat_qq_owner_id": "12345678",
            "heartbeat_away_minutes": 15,
            "heartbeat_daily_cap": 3,
            "heartbeat_min_cooldown_minutes": 30,
            "heartbeat_quiet_hours_enabled": True,
            "heartbeat_quiet_start_hour": 23,
            "heartbeat_quiet_end_hour": 8,
        }
    )

    mind = CompanionMind(state_path=tmp_path / "mind.json")
    store = MemorySQLite(str(tmp_path / "hb.sqlite"))
    core = MemoryCoreService(store)
    core.initialize()
    smart = SmartMemoryManager(memory_core_getter=lambda: core, storage_path=tmp_path / "cb.json")
    loop_item = smart.add_open_loop(person_id="owner", character_id="suzu", topic="下午面试结果", check_after_hours=0.0)

    delivered_desktop = []
    delivered_qq = []
    now_dt = datetime(2026, 11, 25, 16, 30)  # Daytime (not quiet hours)
    loop_item.check_after_ts = now_dt.timestamp() - 10
    last_active = [now_dt.timestamp() - 25 * 60]  # 25 mins idle (> 15m away threshold -> QQ private!)

    async def _fake_hb_llm(messages, **kwargs):
        return json.dumps(
            {
                "action": "SPEAK",
                "emotion": "gentle",
                "loop_id": loop_item.id,
                "message": "下午面试结束了吗？感觉怎么样呀",
            },
            ensure_ascii=False,
        )

    async def _send_desk(msg, emo):
        delivered_desktop.append((msg, emo))
        return True

    async def _send_qq(qq_id, msg, emo):
        delivered_qq.append((qq_id, msg, emo))
        return True

    engine = HeartbeatEngine(
        mind=mind,
        smart_memory=smart,
        character_context_getter=lambda: ("五十铃怜", "suzu", "温柔克制"),
        is_desktop_online_fn=lambda: True,
        last_user_active_ts_getter=lambda: last_active[0],
        deliver_desktop_fn=_send_desk,
        deliver_qq_private_fn=_send_qq,
        llm_async_fn=_fake_hb_llm,
        state_path=tmp_path / "hb_state.json",
    )

    import config

    real_llm = AsyncMock(wraps=_fake_hb_llm)
    engine.llm_async_fn = real_llm
    monkeypatch.setattr(config, "DND_MODE", True)
    blocked = await engine.evaluate_and_maybe_speak(now=now_dt)
    assert blocked.reason == "dnd"
    real_llm.assert_not_awaited()

    async def enable_dnd_during_generation(*args, **kwargs):
        monkeypatch.setattr(config, "DND_MODE", True)
        return await _fake_hb_llm(*args, **kwargs)

    monkeypatch.setattr(config, "DND_MODE", False)
    engine.llm_async_fn = enable_dnd_during_generation
    blocked = await engine.evaluate_and_maybe_speak(now=now_dt)
    assert blocked.reason == "dnd"
    assert not delivered_desktop and not delivered_qq
    assert engine.proactive_count_today == 0
    assert engine.last_proactive_ts == 0
    monkeypatch.setattr(config, "DND_MODE", False)
    engine.llm_async_fn = real_llm

    # Case 1: User idle 25m (>15m away_minutes) -> routes to QQ owner private!
    dec1 = await engine.evaluate_and_maybe_speak(now=now_dt)
    assert dec1.should_speak is True
    assert dec1.channel == "qq_private"
    assert delivered_qq == [("12345678", "下午面试结束了吗？感觉怎么样呀", "gentle")]

    # Case 2: Quiet hours block proactive messages
    quiet_dt = datetime(2026, 11, 25, 2, 0)
    dec_quiet = await engine.evaluate_and_maybe_speak(now=quiet_dt)
    assert dec_quiet.should_speak is False
    assert dec_quiet.reason == "quiet_hours"


def test_heartbeat_gui_settings_page_roundtrip(tmp_path, monkeypatch):
    from PySide6 import QtCore, QtWidgets
    from modules import runtime_settings as rs_mod
    from modules.gui.settings_pages.heartbeat_page import HeartbeatSettingsPage

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app is not None

    settings_file = tmp_path / "gui_runtime_settings.json"
    monkeypatch.setattr(rs_mod, "RUNTIME_SETTINGS_PATH", settings_file)

    page = HeartbeatSettingsPage(main_app=None)
    page.chk_enabled.setChecked(True)
    page.chk_qq_fallback.setChecked(False)
    page.spin_away_min.setValue(20)
    page.edit_owner_qq.setText("99887766")
    page.spin_daily_cap.setValue(5)
    page.save_state()

    loaded = load_companion_settings()
    assert loaded.heartbeat_enabled is True
    assert loaded.heartbeat_qq_fallback_enabled is False
    assert loaded.heartbeat_away_minutes == 20
    assert loaded.heartbeat_qq_owner_id == "99887766"
    assert loaded.heartbeat_daily_cap == 5
    page.close()
    page.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()


@pytest.mark.asyncio
@pytest.mark.parametrize(("source", "meta", "can_read_tasks"), [
    ("desktop", {}, True),
    ("qq_gateway", {"message_type": "private", "is_owner": True, "user_id": "1"}, True),
    ("qq_gateway", {"message_type": "private", "user_id": "2"}, False),
    ("qq_gateway", {"message_type": "private"}, False),
    ("qq_gateway", {"message_type": "group", "group_id": "9", "is_owner": True, "at_me": True}, False),
])
async def test_chat_service_end_to_end_unified_agent_loop(tmp_path, monkeypatch, source, meta, can_read_tasks):
    import services.chat_service as cs_mod
    from services.chat_service import ChatService

    monkeypatch.setattr(cs_mod, "GATEKEEPER_ENABLED", False)
    store = MemorySQLite(str(tmp_path / "e2e.sqlite"))
    core = MemoryCoreService(store, settings={"memory_writeback_enabled": False})
    core.initialize()

    brain = SimpleNamespace(
        memory_core=core,
        sqlite_store=store,
        short_term_memory=[],
        knowledge_auto_retrieval_enabled=False,
        add_memory=lambda role, content, **kw: None,
    )
    pm = SimpleNamespace(
        plugins={},
        react_map={},
        delegate_map={},
        direct_map={},
        disabled_plugins=set(),
        execute_direct_commands=lambda text, ctx: asyncio.sleep(0, result=(False, None)),
        execute_observe_commands=lambda text, ctx: asyncio.sleep(0, result=(False, None)),
    )
    router = SimpleNamespace(route=lambda *a, **kw: None)
    presented = []

    class _Pres:
        async def present(self, text, emotion="neutral", **kw):
            presented.append((text, emotion))

    events = []

    class _Bus:
        async def emit(self, name, **kw):
            events.append((name, kw))

    logger = SimpleNamespace(
        debug=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
        error=lambda *a, **k: None,
    )

    svc = ChatService(
        brain=brain,
        plugin_manager=pm,
        tool_router=router,
        presenter=_Pres(),
        event_bus=_Bus(),
        logger=logger,
    )
    svc.agent_loop.model_client = _FakeModelClient(
        [
            [
                ModelStreamEvent(kind="text_delta", text="<emo=gentle>忙完就先歇会儿吧||今天辛苦啦"),
                ModelStreamEvent(kind="finish", finish_reason="stop"),
            ]
        ]
    )

    read_tasks = Mock(return_value="owner-task-marker")
    monkeypatch.setattr("modules.memory_sqlite.format_active_tasks_for_prompt", read_tasks)
    update_tasks = AsyncMock()
    monkeypatch.setattr(svc, "_update_task_agent", update_tasks)
    ctx = {"source": source, "channel_meta": meta}
    text = "终于下班到家了"
    monkeypatch.setattr(svc, "_maybe_buffer_qq_private_message", AsyncMock(return_value=text))
    monkeypatch.setattr(svc, "_send_gateway_reply", AsyncMock())
    await svc.process(text, ctx=ctx)
    messages = svc.agent_loop.model_client.requests[0].messages
    assert ("owner-task-marker" in str(messages)) == can_read_tasks
    assert read_tasks.call_count == int(can_read_tasks)
    assert update_tasks.await_count == int(can_read_tasks)
    ev_names = [n for n, _ in events]
    assert "agent.turn.start" in ev_names
    if source == "desktop":
        assert "assistant.stream.start" in ev_names
    assert "agent.turn.end" in ev_names

    # Deliver a transport failure to the originating channel without recording a reply.
    events.clear()
    svc.agent_loop.model_client = _FakeModelClient([[ModelStreamEvent(kind="error", error="no model")]])
    monkeypatch.setattr(svc.smart_memory, "record_turn_for_sleep", Mock())
    monkeypatch.setattr(svc.companion_mind, "on_turn_completed", Mock())
    monkeypatch.setattr(svc.gateway_sender, "send_reply", AsyncMock())
    if source == "desktop" or meta.get("message_type") == "private":
        await svc.process(text, ctx=dict(ctx))
        notices = [event for name, event in events if name == "ui.append" and "模型连接失败" in event.get("text", "")]
        if source == "desktop":
            assert len(notices) == 1
            svc.gateway_sender.send_reply.assert_not_awaited()
        else:
            assert not notices
            assert "模型连接失败" in svc.gateway_sender.send_reply.await_args.args[0]
        svc.smart_memory.record_turn_for_sleep.assert_not_called()
        svc.companion_mind.on_turn_completed.assert_not_called()


@pytest.mark.asyncio
async def test_consolidation_keeps_unsummarized_turns(tmp_path):
    started = asyncio.Event()
    resume = asyncio.Event()
    prompts = []

    async def summarize(messages, **kwargs):
        prompts.append(messages[0]["content"])
        started.set()
        await resume.wait()
        return '{"recent_life_arc":"updated"}'

    smart = SmartMemoryManager(
        memory_core_getter=lambda: None, storage_path=tmp_path / "blocks.json",
        llm_async_fn=summarize,
    )

    def add(label):
        smart.record_turn_for_sleep(person_id="owner", character_id="suzu",
                                    user_text=label, assistant_text="ok")

    for i in range(22):
        add(f"turn-{i:02d}!")
    pending = asyncio.create_task(smart.run_sleep_consolidation(force=True))
    await asyncio.wait_for(started.wait(), timeout=5)
    add("arrived-during-summary")
    resume.set()
    assert (await pending)["updated"]
    assert (await smart.run_sleep_consolidation(force=True))["updated"]
    assert not (await smart.run_sleep_consolidation(force=True))["updated"]
    assert len(prompts) == 2
    for i in range(22):
        assert (f"turn-{i:02d}!" in prompts[0]) == (i < 20)
        assert (f"turn-{i:02d}!" in prompts[1]) == (i >= 20)
    assert "arrived-during-summary" not in prompts[0]
    assert "arrived-during-summary" in prompts[1]


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["stop", "tool_calls", "cancelled"])
async def test_stream_accounts_before_consumer_breaks(monkeypatch, reason):
    import core.llm.client as client
    import modules.llm as router

    async def stream(*args, **kwargs):
        yield ModelStreamEvent(kind="usage", usage={"total_tokens": 12})
        yield ModelStreamEvent(kind="finish", finish_reason=reason)

    monkeypatch.setattr(client, "stream_openai_chat", stream)
    monkeypatch.setattr(router, "MODELS", {"test": {"model": "test"}})
    monkeypatch.setattr(router, "_model_cooldown_remaining", lambda key: 0)
    monkeypatch.setattr(router, "_build_attempt_order", lambda cfg, key: ["openai"])
    for name in ("_clear_model_cooldown", "record_success", "record_task_model_success", "_record_metric"):
        monkeypatch.setattr(router, name, Mock())
    monkeypatch.setattr(client, "extract_usage", Mock(return_value={"total_tokens": 12}))
    ctx = Mock()
    request = ModelRequest(messages=[], model_keys_override=["test"], call_metadata={"_request_context": ctx})
    result = client.AsyncModelClient().astream(request)
    events = []
    async for event in result:
        events.append(event.kind)
        if event.kind == "finish":
            assert event.finish_reason == reason
            break
    assert events == ["usage", "finish"]
    expected_calls = int(reason != "cancelled")
    assert router._clear_model_cooldown.call_count == expected_calls
    assert router.record_success.call_count == expected_calls
    assert router.record_task_model_success.call_count == expected_calls
    assert router._record_metric.call_count == expected_calls
    assert ctx.record_usage.call_count == expected_calls
    if expected_calls:
        assert router._record_metric.call_args.args[0]["success"] is True
        ctx.record_usage.assert_called_once_with({"total_tokens": 12})
    await result.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("interval", [5, 25, 180])
async def test_heartbeat_honors_interval_while_checking_memory(monkeypatch, tmp_path, interval):
    from services import companion_mind as companion

    clock = 0.0
    times = []
    memory = Mock()
    memory.should_run_sleep_consolidation.return_value = False
    engine = HeartbeatEngine(
        mind=CompanionMind(state_path=tmp_path / "mind.json"), smart_memory=memory,
        character_context_getter=lambda: ("", "", ""), is_desktop_online_fn=lambda: True,
        last_user_active_ts_getter=lambda: 0, state_path=tmp_path / "hb.json",
    )
    monkeypatch.setattr(engine, "get_settings", lambda: CompanionSettings(heartbeat_interval_minutes=interval))

    async def sleep(seconds):
        nonlocal clock
        assert 0 < seconds <= 300
        clock += seconds
        assert clock <= 2 * interval * 60

    async def evaluate():
        times.append(clock)
        if len(times) == 2:
            engine._stopping = True
        return companion.HeartbeatDecision(False, reason="model_chose_silent")

    monkeypatch.setattr(companion, "time", SimpleNamespace(monotonic=lambda: clock, time=lambda: clock))
    monkeypatch.setattr(companion, "asyncio", SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(engine, "evaluate_and_maybe_speak", evaluate)
    await engine._run_loop()
    assert engine.last_decision_reason == "model_chose_silent"
    assert engine.last_evaluation_ts == clock
    assert times == [interval * 60, interval * 120]
    assert memory.should_run_sleep_consolidation.call_count == 2 * interval // 5


@pytest.mark.asyncio
async def test_multi_person_isolation_and_only_master_syncs_desktop(tmp_path):
    # 1. Channel profiles distinguish Master vs other QQ contacts in both private & group
    p_desk = resolve_channel_profile({"source": "desktop"})
    p_owner_priv = resolve_channel_profile(
        {"source": "napcat_qq", "channel_meta": {"adapter": "napcat_qq", "message_type": "private", "is_owner": True, "user_id": "100"}}
    )
    p_other_priv = resolve_channel_profile(
        {"source": "napcat_qq", "channel_meta": {"adapter": "napcat_qq", "message_type": "private", "is_owner": False, "user_id": "200", "sender_name": "小李"}}
    )
    p_owner_grp = resolve_channel_profile(
        {"source": "napcat_qq", "channel_meta": {"adapter": "napcat_qq", "message_type": "group", "group_id": "888", "is_owner": True, "user_id": "100"}}
    )
    p_other_grp = resolve_channel_profile(
        {"source": "napcat_qq", "channel_meta": {"adapter": "napcat_qq", "message_type": "group", "group_id": "888", "is_owner": False, "user_id": "200", "sender_name": "小李"}}
    )

    assert p_desk.sync_with_desktop and p_desk.allow_owner_private_context and p_desk.is_owner_speaker
    assert p_owner_priv.sync_with_desktop and p_owner_priv.allow_owner_private_context and p_owner_priv.is_owner_speaker
    assert (not p_other_priv.sync_with_desktop) and (not p_other_priv.allow_owner_private_context) and (not p_other_priv.is_owner_speaker)
    assert p_other_priv.enable_affective_state is False
    assert p_owner_grp.sync_with_desktop and (not p_owner_grp.allow_owner_private_context) and p_owner_grp.is_owner_speaker
    assert (not p_other_grp.sync_with_desktop) and (not p_other_grp.allow_owner_private_context) and (not p_other_grp.is_owner_speaker)

    # 2. ExtensionBus hides local desktop ContextProviders & SubAgents from non-Master / public group
    bus = ExtensionBus()
    bus.register_context_provider("desk_sensor", lambda ctx: "Master桌面正在看代码")
    bus.register_subagent(
        SubAgentSpec(
            agent_id="code_agent",
            name="代码副脑",
            description="代码任务",
            submit_fn=AsyncMock(),
        )
    )
    assert bus.collect_context_snippets({"source": "desktop"}) == ["Master桌面正在看代码"]
    assert bus.collect_context_snippets(
        {"source": "napcat_qq", "channel_meta": {"message_type": "private", "is_owner": True, "user_id": "100"}}
    ) == ["Master桌面正在看代码"]
    assert bus.collect_context_snippets(
        {"source": "napcat_qq", "channel_meta": {"message_type": "private", "is_owner": False, "user_id": "200"}}
    ) == []
    assert bus.collect_context_snippets(
        {"source": "napcat_qq", "channel_meta": {"message_type": "group", "group_id": "888", "is_owner": True, "user_id": "100"}}
    ) == []
    assert len(bus.list_subagents({"source": "desktop"})) == 1
    assert bus.list_subagents(
        {"source": "napcat_qq", "channel_meta": {"message_type": "private", "is_owner": False, "user_id": "200"}}
    ) == []

    # 3. Non-Master QQ private does NOT touch CompanionMind or call them Master, and isolates memory
    mind = CompanionMind(state_path=tmp_path / "mind.json")
    initial_closeness = mind.state.closeness
    store = MemorySQLite(str(tmp_path / "iso.sqlite"))
    core = MemoryCoreService(store)
    core.initialize()
    smart = SmartMemoryManager(memory_core_getter=lambda: core, storage_path=tmp_path / "cb.json")
    smart.register_tools_on_bus(bus)

    # Non-owner note must NOT schedule proactive Heartbeat open loops
    await smart.note("小李明天有比赛", person_id="qq:200", followup_after_hours=2.0)
    assert smart.get_due_open_loops(person_id="qq:200", now_ts=time.time() + 99999) == []
    assert "Master" not in smart.render_core_memory_block("qq:200")

    fake_llm = _FakeModelClient(
        [[ModelStreamEvent(kind="text_delta", text="<emo=happy>你好呀小李"), ModelStreamEvent(kind="finish", finish_reason="stop")]]
    )
    loop = UnifiedAgentLoop(
        extension_bus=bus,
        model_client=fake_llm,
        smart_memory=smart,
        companion_mind=mind,
    )
    other_ctx = {
        "source": "napcat_qq",
        "channel_meta": {"adapter": "napcat_qq", "message_type": "private", "is_owner": False, "user_id": "200", "sender_name": "小李"},
    }
    outcome = await loop.run_turn(
        TurnInput(
            user_text="嗨在吗",
            ctx=other_ctx,
            session_key="private:200",
            person_id="qq:200",
            core_persona="你是五十铃怜。",
        )
    )
    assert outcome.reply == "你好呀小李"
    assert mind.state.closeness == initial_closeness
    sent_messages = fake_llm.requests[0].messages
    assert "[小李 本轮消息]" in sent_messages[-1]["content"]
    assert "Master桌面正在看代码" not in str(sent_messages)
    assert "切勿叫对方 Master" in sent_messages[0]["content"]


@pytest.mark.asyncio
async def test_mid_stream_error_aborts_turn_without_polluting_memory_and_mind(monkeypatch, tmp_path):
    import core.llm.client as client
    import modules.llm as router

    async def broken_stream(*args, **kwargs):
        yield ModelStreamEvent(kind="text_delta", text="<emo=happy>说到一半")
        raise RuntimeError("connection reset")

    monkeypatch.setattr(client, "stream_openai_chat", broken_stream)
    monkeypatch.setattr(router, "_task_model_keys", lambda *a, **k: ["test"])
    monkeypatch.setattr(router, "MODELS", {"test": {"model": "test"}})
    monkeypatch.setattr(router, "_model_cooldown_remaining", lambda key: 0)
    monkeypatch.setattr(router, "_build_attempt_order", lambda cfg, key: ["openai"])
    monkeypatch.setattr(router, "record_failure", Mock())
    monkeypatch.setattr(router, "_record_metric", Mock())
    monkeypatch.setattr(router, "_start_model_cooldown", Mock(return_value=None))

    mind = CompanionMind(state_path=tmp_path / "abort_mind.json")
    initial_closeness = mind.state.closeness
    smart = SmartMemoryManager(memory_core_getter=lambda: None, storage_path=tmp_path / "abort_cb.json")
    loop = UnifiedAgentLoop(
        extension_bus=ExtensionBus(),
        model_client=client.AsyncModelClient(),
        smart_memory=smart,
        companion_mind=mind,
    )
    outcome = await loop.run_turn(
        TurnInput(
            user_text="今天怎么样",
            ctx={"source": "desktop"},
            session_key="desk_abort",
            core_persona="你是五十铃怜。",
        )
    )
    assert outcome.interrupted is True
    assert mind.state.closeness == initial_closeness
    assert smart._dirty_turns == {}


def test_extract_usage_supports_openai_responses_input_output_tokens():
    from services.chat_support.snapshot import extract_usage

    usage = extract_usage(
        {
            "usage": {
                "input_tokens": 120,
                "output_tokens": 45,
                "input_tokens_details": {"cached_tokens": 80},
            }
        },
        "openai_responses",
    )
    assert usage == {
        "prompt_tokens": 120,
        "cached_tokens": 80,
        "reasoning_tokens": None,
        "completion_tokens": 45,
        "total_tokens": 165,
    }
    gem_usage = extract_usage(
        None,
        "gemini_native",
        raw_json={
            "usageMetadata": {
                "promptTokenCount": 500,
                "cachedContentTokenCount": 400,
                "candidatesTokenCount": 60,
                "totalTokenCount": 560,
            }
        },
    )
    assert gem_usage["cached_tokens"] == 400
    ds_usage = extract_usage(
        {
            "usage": {
                "prompt_tokens": 1000,
                "prompt_cache_hit_tokens": 750,
                "completion_tokens": 100,
                "total_tokens": 1100,
            }
        },
        "openai",
    )
    assert ds_usage["cached_tokens"] == 750


@pytest.mark.asyncio
async def test_heartbeat_post_llm_rechecks_recently_chatting_and_desktop_vs_qq_idle(tmp_path, monkeypatch):
    from modules import runtime_settings as rs_mod

    monkeypatch.setattr(rs_mod, "RUNTIME_SETTINGS_PATH", tmp_path / "rt.json")
    rs_mod.save_runtime_settings(
        {
            "heartbeat_enabled": True,
            "heartbeat_desktop_enabled": True,
            "heartbeat_qq_fallback_enabled": True,
            "heartbeat_qq_owner_id": "12345678",
            "heartbeat_away_minutes": 15,
            "heartbeat_quiet_hours_enabled": False,
        }
    )
    now_dt = datetime(2026, 11, 25, 15, 0)
    last_owner_chat = [now_dt.timestamp() - 5 * 3600]
    last_desktop = [now_dt.timestamp() - 30 * 60]  # away from desktop 30m

    async def _llm_while_master_starts_chatting(messages, **kwargs):
        # Master starts chatting during LLM generation!
        last_owner_chat[0] = now_dt.timestamp() - 60
        return '{"action":"SPEAK","emotion":"gentle","loop_id":"","message":"在忙什么呀"}'

    delivered = []
    engine = HeartbeatEngine(
        mind=CompanionMind(state_path=tmp_path / "m.json"),
        smart_memory=None,
        character_context_getter=lambda: ("五十铃怜", "suzu", "温柔"),
        is_desktop_online_fn=lambda: True,
        last_user_active_ts_getter=lambda: last_owner_chat[0],
        last_desktop_active_ts_getter=lambda: last_desktop[0],
        deliver_qq_private_fn=AsyncMock(side_effect=lambda *a: delivered.append(a) or True),
        llm_async_fn=_llm_while_master_starts_chatting,
        state_path=tmp_path / "hb_post.json",
    )
    # Even if owner chatted on QQ 20m ago, desktop idle 30m still routes to qq_private
    assert engine.resolve_target_channel(now_ts=now_dt.timestamp()) == "qq_private"

    dec = await engine.evaluate_and_maybe_speak(now=now_dt)
    assert dec.should_speak is False
    assert dec.reason == "recently_chatting"
    assert delivered == []
    assert engine.proactive_count_today == 0


@pytest.mark.asyncio
async def test_sleep_consolidation_backs_off_on_invalid_json(tmp_path):
    smart = SmartMemoryManager(
        memory_core_getter=lambda: None,
        storage_path=tmp_path / "backoff.json",
        llm_async_fn=AsyncMock(return_value="❌ 系统繁忙，无法连接 AI。"),
        idle_threshold_sec=0.0,
        min_dirty_turns_for_sleep=1,
    )
    smart.record_turn_for_sleep(
        person_id="owner", character_id="suzu", user_text="hi", assistant_text="hello"
    )
    assert smart.should_run_sleep_consolidation() is True
    await smart.run_sleep_consolidation(force=False)
    # After failure, backoff suppresses immediate tight-loop retries
    assert smart.should_run_sleep_consolidation() is False


def test_token_usage_store_filtering_cache_hit_rate_and_cost(tmp_path):
    from core.llm.usage_store import TokenUsageStore

    store = TokenUsageStore(db_path=tmp_path / "usage.sqlite")
    now_dt = datetime.now()
    store.record_call(
        ts=now_dt.timestamp(),
        model_key="deepseek",
        transport="openai",
        mode="stream",
        task_type="default",
        caller="agent_loop_companion",
        success=True,
        duration_ms=420,
        prompt_tokens=1000,
        cached_tokens=800,
        completion_tokens=200,
    )
    store.record_call(
        ts=now_dt.timestamp(),
        model_key="gemini38",
        transport="gemini_native",
        mode="stream",
        task_type="summary",
        caller="sleep_time_consolidate",
        success=True,
        duration_ms=600,
        prompt_tokens=2000,
        cached_tokens=1000,
        completion_tokens=300,
    )
    store.record_call(
        ts=now_dt.timestamp(),
        model_key="old_deleted_model",
        transport="openai",
        mode="sync",
        task_type="gatekeeper",
        caller="heartbeat_eval",
        success=True,
        duration_ms=200,
        prompt_tokens=500,
        cached_tokens=0,
        completion_tokens=50,
    )

    store.set_model_pricing(
        "deepseek",
        input_per_1m=2.0,
        cached_input_per_1m=0.5,
        output_per_1m=8.0,
        currency="CNY",
    )

    # Filter only currently configured models
    configured_summary = store.query_summary(
        days=7, model_keys=["deepseek", "gemini38"], now=now_dt
    )
    assert configured_summary["totals"]["calls"] == 2
    assert configured_summary["totals"]["prompt_tokens"] == 3000
    assert configured_summary["totals"]["cached_tokens"] == 1800
    assert abs(configured_summary["totals"]["cache_hit_rate"] - 0.6) < 1e-6

    # Single model cost & cache savings check:
    # uncached=200 * 2 + cached=800 * 0.5 + out=200 * 8 = 400 + 400 + 1600 = 2400 / 1e6 = 0.0024
    # savings = 800 * (2.0 - 0.5) / 1e6 = 0.0012
    ds_only = store.query_summary(days=7, model_keys=["deepseek"], now=now_dt)
    assert abs(ds_only["totals"]["cost_by_currency"]["CNY"] - 0.0024) < 1e-6
    assert abs(ds_only["totals"]["savings_by_currency"]["CNY"] - 0.0012) < 1e-6

    csv_path = tmp_path / "export.csv"
    exported = store.export_csv(csv_path, days=7, model_keys=["deepseek"])
    assert exported == 1
    assert "deepseek" in csv_path.read_text(encoding="utf-8-sig")


def test_token_usage_gui_page_filters_and_pricing_roundtrip(tmp_path, monkeypatch):
    from PySide6 import QtCore, QtWidgets
    from core.llm.usage_store import TokenUsageStore
    from modules import runtime_settings as rs_mod
    from modules.gui.settings_pages.token_usage_page import TokenUsageSettingsPage

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app is not None

    monkeypatch.setattr(rs_mod, "RUNTIME_SETTINGS_PATH", tmp_path / "rt_gui.json")
    store = TokenUsageStore(db_path=tmp_path / "gui_usage.sqlite")
    store.record_call(
        model_key="grok",
        transport="openai",
        mode="stream",
        task_type="default",
        caller="agent_loop_companion",
        prompt_tokens=1000,
        cached_tokens=600,
        completion_tokens=150,
    )

    page = TokenUsageSettingsPage(
        store=store,
        configured_models_getter=lambda: ["grok", "gemini38"],
    )
    assert "1,150" in page.lbl_summary_strip.text()
    assert "60.0%" in page.lbl_summary_strip.text()
    old_tok = page.edit_token.text()
    assert len(old_tok) >= 8
    page._regen_token()
    assert page.edit_token.text() != old_tok

    page.close()
    page.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()


@pytest.mark.asyncio
async def test_passive_group_observation_feeds_group_context_and_heartbeat_without_group_spam(
    tmp_path, monkeypatch
):
    from datetime import timedelta
    from integrations.chat_gateway.napcat import NapCatOneBotAdapter
    from modules import runtime_settings as rs_mod
    from services.chat_service import ChatService

    monkeypatch.setattr(rs_mod, "RUNTIME_SETTINGS_PATH", tmp_path / "rt_grp.json")
    rs_mod.save_runtime_settings(
        {
            "heartbeat_enabled": True,
            "heartbeat_desktop_enabled": True,
            "heartbeat_qq_fallback_enabled": True,
            "heartbeat_qq_owner_id": "10001",
            "heartbeat_away_minutes": 15,
            "heartbeat_quiet_hours_enabled": False,
        }
    )

    # Lightweight stub ChatService without heavy init
    svc = ChatService.__new__(ChatService)
    svc._passive_group_buffers = {}
    svc._last_passive_group_ts = 0.0
    svc._last_owner_active_time = 0.0
    svc._last_desktop_active_time = 100.0

    adapter = NapCatOneBotAdapter(
        allow_group=True,
        allow_private=True,
        group_require_at=True,
        owner_user_ids=["10001"],
        passive_group_observer=svc.observe_passive_group_message,
    )

    # 1. Friend chats in group without @ -> dropped by gateway (no spam), but observed silently!
    ev1 = adapter.normalize_event(
        {
            "post_type": "message",
            "message_type": "group",
            "group_id": "88888",
            "self_id": "99999",
            "user_id": "20002",
            "sender": {"nickname": "小王"},
            "raw_message": "今晚一起去吃火锅吗",
            "message": [{"type": "text", "data": {"text": "今晚一起去吃火锅吗"}}],
        }
    )
    assert ev1 is None

    # 2. Master replies in group without @ -> dropped by gateway, observed silently, updates owner ts NOT desktop ts!
    ev2 = adapter.normalize_event(
        {
            "post_type": "message",
            "message_type": "group",
            "group_id": "88888",
            "self_id": "99999",
            "user_id": "10001",
            "sender": {"nickname": "Gengar"},
            "raw_message": "好呀，七点见",
            "message": [{"type": "text", "data": {"text": "好呀，七点见"}}],
        }
    )
    assert ev2 is None
    assert svc._last_owner_active_time > 1000.0
    assert svc._last_desktop_active_time == 100.0  # Desktop idle remains untouched!

    # 3. Rolling group transcript has both messages ready when someone @s her in that group
    transcript = svc.get_passive_group_transcript("88888")
    assert "小王: 今晚一起去吃火锅吗" in transcript
    assert "Master(Gengar): 好呀，七点见" in transcript

    # 4. HeartbeatEngine receives recent group chatter in prompt and only evaluates once for the same group ts
    seen_prompts = []
    delivered_qq = []

    async def _fake_llm(messages, **kwargs):
        seen_prompts.append(messages[0]["content"])
        return '{"action":"SPEAK","emotion":"gentle","loop_id":"","message":"看你晚上要去吃火锅啦，记得别太晚回家哦"}'

    async def _deliver_qq(uid, msg, emo):
        delivered_qq.append((uid, msg, emo))
        return True

    now_dt = datetime.now() + timedelta(minutes=20)
    mind = CompanionMind(state_path=tmp_path / "mind_grp.json")
    hb = HeartbeatEngine(
        mind=mind,
        smart_memory=None,
        character_context_getter=lambda: ("高松灯", "tomori", "温柔内向"),
        is_desktop_online_fn=lambda: True,
        last_user_active_ts_getter=lambda: now_dt.timestamp() - 20 * 60,  # 20m ago (>12m, <4h)
        last_desktop_active_ts_getter=lambda: now_dt.timestamp() - 40 * 60,  # away from desk 40m -> QQ private
        recent_screen_summary_getter=lambda: "",
        recent_group_summary_getter=svc._recent_group_summary_for_heartbeat,
        deliver_qq_private_fn=_deliver_qq,
        llm_async_fn=_fake_llm,
        state_path=tmp_path / "hb_grp.json",
    )

    dec1 = await hb.evaluate_and_maybe_speak(now=now_dt)
    assert dec1.should_speak is True
    assert dec1.channel == "qq_private"  # Never sent to group!
    assert len(delivered_qq) == 1
    assert delivered_qq[0][0] == "10001"
    assert "今晚一起去吃火锅吗" in seen_prompts[0]
    assert "Master(Gengar): 好呀，七点见" in seen_prompts[0]

    # 5. Next evaluation (even with cooldown cleared) sees NO NEW group messages -> skips LLM (nothing_notable)!
    hb.last_proactive_ts = 0.0
    dec2 = await hb.evaluate_and_maybe_speak(now=now_dt + timedelta(minutes=30))
    assert dec2.should_speak is False
    assert dec2.reason == "nothing_notable"
    assert len(seen_prompts) == 1





@pytest.mark.asyncio
async def test_failure_before_first_token_skips_memory_and_mind():
    memory, mind = Mock(), Mock()
    memory.render_core_memory_block.return_value = ""
    mind.render_state_for_prompt.return_value = ""
    model = _FakeModelClient([[ModelStreamEvent(kind="error", error="no route")]])
    loop = UnifiedAgentLoop(extension_bus=ExtensionBus(), model_client=model,
                            smart_memory=memory, companion_mind=mind)
    result = await loop.run_turn(TurnInput(user_text="聊聊今天", ctx={"source": "desktop"}, session_key="one"))
    assert result.interrupted and result.model_failed and not result.reply
    memory.record_turn_for_sleep.assert_not_called()
    mind.on_turn_completed.assert_not_called()


@pytest.mark.parametrize("remove", ["disable", "unload", "reload"])
def test_plugin_sync_replaces_hooks_and_preserves_manual_registrations(remove):
    plugin = SimpleNamespace(get_context_snippet=lambda ctx: "original", submit_subagent=AsyncMock())
    pm = SimpleNamespace(plugins={"demo": plugin}, disabled_plugins=set())
    bus = ExtensionBus(plugin_manager=pm)
    bus.register_context_provider("manual", lambda ctx: "manual")
    bus.register_subagent(SubAgentSpec(agent_id="manual", name="Manual", description="", submit_fn=AsyncMock()))
    if remove == "disable":
        pm.disabled_plugins.add("demo")
    elif remove == "unload":
        pm.plugins.clear()
    else:
        pm.plugins["demo"] = SimpleNamespace(get_context_snippet=lambda ctx: "replacement")
    bus.sync_from_plugin_manager()
    ctx = {"source": "desktop"}
    assert set(bus.collect_context_snippets(ctx)) == ({"replacement", "manual"} if remove == "reload" else {"manual"})
    assert [agent.agent_id for agent in bus.list_subagents(ctx)] == ["manual"]


@pytest.mark.asyncio
@pytest.mark.parametrize("extra_call", [False, True])
async def test_last_tool_batch_gets_answer_only_step(extra_call):
    bus = ExtensionBus()
    execute = AsyncMock(return_value=ToolExecutionOutput(call_id="", name="lookup", content="result"))
    bus.register_builtin_tool(ToolSpec(name="lookup", description="lookup", parameters={},
                                       handler=execute, exposure="core"))
    steps = []
    for i in range(4):
        call = ToolCallRequest(id=str(i), name="lookup", arguments={"item": i})
        steps.append([ModelStreamEvent(kind="tool_calls", tool_calls=(call,)),
                      ModelStreamEvent(kind="finish", finish_reason="tool_calls")])
    steps.append(steps[-1] if extra_call else [ModelStreamEvent(kind="text_delta", text="结果已整理"),
                                               ModelStreamEvent(kind="finish", finish_reason="stop")])
    model = _FakeModelClient(steps)
    loop = UnifiedAgentLoop(extension_bus=bus, model_client=model)
    outcome = await loop.run_turn(TurnInput(user_text="查四项", ctx={"source": "desktop"}, session_key="four"))
    assert execute.await_count == 4 and len(model.requests) == 5
    assert not model.requests[-1].tools
    assert model.requests[-1].messages[-1]["content"] == "result"
    assert outcome.reply == ("本轮工具调用次数已用完，暂时未能整理出最终答复。" if extra_call else "结果已整理")


def test_passive_group_limit_and_idle_expiry_without_new_messages(monkeypatch):
    from services import chat_service as chat

    clock = [0.0]
    loop = Mock()
    monkeypatch.setattr(chat, "time", SimpleNamespace(monotonic=lambda: clock[0], time=lambda: 100.0))
    monkeypatch.setattr(chat, "asyncio", SimpleNamespace(get_running_loop=lambda: loop))
    svc = chat.ChatService.__new__(chat.ChatService)
    svc._PASSIVE_GROUP_LIMIT = 2
    svc._PASSIVE_GROUP_TTL = 10
    for group in ("a", "b", "a", "c"):
        svc.observe_passive_group_message({"group_id": group, "text": group})
        clock[0] += 1
    assert list(svc._passive_group_buffers) == ["a", "c"]
    loop.call_later.assert_called_once()
    clock[0] = 12
    loop.call_later.call_args.args[1]()
    assert list(svc._passive_group_buffers) == ["c"]
    assert loop.call_later.call_args.args[0] == 1
    clock[0] = 13
    loop.call_later.call_args.args[1]()
    assert not svc._passive_group_buffers and svc._passive_expiry_timer is None


@pytest.mark.asyncio
async def test_optional_web_action_uses_current_enabled_instance():
    from integrations.gui_http import GuiHttpServer

    pm = SimpleNamespace(plugins={}, disabled_plugins=set())
    server = GuiHttpServer.__new__(GuiHttpServer)
    server.app_ref = SimpleNamespace(plugin_manager=pm)
    request = SimpleNamespace(method="GET", query={}, match_info={"operation": "overview"})
    unavailable = await server._handle_hsr_gacha(request)
    assert unavailable.status == 503 and json.loads(unavailable.text)["error"] == "plugin_unavailable"
    handler = Mock(return_value=(200, {"ok": True, "data": {}}))
    pm.plugins["external-demo"] = SimpleNamespace(handle_hsr_gacha_web_action=handler)
    assert (await server._handle_hsr_gacha(request)).status == 200
    pm.disabled_plugins.add("external-demo")
    assert (await server._handle_hsr_gacha(request)).status == 503
    handler.assert_called_once_with("overview", {})

def test_plugin_rescan_without_roots_revokes_delegate_and_context(tmp_path):
    from modules.plugin_manager import PluginManager

    manager = PluginManager(plugin_dir=str(tmp_path / "missing"), extra_plugin_dirs=[])
    plugin = SimpleNamespace(get_context_snippet=lambda ctx: "old context")
    manager.plugins["old"] = plugin
    manager.delegate_map["old"] = plugin
    manager.extension_bus = ExtensionBus(plugin_manager=manager)
    assert manager.extension_bus.collect_context_snippets({}) == ["old context"]
    manager.load_plugins()
    assert not manager.delegate_map
    assert manager.extension_bus.collect_context_snippets({}) == []


@pytest.mark.asyncio
async def test_extension_bus_passes_invoked_tool_for_composite_plugin(tmp_path):
    seen_invoked = []

    class _CompositePlugin:
        type = "delegate"
        llm_commands = ["search", "web_reader"]

        def get_tool_schema(self):
            return [
                {
                    "name": "search",
                    "description": "search web",
                    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
                },
                {
                    "name": "web_reader",
                    "description": "read url",
                    "parameters": {"type": "object", "properties": {"url": {"type": "string"}}},
                },
            ]

        async def run(self, args, ctx):
            seen_invoked.append((ctx.get("invoked_tool"), str(args)))
            return f"ran:{ctx.get('invoked_tool')}"

    from modules.plugin_manager import PluginManager

    plugin = _CompositePlugin()
    plugin.plugin_trigger = "search"
    plugin.access_control = {"allow_local": True, "allow_remote_qq": True, "allow_qq_owner": True}
    pm = PluginManager(plugin_dir=str(tmp_path))
    pm.plugins = {"search": plugin}
    bus = ExtensionBus(plugin_manager=pm)

    outs = await bus.execute_tool_calls(
        [
            ToolCallRequest(id="c1", name="search", arguments={"query": "pytest"}),
            ToolCallRequest(id="c2", name="web_reader", arguments={"url": "https://example.com"}),
        ],
        ctx={"source": "desktop"},
    )
    assert [o.content for o in outs] == ["ran:search", "ran:web_reader"]
    assert seen_invoked == [
        ("search", "pytest"),
        ("web_reader", "url=https://example.com"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("delivery", ["ok", "refused", "exception", "interrupted"])
async def test_gateway_image_passthrough_through_agent_loop_and_chat_service(tmp_path, monkeypatch, delivery):
    import services.chat_service as cs_mod
    from services.chat_service import ChatService

    img_file = tmp_path / "card.png"
    img_file.write_bytes(b"png")

    class _ImagePlugin:
        type = "react"
        llm_commands = ["mock_draw"]

        def get_tool_schema(self):
            return {
                "name": "mock_draw",
                "description": "draw image card",
                "parameters": {"type": "object", "properties": {}},
            }

        async def run(self, args, ctx):
            return {
                "__type__": "gateway_image",
                "image_path": str(img_file),
                "summary": "已生成抽卡统计图",
                "fallback_text": "抽卡统计可稍后查看。",
                "cleanup": True,
            }

    from modules.plugin_manager import PluginManager

    plugin = _ImagePlugin()
    plugin.plugin_trigger = "mock_draw"
    plugin.access_control = {"allow_local": True, "allow_remote_qq": True, "allow_qq_owner": True}
    pm = PluginManager(plugin_dir=str(tmp_path))
    pm.plugins = {"mock_draw": plugin}
    bus = ExtensionBus(plugin_manager=pm)
    model = _FakeModelClient(
        [
            [
                ModelStreamEvent(
                    kind="tool_calls",
                    tool_calls=(ToolCallRequest(id="s1", name="tool_search", arguments={"query": "mock_draw"}),),
                ),
                ModelStreamEvent(kind="finish", finish_reason="tool_calls"),
            ],
            [
                ModelStreamEvent(
                    kind="tool_calls",
                    tool_calls=(ToolCallRequest(id="img1", name="mock_draw", arguments={}),),
                ),
                ModelStreamEvent(kind="finish", finish_reason="tool_calls"),
            ],
            [
                ModelStreamEvent(kind="text_delta", text="画好啦，图马上发给你。"),
                ModelStreamEvent(kind="finish", finish_reason="stop"),
            ],
        ]
    )
    loop = UnifiedAgentLoop(extension_bus=bus, model_client=model)
    outcome = await loop.run_turn(
        TurnInput(
            user_text="帮我画张图",
            ctx={"source": "qq_gateway", "channel_meta": {"message_type": "private", "is_owner": True, "user_id": "1"}},
            session_key="qq_img",
        )
    )
    assert outcome.reply == "画好啦，图马上发给你。"
    assert len(outcome.gateway_images) == 1
    assert outcome.gateway_images[0]["image_path"] == str(img_file)
    tool_msgs = [m for m in model.requests[2].messages if m.get("role") == "tool"]
    assert "__type__" not in tool_msgs[-1]["content"]
    assert "图片已生成" in tool_msgs[-1]["content"]
    assert "已生成抽卡统计图" in tool_msgs[-1]["content"]

    # End-to-end QQ delivery via ChatService sends image and cleans up temp file
    monkeypatch.setattr(cs_mod, "GATEKEEPER_ENABLED", False)
    store = MemorySQLite(str(tmp_path / "img_e2e.sqlite"))
    core = MemoryCoreService(store, settings={"memory_writeback_enabled": False})
    core.initialize()
    brain = SimpleNamespace(
        memory_core=core,
        sqlite_store=store,
        short_term_memory=[],
        knowledge_auto_retrieval_enabled=False,
        add_memory=lambda role, content, **kw: None,
    )
    svc = ChatService(
        brain=brain,
        plugin_manager=pm,
        tool_router=SimpleNamespace(route=lambda *a, **kw: None),
        presenter=SimpleNamespace(present=AsyncMock()),
        event_bus=SimpleNamespace(emit=AsyncMock()),
        logger=SimpleNamespace(debug=lambda *a, **k: None, info=lambda *a, **k: None, warning=lambda *a, **k: None, error=lambda *a, **k: None),
    )
    svc.agent_loop.model_client = _FakeModelClient(
        [
            [
                ModelStreamEvent(
                    kind="tool_calls",
                    tool_calls=(ToolCallRequest(id="s2", name="tool_search", arguments={"query": "mock_draw"}),),
                ),
                ModelStreamEvent(kind="finish", finish_reason="tool_calls"),
            ],
            [
                ModelStreamEvent(
                    kind="tool_calls",
                    tool_calls=(ToolCallRequest(id="img2", name="mock_draw", arguments={}),),
                ),
                ModelStreamEvent(kind="finish", finish_reason="tool_calls"),
            ],
            [
                ModelStreamEvent(kind="text_delta", text="发图给你啦"),
                ModelStreamEvent(kind="finish", finish_reason="stop"),
            ],
        ]
    )
    send_reply = AsyncMock()
    if delivery == "interrupted":
        svc.agent_loop.model_client.steps[-1] = [ModelStreamEvent(kind="finish", finish_reason="cancelled")]
    send_image = AsyncMock(return_value=delivery == "ok")
    gateway_calls = Mock()
    gateway_calls.attach_mock(send_image, "image")
    gateway_calls.attach_mock(send_reply, "text")
    if delivery == "exception":
        send_image.side_effect = OSError("offline")
    clean_image = svc.gateway_sender.cleanup_image_file

    async def cleanup_without_delay(path):
        await clean_image(path, delay_sec=0)

    cleanup_fn = AsyncMock(side_effect=cleanup_without_delay)
    monkeypatch.setattr(svc, "_maybe_buffer_qq_private_message", AsyncMock(return_value="帮我画张图"))
    monkeypatch.setattr(svc, "_send_gateway_reply", send_reply)
    monkeypatch.setattr(svc.gateway_sender, "send_image_reply", send_image)
    monkeypatch.setattr(svc.gateway_sender, "cleanup_image_file", cleanup_fn)
    monkeypatch.setattr(svc, "_update_task_agent", AsyncMock())

    ctx = {"source": "qq_gateway", "channel_meta": {"message_type": "private", "is_owner": True, "user_id": "1"}}
    await svc.process("帮我画张图", ctx=ctx)
    await asyncio.gather(*svc.gateway_sender._image_cleanup_tasks)
    cleanup_fn.assert_awaited_once_with(str(img_file))
    assert not img_file.exists()
    if delivery == "interrupted":
        send_image.assert_not_awaited()
        send_reply.assert_not_awaited()
        return
    send_image.assert_awaited_once()
    assert gateway_calls.mock_calls[0][0] == "image"
    assert send_image.await_args.args[0] == str(img_file)
    texts = [str(call.args[0]) for call in send_reply.await_args_list]
    if delivery == "ok":
        assert any("发图给你啦" in msg for msg in texts)
    else:
        assert any("图片发送失败" in msg and "抽卡统计可稍后查看" in msg for msg in texts)
        assert all("发图给你啦" not in msg for msg in texts)


def test_prompt_composer_and_search_schema_include_uncertainty_auto_search():
    from plugins.search.plugin import Plugin as SearchPlugin

    for mode, is_owner in (("companion", True), ("companion", False), ("utility", False)):
        l0_text = PromptComposer.build_l0_static_system(
            core_persona="你是五十铃怜。",
            mode=mode,
            is_owner=is_owner,
        )
        assert "search" in l0_text
        assert "不确定" in l0_text

    schemas = SearchPlugin().get_tool_schema()
    if isinstance(schemas, dict):
        schemas = [schemas]
    search_schema = [s for s in schemas if s.get("name") == "search"][0]
    desc = search_schema["description"]
    assert "不确定" in desc or "拿不准" in desc

@pytest.mark.asyncio
@pytest.mark.parametrize(("source", "owner", "mentioned", "allowed"), [
    ("desktop", False, False, True),
    ("qq_private", True, False, True),
    ("qq_private", False, False, False),
    ("qq_group", True, True, True),
    ("qq_group", True, False, False),
    ("qq_group", False, True, False),
    ("metadata_private", False, False, False),
    ("metadata_group", True, False, False),
])
async def test_adapted_alias_enforces_current_caller_policy(tmp_path, source, owner, mentioned, allowed):
    from modules.plugin_manager import PluginManager

    seen = []
    def resolve_policy(ctx, *, invoked_tool="", args="", **kw):
        if ctx is not None:
            seen.append((invoked_tool, args))
        return {"allow_local": True, "allow_remote_qq": True, "allow_qq_owner": True,
                "allow_qq_others": False, "allow_group_without_at": False}

    manager = PluginManager(plugin_dir=str(tmp_path), extra_plugin_dirs=[])
    plugin = SimpleNamespace(get_tool_schema=lambda: {"name": "lookup", "description": "lookup",
                                                      "parameters": {"type": "object"}},
                             resolve_access_control=resolve_policy, llm_commands=["lookup"])
    manager.plugins = {"example": plugin}
    plugin.run = AsyncMock(return_value="done")
    bus = ExtensionBus(plugin_manager=manager)
    ctx = {"source": source, "channel_meta": {"is_owner": owner, "at_me": mentioned}}
    if source.startswith("metadata_"):
        ctx.pop("source")
        ctx["channel_meta"]["source"] = source.replace("metadata_", "qq_")
    result, = await bus.execute_tool_calls([ToolCallRequest(id="c", name="lookup", arguments={"query": "note"})], ctx)
    assert seen and seen[-1] == ("lookup", "note")
    assert result.triggered is allowed
    assert plugin.run.await_count == int(allowed)


@pytest.mark.asyncio
async def test_plugin_policy_and_action_are_resolved_once(tmp_path):
    from modules.plugin_manager import PluginManager

    manager = PluginManager(plugin_dir=str(tmp_path))
    plugin = SimpleNamespace(
        plugin_trigger="lookup", resolve_access_control=Mock(return_value={"allow_local": True}),
        resolve_gated_action=Mock(return_value=None), run=AsyncMock(return_value="ok"),
        get_tool_schema=lambda: {"name": "lookup", "parameters": {"type": "object"}},
    )
    manager.plugins = {"lookup": plugin}
    bus = ExtensionBus(plugin_manager=manager)
    plugin.resolve_access_control.reset_mock()  # discovery uses no caller
    call = ToolCallRequest(id="x", name="lookup", arguments={"query": "abc"})
    result, = await bus.execute_tool_calls([call], {"source": "desktop"})
    assert result.content == "ok"
    plugin.resolve_access_control.assert_called_once()
    plugin.resolve_gated_action.assert_called_once()
    plugin.run.assert_awaited_once()

    calls = []
    def broken_policy(ctx):
        calls.append(ctx)
        raise TypeError("inside legacy plugin")

    plugin.resolve_access_control = broken_policy
    result, = await bus.execute_tool_calls([call], {"source": "desktop"})
    assert not result.triggered and len(calls) == 1
    plugin.run.assert_awaited_once()


def test_explicit_chat_routing(monkeypatch):
    from services.chat_service import ChatService

    svc = ChatService.__new__(ChatService)
    svc.force_unified_agent_loop = None
    monkeypatch.delenv("SUZU_USE_UNIFIED_LOOP", raising=False)
    assert svc._should_use_unified_loop("desktop", {})
    assert svc._should_use_unified_loop("qq_gateway", {})
    assert not svc._should_use_unified_loop("screen_sensor", {})
    assert not svc._should_use_unified_loop("music_sensor", {})
    assert not svc._should_use_unified_loop("desktop", {"sensor_category": "reminder"})
    monkeypatch.setenv("SUZU_USE_UNIFIED_LOOP", "off")
    assert not svc._should_use_unified_loop("qq_gateway", {})

@pytest.mark.asyncio
async def test_plugin_confirmation_keeps_alias_and_waits_for_approval(tmp_path, monkeypatch):
    from modules.plugin_manager import PluginManager
    from services.security import pending_confirm

    monkeypatch.setattr(pending_confirm, "_default_store", pending_confirm.PendingConfirmStore())
    manager = PluginManager(plugin_dir=str(tmp_path))
    plugin = SimpleNamespace(plugin_trigger="example", gated_action="system.exec_code",
                             access_control={"allow_remote_qq": True, "allow_qq_owner": True},
                             get_tool_schema=lambda: {"name": "lookup", "parameters": {"type": "object"}},
                             run=AsyncMock(return_value="fixture"))
    manager.plugins = {"example": plugin}
    bus = ExtensionBus(plugin_manager=manager)
    ctx = {"source": "qq_private", "channel_meta": {"is_owner": True, "user_id": "1"}}
    result, = await bus.execute_tool_calls([ToolCallRequest(id="1", name="lookup", arguments={})], ctx)
    assert result.requires_confirmation
    plugin.run.assert_not_awaited()
    pending = pending_confirm.get_pending_confirm_store().peek(session_key=pending_confirm.session_key_from_ctx(ctx))
    assert pending.payload["invoked_tool"] == "lookup"
