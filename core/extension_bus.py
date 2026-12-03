"""Micro-Kernel ExtensionBus: unified ToolRegistry, ContextHooks, and SubAgents.

Zero business plugin hardcoding:
- Wraps legacy Ren-bot-plugin plugins transparently into native ToolSpecs
- Projects allowed MCP server tools directly as first-class on_demand ToolSpecs
- Executes read-only concurrency-safe ToolCallRequests in parallel via asyncio.gather
- Collects L3 dynamic context snippets via ContextProvider hooks
- Dispatches heavy multi-step tasks asynchronously to SubAgent plugins
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import sys
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Literal, Optional, Sequence, Set, Tuple

from core.llm.types import ToolCallRequest
from services.action_gate import ActionGate, ActionRisk
from modules.plugin_contract import PluginAccessDenied, call_plugin_hook
from services.security.actor import resolve_actor_context
from services.chat_support.tool_schema import (
    MODEL_DISCOVERY_DENY_TRIGGERS,
    iter_plugin_tool_schemas,
    plugin_is_self_callable,
    plugin_trigger_name,
)

ToolExposure = Literal["core", "on_demand", "command_only"]
ToolRisk = Literal["read", "low", "high"]

_SAFE_TOOL_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

TOOL_SEARCH_SPEC_NAME = "tool_search"
DELEGATE_SUBAGENT_SPEC_NAME = "delegate_subagent"


def sanitize_tool_name(raw_name: str) -> str:
    """Ensure function tool name conforms to OpenAI/Gemini ^[a-zA-Z0-9_-]{1,64}$."""
    raw = str(raw_name or "").strip()
    if _SAFE_TOOL_NAME_RE.match(raw):
        return raw
    # Map mcp.server.tool -> mcp__server__tool
    cleaned = raw.replace(".", "__")
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", cleaned).strip("_")
    if not cleaned:
        cleaned = f"tool_{ abs(hash(raw)) % 100000 }"
    return cleaned[:64]


@dataclass(frozen=True)
class ToolExecutionOutput:
    call_id: str
    name: str
    content: str
    triggered: bool = True
    requires_confirmation: bool = False
    confirmation_prompt: str = ""
    plugin_trigger: str = ""
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: Dict[str, Any]
    handler: Callable[[Dict[str, Any], Dict[str, Any]], Awaitable[ToolExecutionOutput]]
    exposure: ToolExposure = "on_demand"
    risk: ToolRisk = "read"
    gated_action: str = ""
    concurrency_safe: bool = True
    plugin_trigger: str = ""
    source: str = "plugin"  # builtin | plugin | mcp | subagent
    allowed_channels: Set[str] = field(
        default_factory=lambda: {"desktop", "qq_private", "qq_group"}
    )

    available: Optional[Callable[[str, Dict[str, Any]], bool]] = None
    directory_label: str = ""

    def is_available(self, ctx):
        if self.available is None:
            return True
        try:
            return self.available(self.name, ctx or {})
        except Exception:
            # A broken optional plugin must not interrupt discovery for the whole turn.
            return False

    def to_openai_tool(self) -> Dict[str, Any]:
        params = (
            dict(self.parameters)
            if isinstance(self.parameters, dict)
            else {"type": "object", "properties": {}}
        )
        if "type" not in params:
            params["type"] = "object"
        if "properties" not in params:
            params["properties"] = {}
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": params,
            },
        }


@dataclass(frozen=True)
class SubAgentReceipt:
    accepted: bool
    task_id: str
    agent_id: str
    message: str
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SubAgentSpec:
    agent_id: str
    name: str
    description: str
    submit_fn: Callable[[str, Dict[str, Any], Dict[str, Any]], Awaitable[SubAgentReceipt | ToolExecutionOutput]]
    status_fn: Optional[Callable[[str, Dict[str, Any]], Awaitable[str]]] = None
    cancel_fn: Optional[Callable[[str, Dict[str, Any]], Awaitable[bool]]] = None
    gated_action: str = ""
    allowed_channels: Set[str] = field(
        default_factory=lambda: {"desktop", "qq_private"}
    )


def resolve_channel_kind(ctx: Optional[Dict[str, Any]]) -> str:
    actor = resolve_actor_context(ctx)
    if not actor.is_remote_qq:
        return "desktop"
    return "qq_group" if actor.channel.value == "group" else "qq_private"


class ExtensionBus:
    """Central registry decoupling Core Kernel from plugins, MCP servers, and SubAgents."""

    def __init__(
        self,
        *,
        plugin_manager: Any = None,
        action_gate: Optional[ActionGate] = None,
        event_bus: Any = None,
        logger: Any = None,
    ) -> None:
        self.plugin_manager = plugin_manager
        self.action_gate = action_gate or ActionGate()
        self.event_bus = event_bus
        self.logger = logger

        self._builtin_tools: Dict[str, ToolSpec] = {}
        self._plugin_tools: Dict[str, ToolSpec] = {}
        self._mcp_tools: Dict[str, ToolSpec] = {}
        self._context_providers: List[Tuple[str, Callable[[Dict[str, Any]], Optional[str]]]] = []
        self._subagents: Dict[str, SubAgentSpec] = {}

        self._plugin_context_providers = {}
        self._plugin_subagents = {}
        self._register_meta_tools()
        if plugin_manager is not None:
            self.sync_from_plugin_manager()

    # ------------------------------------------------------------------ registration

    def register_builtin_tool(self, spec: ToolSpec) -> None:
        self._builtin_tools[spec.name] = spec

    def register_context_provider(
        self, name: str, provider: Callable[[Dict[str, Any]], Optional[str]]
    ) -> None:
        self._context_providers = [
            (n, fn) for n, fn in self._context_providers if n != name
        ]
        self._context_providers.append((name, provider))

    def register_subagent(self, spec: SubAgentSpec) -> None:
        self._subagents[spec.agent_id] = spec

    def list_subagents(self, ctx: Optional[Dict[str, Any]] = None) -> List[SubAgentSpec]:
        if not resolve_actor_context(ctx).has_owner_task_access:
            return []
        channel = resolve_channel_kind(ctx)
        return [
            spec
            for spec in {**self._plugin_subagents, **self._subagents}.values()
            if channel in spec.allowed_channels
        ]

    # ------------------------------------------------------------------ sync with PluginManager & MCP

    def sync_from_plugin_manager(self) -> None:
        """Build unified ToolSpecs, ContextProviders, and SubAgents from loaded plugins."""
        context_providers = {}
        subagents = {}
        self._plugin_tools.clear()
        self._mcp_tools.clear()
        pm = self.plugin_manager
        if pm is None:
            self._plugin_context_providers = {}
            self._plugin_subagents = {}
            return

        seen_plugins: set[int] = set()
        all_mappings = (
            getattr(pm, "plugins", None) or {},
            getattr(pm, "react_map", None) or {},
            getattr(pm, "delegate_map", None) or {},
            getattr(pm, "direct_map", None) or {},
        )
        for mapping in all_mappings:
            if not isinstance(mapping, dict):
                continue
            for key, plugin in mapping.items():
                if plugin is None or id(plugin) in seen_plugins:
                    continue
                seen_plugins.add(id(plugin))
                trigger = plugin_trigger_name(plugin) or str(key or "").strip()
                if trigger in getattr(pm, "disabled_plugins", set()):
                    continue

                context_providers.update(self._discover_plugin_context_hooks(trigger, plugin))
                agent = self._discover_plugin_subagent(trigger, plugin)
                if agent is not None:
                    subagents[agent.agent_id] = agent

                if trigger == "mcp_tools":
                    self._project_mcp_plugin_tools(plugin)
                    continue

                for spec in self._adapt_plugin_to_tool_specs(trigger, plugin):
                    self._plugin_tools[spec.name] = spec

        self._plugin_context_providers = context_providers
        self._plugin_subagents = subagents

    def _discover_plugin_context_hooks(self, trigger: str, plugin: Any):
        # 1. Explicit protocol method on plugin instance
        hook = getattr(plugin, "get_context_snippet", None)
        if callable(hook):
            yield f"plugin:{trigger}", lambda ctx, _fn=hook: str(_fn(ctx) or "").strip() or None
            return

        # 2. Auto-bridge legacy module-level *_context_block() functions without hardcoding plugin names
        mod_name = getattr(plugin.__class__, "__module__", "")
        mod = sys.modules.get(mod_name) if mod_name else None
        if mod is None:
            return
        for attr_name in dir(mod):
            if attr_name.startswith("latest_") and attr_name.endswith("_context_block"):
                fn = getattr(mod, attr_name, None)
                if callable(fn):
                    yield f"module:{trigger}:{attr_name}", lambda _ctx, _fn=fn: str(_fn() or "").strip() or None

    def _discover_plugin_subagent(self, trigger: str, plugin: Any) -> Optional[SubAgentSpec]:
        # Explicit SubAgent protocol on plugin
        submit_fn = getattr(plugin, "submit_subagent", None)
        if callable(submit_fn):
            return SubAgentSpec(
                agent_id=trigger,
                name=str(getattr(plugin, "name", trigger) or trigger),
                description=str(getattr(plugin, "description", "") or ""),
                submit_fn=submit_fn,
                status_fn=getattr(plugin, "status_subagent", None),
                cancel_fn=getattr(plugin, "cancel_subagent", None),
                gated_action=str(getattr(plugin, "gated_action", "") or ""),
            )

        # Built-in bridge for code_agent background TaskManager
        if trigger == "code_agent" and hasattr(plugin, "_submit"):
            async def _submit_code_agent(
                goal: str, extra: Dict[str, Any], ctx: Dict[str, Any], _p=plugin
            ) -> SubAgentReceipt | ToolExecutionOutput:
                action = str(extra.get("action") or "analyze").strip().lower()
                if action not in {"analyze", "modify"}:
                    action = "analyze"
                provider = str(extra.get("provider") or "").strip()
                cwd = str(extra.get("cwd") or ctx.get("cwd") or ".").strip()
                formatted = _p.format_invocation(
                    {
                        "action": action,
                        "provider": provider or None,
                        "cwd": cwd,
                        "prompt": goal,
                    }
                )
                run_ctx = dict(ctx, invoked_tool="code_agent", gated_action="system.code_agent")
                output = await self._execute_formatted_plugin(
                    _p, trigger, DELEGATE_SUBAGENT_SPEC_NAME, formatted, run_ctx
                )
                if not output.triggered or output.requires_confirmation:
                    return output
                reply_text = output.content
                m = re.search(r"任务\s+([A-Za-z0-9_-]+)", str(reply_text or ""))
                task_id = m.group(1) if m else uuid.uuid4().hex[:8]
                return SubAgentReceipt(
                    accepted=True,
                    task_id=task_id,
                    agent_id="code_agent",
                    message=str(reply_text or "已提交代码代理后台任务。"),
                )

            return SubAgentSpec(
                agent_id="code_agent",
                name="代码代理副脑",
                description="将代码库分析、排查或修改委托给后台 Codex / Claude Code / DSH 执行，不阻塞当前对话。",
                submit_fn=_submit_code_agent,
                allowed_channels={"desktop", "qq_private"},
            )

    def _project_mcp_plugin_tools(self, mcp_plugin: Any) -> None:
        try:
            servers = mcp_plugin._servers() if hasattr(mcp_plugin, "_servers") else []
            if not servers:
                return
            bridge = mcp_plugin._ensure_bridge()
            mcp_tools = bridge.list_tools() or []
        except Exception:
            return

        for mtool in mcp_tools:
            orig_name = str(getattr(mtool, "name", "") or "").strip()
            if not orig_name:
                continue
            allowed, _reason = (
                mcp_plugin._is_tool_allowed(orig_name)
                if hasattr(mcp_plugin, "_is_tool_allowed")
                else (True, "")
            )
            if not allowed:
                continue
            safe_name = sanitize_tool_name(orig_name)
            desc = str(getattr(mtool, "description", "") or f"MCP 工具 {orig_name}")
            input_schema = getattr(mtool, "input_schema", None)
            if not isinstance(input_schema, dict):
                input_schema = {"type": "object", "properties": {}}

            async def _mcp_handler(
                arguments: Dict[str, Any],
                ctx: Dict[str, Any],
                _plugin=mcp_plugin,
                _orig=orig_name,
                _safe=safe_name,
            ) -> ToolExecutionOutput:
                arg_str = (
                    f"call_tool ||| {_orig} ||| "
                    f"{json.dumps(arguments or {}, ensure_ascii=False)}"
                )
                run_ctx = dict(ctx or {}, invoked_tool=_orig)
                output = await self._execute_formatted_plugin(_plugin, "mcp_tools", _safe, arg_str, run_ctx)
                output.meta["mcp_tool"] = _orig
                return output

            self._mcp_tools[safe_name] = ToolSpec(
                name=safe_name,
                description=f"[MCP] {desc}",
                parameters=input_schema,
                handler=_mcp_handler,
                exposure="on_demand",
                risk="low",
                concurrency_safe=True,
                plugin_trigger="mcp_tools",
                source="mcp",
                allowed_channels={"desktop"},
            )

    def _adapt_plugin_to_tool_specs(self, trigger: str, plugin: Any) -> List[ToolSpec]:
        fallback_cmd = str(
            getattr(plugin, "llm_command", "") or trigger or ""
        ).strip()
        schemas = iter_plugin_tool_schemas(plugin, fallback_cmd)
        if not schemas:
            return []

        is_hidden = trigger in MODEL_DISCOVERY_DENY_TRIGGERS
        is_self_call = plugin_is_self_callable(plugin)

        gated_action = str(
            getattr(plugin, "gated_action", "")
            or ActionGate.PLUGIN_DEFAULT_ACTIONS.get(trigger, "")
        ).strip()
        risk_enum = (
            self.action_gate._risk_for(gated_action)
            if gated_action
            else ActionRisk.READ
        )
        risk: ToolRisk = (
            "high"
            if risk_enum == ActionRisk.HIGH
            else ("low" if risk_enum == ActionRisk.LOW else "read")
        )
        concurrency_safe = risk == "read"

        def _channels_from_access(ac: Dict[str, Any], *, force_all: bool = False) -> Set[str]:
            if force_all:
                return {"desktop", "qq_private", "qq_group"}
            ch: Set[str] = set()
            if ac.get("allow_local", True):
                ch.add("desktop")
            if ac.get("allow_remote_qq", True):
                if ac.get("allow_qq_owner", True) or ac.get("allow_qq_others", False):
                    ch.update(("qq_private", "qq_group"))
            return ch

        base_access = getattr(plugin, "access_control", None) or {}
        resolver = getattr(plugin, "resolve_access_control", None)

        specs: List[ToolSpec] = []
        for schema in schemas:
            raw_tool_name = str(schema.get("name") or fallback_cmd or trigger).strip()
            tool_lower = raw_tool_name.lower()
            is_search_tool = tool_lower in {"search", "search_web", "web_reader"}

            # Per-schema exposure: memory_tools stays command_only (V2 core has memory_recall/note),
            # while diary_manager / owner_channel_bridge absorbed inside memory_tools remain on_demand.
            if tool_lower == "memory_tools" or raw_tool_name in getattr(plugin, "command_only_tools", ()):
                exposure: ToolExposure = "command_only"
            elif is_search_tool:
                exposure = "core"
            elif is_hidden:
                exposure = "command_only"
            elif is_self_call and trigger != "memory_tools":
                exposure = "core"
            else:
                exposure = "on_demand"

            schema_access = base_access
            if callable(resolver):
                try:
                    resolved_ac = call_plugin_hook(resolver, None, invoked_tool=raw_tool_name)
                    if isinstance(resolved_ac, dict) and resolved_ac:
                        schema_access = resolved_ac
                except Exception:
                    schema_access = base_access
            allowed_channels = _channels_from_access(
                schema_access,
                force_all=(tool_lower in {"search", "search_web"}),
            )
            raw_name = str(schema.get("name") or fallback_cmd or trigger).strip()
            safe_name = sanitize_tool_name(raw_name)

            async def _plugin_handler(
                arguments: Dict[str, Any],
                ctx: Dict[str, Any],
                _trigger=trigger,
                _raw_name=raw_name,
                _safe_name=safe_name,
                _plugin=plugin,
            ) -> ToolExecutionOutput:
                return await self._invoke_adapted_plugin(
                    trigger=_trigger,
                    tool_name=_raw_name,
                    safe_name=_safe_name,
                    plugin=_plugin,
                    arguments=arguments,
                    ctx=ctx,
                )

            specs.append(
                ToolSpec(
                    name=safe_name,
                    description=str(schema.get("description") or getattr(plugin, "description", "") or ""),
                    parameters=schema.get("parameters") or {"type": "object", "properties": {}},
                    handler=_plugin_handler,
                    exposure=exposure,
                    risk=risk,
                    gated_action=gated_action,
                    concurrency_safe=concurrency_safe,
                    plugin_trigger=trigger,
                    source="plugin",
                    allowed_channels=set(allowed_channels),
                    available=getattr(plugin, "is_tool_available", None),
                    directory_label=getattr(plugin, "tool_directory_labels", {}).get(raw_name, ""),
                )
            )
        return specs


    async def _invoke_adapted_plugin(
        self,
        *,
        trigger: str,
        tool_name: str,
        safe_name: str,
        plugin: Any,
        arguments: Dict[str, Any],
        ctx: Dict[str, Any],
    ) -> ToolExecutionOutput:
        from services.chat_support.tool_invocation import format_invocation

        run_ctx = dict(ctx or {})
        run_ctx["invoked_tool"] = tool_name
        arg_str = format_invocation(plugin, arguments or {}, tool_name=tool_name)
        return await self._execute_formatted_plugin(plugin, trigger, safe_name, arg_str, run_ctx)

    async def _execute_formatted_plugin(
        self, plugin: Any, trigger: str, safe_name: str, arg_str: str, run_ctx: Dict[str, Any]
    ) -> ToolExecutionOutput:
        try:
            raw_out = await self.plugin_manager.execute_plugin(
                plugin, arg_str, run_ctx, gate=self.action_gate, caller_confirms=True
            )
        except PluginAccessDenied as exc:
            return ToolExecutionOutput(call_id="", name=safe_name, content=str(exc),
                                       triggered=False, plugin_trigger=trigger)

        if isinstance(raw_out, dict) and raw_out.get("__agent_result__") == "confirmation_required":
            summary = str(raw_out.get("summary") or f"确认执行 {trigger}").strip()
            payload = raw_out.get("payload")
            gated_action = payload.get("gated_action", "") if isinstance(payload, dict) else ""
            return await self._request_confirmation(
                trigger=str(raw_out.get("trigger") or trigger),
                tool_name=safe_name,
                arg_str=arg_str,
                gated_action=gated_action,
                ctx=run_ctx,
                custom_payload=payload,
                custom_summary=summary,
            )

        if isinstance(raw_out, dict) and raw_out.get("__type__") == "gateway_image" and raw_out.get("image_path"):
            summary_txt = str(
                raw_out.get("caption")
                or raw_out.get("success_text")
                or raw_out.get("summary")
                or ""
            ).strip()
            return ToolExecutionOutput(
                call_id="",
                name=safe_name,
                content=f"[图片已生成，尚未确认投递] {summary_txt}",
                triggered=True,
                plugin_trigger=trigger,
                meta={"gateway_image": dict(raw_out)},
            )

        return ToolExecutionOutput(
            call_id="",
            name=safe_name,
            content=str(raw_out if raw_out is not None else "已执行完成。"),
            triggered=True,
            plugin_trigger=trigger,
        )

    async def _request_confirmation(
        self,
        *,
        trigger: str,
        tool_name: str,
        arg_str: str,
        gated_action: str,
        ctx: Dict[str, Any],
        custom_payload: Optional[Dict[str, Any]] = None,
        custom_summary: str = "",
    ) -> ToolExecutionOutput:
        summary = custom_summary or f"即将执行高风险操作 `{trigger}`：{arg_str[:120]}"
        agent_rt = (ctx or {}).get("agent_runtime")
        payload = (
            dict(custom_payload)
            if isinstance(custom_payload, dict)
            else {"mode": "gate_rerun", "args": arg_str, "gated_action": gated_action}
        )
        if agent_rt is not None and hasattr(agent_rt, "_handle_confirmation_required"):
            outcome = await agent_rt._handle_confirmation_required(
                {
                    "__agent_result__": "confirmation_required",
                    "trigger": trigger,
                    "summary": summary,
                    "payload": payload,
                },
                ctx,
            )
            via_popup = (outcome.meta or {}).get("via") == "local_popup"
            if via_popup and "已取消" not in str(outcome.reply or ""):
                return ToolExecutionOutput(
                    call_id="",
                    name=tool_name,
                    content=str(outcome.reply or ""),
                    triggered=True,
                    requires_confirmation=False,
                    plugin_trigger=trigger,
                )
            return ToolExecutionOutput(
                call_id="",
                name=tool_name,
                content=str(outcome.reply or summary),
                triggered=True,
                requires_confirmation=True,
                confirmation_prompt=str(outcome.reply or summary),
                plugin_trigger=trigger,
            )

        from services.security.pending_confirm import (
            confirm_prompt,
            get_pending_confirm_store,
            session_key_from_ctx,
        )

        get_pending_confirm_store().try_set(
            trigger=trigger,
            summary=summary,
            payload=payload,
            expires_in=300,
            session_key=session_key_from_ctx(ctx),
        )
        prompt_txt = confirm_prompt(summary)
        return ToolExecutionOutput(
            call_id="",
            name=tool_name,
            content=prompt_txt,
            triggered=True,
            requires_confirmation=True,
            confirmation_prompt=prompt_txt,
            plugin_trigger=trigger,
        )

    # ------------------------------------------------------------------ Built-in Meta Tools

    def _register_meta_tools(self) -> None:
        async def _handle_tool_search(
            arguments: Dict[str, Any], ctx: Dict[str, Any]
        ) -> ToolExecutionOutput:
            query = str((arguments or {}).get("query") or "").strip()
            matched = self.search_on_demand_tools(query, ctx=ctx, limit=6)
            if not matched:
                return ToolExecutionOutput(
                    call_id="",
                    name=TOOL_SEARCH_SPEC_NAME,
                    content=f"未找到与「{query}」匹配的扩展工具，请直接自然回答或换个关键词。",
                    triggered=True,
                    meta={"admitted_names": []},
                )
            lines = ["已解锁以下工具（下一步可直接作为函数调用）："]
            admitted_names: list[str] = []
            for spec in matched:
                admitted_names.append(spec.name)
                lines.append(f"- {spec.name}: {spec.description[:90]}")
            return ToolExecutionOutput(
                call_id="",
                name=TOOL_SEARCH_SPEC_NAME,
                content="\n".join(lines),
                triggered=True,
                meta={"admitted_names": admitted_names},
            )

        self.register_builtin_tool(
            ToolSpec(
                name=TOOL_SEARCH_SPEC_NAME,
                description="当常驻工具不够用（如查天气、控制音乐、定时提醒、查百科、导出日记、MCP扩展等）时，按关键词搜索并解锁对应工具。普通闲聊切勿调用。",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "要查找的能力关键词，如 天气 / 音乐 / 提醒 / 萌百 / 待办",
                        }
                    },
                    "required": ["query"],
                },
                handler=_handle_tool_search,
                exposure="core",
                risk="read",
                concurrency_safe=True,
                source="builtin",
            )
        )

        async def _handle_delegate_subagent(
            arguments: Dict[str, Any], ctx: Dict[str, Any]
        ) -> ToolExecutionOutput:
            agent_id = str((arguments or {}).get("agent_id") or "").strip()
            goal = str((arguments or {}).get("goal") or "").strip()
            cwd = str((arguments or {}).get("cwd") or "").strip()
            available = {s.agent_id: s for s in self.list_subagents(ctx)}
            if not available:
                return ToolExecutionOutput(
                    call_id="",
                    name=DELEGATE_SUBAGENT_SPEC_NAME,
                    content="当前渠道没有可用的副脑插件。",
                    triggered=False,
                )
            spec = available.get(agent_id) or next(iter(available.values()))
            if spec.gated_action:
                decision = self.action_gate.evaluate(spec.gated_action, ctx)
                if not decision.allowed:
                    if decision.requires_confirmation:
                        return await self._request_confirmation(
                            trigger=spec.agent_id,
                            tool_name=DELEGATE_SUBAGENT_SPEC_NAME,
                            arg_str=goal,
                            gated_action=spec.gated_action,
                            ctx=ctx,
                        )
                    return ToolExecutionOutput(
                        call_id="",
                        name=DELEGATE_SUBAGENT_SPEC_NAME,
                        content=decision.deny_message(),
                        triggered=False,
                    )
            receipt = await spec.submit_fn(goal, {"cwd": cwd} if cwd else {}, ctx)
            if isinstance(receipt, ToolExecutionOutput):
                return receipt
            return ToolExecutionOutput(
                call_id="",
                name=DELEGATE_SUBAGENT_SPEC_NAME,
                content=f"[后台副脑已受理 task_id={receipt.task_id}] {receipt.message}",
                triggered=receipt.accepted,
                plugin_trigger=spec.agent_id,
                meta={"task_id": receipt.task_id, "agent_id": spec.agent_id},
            )

        self.register_builtin_tool(
            ToolSpec(
                name=DELEGATE_SUBAGENT_SPEC_NAME,
                description="将耗时的代码分析/修改或复杂多步重任务异步交给后台副脑插件执行，不阻塞当前陪聊。",
                parameters={
                    "type": "object",
                    "properties": {
                        "agent_id": {
                            "type": "string",
                            "description": "目标副脑 ID（如 code_agent）",
                        },
                        "goal": {
                            "type": "string",
                            "description": "清晰完整的任务目标说明",
                        },
                        "cwd": {
                            "type": "string",
                            "description": "可选工作目录路径",
                        },
                    },
                    "required": ["goal"],
                },
                handler=_handle_delegate_subagent,
                exposure="core",
                risk="high",
                concurrency_safe=False,
                source="subagent",
                allowed_channels={"desktop", "qq_private"},
            )
        )

    # ------------------------------------------------------------------ Query & Execution

    def all_tools(self) -> Dict[str, ToolSpec]:
        merged: Dict[str, ToolSpec] = {}
        merged.update(self._mcp_tools)
        merged.update(self._plugin_tools)
        merged.update(self._builtin_tools)
        return merged

    def get_tool(self, name: str) -> Optional[ToolSpec]:
        table = self.all_tools()
        key = str(name or "").strip()
        if key in table:
            return table[key]
        safe = sanitize_tool_name(key)
        return table.get(safe)

    def get_core_tools_for_turn(
        self,
        *,
        ctx: Optional[Dict[str, Any]] = None,
        mode: str = "companion",
        extra_admitted_names: Iterable[str] = (),
    ) -> List[ToolSpec]:
        channel = resolve_channel_kind(ctx)
        has_subagents = bool(self.list_subagents(ctx))
        table = self.all_tools()
        selected: List[ToolSpec] = []
        seen: set[str] = set()

        for spec in table.values():
            if channel not in spec.allowed_channels:
                continue
            if spec.name == DELEGATE_SUBAGENT_SPEC_NAME and (
                not has_subagents or mode == "utility"
            ):
                continue
            if mode == "utility" and spec.source == "builtin" and spec.name.startswith("memory_"):
                continue
            if spec.exposure == "core" and spec.is_available(ctx):
                selected.append(spec)
                seen.add(spec.name)

        for extra_name in extra_admitted_names or ():
            spec = self.get_tool(extra_name)
            if spec is not None and spec.name not in seen and channel in spec.allowed_channels and spec.is_available(ctx):
                selected.append(spec)
                seen.add(spec.name)

        return selected

    def search_on_demand_tools(
        self,
        query: str,
        *,
        ctx: Optional[Dict[str, Any]] = None,
        limit: int = 6,
    ) -> List[ToolSpec]:
        channel = resolve_channel_kind(ctx)
        q = str(query or "").strip().lower()
        tokens = [tok for tok in re.split(r"[\s,，、/|]+", q) if tok]
        # Also add 2-char CJK bigrams for fuzzy Chinese matching
        cjk_chars = "".join(re.findall(r"[\u4e00-\u9fff]", q))
        for i in range(len(cjk_chars) - 1):
            bg = cjk_chars[i : i + 2]
            if bg not in tokens:
                tokens.append(bg)
        if len(cjk_chars) == 1 and cjk_chars not in tokens:
            tokens.append(cjk_chars)

        scored: List[Tuple[float, ToolSpec]] = []
        for spec in self.all_tools().values():
            if spec.exposure != "on_demand":
                continue
            if channel not in spec.allowed_channels or not spec.is_available(ctx):
                continue
            haystack = f"{spec.name} {spec.plugin_trigger} {spec.description}".lower()
            if not tokens:
                scored.append((0.1, spec))
                continue
            score = 0.0
            if q and q in haystack:
                score += 3.0
            for tok in tokens:
                if tok in spec.name.lower() or tok in spec.plugin_trigger.lower():
                    score += 2.0
                elif tok in haystack:
                    score += 1.0
            if score > 0:
                scored.append((score, spec))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [spec for _s, spec in scored[: max(1, int(limit))]]

    def build_on_demand_directory_hint(self, ctx: Optional[Dict[str, Any]] = None) -> str:
        """Short 1-line summary of on-demand domains so model knows tool_search exists."""
        channel = resolve_channel_kind(ctx)
        groups: dict[str, list[str]] = {}
        for spec in self.all_tools().values():
            if spec.exposure != "on_demand" or channel not in spec.allowed_channels or not spec.is_available(ctx):
                continue
            labels = groups.setdefault(spec.plugin_trigger or spec.name, [])
            if spec.directory_label and spec.directory_label not in labels:
                labels.append(spec.directory_label)
        if not groups:
            return ""
        names = ["/".join(labels) for labels in groups.values() if labels]
        names.extend(name for name, labels in groups.items() if not labels)
        suffix = f" 等 {len(names)} 项" if len(names) > 14 else ""
        return "按需扩展能力（需要时先调 tool_search 解锁）：" + "、".join(names[:14]) + suffix

    def collect_context_snippets(self, ctx: Optional[Dict[str, Any]] = None) -> List[str]:
        # Local desktop/hardware plugin context snippets belong exclusively to Master's synced channels
        if not resolve_actor_context(ctx).has_owner_task_access:
            return []
        snippets: List[str] = []
        safe_ctx = dict(ctx or {})
        providers = {**self._plugin_context_providers, **dict(self._context_providers)}
        for provider in providers.values():
            try:
                val = provider(safe_ctx)
                if val and str(val).strip():
                    snippets.append(str(val).strip())
            except Exception:
                continue
        return snippets

    async def execute_tool_calls(
        self,
        calls: Sequence[ToolCallRequest],
        ctx: Dict[str, Any],
        *,
        allowed_tool_names: Optional[Set[str]] = None,
    ) -> List[ToolExecutionOutput]:
        """Execute multiple tool calls; batch consecutive concurrency-safe calls in parallel."""
        if not calls:
            return []

        channel = resolve_channel_kind(ctx)
        allow_set = (
            {sanitize_tool_name(n) for n in allowed_tool_names} | set(allowed_tool_names)
            if allowed_tool_names is not None
            else None
        )

        async def _run_one(call: ToolCallRequest) -> ToolExecutionOutput:
            spec = self.get_tool(call.name)
            if spec is None:
                return ToolExecutionOutput(
                    call_id=call.id,
                    name=call.name,
                    content=f"工具 `{call.name}` 未注册或不可用（如需扩展工具请先调用 tool_search）。",
                    triggered=False,
                )
            if allow_set is not None and spec.name not in allow_set and call.name not in allow_set:
                return ToolExecutionOutput(
                    call_id=call.id,
                    name=call.name,
                    content=f"工具 `{call.name}` 当前步骤未解锁，请先通过 tool_search 获取。",
                    triggered=False,
                )
            if channel not in spec.allowed_channels:
                return ToolExecutionOutput(
                    call_id=call.id,
                    name=call.name,
                    content=f"工具 `{call.name}` 不允许在当前渠道（{channel}）调用。",
                    triggered=False,
                )
            if not spec.is_available(ctx):
                return ToolExecutionOutput(call_id=call.id, name=call.name, content=f"工具 {spec.name} 当前没有可用数据源。", triggered=False)
            try:
                out = await spec.handler(dict(call.arguments or {}), dict(ctx or {}))
                return ToolExecutionOutput(
                    call_id=call.id,
                    name=call.name,
                    content=out.content,
                    triggered=out.triggered,
                    requires_confirmation=out.requires_confirmation,
                    confirmation_prompt=out.confirmation_prompt,
                    plugin_trigger=out.plugin_trigger or spec.plugin_trigger,
                    meta=dict(out.meta or {}),
                )
            except Exception as exc:
                return ToolExecutionOutput(
                    call_id=call.id,
                    name=call.name,
                    content=f"工具 `{call.name}` 执行异常：{exc}",
                    triggered=False,
                    plugin_trigger=spec.plugin_trigger,
                )

        # Group into parallelizable read-only batches vs sequential barriers
        results: List[ToolExecutionOutput] = []
        batch: List[ToolCallRequest] = []

        async def _flush_batch() -> None:
            nonlocal batch
            if not batch:
                return
            if len(batch) == 1:
                results.append(await _run_one(batch[0]))
            else:
                gathered = await asyncio.gather(*(_run_one(c) for c in batch))
                results.extend(gathered)
            batch = []

        for call in calls:
            spec = self.get_tool(call.name)
            is_parallel_safe = bool(spec is not None and spec.concurrency_safe)
            if is_parallel_safe:
                batch.append(call)
            else:
                await _flush_batch()
                one_out = await _run_one(call)
                results.append(one_out)
                if one_out.requires_confirmation:
                    break

        await _flush_batch()
        return results
