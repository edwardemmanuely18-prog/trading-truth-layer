from __future__ import annotations

"""
Legacy V2 Evidence Registry timing/provenance rehydration.

This is a ONE-TIME maintenance command.

It intentionally does NOT call the Universal Evidence Adapter synchronization
pipeline. It reuses the existing Provider Connections composition path only to
acquire an in-memory DesktopEvidencePackage, then enriches existing Registry
rows in place.

Examples
--------
python scripts\enrich_legacy_registry_provenance.py --workspace-id 1 --dry-run
python scripts\enrich_legacy_registry_provenance.py --workspace-id 1 --apply
"""

import argparse
from collections import defaultdict
from datetime import datetime
from typing import Any

from app.services.evidence_registry_v2.persistence.database import (
    database_evidence_registry_persistence,
)
from app.services.provider_connections.service import (
    provider_connections_service,
)


DESKTOP_PROVIDERS = {
    "meta trader 4",
    "metatrader 4",
    "mt4",
    "meta trader 5",
    "metatrader 5",
    "mt5",
    "ctrader",
    "motivewave",
    "multicharts",
    "ninjatrader",
    "quantower",
    "sierra chart",
    "tradestation",
    "trading technologies",
    "tt",
    "interactive brokers",
    "ibkr",
}


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _value(obj: Any, *names: str, default: Any = None) -> Any:
    if obj is None:
        return default

    if isinstance(obj, dict):
        for name in names:
            if name in obj:
                return obj[name]
        return default

    for name in names:
        if hasattr(obj, name):
            return getattr(obj, name)

    return default


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    text = str(value).strip()
    return text or None


def _provider_key(value: Any) -> str:
    normalized = _norm(value).replace("_", " ")
    aliases = {
        "metaquotes-demo": "metatrader 5",
        "metatrader5": "metatrader 5",
        "metatrader4": "metatrader 4",
        "sierra_chart": "sierra chart",
        "ninja trader": "ninjatrader",
        "motive wave": "motivewave",
    }
    return aliases.get(normalized, normalized)


def _provider_identity(record: Any) -> Any:
    """
    Return the nested provider identity when the Registry persistence model
    exposes provider metadata as a structured object.
    """
    provider = _value(record, "provider", default=None)
    if provider is not None and not isinstance(provider, (str, bytes)):
        return provider
    return None


def _record_provider(record: Any) -> str:
    provider_identity = _provider_identity(record)

    value = _value(
        record,
        "provider_name",
        default=None,
    )
    if value in (None, "") and provider_identity is not None:
        value = _value(
            provider_identity,
            "provider_name",
            "name",
            default=None,
        )

    # Some legacy Registry objects expose provider/platform separately.
    if value in (None, ""):
        value = _value(
            record,
            "provider_platform",
            default="",
        )

    return str(value or "").strip()


def _record_account(record: Any) -> str | None:
    provider_identity = _provider_identity(record)

    value = _value(
        record,
        "broker_account_id",
        "account_id",
        default=None,
    )

    if value in (None, "") and provider_identity is not None:
        value = _value(
            provider_identity,
            "broker_account_id",
            "account_id",
            "account_number",
            default=None,
        )

    return str(value).strip() if value not in (None, "") else None


def _evidence_type(record: Any) -> str:
    value = _value(record, "evidence_type", default="")
    raw = getattr(value, "value", value)

    normalized = str(raw or "").strip().upper()

    # Persisted Registry records may expose the enum using its repr/name,
    # e.g. "EvidenceType.POSITION" or "EVIDENCETYPE.POSITION".
    if "." in normalized:
        normalized = normalized.rsplit(".", 1)[-1]

    return normalized


