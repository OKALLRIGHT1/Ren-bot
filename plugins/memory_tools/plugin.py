from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

from modules.memory_core import MemoryCoreService
from services.capability_manager import ToolCapability, ToolCapabilityMatch


DIARY_ALIASES = frozenset(
    {"check_history", "check_diary", "review_yesterday", "export_diary", "save_diary", "diary_manager"}
)
BRIDGE_ALIASES = frozenset({"/桥接", "/跨通道", "/channel_bridge", "owner_channel_bridge"})


class Plugin:
    name = "记忆与日记"
    type = "react"
    self_callable = True
    llm_commands = ["memory_tools", "diary_manager", "owner_channel_bridge"]
    aliases = [
        "/memory",
        "/记忆",
        "/桥接",
        "/跨通道",
        "/channel_bridge",
        "check_history",
        "check_diary",
        "review_yesterday",
        "export_diary",
        "save_diary",
    ]
    direct_command_aliases = ["/memory", "/记忆", "/桥接", "/跨通道", "/channel_bridge"]
    description = "包含：长期记忆与活动统计、每日日记查询与导出、主人跨通道近史摘要。"
    example_arg = "query ||| 我上次开会开了多久"

    def __init__(self):
        self._diary = None
        self._bridge = None
        try:
            from plugins.composite_plugin import attach_inner_config
            from plugins.diary_export.plugin import Plugin as DiaryPlugin
            from plugins.owner_channel_bridge.plugin import Plugin as BridgePlugin

            self._diary = DiaryPlugin()
            attach_inner_config(self._diary, "diary_export")
            self._bridge = BridgePlugin()
            attach_inner_config(self._bridge, "owner_channel_bridge")
        except Exception:
            pass

    def _sync_bridge_settings(self) -> None:
        bridge = getattr(self, "_bridge", None)
        if bridge is None:
            return
        settings = getattr(self, "settings", None) or {}
        if not isinstance(settings, dict):
            return
        cur = dict(getattr(bridge, "settings", None) or {})
        if "bridge_max_items" in settings:
            cur["max_items"] = settings["bridge_max_items"]
        if "bridge_max_chars" in settings:
            cur["max_chars"] = settings["bridge_max_chars"]
        bridge.settings = cur

    def reload_config(self):
        self._sync_bridge_settings()

    def get_tool_schema(self):
        mem_schema = {
            "name": "memory_tools",
            "description": "查询或记录长期记忆、人物画像、状态演进或本地活动统计。",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["query", "profile", "activity", "note"],
                        "description": "query=回忆过往，profile=人物画像，activity=活动时长，note=记下新偏好/近况/待关心事项",
                    },
                    "query": {
                        "type": "string",
                        "description": "查询词，或 action=note 时要记住的内容",
                    },
                    "supersede_topic": {
                        "type": "string",
                        "description": "可选：action=note 时被新状态取代的旧状态关键词",
                    },
                    "followup_after_hours": {
                        "type": "number",
                        "description": "可选：action=note 时几小时后主动关心",
                    },
                },
                "required": ["query"],
            },
        }
        schemas = [mem_schema]
        diary = getattr(self, "_diary", None)
        if diary is not None and hasattr(diary, "get_tool_schema"):
            d_schema = diary.get_tool_schema()
            if isinstance(d_schema, dict):
                schemas.append(d_schema)
        return schemas

    def format_invocation(self, arguments, tool_name=None):
        args = dict(arguments or {})
        diary = getattr(self, "_diary", None)
        if diary is not None and str(tool_name or "").strip().lower() == "diary_manager":
            return diary.format_invocation(args)
        action = str(args.get("action") or "query").strip().lower() or "query"
        query = str(args.get("query") or args.get("content") or "").strip()
        if action == "note":
            sup = str(args.get("supersede_topic") or "").strip()
            hours = str(args.get("followup_after_hours") or "0").strip()
            return f"note ||| {query} ||| {sup} ||| {hours}"
        if action in {"query", "profile", "activity"} and query:
            return f"{action} ||| {query}"
        return query

    def get_capabilities(self):
        caps = [
            ToolCapability(
                id="memory.query",
                plugin="memory_tools",
                trigger_mode="natural",
                match=self._match_memory,
                description="查询用户过去说过的事实或共同经历",
                examples=["还记得我上次说了什么吗", "我之前提过的项目是什么"],
            ),
            ToolCapability(
                id="memory.person_profile",
                plugin="memory_tools",
                trigger_mode="natural",
                match=self._match_profile,
                description="查询当前人物画像和稳定偏好",
                examples=["你对我的印象是什么", "我喜欢什么"],
            ),
            ToolCapability(
                id="activity.query",
                plugin="memory_tools",
                trigger_mode="natural",
                match=self._match_activity,
                description="查询本地活动、学习、会议或软件使用时长",
                examples=["我昨天学习了多久", "我上次开会开了多久"],
            ),
        ]
        bridge = getattr(self, "_bridge", None)
        if bridge is not None and hasattr(bridge, "get_capabilities"):
            caps.extend(list(bridge.get_capabilities() or []))
        return caps

    async def run(self, args: str, ctx: Dict[str, Any]) -> str:
        ctx_dict = ctx if isinstance(ctx, dict) else {}
        invoked_tool = str(ctx_dict.get("invoked_tool") or "").strip().lower()
        invoked_alias = str(ctx_dict.get("invoked_alias") or "").strip()
        raw_input = str(args or "").strip()

        diary = getattr(self, "_diary", None)
        if diary is not None and (
            invoked_tool == "diary_manager"
            or invoked_alias in DIARY_ALIASES
            or any(raw_input.startswith(a) for a in DIARY_ALIASES)
        ):
            return await diary.run(raw_input, ctx_dict)

        bridge = getattr(self, "_bridge", None)
        if bridge is not None and (
            invoked_tool == "owner_channel_bridge"
            or invoked_alias in BRIDGE_ALIASES
            or any(raw_input == a or raw_input.startswith(a + " ") for a in BRIDGE_ALIASES)
        ):
            self._sync_bridge_settings()
            return await bridge.run(raw_input, ctx_dict)

        core = self._get_core(ctx)
        if core is None:
            return "记忆服务当前不可用"
        raw = self._strip_alias(str(args or "").strip())
        action, payload = self._parse_action(raw)
        session_id = str((ctx or {}).get("memory_session_id") or "").strip()
        person_id = str((ctx or {}).get("memory_person_id") or "owner").strip() or "owner"
        character_id = str((ctx or {}).get("character_id") or "default").strip() or "default"

        if action == "note":
            parts = [p.strip() for p in payload.split("|||")]
            content = parts[0] if parts else payload
            supersede = parts[1] if len(parts) > 1 else ""
            try:
                followup_h = float(parts[2]) if len(parts) > 2 and parts[2] else 0.0
            except Exception:
                followup_h = 0.0
            smart_mem = (ctx or {}).get("smart_memory")
            if smart_mem is not None and hasattr(smart_mem, "note"):
                return await smart_mem.note(
                    content,
                    person_id=person_id,
                    character_id=character_id,
                    session_id=session_id,
                    supersede_topic=supersede,
                    followup_after_hours=followup_h,
                )
            await asyncio.to_thread(
                core.upsert_memory_record,
                kind="fact",
                key=f"note.{abs(hash(content)) % 100000}",
                subject_id=person_id,
                session_id=session_id,
                content=content,
                source_type="memory_tools",
                source_id="manual_note",
            )
            return f"已记录：{content}"

        query = payload or str((ctx or {}).get("user_text") or "").strip()
        if action == "profile" or core.detect_intent(query) == "profile":
            profile = await asyncio.to_thread(core.get_person_profile, person_id)
            return profile.text or "还没有形成可靠的人物画像"
        if action == "activity" or core.detect_intent(query) == "activity":
            return await asyncio.to_thread(core.query_activity, query)

        recent = list(getattr((ctx or {}).get("brain"), "short_term_memory", None) or [])[-8:]
        result = await asyncio.to_thread(
            core.build_reply_context,
            query,
            session_id=session_id,
            person_id=person_id,
            recent_messages=recent,
            use_llm=False,
        )
        return result.memory_text or "没有找到与这个问题直接相关的可靠记录"

    def should_handle_direct(self, text: str, context: Dict[str, Any], key: str) -> bool:
        raw = str(text or "").strip()
        return any(raw == alias or raw.startswith(alias + " ") for alias in self.direct_command_aliases)

    @staticmethod
    def _get_core(ctx: Dict[str, Any]) -> Optional[MemoryCoreService]:
        brain = (ctx or {}).get("brain")
        core = getattr(brain, "memory_core", None)
        return core if isinstance(core, MemoryCoreService) else None

    @staticmethod
    def _parse_action(text: str) -> tuple[str, str]:
        parts = [part.strip() for part in str(text or "").split("|||", 1)]
        if len(parts) == 2 and parts[0].lower() in {"query", "profile", "activity", "note"}:
            return parts[0].lower(), parts[1]
        return "query", str(text or "").strip()

    def _strip_alias(self, text: str) -> str:
        for alias in self.direct_command_aliases:
            if text == alias:
                return ""
            if text.startswith(alias + " "):
                return text[len(alias) :].strip()
        return text

    @staticmethod
    def _match_memory(text: str, ctx: Dict[str, Any]) -> Optional[ToolCapabilityMatch]:
        del ctx
        raw = str(text or "").strip()
        if MemoryCoreService.detect_intent(raw) != "episode":
            return None
        score = 0.9 if any(cue in raw for cue in ("还记得", "记得吗", "我上次", "我之前", "我说过")) else 0.66
        return ToolCapabilityMatch(
            capability_id="memory.query",
            plugin="memory_tools",
            score=score,
            raw_text=raw,
            reason="explicit_recall_intent",
        )

    @staticmethod
    def _match_profile(text: str, ctx: Dict[str, Any]) -> Optional[ToolCapabilityMatch]:
        del ctx
        raw = str(text or "").strip()
        if MemoryCoreService.detect_intent(raw) != "profile":
            return None
        return ToolCapabilityMatch(
            capability_id="memory.person_profile",
            plugin="memory_tools",
            score=0.9,
            raw_text=raw,
            reason="explicit_profile_intent",
        )

    @staticmethod
    def _match_activity(text: str, ctx: Dict[str, Any]) -> Optional[ToolCapabilityMatch]:
        del ctx
        raw = str(text or "").strip()
        if MemoryCoreService.detect_intent(raw) != "activity":
            return None
        return ToolCapabilityMatch(
            capability_id="activity.query",
            plugin="memory_tools",
            score=0.92,
            raw_text=raw,
            reason="explicit_activity_query",
        )
