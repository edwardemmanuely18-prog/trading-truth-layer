from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .analytics_context import AnalyticsContext
from .models import AnalyticsOutput


DomainProcessor = Callable[[AnalyticsContext], Mapping[str, AnalyticsOutput]]


class DASDomainRegistry:
    """Deterministic registry of DAS domain processors."""

    def __init__(self) -> None:
        self._processors: dict[str, DomainProcessor] = {}

    def register(self, name: str, processor: DomainProcessor) -> None:
        key = str(name).strip().upper()
        if not key:
            raise ValueError("Domain processor name cannot be empty.")
        self._processors[key] = processor

    def resolve(self, name: str) -> DomainProcessor:
        key = str(name).strip().upper()
        try:
            return self._processors[key]
        except KeyError as exc:
            raise KeyError(f"DAS domain is not registered: {key}") from exc

    def names(self) -> tuple[str, ...]:
        return tuple(self._processors.keys())

    def execute(
        self,
        name: str,
        context: AnalyticsContext,
    ) -> Mapping[str, AnalyticsOutput]:
        return self.resolve(name)(context)