def _record_id_candidates(record: Any) -> dict[str, str]:
    candidates: dict[str, str] = {}

    # V2 Registry persistence may expose the provider identity as a structured
    # ProviderIdentity object. The broker-native identifiers live there.
    provider_identity = _provider_identity(record)

    search_objects = [record]
    if provider_identity is not None:
        search_objects.append(provider_identity)

    for source in search_objects:
        for key in (
            "original_order_id",
            "original_position_id",
            "original_execution_id",
            "original_deal_id",
            "original_ticket_id",
            "order_id",
            "position_id",
            "execution_id",
            "deal_id",
            "ticket_id",
        ):
            value = _value(source, key, default=None)
            if value in (None, ""):
                continue

            target = {
                "order_id": "original_order_id",
                "position_id": "original_position_id",
                "execution_id": "original_execution_id",
                "deal_id": "original_deal_id",
                "ticket_id": "original_ticket_id",
                "original_order_id": "original_order_id",
                "original_position_id": "original_position_id",
                "original_execution_id": "original_execution_id",
                "original_deal_id": "original_deal_id",
                "original_ticket_id": "original_ticket_id",
            }[key]

            candidates.setdefault(target, str(value))

    # Some deployments expose canonical_payload as JSON text rather than a
    # decoded dictionary. Decode it conservatively.
    payload = _value(record, "canonical_payload", default=None)
    if isinstance(payload, str):
        try:
            import json
            payload = json.loads(payload)
        except Exception:
            payload = None

    if isinstance(payload, dict):
        execution = payload.get("execution") or {}
        provenance = payload.get("provenance") or {}

        for source_key, target_key in (
            ("order_id", "original_order_id"),
            ("position_id", "original_position_id"),
            ("execution_id", "original_execution_id"),
            ("deal_id", "original_deal_id"),
            ("ticket_id", "original_ticket_id"),
        ):
            value = execution.get(source_key)
            if value not in (None, ""):
                candidates.setdefault(target_key, str(value))

        for source_key, target_key in (
            ("original_order_id", "original_order_id"),
            ("original_position_id", "original_position_id"),
            ("original_execution_id", "original_execution_id"),
            ("original_deal_id", "original_deal_id"),
            ("original_ticket_id", "original_ticket_id"),
        ):
            value = provenance.get(source_key)
            if value not in (None, ""):
                candidates.setdefault(target_key, str(value))

    return candidates


def _iter_package(package: Any):
    if package is None:
        return
    iterator = getattr(package, "iter_evidence", None)
    if callable(iterator):
        yield from iterator()
        return

    for collection_name in (
        "orders",
        "executions",
        "deals",
        "trades",
        "positions",
        "symbols",
        "prices",
        "activities",
    ):
        for item in getattr(package, collection_name, []) or []:
            if item is not None:
                yield item

    for singleton_name in (
        "account",
        "balance",
        "equity",
        "margin",
        "history",
    ):
        item = getattr(package, singleton_name, None)
        if item is not None:
            yield item


def _package_indexes(package: Any) -> dict[str, dict[str, list[Any]]]:
    indexes: dict[str, dict[str, list[Any]]] = {
        "order_id": defaultdict(list),
        "position_id": defaultdict(list),
        "execution_id": defaultdict(list),
        "deal_id": defaultdict(list),
        "ticket_id": defaultdict(list),
        "trade_id": defaultdict(list),
        "broker_trade_id": defaultdict(list),
    }

    for item in _iter_package(package):
        for index_name, fields in (
            ("order_id", ("order_id", "client_order_id", "parent_order_id")),
            ("position_id", ("position_id", "broker_position_id")),
            ("execution_id", ("execution_id", "execution_reference")),
            ("deal_id", ("deal_id",)),
            ("ticket_id", ("ticket_id", "broker_ticket")),
            ("trade_id", ("trade_id", "trade_reference")),
            ("broker_trade_id", ("broker_trade_id",)),
        ):
            for field_name in fields:
                value = _value(item, field_name, default=None)
                if value not in (None, ""):
                    indexes[index_name][str(value)].append(item)

    return indexes


