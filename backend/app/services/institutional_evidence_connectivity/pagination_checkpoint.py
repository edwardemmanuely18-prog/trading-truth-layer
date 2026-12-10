"""Encrypted, bounded persistence primitives for IEC source pagination.

This module does not acquire or register evidence. The orchestration layer must
commit the next cursor only after the page's canonical Registry registration is
confirmed; a failed page stays at the last committed cursor and is replayable.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.exc import IntegrityError

from .contracts.common import ContractValidationError, assert_no_secret_material


class IECCheckpointError(RuntimeError):
    """Base class for safe, non-sensitive checkpoint failures."""


class CheckpointLeaseHeld(IECCheckpointError):
    pass


class CheckpointConflict(IECCheckpointError):
    pass


class CursorProtectionError(IECCheckpointError):
    pass


class CursorCycleDetected(IECCheckpointError):
    pass


class PaginationLimitExceeded(IECCheckpointError):
    pass


class CheckpointSnapshotMismatch(IECCheckpointError):
    pass


def _utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _cursor_fingerprint(cursor: str | None) -> str | None:
    if cursor is None:
        return None
    return hashlib.sha256(cursor.encode("utf-8")).hexdigest()


def derive_iec_dataset_key(descriptor: Mapping[str, Any]) -> str:
    """Derive a stable key for source+dataset+scope+window identity.

    Callers should include the source schema/system, requirement data family,
    requested fields/metrics, normalized request and requirement scopes, time
    window, and source environment. Credential values are rejected; only canonical
    request data belongs in this descriptor.
    """
    if not isinstance(descriptor, Mapping) or not descriptor:
        raise ValueError("dataset descriptor must be a non-empty mapping")
    stable = dict(descriptor)
    assert_no_secret_material(stable, field_name="iec_checkpoint_dataset_descriptor")
    try:
        encoded = json.dumps(stable, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("dataset descriptor must contain only finite JSON-compatible values") from exc
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class InstitutionalPaginationLimits:
    """Hard upper bounds for one persisted IEC pagination run."""

    max_pages: int = 100
    max_records: int = 100_000
    max_metrics: int = 10_000
    max_bytes: int = 64 * 1024 * 1024
    max_duration_seconds: int = 600
    max_retries_per_page: int = 2
    checkpoint_ttl_seconds: int = 86_400
    lease_seconds: int = 120

    def __post_init__(self) -> None:
        bounds = {
            "max_pages": (self.max_pages, 1, 500),
            "max_records": (self.max_records, 1, 1_000_000),
            "max_metrics": (self.max_metrics, 1, 100_000),
            "max_bytes": (self.max_bytes, 1, 512 * 1024 * 1024),
            "max_duration_seconds": (self.max_duration_seconds, 1, 3_600),
            "max_retries_per_page": (self.max_retries_per_page, 0, 5),
            "checkpoint_ttl_seconds": (self.checkpoint_ttl_seconds, 60, 30 * 24 * 3600),
            "lease_seconds": (self.lease_seconds, 10, 900),
        }
        for name, (value, minimum, maximum) in bounds.items():
            if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
                raise ValueError(f"{name} must be an integer between {minimum} and {maximum}")


@dataclass(frozen=True, slots=True)
class IECCheckpointIdentity:
    """Complete identity boundary for a resumable dataset/window acquisition."""

    workspace_id: int
    institutional_profile_id: str
    source_node_id: str
    psc_id: str
    connection_id: str
    authorization_grant_ref: str
    request_id: str
    requirement_id: str
    dataset_key: str

    def __post_init__(self) -> None:
        if isinstance(self.workspace_id, bool) or not isinstance(self.workspace_id, int) or self.workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer")
        for name in (
            "institutional_profile_id", "source_node_id", "psc_id", "connection_id",
            "authorization_grant_ref", "request_id", "requirement_id", "dataset_key",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")
        if len(self.dataset_key) != 64 or any(ch not in "0123456789abcdef" for ch in self.dataset_key.lower()):
            raise ValueError("dataset_key must be a lowercase or uppercase SHA-256 hex digest")

    @property
    def checkpoint_key(self) -> str:
        body = {
            "workspace_id": self.workspace_id,
            "institutional_profile_id": self.institutional_profile_id,
            "source_node_id": self.source_node_id,
            "psc_id": self.psc_id,
            "connection_id": self.connection_id,
            "authorization_grant_ref": self.authorization_grant_ref,
            "request_id": self.request_id,
            "requirement_id": self.requirement_id,
            "dataset_key": self.dataset_key,
        }
        encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


class FernetCursorProtector:
    """Encrypt opaque source cursors at rest using a deployment-managed Fernet key.

    The key must be generated once, stored in the deployment's secret manager, and
    shared by every API worker that resumes the same checkpoints. It must never be
    committed to the repository. Rotation requires retaining old decrypt keys until
    all checkpoints encrypted by them have expired or been completed.
    """

    ENV_NAME = "TTL_IEC_CURSOR_ENCRYPTION_KEY"

    def __init__(self, key: bytes | str) -> None:
        if isinstance(key, str):
            try:
                key = key.encode("ascii", errors="strict")
            except UnicodeEncodeError as exc:
                raise CursorProtectionError("IEC cursor encryption key is invalid") from exc
        try:
            self._fernet = Fernet(key)
        except Exception as exc:
            raise CursorProtectionError("IEC cursor encryption key is invalid") from exc

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "FernetCursorProtector":
        """Build a protector from the centralized application secret setting.

        An explicit ``environ`` mapping is intentionally authoritative and isolated;
        this preserves deterministic tests and callers that supply a scoped config.
        Normal application callers use ``app.core.config.settings`` so the secret
        can come from the deployment environment or the selected Pydantic ``.env``
        file. The raw secret is never added to the general IEC runtime dictionary.
        """
        if environ is not None:
            key = environ.get(cls.ENV_NAME)
        else:
            try:
                from app.core.config import settings
            except ImportError:
                # Retain support for isolated service use without the application
                # package; deployed API processes always use centralized settings.
                key = os.environ.get(cls.ENV_NAME)
            else:
                configured = getattr(settings, cls.ENV_NAME, None)
                if configured is None:
                    key = None
                elif hasattr(configured, "get_secret_value"):
                    key = configured.get_secret_value()
                else:
                    key = str(configured)

        if not key:
            raise CursorProtectionError("IEC cursor encryption is not configured")
        return cls(key)

    def encrypt(self, cursor: str) -> str:
        if not isinstance(cursor, str) or not cursor or len(cursor) > 2048:
            raise CursorProtectionError("IEC cursor is empty or exceeds the source contract limit")
        return self._fernet.encrypt(cursor.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        if not isinstance(ciphertext, str) or not ciphertext:
            raise CursorProtectionError("IEC cursor ciphertext is missing")
        try:
            value = self._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeError, ValueError) as exc:
            raise CursorProtectionError("IEC cursor ciphertext cannot be decrypted by the configured key") from exc
        if not value or len(value) > 2048:
            raise CursorProtectionError("decrypted IEC cursor violates the source contract limit")
        return value


@dataclass(frozen=True, slots=True)
class IECCheckpointSnapshot:
    checkpoint_key: str
    state: str
    page_number_next: int
    pages_committed: int
    records_committed: int
    metrics_committed: int
    bytes_committed: int
    current_cursor: str | None = field(default=None, repr=False)
    source_snapshot_id: str | None = None
    expires_at: datetime | None = None
    lease_expires_at: datetime | None = None
    last_error_code: str | None = None
    registered_evidence_refs: tuple[str, ...] = ()
    registered_source_metric_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class IECPageCommit:
    page_number: int
    consumed_cursor: str | None = field(default=None, repr=False)
    next_cursor: str | None = field(default=None, repr=False)
    records_count: int = 0
    metrics_count: int = 0
    bytes_count: int = 0
    pagination_complete: bool = False
    source_snapshot_id: str | None = None
    registered_evidence_refs: tuple[str, ...] = ()
    registered_source_metric_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if isinstance(self.page_number, bool) or not isinstance(self.page_number, int) or self.page_number < 1:
            raise ValueError("page_number must be a positive integer")
        for name in ("records_count", "metrics_count", "bytes_count"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.next_cursor is not None and (not self.next_cursor or len(self.next_cursor) > 2048):
            raise ValueError("next_cursor must be a non-empty string of at most 2048 characters")
        if self.next_cursor is not None and self.pagination_complete:
            raise ValueError("a page with next_cursor cannot be pagination_complete")
        if self.source_snapshot_id is not None:
            if not isinstance(self.source_snapshot_id, str) or not self.source_snapshot_id.strip() or len(self.source_snapshot_id) > 256:
                raise ValueError("source_snapshot_id must be a non-empty string of at most 256 characters")
        for field_name in ("registered_evidence_refs", "registered_source_metric_refs"):
            values = getattr(self, field_name)
            if not isinstance(values, tuple) or any(not isinstance(value, str) or not value.strip() or len(value) > 512 for value in values):
                raise ValueError(f"{field_name} must be a tuple of non-empty canonical references")
            if len(set(values)) != len(values):
                raise ValueError(f"{field_name} must not contain duplicate references")


class SQLAlchemyIECCheckpointRepository:
    """Workspace-scoped checkpoint store; cursor plaintext is never written to SQL."""

    def __init__(self, *, session_factory=None, model=None, cursor_protector: FernetCursorProtector) -> None:
        if cursor_protector is None:
            raise TypeError("cursor_protector is required")
        if session_factory is None:
            try:
                from app.core.db import SessionLocal
            except Exception as exc:
                raise RuntimeError("IEC checkpoint persistence requires the application database session factory") from exc
            session_factory = SessionLocal
        if model is None:
            try:
                from app.models.institutional_evidence_connectivity import IECInstitutionalAcquisitionCheckpointModel
            except Exception as exc:
                raise RuntimeError("IEC checkpoint ORM model is not available") from exc
            model = IECInstitutionalAcquisitionCheckpointModel
        self.session_factory = session_factory
        self.model = model
        self.cursor_protector = cursor_protector

    @staticmethod
    def _snapshot(row: Any, protector: FernetCursorProtector) -> IECCheckpointSnapshot:
        cursor = protector.decrypt(row.cursor_ciphertext) if row.cursor_ciphertext else None
        if cursor is not None and _cursor_fingerprint(cursor) != row.cursor_fingerprint:
            raise CursorProtectionError("IEC cursor fingerprint does not match the encrypted checkpoint")
        return IECCheckpointSnapshot(
            checkpoint_key=row.checkpoint_key,
            state=row.state,
            page_number_next=int(row.pages_committed) + 1,
            pages_committed=int(row.pages_committed),
            records_committed=int(row.records_committed),
            metrics_committed=int(row.metrics_committed),
            bytes_committed=int(row.bytes_committed),
            current_cursor=cursor,
            source_snapshot_id=row.source_snapshot_id,
            expires_at=_utc(row.expires_at),
            lease_expires_at=_utc(row.lease_expires_at) if row.lease_expires_at else None,
            last_error_code=row.last_error_code,
            registered_evidence_refs=tuple(row.registered_evidence_refs_json or ()),
            registered_source_metric_refs=tuple(row.registered_source_metric_refs_json or ()),
        )

    def start_or_resume(
        self,
        identity: IECCheckpointIdentity,
        *,
        lease_owner: str,
        limits: InstitutionalPaginationLimits = InstitutionalPaginationLimits(),
        now: datetime | None = None,
        restart_failed: bool = False,
    ) -> IECCheckpointSnapshot:
        now = _utc(now)
        if not isinstance(lease_owner, str) or not lease_owner.strip() or len(lease_owner) > 128:
            raise ValueError("lease_owner must be a non-empty string of at most 128 characters")
        model = self.model
        db = self.session_factory()
        try:
            row = db.query(model).filter(model.checkpoint_key == identity.checkpoint_key).with_for_update().first()
            if row is None:
                row = model(
                    checkpoint_key=identity.checkpoint_key,
                    workspace_id=identity.workspace_id,
                    institutional_profile_id=identity.institutional_profile_id,
                    source_node_id=identity.source_node_id,
                    psc_id=identity.psc_id,
                    connection_id=identity.connection_id,
                    authorization_grant_ref=identity.authorization_grant_ref,
                    request_id=identity.request_id,
                    requirement_id=identity.requirement_id,
                    dataset_key=identity.dataset_key,
                    cursor_ciphertext=None,
                    cursor_fingerprint=None,
                    seen_cursor_fingerprints_json=[],
                    registered_evidence_refs_json=[],
                    registered_source_metric_refs_json=[],
                    pages_committed=0,
                    records_committed=0,
                    metrics_committed=0,
                    bytes_committed=0,
                    state="IN_PROGRESS",
                    lease_owner=lease_owner,
                    lease_expires_at=now + timedelta(seconds=limits.lease_seconds),
                    started_at=now,
                    updated_at=now,
                    expires_at=now + timedelta(seconds=limits.checkpoint_ttl_seconds),
                    page_retry_count=0,
                    version=1,
                )
                db.add(row)
                try:
                    db.flush()
                except IntegrityError as exc:
                    db.rollback()
                    raise CheckpointConflict("IEC checkpoint was created concurrently; retry from the fresh persisted state") from exc
            else:
                expected_identity = (
                    identity.workspace_id, identity.institutional_profile_id, identity.source_node_id, identity.psc_id,
                    identity.connection_id, identity.authorization_grant_ref, identity.request_id, identity.requirement_id, identity.dataset_key,
                )
                stored_identity = (
                    row.workspace_id, row.institutional_profile_id, row.source_node_id, row.psc_id, row.connection_id,
                    row.authorization_grant_ref, row.request_id, row.requirement_id, row.dataset_key,
                )
                if stored_identity != expected_identity:
                    raise CheckpointConflict("IEC checkpoint key resolved to a different source/grant/request/window identity")
                if row.expires_at is not None and _utc(row.expires_at) <= now:
                    row.state = "EXPIRED"
                    row.cursor_ciphertext = None
                    row.cursor_fingerprint = None
                    row.seen_cursor_fingerprints_json = []
                    row.registered_evidence_refs_json = []
                    row.registered_source_metric_refs_json = []
                    row.pages_committed = 0
                    row.records_committed = 0
                    row.metrics_committed = 0
                    row.bytes_committed = 0
                    row.page_retry_count = 0
                    row.source_snapshot_id = None
                    row.started_at = now
                    row.expires_at = now + timedelta(seconds=limits.checkpoint_ttl_seconds)
                    row.completed_at = None
                    row.last_error_code = None
                    row.state = "IN_PROGRESS"
                    row.lease_owner = None
                    row.lease_expires_at = None
                if row.state == "COMPLETED":
                    # This branch is read-only: an unexpired completed checkpoint
                    # needs no commit and can be returned directly from the loaded row.
                    return self._snapshot(row, self.cursor_protector)
                if row.lease_owner and row.lease_owner != lease_owner and row.lease_expires_at and _utc(row.lease_expires_at) > now:
                    raise CheckpointLeaseHeld("IEC acquisition checkpoint is currently leased by another worker")
                if row.state == "FAILED" and not restart_failed:
                    raise CheckpointConflict("IEC checkpoint is failed; an explicit restart decision is required")
                if row.state == "FAILED" or row.state == "EXPIRED" or (row.state == "PARTIAL" and not row.cursor_ciphertext):
                    row.cursor_ciphertext = None
                    row.cursor_fingerprint = None
                    row.seen_cursor_fingerprints_json = []
                    row.registered_evidence_refs_json = []
                    row.registered_source_metric_refs_json = []
                    row.pages_committed = 0
                    row.records_committed = 0
                    row.metrics_committed = 0
                    row.bytes_committed = 0
                    row.page_retry_count = 0 if restart_failed or row.state == "EXPIRED" else row.page_retry_count
                    row.source_snapshot_id = None
                    row.started_at = now
                    row.completed_at = None
                    row.last_error_code = None
                    row.state = "IN_PROGRESS"
                row.lease_owner = lease_owner
                row.lease_expires_at = now + timedelta(seconds=limits.lease_seconds)
                row.updated_at = now
                row.version = int(row.version or 1) + 1
            # All checkpoint fields used by _snapshot are assigned or loaded in
            # this transaction. Build the immutable result before commit so the
            # session's expire_on_commit policy cannot trigger a second SELECT.
            snapshot = self._snapshot(row, self.cursor_protector)
            db.commit()
            return snapshot
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def assert_page_allowed(
        self,
        identity: IECCheckpointIdentity,
        *,
        lease_owner: str,
        page_number: int,
        records_count: int = 0,
        metrics_count: int = 0,
        bytes_count: int = 0,
        limits: InstitutionalPaginationLimits = InstitutionalPaginationLimits(),
        now: datetime | None = None,
    ) -> None:
        now = _utc(now)
        for name, value in (("records_count", records_count), ("metrics_count", metrics_count), ("bytes_count", bytes_count)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
            raise ValueError("page_number must be a positive integer")
        db = self.session_factory()
        try:
            row = db.query(self.model).filter(self.model.checkpoint_key == identity.checkpoint_key).with_for_update().first()
            self._require_owned(row, lease_owner, now)
            if page_number != int(row.pages_committed) + 1:
                raise CheckpointConflict("IEC page number does not match the next expected committed page")
            if page_number > limits.max_pages:
                raise PaginationLimitExceeded("IEC pagination page limit reached")
            if (now - _utc(row.started_at)).total_seconds() > limits.max_duration_seconds:
                raise PaginationLimitExceeded("IEC pagination duration limit reached")
            if int(row.records_committed) + records_count > limits.max_records:
                raise PaginationLimitExceeded("IEC pagination record limit reached")
            if int(row.metrics_committed) + metrics_count > limits.max_metrics:
                raise PaginationLimitExceeded("IEC pagination metric limit reached")
            if int(row.bytes_committed) + bytes_count > limits.max_bytes:
                raise PaginationLimitExceeded("IEC pagination byte limit reached")
        finally:
            db.close()

    def commit_page(
        self,
        identity: IECCheckpointIdentity,
        page: IECPageCommit,
        *,
        lease_owner: str,
        limits: InstitutionalPaginationLimits = InstitutionalPaginationLimits(),
        now: datetime | None = None,
    ) -> IECCheckpointSnapshot:
        now = _utc(now)
        db = self.session_factory()
        try:
            row = db.query(self.model).filter(self.model.checkpoint_key == identity.checkpoint_key).with_for_update().first()
            self._require_owned(row, lease_owner, now)
            if page.page_number != int(row.pages_committed) + 1:
                raise CheckpointConflict("IEC page commit is out of order")
            expected_cursor = self.cursor_protector.decrypt(row.cursor_ciphertext) if row.cursor_ciphertext else None
            if expected_cursor is not None and _cursor_fingerprint(expected_cursor) != row.cursor_fingerprint:
                raise CursorProtectionError("IEC cursor fingerprint does not match the encrypted checkpoint")
            if expected_cursor is None and row.cursor_fingerprint is not None:
                raise CursorProtectionError("IEC cursor fingerprint exists without encrypted cursor material")
            if expected_cursor != page.consumed_cursor:
                raise CheckpointConflict("IEC page commit cursor does not match the current persisted checkpoint")
            self._assert_within_limits(row, page, limits, now)
            existing_snapshot = row.source_snapshot_id
            if existing_snapshot is not None and page.source_snapshot_id != existing_snapshot:
                raise CheckpointSnapshotMismatch("Institutional source snapshot changed during paginated acquisition")
            if page.source_snapshot_id is not None:
                row.source_snapshot_id = page.source_snapshot_id
            seen = list(row.seen_cursor_fingerprints_json or [])
            next_fingerprint = _cursor_fingerprint(page.next_cursor)
            if next_fingerprint and next_fingerprint in seen:
                row.state = "FAILED"
                row.cursor_ciphertext = None
                row.cursor_fingerprint = None
                row.lease_owner = None
                row.lease_expires_at = None
                row.last_error_code = "CURSOR_CYCLE_DETECTED"
                row.updated_at = now
                row.version = int(row.version or 1) + 1
                db.commit()
                raise CursorCycleDetected("Institutional source repeated a previously observed pagination cursor")
            committed_evidence_refs = list(row.registered_evidence_refs_json or [])
            committed_metric_refs = list(row.registered_source_metric_refs_json or [])
            committed_evidence_refs.extend(ref for ref in page.registered_evidence_refs if ref not in committed_evidence_refs)
            committed_metric_refs.extend(ref for ref in page.registered_source_metric_refs if ref not in committed_metric_refs)
            row.registered_evidence_refs_json = committed_evidence_refs
            row.registered_source_metric_refs_json = committed_metric_refs
            row.pages_committed = int(row.pages_committed) + 1
            row.records_committed = int(row.records_committed) + page.records_count
            row.metrics_committed = int(row.metrics_committed) + page.metrics_count
            row.bytes_committed = int(row.bytes_committed) + page.bytes_count
            row.page_retry_count = 0
            if page.next_cursor is None and not page.pagination_complete:
                # There is no safe continuation token. Preserve truthful partial state;
                # a later retry must restart from page one, never claim final coverage.
                row.state = "PARTIAL"
                row.cursor_ciphertext = None
                row.cursor_fingerprint = None
                row.lease_owner = None
                row.lease_expires_at = None
                row.last_error_code = "SOURCE_TERMINAL_STATE_NOT_CONFIRMED"
            else:
                if next_fingerprint:
                    seen.append(next_fingerprint)
                    row.cursor_ciphertext = self.cursor_protector.encrypt(page.next_cursor)
                    row.cursor_fingerprint = next_fingerprint
                    row.seen_cursor_fingerprints_json = seen
                    row.state = "IN_PROGRESS"
                elif page.pagination_complete:
                    row.cursor_ciphertext = None
                    row.cursor_fingerprint = None
                    row.seen_cursor_fingerprints_json = seen
                    row.state = "COMPLETED"
                    row.completed_at = now
                    row.lease_owner = None
                    row.lease_expires_at = None
                    row.last_error_code = None
            if row.state == "IN_PROGRESS" and row.cursor_ciphertext:
                row.lease_expires_at = now + timedelta(seconds=limits.lease_seconds)
            row.updated_at = now
            row.version = int(row.version or 1) + 1
            # Return the exact state we are committing. A post-commit refresh
            # adds a redundant database round trip; commit failure still raises
            # and this snapshot is never returned to the caller.
            snapshot = self._snapshot(row, self.cursor_protector)
            db.commit()
            return snapshot
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def increment_page_retry(
        self,
        identity: IECCheckpointIdentity,
        *,
        lease_owner: str,
        limits: InstitutionalPaginationLimits = InstitutionalPaginationLimits(),
        now: datetime | None = None,
    ) -> int:
        """Record a bounded retry for the current cursor/page; does not advance it."""
        now = _utc(now)
        db = self.session_factory()
        try:
            row = db.query(self.model).filter(self.model.checkpoint_key == identity.checkpoint_key).with_for_update().first()
            self._require_owned(row, lease_owner, now)
            if int(row.page_retry_count) >= limits.max_retries_per_page:
                raise PaginationLimitExceeded("IEC per-page retry limit reached")
            row.page_retry_count = int(row.page_retry_count) + 1
            row.updated_at = now
            row.version = int(row.version or 1) + 1
            db.commit()
            return int(row.page_retry_count)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def release_for_retry(
        self,
        identity: IECCheckpointIdentity,
        *,
        lease_owner: str,
        error_code: str,
        now: datetime | None = None,
    ) -> None:
        now = _utc(now)
        if not isinstance(error_code, str) or not error_code or len(error_code) > 128 or any(
            ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_:-" for ch in error_code
        ):
            raise ValueError("error_code must be a non-empty uppercase reason code")
        db = self.session_factory()
        try:
            row = db.query(self.model).filter(self.model.checkpoint_key == identity.checkpoint_key).with_for_update().first()
            self._require_owned(row, lease_owner, now)
            row.state = "PARTIAL"
            row.lease_owner = None
            row.lease_expires_at = None
            row.last_error_code = error_code
            row.updated_at = now
            row.version = int(row.version or 1) + 1
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _require_owned(self, row: Any, lease_owner: str, now: datetime) -> None:
        if row is None:
            raise CheckpointConflict("IEC checkpoint was not initialized")
        if row.state not in {"IN_PROGRESS", "PARTIAL"}:
            raise CheckpointConflict("IEC checkpoint is not open for page commits")
        if row.lease_owner != lease_owner:
            raise CheckpointLeaseHeld("IEC checkpoint lease owner changed")
        if row.lease_expires_at is None or _utc(row.lease_expires_at) <= now:
            raise CheckpointLeaseHeld("IEC checkpoint lease expired before page commit")

    @staticmethod
    def _assert_within_limits(row: Any, page: IECPageCommit, limits: InstitutionalPaginationLimits, now: datetime) -> None:
        if page.page_number > limits.max_pages or int(row.pages_committed) + 1 > limits.max_pages:
            raise PaginationLimitExceeded("IEC pagination page limit reached")
        if (now - _utc(row.started_at)).total_seconds() > limits.max_duration_seconds:
            raise PaginationLimitExceeded("IEC pagination duration limit reached")
        if int(row.records_committed) + page.records_count > limits.max_records:
            raise PaginationLimitExceeded("IEC pagination record limit reached")
        if int(row.metrics_committed) + page.metrics_count > limits.max_metrics:
            raise PaginationLimitExceeded("IEC pagination metric limit reached")
        if int(row.bytes_committed) + page.bytes_count > limits.max_bytes:
            raise PaginationLimitExceeded("IEC pagination byte limit reached")

    def get(self, identity: IECCheckpointIdentity) -> IECCheckpointSnapshot | None:
        db = self.session_factory()
        try:
            row = db.query(self.model).filter(
                self.model.checkpoint_key == identity.checkpoint_key,
                self.model.workspace_id == identity.workspace_id,
                self.model.institutional_profile_id == identity.institutional_profile_id,
            ).first()
            return self._snapshot(row, self.cursor_protector) if row else None
        finally:
            db.close()
