"""
Trading Truth Layer (TTL)

V2 Evidence Registry Read Service

Read-only application service for the V2 institutional
Evidence Registry.

This service does NOT:
- acquire evidence
- synchronize providers
- canonicalize evidence
- deduplicate evidence
- publish evidence
- modify registry state

It only exposes registered V2 evidence to API consumers.
"""

from __future__ import annotations

import inspect

from datetime import datetime, timezone
from math import ceil
from time import perf_counter
from typing import Any, Iterable, Iterator, Mapping

from app.services.evidence_registry_v2.persistence.database import (
    database_evidence_registry_persistence,
)
from app.services.evidence_contract_v2.registry import canonical_evidence_type


def _serialize_utc_timestamp(
    value: Any,
) -> str | None:
    """
    Serialize a registry timestamp as an explicit UTC ISO-8601 value.

    The V2 registry timestamp is canonical UTC. If an older database
    driver returns a naive datetime, it is treated as UTC because the
    registry contract has always created registered_at in UTC.
    """

    if value is None:
        return None

    if value.tzinfo is None:
        value = value.replace(
            tzinfo=timezone.utc
        )
    else:
        value = value.astimezone(
            timezone.utc
        )

    return (
        value.isoformat(
            timespec="seconds"
        ).replace(
            "+00:00",
            "Z",
        )
    )


def _mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    return {}


def _payload_value(payload: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in payload:
            return payload[name]
    return None


def _non_empty(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, set, dict)):
        return bool(value)
    return True


def _unique_values(values: list[Any]) -> list[Any]:
    seen: set[str] = set()
    result: list[Any] = []
    for value in values:
        if not _non_empty(value):
            continue
        key = repr(value)
        if key in seen:
            continue
        seen.add(key)
        result.append(value)
    return result


def _record_scope_value(record: Mapping[str, Any], key: str) -> list[Any]:
    value = record.get(key)
    if isinstance(value, (list, tuple, set)):
        return list(value)
    if _non_empty(value):
        return [value]
    return []


