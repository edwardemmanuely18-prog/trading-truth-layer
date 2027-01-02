"""
Trading Truth Layer (TTL)

V2 Evidence Registry

SQLAlchemy-backed durable persistence.
"""

from __future__ import annotations

import logging
import re
import time

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from typing import Any, Iterable
from collections.abc import Callable, Iterator, Mapping

from sqlalchemy.orm import Session, defer

from sqlalchemy import and_, case, cast, func, or_, tuple_, Text, select, literal, false
from sqlalchemy.exc import OperationalError
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.db import SessionLocal
from app.services.entitlements_v2.canonical_record_capacity import record_new_canonical_records
from app.services.institutional_evidence_connectivity.performance_diagnostics import get_performance_logger
from app.models.evidence_registry import EvidenceRegistryModel
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceRegistryRecord,
    ProviderIdentity,
)
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceLifecycle,
)

logger = logging.getLogger(__name__)
perf_logger = get_performance_logger(__name__)


from .base import (  # noqa: E402
    BaseEvidenceRegistryPersistence,
    EvidenceRegistryPersistenceItem,
)
from .search_expressions import registry_discovery_normalized_search_predicate  # noqa: E402
from app.services.data_governance_v2.registration_context import (  # noqa: E402
    attach_registered_evidence_context,
    resolve_registered_evidence_context,
)


def _evidence_type_filter_expression(normalized_types: list[str]):
    """Match the normalized evidence-type functional index expression."""
    return func.upper(EvidenceRegistryModel.evidence_type).in_(normalized_types)


def _apply_workspace_registry_filters(
    query,
    *,
    evidence_type: str | None = None,
    evidence_types: list[str] | None = None,
    provider_name: str | None = None,
    lifecycle: str | None = None,
    evidence_class: str | None = None,
):
    """Apply canonical Registry filters without changing workspace scope."""
    normalized_types = sorted(
        {str(value).strip().upper() for value in (evidence_types or ()) if str(value).strip()}
    )
    if normalized_types:
        query = query.filter(_evidence_type_filter_expression(normalized_types))
    elif evidence_type and str(evidence_type).strip():
        query = query.filter(
            func.upper(EvidenceRegistryModel.evidence_type) == str(evidence_type).strip().upper()
        )

    if provider_name and str(provider_name).strip():
        query = query.filter(
            func.lower(func.trim(EvidenceRegistryModel.provider_name)) == str(provider_name).strip().lower()
        )
    if lifecycle and str(lifecycle).strip():
        query = query.filter(
            func.upper(func.trim(EvidenceRegistryModel.lifecycle)) == str(lifecycle).strip().upper()
        )
    if evidence_class and str(evidence_class).strip():
        metadata_class = EvidenceRegistryModel.metadata_payload["evidence_class"].as_string()
        normalized_class = str(evidence_class).strip().upper()
        if normalized_class == "UNCLASSIFIED":
            query = query.filter(
                or_(
                    metadata_class.is_(None),
                    func.trim(metadata_class) == "",
                    func.upper(func.trim(metadata_class)) == "UNCLASSIFIED",
                )
            )
        else:
            query = query.filter(func.upper(func.trim(metadata_class)) == normalized_class)
    return query


def _apply_claim_account_scope_filter(query, account_scope_filter: dict[str, Any] | None):
    """Apply exact canonical-account/source-binding pairs to a claim query.

    Account IDs and connection/PSC IDs must remain paired. A source connection
    can expose multiple native accounts, so independent IN lists would permit
    cross-account matches. Unresolved explicit account scope always returns
    zero rows rather than widening the query.
    """
    if account_scope_filter is None:
        return query

    if str(account_scope_filter.get("status") or "").strip().upper() != "RESOLVED":
        return query.filter(false())

    account_filters = tuple(account_scope_filter.get("account_source_filters") or ())
    if not account_filters:
        return query.filter(false())

    account_predicates = []
    for account_filter in account_filters:
        if not isinstance(account_filter, dict):
            return query.filter(false())
        native_id = str(account_filter.get("broker_account_id") or "").strip()
        if not native_id:
            return query.filter(false())

        source_predicates = []
        psc_ids = tuple(dict.fromkeys(
            str(value).strip()
            for value in (account_filter.get("provider_source_context_ids") or ())
            if str(value).strip()
        ))
        connection_ids = tuple(dict.fromkeys(
            str(value).strip()
            for value in (account_filter.get("provider_connection_ids") or ())
            if str(value).strip()
        ))
        def _json_source_match(column, aliases: tuple[str, ...], values: tuple[str, ...]):
            if not values:
                return None
            expressions = []
            for alias in aliases:
                expressions.append(column[alias].as_string().in_(values))
                expressions.append(column["metadata"][alias].as_string().in_(values))
                expressions.append(column["custom_fields"][alias].as_string().in_(values))
                expressions.append(column["metadata"]["custom_fields"][alias].as_string().in_(values))
            return or_(*expressions)

        source_columns = (
            EvidenceRegistryModel.metadata_payload,
            EvidenceRegistryModel.canonical_payload,
            EvidenceRegistryModel.provenance_payload,
        )
        if psc_ids:
            for column in source_columns:
                predicate = _json_source_match(
                    column,
                    ("provider_source_context_id", "psc_id", "source_context_id"),
                    psc_ids,
                )
                if predicate is not None:
                    source_predicates.append(predicate)
        if connection_ids:
            for column in source_columns:
                predicate = _json_source_match(
                    column,
                    ("provider_connection_id", "source_connection_id", "connection_id"),
                    connection_ids,
                )
                if predicate is not None:
                    source_predicates.append(predicate)
        if not source_predicates:
            return query.filter(false())

        account_predicates.append(and_(
            EvidenceRegistryModel.broker_account_id == native_id,
            or_(*source_predicates),
        ))

    if not account_predicates:
        return query.filter(false())
    return query.filter(or_(*account_predicates))



def _registry_keyset_cursor_expression(
    cursor_registered_at: datetime,
    cursor_evidence_id: str,
):
    """Return a lexicographic cursor predicate matching the DESC registry order.

    Both cursor columns are NOT NULL in the durable model. The row comparison
    is equivalent to the former expanded OR predicate and aligns with the
    composite (registered_at, canonical_evidence_id) index suffix.
    """
    return tuple_(
        EvidenceRegistryModel.registered_at,
        EvidenceRegistryModel.canonical_evidence_id,
    ) < tuple_(cursor_registered_at, cursor_evidence_id)


