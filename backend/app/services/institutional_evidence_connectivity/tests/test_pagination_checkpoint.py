from __future__ import annotations

import hashlib
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

# The handoff ZIP omits backend/app/core/db.py. In this isolated test only, provide
# the same declarative Base import surface so the actual IEC ORM module can load.
try:
    from app.core.db import Base as ApplicationBase  # type: ignore
except ModuleNotFoundError:
    core_package = sys.modules.get("app.core") or types.ModuleType("app.core")
    core_package.__path__ = []
    db_module = types.ModuleType("app.core.db")
    db_module.Base = declarative_base()
    db_module.SessionLocal = None
    sys.modules.setdefault("app.core", core_package)
    sys.modules["app.core.db"] = db_module
    ApplicationBase = db_module.Base

# Use the canonical application import. Loading the same ORM file under a
# second synthetic module name re-executes its declarative classes against the
# shared Base and raises SQLAlchemy's duplicate-table InvalidRequestError when
# another test has already imported the application model.
from app.models.institutional_evidence_connectivity import (
    IECInstitutionalAcquisitionCheckpointModel as CheckpointModel,
)

from institutional_evidence_connectivity.pagination_checkpoint import (  # noqa: E402
    CheckpointConflict,
    CheckpointLeaseHeld,
    CheckpointSnapshotMismatch,
    CursorCycleDetected,
    CursorProtectionError,
    derive_iec_dataset_key,
    FernetCursorProtector,
    IECCheckpointIdentity,
    IECPageCommit,
    InstitutionalPaginationLimits,
    PaginationLimitExceeded,
    SQLAlchemyIECCheckpointRepository,
)

BASE_TIME = datetime(2026, 10, 16, 12, 0, tzinfo=timezone.utc)


def identity(*, request_id="request-1", workspace_id=7):
    return IECCheckpointIdentity(
        workspace_id=workspace_id,
        institutional_profile_id="institution:test",
        source_node_id="source-node:risk",
        psc_id="psc:risk",
        connection_id="connection:risk-core",
        authorization_grant_ref="grant:read-only",
        request_id=request_id,
        requirement_id="requirement:risk",
        dataset_key=hashlib.sha256(b"portfolio-window-2026-10-16").hexdigest(),
    )


@pytest.fixture