def _build_observed_scope(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Build observed scope only from facts present in registry records."""
    fields = (
        "period_start",
        "period_end",
        "entity_ids",
        "account_ids",
        "member_ids",
        "asset_classes",
        "symbols",
        "strategies",
        "currencies",
        "jurisdictions",
        "source_ids",
    )

    observed: dict[str, Any] = {
        "period_start": None,
        "period_end": None,
        "entity_ids": [],
        "account_ids": [],
        "member_ids": [],
        "asset_classes": [],
        "symbols": [],
        "strategies": [],
        "currencies": [],
        "jurisdictions": [],
        "source_ids": [],
        "provider_names": [],
        "provider_platforms": [],
        "broker_servers": [],
        "evidence_types": [],
        "institutional_source_environments": [],
        "institutional_source_environment_labels": [],
        "institutional_source_environment_counts": {},
        "institutional_source_environment_unknown_count": 0,
        "institutional_source_object_count": 0,
        "institutional_source_evidence_count": 0,
        "institutional_source_raw_evidence_count": 0,
        "institutional_source_metric_count": 0,
        "mixed_institutional_source_environments": False,
        "institutional_source_environment_state": "NOT_OBSERVED",
        "evidence_count": len(records),
        "source_count": 0,
        "resolution_status": "UNSET",
        "scope_notes": None,
        "generated_at": _serialize_utc_timestamp(datetime.now(timezone.utc)),
    }

    for record in records:
        for key in (
            "entity_ids",
            "account_ids",
            "member_ids",
            "asset_classes",
            "symbols",
            "strategies",
            "currencies",
            "jurisdictions",
            "source_ids",
        ):
            observed[key] = _unique_values(
                observed[key] + _record_scope_value(record, key)
            )

        if observed["period_start"] is None and _non_empty(record.get("period_start")):
            observed["period_start"] = record["period_start"]
        if observed["period_end"] is None and _non_empty(record.get("period_end")):
            observed["period_end"] = record["period_end"]

        provider = record.get("provider")
        if isinstance(provider, Mapping):
            observed["provider_names"] = _unique_values(
                observed["provider_names"] + [provider.get("provider_name")]
            )
            observed["provider_platforms"] = _unique_values(
                observed["provider_platforms"] + [provider.get("provider_platform")]
            )
            observed["broker_servers"] = _unique_values(
                observed["broker_servers"] + [provider.get("broker_server")]
            )

        observed["evidence_types"] = _unique_values(
            observed["evidence_types"]
            + [canonical_evidence_type(record.get("evidence_type"))]
        )

        record_metadata = record.get("metadata")
        record_metadata = record_metadata if isinstance(record_metadata, Mapping) else {}
        adapter_family = str(
            record.get("source_adapter_family")
            or record_metadata.get("source_adapter_family")
            or record.get("dispatch_family")
            or record_metadata.get("dispatch_family")
            or ""
        ).strip().upper()
        acquisition_type = str(
            record.get("acquisition_type") or record_metadata.get("acquisition_type") or ""
        ).strip().upper()
        is_institutional_source = (
            adapter_family == "INSTITUTIONAL_SOURCE_ADAPTER"
            or acquisition_type == "INSTITUTIONAL_SOURCE"
        )
        if is_institutional_source:
            observed["institutional_source_object_count"] += 1
            evidence_kind = str(
                record.get("evidence_kind") or record_metadata.get("evidence_kind") or ""
            ).strip().upper()
            source_type = canonical_evidence_type(record.get("evidence_type"))
            if evidence_kind == "SOURCE_METRIC" or source_type == "SOURCE_METRIC":
                observed["institutional_source_metric_count"] += 1
            elif evidence_kind == "RAW_EVIDENCE" or source_type == "INSTITUTIONAL_SOURCE_RECORD":
                observed["institutional_source_evidence_count"] += 1
                observed["institutional_source_raw_evidence_count"] += 1
            environment = str(
                record.get("institutional_source_environment")
                or record_metadata.get("institutional_source_environment")
                or "UNKNOWN"
            ).strip().upper() or "UNKNOWN"
            label = (
                record.get("institutional_source_environment_label")
                or record_metadata.get("institutional_source_environment_label")
            )
            observed["institutional_source_environments"] = _unique_values(
                observed["institutional_source_environments"] + [environment]
            )
            if _non_empty(label):
                observed["institutional_source_environment_labels"] = _unique_values(
                    observed["institutional_source_environment_labels"] + [str(label).strip()]
                )
            counts = observed["institutional_source_environment_counts"]
            counts[environment] = int(counts.get(environment, 0)) + 1
            if environment == "UNKNOWN":
                observed["institutional_source_environment_unknown_count"] += 1

    observed_environments = observed["institutional_source_environments"]
    observed["mixed_institutional_source_environments"] = len(observed_environments) > 1
    if not observed["institutional_source_evidence_count"]:
        observed["institutional_source_environment_state"] = "NOT_OBSERVED"
    elif observed["mixed_institutional_source_environments"]:
        observed["institutional_source_environment_state"] = "MIXED"
    elif observed["institutional_source_environment_unknown_count"]:
        observed["institutional_source_environment_state"] = "UNKNOWN"
    else:
        observed["institutional_source_environment_state"] = "CONSISTENT"

    source_keys: set[str] = set()
    for record in records:
        provider = record.get("provider")
        if isinstance(provider, Mapping):
            for key in ("provider_id", "broker_account_id", "provider_name"):
                value = provider.get(key) or record.get(key)
                if _non_empty(value):
                    source_keys.add(str(value))
        else:
            for key in ("provider_id", "source_engine", "source_system"):
                if _non_empty(record.get(key)):
                    source_keys.add(str(record[key]))

    observed["source_count"] = len(source_keys)

    dimension_keys = (
        "entity_ids",
        "account_ids",
        "member_ids",
        "asset_classes",
        "symbols",
        "strategies",
        "currencies",
        "jurisdictions",
        "source_ids",
        "provider_names",
        "broker_servers",
        "evidence_types",
    )
    has_dimension = any(observed[key] for key in dimension_keys)
    has_period = bool(observed["period_start"] or observed["period_end"])
    if records and (has_dimension or has_period):
        observed["resolution_status"] = "DEFINED"
    elif records:
        observed["resolution_status"] = "PARTIAL"

    return observed


def _build_provenance_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize persisted provenance facts without scoring evidence quality."""
    record_count = len(records)
    synchronization_batches = _unique_values(
        [record.get("synchronization_batch") for record in records]
    )
    synchronization_sessions = _unique_values(
        [record.get("synchronization_session") for record in records]
    )
    providers = _unique_values(
        [
            (record.get("provider") or {}).get("provider_name")
            if isinstance(record.get("provider"), Mapping)
            else None
            for record in records
        ]
    )
    provider_accounts = _unique_values(
        [
            (record.get("provider") or {}).get("broker_account_id")
            if isinstance(record.get("provider"), Mapping)
            else None
            for record in records
        ]
    )
    registered_at = _unique_values(
        [record.get("registered_at") for record in records]
    )
    provenance_origins = _unique_values(
        [record.get("evidence_origin") or record.get("origin") for record in records]
    )
    source_engines = _unique_values(
        [
            record.get("source_engine")
            or record.get("engine")
            or record.get("source_system")
            for record in records
        ]
    )

    def explicit_state(*keys: str) -> Any:
        values: list[Any] = []
        for record in records:
            metadata = record.get("metadata") or {}
            if not isinstance(metadata, Mapping):
                metadata = {}
            canonical = record.get("canonical_payload") or {}
            if not isinstance(canonical, Mapping):
                canonical = {}
            provenance = record.get("provenance_payload") or {}
            if not isinstance(provenance, Mapping):
                provenance = {}
            for container in (metadata, provenance, canonical):
                for key in keys:
                    value = container.get(key)
                    if _non_empty(value):
                        values.append(value)
        unique = _unique_values(values)
        if not unique:
            return None
        if len(unique) == 1:
            return unique[0]
        return "MIXED"

    return {
        "provider_names": providers,
        "provider_account_ids": provider_accounts,
        "source_engines": source_engines,
        "evidence_origins": provenance_origins,
        "synchronization_batches": synchronization_batches,
        "synchronization_sessions": synchronization_sessions,
        "registered_at_utc": registered_at,
        "record_count": record_count,
        "payloads_available": any(
            bool(record.get("canonical_payload"))
            or bool(record.get("provenance_payload"))
            for record in records
        ),
        # Deliberately no inferred confidence/quality score.
        "quality_status": "OBSERVED" if records else "NOT_OBSERVED",
        "confidence_status": (
            "NOT_SCORED"
            if records
            else "UNAVAILABLE"
        ),
        "evidence_quality": explicit_state("evidence_quality", "quality", "quality_state"),
        "primary_tier": explicit_state("primary_tier", "evidence_trust_tier", "trust_tier"),
        "freshness_status": explicit_state("freshness_status", "freshness"),
        "reconciliation_status": explicit_state("reconciliation_status", "reconciliation"),
        "generated_at_utc": _serialize_utc_timestamp(datetime.now(timezone.utc)),
    }



def _promote_explicit_numeric_fields(
    serialized: dict[str, Any],
    canonical_payload: Mapping[str, Any],
) -> None:
    """
    Promote explicitly supplied risk/capital numeric fields to the stable
    registry projection.

    Canonical evidence may carry these fields in known typed sections
    (financial/account/risk/margin/capital). The projection searches only those
    bounded containers and never derives a value from an unrelated quantity.
    This deliberately avoids recursively walking large order/position payloads
    for every claim-materialization record.
    """
    aliases: dict[str, tuple[str, ...]] = {
        "buying_power": (
            "buying_power",
            "available_buying_power",
            "buyingPower",
            "availableBuyingPower",
        ),
        "margin_used": (
            "margin_used",
            "used_margin",
            "marginUsed",
            "usedMargin",
        ),
        "free_margin": (
            "free_margin",
            "freeMargin",
        ),
        "margin_level": (
            "margin_level",
            "marginLevel",
        ),
    }

    containers: list[Mapping[str, Any]] = []
    if isinstance(canonical_payload, Mapping):
        containers.append(canonical_payload)
        for key in (
            "financial",
            "account",
            "risk",
            "margin",
            "capital",
            "balance",
            "equity",
            "buying_power",
        ):
            candidate = canonical_payload.get(key)
            if isinstance(candidate, Mapping):
                containers.append(candidate)
            elif isinstance(candidate, (list, tuple)):
                containers.extend(
                    item for item in candidate if isinstance(item, Mapping)
                )

    for container in containers:
        for output_name, names in aliases.items():
            if serialized.get(output_name) is not None:
                continue

            for name in names:
                candidate = container.get(name)
                if candidate is None:
                    continue

                if isinstance(candidate, Mapping):
                    for wrapper in ("value", "amount", "numeric_value"):
                        wrapped = candidate.get(wrapper)
                        if wrapped is not None:
                            candidate = wrapped
                            break

                if candidate is not None and not isinstance(
                    candidate,
                    (Mapping, list, tuple, set),
                ):
                    serialized[output_name] = candidate
                    break




_ADVANCED_LINEAGE_EXACT_KEYS = frozenset({
    "evidence_origin",
    "origin",
    "evidence_acquisition_method",
    "synchronization_method",
    "synchronization_timestamp",
    "synchronization_sequence",
    "institutional_trust_tier",
    "source_engine",
    "engine",
    "source_system",
    "origin_engine",
    "source_node_id",
    "psc_id",
    "institutional_source_connection_id",
    "institutional_source_system_id",
    "institutional_source_record_id",
    "institutional_source_record_type",
    "source_metric_input_evidence_refs",
    "source_metric_source_input_refs",
    "raw_payload_hash",
    "source_native_payload_hash",
})


def _is_advanced_lineage_key(key: Any) -> bool:
    normalized = str(key or "").strip().lower().replace("-", "_")
    compact = normalized.replace("_", "")
    return (
        normalized in _ADVANCED_LINEAGE_EXACT_KEYS
        or "provenance" in compact
        or "lineage" in compact
        or "chainofcustody" in compact
        or compact in {
            "sourcereferences",
            "sourcerefs",
            "sourceinputrefs",
            "inputevidencerefs",
            "parentevidencerefs",
            "evidencerefs",
            "ancestry",
        }
    )


def _without_advanced_lineage(value: Any) -> Any:
    """Recursively remove detailed provenance/reference paths from API output."""
    if isinstance(value, Mapping):
        return {
            str(key): _without_advanced_lineage(item)
            for key, item in value.items()
            if not _is_advanced_lineage_key(key)
        }
    if isinstance(value, list):
        return [_without_advanced_lineage(item) for item in value]
    if isinstance(value, tuple):
        return [_without_advanced_lineage(item) for item in value]
    return value


def _redact_advanced_lineage(record: Mapping[str, Any]) -> dict[str, Any]:
    sanitized = _without_advanced_lineage(record)
    if not isinstance(sanitized, dict):
        sanitized = dict(record)
    # These two payload sections are the canonical detailed lineage surfaces.
    # Preserve the remaining canonical evidence payload and integrity fields.
    sanitized["provenance_payload"] = None
    sanitized["advanced_lineage_available"] = False
    return sanitized


def _serialize_record(
    record: Any,
    *,
    include_advanced_lineage: bool = True,
) -> dict[str, Any]:
    """
    Convert an EvidenceRegistryRecord into a stable API representation.

    Claim materialization receives canonical/provenance payloads from the
    durable registry and flattens the small set of fields required by
    eligibility/TPS. Workspace browsing remains metadata-only.
    """

    provider = record.provider
    metadata = dict(record.metadata or {})

    # The durable Registry record already owns these payload mappings. Extract
    # them from the metadata envelope rather than copying each large mapping a
    # second time before the claim-scoped projection is built.
    canonical_payload_value = metadata.pop(
        "__ttl_canonical_payload",
        None,
    )
    provenance_payload_value = metadata.pop(
        "__ttl_provenance_payload",
        None,
    )
    canonical_payload = (
        canonical_payload_value
        if isinstance(canonical_payload_value, Mapping)
        else {}
    )
    provenance_payload = (
        provenance_payload_value
        if isinstance(provenance_payload_value, Mapping)
        else {}
    )

    canonical_identity = _mapping(canonical_payload.get("identity"))
    canonical_provider = _mapping(canonical_payload.get("provider"))
    instrument = _mapping(canonical_payload.get("instrument"))
    execution = _mapping(canonical_payload.get("execution"))
    financial = _mapping(canonical_payload.get("financial"))
    canonical_provenance = _mapping(canonical_payload.get("provenance"))
    canonical_order = _mapping(canonical_payload.get("order"))
    canonical_position = _mapping(canonical_payload.get("position"))
    canonical_quote = _mapping(canonical_payload.get("quote"))
    canonical_price = _mapping(canonical_payload.get("price"))
    canonical_market_data = _mapping(canonical_payload.get("market_data"))
    canonical_trade = _mapping(canonical_payload.get("trade"))
    canonical_trading = _mapping(canonical_payload.get("trading"))
    canonical_custom_fields = _mapping(canonical_payload.get("custom_fields"))

    evidence_type = (
        record.evidence_type.value
        if hasattr(record.evidence_type, "value")
        else str(record.evidence_type)
    )

    # Existing durable rows may predate provider-reference propagation. The
    # presentation layer therefore resolves the strongest already-persisted
    # provider-native reference without mutating the registry.
    presentation_provider_reference = (
        record.provider_id
        or metadata.get("provider_reference")
        or metadata.get("native_identifier")
    )

    if not _non_empty(presentation_provider_reference):
        type_specific_candidates: tuple[Any, ...]
        normalized_type = evidence_type.strip().upper()
        if normalized_type == "INSTRUMENT":
            type_specific_candidates = (
                instrument.get("instrument_id"),
                instrument.get("security_id"),
                instrument.get("symbol"),
            )
        elif normalized_type == "MARKET_DATA":
            type_specific_candidates = (
                canonical_market_data.get("market_data_id"),
                canonical_market_data.get("instrument_id"),
                canonical_market_data.get("symbol"),
            )
        elif normalized_type == "QUOTE":
            type_specific_candidates = (
                canonical_quote.get("quote_id"),
                canonical_quote.get("instrument_id"),
                canonical_quote.get("symbol"),
            )
        else:
            type_specific_candidates = ()

        for candidate in type_specific_candidates:
            if _non_empty(candidate):
                presentation_provider_reference = candidate
                break

    serialized: dict[str, Any] = {
        "canonical_evidence_id": record.canonical_evidence_id,
        "evidence_type": evidence_type,
        "workspace_id": record.workspace_id,
        "provider_id": record.provider_id,
        "provider_reference": presentation_provider_reference,

        "evidence_hash": record.evidence_hash,
        "evidence_version": record.evidence_version,
        "lifecycle": (
            record.lifecycle.value
            if hasattr(record.lifecycle, "value")
            else str(record.lifecycle)
        ),
        "synchronization_batch": record.synchronization_batch,
        "synchronization_session": record.synchronization_session,
        "registered_at": _serialize_utc_timestamp(record.registered_at),
        "registered_at_utc": _serialize_utc_timestamp(record.registered_at),
        "registered_at_timezone": "UTC",
        "provider": {
            "provider_name": provider.provider_name,
            "provider_platform": provider.provider_platform,
            "broker_server": provider.broker_server,
            "broker_account_id": provider.broker_account_id,
            "broker_account_name": provider.broker_account_name,
            "account_state": provider.account_state,
            "account_currency": provider.account_currency,
            "original_ticket_id": provider.original_ticket_id,
            "original_deal_id": provider.original_deal_id,
            "original_order_id": provider.original_order_id,
            "original_position_id": provider.original_position_id,
            "original_execution_id": provider.original_execution_id,
        },
        "metadata": metadata,
        "canonical_payload": canonical_payload,
        "provenance_payload": provenance_payload,
    }

    # Promote institutional-source classification/lineage into the stable
    # claim-scoped projection. Keep the complete raw payload nested and never
    # recursively flatten arbitrary source values.
    adapter_family = str(
        metadata.get("source_adapter_family") or metadata.get("dispatch_family") or ""
    ).strip().upper()
    if adapter_family == "INSTITUTIONAL_SOURCE_ADAPTER" or str(metadata.get("acquisition_type") or "").upper() == "INSTITUTIONAL_SOURCE":
        for key in (
            "institutional_source_environment",
            "institutional_source_environment_label",
            "institutional_source_environment_classification_version",
            "institutional_profile_id",
            "source_node_id",
            "psc_id",
            "institutional_source_connection_id",
            "institutional_source_system_id",
            "institutional_source_record_id",
            "institutional_source_record_type",
            "institutional_source_schema_version",
            "source_metric_key",
            "source_metric_id",
            "source_metric_value",
            "source_metric_unit",
            "source_metric_currency",
            "source_metric_period_start",
            "source_metric_period_end",
            "source_metric_reported_at",
            "source_metric_producer",
            "source_metric_producer_version",
            "source_metric_methodology_name",
            "source_metric_methodology_version",
            "source_metric_methodology_reference",
            "source_metric_input_basis",
            "source_metric_input_evidence_refs",
            "source_metric_source_input_refs",
            "source_metric_limitations",
            "source_schema_version",
            "raw_payload_hash",
            "source_native_payload_hash",
        ):
            if serialized.get(key) is None and metadata.get(key) is not None:
                serialized[key] = metadata[key]

        institutional_fields = metadata.get("institutional_source_fields")
        if isinstance(institutional_fields, Mapping):
            for key in (
                "entity_id", "fund_id", "vehicle_id", "strategy_id", "portfolio_id",
                "account_id", "instrument_id", "currency", "exposure", "position_exposure",
                "gross_exposure", "net_exposure", "var_99_1d", "stress_loss",
                "risk_limit_id", "limit_value", "breach_id", "breach_value",
                "risk_position_id", "risk_snapshot_id", "observed_at", "effective_at",
            ):
                if serialized.get(key) is None and institutional_fields.get(key) is not None:
                    serialized[key] = institutional_fields[key]

        metric_doc = canonical_custom_fields.get("source_metric")
        if isinstance(metric_doc, Mapping):
            metric_projection = {
                "source_metric_key": "metric_key",
                "source_metric_id": "source_metric_id",
                "source_metric_value": "value",
                "source_metric_unit": "unit",
                "source_metric_currency": "currency",
                "source_metric_producer": "producer",
                "source_metric_producer_version": "producer_version",
                "source_metric_methodology_name": "methodology_name",
                "source_metric_methodology_version": "methodology_version",
                "source_metric_period_start": "period_start",
                "source_metric_period_end": "period_end",
                "source_metric_reported_at": "reported_at",
            }
            for target, source in metric_projection.items():
                if serialized.get(target) is None and metric_doc.get(source) is not None:
                    serialized[target] = metric_doc[source]

    # Canonical identity
    serialized["canonical_evidence_id"] = (
        canonical_identity.get("canonical_evidence_id")
        or serialized["canonical_evidence_id"]
    )
    serialized["evidence_hash"] = (
        canonical_identity.get("evidence_hash")
        or serialized["evidence_hash"]
    )

    # Canonical provider information
    for key in (
        "provider_name",
        "provider_platform",
        "broker_server",
        "broker_account_id",
        "broker_account_name",
        "account_state",
        "account_currency",
    ):
        if canonical_provider.get(key) is not None:
            serialized["provider"][key] = canonical_provider[key]
            serialized[key] = canonical_provider[key]

    # Type-specific canonical payloads. These are explicit projections only;
    # they do not infer or synthesize analytical values.
    for section in (
        canonical_trade,
        canonical_trading,
        canonical_custom_fields,
        canonical_order,
        canonical_position,
        canonical_quote,
        canonical_price,
        canonical_market_data,
    ):
        for key in (
            "id", "order_id", "position_id", "trade_id",
            "status", "state", "order_state", "execution_state", "fill_state",
            "quantity", "qty", "volume", "order_quantity",
            "filled_quantity", "fill_quantity", "filled_qty",
            "executed_quantity", "executed_qty", "filled_volume",
            "price", "execution_price", "fill_price", "entry_price",
            "exit_price", "current_price", "market_price", "close",
            "notional_value", "notional", "market_value", "exposure",
            "profit", "realized_pnl", "gross_pnl", "net_pnl", "net_profit",
            "unrealized_pnl", "unrealized_profit", "floating_pnl",
            "submitted_at", "placed_at", "order_time", "requested_at",
            "completed_at", "filled_at", "cancelled_at", "rejected_at",
            "opened_at", "open_time", "entry_time", "closed_at",
            "close_time", "exit_time", "updated_at", "timestamp",
            "bid", "bid_price", "ask", "ask_price", "quote_time",
            "observed_at", "price_time", "market_interval", "market_volume",
            "benchmark_price", "reference_price", "expected_price",
            "benchmark_return", "benchmark_period_return", "benchmark_symbol",
            "benchmark", "reference_symbol", "entry_timing_score", "timing_score",
            "source_metric_key", "source_metric_id", "source_metric_value", "source_metric_unit",
            "source_metric_currency", "source_metric_producer", "source_metric_producer_version",
            "source_metric_methodology_name", "source_metric_methodology_version",
            "source_metric_period_start", "source_metric_period_end", "source_metric_reported_at",
            "source_environment", "institutional_source_environment", "institutional_source_environment_label",
            "entity_id", "fund_id", "vehicle_id", "portfolio_id", "account_id",
            "gross_exposure", "net_exposure", "var_99_1d", "stress_loss", "limit_value", "breach_value",
            "spread_at_execution", "execution_spread", "spread",
            "slippage", "execution_latency_ms", "latency_ms", "execution_latency",
            "execution_cost", "cost", "commission", "fees", "fee",
            "side", "direction", "trade_direction", "strategy_tag",
            "strategy", "strategy_id",
        ):
            if serialized.get(key) is None and section.get(key) is not None:
                serialized[key] = section[key]

    # Instrument information
    for key in (
        "symbol",
        "asset_class",
        "exchange",
        "market",
        "contract_size",
        "point_size",
    ):
        if instrument.get(key) is not None:
            serialized[key] = instrument[key]

    # Execution information
    for key in (
        "ticket_id",
        "order_id",
        "deal_id",
        "position_id",
        "execution_id",
        "trade_id",
        "side",
        "volume",
        "entry_price",
        "exit_price",
        "executed_at",
    ):
        if execution.get(key) is not None:
            serialized[key] = execution[key]

    # Financial information. TPS consumes profit fields at the top level.
    profit = _payload_value(
        financial,
        "profit",
        "net_profit",
        "net_pnl",
    )
    if profit is None:
        profit = _payload_value(
            canonical_trading,
            "profit",
            "net_profit",
            "net_pnl",
            "realized_pnl",
        )
    if profit is None:
        profit = _payload_value(
            canonical_trade,
            "profit",
            "net_profit",
            "net_pnl",
            "realized_pnl",
        )
    if profit is None:
        profit = _payload_value(
            canonical_custom_fields,
            "profit",
            "net_profit",
            "net_pnl",
            "realized_pnl",
        )
    if profit is not None:
        serialized["profit"] = profit
        serialized["net_profit"] = profit
        serialized["net_pnl"] = profit

    for key in (
        "commission",
        "swap",
        "fees",
        "balance",
        "equity",
        "currency",
        "account_currency",
        "financial_currency",
        "buying_power",
        "available_buying_power",
        "available",
        "available_balance",
        "margin",
        "margin_used",
        "used_margin",
        "free_margin",
        "margin_level",
    ):
        if financial.get(key) is not None:
            serialized[key] = financial[key]

    # Explicit risk/capital fields may live in a different canonical typed
    # section depending on acquisition source. Promote exact supplied values
    # without deriving or fabricating them.
    _promote_explicit_numeric_fields(
        serialized,
        canonical_payload,
    )

    if serialized.get("currency") is None and metadata.get("account_currency") is not None:
        serialized["currency"] = metadata["account_currency"]

    # Provenance fields are claim-eligibility inputs where present.
    merged_provenance: dict[str, Any] = {}
    merged_provenance.update(provenance_payload)
    merged_provenance.update(canonical_provenance)

    for key in (
        "evidence_origin",
        "origin",
        "evidence_acquisition_method",
        "synchronization_method",
        "synchronization_timestamp",
        "institutional_trust_tier",
        "source_engine",
        "engine",
        "source_system",
        "origin_engine",
        "timestamp",
        "event_time",
        "trade_time",
        "execution_time",
        "opened_at",
        "created_at",
        "occurred_at",
        "snapshot_time",
        "recorded_at",
        "updated_at",
    ):
        if merged_provenance.get(key) is not None:
            serialized[key] = merged_provenance[key]

    # Never invent a source engine. Preserve only what the durable evidence
    # record actually contains.
    for key in (
        "source_engine",
        "engine",
        "source_system",
        "origin_engine",
        "evidence_origin",
        "origin",
        "timestamp",
        "event_time",
        "trade_time",
        "execution_time",
        "opened_at",
        "created_at",
        "occurred_at",
        "snapshot_time",
        "recorded_at",
        "updated_at",
    ):
        if serialized.get(key) is None and metadata.get(key) is not None:
            serialized[key] = metadata[key]

    if serialized.get("timestamp") is None:
        serialized["timestamp"] = (
            serialized.get("executed_at")
            or serialized.get("opened_at")
            or serialized.get("created_at")
            or serialized.get("synchronization_timestamp")
        )

    if include_advanced_lineage:
        return serialized
    return _redact_advanced_lineage(serialized)

def _all_workspace_records(
    workspace_id: int,
) -> list[Any]:
    """
    Collect durable V2 registry records for a workspace.

    This helper is intentionally workspace-wide and is used only by the
    registry browsing/search surfaces. Claim materialization MUST use
    ``_claim_workspace_records`` below so the claim never hydrates the full
    workspace registry into application memory.
    """

    return (
        database_evidence_registry_persistence
        .workspace_records(
            workspace_id
        )
    )


def _expand_evidence_type_query_variants(
    evidence_types: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...]:
    """
    Expand semantic Registry evidence types into bounded storage-name variants.

    Claim contracts use canonical semantic names while persisted collection
    names may use plural forms. This helper only widens the exact type query;
    claim eligibility remains responsible for semantic matching.
    """
    normalized = {
        str(value).strip().upper()
        for value in (evidence_types or ())
        if str(value).strip()
    }
    variants = set(normalized)

    for evidence_type in normalized:
        if evidence_type.endswith("Y") and len(evidence_type) > 1:
            variants.add(evidence_type[:-1] + "IES")
        elif evidence_type.endswith(("S", "X", "Z", "CH", "SH")):
            variants.add(evidence_type + "ES")
        else:
            variants.add(evidence_type + "S")

    return tuple(sorted(variants))


def _claim_workspace_records(
    workspace_id: int,
    *,
    required_evidence_types: list[str] | tuple[str, ...] | None = None,
    registered_at_start: datetime | None = None,
    registered_at_end: datetime | None = None,
    preserve_order: bool = True,
    account_scope_filter: Mapping[str, Any] | None = None,
) -> list[Any]:
    """
    Collect only the evidence classes required by one claim type.

    This is the critical performance and isolation boundary for UCS V2
    materialization: the claim path must never load unrelated workspace
    evidence merely to discard it later in the eligibility resolver.
    """

    normalized_types = sorted(
        {
            str(value).strip().upper()
            for value in (required_evidence_types or ())
            if str(value).strip()
        }
    )

    if not normalized_types:
        return []

    # The canonical claim matrix uses semantic evidence names (usually
    # singular), while durable Registry collections may expose plural names.
    query_types = _expand_evidence_type_query_variants(normalized_types)

    import inspect

    loader = database_evidence_registry_persistence.workspace_records
    parameters = inspect.signature(loader).parameters

    kwargs: dict[str, Any] = {
        "evidence_types": list(query_types),
    }

    # Payload hydration is explicitly limited to claim materialization.
    # Browsing/search surfaces keep using the lightweight registry projection.
    if "include_payload" in parameters:
        kwargs["include_payload"] = True
    if "preserve_order" in parameters:
        kwargs["preserve_order"] = preserve_order
    if account_scope_filter is not None:
        if "account_scope_filter" not in parameters and not any(
            parameter.kind is inspect.Parameter.VAR_KEYWORD
            for parameter in parameters.values()
        ):
            raise RuntimeError(
                "Evidence Registry persistence does not support required canonical account-scope filtering."
            )
        kwargs["account_scope_filter"] = dict(account_scope_filter)

    # A defined claim period is a mandatory retrieval boundary. Do not silently
    # fall back to a workspace-wide temporal scan if a persistence adapter has
    # not implemented the bounded query contract.
    accepts_var_kwargs = any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    )
    for name, bound in (
        ("registered_at_start", registered_at_start),
        ("registered_at_end", registered_at_end),
    ):
        if bound is None:
            continue
        if name not in parameters and not accepts_var_kwargs:
            raise RuntimeError(
                f"Evidence Registry persistence does not support required claim-scope filter: {name}."
            )
        kwargs[name] = bound

    started = perf_counter()
    records = loader(
        workspace_id,
        **kwargs,
    )
    elapsed = perf_counter() - started
    print(
        "[UCS DEBUG][REGISTRY][CLAIM_FETCH]",
        {
            "workspace_id": workspace_id,
            "requested_type_count": len(normalized_types),
            "query_variant_count": len(query_types),
            "query_type_values": list(query_types),
            "returned_record_count": len(records),
            "include_payload": kwargs.get("include_payload", False),
            "registered_at_start": (registered_at_start.isoformat() if registered_at_start else None),
            "registered_at_end": (registered_at_end.isoformat() if registered_at_end else None),
            "preserve_order": preserve_order,
            "account_scope_status": (
                account_scope_filter.get("status")
                if account_scope_filter is not None else "NOT_APPLICABLE"
            ),
            "account_scope_reason": (
                account_scope_filter.get("reason")
                if account_scope_filter is not None else None
            ),
            "elapsed_seconds": round(elapsed, 6),
        },
        flush=True,
    )
    return records


