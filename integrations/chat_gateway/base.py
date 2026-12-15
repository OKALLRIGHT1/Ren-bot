from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from .components import component, components_to_dicts
from .tracking import MessageDeduplicator, OutboundTracker, is_send_success


@dataclass(slots=True)
class ChatMessageEvent:
    source: str
    channel: str
    user_id: str
    session_id: str
    text: str
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ChatNoticeEvent:
    source: str
    channel: str
    event_type: str
    user_id: str
    session_id: str
    metadata: Dict[str, Any] = field(default_factory=dict)


class BaseChatAdapter:
    name = "base"

    def normalize_event(self, payload: Dict[str, Any]) -> Optional[ChatMessageEvent]:
        raise NotImplementedError

    def normalize_notice(self, payload: Dict[str, Any]) -> Optional[ChatNoticeEvent]:
        return None

    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> Any:
        raise NotImplementedError

    async def send_voice(self, session_id: str, voice_path: str, **kwargs: Any) -> Any:
        raise NotImplementedError

    async def send_image(self, session_id: str, image_path: str, **kwargs: Any) -> Any:
        raise NotImplementedError

    async def send_file(self, session_id: str, file_path: str, **kwargs: Any) -> Any:
        raise NotImplementedError

    async def send_share(self, session_id: str, url: str, **kwargs: Any) -> Any:
        raise NotImplementedError

    async def fetch_recent_history(self, session_id: str, **kwargs: Any) -> Any:
        raise NotImplementedError