def env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # This repository test exercises only the checkpoint table. Creating the full
    # application metadata also pulls in unrelated ledger tables whose optional
    # usage-reservation model is not part of this isolated fixture.
    CheckpointModel.__table__.create(bind=engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    protector = FernetCursorProtector(Fernet.generate_key())
    repository = SQLAlchemyIECCheckpointRepository(
        session_factory=sessions,
        model=CheckpointModel,
        cursor_protector=protector,
    )
    try:
        yield repository, sessions, protector, engine
    finally:
        engine.dispose()




def test_dataset_key_is_canonical_and_secret_free():
    first = derive_iec_dataset_key({"source": "risk-core", "fields": ["var", "exposure"], "window": {"start": "2026-10-01", "end": "2026-10-16"}})
    reordered = derive_iec_dataset_key({"window": {"end": "2026-10-16", "start": "2026-10-01"}, "fields": ["var", "exposure"], "source": "risk-core"})
    changed_window = derive_iec_dataset_key({"source": "risk-core", "fields": ["var", "exposure"], "window": {"start": "2026-09-01", "end": "2026-10-16"}})
    assert first == reordered
    assert first != changed_window
    assert len(first) == 64
    with pytest.raises(Exception, match="credential material"):
        derive_iec_dataset_key({"source": "risk-core", "access_token": "must-not-enter-checkpoint-identity"})

def test_checkpoint_key_binds_workspace_source_grant_request_and_window():
    first = identity()
    assert first.checkpoint_key == identity().checkpoint_key
    assert first.checkpoint_key != identity(workspace_id=8).checkpoint_key
    assert first.checkpoint_key != identity(request_id="request-2").checkpoint_key


def test_cursor_is_encrypted_at_rest_and_resumes_after_committed_page(env):
    repository, sessions, protector, _engine = env
    item = identity()
    limits = InstitutionalPaginationLimits()
    snapshot = repository.start_or_resume(item, lease_owner="worker-1", limits=limits, now=BASE_TIME)
    assert snapshot.current_cursor is None

    snapshot = repository.commit_page(
        item,
        IECPageCommit(
            page_number=1,
            consumed_cursor=None,
            next_cursor="opaque-page-token-2",
            records_count=2,
            metrics_count=1,
            bytes_count=1200,
            pagination_complete=False,
            source_snapshot_id="risk-snapshot-17",
            registered_evidence_refs=("registry:evidence:page-1",),
            registered_source_metric_refs=("registry:metric:page-1",),
        ),
        lease_owner="worker-1",
        limits=limits,
        now=BASE_TIME + timedelta(seconds=2),
    )
    assert snapshot.state == "IN_PROGRESS"
    assert snapshot.current_cursor == "opaque-page-token-2"
    db = sessions()
    try:
        row = db.query(CheckpointModel).filter_by(checkpoint_key=item.checkpoint_key).one()
        assert row.cursor_ciphertext != "opaque-page-token-2"
        assert "opaque-page-token-2" not in row.cursor_ciphertext
        assert row.cursor_fingerprint == hashlib.sha256(b"opaque-page-token-2").hexdigest()
        assert protector.decrypt(row.cursor_ciphertext) == "opaque-page-token-2"
    finally:
        db.close()

    resumed = repository.start_or_resume(
        item, lease_owner="worker-2", limits=limits, now=BASE_TIME + timedelta(seconds=123)
    )
    assert resumed.current_cursor == "opaque-page-token-2"
    assert resumed.page_number_next == 2
    assert resumed.pages_committed == 1
    assert resumed.registered_evidence_refs == ("registry:evidence:page-1",)
    assert resumed.registered_source_metric_refs == ("registry:metric:page-1",)


def test_expired_checkpoint_restarts_from_page_one_without_stale_error(env):
    repository, sessions, _protector, _engine = env
    item = identity()
    repository.start_or_resume(item, lease_owner="worker-1", now=BASE_TIME)
    repository.commit_page(
        item,
        IECPageCommit(
            1, None, "cursor-after-expiry", 2, 1, 240, False, "snapshot-expiring",
            registered_evidence_refs=("registry:evidence:expired",),
            registered_source_metric_refs=("registry:metric:expired",),
        ),
        lease_owner="worker-1",
        now=BASE_TIME + timedelta(seconds=1),
    )
    db = sessions()
    try:
        row = db.query(CheckpointModel).filter_by(checkpoint_key=item.checkpoint_key).one()
        row.expires_at = BASE_TIME + timedelta(seconds=2)
        row.last_error_code = "OLD_ERROR"
        db.commit()
    finally:
        db.close()

    restarted = repository.start_or_resume(item, lease_owner="worker-2", now=BASE_TIME + timedelta(seconds=3))
    assert restarted.state == "IN_PROGRESS"
    assert restarted.current_cursor is None
    assert restarted.pages_committed == 0
    assert restarted.records_committed == 0
    assert restarted.metrics_committed == 0
    assert restarted.source_snapshot_id is None
    assert restarted.last_error_code is None
    assert restarted.registered_evidence_refs == ()
    assert restarted.registered_source_metric_refs == ()


def test_active_checkpoint_lease_excludes_another_worker(env):
    repository, _sessions, _protector, _engine = env
    item = identity()
    repository.start_or_resume(item, lease_owner="worker-1", now=BASE_TIME)
    with pytest.raises(CheckpointLeaseHeld):
        repository.start_or_resume(item, lease_owner="worker-2", now=BASE_TIME + timedelta(seconds=2))


def test_cursor_cycle_fails_closed_without_advancing_checkpoint(env):
    repository, _sessions, _protector, _engine = env
    item = identity()
    limits = InstitutionalPaginationLimits()
    repository.start_or_resume(item, lease_owner="worker-1", limits=limits, now=BASE_TIME)
    first = repository.commit_page(
        item,
        IECPageCommit(1, None, "cursor-A", 1, 0, 100, False, "snapshot-A"),
        lease_owner="worker-1", limits=limits, now=BASE_TIME + timedelta(seconds=1),
    )
    assert first.pages_committed == 1
    with pytest.raises(CursorCycleDetected):
        repository.commit_page(
            item,
            IECPageCommit(2, "cursor-A", "cursor-A", 1, 0, 100, False, "snapshot-A"),
            lease_owner="worker-1", limits=limits, now=BASE_TIME + timedelta(seconds=2),
        )
    failed = repository.get(item)
    assert failed is not None
    assert failed.state == "FAILED"
    assert failed.pages_committed == 1
    assert failed.current_cursor is None
    assert failed.last_error_code == "CURSOR_CYCLE_DETECTED"


def test_completed_requires_source_terminal_page(env):
    repository, _sessions, _protector, _engine = env
    item = identity()
    repository.start_or_resume(item, lease_owner="worker-1", now=BASE_TIME)
    partial = repository.commit_page(
        item,
        IECPageCommit(1, None, None, 1, 1, 300, False, "snapshot-A"),
        lease_owner="worker-1", now=BASE_TIME + timedelta(seconds=1),
    )
    assert partial.state == "PARTIAL"
    assert partial.pages_committed == 1
    assert partial.current_cursor is None
    restarted = repository.start_or_resume(item, lease_owner="worker-2", now=BASE_TIME + timedelta(seconds=2))
    assert restarted.state == "IN_PROGRESS"
    assert restarted.pages_committed == 0
    assert restarted.current_cursor is None


def test_final_page_completes_and_accumulates_counts(env):
    repository, _sessions, _protector, _engine = env
    item = identity()
    limits = InstitutionalPaginationLimits()
    repository.start_or_resume(item, lease_owner="worker-1", limits=limits, now=BASE_TIME)
    repository.commit_page(
        item,
        IECPageCommit(1, None, "cursor-B", 1, 1, 120, False, "snapshot-2"),
        lease_owner="worker-1", limits=limits, now=BASE_TIME + timedelta(seconds=1),
    )
    completed = repository.commit_page(
        item,
        IECPageCommit(2, "cursor-B", None, 2, 1, 180, True, "snapshot-2"),
        lease_owner="worker-1", limits=limits, now=BASE_TIME + timedelta(seconds=2),
    )
    assert completed.state == "COMPLETED"
    assert completed.pages_committed == 2
    assert completed.records_committed == 3
    assert completed.metrics_committed == 2
    assert completed.bytes_committed == 300
    assert completed.current_cursor is None
    assert completed.lease_expires_at is None
    assert repository.start_or_resume(item, lease_owner="worker-2", now=BASE_TIME + timedelta(seconds=3)).state == "COMPLETED"


def test_source_snapshot_cannot_change_mid_run(env):
    repository, _sessions, _protector, _engine = env
    item = identity()
    repository.start_or_resume(item, lease_owner="worker-1", now=BASE_TIME)
    repository.commit_page(
        item,
        IECPageCommit(1, None, "cursor-X", 1, 0, 100, False, "snapshot-A"),
        lease_owner="worker-1", now=BASE_TIME + timedelta(seconds=1),
    )
    with pytest.raises(CheckpointSnapshotMismatch):
        repository.commit_page(
            item,
            IECPageCommit(2, "cursor-X", None, 1, 0, 100, True, "snapshot-B"),
            lease_owner="worker-1", now=BASE_TIME + timedelta(seconds=2),
        )


def test_page_record_and_duration_limits_are_enforced_before_registration(env):
    repository, _sessions, _protector, _engine = env
    item = identity()
    limits = InstitutionalPaginationLimits(max_pages=1, max_records=2, max_metrics=2, max_bytes=500, max_duration_seconds=30)
    repository.start_or_resume(item, lease_owner="worker-1", limits=limits, now=BASE_TIME)
    with pytest.raises(PaginationLimitExceeded, match="record limit"):
        repository.assert_page_allowed(
            item, lease_owner="worker-1", page_number=1, records_count=3,
            limits=limits, now=BASE_TIME + timedelta(seconds=1),
        )
    with pytest.raises(PaginationLimitExceeded, match="duration limit"):
        repository.assert_page_allowed(
            item, lease_owner="worker-1", page_number=1, records_count=1,
            limits=limits, now=BASE_TIME + timedelta(seconds=31),
        )


def test_retry_count_is_bounded_per_page_and_survives_retry_release(env):
    repository, _sessions, _protector, _engine = env
    item = identity()
    limits = InstitutionalPaginationLimits(max_retries_per_page=1)
    repository.start_or_resume(item, lease_owner="worker-1", limits=limits, now=BASE_TIME)
    assert repository.increment_page_retry(item, lease_owner="worker-1", limits=limits, now=BASE_TIME + timedelta(seconds=1)) == 1
    repository.release_for_retry(item, lease_owner="worker-1", error_code="SOURCE_TIMEOUT", now=BASE_TIME + timedelta(seconds=2))
    resumed = repository.start_or_resume(item, lease_owner="worker-2", limits=limits, now=BASE_TIME + timedelta(seconds=3))
    assert resumed.pages_committed == 0
    with pytest.raises(PaginationLimitExceeded, match="retry limit"):
        repository.increment_page_retry(item, lease_owner="worker-2", limits=limits, now=BASE_TIME + timedelta(seconds=4))


def test_invalid_ciphertext_fails_closed_without_cursor_disclosure(env):
    repository, sessions, _protector, _engine = env
    item = identity()
    repository.start_or_resume(item, lease_owner="worker-1", now=BASE_TIME)
    db = sessions()
    try:
        row = db.query(CheckpointModel).filter_by(checkpoint_key=item.checkpoint_key).one()
        row.cursor_ciphertext = "invalid-ciphertext"
        row.cursor_fingerprint = hashlib.sha256(b"private-cursor").hexdigest()
        db.commit()
    finally:
        db.close()
    with pytest.raises(CursorProtectionError, match="cannot be decrypted"):
        repository.get(item)


def test_checkpoint_start_and_page_commit_avoid_post_commit_refresh_selects(env):
    _repository, _sessions, protector, engine = env
    expiring_sessions = sessionmaker(bind=engine, expire_on_commit=True)
    repository = SQLAlchemyIECCheckpointRepository(
        session_factory=expiring_sessions,
        model=CheckpointModel,
        cursor_protector=protector,
    )
    selects = []

    def capture_selects(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(engine, "before_cursor_execute", capture_selects)
    item = identity(request_id="expire-on-commit-roundtrip-test")
    try:
        started = repository.start_or_resume(
            item, lease_owner="worker-1", now=BASE_TIME,
        )
        assert started.state == "IN_PROGRESS"
        # One SELECT loads the row (zero for the insert would be acceptable too);
        # no additional SELECT is allowed just to refresh after commit.
        assert len(selects) == 1

        selects.clear()
        committed = repository.commit_page(
            item,
            IECPageCommit(
                page_number=1,
                consumed_cursor=None,
                next_cursor="cursor-after-page-1",
                records_count=3,
                metrics_count=2,
                bytes_count=700,
                pagination_complete=False,
                source_snapshot_id="snapshot-roundtrip-test",
                registered_evidence_refs=("registry:evidence:roundtrip-1",),
                registered_source_metric_refs=("registry:metric:roundtrip-1",),
            ),
            lease_owner="worker-1",
            now=BASE_TIME + timedelta(seconds=1),
        )
        assert committed.state == "IN_PROGRESS"
        assert committed.pages_committed == 1
        assert committed.records_committed == 3
        assert committed.metrics_committed == 2
        assert committed.current_cursor == "cursor-after-page-1"
        assert len(selects) == 1
    finally:
        event.remove(engine, "before_cursor_execute", capture_selects)


def test_cursor_protector_reads_secret_from_central_application_settings(monkeypatch):
    """The normal API path must use typed Settings, not terminal-local wiring."""
    from pydantic import SecretStr
    import app.core.config as app_config

    key = Fernet.generate_key().decode("ascii")
    monkeypatch.delenv(FernetCursorProtector.ENV_NAME, raising=False)
    monkeypatch.setattr(
        app_config.settings,
        FernetCursorProtector.ENV_NAME,
        SecretStr(key),
    )

    protector = FernetCursorProtector.from_environment()
    ciphertext = protector.encrypt("central-settings-cursor")
    assert protector.decrypt(ciphertext) == "central-settings-cursor"


def test_cursor_protector_explicit_environment_mapping_does_not_fall_back_to_settings(monkeypatch):
    """Explicit mappings remain isolated and cannot silently inherit a global key."""
    from pydantic import SecretStr
    import app.core.config as app_config

    monkeypatch.setattr(
        app_config.settings,
        FernetCursorProtector.ENV_NAME,
        SecretStr(Fernet.generate_key().decode("ascii")),
    )

    with pytest.raises(CursorProtectionError, match="not configured"):
        FernetCursorProtector.from_environment(environ={})


def test_cursor_protector_rejects_invalid_central_application_secret(monkeypatch):
    from pydantic import SecretStr
    import app.core.config as app_config

    monkeypatch.setattr(
        app_config.settings,
        FernetCursorProtector.ENV_NAME,
        SecretStr("not-a-fernet-key"),
    )

    with pytest.raises(CursorProtectionError, match="invalid"):
        FernetCursorProtector.from_environment()