def get_v2_evidence_registry(
    workspace_id: int,
) -> list[dict[str, Any]]:
    """
    Return all V2 evidence registry records for a workspace.
    """

    records = _all_workspace_records(workspace_id)

    records.sort(
        key=lambda record: record.registered_at,
        reverse=True,
    )

    return [
        _serialize_record(record)
        for record in records
    ]


def _iter_claim_workspace_records(
    workspace_id: int,
    *,
    required_evidence_types: list[str] | tuple[str, ...],
    registered_at_start: datetime | None = None,
    registered_at_end: datetime | None = None,
    preserve_order: bool = True,
    account_scope_filter: Mapping[str, Any] | None = None,
) -> Iterator[Any]:
    """Yield bounded claim Registry records where the adapter supports it.

    The production SQLAlchemy adapter streams one keyset page at a time. Older
    test adapters and alternate implementations retain the list-based fallback.
    All paths preserve the same canonical type and ClaimScope query boundaries.
    """
    normalized_types = sorted(
        {str(value).strip().upper() for value in required_evidence_types if str(value).strip()}
    )
    query_types = _expand_evidence_type_query_variants(normalized_types)
    iterator_loader = getattr(database_evidence_registry_persistence, "iter_claim_workspace_records", None)
    if callable(iterator_loader):
        iterator_kwargs: dict[str, Any] = {
            "evidence_types": list(query_types),
            "include_payload": True,
            "registered_at_start": registered_at_start,
            "registered_at_end": registered_at_end,
            "batch_size": 100,
        }
        if account_scope_filter is not None:
            iterator_parameters = inspect.signature(iterator_loader).parameters
            accepts_var_kwargs = any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD
                for parameter in iterator_parameters.values()
            )
            if "account_scope_filter" not in iterator_parameters and not accepts_var_kwargs:
                raise RuntimeError(
                    "Evidence Registry iterator does not support canonical account-scope filtering."
                )
            iterator_kwargs["account_scope_filter"] = dict(account_scope_filter)
        yield from iterator_loader(workspace_id, **iterator_kwargs)
        return

    # Compatibility fallback for persistence adapters that implement only
    # the existing list-returning contract. Sort before yielding so output
    # ordering remains identical to the streamed production path.
    fallback_records = _claim_workspace_records(
        workspace_id,
        required_evidence_types=normalized_types,
        registered_at_start=registered_at_start,
        registered_at_end=registered_at_end,
        preserve_order=preserve_order,
        account_scope_filter=account_scope_filter,
    )
    fallback_records.sort(
        key=lambda record: record.registered_at or datetime.min,
        reverse=True,
    )
    yield from fallback_records

