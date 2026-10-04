from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .analytics_context import (
    AnalyticsContext,
    SEMANTIC_EVIDENCE_KEYS,
    _canonical_evidence_key,
)
from .models import AnalyticsScope


class DASRegistryProjectionError(ValueError):
    pass


class DASRegistryAdapter:
    """Projects already-canonical Registry state into DAS context."""

    def build_context(
        self,
        *,
        scope: AnalyticsScope,
        registry_context: Any,
        normalized_calculation_context: Any | None = None,
    ) -> AnalyticsContext:
        envelope = self._normalize_envelope(registry_context)

        metadata = dict(envelope.get("metadata") or {})
        # Preserve explicit upstream quality/control contexts without deriving
        # any new state. DAS domain processors may consume these canonical
        # declarations for consistency/reconciliation outputs.
        for context_key in (
            "reconciliation_context",
            "coverage_context",
            "freshness_context",
            "authority_context",
            "independence_context",
        ):
            value = envelope.get(context_key)
            if isinstance(value, Mapping):
                metadata.setdefault(context_key, dict(value))
        snapshot_id = (
            metadata.get("registry_snapshot_id")
            or metadata.get("evidence_snapshot_id")
            or metadata.get("snapshot_id")
        )

        return AnalyticsContext(
            scope=scope,
            evidence=envelope["evidence"],
            registry_snapshot_id=(
                str(snapshot_id) if snapshot_id is not None else None
            ),
            warnings=tuple(envelope.get("warnings") or ()),
            limitations=tuple(envelope.get("limitations") or ()),
            metadata=metadata,
            normalized_calculation_context=normalized_calculation_context,
        )

    @staticmethod
    def _normalize_envelope(registry_context: Any) -> dict[str, Any]:
        if registry_context is None:
            raise DASRegistryProjectionError(
                "Evidence Registry context cannot be None."
            )

        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(registry_context, "evidence", None),
                "warnings": getattr(registry_context, "warnings", ()),
                "limitations": getattr(registry_context, "limitations", ()),
                "metadata": getattr(registry_context, "metadata", {}),
            }

        evidence = envelope.get("evidence")
        if not isinstance(evidence, Mapping):
            raise DASRegistryProjectionError(
                "Registry context must provide an 'evidence' mapping."
            )

        normalized: dict[str, tuple[Any, ...]] = {
            key: ()
            for key in SEMANTIC_EVIDENCE_KEYS
        }
        for key, value in evidence.items():
            canonical_key = _canonical_evidence_key(key)
            collection = DASRegistryAdapter._collection(value)
            normalized[canonical_key] = (
                normalized.get(canonical_key, ())
                + collection
            )

        envelope["evidence"] = normalized
        envelope["metadata"] = dict(envelope.get("metadata") or {})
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
        raise DASRegistryProjectionError(
            f"Evidence collection must be a sequence; got {type(value)!r}."
        )


def build_das_context_from_registry(
    *,
    scope: AnalyticsScope,
    registry_context: Any,
) -> AnalyticsContext:
    return DASRegistryAdapter().build_context(
        scope=scope,
        registry_context=registry_context,
    )
