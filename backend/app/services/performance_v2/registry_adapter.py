
from __future__ import annotations

"""
Trading Truth Layer — TPS V2
Evidence Registry projection boundary.

This module does not recreate Evidence Registry responsibilities.
It only projects already-canonical Registry context into PerformanceContext.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from .models import (
    PerformanceContext,
    PerformanceEvidenceProfile,
    PerformanceLimitation,
    PerformanceScope,
)
from .performance_context import build_performance_context


class RegistryProjectionError(ValueError):
    """Raised when Registry context cannot be projected safely into TPS."""


SEMANTIC_EVIDENCE_KEYS = (
    "trades", "orders", "executions", "deals", "positions",
    "symbols", "prices", "quotes", "market_data",
    "balances", "equities", "margins", "buying_power",
    "cash_balances", "cash_transfers", "funding_events",
    "settlement_instructions", "settlement_confirmations",
    "custody_holdings", "corporate_actions", "bank_statements",
    "letters_of_credit", "bank_guarantees", "collateral", "payments",
)


class TPSRegistryAdapter:
    """
    Semantic boundary from canonical Evidence Registry output to TPS.

    It does not query the database, acquire provider evidence, reconcile
    evidence, adjudicate conflicts, or decide verification sufficiency.
    """

    def build_context(
        self,
        *,
        scope: PerformanceScope,
        registry_context: Any,
    ) -> PerformanceContext:
        envelope = self._normalize_envelope(registry_context)
        evidence = envelope["evidence"]

        profile = self._build_profile(envelope.get("evidence_profile"))
        metadata = dict(envelope.get("metadata") or {})

        snapshot_id = self._first(
            metadata,
            "registry_snapshot_id",
            "evidence_snapshot_id",
            "snapshot_id",
        )

        if snapshot_id and profile.registry_snapshot_id is None:
            profile = PerformanceEvidenceProfile(
                state=profile.state,
                total_objects=profile.total_objects,
                trading_objects=profile.trading_objects,
                market_objects=profile.market_objects,
                account_financial_objects=profile.account_financial_objects,
                financial_infrastructure_objects=profile.financial_infrastructure_objects,
                providers=profile.providers,
                evidence_types=profile.evidence_types,
                coverage_state=profile.coverage_state,
                coverage_start=profile.coverage_start,
                coverage_end=profile.coverage_end,
                reconciliation_state=profile.reconciliation_state,
                freshness_state=profile.freshness_state,
                registry_snapshot_id=str(snapshot_id),
                limitations=profile.limitations,
                metadata=profile.metadata,
            )

        return build_performance_context(
            scope=scope,
            evidence=evidence,
            evidence_profile=profile,
            reconciliation_context=envelope.get("reconciliation_context") or {},
            coverage_context=envelope.get("coverage_context") or {},
            freshness_context=envelope.get("freshness_context") or {},
            warnings=tuple(envelope.get("warnings") or ()),
            limitations=self._build_limitations(envelope.get("limitations") or ()),
            metadata=metadata,
        )

    @staticmethod
    def _normalize_envelope(registry_context: Any) -> dict[str, Any]:
        if registry_context is None:
            raise RegistryProjectionError("Evidence Registry context cannot be None.")

        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(registry_context, "evidence", None),
                "evidence_profile": getattr(registry_context, "evidence_profile", None),
                "reconciliation_context": getattr(
                    registry_context,
                    "reconciliation_context",
                    getattr(registry_context, "reconciliation", None),
                ),
                "coverage_context": getattr(
                    registry_context,
                    "coverage_context",
                    getattr(registry_context, "coverage", None),
                ),
                "freshness_context": getattr(
                    registry_context,
                    "freshness_context",
                    getattr(registry_context, "freshness", None),
                ),
                "warnings": getattr(registry_context, "warnings", ()),
                "limitations": getattr(registry_context, "limitations", ()),
                "metadata": getattr(registry_context, "metadata", {}),
            }

        evidence = envelope.get("evidence")
        if not isinstance(evidence, Mapping):
            raise RegistryProjectionError(
                "Registry context must provide an 'evidence' mapping."
            )

        unknown = sorted(
            str(key)
            for key in evidence.keys()
            if key not in SEMANTIC_EVIDENCE_KEYS
        )

        metadata = dict(envelope.get("metadata") or {})
        if unknown:
            metadata["unconsumed_evidence_classes"] = tuple(unknown)

        envelope["metadata"] = metadata
        envelope["evidence"] = {
            key: TPSRegistryAdapter._collection(evidence.get(key))
            for key in SEMANTIC_EVIDENCE_KEYS
        }
        return envelope

    @staticmethod
    def _collection(value: Any) -> tuple[Any, ...]:
        if value is None:
            return ()
        if isinstance(value, tuple):
            return value
        if isinstance(value, list):
            return tuple(value)
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
            return tuple(value)
        raise RegistryProjectionError(
            f"Evidence collection must be a sequence; got {type(value)!r}."
        )

    @staticmethod
    def _first(mapping: Mapping[str, Any], *keys: str) -> Any:
        for key in keys:
            if mapping.get(key) is not None:
                return mapping[key]
        return None

    @staticmethod
    def _build_profile(value: Any) -> PerformanceEvidenceProfile:
        if value is None:
            return PerformanceEvidenceProfile()
        if isinstance(value, PerformanceEvidenceProfile):
            return value
        if not isinstance(value, Mapping):
            raise RegistryProjectionError(
                "Registry evidence_profile must be a mapping or PerformanceEvidenceProfile."
            )
        allowed = PerformanceEvidenceProfile.__dataclass_fields__
        return PerformanceEvidenceProfile(
            **{k: v for k, v in value.items() if k in allowed}
        )

    @staticmethod
    def _build_limitations(
        values: Sequence[Any],
    ) -> tuple[PerformanceLimitation, ...]:
        result: list[PerformanceLimitation] = []

        for value in values:
            if isinstance(value, PerformanceLimitation):
                result.append(value)
            elif isinstance(value, Mapping):
                result.append(
                    PerformanceLimitation(
                        code=str(value.get("code", "REGISTRY_LIMITATION")),
                        message=str(
                            value.get(
                                "message",
                                "A limitation was supplied by the Evidence Registry.",
                            )
                        ),
                        details=dict(value.get("details") or {}),
                    )
                )
            else:
                result.append(
                    PerformanceLimitation(
                        code="REGISTRY_LIMITATION",
                        message=str(value),
                    )
                )

        return tuple(result)


def build_tps_context_from_registry(
    *,
    scope: PerformanceScope,
    registry_context: Any,
) -> PerformanceContext:
    """Functional convenience boundary used by TPS callers."""

    return TPSRegistryAdapter().build_context(
        scope=scope,
        registry_context=registry_context,
    )