def _project_claim_registry_records(
    records: Iterable[Any],
) -> tuple[
    list[dict[str, Any]],
    dict[str, list[dict[str, Any]]],
    dict[str, int],
    dict[str, int],
    int,
]:
    """Serialize claim Registry rows without retaining overlapping payload copies.

    The flat records response and type-grouped evidence response retain their
    existing, distinct top-level field contracts. The grouped projection makes
    only a shallow dictionary copy; nested canonical/provenance payloads remain
    shared. A one-record-at-a-time iterator prevents the full hydrated domain
    population from coexisting with the serialized payload population.

    Duplicate canonical identities remain visible in the flat compatibility
    list and are excluded only from the deduplicated evidence projection.
    """
    record_count = 0
    serialized_records: list[dict[str, Any]] = []
    evidence_by_type: dict[str, list[dict[str, Any]]] = {}
    raw_evidence_type_counts: dict[str, int] = {}
    semantic_evidence_type_counts: dict[str, int] = {}
    seen_canonical_ids: set[tuple[str, str]] = set()

    for source_record in records:
        serialized_record = _serialize_record(source_record)
        # The source domain record falls out of scope on the next iteration;
        # no workspace-sized domain-record list is retained by this projection.
        record_count += 1
        serialized_records.append(serialized_record)
        del source_record

        raw_evidence_type = str(serialized_record.get("evidence_type", "")).upper()
        semantic_evidence_type = canonical_evidence_type(raw_evidence_type)
        raw_evidence_type_counts[raw_evidence_type] = (
            raw_evidence_type_counts.get(raw_evidence_type, 0) + 1
        )

        canonical_id = str(
            serialized_record.get("canonical_evidence_id")
            or serialized_record.get("evidence_id")
            or serialized_record.get("id")
            or ""
        ).strip()
        dedupe_key = (semantic_evidence_type, canonical_id) if canonical_id else ()
        if dedupe_key and dedupe_key in seen_canonical_ids:
            continue
        if dedupe_key:
            seen_canonical_ids.add(dedupe_key)

        # Keep the flat and grouped compatibility surfaces as separate
        # top-level mappings: callers may annotate either view independently.
        # Their nested canonical/provenance payloads remain shared, avoiding
        # duplication of the larger evidence object graphs.
        projected_record = dict(serialized_record)
        projected_record["registry_evidence_type"] = raw_evidence_type
        projected_record["semantic_evidence_type"] = semantic_evidence_type
        semantic_evidence_type_counts[semantic_evidence_type] = (
            semantic_evidence_type_counts.get(semantic_evidence_type, 0) + 1
        )
        evidence_by_type.setdefault(semantic_evidence_type, []).append(projected_record)

    return (
        serialized_records,
        evidence_by_type,
        raw_evidence_type_counts,
        semantic_evidence_type_counts,
        record_count,
    )