class DatabaseEvidenceRegistryPersistence(
    BaseEvidenceRegistryPersistence
):
    """
    PostgreSQL-backed V2 Evidence Registry persistence.

    A fresh database session is created for each operation.
    """

    def __init__(
        self,
        session_factory=SessionLocal,
        *,
        governance_resolver: Callable[..., Mapping[str, Any]] | None = None,
        registry_batch_event_writer: Callable[..., Any] | None = None,
    ) -> None:
        self.session_factory = session_factory
        # Optional injection exists for deterministic persistence tests. The
        # production singleton uses the canonical DG V2 record-path resolver.
        self._governance_resolver = governance_resolver
        # Optional injection exposes the same transaction boundary to tests.
        # Production uses the canonical Event Intelligence batch-event adapter.
        self._registry_batch_event_writer = registry_batch_event_writer
        # A ContextVar scopes reuse to one synchronous UEA batch/task. It avoids
        # a shared mutable Session on the persistence singleton, so concurrent
        # requests never borrow each other's transaction/session.
        self._active_batch_session: ContextVar[Session | None] = ContextVar(
            f"ttl_evidence_registry_batch_session_{id(self)}",
            default=None,
        )

    def _write_registry_batch_events(
        self,
        db: Session,
        *,
        workspace_id: int,
        records: Iterable[EvidenceRegistryPersistenceItem],
    ) -> None:
        """Write batch-level Event Intelligence rows in the Registry transaction."""
        writer = self._registry_batch_event_writer
        if writer is None:
            from app.services.event_intelligence_v2.registry_batch import (
                record_evidence_registry_batch_events,
            )
            writer = record_evidence_registry_batch_events
        writer(db, workspace_id=int(workspace_id), records=tuple(records))

    # ========================================================
    # Session
    # ========================================================

    def _registered_evidence_context(self, db: Session, *, workspace_id: int) -> dict[str, Any] | None:
        """Resolve classification on the same DB Session/transaction as the write."""
        return resolve_registered_evidence_context(
            db,
            workspace_id=workspace_id,
            resolver=self._governance_resolver,
        )

    @staticmethod
    def _attach_registered_evidence_context(
        model: EvidenceRegistryModel,
        context: dict[str, Any] | None,
    ) -> None:
        model.metadata_payload = attach_registered_evidence_context(
            model.metadata_payload,
            context,
        )

    def _session(self) -> Session:
        active = self._active_batch_session.get()
        return active if active is not None else self.session_factory()

    def _is_active_batch_session(self, db: Session) -> bool:
        return self._active_batch_session.get() is db

    def _close_operation_session(self, db: Session) -> None:
        # A session borrowed from batch_session_scope belongs to the outer
        # synchronizer wrapper. Closing it here would force the next persistence
        # operation to check out another connection and repeat pool pre-ping.
        if not self._is_active_batch_session(db):
            self._close_session_safely(db)

    @contextmanager
    def batch_session_scope(self) -> Iterator[Session]:
        """Reuse one request-scoped Session across UEA prefetch and batch save.

        The caller performs a workspace-scoped duplicate SELECT and, after
        in-memory canonicalization, the conflict-safe bulk INSERT in the same
        short-lived Session/transaction. PostgreSQL's normal READ COMMITTED
        semantics remain in force; unique constraints and INSERT ON CONFLICT
        remain authoritative for concurrent writers. The Session is never
        stored globally outside this ContextVar scope.
        """
        active = self._active_batch_session.get()
        if active is not None:
            # Nested batch calls in the same context reuse the outer scope.
            yield active
            return

        started = time.perf_counter()
        session = self.session_factory()
        token = self._active_batch_session.set(session)
        outcome = "SUCCESS"
        body_failed = False
        try:
            yield session
        except BaseException:
            outcome = "FAILED"
            body_failed = True
            raise
        finally:
            self._active_batch_session.reset(token)
            try:
                self._close_session_safely(session)
            except Exception:
                outcome = "CLOSE_FAILED"
                logger.exception("Failed to close UEA batch-scoped Evidence Registry session.")
                if not body_failed:
                    raise
            finally:
                perf_logger.info(
                    "TTL_PERF event=registry_batch_session_scope_complete elapsed_ms=%.3f outcome=%s",
                    (time.perf_counter() - started) * 1000.0,
                    outcome,
                )

    @staticmethod
    def _is_closed_connection_error(error: OperationalError) -> bool:
        """
        Return True only for retryable database-connection loss.

        SQLAlchemy exposes connection-invalidated state on disconnect errors;
        that signal is preferred over string matching. Conservative message
        fallbacks cover DBAPI/driver variants while ordinary SQL, schema,
        constraint, and programming errors remain non-retryable.
        """
        if bool(getattr(error, "connection_invalidated", False)):
            return True

        original = getattr(error, "orig", None)
        message = str(original or error).lower()

        return any(
            marker in message
            for marker in (
                "ssl connection has been closed unexpectedly",
                "server closed the connection unexpectedly",
                "connection reset by peer",
                "connection already closed",
                "connection is closed",
                "connection not open",
            )
        )

    def _close_session_safely(self, db: Session) -> None:
        """
        Close a Session without allowing a dead PostgreSQL socket to mask the
        actual operation result.

        Normal Sessions are simply closed. If Session.close() itself exposes
        a recognized disconnect, the Session is invalidated locally and no
        application-wide Engine disposal occurs.
        """
        try:
            db.close()
        except OperationalError as error:
            if not self._is_closed_connection_error(error):
                raise

            try:
                db.invalidate()
            except Exception:
                pass

    @staticmethod
    def _invalidate_session_after_connection_failure(db: Session) -> None:
        """
        Tear down only the failed Session before a bounded read retry.

        The shared SQLAlchemy Engine/pool remains alive so unrelated requests
        can continue using healthy pooled connections.
        """
        try:
            db.rollback()
        except Exception:
            pass

        try:
            db.invalidate()
        except Exception:
            pass

        try:
            db.close()
        except Exception:
            pass

    # ========================================================
    # Serialization helpers
    # ========================================================

    @staticmethod
    def _json_safe(
        value: Any,
    ) -> Any:

        if value is None:
            return None

        if isinstance(value, datetime):
            return value.isoformat()

        if is_dataclass(value) and not isinstance(value, type):
            return DatabaseEvidenceRegistryPersistence._json_safe(asdict(value))

        if isinstance(value, dict):
            return {
                str(key): DatabaseEvidenceRegistryPersistence._json_safe(
                    item
                )
                for key, item in value.items()
            }

        if isinstance(value, (list, tuple)):
            return [
                DatabaseEvidenceRegistryPersistence._json_safe(
                    item
                )
                for item in value
            ]

        if hasattr(value, "value"):
            return value.value

        if hasattr(value, "__dict__"):
            return {
                str(key): DatabaseEvidenceRegistryPersistence._json_safe(
                    item
                )
                for key, item in vars(value).items()
            }

        return value

    @staticmethod
    def _evidence_type(
        record: EvidenceRegistryRecord,
    ) -> str:

        if hasattr(
            record.evidence_type,
            "value",
        ):
            return str(
                record.evidence_type.value
            )

        return str(
            record.evidence_type
        )

    @staticmethod
    def _lifecycle(
        record: EvidenceRegistryRecord,
    ) -> str:

        if hasattr(
            record.lifecycle,
            "value",
        ):
            return str(
                record.lifecycle.value
            )

        return str(
            record.lifecycle
        )

    # ========================================================
    # Domain -> Database
    # ========================================================

    @classmethod
    def _to_model(
        cls,
        record: EvidenceRegistryRecord,
        *,
        canonical_payload: dict[str, Any] | None = None,
        provenance_payload: dict[str, Any] | None = None,
        payload_hash: str | None = None,
        evidence_payload_size: int | None = None,
    ) -> EvidenceRegistryModel:

        provider = record.provider

        return EvidenceRegistryModel(
            canonical_evidence_id=(
                record.canonical_evidence_id
            ),
            workspace_id=record.workspace_id,
            provider_id=record.provider_id,

            evidence_type=cls._evidence_type(
                record
            ),
            evidence_hash=record.evidence_hash,
            evidence_version=record.evidence_version,
            lifecycle=cls._lifecycle(record),

            synchronization_batch=(
                record.synchronization_batch
            ),
            synchronization_session=(
                record.synchronization_session
            ),
            registered_at=record.registered_at,

            provider_name=provider.provider_name,
            provider_platform=provider.provider_platform,
            broker_server=provider.broker_server,
            broker_account_id=provider.broker_account_id,
            broker_account_name=provider.broker_account_name,
            account_state=provider.account_state,
            account_currency=provider.account_currency,

            original_ticket_id=(
                provider.original_ticket_id
            ),
            original_order_id=(
                provider.original_order_id
            ),
            original_deal_id=(
                provider.original_deal_id
            ),
            original_position_id=(
                provider.original_position_id
            ),
            original_execution_id=(
                provider.original_execution_id
            ),

            metadata_payload=(
                cls._json_safe(
                    record.metadata
                )
            ),
            canonical_payload=(
                cls._json_safe(
                    canonical_payload
                )
                if canonical_payload is not None
                else None
            ),
            provenance_payload=(
                cls._json_safe(
                    provenance_payload
                )
                if provenance_payload is not None
                else None
            ),
            payload_hash=payload_hash,
            evidence_payload_size=evidence_payload_size,
        )

    # ========================================================
    # Database -> Domain
    # ========================================================

    @staticmethod
    def _to_domain(
        model: EvidenceRegistryModel,
        *,
        include_payload: bool = False,
    ) -> EvidenceRegistryRecord:

        provider = ProviderIdentity(
            provider_name=model.provider_name,
            provider_platform=model.provider_platform,
            broker_server=model.broker_server,
            broker_account_id=model.broker_account_id,
            broker_account_name=model.broker_account_name,
            account_state=model.account_state,
            account_currency=model.account_currency,
            original_ticket_id=model.original_ticket_id,
            original_order_id=model.original_order_id,
            original_deal_id=model.original_deal_id,
            original_position_id=model.original_position_id,
            original_execution_id=model.original_execution_id,
        )

        evidence_type = model.evidence_type

        lifecycle = model.lifecycle

        try:
            evidence_type = (
                __import__(
                    "app.services.universal_evidence_adapter.domain.transport.raw_evidence",
                    fromlist=["EvidenceType"],
                ).EvidenceType(
                    evidence_type
                )
            )
        except (ValueError, TypeError):
            pass

        try:
            lifecycle = EvidenceLifecycle(
                lifecycle
            )
        except (ValueError, TypeError):
            pass

        metadata = dict(model.metadata_payload or {})

        if include_payload:
            metadata["__ttl_canonical_payload"] = (
                model.canonical_payload or {}
            )
            metadata["__ttl_provenance_payload"] = (
                model.provenance_payload or {}
            )

        return EvidenceRegistryRecord(
            canonical_evidence_id=(
                model.canonical_evidence_id
            ),
            provider=provider,
            workspace_id=model.workspace_id,
            provider_id=model.provider_id,
            evidence_hash=model.evidence_hash,
            evidence_type=evidence_type,
            evidence_version=model.evidence_version,
            lifecycle=lifecycle,
            synchronization_batch=(
                model.synchronization_batch
            ),
            synchronization_session=(
                model.synchronization_session
            ),
            registered_at=model.registered_at,
            metadata=metadata,
        )

    # ========================================================
    # CRUD
    # ========================================================

    def save(
        self,
        record: EvidenceRegistryRecord,
        *,
        canonical_payload: dict[str, Any] | None = None,
        provenance_payload: dict[str, Any] | None = None,
        payload_hash: str | None = None,
        evidence_payload_size: int | None = None,
        db_session: Session | None = None,
    ) -> None:
        """Persist one canonical record, optionally within an owning request transaction.

        The caller-supplied session is never committed, rolled back or closed here.
        This lets governed domain services append their own audit event in the same
        PostgreSQL transaction without resetting workspace RLS context.
        """
        owns_session = db_session is None
        db = db_session or self._session()

        try:
            existing = (
                db.query(
                    EvidenceRegistryModel
                )
                .filter(
                    EvidenceRegistryModel.canonical_evidence_id
                    == record.canonical_evidence_id
                )
                .first()
            )

            if existing is not None:
                raise ValueError(
                    "V2 evidence registry record "
                    f"'{record.canonical_evidence_id}' "
                    "already exists."
                )

            if record.workspace_id is None:
                raise ValueError("REGISTERED_EVIDENCE persistence requires a workspace_id.")
            governance_context = self._registered_evidence_context(
                db,
                workspace_id=record.workspace_id,
            )
            model = self._to_model(
                record,
                canonical_payload=canonical_payload,
                provenance_payload=provenance_payload,
                payload_hash=payload_hash,
                evidence_payload_size=evidence_payload_size,
            )
            self._attach_registered_evidence_context(model, governance_context)
            db.add(model)
            # Flush proves the durable source row is insertable. Metering runs
            # after that boundary and before the owning transaction commits.
            db.flush()
            record_new_canonical_records(
                db,
                workspace_id=int(model.workspace_id),
                records=[{
                    "canonical_evidence_id": model.canonical_evidence_id,
                    "workspace_id": model.workspace_id,
                    "evidence_hash": model.evidence_hash,
                    "registered_at": model.registered_at,
                }],
            )
            if owns_session:
                db.commit()

        except Exception:
            if owns_session:
                db.rollback()
            raise

        finally:
            if owns_session:
                db.close()

    def save_many(
        self,
        items: list[EvidenceRegistryPersistenceItem],
    ) -> None:
        """Persist a batch atomically, preserving the legacy no-return contract."""
        self.save_many_with_receipts(items)

    def save_many_with_receipts(
        self,
        items: list[EvidenceRegistryPersistenceItem],
    ) -> dict[str, dict[str, Any]]:
        """Atomically persist a batch and return commit-acknowledged receipts.

        PostgreSQL and SQLite use conflict-safe INSERT .. ON CONFLICT DO NOTHING
        .. RETURNING so the normal new-record path does not spend a separate
        round trip probing existing hashes/canonical IDs before inserting. The
        database primary key and workspace/hash unique index remain authoritative.

        Receipt readback is limited to hashes not covered by INSERT RETURNING,
        which occurs for idempotent retries or a concurrent uniqueness conflict.
        The legacy preflight path remains available for other SQL dialects.
        No receipt is exposed until the transaction commit succeeds.
        """
        if not items:
            return {}

        workspace_ids = {item.record.workspace_id for item in items}
        if None in workspace_ids or len(workspace_ids) != 1:
            raise ValueError(
                "Evidence Registry save_many requires one non-null workspace_id per batch; "
                "split cross-workspace evidence into separate transactions."
            )
        batch_workspace_id = next(iter(workspace_ids))

        persistence_perf_started = time.perf_counter()
        eligible_item_count = 0
        attempted_model_count = 0
        inserted_row_count = 0
        receipt_count = 0
        existing_lookup_query_count = 0
        fallback_receipt_query_count = 0
        fallback_receipt_readback_ms = 0.0
        persistence_mode = "LEGACY_PRECHECK"
        persistence_status = "SUCCESS"
        db = self._session()

        try:
            requested_hashes = {
                str(item.record.evidence_hash).strip()
                for item in items
                if str(item.record.evidence_hash).strip()
            }
            receipts: dict[str, dict[str, Any]] = {}
            eligible_items: list[EvidenceRegistryPersistenceItem] = []

            try:
                dialect_name = db.get_bind().dialect.name
            except Exception:
                dialect_name = ""

            insert_builder = {
                "postgresql": postgresql_insert,
                "sqlite": sqlite_insert,
            }.get(dialect_name)

            if insert_builder is not None:
                persistence_mode = "CONFLICT_SAFE_INSERT_RETURNING"
                # Hashes are deduplicated in memory exactly as in the former
                # save-many path. A repeated canonical ID with a different hash
                # is malformed input and must fail the whole transaction rather
                # than silently committing only part of the batch.
                seen_hashes: set[str] = set()
                seen_canonical_ids: set[str] = set()
                for item in items:
                    canonical_id = str(item.record.canonical_evidence_id or "").strip()
                    evidence_hash = str(item.record.evidence_hash or "").strip()
                    if evidence_hash and evidence_hash in seen_hashes:
                        continue
                    if canonical_id and canonical_id in seen_canonical_ids:
                        raise ValueError(
                            "Evidence Registry batch contains a repeated canonical_evidence_id "
                            "with a distinct evidence hash."
                        )
                    if canonical_id:
                        seen_canonical_ids.add(canonical_id)
                    if evidence_hash:
                        seen_hashes.add(evidence_hash)
                    eligible_items.append(item)
            else:
                # Conservative compatibility path for other SQL dialects.
                # Preserve the prior projected read-before-write logic.
                existing_ids: set[str] = set()
                for chunk_start in range(0, len(items), 400):
                    item_chunk = items[chunk_start:chunk_start + 400]
                    canonical_ids = list(dict.fromkeys(
                        str(item.record.canonical_evidence_id)
                        for item in item_chunk
                        if item.record.canonical_evidence_id
                    ))
                    chunk_hashes = sorted({
                        str(item.record.evidence_hash).strip()
                        for item in item_chunk
                        if str(item.record.evidence_hash).strip()
                    })
                    predicates = []
                    if canonical_ids:
                        predicates.append(EvidenceRegistryModel.canonical_evidence_id.in_(canonical_ids))
                    if chunk_hashes:
                        predicates.append(and_(
                            EvidenceRegistryModel.workspace_id == batch_workspace_id,
                            EvidenceRegistryModel.evidence_hash.in_(chunk_hashes),
                        ))
                    if not predicates:
                        continue

                    existing_lookup_query_count += 1
                    rows = (
                        db.query(
                            EvidenceRegistryModel.canonical_evidence_id,
                            EvidenceRegistryModel.workspace_id,
                            EvidenceRegistryModel.evidence_hash,
                            EvidenceRegistryModel.evidence_type,
                            EvidenceRegistryModel.registered_at,
                        )
                        .filter(or_(*predicates))
                        .order_by(EvidenceRegistryModel.registered_at.asc())
                        .all()
                    )
                    for canonical_id, row_workspace_id, row_hash, evidence_type, registered_at in rows:
                        if canonical_id is not None:
                            existing_ids.add(str(canonical_id))
                        if (
                            row_hash is not None
                            and row_workspace_id == batch_workspace_id
                            and str(row_hash) in requested_hashes
                        ):
                            receipts.setdefault(str(row_hash), {
                                "canonical_evidence_id": str(canonical_id),
                                "workspace_id": int(row_workspace_id),
                                "evidence_hash": str(row_hash),
                                "evidence_type": evidence_type,
                                "registered_at": registered_at,
                            })

                existing_hashes = set(receipts)
                seen_hashes: set[str] = set()
                seen_canonical_ids: set[str] = set()
                for item in items:
                    canonical_id = str(item.record.canonical_evidence_id or "").strip()
                    evidence_hash = str(item.record.evidence_hash or "").strip()
                    if canonical_id in existing_ids:
                        continue
                    if evidence_hash and evidence_hash in existing_hashes:
                        continue
                    if evidence_hash and evidence_hash in seen_hashes:
                        continue
                    if canonical_id and canonical_id in seen_canonical_ids:
                        raise ValueError(
                            "Evidence Registry batch contains duplicate canonical evidence IDs."
                        )
                    if canonical_id:
                        seen_canonical_ids.add(canonical_id)
                    if evidence_hash:
                        seen_hashes.add(evidence_hash)
                    eligible_items.append(item)

            eligible_item_count = len(eligible_items)
            governance_context = None
            if eligible_items:
                governance_context = self._registered_evidence_context(
                    db,
                    workspace_id=batch_workspace_id,
                )
            models: list[EvidenceRegistryModel] = []
            pending_receipts: list[dict[str, Any]] = []
            for item in eligible_items:
                model = self._to_model(
                    item.record,
                    canonical_payload=item.canonical_payload,
                    provenance_payload=item.provenance_payload,
                    payload_hash=item.payload_hash,
                    evidence_payload_size=item.evidence_payload_size,
                )
                self._attach_registered_evidence_context(model, governance_context)
                models.append(model)
                evidence_hash = str(model.evidence_hash or "").strip()
                if evidence_hash:
                    pending_receipts.append({
                        "canonical_evidence_id": str(model.canonical_evidence_id),
                        "workspace_id": int(model.workspace_id),
                        "evidence_hash": evidence_hash,
                        "evidence_type": model.evidence_type,
                        "registered_at": model.registered_at,
                    })

            attempted_model_count = len(models)
            if insert_builder is not None and models:
                # Each row has at most 27 mapped columns in this model. Keep the
                # SQLite chunks below conservative legacy 999-bind limits; larger
                # PostgreSQL chunks remain comfortably below its bind limit.
                insert_chunk_size = 400 if dialect_name == "postgresql" else 32
                returned_receipts: dict[str, dict[str, Any]] = {}
                for start in range(0, len(models), insert_chunk_size):
                    model_chunk = models[start:start + insert_chunk_size]
                    values = []
                    # Build Core INSERT values by physical table-column keys.
                    # ORM attribute names can differ from physical SQL names;
                    # for example, the SQL column ``metadata`` is mapped to
                    # ``metadata_payload`` because DeclarativeBase reserves
                    # ``metadata`` for the class-level MetaData object. Using
                    # the mapped ORM entity in ``insert_builder`` would treat
                    # the physical key ``metadata`` as that reserved attribute.
                    mapper = EvidenceRegistryModel.__mapper__
                    column_attributes = {
                        column.key: mapper.get_property_by_column(column).key
                        for column in EvidenceRegistryModel.__table__.columns
                    }
                    for model in model_chunk:
                        values.append({
                            column_key: getattr(model, attribute_key)
                            for column_key, attribute_key in column_attributes.items()
                        })
                    statement = insert_builder(EvidenceRegistryModel.__table__).values(values)
                    statement = statement.on_conflict_do_nothing().returning(
                        EvidenceRegistryModel.canonical_evidence_id,
                        EvidenceRegistryModel.workspace_id,
                        EvidenceRegistryModel.evidence_hash,
                        EvidenceRegistryModel.evidence_type,
                        EvidenceRegistryModel.registered_at,
                    )
                    rows = db.execute(statement).all()
                    inserted_row_count += len(rows)
                    for canonical_id, row_workspace_id, row_hash, evidence_type, registered_at in rows:
                        if row_hash is None or row_workspace_id is None or canonical_id is None:
                            continue
                        returned_receipts.setdefault(str(row_hash), {
                            "canonical_evidence_id": str(canonical_id),
                            "workspace_id": int(row_workspace_id),
                            "evidence_hash": str(row_hash),
                            "evidence_type": evidence_type,
                            "registered_at": registered_at,
                        })
                # Only INSERT .. RETURNING rows are newly accepted records.
                # Every returned row must carry complete meter identity; never
                # silently undercount if a future schema change alters that shape.
                if inserted_row_count != len(returned_receipts):
                    raise RuntimeError("evidence_registry_insert_returning_incomplete_meter_identity")
                # Conflict-only retries and duplicate receipts are not charged.
                if returned_receipts:
                    record_new_canonical_records(
                        db,
                        workspace_id=int(batch_workspace_id),
                        records=list(returned_receipts.values()),
                    )
                    inserted_hashes = set(returned_receipts)
                    inserted_items = [
                        item for item in eligible_items
                        if str(item.record.evidence_hash or "").strip() in inserted_hashes
                    ]
                    if inserted_items and (
                        self._registry_batch_event_writer is not None
                        or dialect_name == "postgresql"
                    ):
                        self._write_registry_batch_events(
                            db,
                            workspace_id=int(batch_workspace_id),
                            records=inserted_items,
                        )
                # Expose none of the RETURNING projections until commit succeeds.
                db.commit()
                receipts.update(returned_receipts)

                missing_hashes = sorted(requested_hashes - set(receipts))
                if missing_hashes:
                    fallback_started = time.perf_counter()
                    # Conflict-only fallback: existing hashes yield their original
                    # canonical receipt; canonical-ID conflicts without a matching
                    # workspace/hash remain absent, so callers fail closed.
                    for start in range(0, len(missing_hashes), 500):
                        chunk = missing_hashes[start:start + 500]
                        fallback_receipt_query_count += 1
                        rows = (
                            db.query(
                                EvidenceRegistryModel.canonical_evidence_id,
                                EvidenceRegistryModel.workspace_id,
                                EvidenceRegistryModel.evidence_hash,
                                EvidenceRegistryModel.evidence_type,
                                EvidenceRegistryModel.registered_at,
                            )
                            .filter(
                                EvidenceRegistryModel.workspace_id == batch_workspace_id,
                                EvidenceRegistryModel.evidence_hash.in_(chunk),
                            )
                            .order_by(EvidenceRegistryModel.registered_at.asc())
                            .all()
                        )
                        for canonical_id, row_workspace_id, row_hash, evidence_type, registered_at in rows:
                            if row_hash is None or row_workspace_id is None or canonical_id is None:
                                continue
                            receipts.setdefault(str(row_hash), {
                                "canonical_evidence_id": str(canonical_id),
                                "workspace_id": int(row_workspace_id),
                                "evidence_hash": str(row_hash),
                                "evidence_type": evidence_type,
                                "registered_at": registered_at,
                            })
                    fallback_receipt_readback_ms = (time.perf_counter() - fallback_started) * 1000.0
            else:
                if models:
                    db.add_all(models)
                    db.flush()
                    # Use every successfully flushed ORM row, not the receipt
                    # projection (which intentionally omits malformed hashes).
                    # The meter then fails closed rather than undercounting.
                    record_new_canonical_records(
                        db,
                        workspace_id=int(batch_workspace_id),
                        records=[{
                            "canonical_evidence_id": model.canonical_evidence_id,
                            "workspace_id": model.workspace_id,
                            "evidence_hash": model.evidence_hash,
                            "registered_at": model.registered_at,
                        } for model in models],
                    )
                    if self._registry_batch_event_writer is not None:
                        self._write_registry_batch_events(
                            db,
                            workspace_id=int(batch_workspace_id),
                            records=eligible_items,
                        )
                db.commit()
                inserted_row_count = len(models)
                for receipt in pending_receipts:
                    receipts.setdefault(receipt["evidence_hash"], receipt)

            receipt_count = len(receipts)
            return receipts

        except Exception as exc:
            persistence_status = "FAILED"
            perf_logger.warning(
                "TTL_PERF event=registry_save_many_failed batch_count=%d eligible_count=%d elapsed_ms=%.3f error_type=%s",
                len(items), eligible_item_count,
                (time.perf_counter() - persistence_perf_started) * 1000.0, type(exc).__name__,
            )
            db.rollback()
            raise

        finally:
            self._close_operation_session(db)
            perf_logger.info(
                "TTL_PERF event=registry_save_many_complete elapsed_ms=%.3f batch_count=%d eligible_count=%d insert_count=%d inserted_row_count=%d receipt_count=%d existing_lookup_query_count=%d fallback_receipt_query_count=%d fallback_receipt_readback_ms=%.3f mode=%s status=%s",
                (time.perf_counter() - persistence_perf_started) * 1000.0, len(items),
                eligible_item_count, attempted_model_count, inserted_row_count, receipt_count,
                existing_lookup_query_count, fallback_receipt_query_count,
                fallback_receipt_readback_ms, persistence_mode, persistence_status,
            )

    def update(
        self,
        record: EvidenceRegistryRecord,
        *,
        canonical_payload: dict[str, Any] | None = None,
        provenance_payload: dict[str, Any] | None = None,
        payload_hash: str | None = None,
        evidence_payload_size: int | None = None,
    ) -> None:

        db = self._session()

        try:
            model = (
                db.query(
                    EvidenceRegistryModel
                )
                .filter(
                    EvidenceRegistryModel.canonical_evidence_id
                    == record.canonical_evidence_id
                )
                .first()
            )

            if model is None:
                raise KeyError(
                    "V2 evidence registry record "
                    f"'{record.canonical_evidence_id}' "
                    "does not exist."
                )

            replacement = self._to_model(
                record,
                canonical_payload=canonical_payload,
                provenance_payload=provenance_payload,
                payload_hash=payload_hash,
                evidence_payload_size=evidence_payload_size,
            )

            for column in (
                "workspace_id",
                "provider_id",
                "evidence_type",
                "evidence_hash",
                "evidence_version",
                "lifecycle",
                "synchronization_batch",
                "synchronization_session",
                "registered_at",
                "provider_name",
                "provider_platform",
                "broker_server",
                "broker_account_id",
                "broker_account_name",
                "account_state",
                "account_currency",
                "original_ticket_id",
                "original_order_id",
                "original_deal_id",
                "original_position_id",
                "original_execution_id",
                "metadata_payload",
                "canonical_payload",
                "provenance_payload",
                "payload_hash",
                "evidence_payload_size",
            ):
                setattr(
                    model,
                    column,
                    getattr(
                        replacement,
                        column,
                    ),
                )

            db.commit()

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()

    def enrich_provider_account_metadata(
        self,
        *,
        workspace_id: int,
        provider_name: str,
        broker_account_id: str,
        account_currency: str | None = None,
        broker_account_name: str | None = None,
    ) -> int:
        """Fill missing provider account metadata on existing workspace records.

        This is a metadata-only enrichment from an authenticated provider
        account snapshot. It deliberately does not alter evidence hashes,
        canonical evidence IDs, lifecycle state, registration timestamps, or
        source event payloads, and never overwrites an already populated field.
        """
        normalized_provider = str(provider_name or "").strip()
        normalized_account = str(broker_account_id or "").strip()
        normalized_currency = str(account_currency or "").strip() or None
        normalized_name = str(broker_account_name or "").strip() or None

        if (
            isinstance(workspace_id, bool)
            or not isinstance(workspace_id, int)
            or workspace_id <= 0
            or not normalized_provider
            or not normalized_account
            or (normalized_currency is None and normalized_name is None)
        ):
            return 0

        db = self._session()
        updated_count = 0
        try:
            models = (
                db.query(EvidenceRegistryModel)
                .filter(
                    EvidenceRegistryModel.workspace_id == workspace_id,
                    EvidenceRegistryModel.broker_account_id == normalized_account,
                    func.lower(func.trim(EvidenceRegistryModel.provider_name))
                    == normalized_provider.lower(),
                )
                .all()
            )

            for model in models:
                changed = False
                metadata = dict(model.metadata_payload or {})
                canonical = dict(model.canonical_payload or {})
                provenance = dict(model.provenance_payload or {})

                if normalized_currency and not str(model.account_currency or "").strip():
                    model.account_currency = normalized_currency
                    if not str(metadata.get("account_currency") or "").strip():
                        metadata["account_currency"] = normalized_currency
                    if not str(metadata.get("currency") or "").strip():
                        metadata["currency"] = normalized_currency
                    changed = True

                    provider = dict(canonical.get("provider") or {})
                    if not str(provider.get("account_currency") or "").strip():
                        provider["account_currency"] = normalized_currency
                        canonical["provider"] = provider
                    if not str(canonical.get("account_currency") or "").strip():
                        canonical["account_currency"] = normalized_currency

                    if not str(provenance.get("account_currency") or "").strip():
                        provenance["account_currency"] = normalized_currency

                    provenance_metadata = dict(provenance.get("metadata") or {})
                    if not str(provenance_metadata.get("account_currency") or "").strip():
                        provenance_metadata["account_currency"] = normalized_currency
                    provenance["metadata"] = provenance_metadata

                if normalized_name and not str(model.broker_account_name or "").strip():
                    model.broker_account_name = normalized_name
                    if not str(metadata.get("broker_account_name") or "").strip():
                        metadata["broker_account_name"] = normalized_name
                    changed = True

                    provider = dict(canonical.get("provider") or {})
                    if not str(provider.get("broker_account_name") or "").strip():
                        provider["broker_account_name"] = normalized_name
                        canonical["provider"] = provider
                    if not str(canonical.get("broker_account_name") or "").strip():
                        canonical["broker_account_name"] = normalized_name

                    if not str(provenance.get("broker_account_name") or "").strip():
                        provenance["broker_account_name"] = normalized_name

                    provenance_metadata = dict(provenance.get("metadata") or {})
                    if not str(provenance_metadata.get("broker_account_name") or "").strip():
                        provenance_metadata["broker_account_name"] = normalized_name
                    provenance["metadata"] = provenance_metadata

                if changed:
                    model.metadata_payload = self._json_safe(metadata)
                    model.canonical_payload = self._json_safe(canonical)
                    model.provenance_payload = self._json_safe(provenance)
                    updated_count += 1

            if updated_count:
                db.commit()
            return updated_count
        except Exception:
            db.rollback()
            raise
        finally:
            self._close_operation_session(db)

    def get_by_evidence_hash(
        self,
        evidence_hash: str,
        *,
        workspace_id: int | None = None,
    ) -> EvidenceRegistryRecord | None:
        """Return a durable record by fingerprint within one workspace.

        An omitted workspace is deliberately not interpreted as a global
        identity lookup. Payload hashes are content fingerprints and may exist
        in multiple tenant workspaces.
        """
        normalized_hash = str(evidence_hash).strip()
        if not normalized_hash or workspace_id is None:
            return None

        db = self._session()
        try:
            model = (
                db.query(EvidenceRegistryModel)
                .filter(
                    EvidenceRegistryModel.workspace_id == workspace_id,
                    EvidenceRegistryModel.evidence_hash
                    == normalized_hash
                )
                .order_by(
                    EvidenceRegistryModel.registered_at.asc()
                )
                .first()
            )

            if model is None:
                return None

            return self._to_domain(model)
        finally:
            db.close()

    def existing_hashes(
        self,
        evidence_hashes: Iterable[str],
        *,
        workspace_id: int | None,
    ) -> set[str]:
        """Return hashes already persisted for one workspace using bounded queries.

        This is the batch equivalent of ``exists_by_evidence_hash`` used by UEA
        duplicate detection. It reads only the indexed hash column and keeps the
        tenant predicate on every query. Chunking avoids driver parameter limits.
        """
        if workspace_id is None:
            return set()
        normalized = sorted({
            str(value).strip()
            for value in evidence_hashes
            if isinstance(value, str) and str(value).strip()
        })
        if not normalized:
            return set()

        existing_hashes_perf_started = time.perf_counter()
        found: set[str] = set()
        query_chunk_count = (len(normalized) + 499) // 500
        db = self._session()
        try:
            for start in range(0, len(normalized), 500):
                batch = normalized[start:start + 500]
                rows = (
                    db.query(EvidenceRegistryModel.evidence_hash)
                    .filter(
                        EvidenceRegistryModel.workspace_id == workspace_id,
                        EvidenceRegistryModel.evidence_hash.in_(batch),
                    )
                    .all()
                )
                found.update(str(row[0]) for row in rows if row[0] is not None)
            return found
        except Exception:
            # The caller treats this bulk lookup as optional and may fall back
            # to workspace-scoped scalar lookups. If this operation used the
            # batch Session, reset its failed read transaction before fallback.
            if self._is_active_batch_session(db):
                try:
                    db.rollback()
                except Exception:
                    try:
                        db.invalidate()
                    except Exception:
                        pass
            raise
        finally:
            self._close_operation_session(db)
            perf_logger.info(
                "TTL_PERF event=registry_existing_hashes_complete elapsed_ms=%.3f requested_hash_count=%d found_hash_count=%d query_chunk_count=%d",
                (time.perf_counter() - existing_hashes_perf_started) * 1000.0,
                len(normalized), len(found), query_chunk_count,
            )

    def get_receipts_by_evidence_hashes(
        self,
        evidence_hashes: Iterable[str],
        *,
        workspace_id: int | None,
    ) -> dict[str, dict[str, Any]]:
        """Read minimal durable receipts for many hashes in one workspace.

        Acquisition registration only needs canonical ID, workspace, fingerprint
        and evidence type to prove durable registration. Avoid loading/de-serializing
        full canonical and provenance JSON payloads for every evidence row.
        """
        if workspace_id is None:
            return {}
        normalized = sorted({
            str(value).strip()
            for value in evidence_hashes
            if isinstance(value, str) and str(value).strip()
        })
        if not normalized:
            return {}

        receipt_read_perf_started = time.perf_counter()
        db = self._session()
        receipts: dict[str, dict[str, Any]] = {}
        query_chunk_count = (len(normalized) + 499) // 500
        try:
            for start in range(0, len(normalized), 500):
                batch = normalized[start:start + 500]
                rows = (
                    db.query(
                        EvidenceRegistryModel.canonical_evidence_id,
                        EvidenceRegistryModel.workspace_id,
                        EvidenceRegistryModel.evidence_hash,
                        EvidenceRegistryModel.evidence_type,
                        EvidenceRegistryModel.registered_at,
                    )
                    .filter(
                        EvidenceRegistryModel.workspace_id == workspace_id,
                        EvidenceRegistryModel.evidence_hash.in_(batch),
                    )
                    .order_by(EvidenceRegistryModel.registered_at.asc())
                    .all()
                )
                for canonical_id, row_workspace_id, row_hash, evidence_type, registered_at in rows:
                    if row_hash is None:
                        continue
                    receipts.setdefault(str(row_hash), {
                        "canonical_evidence_id": str(canonical_id),
                        "workspace_id": int(row_workspace_id),
                        "evidence_hash": str(row_hash),
                        "evidence_type": evidence_type,
                        "registered_at": registered_at,
                    })
            return receipts
        finally:
            db.close()
            perf_logger.info(
                "TTL_PERF event=registry_receipt_readback_complete elapsed_ms=%.3f requested_hash_count=%d returned_receipt_count=%d query_chunk_count=%d",
                (time.perf_counter() - receipt_read_perf_started) * 1000.0,
                len(normalized), len(receipts), query_chunk_count,
            )

    def get_receipts_by_canonical_evidence_ids(
        self,
        canonical_evidence_ids: Iterable[str],
        *,
        workspace_id: int | None,
    ) -> dict[str, dict[str, Any]]:
        """Read minimal durable registration receipts by canonical ID.

        This read is workspace-scoped and is used by IEC to anchor Temporal Trust
        events to durable Registry objects without loading raw payloads or values.
        """
        if workspace_id is None:
            return {}
        normalized = sorted({
            str(value).strip()
            for value in canonical_evidence_ids
            if isinstance(value, str) and str(value).strip()
        })
        if not normalized:
            return {}

        started = time.perf_counter()
        db = self._session()
        receipts: dict[str, dict[str, Any]] = {}
        query_chunk_count = (len(normalized) + 499) // 500
        try:
            for start in range(0, len(normalized), 500):
                batch = normalized[start:start + 500]
                rows = (
                    db.query(
                        EvidenceRegistryModel.canonical_evidence_id,
                        EvidenceRegistryModel.workspace_id,
                        EvidenceRegistryModel.evidence_hash,
                        EvidenceRegistryModel.evidence_type,
                        EvidenceRegistryModel.registered_at,
                    )
                    .filter(
                        EvidenceRegistryModel.workspace_id == workspace_id,
                        EvidenceRegistryModel.canonical_evidence_id.in_(batch),
                    )
                    .order_by(EvidenceRegistryModel.registered_at.asc())
                    .all()
                )
                for canonical_id, row_workspace_id, row_hash, evidence_type, registered_at in rows:
                    receipts.setdefault(str(canonical_id), {
                        "canonical_evidence_id": str(canonical_id),
                        "workspace_id": int(row_workspace_id),
                        "evidence_hash": str(row_hash) if row_hash is not None else None,
                        "evidence_type": evidence_type,
                        "registered_at": registered_at,
                    })
            return receipts
        except Exception:
            if self._is_active_batch_session(db):
                try:
                    db.rollback()
                except Exception:
                    try:
                        db.invalidate()
                    except Exception:
                        pass
            raise
        finally:
            self._close_operation_session(db)
            perf_logger.info(
                "TTL_PERF event=registry_canonical_receipt_read_complete elapsed_ms=%.3f requested_id_count=%d returned_receipt_count=%d query_chunk_count=%d",
                (time.perf_counter() - started) * 1000.0,
                len(normalized), len(receipts), query_chunk_count,
            )

    def exists_by_evidence_hash(
        self,
        evidence_hash: str,
        *,
        workspace_id: int | None = None,
    ) -> bool:
        """Return True when a fingerprint exists durably in a workspace.

        Workspace-less checks fail closed instead of consulting another
        tenant's records.
        """
        normalized_hash = str(evidence_hash).strip()
        if not normalized_hash or workspace_id is None:
            return False

        db = self._session()
        try:
            return (
                db.query(
                    EvidenceRegistryModel.canonical_evidence_id
                )
                .filter(
                    EvidenceRegistryModel.workspace_id == workspace_id,
                    EvidenceRegistryModel.evidence_hash
                    == normalized_hash
                )
                .first()
                is not None
            )
        finally:
            self._close_operation_session(db)

    def enrich_by_evidence_hash(
        self,
        evidence_hash: str,
        *,
        metadata_patch: dict[str, Any],
    ) -> bool:
        """
        Enrich an existing durable Registry record in place.

        This is intentionally separate from normal save/save_many semantics.
        It preserves canonical evidence identity/hash and only patches
        metadata_payload for an explicit historical/controlled enrichment.
        """
        normalized_hash = str(evidence_hash).strip()
        if not normalized_hash:
            return False

        if not metadata_patch:
            return False

        db = self._session()
        try:
            model = (
                db.query(EvidenceRegistryModel)
                .filter(
                    EvidenceRegistryModel.evidence_hash
                    == normalized_hash
                )
                .order_by(
                    EvidenceRegistryModel.registered_at.asc()
                )
                .first()
            )

            if model is None:
                return False

            existing = dict(model.metadata_payload or {})

            # Enrichment is additive. Existing authoritative values are not
            # silently overwritten by None.
            changed = False
            for key, value in metadata_patch.items():
                if value is None:
                    continue
                if existing.get(key) != value:
                    existing[key] = self._json_safe(value)
                    changed = True

            if not changed:
                return False

            model.metadata_payload = existing
            db.commit()
            return True

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()

    def get(
        self,
        canonical_evidence_id: str,
    ) -> EvidenceRegistryRecord | None:

        db = self._session()

        try:
            model = (
                db.query(
                    EvidenceRegistryModel
                )
                .filter(
                    EvidenceRegistryModel.canonical_evidence_id
                    == canonical_evidence_id
                )
                .first()
            )

            if model is None:
                return None

            return self._to_domain(model)

        finally:
            db.close()

    def get_detail(
        self,
        workspace_id: int,
        canonical_evidence_id: str,
    ) -> dict[str, Any] | None:
        """
        Return the complete durable V2 evidence record.

        This is the detail-read contract. It intentionally returns
        the persisted canonical and provenance payloads in addition
        to registry identity fields.
        """

        db = self._session()

        try:
            model = (
                db.query(
                    EvidenceRegistryModel
                )
                .filter(
                    EvidenceRegistryModel.workspace_id
                    == workspace_id,
                    EvidenceRegistryModel.canonical_evidence_id
                    == canonical_evidence_id,
                )
                .first()
            )

            if model is None:
                return None

            return {
                "canonical_evidence_id": (
                    model.canonical_evidence_id
                ),
                "workspace_id": model.workspace_id,
                "provider_id": model.provider_id,
                "provider_reference": (
                    (model.metadata_payload or {}).get("provider_reference")
                    or (model.metadata_payload or {}).get("native_identifier")
                    or model.provider_id
                ),
                "evidence_type": model.evidence_type,
                "evidence_hash": model.evidence_hash,
                "evidence_version": model.evidence_version,
                "lifecycle": model.lifecycle,

                "synchronization_batch": (
                    model.synchronization_batch
                ),
                "synchronization_session": (
                    model.synchronization_session
                ),

                "registered_at": (
                    model.registered_at.isoformat()
                    if model.registered_at is not None
                    else None
                ),

                "registered_at_utc": (
                    model.registered_at.isoformat()
                    if model.registered_at is not None
                    else None
                ),
                "registered_at_timezone": "UTC",

                "provider": {
                    "provider_name": model.provider_name,
                    "provider_platform": model.provider_platform,
                    "broker_server": model.broker_server,
                    "broker_account_id": model.broker_account_id,
                    "broker_account_name": model.broker_account_name,
                    "account_state": model.account_state,
                    "account_currency": model.account_currency,
                    "original_ticket_id": model.original_ticket_id,
                    "original_order_id": model.original_order_id,
                    "original_deal_id": model.original_deal_id,
                    "original_position_id": model.original_position_id,
                    "original_execution_id": model.original_execution_id,
                },

                "metadata": dict(
                    model.metadata_payload or {}
                ),

                "canonical_payload": (
                    model.canonical_payload
                ),

                "provenance_payload": (
                    model.provenance_payload
                ),

                "payload_hash": model.payload_hash,

                "evidence_payload_size": (
                    model.evidence_payload_size
                ),
            }

        finally:
            db.close()

    def exists(
        self,
        canonical_evidence_id: str,
    ) -> bool:

        db = self._session()

        try:
            return (
                db.query(
                    EvidenceRegistryModel.canonical_evidence_id
                )
                .filter(
                    EvidenceRegistryModel.canonical_evidence_id
                    == canonical_evidence_id
                )
                .first()
                is not None
            )

        finally:
            db.close()

    def all(
        self,
    ) -> list[EvidenceRegistryRecord]:

        db = self._session()

        try:
            models = (
                db.query(
                    EvidenceRegistryModel
                )
                .order_by(
                    EvidenceRegistryModel.registered_at.desc(),
                    EvidenceRegistryModel.canonical_evidence_id.desc(),
                )
                .all()
            )

            return [
                self._to_domain(model)
                for model in models
            ]

        finally:
            db.close()

    def workspace_records(
        self,
        workspace_id: int,
        *,
        evidence_type: str | None = None,
        evidence_types: list[str] | tuple[str, ...] | None = None,
        include_payload: bool = False,
        preserve_order: bool = True,
        registered_at_start: datetime | None = None,
        registered_at_end: datetime | None = None,
        account_scope_filter: dict[str, Any] | None = None,
    ) -> list[EvidenceRegistryRecord]:
        """
        Return workspace registry records, optionally bounded by evidence type
        and an inclusive canonical registration-time period.

        The unfiltered call remains available for registry browsing. Claim
        materialization passes evidence types and its ClaimScope registration
        bounds so PostgreSQL reduces the candidate set before payload hydration
        and keyset pagination.

        Claim-materialization batches are converted into domain records while the
        ORM instances are still attached to their active SQLAlchemy Session.
        This is important because the PostgreSQL connection may be recovered
        between batches. ORM instances from an invalidated Session must never be
        retained for later conversion.
        """
        db = self._session()

        normalized_types = sorted(
            {
                str(value).strip().upper()
                for value in (evidence_types or ())
                if str(value).strip()
            }
        )

        # Evidence Registry registered_at is canonical UTC. Normalize direct
        # persistence callers as defensively as the claim-scope service does.
        if registered_at_start is not None:
            if registered_at_start.tzinfo is None or registered_at_start.utcoffset() is None:
                registered_at_start = registered_at_start.replace(tzinfo=timezone.utc)
            else:
                registered_at_start = registered_at_start.astimezone(timezone.utc)
        if registered_at_end is not None:
            if registered_at_end.tzinfo is None or registered_at_end.utcoffset() is None:
                registered_at_end = registered_at_end.replace(tzinfo=timezone.utc)
            else:
                registered_at_end = registered_at_end.astimezone(timezone.utc)
        if (
            registered_at_start is not None
            and registered_at_end is not None
            and registered_at_start > registered_at_end
        ):
            raise ValueError("registered_at_start must not be later than registered_at_end.")

        def build_query(session: Session):
            query = (
                session.query(EvidenceRegistryModel)
                .filter(
                    EvidenceRegistryModel.workspace_id
                    == workspace_id
                )
            )

            if registered_at_start is not None:
                query = query.filter(
                    EvidenceRegistryModel.registered_at >= registered_at_start
                )
            if registered_at_end is not None:
                query = query.filter(
                    EvidenceRegistryModel.registered_at <= registered_at_end
                )

            if normalized_types:
                query = query.filter(
                    _evidence_type_filter_expression(normalized_types)
                )
            elif evidence_type:
                query = query.filter(
                    EvidenceRegistryModel.evidence_type
                    == str(evidence_type).strip().upper()
                )

            query = _apply_claim_account_scope_filter(query, account_scope_filter)

            if preserve_order:
                query = query.order_by(
                    EvidenceRegistryModel.registered_at.desc(),
                    EvidenceRegistryModel.canonical_evidence_id.desc(),
                )

            return query

        try:
            try:
                # ------------------------------------------------------------
                # Claim materialization path
                #
                # Never retain ORM objects across a Session replacement.
                # Convert each successful batch to immutable domain records
                # before the next batch can trigger a DB connection recovery.
                # ------------------------------------------------------------
                if include_payload and normalized_types and not preserve_order:
                    records: list[EvidenceRegistryRecord] = []

                    # Keep the ORM/JSON payload working set bounded. Converted
                    # domain records remain available to the claim materializer, but
                    # no more than 100 hydrated ORM rows are retained per page.
                    batch_size = 100
                    cursor_registered_at = None
                    cursor_evidence_id = None
                    batch_index = 0
                    claim_query_seconds = 0.0
                    claim_domain_conversion_seconds = 0.0
                    claim_batch_query_count = 0
                    claim_records_converted = 0
                    claim_fetch_started = time.perf_counter()

                    while True:
                        batch_query = build_query(db).order_by(
                            EvidenceRegistryModel.registered_at.desc(),
                            EvidenceRegistryModel.canonical_evidence_id.desc(),
                        )

                        if cursor_registered_at is not None:
                            batch_query = batch_query.filter(
                                _registry_keyset_cursor_expression(
                                    cursor_registered_at,
                                    cursor_evidence_id,
                                )
                            )

                        batch_query_started = time.perf_counter()
                        try:
                            batch = batch_query.limit(batch_size).all()
                            batch_query_elapsed = time.perf_counter() - batch_query_started

                        except OperationalError as error:
                            if not self._is_closed_connection_error(error):
                                raise

                            self._invalidate_session_after_connection_failure(db)

                            logger.warning(
                                "Recovered a closed PostgreSQL connection while loading registry claim batch; retrying once",
                                extra={"workspace_id": workspace_id, "registry_operation": "claim_batch"},
                            )

                            # A new Session is now used. No ORM instances from the
                            # invalidated Session are retained in the result path.
                            db = self._session()

                            batch_query = build_query(db).order_by(
                                EvidenceRegistryModel.registered_at.desc(),
                                EvidenceRegistryModel.canonical_evidence_id.desc(),
                            )

                            if cursor_registered_at is not None:
                                batch_query = batch_query.filter(
                                    _registry_keyset_cursor_expression(
                                        cursor_registered_at,
                                        cursor_evidence_id,
                                    )
                                )

                            retry_query_started = time.perf_counter()
                            batch = batch_query.limit(batch_size).all()
                            batch_query_elapsed = time.perf_counter() - retry_query_started

                        claim_query_seconds += batch_query_elapsed
                        claim_batch_query_count += 1

                        if not batch:
                            break

                        # ----------------------------------------------------
                        # Capture the pagination cursor while the ORM objects
                        # are still attached to the active Session.
                        # ----------------------------------------------------
                        last = batch[-1]
                        next_cursor_registered_at = last.registered_at
                        next_cursor_evidence_id = last.canonical_evidence_id

                        # ----------------------------------------------------
                        # CRITICAL FIX:
                        # Convert ORM -> domain immediately.
                        #
                        # After this point, ``records`` contains plain domain
                        # objects and is independent of SQLAlchemy Session
                        # lifetime.
                        # ----------------------------------------------------
                        domain_conversion_started = time.perf_counter()
                        batch_records = [
                            self._to_domain(
                                model,
                                include_payload=include_payload,
                            )
                            for model in batch
                        ]
                        domain_conversion_elapsed = (
                            time.perf_counter() - domain_conversion_started
                        )
                        claim_domain_conversion_seconds += domain_conversion_elapsed
                        claim_records_converted += len(batch_records)

                        # Capture the page size before clearing its working list.
                        # The accumulated domain records remain in records; this scalar
                        # controls keyset pagination and accurate batch telemetry.
                        batch_record_count = len(batch_records)
                        records.extend(batch_records)

                        # Drop ORM identity-map and page references immediately
                        # after conversion. The converted records are now the only
                        # retained representation required by downstream claim logic.
                        for model in batch:
                            db.expunge(model)
                        last = None
                        batch.clear()
                        batch_records.clear()

                        batch_index += 1

                        logger.info(
                            "TTL_PERF event=registry_claim_batch "
                            "workspace_id=%s batch_index=%s row_count=%s "
                            "query_ms=%.3f domain_conversion_ms=%.3f",
                            workspace_id,
                            batch_index,
                            batch_record_count,
                            batch_query_elapsed * 1000.0,
                            domain_conversion_elapsed * 1000.0,
                        )

                        logger.debug(
                            "Registry claim batch hydrated",
                            extra={
                                "workspace_id": workspace_id,
                                "batch_index": batch_index,
                                "batch_size": batch_record_count,
                                "hydrated_record_count": len(records),
                            },
                        )

                        cursor_registered_at = next_cursor_registered_at
                        cursor_evidence_id = next_cursor_evidence_id

                        if batch_record_count < batch_size:
                            break

                    claim_fetch_elapsed = time.perf_counter() - claim_fetch_started
                    logger.info(
                        "TTL_PERF event=registry_claim_fetch_complete "
                        "workspace_id=%s record_count=%s batch_query_count=%s data_batch_count=%s "
                        "query_ms=%.3f domain_conversion_ms=%.3f total_ms=%.3f "
                        "batch_size=%s include_payload=%s",
                        workspace_id,
                        claim_records_converted,
                        claim_batch_query_count,
                        batch_index,
                        claim_query_seconds * 1000.0,
                        claim_domain_conversion_seconds * 1000.0,
                        claim_fetch_elapsed * 1000.0,
                        batch_size,
                        include_payload,
                    )
                    return records

                # ------------------------------------------------------------
                # Normal non-materialization path.
                # This remains unchanged semantically: models are converted
                # while the current Session is still active.
                # ------------------------------------------------------------
                else:
                    try:
                        models = build_query(db).all()

                    except OperationalError as error:
                        if not self._is_closed_connection_error(error):
                            raise

                        self._invalidate_session_after_connection_failure(db)

                        logger.warning(
                            "Recovered a closed PostgreSQL connection while loading workspace registry records; retrying once",
                            extra={"workspace_id": workspace_id, "registry_operation": "workspace_records"},
                        )

                        db = self._session()
                        models = build_query(db).all()

                    return [
                        self._to_domain(
                            model,
                            include_payload=include_payload,
                        )
                        for model in models
                    ]

            except OperationalError:
                raise

        finally:
            self._close_session_safely(db)

    def iter_claim_workspace_records(
        self,
        workspace_id: int,
        *,
        evidence_types: list[str] | tuple[str, ...],
        include_payload: bool = True,
        registered_at_start: datetime | None = None,
        registered_at_end: datetime | None = None,
        batch_size: int = 100,
        account_scope_filter: dict[str, Any] | None = None,
    ) -> Iterator[EvidenceRegistryRecord]:
        """Yield claim-scoped Registry records from bounded keyset pages.

        Unlike ``workspace_records``, this materialization-only path does not
        accumulate every converted domain record before returning. It retains
        at most one ORM page, yields one converted domain record at a time,
        and respects ownership if called inside a shared batch-session scope.
        The normal list-returning API remains unchanged for other callers.
        """
        normalized_types = sorted(
            {str(value).strip().upper() for value in evidence_types if str(value).strip()}
        )
        if not normalized_types:
            raise ValueError("Claim-scoped Registry iteration requires evidence types.")
        if batch_size < 1 or batch_size > 500:
            raise ValueError("Claim Registry batch_size must be between 1 and 500.")

        if registered_at_start is not None:
            registered_at_start = (
                registered_at_start.replace(tzinfo=timezone.utc)
                if registered_at_start.tzinfo is None or registered_at_start.utcoffset() is None
                else registered_at_start.astimezone(timezone.utc)
            )
        if registered_at_end is not None:
            registered_at_end = (
                registered_at_end.replace(tzinfo=timezone.utc)
                if registered_at_end.tzinfo is None or registered_at_end.utcoffset() is None
                else registered_at_end.astimezone(timezone.utc)
            )
        if registered_at_start is not None and registered_at_end is not None and registered_at_start > registered_at_end:
            raise ValueError("registered_at_start must not be later than registered_at_end.")

        def build_query(session: Session):
            query = session.query(EvidenceRegistryModel).filter(
                EvidenceRegistryModel.workspace_id == workspace_id
            )
            if registered_at_start is not None:
                query = query.filter(EvidenceRegistryModel.registered_at >= registered_at_start)
            if registered_at_end is not None:
                query = query.filter(EvidenceRegistryModel.registered_at <= registered_at_end)
            query = query.filter(_evidence_type_filter_expression(normalized_types))
            return _apply_claim_account_scope_filter(query, account_scope_filter)

        db = self._session()
        cursor_registered_at: datetime | None = None
        cursor_evidence_id: str | None = None
        batch_index = 0
        total_rows = 0
        query_seconds = 0.0
        conversion_seconds = 0.0
        started = time.perf_counter()
        batch: list[Any] = []
        try:
            while True:
                query = build_query(db).order_by(
                    EvidenceRegistryModel.registered_at.desc(),
                    EvidenceRegistryModel.canonical_evidence_id.desc(),
                )
                if cursor_registered_at is not None:
                    query = query.filter(
                        _registry_keyset_cursor_expression(cursor_registered_at, cursor_evidence_id)
                    )
                query_started = time.perf_counter()
                try:
                    batch = query.limit(batch_size).all()
                except OperationalError as error:
                    # A batch-scoped Session is owned by its outer UEA
                    # scope. Invalidating it here cannot be repaired by _session(),
                    # which intentionally returns the same ContextVar Session.
                    if (
                        not self._is_closed_connection_error(error)
                        or self._is_active_batch_session(db)
                    ):
                        raise
                    self._invalidate_session_after_connection_failure(db)
                    logger.warning(
                        "Recovered a closed PostgreSQL connection while streaming claim Registry records; retrying once",
                        extra={"workspace_id": workspace_id, "registry_operation": "claim_stream_batch"},
                    )
                    db = self._session()
                    query = build_query(db).order_by(
                        EvidenceRegistryModel.registered_at.desc(),
                        EvidenceRegistryModel.canonical_evidence_id.desc(),
                    )
                    if cursor_registered_at is not None:
                        query = query.filter(
                            _registry_keyset_cursor_expression(cursor_registered_at, cursor_evidence_id)
                        )
                    query_started = time.perf_counter()
                    batch = query.limit(batch_size).all()
                query_elapsed = time.perf_counter() - query_started
                query_seconds += query_elapsed
                if not batch:
                    break

                last = batch[-1]
                next_cursor_registered_at = last.registered_at
                next_cursor_evidence_id = last.canonical_evidence_id
                del last
                page_count = len(batch)
                # Capture cursor values before releasing the page. The cursor
                # is independent of SQLAlchemy ORM identity-map lifetime.
                cursor_registered_at = next_cursor_registered_at
                cursor_evidence_id = next_cursor_evidence_id

                batch_index += 1
                total_rows += page_count
                logger.info(
                    "TTL_PERF event=registry_claim_stream_batch workspace_id=%s batch_index=%s row_count=%s query_ms=%.3f total_rows=%s",
                    workspace_id, batch_index, page_count, query_elapsed * 1000.0,
                    total_rows,
                )

                # Convert and yield one domain record at a time. The consumer
                # serializes it immediately; no second page-sized list of domain
                # objects is created alongside the ORM page.
                for model_index in range(page_count):
                    model = batch[model_index]
                    conversion_started = time.perf_counter()
                    record = self._to_domain(model, include_payload=include_payload)
                    conversion_elapsed = time.perf_counter() - conversion_started
                    conversion_seconds += conversion_elapsed
                    db.expunge(model)
                    # Remove the page's reference before yielding. The ORM
                    # identity map and the page list must not retain prior rows
                    # while the consumer builds the canonical serialized view.
                    batch[model_index] = None
                    del model
                    yield record

                batch.clear()
                if page_count < batch_size:
                    break

            logger.info(
                "TTL_PERF event=registry_claim_stream_complete workspace_id=%s record_count=%s batch_count=%s query_ms=%.3f conversion_ms=%.3f total_ms=%.3f batch_size=%s",
                workspace_id, total_rows, batch_index, query_seconds * 1000.0,
                conversion_seconds * 1000.0, (time.perf_counter() - started) * 1000.0, batch_size,
            )
        finally:
            batch.clear()
            self._close_operation_session(db)

    def workspace_discovery_records_page(
        self,
        workspace_id: int,
        *,
        limit: int = 200,
        cursor_registered_at: datetime | None = None,
        cursor_evidence_id: str | None = None,
        direction: str = "next",
        evidence_type: str | None = None,
        exclude_evidence_type: str | None = None,
        source_category: str = "ALL",
        search_query: str = "",
        parent_match_values: list[str] | tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        """Return a lightweight, filtered keyset page for IIS Registry discovery.

        Only Registry identity, safe provider descriptors and the metadata
        sections needed by IIS matching are selected. The method never calls
        ``workspace_records()`` and never hydrates the full workspace into
        application memory. The caller applies the authoritative Python
        lineage/relevance predicates to this database-filtered superset.

        RLS remains enforced by the request-propagated SessionLocal context and
        the explicit workspace predicate below.
        """
        if isinstance(limit, bool) or not 1 <= int(limit) <= 500:
            raise ValueError("Registry discovery batch limit must be between 1 and 500")
        if direction not in {"next", "previous"}:
            raise ValueError("Registry discovery direction must be next or previous")
        if (cursor_registered_at is None) != (cursor_evidence_id is None):
            raise ValueError("Registry discovery cursor requires both timestamp and evidence ID")

        db = self._session()
        started = time.perf_counter()
        try:
            metadata_text = cast(EvidenceRegistryModel.metadata_payload, Text)
            canonical_text = cast(EvidenceRegistryModel.canonical_payload, Text)
            provenance_text = cast(EvidenceRegistryModel.provenance_payload, Text)

            query = db.query(
                EvidenceRegistryModel.canonical_evidence_id,
                EvidenceRegistryModel.workspace_id,
                EvidenceRegistryModel.provider_id,
                EvidenceRegistryModel.evidence_type,
                EvidenceRegistryModel.evidence_hash,
                EvidenceRegistryModel.evidence_version,
                EvidenceRegistryModel.lifecycle,
                EvidenceRegistryModel.registered_at,
                EvidenceRegistryModel.provider_name,
                EvidenceRegistryModel.provider_platform,
                EvidenceRegistryModel.broker_server,
                EvidenceRegistryModel.broker_account_id,
                EvidenceRegistryModel.broker_account_name,
                EvidenceRegistryModel.metadata_payload,
                EvidenceRegistryModel.canonical_payload,
                EvidenceRegistryModel.provenance_payload,
            ).filter(
                EvidenceRegistryModel.workspace_id == int(workspace_id),
                EvidenceRegistryModel.canonical_evidence_id.isnot(None),
                func.length(func.trim(EvidenceRegistryModel.canonical_evidence_id)) > 0,
                EvidenceRegistryModel.evidence_version >= 1,
                EvidenceRegistryModel.evidence_hash.op("~")(r"^[A-Fa-f0-9]{64}$"),
                func.upper(EvidenceRegistryModel.lifecycle) != "ARCHIVED",
            )

            normalized_type = str(evidence_type or "").strip().upper()
            excluded_type = str(exclude_evidence_type or "").strip().upper()
            if normalized_type:
                query = query.filter(func.upper(EvidenceRegistryModel.evidence_type) == normalized_type)
            if excluded_type:
                query = query.filter(func.upper(EvidenceRegistryModel.evidence_type) != excluded_type)

            category = str(source_category or "ALL").strip().upper()
            parent_values = list(dict.fromkeys(
                str(value).strip()
                for value in (parent_match_values or ())
                if isinstance(value, str) and str(value).strip()
            ))

            # When an authoritative parent is selected, its identity predicates
            # below are the narrower and more reliable candidate filter. Do not
            # stack a category heuristic ahead of them: a valid record can carry
            # only a source-context / connection / account descriptor and still
            # satisfy IIS's exact parent matcher without containing a generic
            # category marker such as "broker_account_id" or "institutional".
            # The final source-category and parent-lineage checks remain in IIS.
            if not parent_values and category == "BROKER_ACCOUNTS":
                query = query.filter(or_(
                    EvidenceRegistryModel.broker_account_id.isnot(None),
                    EvidenceRegistryModel.broker_account_name.isnot(None),
                    EvidenceRegistryModel.broker_server.isnot(None),
                ))
            elif not parent_values and category == "BROKER_REPORTS":
                query = query.filter(or_(
                    metadata_text.ilike("%report%"),
                    canonical_text.ilike("%report%"),
                    provenance_text.ilike("%report%"),
                ))
            elif not parent_values and category == "IEC":
                query = query.filter(or_(
                    metadata_text.ilike("%institutional%"),
                    metadata_text.ilike("%system_connection_id%"),
                    metadata_text.ilike("%psc_id%"),
                    metadata_text.ilike("%iec_profile_id%"),
                    canonical_text.ilike("%institutional%"),
                    canonical_text.ilike("%system_connection_id%"),
                    canonical_text.ilike("%psc_id%"),
                    provenance_text.ilike("%institutional%"),
                    provenance_text.ilike("%system_connection_id%"),
                    provenance_text.ilike("%psc_id%"),
                ))

            # Search predicates are deliberately a superset of the current IIS
            # recursive descriptor matcher. Final admission still calls
            # _matches_registry_query() so metadata-depth semantics do not drift.
            normalized_query = str(search_query or "").strip()
            search_token_count = 0
            if normalized_query:
                raw_columns = [
                    EvidenceRegistryModel.canonical_evidence_id,
                    EvidenceRegistryModel.evidence_type,
                    EvidenceRegistryModel.evidence_hash,
                    EvidenceRegistryModel.provider_id,
                    EvidenceRegistryModel.provider_name,
                    EvidenceRegistryModel.provider_platform,
                    EvidenceRegistryModel.broker_server,
                    EvidenceRegistryModel.broker_account_id,
                    EvidenceRegistryModel.broker_account_name,
                    metadata_text,
                    provenance_text,
                ]
                tokens = [token for token in re.findall(r"[A-Za-z0-9]+", normalized_query) if token]
                search_token_count = len(tokens)
                if tokens:
                    token_predicates = []
                    for token in tokens:
                        escaped = token.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
                        token_predicates.append(or_(*[
                            cast(column, Text).ilike(f"%{escaped}%", escape="\\")
                            for column in raw_columns
                        ]))
                    raw_superset = and_(*token_predicates)
                else:
                    raw_superset = None

                # The legacy matcher also removes punctuation across its
                # concatenated descriptor values. Retain that behavior as a
                # conservative SQL branch; the exact Python matcher remains
                # authoritative after this query-level reduction.
                normalized_columns = [
                    EvidenceRegistryModel.canonical_evidence_id,
                    EvidenceRegistryModel.evidence_type,
                    EvidenceRegistryModel.evidence_hash,
                    EvidenceRegistryModel.provider_id,
                    EvidenceRegistryModel.provider_name,
                    EvidenceRegistryModel.provider_platform,
                    EvidenceRegistryModel.broker_server,
                    EvidenceRegistryModel.broker_account_id,
                    EvidenceRegistryModel.broker_account_name,
                    EvidenceRegistryModel.metadata_payload,
                    EvidenceRegistryModel.provenance_payload,
                ]
                normalized_token = "".join(character for character in normalized_query.lower() if character.isalnum())
                normalized_superset = registry_discovery_normalized_search_predicate(
                    normalized_columns, normalized_token
                )
                search_predicates = [item for item in (raw_superset, normalized_superset) if item is not None]
                if search_predicates:
                    query = query.filter(or_(*search_predicates))

            if parent_values:
                parent_clauses = []
                parent_text_columns = [metadata_text, canonical_text, provenance_text]
                parent_scalar_columns = [
                    EvidenceRegistryModel.provider_id,
                    EvidenceRegistryModel.provider_name,
                    EvidenceRegistryModel.provider_platform,
                    EvidenceRegistryModel.broker_server,
                    EvidenceRegistryModel.broker_account_id,
                    EvidenceRegistryModel.broker_account_name,
                ]
                for value in parent_values:
                    escaped = value.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
                    pattern = f"%{escaped}%"
                    parent_clauses.extend(column.ilike(pattern, escape="\\") for column in parent_text_columns)
                    parent_clauses.extend(column.ilike(pattern, escape="\\") for column in parent_scalar_columns)
                query = query.filter(or_(*parent_clauses))

            if cursor_registered_at is not None and cursor_evidence_id:
                anchor = tuple_(cursor_registered_at, cursor_evidence_id)
                row_key = tuple_(
                    EvidenceRegistryModel.registered_at,
                    EvidenceRegistryModel.canonical_evidence_id,
                )
                query = query.filter(row_key < anchor if direction == "next" else row_key > anchor)

            # Keep visible ordering newest-first. Previous-page queries use
            # ascending key order so LIMIT selects the closest newer records.
            if direction == "previous":
                ordering = (
                    EvidenceRegistryModel.registered_at.asc(),
                    EvidenceRegistryModel.canonical_evidence_id.asc(),
                )
            else:
                ordering = (
                    EvidenceRegistryModel.registered_at.desc(),
                    EvidenceRegistryModel.canonical_evidence_id.desc(),
                )
            query_started = time.perf_counter()
            rows = query.order_by(*ordering).limit(int(limit)).all()
            query_elapsed_ms = (time.perf_counter() - query_started) * 1000.0

            projection_started = time.perf_counter()
            result = []
            for row in rows:
                result.append({
                    "canonical_evidence_id": row.canonical_evidence_id,
                    "workspace_id": row.workspace_id,
                    "provider_id": row.provider_id,
                    "evidence_type": row.evidence_type,
                    "evidence_hash": row.evidence_hash,
                    "evidence_version": row.evidence_version,
                    "lifecycle": row.lifecycle,
                    "registered_at": row.registered_at,
                    "provider": {
                        "provider_name": row.provider_name,
                        "provider_platform": row.provider_platform,
                        "broker_server": row.broker_server,
                        "broker_account_id": row.broker_account_id,
                        "broker_account_name": row.broker_account_name,
                    },
                    "metadata": dict(row.metadata_payload or {}) if isinstance(row.metadata_payload, dict) else {},
                    "canonical_payload": dict(row.canonical_payload or {}) if isinstance(row.canonical_payload, dict) else {},
                    "provenance_payload": dict(row.provenance_payload or {}) if isinstance(row.provenance_payload, dict) else {},
                })
            projection_elapsed_ms = (time.perf_counter() - projection_started) * 1000.0
            elapsed_ms = (time.perf_counter() - started) * 1000.0

            logger.info(
                "TTL_PERF event=registry_iis_discovery_db_page workspace_id=%s category=%s "
                "rows=%d limit=%d direction=%s search_token_count=%d parent_filter_count=%d "
                "query_ms=%.3f projection_ms=%.3f elapsed_ms=%.3f",
                workspace_id, category, len(result), int(limit), direction,
                search_token_count, len(parent_values), query_elapsed_ms,
                projection_elapsed_ms, elapsed_ms,
            )
            return result
        finally:
            self._close_operation_session(db)

    def workspace_records_page(
        self,
        workspace_id: int,
        *,
        offset: int,
        limit: int,
        evidence_type: str | None = None,
        evidence_types: list[str] | None = None,
        provider_name: str | None = None,
        lifecycle: str | None = None,
        evidence_class: str | None = None,
    ) -> list[EvidenceRegistryRecord]:

        db = self._session()

        try:
            query = db.query(EvidenceRegistryModel).filter(
                EvidenceRegistryModel.workspace_id == workspace_id
            )
            query = _apply_workspace_registry_filters(
                query,
                evidence_type=evidence_type,
                evidence_types=evidence_types,
                provider_name=provider_name,
                lifecycle=lifecycle,
                evidence_class=evidence_class,
            )

            # List rows do not expose canonical/provenance payloads or payload
            # integrity sidecars. Defer these potentially large columns instead
            # of hydrating them for every 50-row Explorer page.
            models = (
                query
                .options(
                    defer(EvidenceRegistryModel.canonical_payload),
                    defer(EvidenceRegistryModel.provenance_payload),
                    defer(EvidenceRegistryModel.payload_hash),
                    defer(EvidenceRegistryModel.evidence_payload_size),
                )
                .order_by(
                    EvidenceRegistryModel.registered_at.desc(),
                    EvidenceRegistryModel.canonical_evidence_id.desc(),
                )
                .offset(offset)
                .limit(limit)
                .all()
            )

            return [
                self._to_domain(model)
                for model in models
            ]

        finally:
            db.close()

    def workspace_search_candidates(
        self,
        workspace_id: int,
        query: str,
        *,
        evidence_type: str | None = None,
        provider_name: str | None = None,
        lifecycle: str | None = None,
        evidence_class: str | None = None,
    ) -> Iterator[EvidenceRegistryRecord]:
        """Stream text-search candidates for one workspace without large payloads."""
        normalized = str(query or "").strip()
        if not normalized:
            return

        escaped = normalized.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        searchable_columns = (
            EvidenceRegistryModel.canonical_evidence_id,
            EvidenceRegistryModel.evidence_type,
            EvidenceRegistryModel.evidence_hash,
            EvidenceRegistryModel.provider_id,
            EvidenceRegistryModel.synchronization_batch,
            EvidenceRegistryModel.synchronization_session,
            EvidenceRegistryModel.provider_name,
            EvidenceRegistryModel.provider_platform,
            EvidenceRegistryModel.broker_server,
            EvidenceRegistryModel.broker_account_id,
            EvidenceRegistryModel.broker_account_name,
            EvidenceRegistryModel.account_state,
            EvidenceRegistryModel.account_currency,
            EvidenceRegistryModel.original_ticket_id,
            EvidenceRegistryModel.original_deal_id,
            EvidenceRegistryModel.original_order_id,
            EvidenceRegistryModel.original_position_id,
            EvidenceRegistryModel.original_execution_id,
        )
        search_predicates = [column.ilike(pattern, escape="\\") for column in searchable_columns]
        search_predicates.append(
            cast(EvidenceRegistryModel.metadata_payload, Text).ilike(pattern, escape="\\")
        )

        db = self._session()
        search_started = time.perf_counter()
        candidate_count = 0
        try:
            query_builder = db.query(EvidenceRegistryModel).filter(
                EvidenceRegistryModel.workspace_id == workspace_id,
                or_(*search_predicates),
            )
            query_builder = _apply_workspace_registry_filters(
                query_builder,
                evidence_type=evidence_type,
                provider_name=provider_name,
                lifecycle=lifecycle,
                evidence_class=evidence_class,
            )
            streamed = (
                query_builder
                .options(
                    defer(EvidenceRegistryModel.canonical_payload),
                    defer(EvidenceRegistryModel.provenance_payload),
                    defer(EvidenceRegistryModel.payload_hash),
                    defer(EvidenceRegistryModel.evidence_payload_size),
                )
                .order_by(
                    EvidenceRegistryModel.registered_at.desc(),
                    EvidenceRegistryModel.canonical_evidence_id.desc(),
                )
                .yield_per(250)
            )
            for model in streamed:
                candidate_count += 1
                yield self._to_domain(model)
        finally:
            perf_logger.info(
                "TTL_PERF event=registry_workspace_search_candidates workspace_id=%s "
                "query_chars=%d candidate_rows=%d elapsed_ms=%.3f",
                workspace_id, len(normalized), candidate_count,
                (time.perf_counter() - search_started) * 1000.0,
            )
            self._close_operation_session(db)

    def workspace_count(
        self,
        workspace_id: int,
        *,
        evidence_type: str | None = None,
        evidence_types: list[str] | None = None,
        provider_name: str | None = None,
        lifecycle: str | None = None,
        evidence_class: str | None = None,
    ) -> int:

        db = self._session()

        try:
            query = db.query(
                EvidenceRegistryModel
            ).filter(
                EvidenceRegistryModel.workspace_id
                == workspace_id
            )

            query = _apply_workspace_registry_filters(
                query,
                evidence_type=evidence_type,
                evidence_types=evidence_types,
                provider_name=provider_name,
                lifecycle=lifecycle,
                evidence_class=evidence_class,
            )
            return query.count()

        finally:
            db.close()

    def workspace_package_count(
        self,
        workspace_id: int,
    ) -> int:

        db = self._session()

        try:
            return (
                db.query(
                    EvidenceRegistryModel.synchronization_batch
                )
                .filter(
                    EvidenceRegistryModel.workspace_id
                    == workspace_id,
                    EvidenceRegistryModel.synchronization_batch
                    .isnot(None),
                )
                .distinct()
                .count()
            )

        finally:
            db.close()

    def workspace_packages_page(
        self,
        workspace_id: int,
        *,
        offset: int,
        limit: int,
    ) -> list[dict[str, Any]]:

        db = self._session()

        try:
            rows = (
                db.query(
                    EvidenceRegistryModel.synchronization_batch.label(
                        "synchronization_batch"
                    ),
                    func.count(
                        EvidenceRegistryModel.canonical_evidence_id
                    ).label(
                        "record_count"
                    ),
                    func.min(
                        EvidenceRegistryModel.synchronization_session
                    ).label(
                        "synchronization_session"
                    ),
                    func.min(
                        EvidenceRegistryModel.provider_name
                    ).label(
                        "provider_name"
                    ),
                    func.min(
                        EvidenceRegistryModel.provider_platform
                    ).label(
                        "provider_platform"
                    ),
                    func.min(
                        EvidenceRegistryModel.broker_account_id
                    ).label(
                        "broker_account_id"
                    ),
                    func.min(
                        EvidenceRegistryModel.registered_at
                    ).label(
                        "first_registered_at"
                    ),
                    func.max(
                        EvidenceRegistryModel.registered_at
                    ).label(
                        "last_registered_at"
                    ),
                )
                .filter(
                    EvidenceRegistryModel.workspace_id
                    == workspace_id,
                    EvidenceRegistryModel.synchronization_batch
                    .isnot(None),
                )
                .group_by(
                    EvidenceRegistryModel.synchronization_batch
                )
                .order_by(
                    func.max(
                        EvidenceRegistryModel.registered_at
                    ).desc()
                )
                .offset(offset)
                .limit(limit)
                .all()
            )

            return [
                {
                    "synchronization_batch": row.synchronization_batch,
                    "record_count": int(row.record_count or 0),
                    "synchronization_session": row.synchronization_session,
                    "provider_name": row.provider_name,
                    "provider_platform": row.provider_platform,
                    "broker_account_id": row.broker_account_id,
                    "first_registered_at": row.first_registered_at,
                    "last_registered_at": row.last_registered_at,
                }
                for row in rows
            ]

        finally:
            db.close()

    def workspace_summary(
        self,
        workspace_id: int,
    ) -> dict[str, Any]:
        """Return canonical Registry aggregates using one GROUPING SETS scan.

        The four logical outputs (total, lifecycle, provider and evidence type)
        are produced from one workspace-filtered input relation. PostgreSQL's
        GROUPING SETS keeps these aggregates in one statement snapshot without
        repeating four independent scans of the workspace rows.
        """
        summary_started = time.perf_counter()
        session_started = time.perf_counter()
        db = self._session()
        session_create_ms = (time.perf_counter() - session_started) * 1000.0
        statement_fetch_ms = 0.0
        result_mapping_ms = 0.0
        outcome = "SUCCESS"

        try:
            lifecycle = EvidenceRegistryModel.lifecycle
            provider = EvidenceRegistryModel.provider_name
            evidence_type = EvidenceRegistryModel.evidence_type
            grouping_mask = func.grouping(lifecycle, provider, evidence_type)

            metric = case(
                (grouping_mask == 7, literal("total")),
                (grouping_mask == 3, literal("lifecycle")),
                (grouping_mask == 5, literal("provider")),
                (grouping_mask == 6, literal("evidence_type")),
                else_=literal("unknown"),
            ).label("metric")
            category = case(
                (grouping_mask == 3, cast(lifecycle, Text)),
                (grouping_mask == 5, cast(provider, Text)),
                (grouping_mask == 6, cast(evidence_type, Text)),
                else_=literal(""),
            ).label("category")

            statement = (
                select(
                    metric,
                    category,
                    func.count(EvidenceRegistryModel.canonical_evidence_id).label("record_count"),
                )
                .where(EvidenceRegistryModel.workspace_id == workspace_id)
                .group_by(
                    func.grouping_sets(
                        tuple_(),
                        tuple_(lifecycle),
                        tuple_(provider),
                        tuple_(evidence_type),
                    )
                )
            )

            # This duration intentionally includes connection checkout/RLS
            # transaction setup, PostgreSQL execution and result fetching.
            fetch_started = time.perf_counter()
            rows = db.execute(statement).all()
            statement_fetch_ms = (time.perf_counter() - fetch_started) * 1000.0

            mapping_started = time.perf_counter()
            result: dict[str, Any] = {
                "total_records": 0,
                "lifecycle_counts": {},
                "provider_counts": {},
                "evidence_type_counts": {},
            }
            destinations = {
                "lifecycle": "lifecycle_counts",
                "provider": "provider_counts",
                "evidence_type": "evidence_type_counts",
            }
            for metric_name, category_name, record_count in rows:
                if metric_name == "total":
                    result["total_records"] = int(record_count or 0)
                else:
                    result[destinations[metric_name]][str(category_name)] = int(record_count or 0)
            result_mapping_ms = (time.perf_counter() - mapping_started) * 1000.0
            return result
        except Exception:
            outcome = "FAILED"
            raise
        finally:
            close_started = time.perf_counter()
            try:
                db.close()
            finally:
                close_ms = (time.perf_counter() - close_started) * 1000.0
                perf_logger.info(
                    "TTL_PERF event=registry_workspace_summary_complete "
                    "elapsed_ms=%.3f session_create_ms=%.3f statement_fetch_ms=%.3f "
                    "result_mapping_ms=%.3f session_close_ms=%.3f status=%s",
                    (time.perf_counter() - summary_started) * 1000.0,
                    session_create_ms,
                    statement_fetch_ms,
                    result_mapping_ms,
                    close_ms,
                    outcome,
                )

    def search(
        self,
        workspace_id: int,
        query: str,
    ) -> list[EvidenceRegistryRecord]:

        normalized = query.strip().lower()

        records = self.workspace_records(
            workspace_id
        )

        if not normalized:
            return records

        matches: list[
            EvidenceRegistryRecord
        ] = []

        for record in records:

            provider = record.provider

            values = [
                record.canonical_evidence_id,
                self._evidence_type(record),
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

            values.extend(
                str(value)
                for value in (
                    record.metadata or {}
                ).values()
                if value is not None
            )

            if any(
                normalized in str(value).lower()
                for value in values
                if value is not None
            ):
                matches.append(record)

        return matches

    def delete(
        self,
        canonical_evidence_id: str,
    ) -> None:

        db = self._session()

        try:
            model = (
                db.query(
                    EvidenceRegistryModel
                )
                .filter(
                    EvidenceRegistryModel.canonical_evidence_id
                    == canonical_evidence_id
                )
                .first()
            )

            if model is not None:
                db.delete(model)
                db.commit()

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()

    def clear(
        self,
    ) -> None:

        db = self._session()

        try:
            db.query(
                EvidenceRegistryModel
            ).delete(
                synchronize_session=False
            )

            db.commit()

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()


database_evidence_registry_persistence = (
    DatabaseEvidenceRegistryPersistence()
)


__all__ = [
    "DatabaseEvidenceRegistryPersistence",
    "database_evidence_registry_persistence",
]