def _best_match(
    record: Any,
    indexes: dict[str, dict[str, list[Any]]],
) -> tuple[Any | None, str | None, bool]:
    evidence_type = _evidence_type(record)
    ids = _record_id_candidates(record)

    ordered_keys: list[tuple[str, str]] = []

    if evidence_type == "ORDER":
        ordered_keys.append(("order_id", ids.get("original_order_id", "")))
        ordered_keys.append(("ticket_id", ids.get("original_ticket_id", "")))
    elif evidence_type == "POSITION":
        ordered_keys.append(("position_id", ids.get("original_position_id", "")))
    elif evidence_type == "EXECUTION":
        ordered_keys.append(("execution_id", ids.get("original_execution_id", "")))
        ordered_keys.append(("order_id", ids.get("original_order_id", "")))
        ordered_keys.append(("deal_id", ids.get("original_deal_id", "")))
        ordered_keys.append(("ticket_id", ids.get("original_ticket_id", "")))
    elif evidence_type == "TRADE":
        ordered_keys.append(("trade_id", ids.get("original_ticket_id", "")))
        ordered_keys.append(("broker_trade_id", ids.get("original_ticket_id", "")))
        ordered_keys.append(("deal_id", ids.get("original_deal_id", "")))
        ordered_keys.append(("execution_id", ids.get("original_execution_id", "")))
        ordered_keys.append(("order_id", ids.get("original_order_id", "")))
        ordered_keys.append(("position_id", ids.get("original_position_id", "")))

    for index_name, identifier in ordered_keys:
        if not identifier:
            continue
        matches = indexes.get(index_name, {}).get(str(identifier), [])
        if len(matches) == 1:
            return matches[0], index_name, False
        if len(matches) > 1:
            return None, index_name, True

    return None, None, False


def _semantic_timestamp(item: Any, evidence_type: str) -> tuple[str | None, str | None]:
    if item is None:
        return None, None

    if evidence_type == "ORDER":
        candidates = (
            ("created_at", _value(item, "created_at")),
            ("updated_at", _value(item, "updated_at")),
            ("closed_at", _value(item, "closed_at")),
        )
    elif evidence_type == "POSITION":
        candidates = (
            ("created_at", _value(item, "created_at")),
            ("updated_at", _value(item, "updated_at")),
            ("closed_at", _value(item, "closed_at")),
        )
    elif evidence_type == "TRADE":
        candidates = (
            ("opened_at", _value(item, "opened_at")),
            ("created_at", _value(item, "created_at")),
            ("closed_at", _value(item, "closed_at")),
        )
    elif evidence_type == "EXECUTION":
        candidates = (
            ("execution_time", _value(item, "execution_time")),
            ("created_at", _value(item, "created_at")),
            ("updated_at", _value(item, "updated_at")),
        )
    else:
        candidates = (
            ("timestamp", _value(item, "timestamp")),
            ("created_at", _value(item, "created_at")),
            ("updated_at", _value(item, "updated_at")),
        )

    for key, value in candidates:
        normalized = _iso(value)
        if normalized is not None:
            return key, normalized

    return None, None


def _history_deals(package: Any) -> list[Any]:
    """Return actual DealEvidence objects from the acquired package."""
    return list(getattr(package, "deals", []) or [])


def _history_index(package: Any) -> dict[str, list[Any]]:
    """
    Build historical indexes across multiple providers/adapter shapes.

    A legacy ORDER or POSITION can often be recovered from a DealEvidence
    whose broker order identifier equals the legacy CE identifier. This is
    deliberately a maintenance-only reconciliation index.
    """
    index: dict[str, list[Any]] = defaultdict(list)

    for deal in _history_deals(package):
        for field in (
            "order_id",
            "deal_id",
            "execution_id",
            "position_id",
            "ticket_id",
            "trade_id",
            "broker_trade_id",
        ):
            value = _value(deal, field, default=None)
            if value not in (None, ""):
                index[f"{field}:{value}"].append(deal)

    return index


def _historical_candidates(
    record: Any,
    history_index: dict[str, list[Any]],
) -> tuple[list[Any], str | None]:
    """
    Resolve a legacy CE using historical DealEvidence identities.

    Preference:
      POSITION -> position_id, then order_id
      ORDER    -> order_id
      EXECUTION-> execution_id, order_id, deal_id
      TRADE    -> trade_id, broker_trade_id, order_id, position_id
    """
    ids = _record_id_candidates(record)
    evidence_type = _evidence_type(record)

    probes: list[tuple[str, str | None]] = []

    if evidence_type == "POSITION":
        probes = [
            ("position_id", ids.get("original_position_id")),
            ("order_id", ids.get("original_position_id")),
        ]
    elif evidence_type == "ORDER":
        probes = [
            ("order_id", ids.get("original_order_id")),
            ("ticket_id", ids.get("original_ticket_id")),
        ]
    elif evidence_type == "EXECUTION":
        probes = [
            ("execution_id", ids.get("original_execution_id")),
            ("order_id", ids.get("original_order_id")),
            ("deal_id", ids.get("original_deal_id")),
            ("ticket_id", ids.get("original_ticket_id")),
        ]
    elif evidence_type == "TRADE":
        probes = [
            ("trade_id", ids.get("original_ticket_id")),
            ("broker_trade_id", ids.get("original_ticket_id")),
            ("order_id", ids.get("original_order_id")),
            ("position_id", ids.get("original_position_id")),
        ]

    for field, value in probes:
        if not value:
            continue
        candidates = history_index.get(f"{field}:{value}", [])
        if candidates:
            return candidates, field

    return [], None


