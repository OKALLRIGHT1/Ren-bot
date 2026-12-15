"""The desktop conversation boundary. No Qt, event loop or memory imports."""

from __future__ import annotations

import inspect
from typing import Callable, Protocol


LineHandler = Callable[[str, str], bool]
StatusHandler = Callable[[str], None]


class DesktopOutput(Protocol):
    """Notifications from the brain to an in-process or connected desktop."""

    @property
    def connected(self) -> bool: ...
    def publish_line(self, role: str, text: str) -> bool: ...
    def publish_status(self, text: str) -> None: ...


class DesktopChat(Protocol):
    """Commands from the panel. Notifications can arrive from a worker thread."""

    @property
    def connected(self) -> bool: ...

    def send(self, text: str, context: dict | None = None) -> bool:
        """True means submission was accepted, not that a reply is ready."""
        ...

    def cancel(self) -> None: ...
    def new_topic(self) -> bool: ...
    def panel_ready(self) -> None: ...
    def subscribe(self, on_line: LineHandler, on_status: StatusHandler) -> Callable[[], None]:
        """Bind the active panel. Return an idempotent disconnect function."""
        ...


class LocalDesktopChat:
    """One desktop panel per application. The core owns turn scheduling and storage."""

    def __init__(self, send, *, cancel=None, new_topic=None, ready=None):
        self.on_send = send
        self._cancel = cancel
        self._new_topic = new_topic
        self._ready = ready
        self._listener: tuple[LineHandler, StatusHandler] | None = None

    @property
    def on_send(self):
        return self._send

    @on_send.setter
    def on_send(self, callback):
        # Accept old one-argument callbacks. Never retry a failed submission.
        self._send = callback
        self._with_context = True
        if callback is not None:
            try:
                inspect.signature(callback).bind("", None)
            except TypeError:
                self._with_context = False
            except ValueError:
                # Some native callables expose no signature. Use the full contract.
                pass

    def send(self, text: str, context: dict | None = None) -> bool:
        if self._send is None:
            return False
        result = self._send(text, context) if self._with_context else self._send(text)
        return result is not False

    def cancel(self) -> None:
        if self._cancel is not None:
            self._cancel()

    def new_topic(self) -> bool:
        if self._new_topic is None:
            return False
        self._new_topic()
        return True

    def panel_ready(self) -> None:
        if self._ready is not None:
            self._ready()

    @property
    def connected(self) -> bool:
        return self._listener is not None

    def subscribe(self, on_line: LineHandler, on_status: StatusHandler) -> Callable[[], None]:
        listener = (on_line, on_status)
        self._listener = listener

        def unsubscribe():
            nonlocal listener
            # Closing an old panel must not disconnect its replacement.
            if self._listener is listener:
                self._listener = None
            listener = None  # Release bound widget methods held by this closure.

        return unsubscribe

    def publish_line(self, role: str, text: str) -> bool:
        listener = self._listener
        return bool(listener and listener[0](role, text))

    def publish_status(self, text: str) -> None:
        listener = self._listener
        if listener:
            listener[1](text)
