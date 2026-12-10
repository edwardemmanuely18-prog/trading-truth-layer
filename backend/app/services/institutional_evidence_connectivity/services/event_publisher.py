"""Event port for audit/Temporal Trust integration; does not implement a second watcher."""
from __future__ import annotations

from typing import Callable, Protocol

from ..contracts.events import ConnectionEvent


class EventSink(Protocol):
    def publish(self, event: ConnectionEvent) -> None: ...


class IECEventPublisher:
    def __init__(self, sink: EventSink | Callable[[ConnectionEvent], None]) -> None:
        self._sink = sink

    def publish_material_change(self, event: ConnectionEvent) -> None:
        """Publish explicit topology/auth/capability/health changes to the existing event boundary."""
        if self._sink is None:
            raise RuntimeError("IEC event sink is not configured; material changes cannot be silently dropped")
        if callable(self._sink) and not hasattr(self._sink, "publish"):
            self._sink(event)
        else:
            self._sink.publish(event)  # type: ignore[union-attr]
