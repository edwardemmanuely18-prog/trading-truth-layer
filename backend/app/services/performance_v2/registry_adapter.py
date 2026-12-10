from __future__ import annotations

"""
Trading Truth Layer — TPS V2
Evidence Registry projection boundary.

This module does not recreate Evidence Registry responsibilities.
It only projects already-canonical Registry context into PerformanceContext.

The adapter may expose additional semantic *views* of the same canonical
Registry observation when those views are explicitly present in the source
record (for example ACCOUNT.balance -> balances). It never invents values,
reconstructs missing lifecycle records, or queries providers/registries.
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
from app.services.source_native_contract_v2 import (
    CONTRACT_VERSION,
    DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG,
    MappingRule,
    SourceNativeMappingCatalog,
    build_source_metric_inventory,
    build_source_native_record_inventory,
    project_source_native_record,
)


class RegistryProjectionError(ValueError):
    """Raised when Registry context cannot be projected safely into TPS."""


SEMANTIC_EVIDENCE_KEYS = (
    "trades",
    "orders",
    "executions",
    "deals",
    "positions",
    "symbols",
    "prices",
    "quotes",
    "market_data",
    "time_series_observations",
    "balances",
    "equities",
    "margins",
    "buying_power",
    "cash_balances",
    "cash_transfers",
    "funding_events",
    "settlement_instructions",
    "settlement_confirmations",
    "custody_holdings",
    "corporate_actions",
    "bank_statements",
    "letters_of_credit",
    "bank_guarantees",
    "collateral",
    "payments",
    "institutional_source_records",
    "source_metrics",
    "unmapped_source_evidence",
)

# Canonical Evidence Registry classes are normally singular and uppercase
# (for example "TRADE", "ORDER", "EXECUTION", "ACCOUNT"). TPS consumes a
# semantic collection vocabulary (for example "trades", "orders",
# "executions"). Keep this translation local to the TPS adapter so Claim
# Operations remains independent of TPS' internal collection names.
EVIDENCE_KEY_ALIASES = {
    "trade": "trades",
    "trades": "trades",
    "order": "orders",
    "orders": "orders",
    "execution": "executions",
    "executions": "executions",
    "deal": "deals",
    "deals": "deals",
    "position": "positions",
    "positions": "positions",
    "symbol": "symbols",
    "symbols": "symbols",
    "price": "prices",
    "prices": "prices",
    "quote": "quotes",
    "quotes": "quotes",
    "market_data": "market_data",
    "marketdata": "market_data",
    "time_series_observation": "time_series_observations",
    "time_series_observations": "time_series_observations",
    "series_observation": "time_series_observations",
    "series_point": "time_series_observations",
    "equity_observation": "time_series_observations",
    "account_equity_observation": "time_series_observations",
    "portfolio_equity_observation": "time_series_observations",
    "nav_observation": "time_series_observations",
    "net_asset_value_observation": "time_series_observations",
    "return_observation": "time_series_observations",
    "period_return_observation": "time_series_observations",
    "daily_return_observation": "time_series_observations",
    "monthly_return_observation": "time_series_observations",
    "price_observation": "time_series_observations",
    "market_price_observation": "time_series_observations",
    "instrument_price_observation": "time_series_observations",
    "exposure_observation": "time_series_observations",
    "portfolio_exposure_observation": "time_series_observations",
    "position_exposure_observation": "time_series_observations",
    "equity_time_series": "time_series_observations",
    "nav_time_series": "time_series_observations",
    "return_time_series": "time_series_observations",
    "price_time_series": "time_series_observations",
    "exposure_time_series": "time_series_observations",
    "account_equity_series": "time_series_observations",
    "portfolio_equity_series": "time_series_observations",
    "equity_series": "time_series_observations",
    "nav_series": "time_series_observations",
    "net_asset_value_series": "time_series_observations",
    "account_return_series": "time_series_observations",
    "portfolio_return_series": "time_series_observations",
    "period_return_series": "time_series_observations",
    "daily_return_series": "time_series_observations",
    "return_series": "time_series_observations",
    "market_price_series": "time_series_observations",
    "instrument_price_series": "time_series_observations",
    "price_series": "time_series_observations",
    "position_exposure_series": "time_series_observations",
    "portfolio_exposure_series": "time_series_observations",
    "exposure_series": "time_series_observations",
    "balance": "balances",
    "balances": "balances",
    "equity": "equities",
    "equities": "equities",
    "margin": "margins",
    "margins": "margins",
    "buying_power": "buying_power",
    "cash_balance": "cash_balances",
    "cash_balances": "cash_balances",
    "cash_transfer": "cash_transfers",
    "cash_transfers": "cash_transfers",
    "funding_event": "funding_events",
    "funding_events": "funding_events",
    "settlement_instruction": "settlement_instructions",
    "settlement_instructions": "settlement_instructions",
    "settlement_confirmation": "settlement_confirmations",
    "settlement_confirmations": "settlement_confirmations",
    "custody_holding": "custody_holdings",
    "custody_holdings": "custody_holdings",
    "corporate_action": "corporate_actions",
    "corporate_actions": "corporate_actions",
    "bank_statement": "bank_statements",
    "bank_statements": "bank_statements",
    "letter_of_credit": "letters_of_credit",
    "letters_of_credit": "letters_of_credit",
    "bank_guarantee": "bank_guarantees",
    "bank_guarantees": "bank_guarantees",
    "collateral": "collateral",
    "payment": "payments",
    "payments": "payments",
    "institutional_source_record": "institutional_source_records",
    "institutional_source_records": "institutional_source_records",
    "source_metric": "source_metrics",
    "source_metrics": "source_metrics",
    "unmapped_source_evidence": "unmapped_source_evidence",
}

# ACCOUNT is a canonical Registry evidence class, but PerformanceContext has
# no generic accounts collection. We therefore project only explicit financial
# fields carried by the ACCOUNT observation into semantic financial views.
ACCOUNT_FIELD_MAP: dict[str, tuple[str, ...]] = {
    "balances": (
        "balance",
        "account_balance",
        "cash",
        "ledger_balance",
    ),
    "equities": (
        "equity",
        "account_equity",
    ),
    "margins": (
        "margin",
        "margin_used",
        "used_margin",
    ),
    "buying_power": (
        "buying_power",
        "available_buying_power",
    ),
    "cash_balances": (
        "cash_balance",
        "available_cash",
        "cash",
    ),
}

_SYMBOL_FIELDS = (
    "symbol",
    "instrument",
    "instrument_symbol",
    "asset",
    "ticker",
)

_SYMBOL_CONTAINERS = (
    "instrument",
    "identity",
    "market",
    "metadata",
    "custom_fields",
    "canonical_payload",
)


def _read_explicit(obj: Any, names: Sequence[str]) -> Any:
    """
    Read an explicitly named value from the record and a small set of known
    canonical containers.

    This is intentionally bounded. It is not a recursive semantic search.
    """
    if obj is None:
        return None

    def read_one(container: Any, name: str) -> Any:
        if container is None:
            return None
        if isinstance(container, Mapping):
            return container.get(name)
        return getattr(container, name, None)

    for name in names:
        value = read_one(obj, name)
        if value is not None:
            return value

    for container_name in _SYMBOL_CONTAINERS:
        container = read_one(obj, container_name)
        for name in names:
            value = read_one(container, name)
            if value is not None:
                return value

    return None


class TPSRegistryAdapter:
    """
    Semantic boundary from canonical Evidence Registry output to TPS.

    It does not query the database, acquire provider evidence, reconcile
    evidence, adjudicate conflicts, or decide verification sufficiency.
    Mapping rules must be supplied by a server-owned catalog; source payloads
    cannot install or approve their own mappings.
    """

    def __init__(
        self,
        *,
        source_native_mapping_rules: Sequence[MappingRule] = (),
        source_native_mapping_catalog: SourceNativeMappingCatalog | None = None,
    ) -> None:
        self.source_native_mapping_catalog = source_native_mapping_catalog or (
            SourceNativeMappingCatalog(rules=tuple(source_native_mapping_rules))
            if source_native_mapping_rules else DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG
        )
        self._source_native_mapping_rules = self.source_native_mapping_catalog.rules

    def build_context(
        self,
        *,
        scope: PerformanceScope,
        registry_context: Any,
        normalized_calculation_context: Any | None = None,
    ) -> PerformanceContext:
        envelope = self._normalize_envelope(registry_context)
        evidence = envelope["evidence"]

        metadata = dict(envelope.get("metadata") or {})
        source_records = tuple(evidence.get("institutional_source_records", ()))
        source_metrics = tuple(evidence.get("source_metrics", ()))
        native_contract_meta = metadata.get("source_native_contract")
        native_contract_meta = native_contract_meta if isinstance(native_contract_meta, Mapping) else {}
        claim_type = scope.metadata.get("claim_type") if isinstance(scope.metadata, Mapping) else None
        claim_type = getattr(claim_type, "value", claim_type) or native_contract_meta.get("claim_type")
        source_native_projections: list[dict[str, Any]] = []
        # Reuse the server-owned descriptor produced from the same mapping
        # catalog so TPS projections retain the approved quantity dimension and
        # field-dimension metadata. The shared contract projection currently
        # omits those two descriptor fields from its read-through envelope.
        source_record_inventory = build_source_native_record_inventory(
            source_records,
            mapping_rules=self._source_native_mapping_rules,
        )
        source_descriptors_by_id = {
            str(item.get("evidence_id")): item
            for item in source_record_inventory.get("source_records", ())
            if isinstance(item, Mapping) and item.get("evidence_id") is not None
        }
        target_collections = set(SEMANTIC_EVIDENCE_KEYS) - {
            "institutional_source_records", "source_metrics", "unmapped_source_evidence"
        }
        for source_record in source_records:
            projected = project_source_native_record(
                source_record,
                mapping_rules=self._source_native_mapping_rules,
                allowed_target_types=tuple(EVIDENCE_KEY_ALIASES.keys()),
                allowed_domain_views=("TPS", "TRADING", "RISK", "FINANCIAL"),
                claim_type=(str(claim_type) if claim_type is not None else None),
            )
            if projected is None:
                continue
            target_collection = self._canonical_evidence_key(projected.get("evidence_type"))
            if target_collection not in target_collections:
                continue
            source_id = projected.get("source_evidence_id") or projected.get("canonical_evidence_id")
            descriptor = source_descriptors_by_id.get(str(source_id)) if source_id is not None else None
            if isinstance(descriptor, Mapping):
                projection_metadata = projected.get("metadata")
                projection_descriptor = (
                    projection_metadata.get("source_native_projection")
                    if isinstance(projection_metadata, Mapping)
                    else None
                )
                if isinstance(projection_descriptor, dict):
                    projection_descriptor["quantity_dimension"] = descriptor.get("quantity_dimension")
                    projection_descriptor["field_dimensions"] = descriptor.get("field_dimensions", ())
                    projection_descriptor["period_semantics"] = descriptor.get("period_semantics")
            evidence[target_collection] = tuple(evidence.get(target_collection, ())) + (projected,)
            source_native_projections.append(projected)
        projected_source_ids = {
            str(item.get("source_evidence_id")) for item in source_native_projections
            if item.get("source_evidence_id") is not None
        }
        source_record_ids = {
            str(item.get("canonical_evidence_id") or item.get("evidence_id") or item.get("id"))
            for item in source_records
            if item.get("canonical_evidence_id") or item.get("evidence_id") or item.get("id")
        }
        metadata["source_native_projection_inventory"] = {
            "projected_object_count": len(source_native_projections),
            "source_evidence_ids": tuple(sorted(projected_source_ids)),
            "unprojected_source_evidence_ids": tuple(sorted(source_record_ids - projected_source_ids)),
            "unprojected_object_count": len(source_record_ids - projected_source_ids),
            "policy": "EXACT_APPROVED_MAP_AND_CLAIM_DOMAIN_REQUIRED; SOURCE_METRICS_NEVER_BECOME_TRADE_LIFECYCLE_RECORDS; UNPROJECTED_RECORDS_REMAIN_IN_INVENTORY",
        }
        profile = self._build_profile(envelope.get("evidence_profile"))
        metadata["source_native_mapping_catalog"] = self.source_native_mapping_catalog.describe()
        metadata["source_native_inventory"] = {
            "contract_version": CONTRACT_VERSION,
            "institutional_source_record_count": len(evidence.get("institutional_source_records", ())),
            "source_metric_count": len(evidence.get("source_metrics", ())),
            "unmapped_source_evidence_count": len(evidence.get("unmapped_source_evidence", ())),
            "source_records": source_record_inventory,
            "source_metrics": build_source_metric_inventory(
                evidence.get("source_metrics", ()),
                mapping_rules=self._source_native_mapping_rules,
            ),
            "policy": "SOURCE_REPORTED_METRICS_ARE_NOT_TPS_DERIVED_OUTPUTS; UNKNOWN_OBJECTS_REMAIN_UNCONSUMED",
        }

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

    @classmethod
    def _normalize_envelope(cls, registry_context: Any) -> dict[str, Any]:
        if registry_context is None:
            raise RegistryProjectionError(
                "Evidence Registry context cannot be None."
            )

        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(registry_context, "evidence", None),
                "evidence_profile": getattr(
                    registry_context,
                    "evidence_profile",
                    None,
                ),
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

        normalized: dict[str, tuple[Any, ...]] = {
            key: ()
            for key in SEMANTIC_EVIDENCE_KEYS
        }

        unknown: list[str] = []
        unmapped_records: list[dict[str, Any]] = []
        account_records: list[Any] = []

        # Preserve direct canonical classes and normalize their collection
        # vocabulary. Duplicate aliases are appended rather than replacing
        # prior observations.
        for raw_key, raw_value in evidence.items():
            semantic_key = cls._canonical_evidence_key(raw_key)

            if semantic_key is None:
                canonical_name = str(
                    getattr(raw_key, "value", raw_key)
                ).strip().upper()
                if canonical_name in {"ACCOUNT", "ACCOUNT_CONTEXT"}:
                    account_records.extend(cls._collection(raw_value))
                    continue

                raw_collection = cls._collection(raw_value)
                unknown.append(str(raw_key))
                unmapped_records.extend(
                    {"source_class": str(raw_key), "record": item, "consumption_state": "UNCONSUMED"}
                    for item in raw_collection
                )
                continue

            collection = cls._collection(raw_value)
            normalized[semantic_key] = (
                normalized.get(semantic_key, ())
                + collection
            )

        # ACCOUNT is a canonical source class that can carry explicit financial
        # observations. Project only fields that are actually present. The
        # original ACCOUNT objects remain represented in metadata for lineage;
        # no synthetic DEAL/TRADE/ORDER/POSITION objects are created.
        account_records = tuple(account_records)
        projection_counts: dict[str, int] = {}
        if account_records:
            for target_key, field_names in ACCOUNT_FIELD_MAP.items():
                projected: list[dict[str, Any]] = []
                for record in account_records:
                    value = cls._read_explicit(record, field_names)
                    if value is None:
                        continue

                    projected.append(
                        {
                            "value": value,
                            "source_evidence_type": "ACCOUNT",
                            "projection_semantics": target_key.upper(),
                            "source_record": record,
                        }
                    )

                if projected:
                    normalized[target_key] = (
                        normalized.get(target_key, ())
                        + tuple(projected)
                    )
                    projection_counts[target_key] = len(projected)

        # Symbol vocabulary is an analytical view of explicit instrument
        # identifiers already present in canonical trading/market evidence.
        # It does not create a trade or market observation and never infers a
        # symbol from an opaque provider identifier.
        derived_symbols = cls._derive_symbols(normalized)
        if derived_symbols:
            existing_symbols = normalized.get("symbols", ())
            normalized["symbols"] = cls._merge_unique_values(
                existing_symbols,
                derived_symbols,
            )

        metadata = dict(envelope.get("metadata") or {})

        if unknown:
            metadata["unconsumed_evidence_classes"] = tuple(sorted(set(unknown)))
        if unmapped_records:
            normalized["unmapped_source_evidence"] = tuple(unmapped_records)
            metadata["unmapped_source_evidence_inventory"] = {
                "object_count": len(unmapped_records),
                "source_classes": tuple(sorted(set(unknown))),
                "policy": "PRESERVED_AS_UNCONSUMED; NOT_PROJECTED_TO_TPS_SEMANTICS",
            }
        if account_records:
            metadata["account_projection"] = {
                "source_observations": len(account_records),
                "projected_fields": dict(sorted(projection_counts.items())),
                "policy": "EXPLICIT_ACCOUNT_FIELDS_ONLY",
            }

        if derived_symbols:
            metadata["symbol_projection"] = {
                "derived_symbol_count": len(derived_symbols),
                "policy": "EXPLICIT_SYMBOL_FIELDS_ONLY",
                "source_collections": (
                    "trades",
                    "orders",
                    "executions",
                    "deals",
                    "positions",
                    "prices",
                    "quotes",
                    "market_data",
                ),
            }

        metadata["registry_projection"] = (
            "CANONICAL_EVIDENCE_TYPE_TO_TPS_SEMANTIC_COLLECTION"
        )
        envelope["metadata"] = metadata
        envelope["evidence"] = normalized
        return envelope

    @staticmethod
    def _derive_symbols(
        evidence: Mapping[str, Sequence[Any]],
    ) -> tuple[str, ...]:
        seen: set[str] = set()
        result: list[str] = []

        for collection_name in (
            "trades",
            "orders",
            "executions",
            "deals",
            "positions",
            "prices",
            "quotes",
            "market_data",
        ):
            for record in evidence.get(collection_name, ()):
                value = _read_explicit(record, _SYMBOL_FIELDS)
                if value is None or isinstance(value, Mapping):
                    continue

                text = str(value).strip()
                if not text or text in seen:
                    continue

                seen.add(text)
                result.append(text)

        return tuple(result)

    @staticmethod
    def _merge_unique_values(
        existing: Sequence[Any],
        derived: Sequence[Any],
    ) -> tuple[Any, ...]:
        result: list[Any] = []
        seen: set[str] = set()

        for value in (*existing, *derived):
            key = str(value).strip().upper()
            if not key or key in seen:
                continue
            seen.add(key)
            result.append(value)

        return tuple(result)

    @staticmethod
    def _canonical_evidence_key(key: Any) -> str | None:
        """Map canonical Registry evidence keys to TPS semantic collections."""
        raw = getattr(key, "value", key)
        normalized = (
            str(raw)
            .strip()
            .lower()
            .replace("-", "_")
            .replace(" ", "_")
        )
        if not normalized:
            return None
        return EVIDENCE_KEY_ALIASES.get(normalized)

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
                        code=str(
                            value.get("code", "REGISTRY_LIMITATION")
                        ),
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