class ChatGateway:
    def __init__(self):
        self.adapters: Dict[str, BaseChatAdapter] = {}
        self._message_handlers: List[Callable[[ChatMessageEvent], Awaitable[None]]] = []
        self._notice_handlers: List[Callable[[ChatNoticeEvent], Awaitable[None]]] = []
        self.deduplicator = MessageDeduplicator()
        self.notice_deduplicator = MessageDeduplicator(ttl_sec=10.0, max_items=1024)
        self.outbound_tracker = OutboundTracker()

    def register_adapter(self, adapter: BaseChatAdapter) -> None:
        self.adapters[adapter.name] = adapter

    def on_message(self, handler: Callable[[ChatMessageEvent], Awaitable[None]]) -> None:
        self._message_handlers.append(handler)

    def on_notice(self, handler: Callable[[ChatNoticeEvent], Awaitable[None]]) -> None:
        self._notice_handlers.append(handler)

    async def dispatch_incoming(self, adapter_name: str, payload: Dict[str, Any]) -> Optional[ChatMessageEvent]:
        adapter = self.adapters.get(adapter_name)
        if not adapter:
            raise KeyError(f"Unknown adapter: {adapter_name}")
        event = adapter.normalize_event(payload)
        if not event:
            notice = adapter.normalize_notice(payload)
            if not notice:
                return None
            if self.notice_deduplicator.is_duplicate(
                self._notice_dedupe_key(adapter_name, notice, payload)
            ):
                return None
            for handler in self._notice_handlers:
                await handler(notice)
            return None
        if self.deduplicator.is_duplicate(self._dedupe_key(adapter_name, event)):
            return None
        for handler in self._message_handlers:
            await handler(event)
        return event

    def _notice_dedupe_key(
        self, adapter_name: str, notice: ChatNoticeEvent, payload: Dict[str, Any]
    ) -> str:
        meta = notice.metadata if isinstance(notice.metadata, dict) else {}
        message_id = str(meta.get("message_id") or "").strip()
        if message_id:
            return f"{adapter_name}:notice:{notice.event_type}:{notice.session_id}:msg:{message_id}"
        ts = str((payload or {}).get("time") or "").strip()
        is_typing = str(meta.get("is_typing") if "is_typing" in meta else "")
        return f"{adapter_name}:notice:{notice.event_type}:{notice.session_id}:{notice.user_id}:{ts}:{is_typing}"

    def _dedupe_key(self, adapter_name: str, event: ChatMessageEvent) -> str:
        meta = event.metadata if isinstance(event.metadata, dict) else {}
        message_id = str(meta.get("message_id") or "").strip()
        if message_id:
            return f"{adapter_name}:{event.session_id}:message_id:{message_id}"
        text_key = " ".join(str(event.text or "").split())[:240]
        return f"{adapter_name}:{event.session_id}:{event.user_id}:text:{text_key}"

    async def _track_send(
        self,
        *,
        adapter_name: str,
        session_id: str,
        kind: str,
        payload_preview: str,
        send_call: Callable[[], Awaitable[Any]],
        components: Optional[List[Dict[str, Any]]] = None,
    ) -> Any:
        record = self.outbound_tracker.begin(
            adapter=adapter_name,
            session_id=session_id,
            kind=kind,
            payload_preview=payload_preview,
            components=components,
        )
        try:
            result = await send_call()
        except Exception as exc:
            self.outbound_tracker.finish(record.id, ok=False, error=str(exc))
            raise
        if isinstance(result, dict):
            result.setdefault("outbound_id", record.id)
        self.outbound_tracker.finish(
            record.id,
            ok=is_send_success(result),
            result=result if isinstance(result, dict) else {"raw": result},
        )
        return result

    async def send_text(self, adapter_name: str, session_id: str, text: str, **kwargs: Any) -> Any:
        adapter = self.adapters.get(adapter_name)
        if not adapter:
            raise KeyError(f"Unknown adapter: {adapter_name}")
        return await self._track_send(
            adapter_name=adapter_name,
            session_id=session_id,
            kind="text",
            payload_preview=text,
            components=components_to_dicts([component("text", str(text or ""), {})]),
            send_call=lambda: adapter.send_text(session_id, text, **kwargs),
        )

    async def send_voice(self, adapter_name: str, session_id: str, voice_path: str, **kwargs: Any) -> Any:
        adapter = self.adapters.get(adapter_name)
        if not adapter:
            raise KeyError(f"Unknown adapter: {adapter_name}")
        return await self._track_send(
            adapter_name=adapter_name,
            session_id=session_id,
            kind="voice",
            payload_preview=voice_path,
            components=components_to_dicts(
                [component("voice", "[语音]", {"path": str(voice_path or "")})]
            ),
            send_call=lambda: adapter.send_voice(session_id, voice_path, **kwargs),
        )

    async def send_image(self, adapter_name: str, session_id: str, image_path: str, **kwargs: Any) -> Any:
        adapter = self.adapters.get(adapter_name)
        if not adapter:
            raise KeyError(f"Unknown adapter: {adapter_name}")
        return await self._track_send(
            adapter_name=adapter_name,
            session_id=session_id,
            kind="image",
            payload_preview=image_path,
            components=components_to_dicts(
                [component("image", "[图片]", {"path": str(image_path or "")})]
            ),
            send_call=lambda: adapter.send_image(session_id, image_path, **kwargs),
        )

    async def send_file(self, adapter_name: str, session_id: str, file_path: str, **kwargs: Any) -> Any:
        adapter = self.adapters.get(adapter_name)
        if not adapter:
            raise KeyError(f"Unknown adapter: {adapter_name}")
        return await self._track_send(
            adapter_name=adapter_name,
            session_id=session_id,
            kind="file",
            payload_preview=file_path,
            components=components_to_dicts(
                [component("file", "[文件]", {"path": str(file_path or "")})]
            ),
            send_call=lambda: adapter.send_file(session_id, file_path, **kwargs),
        )

    async def send_forward(self, adapter_name: str, session_id: str, messages: list, **kwargs: Any) -> Any:
        adapter = self.adapters.get(adapter_name)
        if not adapter:
            raise KeyError(f"Unknown adapter: {adapter_name}")
        sender = getattr(adapter, "send_forward", None)
        if not callable(sender):
            return {"ok": False, "reason": "forward_unavailable", "session_id": session_id}
        return await self._track_send(
            adapter_name=adapter_name,
            session_id=session_id,
            kind="forward",
            payload_preview=f"{len(messages or [])} nodes",
            components=components_to_dicts(
                [component("forward", "[聊天记录]", {"count": len(messages or [])})]
            ),
            send_call=lambda: sender(session_id, messages, **kwargs),
        )

    async def send_share(self, adapter_name: str, session_id: str, url: str, **kwargs: Any) -> Any:
        adapter = self.adapters.get(adapter_name)
        if not adapter:
            raise KeyError(f"Unknown adapter: {adapter_name}")
        return await self._track_send(
            adapter_name=adapter_name,
            session_id=session_id,
            kind="share",
            payload_preview=url,
            components=components_to_dicts(
                [component("share", str(url or ""), {"url": str(url or "")})]
            ),
            send_call=lambda: adapter.send_share(session_id, url, **kwargs),
        )

    async def fetch_recent_history(self, adapter_name: str, session_id: str, **kwargs: Any) -> Any:
        adapter = self.adapters.get(adapter_name)
        if not adapter:
            raise KeyError(f"Unknown adapter: {adapter_name}")
        return await adapter.fetch_recent_history(session_id, **kwargs)

    async def fetch_message_by_id(
        self, adapter_name: str, session_id: str, message_id: str, **kwargs: Any
    ) -> Any:
        adapter = self.adapters.get(adapter_name)
        if not adapter:
            raise KeyError(f"Unknown adapter: {adapter_name}")
        fetcher = getattr(adapter, "fetch_message_by_id", None)
        if not callable(fetcher):
            return {
                "ok": False,
                "reason": "fetch_message_by_id_unsupported",
                "adapter": adapter_name,
                "session_id": session_id,
                "message_id": message_id,
            }
        return await fetcher(session_id, message_id, **kwargs)

    async def fetch_forward_message(
        self, adapter_name: str, session_id: str, forward_id: str, **kwargs: Any
    ) -> Any:
        adapter = self.adapters.get(adapter_name)
        if not adapter:
            raise KeyError(f"Unknown adapter: {adapter_name}")
        fetcher = getattr(adapter, "fetch_forward_message", None)
        if not callable(fetcher):
            return {
                "ok": False,
                "reason": "fetch_forward_message_unsupported",
                "adapter": adapter_name,
                "session_id": session_id,
                "forward_id": forward_id,
            }
        return await fetcher(session_id, forward_id, **kwargs)

    async def _call_adapter_method(
        self, adapter_name: str, method_name: str, *args: Any, **kwargs: Any
    ) -> Any:
        adapter = self.adapters.get(adapter_name)
        if not adapter:
            return {"ok": False, "reason": f"unknown_adapter:{adapter_name}"}
        fn = getattr(adapter, method_name, None)
        if not callable(fn):
            return {
                "ok": False,
                "reason": f"{method_name}_unsupported",
                "adapter": adapter_name,
            }
        return await fn(*args, **kwargs)

    async def set_input_status(
        self,
        adapter_name: str,
        session_id: str,
        event_type: int = 1,
        **kwargs: Any,
    ) -> Any:
        return await self._call_adapter_method(
            adapter_name,
            "set_input_status",
            session_id,
            event_type=event_type,
            **kwargs,
        )

    async def mark_private_read(
        self,
        adapter_name: str,
        session_id: str,
        message_id: str = "",
        **kwargs: Any,
    ) -> Any:
        return await self._call_adapter_method(
            adapter_name,
            "mark_private_read",
            session_id,
            message_id=message_id,
            **kwargs,
        )

    async def set_online_status(
        self,
        adapter_name: str = "napcat_qq",
        *,
        status: int = 10,
        ext_status: int = 0,
        battery_status: int = 0,
        **kwargs: Any,
    ) -> Any:
        return await self._call_adapter_method(
            adapter_name,
            "set_online_status",
            status=status,
            ext_status=ext_status,
            battery_status=battery_status,
            **kwargs,
        )
