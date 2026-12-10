"""CNS V2 conversion provenance helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from .models import CurrencyRate


def build_normalization_id() -> str:
    """Return the identifier for one CNS normalization pass."""

    return f"cns_{uuid4().hex}"


def build_conversion_metadata(
    *,
    normalization_id: str,
    rate: CurrencyRate | None,
    native_currency: str,
    normalized_currency: str,
    mode: str,
    field: str,
    source_timestamp: datetime | None = None,
    source_provider: str | None = None,
    source_reference: str | None = None,
    source_engine: str | None = None,
    source_integrity_hash: str | None = None,
) -> Mapping[str, Any]:
    """Create immutable provenance metadata for a conversion projection."""

    return {
        "normalization_id": normalization_id,
        "observation_field": field,
        "native_currency": native_currency.upper(),
        "normalized_currency": normalized_currency.upper(),
        "normalization_mode": mode,
        "conversion_timestamp": datetime.now(timezone.utc).isoformat(),
        "source_timestamp": source_timestamp.isoformat() if source_timestamp else None,
        "source_provider": source_provider,
        "source_reference": source_reference,
        "source_engine": source_engine,
        "source_integrity_hash": source_integrity_hash,
        "rate_provider": rate.provider if rate else None,
        "rate_source": rate.source if rate else None,
        "rate_id": rate.rate_id if rate else None,
        "rate_date": rate.rate_date.isoformat() if rate and rate.rate_date else None,
        "rate_timestamp": rate.rate_timestamp.isoformat()
        if rate and rate.rate_timestamp
        else None,
    }
