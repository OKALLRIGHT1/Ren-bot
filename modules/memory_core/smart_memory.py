"""Smart Memory 2.0: Core Memory Block, Agentic Recall/Note Tools, and Sleep-Time Consolidation."""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from core.extension_bus import ExtensionBus, ToolExecutionOutput, ToolSpec
from modules.paths import data_path
from services.security.actor import resolve_actor_context


@dataclass
class OpenLoopItem:
    id: str
    topic: str
    context: str = ""
    check_after_ts: float = 0.0
    created_at: str = ""
    emotion_tone: str = "gentle"
    resolved: bool = False
    notified_count: int = 0

    def is_due(self, now_ts: Optional[float] = None) -> bool:
        if self.resolved or self.notified_count >= 1:
            return False
        now_val = time.time() if now_ts is None else float(now_ts)
        return now_val >= float(self.check_after_ts or 0.0)


@dataclass
class CoreMemoryBlock:
    person_id: str = "owner"
    character_id: str = "default"
    identity_and_preferences: str = ""
    recent_life_arc: str = ""
    shared_bond: str = ""
    open_loops: List[OpenLoopItem] = field(default_factory=list)
    updated_at: str = ""

    def render_for_prompt(self, *, max_chars: int = 750) -> str:
        is_owner = str(self.person_id or "owner").strip() == "owner"
        subject_label = "Master" if is_owner else "联系人"
        sections: list[str] = []
        if self.identity_and_preferences.strip():
            sections.append(f"【{subject_label} 画像与习惯】\n{self.identity_and_preferences.strip()}")
        if self.recent_life_arc.strip():
            sections.append(f"【近期生活脉络】\n{self.recent_life_arc.strip()}")
        if self.shared_bond.strip():
            sections.append(f"【相处默契与梗】\n{self.shared_bond.strip()}")
        if is_owner:
            active_loops = [item for item in self.open_loops if not item.resolved and not item.notified_count]
            if active_loops:
                loop_lines = [f"- {item.topic}" for item in active_loops[:4] if item.topic.strip()]
                if loop_lines:
                    sections.append("【心里记挂的事】\n" + "\n".join(loop_lines))
        rendered = "\n\n".join(sections).strip()
        if len(rendered) > max_chars:
            return rendered[: max_chars - 1].rstrip() + "…"
        return rendered


def _extract_json_dict(raw: str) -> Dict[str, Any]:
    text = str(raw or "").strip()
    if not text:
        return {}
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.I)
    if fence:
        text = fence.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