def _select_historical_deal(
    candidates: list[Any],
) -> tuple[Any | None, bool]:
    """
    Deterministically resolve historical deals.

    One candidate is always safe. Multiple candidates are only accepted when
    every candidate carries exactly the same semantic event timestamp.
    Otherwise the result remains ambiguous and no enrichment is performed.
    """
    if not candidates:
        return None, False

    timestamps = []
    for candidate in candidates:
        value = _iso(_value(candidate, "deal_time", "execution_time", default=None))
        if value is None:
            continue
        timestamps.append(value)

    unique = set(timestamps)

    if len(candidates) == 1:
        return candidates[0], False

    if len(unique) == 1 and unique:
        return candidates[0], False

    return None, True


def _load_explicit_connection(
    workspace_id: int,
    connection_id: str,
) -> Any:
    """Load one exact persisted Provider Connection and validate ownership."""
    connection = provider_connections_service.persistence.get(connection_id)

    if connection is None:
        raise SystemExit(
            f"Provider connection not found: {connection_id}"
        )

    if int(connection.workspace_id) != int(workspace_id):
        raise SystemExit(
            f"Provider connection '{connection_id}' does not belong "
            f"to workspace {workspace_id}."
        )

    return connection


def _connection_candidates(workspace_id: int) -> list[Any]:
    connections = provider_connections_service.persistence.workspace_connections(
        workspace_id
    )
    return [
        c
        for c in connections
        if _provider_key(c.provider) in DESKTOP_PROVIDERS
    ]


def _connection_matches_record(
    connection: Any,
    record: Any,
) -> bool:
    provider_match = (
        _provider_key(connection.provider)
        == _provider_key(_record_provider(record))
    )
    if not provider_match:
        return False

    account = _record_account(record)
    if account is None:
        return True

    credentials = (
        connection.configuration.get("credentials", {})
        if isinstance(connection.configuration, dict)
        else {}
    )
    connection_account = (
        credentials.get("account_id")
        or credentials.get("account")
        or credentials.get("login")
        or credentials.get("account_number")
        or credentials.get("user")
    )

    if connection_account in (None, ""):
        return False

    return str(connection_account).strip() == str(account).strip()


def _select_connection(
    record: Any,
    connections: list[Any],
    *,
    explicit_connection: Any | None = None,
) -> Any | None:
    if explicit_connection is not None:
        if not _connection_matches_record(explicit_connection, record):
            return None
        return explicit_connection

    provider = _provider_key(_record_provider(record))
    account = _record_account(record)

    exact = []
    provider_only = []

    for connection in connections:
        if not _connection_matches_record(connection, record):
            continue

        provider_only.append(connection)

        credentials = (
            connection.configuration.get("credentials", {})
            if isinstance(connection.configuration, dict)
            else {}
        )
        connection_account = (
            credentials.get("account_id")
            or credentials.get("account")
            or credentials.get("login")
            or credentials.get("account_number")
            or credentials.get("user")
        )
        connection_account = (
            str(connection_account).strip()
            if connection_account not in (None, "")
            else None
        )

        if account is not None and connection_account == account:
            exact.append(connection)

    if len(exact) == 1:
        return exact[0]

    if len(exact) > 1:
        raise RuntimeError(
            f"Ambiguous provider connection for provider={provider!r}, "
            f"account={account!r}: {len(exact)} exact matches."
        )

    if len(provider_only) == 1:
        return provider_only[0]

    return None



def _registry_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            import json
            return json.loads(value)
        except Exception:
            return None
    return value


