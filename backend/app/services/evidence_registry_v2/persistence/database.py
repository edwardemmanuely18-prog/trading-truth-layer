"""
Trading Truth Layer (TTL)

V2 Evidence Registry

SQLAlchemy-backed durable persistence.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from sqlalchemy import cast, func, String
from sqlalchemy.exc import OperationalError

from app.core.db import SessionLocal
from app.models.evidence_registry import EvidenceRegistryModel
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceRegistryRecord,
    ProviderIdentity,
)
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceLifecycle,
)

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

    # ========================================================
    # Session
    # ========================================================

    def _session(self) -> Session:
        return self.session_factory()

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

        if not items:
            return

        db = self._session()

        try:
            canonical_ids = [
                item.record.canonical_evidence_id
                for item in items
            ]

            existing_ids = {
                row[0]
                for row in (
                    db.query(
                        EvidenceRegistryModel.canonical_evidence_id
                    )
                    .filter(
                        EvidenceRegistryModel.canonical_evidence_id.in_(
                            canonical_ids
                        )
                    )
                    .all()
                )
            }

            evidence_hashes = sorted(
                {
                    str(item.record.evidence_hash).strip()
                    for item in items
                    if str(item.record.evidence_hash).strip()
                }
            )

            existing_hashes = {
                row[0]
                for row in (
                    db.query(
                        EvidenceRegistryModel.evidence_hash
                    )
                    .filter(
                        EvidenceRegistryModel.workspace_id == items[0].record.workspace_id,
                        EvidenceRegistryModel.evidence_hash.in_(evidence_hashes),
                    )
                    .all()
                )
            }

            seen_hashes: set[str] = set()
            eligible_items: list[EvidenceRegistryPersistenceItem] = []

            for item in items:
                canonical_id = item.record.canonical_evidence_id
                evidence_hash = str(item.record.evidence_hash).strip()

                if canonical_id in existing_ids:
                    continue

                if evidence_hash and evidence_hash in existing_hashes:
                    # Durable deduplication: the unique workspace/hash constraint
                    # is authoritative. Treat an already-registered fingerprint
                    # as an idempotent retry rather than attempting a second INSERT.
                    continue

                if evidence_hash and evidence_hash in seen_hashes:
                    # Prevent two records in the same batch from colliding with
                    # one another even before PostgreSQL enforces the constraint.
                    continue

                if evidence_hash:
                    seen_hashes.add(evidence_hash)

                eligible_items.append(item)

            models = [
                self._to_model(
                    item.record,
                    canonical_payload=item.canonical_payload,
                    provenance_payload=item.provenance_payload,
                    payload_hash=item.payload_hash,
                    evidence_payload_size=item.evidence_payload_size,
                )
                for item in eligible_items
            ]

            if models:
                db.add_all(models)

            db.commit()

            print("\n" + "=" * 110)
            print("V2 REGISTRY PERSISTENCE COMMIT DEBUG")
            print(f"items_received = {len(items)}")
            print(f"models_written = {len(models)}")

            for item in items:
                evidence_type = (
                    item.record.evidence_type.value
                    if hasattr(item.record.evidence_type, "value")
                    else str(item.record.evidence_type)
                )

                if str(evidence_type).upper() not in {
                    "BALANCE",
                    "EQUITY",
                    "MARGIN",
                    "BUYING_POWER",
                }:
                    continue

                canonical_payload = item.canonical_payload
                timing = (
                    canonical_payload.get("timing", {})
                    if isinstance(canonical_payload, dict)
                    else {}
                )

                print(
                    "PERSISTED_EVIDENCE:",
                    {
                        "canonical_evidence_id": item.record.canonical_evidence_id,
                        "evidence_type": str(evidence_type).upper(),
                        "workspace_id": item.record.workspace_id,
                        "payload_has_timing": isinstance(timing, dict) and bool(timing),
                        "observed_at": (
                            timing.get("observed_at")
                            if isinstance(timing, dict)
                            else None
                        ),
                        "payload_keys": (
                            sorted(canonical_payload.keys())
                            if isinstance(canonical_payload, dict)
                            else []
                        ),
                    },
                )

            print("=" * 110)

            debug_workspace_id = (
                items[0].record.workspace_id
                if items
                else None
            )

            latest_rows = (
                db.query(EvidenceRegistryModel)
                .filter(
                    EvidenceRegistryModel.workspace_id == debug_workspace_id,
                    func.upper(
                        cast(
                            EvidenceRegistryModel.evidence_type,
                            String,
                        )
                    ).in_(
                        [
                            "BALANCE",
                            "EQUITY",
                            "MARGIN",
                            "BUYING_POWER",
                        ]
                    ),
                )
                .order_by(
                    EvidenceRegistryModel.registered_at.desc()
                )
                .limit(12)
                .all()
            )

            print("LATEST_REGISTRY_ROWS_AFTER_COMMIT:")

            for row in latest_rows:
                payload = row.canonical_payload or {}
                timing = payload.get("timing") or {}

                print(
                    {
                        "canonical_evidence_id": row.canonical_evidence_id,
                        "evidence_type": row.evidence_type,
                        "registered_at": row.registered_at,
                        "observed_at": timing.get("observed_at"),
                        "payload_keys": sorted(payload.keys()),
                    }
                )

            print("=" * 110)

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()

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
    ) -> EvidenceRegistryRecord | None:
        """Return one durable registry record by exact evidence fingerprint."""
        normalized_hash = str(evidence_hash).strip()
        if not normalized_hash:
            return None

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
                return None

            return self._to_domain(model)
        finally:
            db.close()

    def exists_by_evidence_hash(
        self,
        evidence_hash: str,
    ) -> bool:
        """Return True when an evidence fingerprint already exists durably."""
        normalized_hash = str(evidence_hash).strip()
        if not normalized_hash:
            return False

        db = self._session()
        try:
            return (
                db.query(
                    EvidenceRegistryModel.canonical_evidence_id
                )
                .filter(
                    EvidenceRegistryModel.evidence_hash
                    == normalized_hash
                )
                .first()
                is not None
            )
        finally:
            db.close()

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
    ) -> list[EvidenceRegistryRecord]:
        """
        Return workspace registry records, optionally bounded by evidence type.

        The unfiltered call remains available for registry browsing. Claim
        materialization must pass ``evidence_types`` so PostgreSQL performs the
        claim-specific reduction before records are hydrated into Python.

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

        def build_query(session: Session):
            query = (
                session.query(EvidenceRegistryModel)
                .filter(
                    EvidenceRegistryModel.workspace_id
                    == workspace_id
                )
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

                            print(
                                "[V2 REGISTRY][DB_RETRY] "
                                "Recovered a closed PostgreSQL connection while loading "
                                f"claim batch for workspace={workspace_id}; "
                                "retrying the current batch once on a fresh Session.",
                                flush=True,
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

                        print(
                            "[V2 REGISTRY][CLAIM_BATCH]",
                            {
                                "workspace_id": workspace_id,
                                "batch_index": batch_index,
                                "batch_size": len(batch_records),
                                "hydrated_record_count": len(records),
                            },
                            flush=True,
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

                        print(
                            "[V2 REGISTRY][DB_RETRY] "
                            "Recovered a closed PostgreSQL connection while loading "
                            f"workspace={workspace_id}; retrying workspace_records once "
                            "on a fresh Session.",
                            flush=True,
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
