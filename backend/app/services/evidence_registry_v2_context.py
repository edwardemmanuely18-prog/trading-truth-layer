from __future__ import annotations

"""
TTL V2 Canonical Evidence Context

Read-only context resolver shared by TPS V2 and TVS V2.

Canonical boundary:
    Evidence Acquisition
        -> V2 Evidence Registry
        -> this read-only context
        -> TPS / TVS

This module never mutates the registry and never talks to provider adapters.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence
import json


TRADING_TYPES = {
    "trade", "trades", "deal", "deals", "history", "historical_trade",
    "historical_trades", "incremental_trade", "incremental_trades",
}
EXECUTION_TYPES = {"execution", "executions", "order", "orders"}
POSITION_TYPES = {"position", "positions"}
CAPITAL_TYPES = {
    "account", "accounts", "balance", "balances", "equity", "equities",
    "margin", "margins", "buying_power", "cash", "cash_balance",
    "cash_transfer", "cash_transfers", "funding", "funding_event",
    "financing", "settlement", "settlement_instruction",
    "settlement_confirmation", "custody", "custody_holding",
    "collateral", "payment", "payments", "portfolio", "portfolio_snapshot",
}
INFRASTRUCTURE_TYPES = {
    "terminal", "user", "broker", "server", "gateway", "session",
    "authentication", "endpoint", "connection", "provider",
    "provider_metadata", "account_configuration", "configuration",
    "synchronization", "synchronization_event", "activity", "activities",
    "metadata", "snapshot",
}
VERIFICATION_TYPES = {
    "verification", "verification_event", "verification_events",
    "integrity", "integrity_event", "audit", "audit_event",
}
DOCUMENT_TYPES = {
    "statement", "broker_statement", "bank_statement", "document", "documents",
    "corporate_action", "corporate_actions", "letter_of_credit",
    "bank_guarantee", "compliance_document",
}


def _norm(value: Any) -> str:
    return str(value or "").strip().lower().replace("-", "_").replace(" ", "_")


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}
    if hasattr(value, "__dict__"):
        return dict(vars(value))
    return {}


def _first(mapping: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    lowered = {str(k).lower(): v for k, v in mapping.items()}
    for key in keys:
        value = lowered.get(key.lower())
        if value is not None:
            return value
    return None


def _deep_value(payload: Any, *keys: str) -> Any:
    if not isinstance(payload, Mapping):
        return None
    direct = _first(payload, *keys)
    if direct is not None:
        return direct
    for value in payload.values():
        if isinstance(value, Mapping):
            found = _deep_value(value, *keys)
            if found is not None:
                return found
    return None


def _parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        try:
            dt = datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    else:
        raw = str(value).strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    if hasattr(value, "value"):
        return _json_value(value.value)
    if hasattr(value, "__dict__"):
        return _json_value(vars(value))
    return str(value)


@dataclass(slots=True, frozen=True)
class RegistryEvidence:
    canonical_evidence_id: str
    evidence_type: str
    workspace_id: int
    provider_id: str | None
    provider_name: str | None
    provider_platform: str | None
    broker_server: str | None
    broker_account_id: str | None
    broker_account_name: str | None
    evidence_hash: str | None
    evidence_version: int
    lifecycle: str
    synchronization_batch: str | None
    synchronization_session: str | None
    registered_at: datetime | None
    metadata: dict[str, Any] = field(default_factory=dict)
    canonical_payload: dict[str, Any] = field(default_factory=dict)
    provenance_payload: dict[str, Any] = field(default_factory=dict)

    @property
    def normalized_type(self) -> str:
        return _norm(self.evidence_type)

    @property
    def business_key(self) -> str:
        payload = self.canonical_payload
        provider_ids = self.provenance_payload
        candidates = (
            _deep_value(payload, "trade_id", "tradeId", "id"),
            _deep_value(payload, "order_id", "orderId"),
            _deep_value(payload, "deal_id", "dealId"),
            _deep_value(payload, "execution_id", "executionId"),
            _deep_value(provider_ids, "original_trade_id", "trade_id"),
            _deep_value(provider_ids, "original_order_id", "order_id"),
            _deep_value(provider_ids, "original_deal_id", "deal_id"),
            _deep_value(provider_ids, "original_execution_id", "execution_id"),
        )
        for value in candidates:
            if value is not None and str(value).strip():
                return f"{self.normalized_type}:{value}"
        return f"{self.normalized_type}:{self.canonical_evidence_id}"

    def observation_time(self) -> datetime | None:
        payload = self.canonical_payload
        for key in (
            "executed_at", "opened_at", "closed_at", "timestamp", "observed_at",
            "event_time", "effective_at", "occurred_at", "as_of", "date", "time",
        ):
            value = _deep_value(payload, key)
            parsed = _parse_datetime(value)
            if parsed:
                return parsed
        return self.registered_at


@dataclass(slots=True, frozen=True)
class EvidenceScope:
    kind: str
    workspace_id: int
    claim_id: int | None = None
    period_start: datetime | None = None
    period_end: datetime | None = None
    member_ids: frozenset[str] = frozenset()
    symbols: frozenset[str] = frozenset()
    excluded_trade_ids: frozenset[str] = frozenset()
    locked_trade_ids: frozenset[str] = frozenset()


@dataclass(slots=True)
class EvidenceContext:
    scope: EvidenceScope
    records: list[RegistryEvidence]
    evidence_type_counts: dict[str, int]
    provider_counts: dict[str, int]
    lifecycle_counts: dict[str, int]
    source_diversity: int
    latest_observation: datetime | None
    oldest_observation: datetime | None

    @property
    def evidence_count(self) -> int:
        return len(self.records)

    @property
    def evidence_types(self) -> set[str]:
        return set(self.evidence_type_counts)

    def by_types(self, allowed: Iterable[str]) -> list[RegistryEvidence]:
        wanted = {_norm(v) for v in allowed}
        return [r for r in self.records if r.normalized_type in wanted]

    def summary(self) -> dict[str, Any]:
        return {
            "scope": self.scope.kind,
            "workspace_id": self.scope.workspace_id,
            "claim_id": self.scope.claim_id,
            "evidence_count": self.evidence_count,
            "evidence_type_counts": dict(self.evidence_type_counts),
            "provider_counts": dict(self.provider_counts),
            "lifecycle_counts": dict(self.lifecycle_counts),
            "source_diversity": self.source_diversity,
            "latest_observation": (
                self.latest_observation.isoformat()
                if self.latest_observation else None
            ),
            "oldest_observation": (
                self.oldest_observation.isoformat()
                if self.oldest_observation else None
            ),
        }


class EvidenceRegistryContextReader:
    """
    Read-only registry reader.

    Production behavior reads the PostgreSQL-backed V2 Evidence Registry.
    Tests can inject `records=` to avoid database access.
    """

    def __init__(self, records: Sequence[RegistryEvidence] | None = None):
        self._records = list(records) if records is not None else None

    def _load_workspace_records(self, workspace_id: int) -> list[RegistryEvidence]:
        if self._records is not None:
            return [r for r in self._records if r.workspace_id == workspace_id]

        try:
            from app.core.db import SessionLocal
            from app.models.evidence_registry import EvidenceRegistryModel
        except Exception as exc:  # pragma: no cover - environment-specific
            raise RuntimeError(
                "V2 Evidence Registry persistence is unavailable."
            ) from exc

        db = SessionLocal()
        try:
            models = (
                db.query(EvidenceRegistryModel)
                .filter(EvidenceRegistryModel.workspace_id == workspace_id)
                .order_by(EvidenceRegistryModel.registered_at.desc())
                .all()
            )
            return [self._from_model(model) for model in models]
        finally:
            db.close()

    @staticmethod
    def _from_model(model: Any) -> RegistryEvidence:
        provider_name = getattr(model, "provider_name", None)
        provider_platform = getattr(model, "provider_platform", None)
        metadata = _as_dict(getattr(model, "metadata_payload", None))
        canonical_payload = _as_dict(getattr(model, "canonical_payload", None))
        provenance_payload = _as_dict(
            getattr(model, "provenance_payload", None)
        )

        return RegistryEvidence(
            canonical_evidence_id=str(model.canonical_evidence_id),
            evidence_type=str(model.evidence_type),
            workspace_id=int(model.workspace_id),
            provider_id=getattr(model, "provider_id", None),
            provider_name=provider_name,
            provider_platform=provider_platform,
            broker_server=getattr(model, "broker_server", None),
            broker_account_id=getattr(model, "broker_account_id", None),
            broker_account_name=getattr(model, "broker_account_name", None),
            evidence_hash=getattr(model, "evidence_hash", None),
            evidence_version=int(getattr(model, "evidence_version", 1) or 1),
            lifecycle=str(getattr(model, "lifecycle", "")),
            synchronization_batch=getattr(
                model, "synchronization_batch", None
            ),
            synchronization_session=getattr(
                model, "synchronization_session", None
            ),
            registered_at=_parse_datetime(getattr(model, "registered_at", None)),
            metadata=metadata,
            canonical_payload=canonical_payload,
            provenance_payload=provenance_payload,
        )

    @staticmethod
    def _scope_for_claim(claim: Any) -> EvidenceScope:
        def _json_set(value: Any) -> frozenset[str]:
            try:
                parsed = json.loads(value or "[]")
                return frozenset(str(x).strip().upper() for x in parsed)
            except (TypeError, ValueError):
                return frozenset()

        return EvidenceScope(
            kind="claim",
            workspace_id=int(claim.workspace_id),
            claim_id=int(claim.id),
            period_start=_parse_datetime(getattr(claim, "period_start", None)),
            period_end=_parse_datetime(getattr(claim, "period_end", None)),
            member_ids=frozenset(
                str(x).strip() for x in _json_set(
                    getattr(claim, "included_member_ids_json", "[]")
                )
            ),
            symbols=_json_set(getattr(claim, "included_symbols_json", "[]")),
            excluded_trade_ids=_json_set(
                getattr(claim, "excluded_trade_ids_json", "[]")
            ),
            locked_trade_ids=_json_set(
                getattr(claim, "locked_trade_ids_json", "[]")
            ),
        )

    @staticmethod
    def _scope_for_workspace(workspace_id: int) -> EvidenceScope:
        return EvidenceScope(kind="workspace", workspace_id=int(workspace_id))

    @staticmethod
    def _matches_scope(record: RegistryEvidence, scope: EvidenceScope) -> bool:
        if scope.period_start or scope.period_end:
            observed = record.observation_time()
            if observed is not None:
                if scope.period_start and observed < scope.period_start:
                    return False
                if scope.period_end and observed > scope.period_end:
                    return False

        symbol = _deep_value(
            record.canonical_payload,
            "symbol", "instrument", "ticker",
        )
        if isinstance(symbol, Mapping):
            symbol = _first(symbol, "symbol", "name", "code")
        symbol_text = str(symbol or "").strip().upper()
        if scope.symbols and symbol_text and symbol_text not in scope.symbols:
            return False

        member = _deep_value(
            record.canonical_payload,
            "member_id", "memberId", "member", "owner_id", "issuer_member_id",
        )
        if scope.member_ids and member is not None:
            if str(member).strip() not in scope.member_ids:
                return False

        ids_to_check = {
            str(v).strip().upper()
            for v in (
                record.broker_account_id,
                _deep_value(record.canonical_payload, "trade_id", "tradeId", "id"),
                _deep_value(record.canonical_payload, "ticket_id", "ticketId"),
                _deep_value(record.provenance_payload, "original_ticket_id"),
            )
            if v is not None
        }
        if scope.excluded_trade_ids and ids_to_check.intersection(
            scope.excluded_trade_ids
        ):
            return False

        if scope.locked_trade_ids:
            type_name = record.normalized_type
            trade_like = type_name in TRADING_TYPES
            if trade_like:
                if not ids_to_check.intersection(scope.locked_trade_ids):
                    return False

        return True

    @classmethod
    def _build_context(
        cls,
        records: Sequence[RegistryEvidence],
        scope: EvidenceScope,
    ) -> EvidenceContext:
        filtered = [r for r in records if cls._matches_scope(r, scope)]
        type_counts: dict[str, int] = {}
        provider_counts: dict[str, int] = {}
        lifecycle_counts: dict[str, int] = {}

        observations: list[datetime] = []
        for record in filtered:
            t = record.normalized_type
            type_counts[t] = type_counts.get(t, 0) + 1

            provider = record.provider_name or record.provider_platform or "UNKNOWN"
            provider_counts[provider] = provider_counts.get(provider, 0) + 1

            lifecycle = _norm(record.lifecycle)
            lifecycle_counts[lifecycle] = lifecycle_counts.get(lifecycle, 0) + 1

            observed = record.observation_time()
            if observed:
                observations.append(observed)

        observations.sort()

        return EvidenceContext(
            scope=scope,
            records=filtered,
            evidence_type_counts=type_counts,
            provider_counts=provider_counts,
            lifecycle_counts=lifecycle_counts,
            source_diversity=len(provider_counts),
            latest_observation=observations[-1] if observations else None,
            oldest_observation=observations[0] if observations else None,
        )

    def workspace_context(self, workspace_id: int) -> EvidenceContext:
        scope = self._scope_for_workspace(workspace_id)
        return self._build_context(
            self._load_workspace_records(workspace_id),
            scope,
        )

    def claim_context(self, claim: Any) -> EvidenceContext:
        scope = self._scope_for_claim(claim)
        return self._build_context(
            self._load_workspace_records(int(claim.workspace_id)),
            scope,
        )