def _registry_relationship_index(records: list[Any]) -> dict[str, list[Any]]:
    """Index existing Registry records by stable broker identifiers."""
    index: dict[str, list[Any]] = defaultdict(list)
    for record in records:
        ids = _record_id_candidates(record)
        for key, value in ids.items():
            if value:
                index[f"{key}:{value}"].append(record)
    return index


def _record_timestamp(record: Any) -> str | None:
    for key in ("timestamp", "executed_at", "opened_at", "closed_at", "created_at", "updated_at", "event_time"):
        normalized = _iso(_value(record, key, default=None))
        if normalized:
            return normalized
    metadata = _registry_json(_value(record, "metadata", default=None)) or {}
    for key in ("timestamp", "executed_at", "opened_at", "closed_at", "created_at", "updated_at"):
        normalized = _iso(metadata.get(key))
        if normalized:
            return normalized
    payload = _registry_json(_value(record, "canonical_payload", default=None)) or {}
    timing = payload.get("timing") or {}
    execution = payload.get("execution") or {}
    for key, source in (("executed_at", execution), ("created_at", timing), ("opened_at", timing), ("closed_at", timing), ("modified_at", timing)):
        normalized = _iso(source.get(key))
        if normalized:
            return normalized
    return None


def _registry_order_to_execution_timestamp(record: Any, relationship_index: dict[str, list[Any]]) -> tuple[str | None, str | None, bool]:
    if _evidence_type(record) != "ORDER":
        return None, None, False
    order_id = _record_id_candidates(record).get("original_order_id")
    if not order_id:
        return None, None, False
    candidates = [
        candidate for candidate in relationship_index.get(f"original_order_id:{order_id}", [])
        if _evidence_type(candidate) == "EXECUTION"
        and _provider_key(_record_provider(candidate)) == _provider_key(_record_provider(record))
        and _record_account(candidate) == _record_account(record)
    ]
    timestamps = {_record_timestamp(candidate) for candidate in candidates}
    timestamps.discard(None)
    if len(timestamps) == 1:
        return next(iter(timestamps)), "registry.execution.original_order_id", False
    if len(timestamps) > 1:
        return None, "registry.execution.original_order_id", True
    return None, None, False