class SmartMemoryManager:
    """Manages L1 Core Memory Blocks, Agentic Memory Tools, Open Loops, and Sleep-Time consolidation."""

    def __init__(
        self,
        *,
        memory_core_getter: Callable[[], Any],
        storage_path: Optional[Path] = None,
        llm_async_fn: Optional[Callable[..., Any]] = None,
        idle_threshold_sec: float = 900.0,
        min_dirty_turns_for_sleep: int = 3,
        logger: Any = None,
    ) -> None:
        self._memory_core_getter = memory_core_getter
        self.storage_path = Path(storage_path or data_path("core_memory_blocks.json"))
        self.llm_async_fn = llm_async_fn
        self.idle_threshold_sec = float(idle_threshold_sec)
        self.min_dirty_turns_for_sleep = int(min_dirty_turns_for_sleep)
        self.logger = logger

        self._lock = threading.RLock()
        self._blocks: Dict[str, CoreMemoryBlock] = {}
        self._dirty_turns: Dict[str, List[Dict[str, str]]] = {}
        self._last_interaction_ts: float = time.time()
        self._last_consolidation_ts: float = 0.0
        self._consolidating = False
        self._load()

    def _key(self, person_id: str, character_id: str = "") -> str:
        p = str(person_id or "owner").strip() or "owner"
        c = str(character_id or "default").strip() or "default"
        return f"{p}::{c}"

    def _memory_core(self) -> Any:
        try:
            return self._memory_core_getter()
        except Exception:
            return None

    def _load(self) -> None:
        with self._lock:
            if not self.storage_path.exists():
                return
            try:
                raw = json.loads(self.storage_path.read_text(encoding="utf-8"))
            except Exception:
                return
            if not isinstance(raw, dict):
                return
            queue = raw.pop("_sleep_queue", {})
            if isinstance(queue, dict):
                pending = queue.get("turns")
                if isinstance(pending, dict):
                    for key, rows in pending.items():
                        if "::" in key and isinstance(rows, list):
                            self._dirty_turns[key] = [
                                turn for turn in rows[-100:]
                                if isinstance(turn, dict) and {"ts", "user", "assistant", "emotion"} <= turn.keys()
                            ]
                self._last_interaction_ts = float(queue.get("last_interaction") or self._last_interaction_ts)
                self._last_consolidation_ts = float(queue.get("last_consolidation") or 0)
            for key, val in raw.items():
                if not isinstance(val, dict):
                    continue
                loops = []
                for item in val.get("open_loops") or []:
                    if isinstance(item, dict) and item.get("topic"):
                        loops.append(
                            OpenLoopItem(
                                id=str(item.get("id") or uuid.uuid4().hex[:8]),
                                topic=str(item.get("topic") or ""),
                                context=str(item.get("context") or ""),
                                check_after_ts=float(item.get("check_after_ts") or 0.0),
                                created_at=str(item.get("created_at") or ""),
                                emotion_tone=str(item.get("emotion_tone") or "gentle"),
                                resolved=bool(item.get("resolved", False)),
                                notified_count=int(item.get("notified_count") or 0),
                            )
                        )
                self._blocks[key] = CoreMemoryBlock(
                    person_id=str(val.get("person_id") or "owner"),
                    character_id=str(val.get("character_id") or "default"),
                    identity_and_preferences=str(val.get("identity_and_preferences") or ""),
                    recent_life_arc=str(val.get("recent_life_arc") or ""),
                    shared_bond=str(val.get("shared_bond") or ""),
                    open_loops=loops,
                    updated_at=str(val.get("updated_at") or ""),
                )

    def _save(self) -> None:
        with self._lock:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                k: {
                    "person_id": b.person_id,
                    "character_id": b.character_id,
                    "identity_and_preferences": b.identity_and_preferences,
                    "recent_life_arc": b.recent_life_arc,
                    "shared_bond": b.shared_bond,
                    "open_loops": [asdict(item) for item in b.open_loops[-20:]],
                    "updated_at": b.updated_at,
                }
                for k, b in self._blocks.items()
            }
            pending = {k: v for k, v in self._dirty_turns.items() if v}
            if pending:
                payload["_sleep_queue"] = {"turns": pending, "last_interaction": self._last_interaction_ts,
                                           "last_consolidation": self._last_consolidation_ts}
            tmp = self.storage_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.storage_path)

    def get_or_bootstrap_block(
        self, person_id: str = "owner", character_id: str = "default"
    ) -> CoreMemoryBlock:
        key = self._key(person_id, character_id)
        with self._lock:
            block = self._blocks.get(key)
            if block is not None and (
                block.identity_and_preferences
                or block.recent_life_arc
                or block.shared_bond
                or block.open_loops
            ):
                return block

        # Cold-start seed from existing MemoryCoreService profile so day-1 works seamlessly
        core = self._memory_core()
        seeded_profile = ""
        if core is not None and hasattr(core, "get_person_profile"):
            try:
                prof = core.get_person_profile(person_id, max_items=8)
                seeded_profile = str(getattr(prof, "text", "") or "").strip()
            except Exception:
                seeded_profile = ""

        with self._lock:
            block = self._blocks.get(key) or CoreMemoryBlock(
                person_id=person_id or "owner",
                character_id=character_id or "default",
            )
            if seeded_profile and not block.identity_and_preferences:
                block.identity_and_preferences = seeded_profile[:420]
                self._blocks[key] = block
                self._save()
            self._blocks[key] = block
            return block

    def render_core_memory_block(
        self, person_id: str = "owner", character_id: str = "default"
    ) -> str:
        block = self.get_or_bootstrap_block(person_id, character_id)
        return block.render_for_prompt()

    def record_turn_for_sleep(
        self,
        *,
        person_id: str,
        character_id: str,
        user_text: str,
        assistant_text: str,
        emotion: str = "neutral",
    ) -> None:
        key = self._key(person_id, character_id)
        with self._lock:
            self._last_interaction_ts = time.time()
            buf = self._dirty_turns.setdefault(key, [])
            buf.append(
                {
                    "ts": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "user": str(user_text or "")[:300],
                    "assistant": str(assistant_text or "")[:300],
                    "emotion": str(emotion or "neutral"),
                }
            )
            if len(buf) > 100:
                del buf[:-100]
            try:
                self._save()
            except OSError as exc:
                # Keep pending exchanges in memory for the next save attempt.
                if self.logger:
                    self.logger.warning("[SmartMemory] Cannot persist pending turns: %s", exc)

    # ------------------------------------------------------------------ Open Loops

    def add_open_loop(
        self,
        *,
        person_id: str = "owner",
        character_id: str = "default",
        topic: str,
        context: str = "",
        check_after_hours: float = 4.0,
        emotion_tone: str = "gentle",
    ) -> OpenLoopItem:
        clean_topic = str(topic or "").strip()[:120]
        delay_sec = max(600.0, float(check_after_hours or 4.0) * 3600.0)
        item = OpenLoopItem(
            id=uuid.uuid4().hex[:8],
            topic=clean_topic,
            context=str(context or "").strip()[:200],
            check_after_ts=time.time() + delay_sec,
            created_at=datetime.now().isoformat(timespec="seconds"),
            emotion_tone=str(emotion_tone or "gentle"),
        )
        with self._lock:
            block = self.get_or_bootstrap_block(person_id, character_id)
            new_norm = re.sub(r"[\s\W_]+", "", clean_topic.lower())
            new_bi = {new_norm[i : i + 2] for i in range(len(new_norm) - 1)} if len(new_norm) >= 2 else ({new_norm} if new_norm else set())
            recent_cutoff = datetime.now() - timedelta(days=7)

            def _is_similar_topic(other: str) -> bool:
                if other == clean_topic:
                    return True
                other_norm = re.sub(r"[\s\W_]+", "", str(other or "").lower())
                if not new_norm or not other_norm:
                    return False
                if new_norm == other_norm:
                    return True
                other_bi = {other_norm[i : i + 2] for i in range(len(other_norm) - 1)} if len(other_norm) >= 2 else {other_norm}
                overlap = len(new_bi & other_bi)
                return (2.0 * overlap) / float(len(new_bi) + len(other_bi)) >= 0.45

            # Deduplicate identical or paraphrased unresolved/recently-resolved topics
            for existing in block.open_loops:
                if not _is_similar_topic(existing.topic):
                    continue
                if not existing.resolved:
                    existing.check_after_ts = item.check_after_ts
                    self._save()
                    return existing
                try:
                    created_dt = datetime.fromisoformat(existing.created_at)
                except Exception:
                    created_dt = None
                if created_dt is not None and created_dt >= recent_cutoff:
                    return existing
            block.open_loops.append(item)
            self._save()
        return item

    def get_due_open_loops(
        self,
        *,
        person_id: str = "owner",
        character_id: str = "default",
        now_ts: Optional[float] = None,
    ) -> List[OpenLoopItem]:
        block = self.get_or_bootstrap_block(person_id, character_id)
        return [item for item in block.open_loops if item.is_due(now_ts)]

    def mark_open_loop_notified(
        self, loop_id: str, *, person_id: str = "owner", character_id: str = "default", resolve: bool = False
    ) -> None:
        with self._lock:
            block = self.get_or_bootstrap_block(person_id, character_id)
            for item in block.open_loops:
                if item.id == loop_id:
                    item.notified_count += 1
                    # One notification stops proactive repeats. Resolution needs separate evidence.
                    if resolve:
                        item.resolved = True
                    break
            self._save()

    # ------------------------------------------------------------------ Agentic Recall & Note

    async def recall(
        self,
        query: str,
        *,
        person_id: str = "owner",
        session_id: str = "",
        kind: str = "auto",
    ) -> str:
        core = self._memory_core()
        if core is None:
            return "记忆库暂未就绪。"
        q = str(query or "").strip()
        if not q:
            return "请提供要回忆的关键词。"

        if kind == "activity" or core.detect_intent(q) == "activity":
            if hasattr(core, "query_activity"):
                out = await asyncio.to_thread(core.query_activity, q)
                if out:
                    return str(out)

        if kind == "profile":
            prof = await asyncio.to_thread(core.get_person_profile, person_id)
            return str(getattr(prof, "text", "") or "暂无更多稳定画像。")

        # Hybrid recall with expanded query tokens
        ctx_res = await asyncio.to_thread(
            core.build_reply_context,
            q,
            session_id=session_id,
            person_id=person_id,
            include_profile=(kind == "auto"),
            use_llm=False,
        )
        parts: list[str] = []
        if getattr(ctx_res, "memory_text", ""):
            parts.append(str(ctx_res.memory_text).strip())
        if not parts and getattr(ctx_res, "profile_text", ""):
            parts.append(str(ctx_res.profile_text).strip())
        if not parts:
            return f"记忆库中没有查到与「{q}」直接匹配的旧记录（请诚实自然沟通，不要编造细节）。"
        return "\n\n".join(parts)

    async def note(
        self,
        content: str,
        *,
        person_id: str = "owner",
        character_id: str = "default",
        session_id: str = "",
        category: str = "fact",
        supersede_topic: str = "",
        followup_after_hours: float = 0.0,
        emotion_tag: str = "",
    ) -> str:
        clean = str(content or "").strip()
        if not clean:
            return "没有写入空记忆。"
        core = self._memory_core()
        kind_map = {
            "preference": "preference",
            "fact": "fact",
            "episode": "episode",
            "status": "fact",
            "promise": "episode",
        }
        mapped_kind = kind_map.get(str(category or "fact").lower(), "fact")

        # Bi-temporal invalidation: mark superseded temporary facts as expired
        superseded_count = 0
        if core is not None and supersede_topic.strip():
            superseded_count = await asyncio.to_thread(
                self._expire_matching_records,
                core,
                person_id=person_id,
                topic=supersede_topic.strip(),
            )

        rec_id = ""
        if core is not None and hasattr(core, "upsert_memory_record"):
            key_slug = (
                f"status.{supersede_topic.strip()[:24]}"
                if category == "status" and supersede_topic.strip()
                else f"agentic.{mapped_kind}.{abs(hash(clean)) % 100000}"
            )
            meta = {"source": "agentic_memory_note"}
            if emotion_tag:
                meta["emotion_tag"] = str(emotion_tag)
            rec_id = await asyncio.to_thread(
                core.upsert_memory_record,
                kind=mapped_kind,
                key=key_slug,
                subject_id=person_id,
                session_id=session_id,
                content=clean,
                confidence=0.9,
                importance=0.8,
                source_type="agent_note",
                source_id=rec_id or uuid.uuid4().hex[:10],
                metadata=meta,
            )

        loop_msg = ""
        if person_id == "owner" and followup_after_hours and float(followup_after_hours) > 0:
            loop_item = self.add_open_loop(
                person_id=person_id,
                character_id=character_id,
                topic=clean,
                check_after_hours=float(followup_after_hours),
                emotion_tone=emotion_tag or "gentle",
            )
            loop_msg = f"（已加入挂念清单 #{loop_item.id}，约 {followup_after_hours:g} 小时后可自然关心）"

        sup_msg = f"，并已将 {superseded_count} 条旧状态归档为历史" if superseded_count else ""
        return f"已记在心里：{clean}{sup_msg}{loop_msg}"

    @staticmethod
    def _expire_matching_records(core: Any, *, person_id: str, topic: str) -> int:
        from datetime import timezone

        expired = 0
        now_utc_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            rows = core.list_current_memory_records(subject_id=person_id, limit=100)
        except Exception:
            return 0
        for row in rows or ():
            if not isinstance(row, dict) or row.get("manual_lock"):
                continue
            text = f"{row.get('key') or ''} {row.get('content') or ''}"
            if topic.lower() in text.lower():
                rec_id = str(row.get("id") or "")
                if rec_id:
                    try:
                        core.update_memory_record(
                            rec_id,
                            status="superseded",
                            valid_until=now_utc_iso,
                        )
                        expired += 1
                    except Exception:
                        pass
        return expired

    # ------------------------------------------------------------------ Sleep-Time Compute

    def _ready_turns(self, turns, now):
        return bool(turns) and (len(turns) >= self.min_dirty_turns_for_sleep or
                                now - self._last_interaction_ts >= max(3600, self.idle_threshold_sec))

    def should_run_sleep_consolidation(self, now_ts: Optional[float] = None) -> bool:
        if self._consolidating:
            return False
        now_val = time.time() if now_ts is None else float(now_ts)
        with self._lock:
            has_enough_dirty = any(
                self._ready_turns(turns, now_val)
                for turns in self._dirty_turns.values()
            )
            if not has_enough_dirty:
                return False
            if now_val - self._last_interaction_ts < self.idle_threshold_sec:
                return False
            if now_val - self._last_consolidation_ts < 600.0:
                return False
            return True

    async def run_sleep_consolidation(
        self, *, force: bool = False
    ) -> Dict[str, Any]:
        """Background idle memory consolidation ('dreaming'): 0ms impact on chat latency."""
        if self._consolidating:
            return {"ok": False, "reason": "already_running"}
        if not force and not self.should_run_sleep_consolidation():
            return {"ok": False, "reason": "not_due"}

        llm_fn = self.llm_async_fn
        if llm_fn is None:
            from modules.llm import achat_with_ai

            llm_fn = achat_with_ai

        self._consolidating = True
        updated_keys: list[str] = []
        try:
            with self._lock:
                pending_keys = [
                    k
                    for k, turns in self._dirty_turns.items()
                    if force or self._ready_turns(turns, time.time())
                ]

            for key in pending_keys:
                with self._lock:
                    turns = self._dirty_turns[key][:20]
                    if not turns:
                        continue
                    person_id, character_id = key.split("::", 1)
                    block = self.get_or_bootstrap_block(person_id, character_id)

                is_owner_block = person_id == "owner"
                speaker_tag = "Master" if is_owner_block else f"联系人({person_id})"
                subject_desc = (
                    "Master（称呼保持 Master，不要翻译成中文）"
                    if is_owner_block
                    else "这位 QQ 联系人（非 Master，切勿称呼为 Master）"
                )
                dialogue_lines = [
                    f"[{t['ts']}] {speaker_tag}: {t['user']}\n你({t['emotion']}): {t['assistant']}"
                    for t in turns
                ]
                active_loops = (
                    [
                        {"id": lp.id, "topic": lp.topic}
                        for lp in block.open_loops
                        if not lp.resolved
                    ]
                    if is_owner_block
                    else []
                )
                prompt = (
                    "你正在后台空闲期整理角色的核心记忆（Sleep-Time Consolidation）。\n"
                    f"整理对象：{subject_desc}。\n"
                    "请结合旧的核心记忆与最近对话，输出精炼更新后的 JSON 对象（不要输出多余解释）：\n"
                    "{\n"
                    f'  "identity_and_preferences": "{speaker_tag} 的稳定称呼、性格偏好、喜好与雷点（不超过220字）",\n'
                    f'  "recent_life_arc": "{speaker_tag} 近期正在经历的状态/项目/生活脉络（自动剔除已过期的旧状态，不超过220字）",\n'
                    f'  "shared_bond": "你与 {speaker_tag} 的相处氛围、默契或共同话题（不超过150字）",\n'
                    '  "superseded_topics": ["已被新近况取代的旧状态关键词，没有则空数组"],\n'
                    '  "resolved_loop_ids": ["用户已明确完成或取消的挂念ID，仅询问过不算完成"],\n'
                    '  "new_open_loops": [{"topic":"值得过几小时或明天顺口关心的一件事","after_hours":12,"tone":"gentle"}]\n'
                    "}\n\n"
                    f"【现有核心记忆】\n"
                    f"- 画像：{block.identity_and_preferences or '无'}\n"
                    f"- 近期：{block.recent_life_arc or '无'}\n"
                    f"- 默契：{block.shared_bond or '无'}\n"
                    f"- 待关心列表：{json.dumps(active_loops, ensure_ascii=False)}\n\n"
                    f"【最近新增对话】\n" + "\n\n".join(dialogue_lines)
                )
                raw = await llm_fn(
                    [{"role": "user", "content": prompt}],
                    task_type="summary",
                    caller="sleep_time_consolidate",
                    timeout_sec=35.0,
                )
                parsed = _extract_json_dict(raw)
                if not parsed or not any(isinstance(parsed.get(k), kind) for k, kind in (
                    ("identity_and_preferences", str), ("recent_life_arc", str), ("shared_bond", str),
                    ("new_open_loops", list), ("resolved_loop_ids", list), ("superseded_topics", list),
                )):
                    with self._lock:
                        self._last_consolidation_ts = time.time()
                    continue

                core = self._memory_core()
                for sup_topic in parsed.get("superseded_topics") or ():
                    if core is not None and str(sup_topic or "").strip():
                        await asyncio.to_thread(
                            self._expire_matching_records,
                            core,
                            person_id=person_id,
                            topic=str(sup_topic).strip(),
                        )

                with self._lock:
                    if isinstance(parsed.get("identity_and_preferences"), str) and parsed["identity_and_preferences"].strip():
                        block.identity_and_preferences = parsed["identity_and_preferences"].strip()[:260]
                    if isinstance(parsed.get("recent_life_arc"), str):
                        block.recent_life_arc = parsed["recent_life_arc"].strip()[:260]
                    if isinstance(parsed.get("shared_bond"), str) and parsed["shared_bond"].strip():
                        block.shared_bond = parsed["shared_bond"].strip()[:180]

                    if is_owner_block:
                        resolved_ids = {str(i) for i in (parsed.get("resolved_loop_ids") or ()) if i}
                        for lp in block.open_loops:
                            if lp.id in resolved_ids:
                                lp.resolved = True

                        for new_lp in (parsed.get("new_open_loops") or ())[:3]:
                            if not isinstance(new_lp, dict) or not str(new_lp.get("topic") or "").strip():
                                continue
                            hours = float(new_lp.get("after_hours") or 12.0)
                            self.add_open_loop(
                                person_id=person_id,
                                character_id=character_id,
                                topic=str(new_lp["topic"]).strip(),
                                check_after_hours=hours,
                                emotion_tone=str(new_lp.get("tone") or "gentle"),
                            )

                    block.updated_at = datetime.now().isoformat(timespec="seconds")
                    # New turns can arrive while the summarizer is awaiting the model.
                    processed = {id(turn) for turn in turns}
                    self._dirty_turns[key] = [
                        turn for turn in self._dirty_turns[key] if id(turn) not in processed
                    ]
                    self._last_consolidation_ts = time.time()
                    self._save()
                    updated_keys.append(key)

            return {"ok": True, "updated": updated_keys}
        except Exception as exc:
            with self._lock:
                self._last_consolidation_ts = time.time()
            if self.logger:
                self.logger.warning(f"[SmartMemory] Sleep-time consolidation failed: {exc}")
            return {"ok": False, "error": str(exc)}
        finally:
            self._consolidating = False

    # ------------------------------------------------------------------ ExtensionBus Registration

    def register_tools_on_bus(self, bus: ExtensionBus) -> None:
        def _resolve_safe_person_id(ctx: Dict[str, Any]) -> str:
            explicit = str((ctx or {}).get("memory_person_id") or "").strip()
            if explicit:
                return explicit
            actor = resolve_actor_context(ctx)
            if actor.is_owner:
                return "owner"
            return f"qq:{actor.user_id}" if actor.user_id else "qq:unknown"

        async def _recall_handler(
            arguments: Dict[str, Any], ctx: Dict[str, Any]
        ) -> ToolExecutionOutput:
            query = str((arguments or {}).get("query") or "").strip()
            kind = str((arguments or {}).get("kind") or "auto").strip().lower()
            person_id = _resolve_safe_person_id(ctx)
            session_id = str((ctx or {}).get("memory_session_id") or "")
            text = await self.recall(
                query, person_id=person_id, session_id=session_id, kind=kind
            )
            return ToolExecutionOutput(
                call_id="",
                name="memory_recall",
                content=text,
                triggered=True,
            )

        async def _note_handler(
            arguments: Dict[str, Any], ctx: Dict[str, Any]
        ) -> ToolExecutionOutput:
            content = str((arguments or {}).get("content") or "").strip()
            category = str((arguments or {}).get("category") or "fact").strip()
            supersede = str((arguments or {}).get("supersede_topic") or "").strip()
            try:
                followup_h = float((arguments or {}).get("followup_after_hours") or 0.0)
            except Exception:
                followup_h = 0.0
            emotion_tag = str((arguments or {}).get("emotion_tag") or "").strip()
            person_id = _resolve_safe_person_id(ctx)
            char_id = str((ctx or {}).get("character_id") or "default")
            session_id = str((ctx or {}).get("memory_session_id") or "")
            res = await self.note(
                content,
                person_id=person_id,
                character_id=char_id,
                session_id=session_id,
                category=category,
                supersede_topic=supersede,
                followup_after_hours=followup_h,
                emotion_tag=emotion_tag,
            )
            return ToolExecutionOutput(
                call_id="",
                name="memory_note",
                content=res,
                triggered=True,
            )

        bus.register_builtin_tool(
            ToolSpec(
                name="memory_recall",
                description="自主翻阅与 Master 的长期记忆、过往经历、习惯或本地学习/活动时长。当聊到以前提过的事、Master 问“还记得吗”或隐晦提及旧近况时调用。",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "要回忆的事件、人物、偏好或活动关键词（可用更具体的词多次检索）",
                        },
                        "kind": {
                            "type": "string",
                            "enum": ["auto", "episode", "profile", "activity"],
                            "description": "检索侧重：auto=综合回忆，profile=稳定画像，activity=屏幕/学习/会议时长",
                        },
                    },
                    "required": ["query"],
                },
                handler=_recall_handler,
                exposure="core",
                risk="read",
                concurrency_safe=True,
                source="builtin",
                allowed_channels={"desktop", "qq_private"},
            )
        )

        bus.register_builtin_tool(
            ToolSpec(
                name="memory_note",
                description="顺手把 Master 刚透露的重要偏好、近况变化、或接下来的重要日程/约定记在心里（可同时归档过期旧状态，或预约稍后主动关心）。",
                parameters={
                    "type": "object",
                    "properties": {
                        "content": {
                            "type": "string",
                            "description": "简明准确的事实、近况或约定描述",
                        },
                        "category": {
                            "type": "string",
                            "enum": ["preference", "fact", "status", "promise", "episode"],
                        },
                        "supersede_topic": {
                            "type": "string",
                            "description": "可选：如果这条新近况取代了旧状态（例如感冒好了取代感冒），填写旧状态关键词",
                        },
                        "followup_after_hours": {
                            "type": "number",
                            "description": "可选：如果值得几小时后主动关心（如对方下午面试、说晚点去医院），填预计间隔小时数；不需要则填 0",
                        },
                        "emotion_tag": {
                            "type": "string",
                            "description": "可选：当时的情绪氛围，如 gentle / happy / worried",
                        },
                    },
                    "required": ["content"],
                },
                handler=_note_handler,
                exposure="core",
                risk="read",
                concurrency_safe=True,
                source="builtin",
                allowed_channels={"desktop", "qq_private"},
            )
        )
