"""CNS V2 normalization-context construction."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from .models import (
    CurrencyNormalizationContext,
    CurrencyNormalizationContextStatus,
    CurrencyNormalizationMode,
    CurrencyNormalizationStatus,
    NormalizationEntry,
)
from .provenance import build_normalization_id


_SUCCESS_STATUSES = {
    CurrencyNormalizationStatus.NORMALIZED,
    CurrencyNormalizationStatus.ALREADY_CANONICAL,
}


def build_normalization_context(
    *,
    workspace_id: int,
    claim_id: int | None,
    reporting_currency: str,
    mode: CurrencyNormalizationMode,
    entries: Iterable[NormalizationEntry],
    normalization_id: str | None = None,
    scope: Mapping[str, Any] | None = None,
    rate_policy: Mapping[str, Any] | None = None,
    calculation_run_id: str | None = None,
    registry_snapshot_id: str | None = None,
    provider_source_context_ids: Iterable[str] = (),
    engine_versions: Mapping[str, str] | None = None,
    projected_registry_context: Mapping[str, Any] | None = None,
    frozen_at: datetime | None = None,
) -> CurrencyNormalizationContext:
    """Build one immutable CNS context for a bounded computation.

    Every entry in the context shares the same normalization-pass identifier.
    Per-observation identity is carried by ``evidence_id + field``.
    """

    normalized_entries = tuple(entries)
    source_ids = tuple(dict.fromkeys(entry.evidence_id for entry in normalized_entries))
    limitations = tuple(
        dict.fromkeys(
            limitation
            for entry in normalized_entries
            for limitation in entry.limitations
        )
    )

    if not normalized_entries:
        status = CurrencyNormalizationContextStatus.EMPTY
    else:
        successful = sum(entry.status in _SUCCESS_STATUSES for entry in normalized_entries)
        failed = len(normalized_entries) - successful
        if failed == 0:
            status = CurrencyNormalizationContextStatus.COMPLETE
        elif successful == 0:
            status = CurrencyNormalizationContextStatus.INCONCLUSIVE
        else:
            status = CurrencyNormalizationContextStatus.PARTIAL

    return CurrencyNormalizationContext(
        normalization_id=normalization_id or build_normalization_id(),
        workspace_id=workspace_id,
        claim_id=claim_id,
        reporting_currency=reporting_currency.upper().strip(),
        mode=mode,
        created_at=datetime.now(timezone.utc),
        entries=normalized_entries,
        scope=dict(scope or {}),
        rate_policy=dict(rate_policy or {}),
        source_evidence_ids=source_ids,
        status=status,
        limitations=limitations,
        calculation_run_id=calculation_run_id,
        registry_snapshot_id=(
            str(registry_snapshot_id) if registry_snapshot_id is not None else None
        ),
        provider_source_context_ids=tuple(
            dict.fromkeys(str(value) for value in provider_source_context_ids if value is not None and str(value).strip())
        ),
        engine_versions=dict(engine_versions or {}),
        projected_registry_context=dict(projected_registry_context or {}),
        frozen_at=frozen_at,
    )
