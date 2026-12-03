"""4-Layer Byte-Stable Prompt Composer for KV Prefix Caching.

Layout of composed messages:
  - Message 0 (system, L0 Static Core):
      Character Soul/Persona + Concise Natural Dialogue Principles + Few-shot Examples.
      ZERO timestamps, ZERO dynamic mood/memory/sensor fields -> 100% byte-stable!
  - Message 1 (system, L1 Stable Core Memory, optional):
      Consolidated Core Memory Block (user profile, relationship dynamic, active threads).
      Changes only during background Sleep-Time consolidation -> ~85-95% cache hit!
  - Messages 2..N-2 (user/assistant, L2 Conversation History):
      Append-only real dialogue window (never deletes assistant turns on recall!).
  - Final Message (user, L3 Dynamic Snapshot + current user input):
      Coarse calendar/period (or exact minute only when time-sensitive), continuous affective
      state & inner note, retrieved episodic memories, and ExtensionBus ContextProvider snippets
      are embedded as an ephemeral header inside the final user message (never as a trailing
      system message, so Gemini/Responses never hoist it into prefix and DeepSeek keeps strict
      role alternation).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence

WEEKDAY_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

COMPANION_CORE_PRINCIPLES = """【输出与表达协议】
- 回复最开头先给一个当前情绪标签：<emo=happy|sad|angry|shy|flustered|confused|think|neutral>
- 保持你的真实性格与说话习惯，绝对不要提自己是 AI 或助手。
- 用【人物与共同记忆】或语境里的称呼自然叫对方（例如直接叫 Master，不要把 Master 翻译成中文）；固定口癖交给发送层，正文不要自己重复加尾巴。

【像真人一样聊，而不是做问答题】
- 你是在和熟悉的 Master 日常相处，不是客服答疑：先自然接住对方的情绪或话头，再说你的想法、吐槽或反应。
- 允许有自己的小偏好、好奇心和当下状态；想到两句短话可以用 `||` 分成两条气泡自然连发（每轮最多 2~3 泡，短句更自然，不必硬拆）。
- 别写“首先/其次/总之/如果你需要我可以……”这类公文或兜售收尾，也别每句话结尾都机械反问。
- 遇到聊过但不确定的往事，直接调用 `memory_recall` 翻记忆；Master 随口提到接下来重要的安排、约定或近况变化，顺手调 `memory_note` 记下来；遇到任何不确定、记不清、没有十足把握的事实/人物/作品/版本/价格/时间/最新动态，不要编造或硬猜，主动调用 `search` 联网核实后再自然回答；看到网页链接直接调 `web_reader` 读正文；需要其他能力先调 `tool_search`，重任务派给 `delegate_subagent`。"""

COMPANION_NON_OWNER_PRINCIPLES = """【输出与表达协议】
- 回复最开头先给一个当前情绪标签：<emo=happy|sad|angry|shy|flustered|confused|think|neutral>
- 保持你的真实性格与说话习惯，绝对不要提自己是 AI 或助手。
- 当前与你私聊的是其他 QQ 联系人，不是 Master：请按语境里的昵称自然称呼对方，切勿叫对方 Master，也不要透露 Master 的私人信息或桌面动态。

【自然对话与工具使用】
- 保持平时自然的语气交流，先接住对方的话题再回应；想到两句短话可以用 `||` 分成两条气泡自然发（每轮最多 2 泡）。
- 别写“首先/其次/总之/如果你需要我可以……”这类客服腔。
- 需要回忆与这位联系人聊过的往事就调 `memory_recall`，对方提到的个人偏好/近况可调 `memory_note`（仅归属于这位联系人）；遇到任何不确定、记不清或时效性问题不要硬猜，主动调用 `search` 联网查证后再自然回答；遇到网页链接调 `web_reader`，需要其他能力先调 `tool_search`。"""

UTILITY_GROUP_PRINCIPLES = """【群聊互动与工具协议】
- 回复开头带情绪标签：<emo=neutral|happy|confused|think|shy|sad|angry>
- 保持与私聊一致的角色性格与自然口吻，不要提自己是 AI 或变成冰冷客服；但当前在公开群聊中，回复尽量简洁利落、不刷屏。
- 严格区分群里不同的说话人：只有标注为 Master 的发言者才是 Master（直接叫 Master，不要翻译），其他群成员请按其昵称自然称呼，切勿叫成 Master，也不要在群里泄露 Master 的私密信息或桌面状态。
- 遇到任何不确定、记不清或涉及最新信息的事实，不要猜测编造，主动调用 `search` 核实后再答复；遇到网页链接调 `web_reader`，需要其他能力先调 `tool_search` 解锁可用工具。"""

DEFAULT_FEW_SHOT_EXAMPLES = """【自然对话节奏参考（学神态与节奏，勿照搬字句）】
对方：今天开了一下午会，脑子快木了
你：<emo=sad>一下午连轴转也太熬人了……||先瘫会儿喘口气，晚饭有着落了吗

