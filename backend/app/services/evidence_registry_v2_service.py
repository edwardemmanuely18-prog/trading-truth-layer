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

from datetime import datetime, timezone
from math import ceil
from typing import Any, Mapping

from app.services.evidence_registry_v2.persistence.database import (
    database_evidence_registry_persistence,
)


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
        "evidence_count": len(records),
        "source_count": 0,
        "resolution_status": "UNSET",
        "scope_notes": None,
        "generated_at": None,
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
            observed["evidence_types"] + [record.get("evidence_type")]
        )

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

    return {
        "provider_names": providers,
        "provider_account_ids": provider_accounts,
        "source_engines": source_engines,
        "evidence_origins": provenance_origins,
        "synchronization_batches": synchronization_batches,
        "synchronization_sessions": synchronization_sessions,
        "registered_at_utc": registered_at,
        "record_count": len(records),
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
    }


def _serialize_record(record: Any) -> dict[str, Any]:
    """
    Convert an EvidenceRegistryRecord into a stable API representation.

    Claim materialization receives canonical/provenance payloads from the
    durable registry and flattens the small set of fields required by
    eligibility/TPS. Workspace browsing remains metadata-only.
    """

    provider = record.provider
    metadata = dict(record.metadata or {})

    canonical_payload = _mapping(
        metadata.pop("__ttl_canonical_payload", None)
    )
    provenance_payload = _mapping(
        metadata.pop("__ttl_provenance_payload", None)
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

    evidence_type = (
        record.evidence_type.value
        if hasattr(record.evidence_type, "value")
        else str(record.evidence_type)
    )

    serialized: dict[str, Any] = {
        "canonical_evidence_id": record.canonical_evidence_id,
        "evidence_type": evidence_type,
        "workspace_id": record.workspace_id,

        # ``provider_id`` remains the canonical registry field.
        # ``provider_reference`` is the stable presentation alias consumed by
        # Evidence Explorer / Trading Records. Both values intentionally point
        # to the same provider-native identifier.
        "provider_id": record.provider_id,
        "provider_reference": record.provider_id,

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
    ):
        if financial.get(key) is not None:
            serialized[key] = financial[key]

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

    return serialized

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


def _claim_workspace_records(
    workspace_id: int,
    *,
    required_evidence_types: list[str] | tuple[str, ...] | None = None,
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

    import inspect

    loader = database_evidence_registry_persistence.workspace_records
    parameters = inspect.signature(loader).parameters

    kwargs: dict[str, Any] = {
        "evidence_types": normalized_types,
    }

    # Payload hydration is explicitly limited to claim materialization.
    # Browsing/search surfaces keep using the lightweight registry projection.
    if "include_payload" in parameters:
        kwargs["include_payload"] = True

    return loader(
        workspace_id,
        **kwargs,
    )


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


def get_v2_claim_registry_context(
    workspace_id: int,
    *,
    source_snapshot_id: str | None = None,
    claim_id: int | None = None,
    claim_type: Any | None = None,
    scope: Any | None = None,
    required_evidence_types: list[str] | tuple[str, ...] | None = None,
    evidence_types: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """
    Return the canonical V2 Evidence Registry context for one claim.

    The registry remains read-only and does not perform claim eligibility,
    TPS calculation, or TVS verification. It does, however, enforce the
    *query boundary* for materialization by retrieving only the evidence
    classes required by the requested claim. Fine-grained scope and
    requirement matching remains downstream in ``evidence_eligibility``.

    ``required_evidence_types`` is the canonical argument. ``evidence_types``
    is accepted as a compatibility alias for older callers.
    """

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

    records = _claim_workspace_records(
        workspace_id,
        required_evidence_types=normalized_types,
    )

    records.sort(
        key=lambda record: record.registered_at
        or datetime.min,
        reverse=True,
    )

    serialized_records = [
        _serialize_record(record)
        for record in records
    ]

    evidence_by_type: dict[str, list[dict[str, Any]]] = {}

    for record in serialized_records:
        evidence_type = str(
            record.get(
                "evidence_type",
                "",
            )
        ).upper()

        evidence_by_type.setdefault(
            evidence_type,
            [],
        ).append(record)

    provider_counts: dict[str, int] = {}

    for record in serialized_records:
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

    return {
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "claim_type": claim_type_value,
        "source_snapshot_id": source_id,
        "evidence": evidence_by_type,
        "records": serialized_records,
        "evidence_profile": {
            "total_objects": len(serialized_records),
            "providers": provider_counts,
            "evidence_types": {
                evidence_type: len(items)
                for evidence_type, items
                in evidence_by_type.items()
            },
            "required_evidence_types": tuple(normalized_types),
            "claim_scoped": True,
        },
        "observed_scope": _build_observed_scope(serialized_records),
        "provenance": _build_provenance_summary(serialized_records),
        "metadata": {
            "source": "EVIDENCE_REGISTRY_V2",
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "claim_type": claim_type_value,
            "required_evidence_types": tuple(normalized_types),
            "declared_scope": scope_metadata,
            "query_mode": "CLAIM_SCOPED_EVIDENCE_TYPES",
            "observed_scope_source": "MATERIALIZED_REGISTRY_RECORDS",
        },
    }


def get_v2_evidence_registry_page(
    workspace_id: int,
    *,
    page: int = 1,
    page_size: int = 50,
    evidence_type: str | None = None,
    evidence_types: list[str] | None = None,
) -> dict[str, Any]:
    """
    Return one paginated page of V2 evidence registry records.
    """

    page = max(page, 1)
    page_size = min(
        max(page_size, 1),
        100,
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

    total_records = (
        database_evidence_registry_persistence
        .workspace_count(
            workspace_id,
            evidence_type=normalized_evidence_type,
            evidence_types=normalized_evidence_types,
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
        "records": [
            _serialize_record(record)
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
        100,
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
) -> dict[str, Any] | None:
    """
    Return one complete durable V2 evidence record.

    This is intentionally a direct primary-key/workspace lookup and
    does not materialize the entire workspace registry.
    """

    return (
        database_evidence_registry_persistence
        .get_detail(
            workspace_id,
            canonical_evidence_id,
        )
    )


def search_v2_evidence_registry(
    workspace_id: int,
    query: str,
) -> list[dict[str, Any]]:
    """
    Search V2 registry records using institutional identity fields
    and registry metadata.
    """

    normalized_query = query.strip().lower()

    if not normalized_query:
        return get_v2_evidence_registry(workspace_id)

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

        searchable_values.extend(
            str(value)
            for value in (record.metadata or {}).values()
            if value is not None
        )

        found = any(
            normalized_query in str(value).lower()
            for value in searchable_values
            if value is not None
        )

        if found:
            matches.append(_serialize_record(record))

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
    "get_v2_claim_registry_context",
]