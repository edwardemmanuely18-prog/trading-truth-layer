from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .analytics_context import AnalyticsContext
from .analytics_engine import DomainAnalyticsEngine
from .models import AnalyticsScope, DomainAnalyticsResult
from .registry_adapter import DASRegistryAdapter


class DASService:
    """Canonical DAS public service."""

    VERSION = "1.0"

    def __init__(
        self,
        engine: DomainAnalyticsEngine | None = None,
        registry_adapter: DASRegistryAdapter | None = None,
    ) -> None:
        self._engine = engine or DomainAnalyticsEngine()
        self._registry_adapter = registry_adapter or DASRegistryAdapter()

    def compute(
        self,
        context: AnalyticsContext,
        *,
        domains: Sequence[str] | None = None,
    ) -> DomainAnalyticsResult:
        return self._engine.compute(context, domains=domains)

    def compute_from_registry(
        self,
        *,
        scope: AnalyticsScope,
        registry_context: Any,
        domains: Sequence[str] | None = None,
    ) -> DomainAnalyticsResult:
        context = self._registry_adapter.build_context(
            scope=scope,
            registry_context=registry_context,
        )
        return self.compute(context, domains=domains)

    def compute_claim_from_registry(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        registry_context: Any,
        period_start=None,
        period_end=None,
        domains: Sequence[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> DomainAnalyticsResult:
        scope = AnalyticsScope(
            workspace_id=workspace_id,
            claim_id=claim_id,
            period_start=period_start,
            period_end=period_end,
            metadata=metadata or {},
        )
        return self.compute_from_registry(
            scope=scope,
            registry_context=registry_context,
            domains=domains,
        )
