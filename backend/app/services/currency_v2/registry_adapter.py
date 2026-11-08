"""Evidence Registry V2 → CNS V2 adapter.

The adapter is read-oriented. It converts bounded canonical Registry records
into monetary observation descriptors and never mutates source evidence.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services.source_native_contract_v2 import (
    DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG,
    MappingRule,
    SourceNativeMappingCatalog,
    describe_source_metric,
    describe_source_native_record,
    metric_quantity_dimension,
    resolve_mapping,
)
from app.services.evidence_contract_v2.registry import (
    EVIDENCE_TYPE_SPECS,
    canonical_evidence_type,
    evidence_type_spec,
)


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
        "gross_exposure",
        "net_exposure",
        "stress_loss",
        "var_99_1d",
        "limit_value",
        "breach_value",
    )

    def __init__(
        self,
        *,
        monetary_fields: Iterable[str] | None = None,
        mapping_rules: Sequence[MappingRule] = (),
        source_native_mapping_catalog: SourceNativeMappingCatalog | None = None,
    ) -> None:
        self.source_native_mapping_catalog = source_native_mapping_catalog or (
            SourceNativeMappingCatalog(rules=tuple(mapping_rules))
            if mapping_rules else DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG
        )
        self.mapping_rules = self.source_native_mapping_catalog.rules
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
            evidence_id = self._value(item, "canonical_evidence_id", "evidence_id", "id")
            currency = self._resolve_currency(item)
            if not evidence_id or not currency:
                # Never normalize a monetary-looking value without an explicit
                # currency basis. This avoids guessing from a reporting currency.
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
            # evidence_type_spec() returns a generic canonical_type for unknown
            # classes too. Use declared fields only when a real spec exists;
            # institutional source records and SOURCE_METRIC otherwise fell
            # through to an empty tuple and never reached CNS.
            fields = declared_fields if semantic_type in EVIDENCE_TYPE_SPECS else tuple(self.monetary_fields)
            if semantic_type == "SOURCE_METRIC":
                # A producer-reported number is not monetary merely because a
                # separate currency attribute exists. Require an explicit money
                # dimension/unit, or an exact approved server-owned mapping that
                # explicitly permits monetary normalization.
                metric_descriptor = describe_source_metric(item, mapping_rules=self.mapping_rules)
                fields = ("source_metric_value",) if metric_descriptor.get("fx_eligible") else ()
            elif self._is_source_native_record(item):
                # Native institutional records are preserved, but are not
                # treated as generic monetary observations. A reviewed exact map
                # must identify the amount field and its dimension.
                decision = resolve_mapping(
                    item, self.mapping_rules, object_kind="INSTITUTIONAL_SOURCE_RECORD"
                )
                if (
                    decision.get("mapping_status") == "APPROVED"
                    and decision.get("currency_policy") in {"FX_NORMALIZE", "MONETARY_NORMALIZE"}
                ):
                    fields = tuple(
                        field_name for field_name, dimension in decision.get("field_dimensions", ())
                        if str(dimension).strip().upper() in {"MONETARY", "MONEY", "CURRENCY_AMOUNT", "AMOUNT"}
                    )
                else:
                    fields = ()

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
    def _is_source_native_record(obj: Any) -> bool:
        metadata = CurrencyEvidenceRegistryAdapter._mapping_value(obj, "metadata")
        evidence_type = CurrencyEvidenceRegistryAdapter._value(obj, "evidence_type", "type", "canonical_type")
        native_type = CurrencyEvidenceRegistryAdapter._value(
            obj, "institutional_source_record_type", "source_record_type", "native_type"
        )
        return bool(native_type) or str(evidence_type or "").strip().upper() in {
            "INSTITUTIONAL_SOURCE_RECORD", "INSTITUTIONAL_SOURCE_RECORDS"
        } or any(key in metadata for key in ("institutional_source_fields", "source_native_payload_hash"))

    @staticmethod
    def _value(obj: Any, *names: str) -> Any:
        for name in names:
            if isinstance(obj, Mapping) and name in obj and obj[name] is not None:
                return obj[name]
            if hasattr(obj, name):
                value = getattr(obj, name)
                if value is not None:
                    return value
        # Institutional canonical values are deliberately projected from a
        # small allow-listed set of metadata containers; never recurse through
        # the complete source-native payload.
        metadata = CurrencyEvidenceRegistryAdapter._mapping_value(obj, "metadata")
        for name in names:
            if name in metadata and metadata[name] is not None:
                return metadata[name]
        for container_name in ("institutional_source_fields", "institutional_source_scope", "source_metric"):
            container = metadata.get(container_name)
            if isinstance(container, Mapping):
                for name in names:
                    if name in container and container[name] is not None:
                        return container[name]
        return None

    @staticmethod
    def _resolve_currency(obj: Any) -> Any:
        explicit = CurrencyEvidenceRegistryAdapter._value(
            obj, "source_metric_currency", "currency", "native_currency",
            "source_currency", "financial_currency", "account_currency",
        )
        if explicit is not None:
            return explicit
        metadata = CurrencyEvidenceRegistryAdapter._mapping_value(obj, "metadata")
        for key in ("source_metric_currency", "currency", "native_currency", "source_currency", "financial_currency", "account_currency"):
            if metadata.get(key) is not None:
                return metadata[key]
        for container_name in ("institutional_source_fields", "institutional_source_scope", "source_metric"):
            container = metadata.get(container_name)
            if isinstance(container, Mapping):
                for key in ("source_metric_currency", "currency", "native_currency", "source_currency", "financial_currency"):
                    if container.get(key) is not None:
                        return container[key]
        provider = CurrencyEvidenceRegistryAdapter._mapping_value(obj, "provider")
        # For source metrics the provider currency was populated from the metric's
        # explicit currency. For institutional raw rows prefer explicit source
        # record/scope currency above; this fallback is for existing provider rows.
        if not metadata.get("source_adapter_family") and not metadata.get("dispatch_family"):
            return provider.get("account_currency")
        return None

    @staticmethod
    def _mapping_value(obj: Any, name: str) -> Mapping[str, Any]:
        # Read the requested mapping directly. Calling _value here would recurse
        # because _value itself consults metadata through this helper.
        if isinstance(obj, Mapping):
            value = obj.get(name)
        else:
            value = getattr(obj, name, None)
        return value if isinstance(value, Mapping) else {}

    @staticmethod
    def _text(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None