def get_v2_claim_registry_context(
    workspace_id: int,
    *,
    source_snapshot_id: str | None = None,
    claim_id: int | None = None,
    claim_type: Any | None = None,
    scope: Any | None = None,
    required_evidence_types: list[str] | tuple[str, ...] | None = None,
    evidence_types: list[str] | tuple[str, ...] | None = None,
    preserve_order: bool = True,
    account_scope_filter: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Return the canonical V2 Evidence Registry context for one claim.

    The registry remains read-only and does not perform claim eligibility,
    TPS calculation, or TVS verification. It enforces the materialization
    query boundary by retrieving only the evidence classes required by the
    requested claim. ClaimScope periods describe the underlying evidence
    observation window, not when a record was registered. Temporal matching
    therefore remains downstream in ``evidence_eligibility``; registered_at
    is retained as provenance and is never used as a substitute event time.

    ``required_evidence_types`` is the canonical argument. ``evidence_types``
    is accepted as a compatibility alias for older callers.
    """

    # Include registry retrieval, streaming serialization, and projection in the
    # context timing metric. This timer must start before the iterator is consumed.
    context_profile_started = perf_counter()

    requested_types = (
        required_evidence_types
        if required_evidence_types is not None
        else evidence_types
    )

    normalized_types = sorted(
        {
            str(value).strip().upper()
            for value in (requested_types or ())
            if str(value).strip()
        }
    )

    # Claim materialization is never allowed to silently fall back to a
    # workspace-wide registry scan. The materializer supplies these types from
    # CLAIM_EVIDENCE_MATRIX, so an empty set is a contract error rather than a
    # reason to hydrate the entire workspace.
    if not normalized_types:
        raise ValueError(
            "Claim registry context requires at least one canonical "
            "required_evidence_type."
        )

    # Do not use ClaimScope.period_start/period_end as Registry registered_at
    # filters. registered_at is ingestion/registration time; evidence observed
    # inside the claim period may have been registered before or after it.
    # The evidence eligibility resolver applies the authored temporal window to
    # the actual evidence event timestamps after this type-bounded, streamed read.
    registered_at_start = None
    registered_at_end = None

    record_iterator = _iter_claim_workspace_records(
        workspace_id,
        required_evidence_types=normalized_types,
        registered_at_start=registered_at_start,
        registered_at_end=registered_at_end,
        preserve_order=preserve_order,
        account_scope_filter=account_scope_filter,
    )
    stream_metrics = {"fetch_seconds": 0.0}

    def _timed_record_stream() -> Iterator[Any]:
        previous = perf_counter()
        try:
            for record in record_iterator:
                current = perf_counter()
                stream_metrics["fetch_seconds"] += current - previous
                yield record
                # The consumer serializes the yielded record between these
                # points; exclude that work from persistence/hydration time.
                previous = perf_counter()
        finally:
            close = getattr(record_iterator, "close", None)
            if callable(close):
                close()

    # The production persistence iterator pages and yields each domain record.
    # Projection serializes it immediately, so the service never holds the
    # complete ORM/domain population in parallel with serialized payloads.
    serialization_started = perf_counter()
    (
        serialized_records,
        evidence_by_type,
        raw_evidence_type_counts,
        semantic_evidence_type_counts,
        record_count,
    ) = _project_claim_registry_records(_timed_record_stream())
    serialization_elapsed = perf_counter() - serialization_started
    registry_fetch_elapsed = stream_metrics["fetch_seconds"]
    sort_elapsed = 0.0

    projection_started = perf_counter()

    canonical_records = [
        record
        for collection in evidence_by_type.values()
        for record in collection
    ]

    provider_counts: dict[str, int] = {}

    for record in canonical_records:
        provider = record.get(
            "provider",
            {},
        )

        provider_name = str(
            provider.get(
                "provider_name",
                "UNKNOWN",
            )
        )

        provider_counts[provider_name] = (
            provider_counts.get(
                provider_name,
                0,
            )
            + 1
        )

    evidence_projection_elapsed = perf_counter() - projection_started

    claim_type_value = getattr(claim_type, "value", claim_type)
    claim_type_value = (
        str(claim_type_value).upper()
        if claim_type_value is not None
        else None
    )

    source_id = source_snapshot_id
    if not source_id:
        claim_segment = (
            f":claim-{claim_id}"
            if claim_id is not None
            else ""
        )
        type_segment = (
            f":type-{claim_type_value}"
            if claim_type_value
            else ""
        )
        source_id = (
            f"registry-workspace-{workspace_id}"
            f"{claim_segment}{type_segment}"
        )

    scope_metadata = scope if isinstance(scope, dict) else None
    if scope_metadata is None and scope is not None:
        scope_metadata = {
            "period_start": getattr(scope, "period_start", None),
            "period_end": getattr(scope, "period_end", None),
            "entity_ids": list(getattr(scope, "entity_ids", ()) or ()),
            "account_ids": list(getattr(scope, "account_ids", ()) or ()),
            "member_ids": list(getattr(scope, "member_ids", ()) or ()),
            "asset_classes": list(getattr(scope, "asset_classes", ()) or ()),
            "symbols": list(getattr(scope, "symbols", ()) or ()),
            "strategies": list(getattr(scope, "strategies", ()) or ()),
            "currencies": list(getattr(scope, "currencies", ()) or ()),
            "jurisdictions": list(getattr(scope, "jurisdictions", ()) or ()),
            "aggregation_level": getattr(scope, "aggregation_level", None),
            "source_ids": list(getattr(scope, "source_ids", ()) or ()),
        }

    summary_started = perf_counter()
    provenance_summary = _build_provenance_summary(canonical_records)
    explicit_reconciliation_status = provenance_summary.get("reconciliation_status")
    reconciliation_context = (
        {
            "status": explicit_reconciliation_status,
            "reconciliation_status": explicit_reconciliation_status,
            "source": "EVIDENCE_REGISTRY_V2_PROVENANCE",
        }
        if explicit_reconciliation_status is not None
        else {}
    )

    summary_elapsed = perf_counter() - summary_started

    observed_scope_started = perf_counter()
    observed_scope = _build_observed_scope(canonical_records)
    observed_scope_elapsed = perf_counter() - observed_scope_started

    context_total_elapsed = perf_counter() - context_profile_started
    print(
        "[UCS DEBUG][REGISTRY][CLAIM_CONTEXT_PROFILE]",
        {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "claim_type": claim_type_value,
            "record_count": record_count,
            "serialized_record_count": len(serialized_records),
            "registry_fetch_seconds": round(registry_fetch_elapsed, 6),
            "sort_seconds": round(sort_elapsed, 6),
            "serialization_seconds": round(serialization_elapsed, 6),
            "evidence_projection_seconds": round(evidence_projection_elapsed, 6),
            "summary_seconds": round(summary_elapsed, 6),
            "observed_scope_seconds": round(observed_scope_elapsed, 6),
            "total_seconds": round(context_total_elapsed, 6),
        },
        flush=True,
    )

    return {
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "claim_type": claim_type_value,
        "source_snapshot_id": source_id,
        "evidence": evidence_by_type,
        "records": serialized_records,
        "evidence_profile": {
            "total_objects": len(canonical_records),
            "providers": provider_counts,
            "evidence_types": {
                evidence_type: len(items)
                for evidence_type, items
                in evidence_by_type.items()
            },
            "raw_evidence_type_counts": dict(sorted(raw_evidence_type_counts.items())),
            "semantic_evidence_type_counts": dict(sorted(semantic_evidence_type_counts.items())),
            "required_evidence_types": tuple(canonical_evidence_type(value) for value in normalized_types),
            "claim_scoped": True,
            "account_scope_filter": (
                {
                    "status": account_scope_filter.get("status"),
                    "reason": account_scope_filter.get("reason"),
                    "workspace_account_count": len(account_scope_filter.get("workspace_account_ids") or ()),
                    "account_source_filters": tuple(
                        {
                            "workspace_account_id": item.get("workspace_account_id"),
                            "broker_account_id": item.get("broker_account_id"),
                            "provider_source_context_ids": tuple(item.get("provider_source_context_ids") or ()),
                            "provider_connection_ids": tuple(item.get("provider_connection_ids") or ()),
                        }
                        for item in (account_scope_filter.get("account_source_filters") or ())
                        if isinstance(item, Mapping)
                    ),
                }
                if account_scope_filter is not None else {"status": "NOT_APPLICABLE"}
            ),
            "reconciliation_status": explicit_reconciliation_status,
        },
        "observed_scope": observed_scope,
        "provenance": provenance_summary,
        "reconciliation_context": reconciliation_context,
        "metadata": {
            "source": "EVIDENCE_REGISTRY_V2",
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "claim_type": claim_type_value,
            "required_evidence_types": tuple(normalized_types),
            "declared_scope": scope_metadata,
            "query_mode": "CLAIM_SCOPED_EVIDENCE_TYPES",
            "temporal_scope_enforcement": (
                "DOWNSTREAM_EVIDENCE_EVENT_TIME"
                if scope_metadata
                and (scope_metadata.get("period_start") or scope_metadata.get("period_end"))
                else "DOWNSTREAM_CLAIM_SCOPE_MATCHING"
            ),
            "registered_at_used_as_event_time": False,
            "account_scope_filter": (
                {
                    "status": account_scope_filter.get("status"),
                    "reason": account_scope_filter.get("reason"),
                    "workspace_account_count": len(account_scope_filter.get("workspace_account_ids") or ()),
                    "broker_account_ids": tuple(account_scope_filter.get("broker_account_ids") or ()),
                    "provider_source_context_ids": tuple(account_scope_filter.get("provider_source_context_ids") or ()),
                    "provider_connection_ids": tuple(account_scope_filter.get("provider_connection_ids") or ()),
                    "account_source_filters": tuple(
                        {
                            "workspace_account_id": item.get("workspace_account_id"),
                            "broker_account_id": item.get("broker_account_id"),
                            "provider_source_context_ids": tuple(item.get("provider_source_context_ids") or ()),
                            "provider_connection_ids": tuple(item.get("provider_connection_ids") or ()),
                        }
                        for item in (account_scope_filter.get("account_source_filters") or ())
                        if isinstance(item, Mapping)
                    ),
                }
                if account_scope_filter is not None else {"status": "NOT_APPLICABLE"}
            ),
            "observed_scope_source": "MATERIALIZED_REGISTRY_RECORDS",
            "reconciliation_status": explicit_reconciliation_status,
        },
    }


def get_v2_evidence_registry_page(
    workspace_id: int,
    *,
    page: int = 1,
    page_size: int = 50,
    evidence_type: str | None = None,
    evidence_types: list[str] | None = None,
    provider_name: str | None = None,
    lifecycle: str | None = None,
    evidence_class: str | None = None,
    include_advanced_lineage: bool = True,
) -> dict[str, Any]:
    """
    Return one paginated page of V2 evidence registry records with
    workspace-scoped canonical Registry filters.
    """

    page = max(page, 1)
    page_size = min(
        max(page_size, 1),
        50,
    )

    normalized_evidence_type = (
        evidence_type.strip().upper()
        if evidence_type
        else None
    )

    normalized_evidence_types = (
        [
            value.strip().upper()
            for value in evidence_types
            if value and value.strip()
        ]
        if evidence_types
        else None
    )
    normalized_provider_name = provider_name.strip() if provider_name and provider_name.strip() else None
    normalized_lifecycle = lifecycle.strip().upper() if lifecycle and lifecycle.strip() else None
    normalized_evidence_class = evidence_class.strip().upper() if evidence_class and evidence_class.strip() else None

    total_records = (
        database_evidence_registry_persistence
        .workspace_count(
            workspace_id,
            evidence_type=normalized_evidence_type,
            evidence_types=normalized_evidence_types,
            provider_name=normalized_provider_name,
            lifecycle=normalized_lifecycle,
            evidence_class=normalized_evidence_class,
        )
    )

    offset = (
        (page - 1)
        * page_size
    )

    records = (
        database_evidence_registry_persistence
        .workspace_records_page(
            workspace_id,
            offset=offset,
            limit=page_size,
            evidence_type=normalized_evidence_type,
            evidence_types=normalized_evidence_types,
            provider_name=normalized_provider_name,
            lifecycle=normalized_lifecycle,
            evidence_class=normalized_evidence_class,
        )
    )

    total_pages = (
        ceil(total_records / page_size)
        if total_records
        else 0
    )

    return {
        "workspace_id": workspace_id,
        "evidence_type": normalized_evidence_type,
        "evidence_types": normalized_evidence_types,
        "filters": {
            "evidence_type": normalized_evidence_type,
            "provider_name": normalized_provider_name,
            "lifecycle": normalized_lifecycle,
            "evidence_class": normalized_evidence_class,
        },
        "records": [
            _serialize_record(
                record,
                include_advanced_lineage=include_advanced_lineage,
            )
            for record in records
        ],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total_records": total_records,
            "total_pages": total_pages,
            "has_previous": page > 1,
            "has_next": page < total_pages,
        },
    }


def get_v2_evidence_packages_page(
    workspace_id: int,
    *,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:

    page = max(page, 1)

    page_size = min(
        max(page_size, 1),
        50,
    )

    total_packages = (
        database_evidence_registry_persistence
        .workspace_package_count(
            workspace_id
        )
    )

    offset = (
        (page - 1)
        * page_size
    )

    packages = (
        database_evidence_registry_persistence
        .workspace_packages_page(
            workspace_id,
            offset=offset,
            limit=page_size,
        )
    )

    total_pages = (
        ceil(
            total_packages
            / page_size
        )
        if total_packages
        else 0
    )

    return {
        "workspace_id": workspace_id,
        "packages": packages,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total_packages": total_packages,
            "total_pages": total_pages,
            "has_previous": page > 1,
            "has_next": page < total_pages,
        },
    }


def get_v2_evidence_registry_summary(
    workspace_id: int,
) -> dict[str, Any]:
    """
    Return summary information for the V2 evidence registry.

    Aggregation is performed directly in PostgreSQL so the API does not
    materialize the entire workspace registry into Python.
    """

    summary = (
        database_evidence_registry_persistence
        .workspace_summary(
            workspace_id
        )
    )

    return {
        "workspace_id": workspace_id,
        "total_records": summary["total_records"],
        "lifecycle_counts": summary["lifecycle_counts"],
        "provider_counts": summary["provider_counts"],
        "evidence_type_counts": summary["evidence_type_counts"],
    }


def get_v2_evidence_record(
    workspace_id: int,
    canonical_evidence_id: str,
    *,
    include_advanced_lineage: bool = True,
) -> dict[str, Any] | None:
    """
    Return one complete durable V2 evidence record.

    This is intentionally a direct primary-key/workspace lookup and
    does not materialize the entire workspace registry.
    """

    record = (
        database_evidence_registry_persistence
        .get_detail(
            workspace_id,
            canonical_evidence_id,
        )
    )
    if record is None:
        return None
    if include_advanced_lineage:
        return record
    return _redact_advanced_lineage(record)


def search_v2_evidence_registry_page(
    workspace_id: int,
    query: str,
    *,
    page: int = 1,
    page_size: int = 50,
    evidence_type: str | None = None,
    provider_name: str | None = None,
    lifecycle: str | None = None,
    evidence_class: str | None = None,
    include_advanced_lineage: bool = True,
) -> dict[str, Any]:
    """Return a bounded search page over one workspace's canonical Registry.

    Database persistence streams only search candidates and defers canonical
    and provenance payload columns. The service applies the same advanced-lineage
    redaction before matching metadata so hidden lineage cannot affect results.
    """
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")

    normalized_query = str(query or "").strip()
    if len(normalized_query) > 200:
        raise ValueError("Registry search query must be 200 characters or fewer.")

    page = max(int(page), 1)
    page_size = min(max(int(page_size), 1), 50)
    normalized_type = evidence_type.strip().upper() if evidence_type and evidence_type.strip() else None
    normalized_provider = provider_name.strip() if provider_name and provider_name.strip() else None
    normalized_lifecycle = lifecycle.strip().upper() if lifecycle and lifecycle.strip() else None
    normalized_class = evidence_class.strip().upper() if evidence_class and evidence_class.strip() else None

    if not normalized_query:
        page_result = get_v2_evidence_registry_page(
            workspace_id,
            page=page,
            page_size=page_size,
            evidence_type=normalized_type,
            provider_name=normalized_provider,
            lifecycle=normalized_lifecycle,
            evidence_class=normalized_class,
            include_advanced_lineage=include_advanced_lineage,
        )
        return {
            "workspace_id": workspace_id,
            "query": normalized_query,
            "filters": page_result["filters"],
            "results": page_result["records"],
            "pagination": page_result["pagination"],
        }

    offset = (page - 1) * page_size
    total_matches = 0
    page_results: list[dict[str, Any]] = []
    query_lower = normalized_query.lower()

    candidates = database_evidence_registry_persistence.workspace_search_candidates(
        workspace_id,
        normalized_query,
        evidence_type=normalized_type,
        provider_name=normalized_provider,
        lifecycle=normalized_lifecycle,
        evidence_class=normalized_class,
    )
    for record in candidates:
        # Persistence must scope candidates, and the service independently
        # fails closed if any adapter ever returns a cross-workspace row.
        if record.workspace_id != workspace_id:
            continue
        provider = record.provider
        searchable_values = [
            record.canonical_evidence_id,
            record.evidence_type.value if hasattr(record.evidence_type, "value") else str(record.evidence_type),
            record.evidence_hash,
            record.provider_id,
            record.synchronization_batch,
            record.synchronization_session,
            provider.provider_name,
            provider.provider_platform,
            provider.broker_server,
            provider.broker_account_id,
            provider.broker_account_name,
            provider.account_state,
            provider.account_currency,
            provider.original_ticket_id,
            provider.original_deal_id,
            provider.original_order_id,
            provider.original_position_id,
            provider.original_execution_id,
        ]
        searchable_metadata = record.metadata or {}
        if not include_advanced_lineage:
            searchable_metadata = _without_advanced_lineage(searchable_metadata)
        searchable_values.extend(
            str(value) for value in searchable_metadata.values() if value is not None
        )
        if not any(query_lower in str(value).lower() for value in searchable_values if value is not None):
            continue

        if offset <= total_matches < offset + page_size:
            page_results.append(
                _serialize_record(record, include_advanced_lineage=include_advanced_lineage)
            )
        total_matches += 1

    total_pages = ceil(total_matches / page_size) if total_matches else 0
    return {
        "workspace_id": workspace_id,
        "query": normalized_query,
        "filters": {
            "evidence_type": normalized_type,
            "provider_name": normalized_provider,
            "lifecycle": normalized_lifecycle,
            "evidence_class": normalized_class,
        },
        "results": page_results,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total_records": total_matches,
            "total_pages": total_pages,
            "has_previous": page > 1,
            "has_next": page < total_pages,
        },
    }


def search_v2_evidence_registry(
    workspace_id: int,
    query: str,
    *,
    include_advanced_lineage: bool = True,
) -> list[dict[str, Any]]:
    """
    Search V2 registry records using institutional identity fields
    and registry metadata.
    """

    normalized_query = query.strip().lower()

    if not normalized_query:
        records = get_v2_evidence_registry(workspace_id)
        if include_advanced_lineage:
            return records
        return [_redact_advanced_lineage(record) for record in records]

    matches: list[dict[str, Any]] = []

    for record in _all_workspace_records(workspace_id):
        provider = record.provider

        searchable_values = [
            record.canonical_evidence_id,
            record.evidence_type.value
            if hasattr(record.evidence_type, "value")
            else str(record.evidence_type),
            record.evidence_hash,
            record.provider_id,
            record.synchronization_batch,
            record.synchronization_session,
            provider.provider_name,
            provider.provider_platform,
            provider.broker_server,
            provider.broker_account_id,
            provider.broker_account_name,
            provider.account_state,
            provider.account_currency,
            provider.original_ticket_id,
            provider.original_deal_id,
            provider.original_order_id,
            provider.original_position_id,
            provider.original_execution_id,
        ]

        searchable_metadata = record.metadata or {}
        if not include_advanced_lineage:
            searchable_metadata = _without_advanced_lineage(searchable_metadata)
        searchable_values.extend(
            str(value)
            for value in searchable_metadata.values()
            if value is not None
        )

        found = any(
            normalized_query in str(value).lower()
            for value in searchable_values
            if value is not None
        )

        if found:
            matches.append(
                _serialize_record(
                    record,
                    include_advanced_lineage=include_advanced_lineage,
                )
            )

    matches.sort(
        key=lambda item: item["registered_at"] or "",
        reverse=True,
    )

    return matches


__all__ = [
    "get_v2_evidence_registry",
    "get_v2_evidence_registry_page",
    "get_v2_evidence_packages_page",
    "get_v2_evidence_registry_summary",
    "get_v2_evidence_record",
    "search_v2_evidence_registry",
    "search_v2_evidence_registry_page",
    "get_v2_claim_registry_context",
]
