"""Evidence Registry V2 → CNS V2 adapter.

The adapter is read-oriented. It converts bounded canonical Registry records
into monetary observation descriptors and never mutates source evidence.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services.evidence_contract_v2.registry import canonical_evidence_type, evidence_type_spec


class CurrencyEvidenceRegistryAdapter:
    """Extract claim-scoped monetary observations from canonical evidence."""

    DEFAULT_MONETARY_FIELDS = (
        "amount",
        "balance",
        "equity",
        "margin",
        "collateral",
        "cash",
        "cash_balance",
        "net_pnl",
        "gross_profit",
        "gross_loss",
        "fee",
        "fees",
        "exposure",
        "settlement_amount",
        "funding_amount",
        "withdrawal_amount",
        "deposit_amount",
    )

    def __init__(self, *, monetary_fields: Iterable[str] | None = None) -> None:
        self.monetary_fields = tuple(
            dict.fromkeys(
                str(field).strip()
                for field in (monetary_fields or self.DEFAULT_MONETARY_FIELDS)
                if str(field).strip()
            )
        )

    def extract_observations(
        self,
        evidence: Iterable[Any],
    ) -> list[dict[str, Any]]:
        """Return bounded observation descriptors without mutating evidence."""

        observations: list[dict[str, Any]] = []
        for item in evidence:
            evidence_id = self._value(item, "evidence_id", "id")
            currency = self._value(item, "currency", "native_currency")
            if not evidence_id or not currency:
                continue

            source_timestamp = self._value(
                item,
                "observed_at",
                "source_timestamp",
                "acquired_at",
                "timestamp",
            )
            rate_date = self._value(item, "rate_date", "fx_rate_date")
            rate_timestamp = self._value(item, "rate_timestamp", "fx_rate_timestamp")
            source_provider = self._value(item, "provider_name", "provider", "source_system")
            source_reference = self._value(
                item,
                "source_reference",
                "provider_reference",
                "external_id",
            )
            source_engine = self._value(item, "source_engine", "engine")
            source_integrity_hash = self._value(
                item,
                "raw_payload_hash",
                "integrity_hash",
                "content_hash",
            )
            base_metadata = self._mapping_value(item, "metadata")
            raw_type = self._value(item, "evidence_type", "type", "canonical_type")
            semantic_type = canonical_evidence_type(raw_type) if raw_type else None
            spec = evidence_type_spec(semantic_type) if semantic_type else {}
            declared_fields = tuple(spec.get("monetary_fields") or ())
            fields = declared_fields if semantic_type and spec.get("canonical_type") else tuple(self.monetary_fields)

            for field in fields:
                raw_amount = self._value(item, field)
                if raw_amount is None:
                    continue

                observation = {
                    "evidence_id": str(evidence_id),
                    "evidence_type": semantic_type,
                    "field": field,
                    "currency": str(currency).upper(),
                    "source_timestamp": source_timestamp,
                    "rate_date": rate_date,
                    "rate_timestamp": rate_timestamp,
                    "source_provider": self._text(source_provider),
                    "source_reference": self._text(source_reference),
                    "source_engine": self._text(source_engine),
                    "source_integrity_hash": self._text(source_integrity_hash),
                    "metadata": dict(base_metadata),
                }

                try:
                    observation["amount"] = Decimal(str(raw_amount))
                    observation["status"] = "ok"
                except (InvalidOperation, TypeError, ValueError):
                    observation["amount"] = None
                    observation["status"] = "invalid_amount"

                observations.append(observation)

        return observations

    @staticmethod
    def resolve_rate_date(value: Any) -> date | None:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            try:
                return date.fromisoformat(value[:10])
            except ValueError:
                return None
        return None

    @staticmethod
    def resolve_rate_timestamp(value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
        return None

    @staticmethod
    def _value(obj: Any, *names: str) -> Any:
        for name in names:
            if isinstance(obj, Mapping) and name in obj:
                return obj[name]
            if hasattr(obj, name):
                return getattr(obj, name)
        return None

    @staticmethod
    def _mapping_value(obj: Any, name: str) -> Mapping[str, Any]:
        value = CurrencyEvidenceRegistryAdapter._value(obj, name)
        return value if isinstance(value, Mapping) else {}

    @staticmethod
    def _text(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None