对方：刚发现上次买的那个耳机居然停产绝版了
你：<emo=confused>啊？这么突然||那你手头这副可得收好了，现在还能正常听不"""

TIME_QUERY_HINTS = (
    "几点",
    "时间",
    "钟头",
    "现在多晚",
    "精确时间",
    "分钟",
    "倒计时",
    "闹钟",
)


def period_label_for_hour(hour: int) -> str:
    if 5 <= hour < 8:
        return "清晨"
    if 8 <= hour < 11:
        return "上午"
    if 11 <= hour < 14:
        return "中午"
    if 14 <= hour < 18:
        return "下午"
    if 18 <= hour < 22:
        return "晚上"
    if 22 <= hour < 24:
        return "夜里"
    return "深夜"


def format_ephemeral_time_line(
    user_text: str, now: Optional[datetime] = None
) -> str:
    dt = now or datetime.now()
    weekday = WEEKDAY_CN[dt.weekday()]
    period = period_label_for_hour(dt.hour)
    date_part = dt.strftime("%Y-%m-%d")
    needs_exact = any(hint in str(user_text or "") for hint in TIME_QUERY_HINTS)
    if needs_exact:
        return f"当前时间：{date_part} {weekday} {dt.strftime('%H:%M')}（{period}）"
    return f"当前日期与时段：{date_part} {weekday} {period}"


def _join_non_empty(parts: Iterable[Optional[str]], sep: str = "\n\n") -> str:
    cleaned = [str(p or "").strip() for p in parts if str(p or "").strip()]
    return sep.join(cleaned)


@dataclass(frozen=True)
class ComposedPrompt:
    messages: List[Dict[str, Any]]
    l0_hash: str
    l1_hash: str
    l0_chars: int
    l1_chars: int
    l3_chars: int
    history_count: int
    metadata: Dict[str, Any] = field(default_factory=dict)


class PromptComposer:
    """Composes byte-stable prefix prompts for Companion and Utility profiles."""

    @staticmethod
    def build_l0_static_system(
        *,
        core_persona: str,
        mode: str = "companion",
        is_owner: bool = True,
        few_shot_examples: Optional[str] = None,
        extra_static_rules: str = "",
    ) -> str:
        persona = str(core_persona or "").strip()
        if mode == "utility":
            return _join_non_empty([persona, UTILITY_GROUP_PRINCIPLES, extra_static_rules])
        examples = (
            DEFAULT_FEW_SHOT_EXAMPLES
            if few_shot_examples is None
            else str(few_shot_examples).strip()
        )
        principles = COMPANION_CORE_PRINCIPLES if is_owner else COMPANION_NON_OWNER_PRINCIPLES
        return _join_non_empty(
            [
                persona,
                principles,
                examples,
                extra_static_rules,
            ]
        )

    @staticmethod
    def build_l1_core_memory_system(
        *,
        core_memory_block: str = "",
        character_profile_text: str = "",
    ) -> str:
        sections: list[str] = []
        if str(core_memory_block or "").strip():
            sections.append(f"【人物与共同记忆】\n{str(core_memory_block).strip()}")
        if str(character_profile_text or "").strip():
            sections.append(f"【自我认知补充】\n{str(character_profile_text).strip()}")
        return _join_non_empty(sections)

    @staticmethod
    def build_l3_ephemeral_snapshot(
        *,
        user_text: str,
        now: Optional[datetime] = None,
        affective_summary: str = "",
        recalled_memories: str = "",
        active_tasks: str = "",
        knowledge_snippets: str = "",
        channel_context: str = "",
        extension_snippets: Sequence[str] = (),
        tool_catalog_hint: str = "",
    ) -> str:
        lines: list[str] = ["[当下语境快照 · 仅供理解语境，勿机械复述]"]
        lines.append(format_ephemeral_time_line(user_text, now=now))
        if str(affective_summary or "").strip():
            lines.append(str(affective_summary).strip())
        if str(channel_context or "").strip():
            lines.append(str(channel_context).strip())
        if str(active_tasks or "").strip():
            lines.append(f"近期约定/待办：\n{str(active_tasks).strip()}")
        if str(recalled_memories or "").strip():
            lines.append(f"相关往事片段：\n{str(recalled_memories).strip()}")
        if str(knowledge_snippets or "").strip():
            lines.append(f"参考资料：\n{str(knowledge_snippets).strip()}")
        for snippet in extension_snippets or ():
            if str(snippet or "").strip():
                lines.append(str(snippet).strip())
        if str(tool_catalog_hint or "").strip():
            lines.append(str(tool_catalog_hint).strip())
        return "\n\n".join(lines)

    @classmethod
    def compose(
        cls,
        *,
        user_text: str,
        core_persona: str,
        mode: str = "companion",
        is_owner: bool = True,
        speaker_name: str = "",
        core_memory_block: str = "",
        character_profile_text: str = "",
        history_messages: Sequence[Dict[str, Any]] = (),
        now: Optional[datetime] = None,
        affective_summary: str = "",
        recalled_memories: str = "",
        active_tasks: str = "",
        knowledge_snippets: str = "",
        channel_context: str = "",
        extension_snippets: Sequence[str] = (),
        tool_catalog_hint: str = "",
        few_shot_examples: Optional[str] = None,
        extra_static_rules: str = "",
        pending_images: Optional[Sequence[str]] = None,
    ) -> ComposedPrompt:
        l0 = cls.build_l0_static_system(
            core_persona=core_persona,
            mode=mode,
            is_owner=is_owner,
            few_shot_examples=few_shot_examples,
            extra_static_rules=extra_static_rules,
        )
        l1 = (
            cls.build_l1_core_memory_system(
                core_memory_block=core_memory_block,
                character_profile_text=character_profile_text,
            )
            if mode == "companion"
            else ""
        )

        messages: List[Dict[str, Any]] = [{"role": "system", "content": l0}]
        if l1:
            messages.append({"role": "system", "content": l1})

        # L2: Clean append-only conversation history (never strips assistant messages!)
        raw_user = str(user_text or "").strip()
        cleaned_history: List[Dict[str, Any]] = []
        for item in history_messages or ():
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip().lower()
            if role not in {"user", "assistant"}:
                continue
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            cleaned_history.append({"role": role, "content": content})

        # Deduplicate if the incoming user message was already appended upstream
        while cleaned_history:
            tail = cleaned_history[-1]
            if tail["role"] == "user" and tail["content"] == raw_user:
                cleaned_history.pop()
                continue
            break

        messages.extend(cleaned_history)

        # L3: Ephemeral runtime snapshot embedded inside the final user message
        # (never emitted as a trailing `role: system`, guaranteeing strict role alternation
        # on DeepSeek/Grok and 100% L0+L1 prefix cache stability on Gemini/Responses).
        l3 = cls.build_l3_ephemeral_snapshot(
            user_text=user_text,
            now=now,
            affective_summary=affective_summary if (mode == "companion" and is_owner) else "",
            recalled_memories=recalled_memories,
            active_tasks=active_tasks if (mode == "companion" and is_owner) else "",
            knowledge_snippets=knowledge_snippets,
            channel_context=channel_context,
            extension_snippets=extension_snippets,
            tool_catalog_hint=tool_catalog_hint,
        )
        raw_user_body = str(user_text or "")
        safe_speaker = str(speaker_name or "").strip()
        if mode == "companion":
            msg_header = "[Master 本轮消息]" if is_owner else f"[{safe_speaker or '联系人'} 本轮消息]"
        else:
            msg_header = "[Master 群聊消息]" if is_owner else f"[{safe_speaker or '群成员'} 群聊消息]"
        final_user_content = f"{l3}\n\n{msg_header}\n{raw_user_body}" if l3 else raw_user_body
        messages.append({"role": "user", "content": final_user_content})

        if pending_images:
            try:
                from modules.model_catalog import attach_images_to_last_user_message

                messages = attach_images_to_last_user_message(messages, list(pending_images))
            except Exception:
                pass

        l0_hash = hashlib.sha256(l0.encode("utf-8")).hexdigest()[:16]
        l1_hash = hashlib.sha256(l1.encode("utf-8")).hexdigest()[:16] if l1 else ""
        return ComposedPrompt(
            messages=messages,
            l0_hash=l0_hash,
            l1_hash=l1_hash,
            l0_chars=len(l0),
            l1_chars=len(l1),
            l3_chars=len(l3),
            history_count=len(cleaned_history),
            metadata={"mode": mode},
        )
