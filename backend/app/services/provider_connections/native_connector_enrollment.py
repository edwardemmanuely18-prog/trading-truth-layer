"""Enrollment-first finalization for native desktop provider connectors.

Native account identities are discovered by the customer-side connector,
encrypted before persistence and selected by a human workspace operator.
This adapter creates only a disconnected canonical ProviderConnection; it
never opens a provider session or accepts browser-supplied credentials.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from sqlalchemy.orm import Session

from app.models.provider_enrollment import (
    ProviderAccountDiscoverySnapshotModel,
    ProviderConnectionAccountBindingModel,
    ProviderConnectorCommandModel,
    ProviderConnectorModel,
)
# These provider records are append-only. The runtime role intentionally has
# SELECT/INSERT but no UPDATE privilege on them; mutable enrollment and connector
# parent rows are locked instead to serialize state transitions without widening
# database privileges.

from app.services.provider_connections.enrollment_v2 import (
    PROVIDER_ENROLLMENT_CATALOG,
    ProviderEnrollmentError,
    provider_enrollment_service,
)
from app.services.provider_connections.service import provider_connections_service
from app.services.provider_connections.models import ConnectionHealth, ConnectionStatus
from app.services.evidence_acquisition.desktop_trading_engine.engine import desktop_trading_engine
from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceStatus,
    EvidenceType,
    EvidenceTiming,
    InstrumentInformation,
    ProviderIdentifiers,
    RawEvidence,
    TradingInformation,
)
from app.services.universal_evidence_adapter.domain.transport.raw_metadata import (
    BrokerAccountInformation,
    ProviderInformation,
    RawMetadata,
    SynchronizationInformation,
    TransportInformation,
    WorkspaceInformation,
)


_NATIVE_RECORD_TYPES = {
    "TRADE", "ORDER", "POSITION", "EXECUTION", "DEAL",
    "ACCOUNT", "BALANCE", "EQUITY", "MARGIN", "DEPOSIT", "WITHDRAWAL",
    "BUYING_POWER", "COLLATERAL",
    "SYMBOL", "INSTRUMENT", "PRICE", "QUOTE", "MARKET_DATA",
    "HISTORY", "ACTIVITY", "CASH_FUNDING_TRANSACTION", "FEE_COMMISSION",
    "DIVIDEND_INCOME", "CORPORATE_ACTION", "ADJUSTMENT", "PROVIDER_SOURCE_RECORD",
}
_NATIVE_RECORD_KEYS = {
    "evidence_type", "status", "provider_ids", "instrument",
    "trading", "timing", "raw_payload", "custom_fields", "tags",
}
_NATIVE_PROVIDER_ID_KEYS = {
    "ticket_id", "order_id", "deal_id", "position_id",
    "execution_id", "trade_id", "external_id",
}
_NATIVE_INSTRUMENT_KEYS = {
    "symbol", "asset_class", "exchange", "market", "contract_size", "point_size",
}
_NATIVE_TIMING_KEYS = {
    "created_at", "opened_at", "executed_at", "modified_at", "closed_at", "observed_at",
}
_NATIVE_NUMERIC_TRADING_FIELDS = {
    "volume", "entry_price", "exit_price", "limit_price", "stop_price",
    "stop_loss", "take_profit", "average_fill_price", "average_entry_price",
    "average_exit_price", "commission", "swap", "fees", "gross_pnl", "net_pnl",
    "realized_pnl", "unrealized_pnl", "profit", "balance", "equity",
    "current_balance", "current_equity", "cash", "available_cash", "margin",
    "used_margin", "free_margin", "available_margin", "initial_margin",
    "intraday_margin", "maintenance_margin", "position_margin",
    "excess_initial_margin", "excess_maintenance_margin", "margin_level",
    "buying_power", "collateral", "available_equity", "current_price",
    "market_value", "exposure", "leverage",
}
_NATIVE_STRING_TRADING_FIELDS = {
    "side", "status", "position_status", "trade_status", "currency",
}
_NATIVE_CUSTOM_FIELDS = {
    "trade_status", "parent_trade_id", "trade_id", "broker_trade_id",
    "provider_trade_id", "trade_reference", "trade_price", "trade_money",
    "quantity", "volume", "proceeds", "net_cash", "realized_pnl",
    "fifo_pnl_realized", "unrealized_pnl", "mtm_pnl", "gross_pnl",
    "net_pnl", "net_profit", "commission", "commission_currency",
    "taxes", "swap", "fees", "slippage", "cost", "close_price",
    "open_close_indicator", "order_type", "order_id", "execution_id",
    "deal_id", "position_id", "conid", "security_id", "security_id_type",
    "isin", "figi", "exchange", "listing_exchange", "asset_class",
    "market", "exchange_order_id", "transaction_type", "report_date",
    "order_time", "strategy_id", "strategy_name", "contract_size",
    "point_size", "account_currency", "currency", "environment",
    "account_name", "account_type", "leverage", "server_name", "server_region",
    "symbol", "description", "account_value", "available_funds",
}
_NATIVE_SNAPSHOT_TYPES = {
    "ACCOUNT", "BALANCE", "EQUITY", "MARGIN", "BUYING_POWER", "COLLATERAL",
    "SYMBOL", "INSTRUMENT", "PRICE", "QUOTE", "MARKET_DATA",
}
_NATIVE_EVENT_TYPES = {
    "DEPOSIT", "WITHDRAWAL", "CASH_FUNDING_TRANSACTION", "FEE_COMMISSION",
    "DIVIDEND_INCOME", "CORPORATE_ACTION", "ADJUSTMENT", "ACTIVITY", "HISTORY",
}


def _native_event_timestamp(value: Any, *, field_name: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ProviderEnrollmentError(
            "native_evidence_timestamp_invalid",
            f"Native evidence timestamp '{field_name}' must be an ISO-8601 string.",
            http_status=422,
        )
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ProviderEnrollmentError(
            "native_evidence_timestamp_invalid",
            f"Native evidence timestamp '{field_name}' is not valid ISO-8601.",
            http_status=422,
        ) from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ProviderEnrollmentError(
            "native_evidence_timestamp_timezone_required",
            f"Native evidence timestamp '{field_name}' must include a UTC offset.",
            http_status=422,
        )
    return parsed.astimezone(timezone.utc)


def _native_string_map(value: Any, *, field_name: str, allowed: set[str]) -> dict[str, str]:
    if not isinstance(value, Mapping):
        if value in (None, {}):
            return {}
        raise ProviderEnrollmentError(
            "native_evidence_field_invalid",
            f"Native evidence '{field_name}' must be an object.",
            http_status=422,
        )
    unknown = set(value) - allowed
    if unknown:
        raise ProviderEnrollmentError(
            "native_evidence_field_not_allowed",
            f"Native evidence '{field_name}' contains unsupported fields.",
            http_status=422,
        )
    result: dict[str, str] = {}
    for key, item in value.items():
        if item is None:
            continue
        if not isinstance(item, (str, int)) or isinstance(item, bool):
            raise ProviderEnrollmentError(
                "native_evidence_identifier_invalid",
                f"Native evidence identifier '{key}' must be a string or integer.",
                http_status=422,
            )
        normalized = str(item).strip()
        if not normalized or len(normalized) > 256:
            raise ProviderEnrollmentError(
                "native_evidence_identifier_invalid",
                f"Native evidence identifier '{key}' is empty or too long.",
                http_status=422,
            )
        result[str(key)] = normalized
    return result


def _native_numeric_map(value: Any, *, field_name: str, allowed: set[str]) -> dict[str, float]:
    if not isinstance(value, Mapping):
        if value in (None, {}):
            return {}
        raise ProviderEnrollmentError(
            "native_evidence_field_invalid",
            f"Native evidence '{field_name}' must be an object.",
            http_status=422,
        )
    unknown = set(value) - allowed
    if unknown:
        raise ProviderEnrollmentError(
            "native_evidence_field_not_allowed",
            f"Native evidence '{field_name}' contains unsupported fields.",
            http_status=422,
        )
    result: dict[str, float] = {}
    for key, item in value.items():
        if item is None:
            continue
        if isinstance(item, bool):
            raise ProviderEnrollmentError(
                "native_evidence_numeric_invalid",
                f"Native evidence value '{key}' must be numeric.",
                http_status=422,
            )
        try:
            number = float(item)
        except (TypeError, ValueError):
            raise ProviderEnrollmentError(
                "native_evidence_numeric_invalid",
                f"Native evidence value '{key}' must be numeric.",
                http_status=422,
            ) from None
        if not math.isfinite(number):
            raise ProviderEnrollmentError(
                "native_evidence_numeric_invalid",
                f"Native evidence value '{key}' must be finite.",
                http_status=422,
            )
        result[str(key)] = number
    return result


def _native_redact_account_identity(value: Any) -> Any:
    """Remove account-identifying values from the retained raw provider payload."""
    blocked = {
        "accountid", "ctidtraderaccountid", "login", "brokeraccountid",
        "provideraccountid", "accountnumber",
    }
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            normalized_key = "".join(
                character for character in str(key).strip().lower()
                if character.isalnum()
            )
            if normalized_key in blocked:
                continue
            sanitized[str(key)] = _native_redact_account_identity(item)
        return sanitized
    if isinstance(value, list):
        return [_native_redact_account_identity(item) for item in value]
    return value


def _native_raw_evidence(
    record: Mapping[str, Any],
    *,
    workspace_id: int,
    provider_key: str,
    provider_label: str,
    provider_connection_id: str,
    account_ref: str,
    account_projection: Mapping[str, Any],
    environment: str,
    synchronization_id: str,
    synchronization_session: str,
    synchronization_batch: str,
    sequence: int,
    connector_id: str,
    connector_version: str,
    connector_fingerprint: str,
    enrollment_id: str,
    provider_source_context_id: str,
    command_id: str,
    synchronization_method: str,
) -> RawEvidence:
    if not isinstance(record, Mapping):
        raise ProviderEnrollmentError(
            "native_evidence_record_invalid",
            "Every native connector evidence record must be an object.",
            http_status=422,
        )
    unknown = set(record) - _NATIVE_RECORD_KEYS
    if unknown:
        raise ProviderEnrollmentError(
            "native_evidence_record_field_not_allowed",
            "A native connector evidence record contains unsupported top-level fields.",
            http_status=422,
        )
    evidence_type_value = str(record.get("evidence_type") or "").strip().upper()
    if evidence_type_value not in _NATIVE_RECORD_TYPES:
        raise ProviderEnrollmentError(
            "native_evidence_type_not_supported",
            "The native connector evidence type is not supported by the current UEA contract.",
            http_status=422,
        )
    evidence_type = EvidenceType(evidence_type_value)
    raw_status = str(record.get("status") or "NEW").strip().upper()
    try:
        status = EvidenceStatus(raw_status)
    except ValueError:
        raise ProviderEnrollmentError(
            "native_evidence_status_invalid",
            "The native connector evidence status is not supported.",
            http_status=422,
        ) from None

    provider_ids = _native_string_map(
        record.get("provider_ids"),
        field_name="provider_ids",
        allowed=_NATIVE_PROVIDER_ID_KEYS,
    )
    if evidence_type_value == "ACCOUNT":
        # Account evidence uses the approved opaque binding reference as its
        # only provider identifier. Never trust or echo a connector-supplied
        # external_id here because it may be the raw broker account number.
        provider_ids = {"external_id": str(account_ref)}

    required_identifier_fields = {
        "ORDER": ("order_id", "ticket_id", "external_id"),
        "EXECUTION": ("execution_id", "order_id", "deal_id", "external_id"),
        "DEAL": ("deal_id", "execution_id", "order_id", "external_id"),
        "TRADE": ("trade_id", "order_id", "execution_id", "deal_id", "external_id"),
        "POSITION": ("position_id", "trade_id", "external_id"),
    }
    required = required_identifier_fields.get(evidence_type_value, ())
    if required and not any(provider_ids.get(name) for name in required):
        raise ProviderEnrollmentError(
            "native_evidence_provider_identifier_required",
            f"{evidence_type_value} evidence must include a provider-native identifier.",
            http_status=422,
        )

    instrument_raw = record.get("instrument")
    if instrument_raw is None:
        instrument_raw = {}
    if not isinstance(instrument_raw, Mapping):
        raise ProviderEnrollmentError(
            "native_evidence_field_invalid",
            "Native evidence 'instrument' must be an object.",
            http_status=422,
        )
    instrument_strings = _native_string_map(
        {
            key: value
            for key, value in instrument_raw.items()
            if key in {"symbol", "asset_class", "exchange", "market"}
        },
        field_name="instrument",
        allowed={"symbol", "asset_class", "exchange", "market"},
    )
    instrument_numeric_raw = {
        key: value for key, value in instrument_raw.items()
        if key in {"contract_size", "point_size"}
    }
    if set(instrument_raw) - _NATIVE_INSTRUMENT_KEYS:
        raise ProviderEnrollmentError(
            "native_evidence_field_not_allowed",
            "Native evidence 'instrument' contains unsupported fields.",
            http_status=422,
        )
    instrument_numeric = _native_numeric_map(
        instrument_numeric_raw,
        field_name="instrument",
        allowed={"contract_size", "point_size"},
    )

    trading_raw = record.get("trading") or {}
    if not isinstance(trading_raw, Mapping):
        raise ProviderEnrollmentError(
            "native_evidence_field_invalid",
            "Native evidence 'trading' must be an object.",
            http_status=422,
        )
    numeric_fields = _native_numeric_map(
        {key: value for key, value in trading_raw.items() if key in _NATIVE_NUMERIC_TRADING_FIELDS},
        field_name="trading",
        allowed=_NATIVE_NUMERIC_TRADING_FIELDS,
    )
    string_fields = _native_string_map(
        {key: value for key, value in trading_raw.items() if key in _NATIVE_STRING_TRADING_FIELDS},
        field_name="trading",
        allowed=_NATIVE_STRING_TRADING_FIELDS,
    )
    if set(trading_raw) - (_NATIVE_NUMERIC_TRADING_FIELDS | _NATIVE_STRING_TRADING_FIELDS):
        raise ProviderEnrollmentError(
            "native_evidence_field_not_allowed",
            "Native evidence 'trading' contains unsupported fields.",
            http_status=422,
        )

    timing_raw = record.get("timing") or {}
    if not isinstance(timing_raw, Mapping) or set(timing_raw) - _NATIVE_TIMING_KEYS:
        raise ProviderEnrollmentError(
            "native_evidence_field_not_allowed",
            "Native evidence 'timing' contains unsupported fields.",
            http_status=422,
        )
    timing_values = {
        key: _native_event_timestamp(timing_raw.get(key), field_name=key)
        for key in _NATIVE_TIMING_KEYS
    }
    if evidence_type_value in {"ORDER", "TRADE", "POSITION", "EXECUTION", "DEAL"}:
        semantic_timestamp = {
            "ORDER": timing_values["created_at"] or timing_values["observed_at"],
            "TRADE": timing_values["opened_at"] or timing_values["closed_at"] or timing_values["executed_at"] or timing_values["observed_at"],
            "POSITION": timing_values["opened_at"] or timing_values["modified_at"] or timing_values["closed_at"] or timing_values["observed_at"],
            "EXECUTION": timing_values["executed_at"] or timing_values["observed_at"],
            "DEAL": timing_values["executed_at"] or timing_values["observed_at"],
        }[evidence_type_value]
        if semantic_timestamp is None:
            raise ProviderEnrollmentError(
                "native_evidence_semantic_timestamp_required",
                f"{evidence_type_value} evidence must include its provider event timestamp.",
                http_status=422,
            )
    elif evidence_type_value in _NATIVE_SNAPSHOT_TYPES and timing_values["observed_at"] is None:
        raise ProviderEnrollmentError(
            "native_evidence_observation_timestamp_required",
            f"{evidence_type_value} evidence must include its provider observation timestamp.",
            http_status=422,
        )
    elif evidence_type_value in _NATIVE_EVENT_TYPES and not (
        timing_values["executed_at"] or timing_values["created_at"] or timing_values["observed_at"]
    ):
        raise ProviderEnrollmentError(
            "native_evidence_semantic_timestamp_required",
            f"{evidence_type_value} evidence must include its provider event or observation timestamp.",
            http_status=422,
        )

    raw_payload = record.get("raw_payload") or {}
    if not isinstance(raw_payload, Mapping):
        raise ProviderEnrollmentError(
            "native_evidence_raw_payload_invalid",
            "Native evidence raw_payload must be an object.",
            http_status=422,
        )
    raw_payload = _native_redact_account_identity(raw_payload)

    custom_raw = record.get("custom_fields") or {}
    if not isinstance(custom_raw, Mapping) or set(custom_raw) - _NATIVE_CUSTOM_FIELDS:
        raise ProviderEnrollmentError(
            "native_evidence_custom_field_not_allowed",
            "Native evidence custom_fields contains unsupported fields.",
            http_status=422,
        )
    source_custom_fields = dict(custom_raw)
    custom_fields = dict(source_custom_fields)
    custom_fields.update({
        "source_engine": "NATIVE_PROVIDER_CONNECTOR",
        "acquisition_engine": "NATIVE_PROVIDER_CONNECTOR",
        "provider_source_context_id": str(provider_source_context_id),
        "connector_id": str(connector_id),
        "connector_fingerprint": str(connector_fingerprint),
        "provider_connection_id": str(provider_connection_id),
        "enrollment_id": str(enrollment_id),
        "connector_command_id": str(command_id),
        "native_sync_mode": str(synchronization_method),
    })
    tags = record.get("tags") or []
    if not isinstance(tags, list) or len(tags) > 20 or any(not isinstance(tag, str) or len(tag) > 64 for tag in tags):
        raise ProviderEnrollmentError(
            "native_evidence_tags_invalid",
            "Native evidence tags must be a list of up to 20 short strings.",
            http_status=422,
        )

    normalized_for_hash = {
        "provider_key": provider_key,
        "account_ref": account_ref,
        "evidence_type": evidence_type_value,
        "provider_ids": provider_ids,
        "instrument": {**instrument_strings, **instrument_numeric},
        "trading": {**string_fields, **numeric_fields},
        "timing": {
            key: value.isoformat() if value is not None else None
            for key, value in timing_values.items()
        },
        "raw_payload": raw_payload,
        # Hash source evidence, not the command/session envelope. A later
        # history or incremental command carrying the same broker record must
        # resolve to the same fingerprint and deduplicate in the Registry.
        "custom_fields": source_custom_fields,
        "environment": str(environment).strip().lower(),
        "status": status.value,
        "tags": tags,
    }
    serialized = json.dumps(
        normalized_for_hash,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")
    evidence_hash = hashlib.sha256(serialized).hexdigest()

    return RawEvidence(
        evidence_type=evidence_type,
        metadata=RawMetadata(
            synchronization=SynchronizationInformation(
                synchronization_id=str(synchronization_id),
                synchronization_session=str(synchronization_session),
                synchronization_batch=str(synchronization_batch),
                synchronization_sequence=int(sequence),
                synchronization_method=str(synchronization_method),
            ),
            provider=ProviderInformation(
                provider_name=str(provider_label),
                provider_platform=str(provider_key),
                provider_version=str(connector_version or "") or None,
            ),
            account=BrokerAccountInformation(
                # Use the workspace-approved opaque account reference. The
                # decrypted provider account number remains inside the encrypted
                # enrollment binding and is never persisted into UEA metadata.
                broker_account_id=str(account_ref),
                broker_account_name=str(account_projection.get("account_name") or "") or None,
                broker_account_type=str(account_projection.get("account_type") or "") or None,
                account_state=str(account_projection.get("status") or "UNKNOWN").strip().upper(),
                account_currency=str(account_projection.get("currency") or "") or None,
            ),
            workspace=WorkspaceInformation(
                workspace_id=int(workspace_id),
                provider_id=str(provider_connection_id),
            ),
            transport=TransportInformation(
                transport_version="1.0",
                desktop_engine_version=str(connector_version or "") or None,
                payload_hash=evidence_hash,
                evidence_hash=evidence_hash,
                payload_size=len(serialized),
            ),
            additional_metadata={
                "source_engine": "NATIVE_PROVIDER_CONNECTOR",
                "provider_source_context_id": str(provider_source_context_id),
                "connector_id": str(connector_id),
                "connector_fingerprint": str(connector_fingerprint),
                "provider_connection_id": str(provider_connection_id),
                "enrollment_id": str(enrollment_id),
                "connector_command_id": str(command_id),
                "native_sync_mode": str(synchronization_method),
                "account_ref": str(account_ref),
                "environment": str(environment),
            },
        ),
        status=status,
        provider_ids=ProviderIdentifiers(**provider_ids),
        instrument=InstrumentInformation(
            **{**instrument_strings, **instrument_numeric}
        ),
        trading=TradingInformation(**{**string_fields, **numeric_fields}),
        timing=EvidenceTiming(**timing_values),
        raw_payload=dict(raw_payload),
        custom_fields=custom_fields,
        tags=list(tags),
    )


class NativeConnectorEnrollmentAdapter:
    """Bind an approved connector snapshot to one canonical desktop connection."""

    def finalize(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
    ) -> dict[str, Any]:
        enrollment = provider_enrollment_service._get(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            lock=True,
        )
        provider_enrollment_service._require_owner(enrollment, user_id=user_id)
        descriptor = PROVIDER_ENROLLMENT_CATALOG.get(enrollment.provider_key)
        if (
            descriptor is None
            or not descriptor.get("connector_required")
            or descriptor.get("authorization_method") != "native_connector"
        ):
            raise ProviderEnrollmentError(
                "native_connector_provider_required",
                "This enrollment is not a native connector provider.",
                http_status=422,
            )
        if descriptor.get("availability") != "available":
            raise ProviderEnrollmentError(
                "connector_not_available",
                str(descriptor.get("notes") or "This native provider is not yet available."),
                http_status=409,
            )

        binding = (
            db.query(ProviderConnectionAccountBindingModel)
            .filter(
                ProviderConnectionAccountBindingModel.workspace_id == int(workspace_id),
                ProviderConnectionAccountBindingModel.enrollment_id == enrollment.id,
            )
            
            .first()
        )
        if enrollment.status == "completed":
            if binding is None:
                raise ProviderEnrollmentError(
                    "finalization_incomplete",
                    "The completed native enrollment has no account binding.",
                    http_status=503,
                )
            connection = next(
                (
                    item
                    for item in provider_connections_service.persistence.workspace_connections(int(workspace_id))
                    if str(item.id) == str(binding.provider_connection_id)
                ),
                None,
            )
            if connection is None:
                raise ProviderEnrollmentError(
                    "canonical_connection_missing",
                    "The native enrollment binding exists, but its canonical Provider Connection is missing.",
                    http_status=503,
                )
            return self._result(enrollment, binding, connection)

        if enrollment.status != "account_selected":
            raise ProviderEnrollmentError(
                "account_selection_required",
                "Select a discovered provider account before finalizing the native connection.",
            )
        if binding is not None:
            raise ProviderEnrollmentError(
                "finalization_conflict",
                "This enrollment is already bound to a canonical Provider Connection.",
            )

        snapshot = (
            db.query(ProviderAccountDiscoverySnapshotModel)
            .filter(
                ProviderAccountDiscoverySnapshotModel.workspace_id == int(workspace_id),
                ProviderAccountDiscoverySnapshotModel.enrollment_id == enrollment.id,
                ProviderAccountDiscoverySnapshotModel.id == enrollment.selected_snapshot_id,
                ProviderAccountDiscoverySnapshotModel.revision == enrollment.selected_snapshot_revision,
                ProviderAccountDiscoverySnapshotModel.connector_id.is_not(None),
                ProviderAccountDiscoverySnapshotModel.expires_at > datetime.now(timezone.utc),
            )
            
            .first()
        )
        if snapshot is None or not snapshot.connector_id:
            raise ProviderEnrollmentError(
                "native_account_snapshot_stale",
                "The selected native connector account snapshot is missing or expired. Refresh discovery and select again.",
            )

        connector = (
            db.query(ProviderConnectorModel)
            .filter(
                ProviderConnectorModel.workspace_id == int(workspace_id),
                ProviderConnectorModel.enrollment_id == enrollment.id,
                ProviderConnectorModel.id == snapshot.connector_id,
            )
            .with_for_update()
            .first()
        )
        if connector is None or connector.status not in {"paired", "connected", "degraded", "disconnected"}:
            raise ProviderEnrollmentError(
                "connector_not_operational",
                "The native connector that supplied the selected account is no longer paired.",
            )

        selected = next(
            (
                item
                for item in (snapshot.accounts_json or [])
                if str(item.get("account_ref") or "") == str(enrollment.selected_account_ref)
            ),
            None,
        )
        if selected is None or not selected.get("eligible"):
            raise ProviderEnrollmentError(
                "native_account_not_in_snapshot",
                "The selected account is not part of the current eligible connector snapshot.",
                http_status=422,
            )
        account_identity_ciphertext = str(selected.get("account_identity_ciphertext") or "")
        if not account_identity_ciphertext:
            raise ProviderEnrollmentError(
                "native_account_identity_missing",
                "The selected account does not have a protected identity envelope.",
                http_status=503,
            )
        # Validate that the ciphertext is decryptable at the approval boundary.
        # The raw identifier is intentionally discarded and never passed to
        # ProviderConnectionsService or persisted in canonical connection JSON.
        provider_enrollment_service.selected_account_identity(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment.id,
            user_id=user_id,
        )

        metadata = dict(enrollment.metadata_json or {})
        environment = str(metadata.get("environment") or "demo").strip().lower()
        provider_label = str(descriptor.get("label") or enrollment.provider_key)
        account_ref = str(enrollment.selected_account_ref)
        projection = {
            "account_ref": account_ref,
            "account_name": selected.get("account_name"),
            "account_type": selected.get("account_type"),
            "currency": selected.get("currency"),
            "status": selected.get("status"),
            "environment": selected.get("environment") or environment,
            **{
                key: selected[key]
                for key in (
                    "agent_account_ref",
                    "agent_installation_ref",
                    "agent_inventory_sha256",
                )
                if key in selected
            },
        }
        if enrollment.provider_key in {"mt5", "metatrader_5", "ninjatrader"} and {
            "agent_account_ref", "agent_installation_ref", "agent_inventory_sha256"
        } != {
            key for key in projection
            if key in {
                "agent_account_ref", "agent_installation_ref", "agent_inventory_sha256"
            }
        }:
            raise ProviderEnrollmentError(
                "agent_native_inventory_binding_missing",
                "The selected native desktop account has no complete approved Agent inventory binding. Refresh discovery and select the account again.",
                http_status=409,
            )
        # Never materialize raw account IDs or credentials in this payload.
        connection_id = f"{int(workspace_id)}:{provider_label}:{enrollment.connection_name}"
        existing = next(
            (
                item
                for item in provider_connections_service.persistence.workspace_connections(int(workspace_id))
                if str(item.id) == connection_id
            ),
            None,
        )
        if existing is not None:
            configuration = dict(existing.configuration or {})
            native = configuration.get("native_connector_enrollment")
            if (
                str(existing.provider).strip().lower() != provider_label.strip().lower()
                or not isinstance(native, dict)
                or str(native.get("enrollment_id") or "") != str(enrollment.id)
                or str(native.get("connector_id") or "") != str(connector.id)
                or str(native.get("account_ref") or "") != account_ref
            ):
                raise ProviderEnrollmentError(
                    "connection_name_conflict",
                    "A Provider Connection with this name already exists but is not owned by this native enrollment and selected account. Choose a different connection name.",
                )
            created_connection_id = str(existing.id)
        else:
            created = provider_connections_service.create_desktop_connection(
                workspace_id=int(workspace_id),
                provider=provider_label,
                connection_name=enrollment.connection_name,
                environment=environment,
                synchronization_profile=enrollment.synchronization_profile,
                evidence_categories=list(enrollment.requested_evidence_categories or []),
                credentials={},
                credential_reference=None,
                db=db,
                actor_user_id=int(user_id),
                defer_runtime_activation=True,
                native_connector_enrollment_id=str(enrollment.id),
                native_connector_id=str(connector.id),
                native_account_identity_ciphertext=account_identity_ciphertext,
                native_account_ref=account_ref,
                native_account_projection=projection,
            )
            created_connection_id = str(getattr(created, "id", "") or "")
            if not created_connection_id:
                raise ProviderEnrollmentError(
                    "canonical_connection_create_failed",
                    "TTL did not create a canonical native Provider Connection.",
                    http_status=503,
                )

        binding_result = provider_enrollment_service.finalize_enrollment(
            db,
            workspace_id=int(workspace_id),
            enrollment_id=str(enrollment.id),
            user_id=int(user_id),
            provider_connection_id=created_connection_id,
        )
        connection = next(
            (
                item
                for item in provider_connections_service.persistence.workspace_connections(int(workspace_id))
                if str(item.id) == created_connection_id
            ),
            None,
        )
        return {
            **binding_result,
            "connection": {
                "id": created_connection_id,
                "provider": provider_label,
                "connection_name": enrollment.connection_name,
                "environment": environment,
                "status": "disconnected",
                "verified": False,
                "connector_id": str(connector.id),
            },
        }

    def ingest_completed_sync_command(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        connector_id: str,
        command_id: str,
        provider_connection_id: str,
        user_id: int,
        synchronizer: Any | None = None,
    ) -> dict[str, Any]:
        """Ingest a completed native history/incremental command through the UEA.

        This is a human workspace operation. The device only submits its
        authenticated response; a workspace-scoped user session performs
        canonicalization and Evidence Registry persistence.
        """
        enrollment = provider_enrollment_service._get(
            db,
            workspace_id=int(workspace_id),
            enrollment_id=str(enrollment_id),
            lock=True,
        )
        provider_enrollment_service._require_owner(enrollment, user_id=int(user_id))
        if enrollment.status != "completed" or not enrollment.selected_account_ref:
            raise ProviderEnrollmentError(
                "connector_enrollment_not_finalized",
                "Finalize the human-selected account before ingesting connector evidence.",
            )

        connector = (
            db.query(ProviderConnectorModel)
            .filter(
                ProviderConnectorModel.workspace_id == int(workspace_id),
                ProviderConnectorModel.enrollment_id == enrollment.id,
                ProviderConnectorModel.id == str(connector_id),
            )
            .with_for_update()
            .first()
        )
        if connector is None or connector.status not in {"paired", "connected", "degraded", "disconnected"}:
            raise ProviderEnrollmentError(
                "connector_not_operational",
                "The paired connector is not operational for evidence ingestion.",
            )

        command = (
            db.query(ProviderConnectorCommandModel)
            .filter(
                ProviderConnectorCommandModel.workspace_id == int(workspace_id),
                ProviderConnectorCommandModel.connector_id == connector.id,
                ProviderConnectorCommandModel.id == str(command_id),
            )
            .with_for_update()
            .first()
        )
        if command is None:
            raise ProviderEnrollmentError(
                "connector_command_not_found",
                "The connector synchronization command was not found.",
                http_status=404,
            )
        if command.command_type not in {"synchronize_history", "synchronize_incremental"}:
            raise ProviderEnrollmentError(
                "connector_command_type_not_ingestable",
                "Only completed historical or incremental synchronization commands can be ingested.",
                http_status=422,
            )
        if command.status != "completed":
            raise ProviderEnrollmentError(
                "connector_command_not_completed",
                "The connector must complete the synchronization command before ingestion.",
            )

        response = dict(command.response_json or {})
        accepted_sync_window: dict[str, str] | None = None
        if str(enrollment.provider_key).strip().lower() in {"mt5", "metatrader_5", "ninjatrader"}:
            raw_sync_window = response.get("sync_window")
            if not isinstance(raw_sync_window, Mapping):
                raise ProviderEnrollmentError(
                    "native_sync_window_missing",
                    "The native connector did not return the synchronization time window required for safe incremental acquisition.",
                    http_status=422,
                )
            try:
                window_start = datetime.fromisoformat(
                    str(raw_sync_window.get("start_at") or "").strip().replace("Z", "+00:00")
                )
                window_end = datetime.fromisoformat(
                    str(raw_sync_window.get("end_at") or "").strip().replace("Z", "+00:00")
                )
                if (
                    window_start.tzinfo is None or window_start.utcoffset() is None
                    or window_end.tzinfo is None or window_end.utcoffset() is None
                ):
                    raise ValueError("timezone required")
                window_start = window_start.astimezone(timezone.utc)
                window_end = window_end.astimezone(timezone.utc)
                if window_end <= window_start or window_end > datetime.now(timezone.utc) + timedelta(minutes=5):
                    raise ValueError("invalid window bounds")
            except (TypeError, ValueError):
                raise ProviderEnrollmentError(
                    "native_sync_window_invalid",
                    "The native provider synchronization time window is malformed or outside the valid range.",
                    http_status=422,
                ) from None
            if command.command_type == "synchronize_incremental":
                requested_since = dict(command.payload_json or {}).get("history_since")
                try:
                    requested_since_dt = datetime.fromisoformat(
                        str(requested_since or "").strip().replace("Z", "+00:00")
                    )
                    if requested_since_dt.tzinfo is None or requested_since_dt.utcoffset() is None:
                        raise ValueError("timezone required")
                    requested_since_dt = requested_since_dt.astimezone(timezone.utc)
                except (TypeError, ValueError):
                    raise ProviderEnrollmentError(
                        "native_incremental_checkpoint_invalid",
                        "The server-authorized native incremental checkpoint is missing or invalid.",
                        http_status=409,
                    ) from None
                if window_start != requested_since_dt:
                    raise ProviderEnrollmentError(
                        "native_incremental_window_mismatch",
                        "The native connector did not start incremental acquisition at the server-authorized checkpoint.",
                        http_status=409,
                    )
            accepted_sync_window = {
                "start_at": window_start.isoformat().replace("+00:00", "Z"),
                "end_at": window_end.isoformat().replace("+00:00", "Z"),
            }
        binding = (
            db.query(ProviderConnectionAccountBindingModel)
            .filter(
                ProviderConnectionAccountBindingModel.workspace_id == int(workspace_id),
                ProviderConnectionAccountBindingModel.enrollment_id == enrollment.id,
            )
            
            .first()
        )
        selected_account_ref = str(enrollment.selected_account_ref)
        if (
            binding is None
            or str(binding.connector_id or "") != str(connector.id)
            or not binding.account_identity_ciphertext
            or not selected_account_ref
            or str(binding.account_ref or "") != selected_account_ref
            or not command.account_ref
            or str(command.account_ref) != selected_account_ref
            or str(binding.provider_connection_id or "") != str(provider_connection_id)
        ):
            raise ProviderEnrollmentError(
                "connector_account_binding_mismatch",
                "The completed command is not bound to the exact human-approved account.",
                http_status=403,
            )

        # Idempotent replay is returned only after the selected account and
        # canonical Provider Connection have been revalidated above.
        existing_ingestion = response.get("ingestion")
        if isinstance(existing_ingestion, Mapping) and existing_ingestion.get("status") in {"completed", "completed_empty"}:
            return dict(existing_ingestion)

        records = response.get("records")
        if not isinstance(records, list) or len(records) > 500:
            raise ProviderEnrollmentError(
                "connector_sync_records_invalid",
                "A successful synchronization command must return a records array containing at most 500 evidence records.",
                http_status=422,
            )

        descriptor = PROVIDER_ENROLLMENT_CATALOG.get(enrollment.provider_key)
        if descriptor is None:
            raise ProviderEnrollmentError(
                "provider_not_registered",
                "The native provider is not registered for evidence ingestion.",
                http_status=422,
            )
        provider_label = str(descriptor.get("label") or enrollment.provider_key)
        provider_connection_id = str(binding.provider_connection_id)
        connection_getter = getattr(
            provider_connections_service.persistence,
            "get_for_workspace_readonly_in_session",
            None,
        )
        if not callable(connection_getter):
            raise ProviderEnrollmentError(
                "canonical_connection_lookup_unavailable",
                "TTL cannot verify the canonical Provider Connection within the active workspace transaction.",
                http_status=503,
            )
        connection = connection_getter(
            db,
            workspace_id=int(workspace_id),
            connection_id=provider_connection_id,
        )
        if connection is None:
            raise ProviderEnrollmentError(
                "canonical_connection_missing",
                "The account binding points to a missing canonical Provider Connection.",
                http_status=503,
            )
        configuration = dict(connection.configuration or {})
        native_enrollment = configuration.get("native_connector_enrollment")
        if (
            str(connection.provider).strip().lower() != provider_label.strip().lower()
            or not isinstance(native_enrollment, Mapping)
            or str(native_enrollment.get("enrollment_id") or "") != str(enrollment.id)
            or str(native_enrollment.get("connector_id") or "") != str(connector.id)
            or str(native_enrollment.get("account_ref") or "") != selected_account_ref
        ):
            raise ProviderEnrollmentError(
                "canonical_connection_binding_mismatch",
                "The canonical Provider Connection does not match the approved enrollment and connector binding.",
                http_status=403,
            )

        # Do not repair/create the PSC from this ingestion request. Its
        # creation belongs to canonical connection finalization. Require the
        # already-persisted active binding and read it through the caller's
        # verified workspace/RLS session.
        provider_source_context_id = str(
            (connection.configuration or {}).get("provider_source_context_id") or ""
        )
        if not provider_source_context_id:
            raise ProviderEnrollmentError(
                "provider_source_context_unavailable",
                "The canonical Provider Connection has no Provider Source Context binding. Reconcile the connection before ingesting evidence.",
                http_status=503,
            )
        from app.services.provider_source_context.service import (
            provider_source_context_service,
        )
        from app.services.provider_source_context.models.enums import PSCState

        psc = provider_source_context_service.repository.get_by_provider_connection_id(
            int(workspace_id),
            provider_connection_id,
            db_session=db,
        )
        if psc is None or str(psc.psc_id) != provider_source_context_id:
            raise ProviderEnrollmentError(
                "provider_source_context_unavailable",
                "The canonical Provider Source Context binding is not active in this workspace.",
                http_status=503,
            )
        if psc.state in {PSCState.SUSPENDED, PSCState.REVOKED, PSCState.ARCHIVED}:
            raise ProviderEnrollmentError(
                "provider_source_context_not_ingestable",
                "A suspended, revoked or archived Provider Source Context cannot receive new evidence.",
                http_status=409,
            )

        metadata = dict(enrollment.metadata_json or {})
        environment = str(metadata.get("environment") or "demo").strip().lower()
        account_projection = dict(binding.account_projection_json or {})
        synchronization_id = f"native:{connector.id}:{command.id}"
        synchronization_method = str(command.command_type)
        try:
            evidences = [
                _native_raw_evidence(
                    record,
                    workspace_id=int(workspace_id),
                    provider_key=str(enrollment.provider_key),
                    provider_label=provider_label,
                    provider_connection_id=provider_connection_id,
                    account_ref=selected_account_ref,
                    account_projection=account_projection,
                    environment=environment,
                    synchronization_id=synchronization_id,
                    synchronization_session=str(connector.id),
                    synchronization_batch=str(command.id),
                    sequence=index,
                    connector_id=str(connector.id),
                    connector_version=str(connector.software_version or ""),
                    connector_fingerprint=str(connector.public_key_fingerprint or ""),
                    enrollment_id=str(enrollment.id),
                    provider_source_context_id=provider_source_context_id,
                    command_id=str(command.id),
                    synchronization_method=synchronization_method,
                )
                for index, record in enumerate(records, start=1)
            ]
        except ProviderEnrollmentError:
            raise
        except Exception:
            raise ProviderEnrollmentError(
                "native_evidence_record_invalid",
                "One or more connector evidence records did not match the TTL transport contract.",
                http_status=422,
            ) from None

        if not evidences:
            ingestion = {
                "status": "completed_empty",
                "uea_status": "SUCCESS",
                "raw_evidence_count": 0,
                "processed": 0,
                "registered": 0,
                "duplicates": 0,
                "canonicalized": 0,
                "published": 0,
                "failed": 0,
                "registry_receipt_count": 0,
                "provider_source_context_id": provider_source_context_id,
                "processed_at": datetime.now(timezone.utc).isoformat(),
                **({"sync_window": accepted_sync_window} if accepted_sync_window is not None else {}),
            }
        else:
            uea = synchronizer or desktop_trading_engine.uea
            result = uea.synchronize_batch(evidences)
            metrics = getattr(result, "metrics", None)
            failed_count = int(getattr(metrics, "failed", 0) or 0)
            processed_count = int(getattr(metrics, "processed", 0) or 0)
            registered_count = int(getattr(metrics, "registered", 0) or 0)
            duplicate_count = int(getattr(metrics, "duplicates", 0) or 0)
            result_status = getattr(result, "status", "UNKNOWN")
            result_status = str(getattr(result_status, "value", result_status))
            receipts = getattr(result, "durable_registry_receipts", {})
            receipts_count = len(receipts) if isinstance(receipts, Mapping) else 0
            expected_receipt_hashes = {
                str(evidence.evidence_hash).strip()
                for evidence in evidences
                if str(evidence.evidence_hash or "").strip()
            }
            complete = (
                failed_count == 0
                and processed_count == len(evidences)
                and registered_count + duplicate_count == len(evidences)
                and result_status == "SUCCESS"
                and len(expected_receipt_hashes) == len(evidences)
                and receipts_count == len(expected_receipt_hashes)
            )
            ingestion = {
                "status": "completed" if complete else "partial",
                "uea_status": result_status,
                "raw_evidence_count": len(evidences),
                "processed": processed_count,
                "registered": registered_count,
                "duplicates": duplicate_count,
                "canonicalized": int(getattr(metrics, "canonicalized", 0) or 0),
                "published": int(getattr(metrics, "published", 0) or 0),
                "failed": failed_count,
                "registry_receipt_count": receipts_count,
                "provider_source_context_id": provider_source_context_id,
                "processed_at": datetime.now(timezone.utc).isoformat(),
                **({"sync_window": accepted_sync_window} if accepted_sync_window is not None else {}),
            }
            if complete:
                # The canonical connection only becomes healthy after every
                # submitted record is accepted by the UEA and the durable
                # Registry batch transaction returns successfully. Duplicates
                # are accepted idempotent outcomes; they are not failures.
                connection.status = ConnectionStatus.CONNECTED
                connection.health = ConnectionHealth.HEALTHY
                connection.connected = True
                connection.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
                statistics = connection.statistics
                statistics.synchronization_count = int(statistics.synchronization_count or 0) + 1
                statistics.successful_synchronizations = int(statistics.successful_synchronizations or 0) + 1
                statistics.evidence_packages = int(statistics.evidence_packages or 0) + 1
                statistics.last_synchronization = datetime.now(timezone.utc).replace(tzinfo=None)
                updater = getattr(provider_connections_service.persistence, "update_in_session", None)
                if not callable(updater):
                    raise ProviderEnrollmentError(
                        "canonical_connection_update_unavailable",
                        "TTL cannot persist the successful native synchronization outcome.",
                        http_status=503,
                    )
                updater(db, connection)

                # Evidence acceptance moves a native Provider Source Context
                # out of DRAFT, but does not certify capabilities or activate
                # the PSC. Those remain separate governed operations.
                if psc.state == PSCState.DRAFT:
                    psc = provider_source_context_service.discover_from_connection(
                        workspace_id=int(workspace_id),
                        psc_id=psc.psc_id,
                        actor_id=str(user_id),
                        reason="Native connector evidence completed through UEA and Evidence Registry.",
                        db_session=db,
                    )
                if psc.state in {PSCState.DISCOVERING, PSCState.REFRESHING}:
                    provider_source_context_service.establish(
                        workspace_id=int(workspace_id),
                        psc_id=psc.psc_id,
                        actor_id=str(user_id),
                        reason="Native connector history/incremental evidence is durably registered.",
                        health_state="HEALTHY",
                        discovery_details={
                            "provider_connection_id": provider_connection_id,
                            "connector_id": str(connector.id),
                            "command_id": str(command.id),
                            "evidence_count": len(evidences),
                            "registry_receipt_count": receipts_count,
                            "synchronization_method": synchronization_method,
                        },
                        db_session=db,
                    )

        response["ingestion"] = ingestion
        command.response_json = response
        command.updated_at = datetime.now(timezone.utc)
        db.flush()
        return dict(ingestion)

    @staticmethod
    def _result(enrollment: Any, binding: ProviderConnectionAccountBindingModel, connection: Any) -> dict[str, Any]:
        return {
            "enrollment_id": str(enrollment.id),
            "provider_connection_id": str(binding.provider_connection_id),
            "status": "completed",
            "account_ref": str(binding.account_ref),
            "connection": {
                "id": str(connection.id),
                "provider": str(connection.provider),
                "connection_name": str(connection.connection_name),
                "environment": str(connection.environment.value),
                "status": str(connection.status.value),
                "verified": bool(connection.verified),
                "connector_id": str(binding.connector_id) if binding.connector_id else None,
            },
        }


native_connector_enrollment_adapter = NativeConnectorEnrollmentAdapter()


__all__ = ["NativeConnectorEnrollmentAdapter", "native_connector_enrollment_adapter"]
