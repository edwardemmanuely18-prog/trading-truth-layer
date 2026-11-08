"""
Trading Truth Layer (TTL)

V2 Evidence Registry

SQLAlchemy-backed durable persistence.
"""

from __future__ import annotations

import logging
import time

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from typing import Any, Iterable
from collections.abc import Iterator

from sqlalchemy.orm import Session

from sqlalchemy import and_, cast, func, or_, String
from sqlalchemy.exc import OperationalError
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.db import SessionLocal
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


from .base import (
    BaseEvidenceRegistryPersistence,
    EvidenceRegistryPersistenceItem,
)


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
    ) -> None:
        self.session_factory = session_factory
        # A ContextVar scopes reuse to one synchronous UEA batch/task. It avoids
        # a shared mutable Session on the persistence singleton, so concurrent
        # requests never borrow each other's transaction/session.
        self._active_batch_session: ContextVar[Session | None] = ContextVar(
            f"ttl_evidence_registry_batch_session_{id(self)}",
            default=None,
        )

    # ========================================================
    # Session
    # ========================================================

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
    ) -> None:

        db = self._session()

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

            db.add(
                self._to_model(
                    record,
                    canonical_payload=canonical_payload,
                    provenance_payload=provenance_payload,
                    payload_hash=payload_hash,
                    evidence_payload_size=evidence_payload_size,
                )
            )

            db.commit()

        except Exception:
            db.rollback()
            raise

        finally:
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
                    for model in model_chunk:
                        state = model.__dict__
                        values.append({
                            column.key: state[column.key]
                            for column in EvidenceRegistryModel.__table__.columns
                            if column.key in state
                        })
                    statement = insert_builder(EvidenceRegistryModel).values(values)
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
                    func.upper(
                        cast(
                            EvidenceRegistryModel.evidence_type,
                            String,
                        )
                    ).in_(normalized_types)
                )
            elif evidence_type:
                query = query.filter(
                    EvidenceRegistryModel.evidence_type
                    == str(evidence_type).strip().upper()
                )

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

                    batch_size = 1000
                    cursor_registered_at = None
                    cursor_evidence_id = None
                    batch_index = 0

                    while True:
                        batch_query = build_query(db).order_by(
                            EvidenceRegistryModel.registered_at.desc(),
                            EvidenceRegistryModel.canonical_evidence_id.desc(),
                        )

                        if cursor_registered_at is not None:
                            batch_query = batch_query.filter(
                                (
                                    EvidenceRegistryModel.registered_at
                                    < cursor_registered_at
                                )
                                | (
                                    (
                                        EvidenceRegistryModel.registered_at
                                        == cursor_registered_at
                                    )
                                    & (
                                        EvidenceRegistryModel.canonical_evidence_id
                                        < cursor_evidence_id
                                    )
                                )
                            )

                        try:
                            batch = batch_query.limit(batch_size).all()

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
                                    (
                                        EvidenceRegistryModel.registered_at
                                        < cursor_registered_at
                                    )
                                    | (
                                        (
                                            EvidenceRegistryModel.registered_at
                                            == cursor_registered_at
                                        )
                                        & (
                                            EvidenceRegistryModel.canonical_evidence_id
                                            < cursor_evidence_id
                                        )
                                    )
                                )

                            batch = batch_query.limit(batch_size).all()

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
                        batch_records = [
                            self._to_domain(
                                model,
                                include_payload=include_payload,
                            )
                            for model in batch
                        ]

                        records.extend(batch_records)

                        batch_index += 1

                        logger.debug(
                            "Registry claim batch hydrated",
                            extra={
                                "workspace_id": workspace_id,
                                "batch_index": batch_index,
                                "batch_size": len(batch_records),
                                "hydrated_record_count": len(records),
                            },
                        )

                        cursor_registered_at = next_cursor_registered_at
                        cursor_evidence_id = next_cursor_evidence_id

                        if len(batch_records) < batch_size:
                            break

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

    def workspace_records_page(
        self,
        workspace_id: int,
        *,
        offset: int,
        limit: int,
        evidence_type: str | None = None,
        evidence_types: list[str] | None = None,
    ) -> list[EvidenceRegistryRecord]:

        db = self._session()

        try:
            query = db.query(
                EvidenceRegistryModel
            ).filter(
                EvidenceRegistryModel.workspace_id
                == workspace_id
            )

            normalized_types = sorted(
                {
                    str(value).strip().upper()
                    for value in (evidence_types or ())
                    if str(value).strip()
                }
            )

            if normalized_types:
                query = query.filter(
                    func.upper(
                        cast(
                            EvidenceRegistryModel.evidence_type,
                            String,
                        )
                    ).in_(normalized_types)
                )
            elif evidence_type:
                query = query.filter(
                    func.upper(
                        cast(
                            EvidenceRegistryModel.evidence_type,
                            String,
                        )
                    )
                    == str(evidence_type).strip().upper()
                )

            models = (
                query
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

    def workspace_count(
        self,
        workspace_id: int,
        *,
        evidence_type: str | None = None,
        evidence_types: list[str] | None = None,
    ) -> int:

        db = self._session()

        try:
            query = db.query(
                EvidenceRegistryModel
            ).filter(
                EvidenceRegistryModel.workspace_id
                == workspace_id
            )

            normalized_types = sorted(
                {
                    str(value).strip().upper()
                    for value in (evidence_types or ())
                    if str(value).strip()
                }
            )

            if normalized_types:
                query = query.filter(
                    func.upper(
                        cast(
                            EvidenceRegistryModel.evidence_type,
                            String,
                        )
                    ).in_(normalized_types)
                )
            elif evidence_type:
                query = query.filter(
                    func.upper(
                        cast(
                            EvidenceRegistryModel.evidence_type,
                            String,
                        )
                    )
                    == str(evidence_type).strip().upper()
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
        """
        Return aggregate V2 registry statistics directly from PostgreSQL.

        This avoids materializing the complete workspace registry into
        Python just to calculate summary counts.
        """

        db = self._session()

        try:
            total_records = (
                db.query(
                    func.count(
                        EvidenceRegistryModel.canonical_evidence_id
                    )
                )
                .filter(
                    EvidenceRegistryModel.workspace_id
                    == workspace_id
                )
                .scalar()
                or 0
            )

            lifecycle_rows = (
                db.query(
                    EvidenceRegistryModel.lifecycle,
                    func.count(
                        EvidenceRegistryModel.canonical_evidence_id
                    ),
                )
                .filter(
                    EvidenceRegistryModel.workspace_id
                    == workspace_id
                )
                .group_by(
                    EvidenceRegistryModel.lifecycle
                )
                .all()
            )

            provider_rows = (
                db.query(
                    EvidenceRegistryModel.provider_name,
                    func.count(
                        EvidenceRegistryModel.canonical_evidence_id
                    ),
                )
                .filter(
                    EvidenceRegistryModel.workspace_id
                    == workspace_id
                )
                .group_by(
                    EvidenceRegistryModel.provider_name
                )
                .all()
            )

            evidence_type_rows = (
                db.query(
                    EvidenceRegistryModel.evidence_type,
                    func.count(
                        EvidenceRegistryModel.canonical_evidence_id
                    ),
                )
                .filter(
                    EvidenceRegistryModel.workspace_id
                    == workspace_id
                )
                .group_by(
                    EvidenceRegistryModel.evidence_type
                )
                .all()
            )

            return {
                "total_records": int(
                    total_records
                ),
                "lifecycle_counts": {
                    str(lifecycle): int(count)
                    for lifecycle, count
                    in lifecycle_rows
                },
                "provider_counts": {
                    str(provider): int(count)
                    for provider, count
                    in provider_rows
                },
                "evidence_type_counts": {
                    str(evidence_type): int(count)
                    for evidence_type, count
                    in evidence_type_rows
                },
            }

        finally:
            db.close()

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
