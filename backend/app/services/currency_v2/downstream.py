"""CNS V2 downstream context boundary.

Projects bounded Evidence Registry context through CNS V2 before TPS, TVS, or
DAS consume monetary observations. Source evidence objects are never mutated;
normalized views are immutable read-through overlays.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .currency_service import CurrencyNormalizationService
from app.services.evidence_contract_v2.registry import canonical_evidence_type, evidence_type_spec
from .models import (
    CurrencyNormalizationContext,
    NormalizedCalculationContext,
    CurrencyNormalizationContextStatus,
    CurrencyNormalizationMode,
    CurrencyNormalizationStatus,
    NormalizedEvidence,
)
from .registry_adapter import CurrencyEvidenceRegistryAdapter


class CurrencyNormalizationBoundaryError(RuntimeError):
    """Base error for CNS downstream boundary failures."""


class CurrencyNormalizationNotConfiguredError(CurrencyNormalizationBoundaryError):
    """Raised when multi-currency evidence lacks a configured CNS service."""


class CurrencyNormalizationIncompleteError(CurrencyNormalizationBoundaryError):
    """Raised when required monetary observations cannot be normalized."""


@dataclass(frozen=True, slots=True)
class CNSDownstreamProjection:
    """Registry envelope plus normalized evidence views and CNS context."""

    registry_context: dict[str, Any]
    normalization_context: CurrencyNormalizationContext
    projections: tuple[NormalizedEvidence, ...]


# Union of monetary fields observed by the downstream V2 engines.
# This is an adapter vocabulary, not business logic.
DOWNSTREAM_MONETARY_FIELDS = (
    "amount",
    "balance",
    "ledger_balance",
    "available_balance",
    "equity",
    "equity_value",
    "account_equity",
    "margin",
    "margin_used",
    "used_margin",
    "posted_margin",
    "required_margin",
    "used_margin_amount",
    "collateral",
    "cash",
    "cash_balance",
    "net_pnl",
    "net_profit",
    "realized_pnl",
    "gross_profit",
    "gross_loss",
    "fee",
    "fees",
    "exposure",
    "position_exposure",
    "settlement_amount",
    "funding_amount",
    "withdrawal_amount",
    "deposit_amount",
    "buying_power",
    "revenue",
    "expense",
    "asset",
    "assets",
    "liability",
    "liabilities",
)

_SUCCESS = {
    CurrencyNormalizationStatus.NORMALIZED,
    CurrencyNormalizationStatus.ALREADY_CANONICAL,
}


class _NormalizedMapping(Mapping[str, Any]):
    """Read-through mapping with CNS monetary overlays."""

    __slots__ = ("_source", "_overrides", "_metadata")

    def __init__(
        self,
        source: Mapping[str, Any],
        overrides: Mapping[str, Any],
        metadata: Mapping[str, Any],
    ) -> None:
        self._source = source
        self._overrides = dict(overrides)
        self._metadata = dict(metadata)

    def __getitem__(self, key: str) -> Any:
        if key in self._overrides:
            return self._overrides[key]
        if key == "metadata":
            base = self._source.get(key)
            merged = dict(base) if isinstance(base, Mapping) else {}
            merged.update(self._metadata)
            return merged
        return self._source[key]

    def __iter__(self):
        keys = set(self._source.keys()) | set(self._overrides.keys()) | {"metadata"}
        return iter(keys)

    def __len__(self) -> int:
        return len(set(self._source.keys()) | set(self._overrides.keys()) | {"metadata"})

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


class _NormalizedObject:
    """Read-through object proxy with CNS monetary overlays."""

    __slots__ = ("_source", "_overrides", "_metadata")

    def __init__(
        self,
        source: Any,
        overrides: Mapping[str, Any],
        metadata: Mapping[str, Any],
    ) -> None:
        object.__setattr__(self, "_source", source)
        object.__setattr__(self, "_overrides", dict(overrides))
        object.__setattr__(self, "_metadata", dict(metadata))

    def __getattr__(self, name: str) -> Any:
        overrides = object.__getattribute__(self, "_overrides")
        if name in overrides:
            return overrides[name]
        if name == "metadata":
            source = object.__getattribute__(self, "_source")
            base = getattr(source, name, None)
            merged = dict(base) if isinstance(base, Mapping) else {}
            merged.update(object.__getattribute__(self, "_metadata"))
            return merged
        return getattr(object.__getattribute__(self, "_source"), name)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self._source!r})"


def _attach_calculation_lineage(
    context: CurrencyNormalizationContext,
    *,
    scope_metadata: Mapping[str, Any] | None,
    projected_registry_context: Mapping[str, Any],
) -> NormalizedCalculationContext:
    """Freeze CNS with explicit V2 calculation-run and source lineage."""
    meta = dict(scope_metadata or {})
    snapshot_id = meta.get("registry_snapshot_id")
    provider_ids = meta.get("provider_source_context_ids") or ()
    versions = meta.get("engine_versions") or {}
    run_id = meta.get("calculation_run_id")
    return replace(
        context,
        calculation_run_id=(str(run_id) if run_id is not None else context.normalization_id),
        registry_snapshot_id=(str(snapshot_id) if snapshot_id is not None else None),
        provider_source_context_ids=tuple(
            dict.fromkeys(
                str(value) for value in provider_ids
                if value is not None and str(value).strip()
            )
        ),
        engine_versions={str(k): str(v) for k, v in dict(versions).items()},
        projected_registry_context=dict(projected_registry_context),
    )


def normalize_registry_context_for_downstream(
    *,
    registry_context: Any,
    workspace_id: int,
    claim_id: int | None,
    reporting_currency: str,
    mode: CurrencyNormalizationMode,
    normalization_service: CurrencyNormalizationService | None,
    monetary_fields: Iterable[str] = DOWNSTREAM_MONETARY_FIELDS,
    fail_on_incomplete: bool = False,
    scope_metadata: Mapping[str, Any] | None = None,
) -> CNSDownstreamProjection:
    """Normalize a bounded Registry envelope and project views for downstream engines."""

    envelope = _normalize_envelope(registry_context)
    evidence = envelope["evidence"]
    flat_items = tuple(_flatten_evidence(evidence))
    adapter = CurrencyEvidenceRegistryAdapter(monetary_fields=monetary_fields)
    observations = adapter.extract_observations(flat_items)

    currencies = {str(item["currency"]).upper() for item in observations if item.get("currency")}
    reporting_currency = reporting_currency.upper().strip()

    if normalization_service is None:
        if len(currencies) > 1:
            raise CurrencyNormalizationNotConfiguredError(
                "CNS V2 is not configured and the Registry context contains "
                "multiple monetary currencies."
            )
        # Single-currency / no-monetary path is backwards-compatible and explicit.
        from .context import build_normalization_context
        context = build_normalization_context(
            workspace_id=workspace_id,
            claim_id=claim_id,
            reporting_currency=reporting_currency,
            mode=mode,
            entries=(),
            scope=scope_metadata,
            rate_policy={"configured": False},
        )
        context = _replace_context_status(context, CurrencyNormalizationContextStatus.EMPTY)
        updated = dict(envelope)
        updated["metadata"] = {
            **dict(envelope.get("metadata") or {}),
            "cns_v2": {
                "configured": False,
                "status": "not_configured",
                "reporting_currency": reporting_currency,
                "calculation_run_id": (scope_metadata or {}).get("calculation_run_id"),
            },
        }
        context = _attach_calculation_lineage(
            context,
            scope_metadata=scope_metadata,
            projected_registry_context=updated,
        )
        return CNSDownstreamProjection(updated, context, ())

    context, projections = normalization_service.normalize_claim_evidence(
        workspace_id=workspace_id,
        claim_id=claim_id,
        reporting_currency=reporting_currency,
        mode=mode,
        evidence=flat_items,
        scope=scope_metadata,
    )

    if fail_on_incomplete and context.status != CurrencyNormalizationContextStatus.COMPLETE:
        raise CurrencyNormalizationIncompleteError(
            f"CNS normalization status is {context.status.value}; downstream computation "
            "requires a complete monetary normalization context."
        )

    by_observation: dict[str, NormalizedEvidence] = {
        projection.observation_key: projection
        for projection in projections
    }

    projected_evidence: dict[str, tuple[Any, ...]] = {}
    for key, collection in evidence.items():
        projected_evidence[key] = tuple(
            _project_item(
                item,
                by_observation=by_observation,
                reporting_currency=reporting_currency,
                normalization_context=context,
            )
            for item in collection
        )

    metadata = {
        **dict(envelope.get("metadata") or {}),
        "currency_normalization": {
            "normalization_id": context.normalization_id,
            "status": context.status.value,
            "mode": context.mode.value,
            "reporting_currency": context.reporting_currency,
            "successful_observations": len(context.successful_entries),
            "failed_observations": len(context.failed_entries),
        },
    }
    updated = dict(envelope)
    updated["evidence"] = projected_evidence
    updated["metadata"] = metadata
    updated["limitations"] = tuple(envelope.get("limitations") or ()) + context.limitations

    context = _attach_calculation_lineage(
        context,
        scope_metadata=scope_metadata,
        projected_registry_context=updated,
    )
    metadata["cns_v2"] = {
        "configured": normalization_service is not None,
        "status": context.status.value,
        "normalization_id": context.normalization_id,
        "calculation_run_id": context.calculation_run_id,
        "registry_snapshot_id": context.registry_snapshot_id,
    }
    updated["metadata"] = metadata

    return CNSDownstreamProjection(
        registry_context=updated,
        normalization_context=context,
        projections=tuple(projections),
    )


def _project_item(
    item: Any,
    *,
    by_observation: Mapping[str, NormalizedEvidence],
    reporting_currency: str,
    normalization_context: CurrencyNormalizationContext,
) -> Any:
    evidence_id = _value(item, "evidence_id", "id")
    if evidence_id is None:
        return item

    overrides: dict[str, Any] = {}
    failed_fields: list[str] = []
    native_values: dict[str, Any] = {}
    applied = False
    semantic_type = canonical_evidence_type(_value(item, "evidence_type", "type", "canonical_type"))
    spec = evidence_type_spec(semantic_type)
    declared_fields = tuple(spec.get("monetary_fields") or ())
    fields = declared_fields if semantic_type and spec.get("canonical_type") else tuple(DOWNSTREAM_MONETARY_FIELDS)

    for field in fields:
        source_value = _value(item, field, _MISSING)
        if source_value is _MISSING:
            continue
        native_values[field] = source_value
        key = f"{evidence_id}:{field}"
        projection = by_observation.get(key)
        if projection is None:
            continue
        applied = True
        if projection.status in _SUCCESS and projection.normalized_amount is not None:
            overrides[field] = projection.normalized_amount
        else:
            # Prevent downstream fallback from silently consuming the native amount.
            overrides[field] = None
            failed_fields.append(field)

    if not applied:
        return item

    # Currency on the downstream view describes the reporting currency. Native
    # currency and source amounts remain available as immutable derived-view overlays.
    native_currency = _value(item, "currency", "native_currency", "source_currency", _MISSING)
    overrides["currency"] = reporting_currency
    overrides["reporting_currency"] = reporting_currency
    if native_currency is not _MISSING and native_currency is not None:
        overrides["native_currency"] = native_currency
        overrides["source_currency"] = native_currency
    for field, value in native_values.items():
        overrides.setdefault(f"native_{field}", value)
    metadata = {
        "cns_normalization_id": normalization_context.normalization_id,
        "cns_normalization_status": normalization_context.status.value,
        "cns_failed_fields": tuple(sorted(failed_fields)),
        "cns_semantic_evidence_type": semantic_type,
        "cns_normalized_fields": tuple(sorted(native_values)),
    }
    if isinstance(item, Mapping):
        return _NormalizedMapping(item, overrides, metadata)
    return _NormalizedObject(item, overrides, metadata)


def _normalize_envelope(registry_context: Any) -> dict[str, Any]:
    if registry_context is None:
        raise CurrencyNormalizationBoundaryError("Evidence Registry context cannot be None.")
    if isinstance(registry_context, Mapping):
        envelope = dict(registry_context)
    else:
        envelope = {
            "evidence": getattr(registry_context, "evidence", None),
            "warnings": getattr(registry_context, "warnings", ()),
            "limitations": getattr(registry_context, "limitations", ()),
            "metadata": getattr(registry_context, "metadata", {}),
            "evidence_profile": getattr(registry_context, "evidence_profile", None),
            "reconciliation_context": getattr(registry_context, "reconciliation_context", {}),
            "coverage_context": getattr(registry_context, "coverage_context", {}),
            "freshness_context": getattr(registry_context, "freshness_context", {}),
        }
    evidence = envelope.get("evidence")
    if not isinstance(evidence, Mapping):
        raise CurrencyNormalizationBoundaryError("Registry context must provide an 'evidence' mapping.")
    envelope["evidence"] = {
        str(key): _collection(value)
        for key, value in evidence.items()
    }
    return envelope


def _flatten_evidence(evidence: Mapping[str, Sequence[Any]]) -> Iterable[Any]:
    for collection in evidence.values():
        for item in collection:
            yield item


def _collection(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ()
    if isinstance(value, tuple):
        return value
    if isinstance(value, list):
        return tuple(value)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return tuple(value)
    raise CurrencyNormalizationBoundaryError(
        f"Evidence collection must be a sequence; got {type(value)!r}."
    )


_MISSING = object()


def _value(obj: Any, *names: str) -> Any:
    for name in names:
        if isinstance(obj, Mapping) and name in obj:
            return obj[name]
        try:
            return getattr(obj, name)
        except AttributeError:
            continue
    return _MISSING


def _replace_context_status(context: CurrencyNormalizationContext, status: CurrencyNormalizationContextStatus):
    from dataclasses import replace
    return replace(context, status=status)