def _build_patch(record: Any, source: Any, timestamp_field: str, timestamp_value: str) -> dict[str, Any]:
    evidence_type = _evidence_type(record)
    patch: dict[str, Any] = {
        "origin": "ACQUISITION",
        "evidence_origin": "ACQUISITION",
        "source_engine": "DESKTOP_TRADING_ENGINE",
        "synchronization_method": "desktop",
        "timestamp": timestamp_value,
        "scope_timestamp_source": timestamp_field,
    }

    # Preserve the typed semantic timing under the metadata surface used by
    # the V2 registry readers.
    patch[timestamp_field] = timestamp_value

    if evidence_type == "ORDER":
        if _value(source, "created_at") is not None:
            patch["created_at"] = _iso(_value(source, "created_at"))
        if _value(source, "updated_at") is not None:
            patch["updated_at"] = _iso(_value(source, "updated_at"))
    elif evidence_type == "POSITION":
        if _value(source, "created_at") is not None:
            patch["created_at"] = _iso(_value(source, "created_at"))
        if _value(source, "updated_at") is not None:
            patch["updated_at"] = _iso(_value(source, "updated_at"))
    elif evidence_type == "TRADE":
        if _value(source, "opened_at") is not None:
            patch["opened_at"] = _iso(_value(source, "opened_at"))
        if _value(source, "closed_at") is not None:
            patch["closed_at"] = _iso(_value(source, "closed_at"))
    elif evidence_type == "EXECUTION":
        if _value(source, "execution_time") is not None:
            patch["execution_time"] = _iso(_value(source, "execution_time"))

    return {
        key: value
        for key, value in patch.items()
        if value is not None
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-id", type=int, required=True)
    parser.add_argument(
        "--connection-id",
        type=str,
        default=None,
        help=(
            "Explicit Provider Connection ID to use. When supplied, only "
            "records matching this connection's provider/account may be "
            "rehydrated. No automatic fallback is performed."
        ),
    )
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.apply and args.dry_run:
        parser.error("--apply and --dry-run are mutually exclusive")

    records = database_evidence_registry_persistence.workspace_records(
        args.workspace_id,
        evidence_types=("ORDER", "EXECUTION", "POSITION", "TRADE"),
    )
    relationship_index = _registry_relationship_index(records)

    connections = _connection_candidates(args.workspace_id)
    explicit_connection = None

    if args.connection_id:
        explicit_connection = _load_explicit_connection(
            args.workspace_id,
            args.connection_id,
        )
        print(f"explicit_connection_id={explicit_connection.id}")
        print(f"explicit_connection_provider={explicit_connection.provider}")
        print(f"explicit_connection_name={explicit_connection.connection_name}")

    print(f"workspace_id={args.workspace_id}")
    print(f"records_found={len(records)}")
    print(f"desktop_connections={len(connections)}")
    print(f"mode={'APPLY' if args.apply else 'DRY-RUN'}")

    by_provider_account: dict[tuple[str, str | None], list[Any]] = defaultdict(list)
    for record in records:
        by_provider_account[
            (_provider_key(_record_provider(record)), _record_account(record))
        ].append(record)

    connected_cache: dict[str, Any] = {}

    stats = {
        "records_examined": len(records),
        "matched_connections": 0,
        "unmatched_connections": 0,
        "packages_acquired": 0,
        "matchable_records": 0,
        "ambiguous_matches": 0,
        "timestamp_recovered": 0,
        "already_timestamped": 0,
        "no_timestamp_in_package": 0,
        "apply_updates": 0,
        "errors": 0,
        "provider_groups_skipped_unavailable": 0,
        "registry_order_matches": 0,
        "registry_order_ambiguous": 0,
    }

    # Registry-internal first pass: recover undated ORDER records from a
    # deterministic same-provider/account EXECUTION relationship.
    for record in records:
        if _record_timestamp(record) is not None or _evidence_type(record) != "ORDER":
            continue
        timestamp, source_name, ambiguous = _registry_order_to_execution_timestamp(
            record, relationship_index
        )
        if ambiguous:
            stats["registry_order_ambiguous"] += 1
            print(f"AMBIGUOUS_REGISTRY {record.canonical_evidence_id} ORDER matched_by={source_name}")
            continue
        if timestamp is None:
            continue
        stats["registry_order_matches"] += 1
        stats["timestamp_recovered"] += 1
        patch = {
            "origin": "ACQUISITION",
            "evidence_origin": "ACQUISITION",
            "source_engine": "DESKTOP_TRADING_ENGINE",
            "synchronization_method": "desktop",
            "timestamp": timestamp,
            "created_at": timestamp,
            "scope_timestamp_source": source_name,
            "legacy_reconciliation": "registry_execution_order_id",
        }
        print(f"RECOVERED {record.canonical_evidence_id} ORDER matched_by={source_name} timestamp={timestamp}")
        if args.apply:
            database_evidence_registry_persistence.enrich_by_evidence_hash(
                record.evidence_hash, metadata_patch=patch
            )
            stats["apply_updates"] += 1

    for (provider_key, account), group in sorted(by_provider_account.items()):
        representative = group[0]
        try:
            connection = _select_connection(
                representative,
                connections,
                explicit_connection=explicit_connection,
            )
        except Exception as exc:
            print(f"CONNECTION_ERROR provider={provider_key} account={account}: {exc}")
            stats["errors"] += len(group)
            continue

        if connection is None:
            if explicit_connection is not None:
                print(
                    f"EXPLICIT_CONNECTION_MISMATCH "
                    f"connection={explicit_connection.id} "
                    f"provider={_record_provider(representative)} "
                    f"account={account} records={len(group)}"
                )
            else:
                print(
                    f"NO_CONNECTION provider={_record_provider(representative)} "
                    f"account={account} records={len(group)}"
                )
            stats["unmatched_connections"] += len(group)
            continue

        stats["matched_connections"] += len(group)

        try:
            connection_id = str(connection.id)

            if connection_id not in connected_cache:
                runtime = provider_connections_service._load_connection(
                    workspace_id=args.workspace_id,
                    connection_id=connection_id,
                    connect=True,
                )
                connected_cache[connection_id] = runtime

            runtime = connected_cache[connection_id]
            package = runtime.provider.acquire_package()
            if package is None:
                raise RuntimeError("Provider returned no DesktopEvidencePackage.")

            stats["packages_acquired"] += 1
            indexes = _package_indexes(package)
            historical_index = _history_index(package)

            package_objects = sum(
                1 for _ in _iter_package(package)
            )
            print(
                f"PACKAGE provider={_record_provider(representative)} "
                f"account={account} connection={connection_id} "
                f"objects={package_objects}"
            )

            for record in group:
                if _evidence_type(record) == "ORDER":
                    order_ts, _, order_ambiguous = _registry_order_to_execution_timestamp(
                        record, relationship_index
                    )
                    if order_ts is not None and not order_ambiguous:
                        continue
                record_ts = _value(
                    record,
                    "timestamp",
                    "event_time",
                    default=None,
                )

                if record_ts is not None:
                    stats["already_timestamped"] += 1
                    continue

                source, matched_by, ambiguous = _best_match(record, indexes)

                if ambiguous:
                    stats["ambiguous_matches"] += 1
                    print(
                        f"AMBIGUOUS {record.canonical_evidence_id} "
                        f"{_evidence_type(record)} matched_by={matched_by}"
                    )
                    continue

                if source is None:
                    historical_candidates, historical_relation = _historical_candidates(
                        record,
                        historical_index,
                    )

                    historical_source, historical_ambiguous = _select_historical_deal(
                        historical_candidates,
                    )

                    if historical_ambiguous:
                        stats["ambiguous_matches"] += 1
                        print(
                            f"AMBIGUOUS_HISTORY {record.canonical_evidence_id} "
                            f"{_evidence_type(record)} "
                            f"matched_by={historical_relation} "
                            f"candidates={len(historical_candidates)}"
                        )
                        continue

                    if historical_source is None:
                        stats["no_timestamp_in_package"] += 1
                        print(
                            f"UNMATCHED {record.canonical_evidence_id} "
                            f"{_evidence_type(record)} "
                            f"ids={_record_id_candidates(record)}"
                        )
                        continue

                    source = historical_source
                    matched_by = f"history.{historical_relation}"
                    stats["matchable_records"] += 1

                else:
                    stats["matchable_records"] += 1

                field, timestamp = _semantic_timestamp(
                    source,
                    _evidence_type(record),
                )

                # Historical DealEvidence uses deal_time rather than one of
                # the typed order/position/trade timestamps.
                if timestamp is None:
                    deal_time = _iso(
                        _value(
                            source,
                            "deal_time",
                            "execution_time",
                            default=None,
                        )
                    )
                    if deal_time is not None:
                        field = "deal_time"
                        timestamp = deal_time

                if timestamp is None:
                    stats["no_timestamp_in_package"] += 1
                    print(
                        f"NO_TIMESTAMP {record.canonical_evidence_id} "
                        f"{_evidence_type(record)} "
                        f"matched_by={matched_by}"
                    )
                    continue

                stats["timestamp_recovered"] += 1
                patch = _build_patch(
                    record,
                    source,
                    field or "timestamp",
                    timestamp,
                )

                print(
                    f"RECOVERED {record.canonical_evidence_id} "
                    f"{_evidence_type(record)} "
                    f"matched_by={matched_by} "
                    f"{field}={timestamp}"
                )

                if args.apply:
                    database_evidence_registry_persistence.enrich_by_evidence_hash(
                        record.evidence_hash,
                        metadata_patch=patch,
                    )
                    stats["apply_updates"] += 1

        except Exception as exc:
            stats["errors"] += len(group)
            print(
                f"PACKAGE_ERROR provider={provider_key} "
                f"account={account}: {type(exc).__name__}: {exc}"
            )

    # Disconnect exactly the connections we hydrated.
    for runtime in connected_cache.values():
        try:
            runtime.provider.disconnect()
        except Exception:
            pass

    print("\n--- SUMMARY ---")
    for key, value in stats.items():
        print(f"{key}={value}")

    if args.apply:
        print("Legacy Registry timing rehydration committed.")
    else:
        print(
            "No Registry rows were modified. Re-run with --apply only after "
            "reviewing the dry-run recovery matches."
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
