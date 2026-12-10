from __future__ import annotations

import json

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.db import Base
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotCurrent, UCSClaimSnapshotAvailable


def _make_engine():
    """Create only the two physical relations used by the read projection."""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE ucs_claims (
                    id INTEGER NOT NULL,
                    workspace_id INTEGER NOT NULL,
                    version_number INTEGER NOT NULL,
                    claim_hash VARCHAR(128),
                    PRIMARY KEY (id, workspace_id, version_number)
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE ucs_claim_snapshots (
                    id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL,
                    claim_id BIGINT NOT NULL, version_number INTEGER NOT NULL,
                    composite_snapshot_id VARCHAR(255) NOT NULL,
                    evidence_snapshot_id VARCHAR(255), performance_snapshot_id VARCHAR(255),
                    verification_snapshot_id VARCHAR(255), generated_at DATETIME,
                    trust_projection_json JSON, public_claim_directory_projection_json JSON,
                    data_governance_context_json JSON, bundle_json JSON NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE ucs_claim_snapshot_revisions (
                    snapshot_revision_id VARCHAR(36) PRIMARY KEY,
                    workspace_id INTEGER NOT NULL,
                    claim_id BIGINT NOT NULL,
                    version_number INTEGER NOT NULL,
                    revision_number INTEGER NOT NULL,
                    request_id VARCHAR(36) NOT NULL,
                    operation_id VARCHAR(36) NOT NULL,
                    composite_snapshot_id VARCHAR(255) NOT NULL,
                    source_claim_hash VARCHAR(128) NOT NULL,
                    supersedes_snapshot_revision_id VARCHAR(36),
                    supersedes_composite_snapshot_id VARCHAR(255),
                    evidence_snapshot_id VARCHAR(255),
                    performance_snapshot_id VARCHAR(255),
                    verification_snapshot_id VARCHAR(255),
                    generated_at DATETIME,
                    recorded_at DATETIME NOT NULL,
                    bundle_json JSON NOT NULL,
                    trust_projection_json JSON,
                    public_claim_directory_projection_json JSON,
                    data_governance_context_json JSON
                )
                """
            )
        )
    return engine


def _insert_claim(connection, *, workspace_id, claim_id, version_number, claim_hash):
    connection.execute(
        text(
            """
            INSERT INTO ucs_claims (id, workspace_id, version_number, claim_hash)
            VALUES (:claim_id, :workspace_id, :version_number, :claim_hash)
            """
        ),
        {
            "claim_id": claim_id,
            "workspace_id": workspace_id,
            "version_number": version_number,
            "claim_hash": claim_hash,
        },
    )


def _insert_revision(
    connection,
    *,
    revision_id,
    workspace_id,
    claim_id,
    version_number,
    revision_number,
    source_claim_hash,
):
    connection.execute(
        text(
            """
            INSERT INTO ucs_claim_snapshot_revisions (
                snapshot_revision_id, workspace_id, claim_id, version_number,
                revision_number, request_id, operation_id, composite_snapshot_id,
                source_claim_hash, generated_at, recorded_at, bundle_json
            ) VALUES (
                :revision_id, :workspace_id, :claim_id, :version_number,
                :revision_number, :request_id, :operation_id, :composite_snapshot_id,
                :source_claim_hash, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, :bundle_json
            )
            """
        ),
        {
            "revision_id": revision_id,
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "revision_number": revision_number,
            "request_id": f"request-{revision_id}",
            "operation_id": f"operation-{revision_id}",
            "composite_snapshot_id": f"ucs-v2r:{claim_id}:{version_number}:{revision_id}",
            "source_claim_hash": source_claim_hash,
            "bundle_json": json.dumps({"revision": revision_number}),
        },
    )


def test_current_projection_is_a_read_selectable_without_legacy_fallback():
    statement = str(UCSClaimSnapshotCurrent.__table__.select())
    assert UCSClaimSnapshotCurrent.__table__.name == "ucs_claim_snapshot_current"
    assert "ucs_claim_snapshot_current" not in Base.metadata.tables
    assert "ucs_claim_snapshot_revisions" in statement
    assert "ucs_claims" in statement
    assert "ucs_claim_snapshots" not in statement
    assert "provenance_status" in UCSClaimSnapshotCurrent.__table__.c
    assert "source_relation" in UCSClaimSnapshotCurrent.__table__.c
    assert "is_current" in UCSClaimSnapshotCurrent.__table__.c


def test_current_projection_returns_latest_hash_matching_revision_only():
    engine = _make_engine()
    current_hash = "a" * 64

    with engine.begin() as connection:
        _insert_claim(
            connection,
            workspace_id=7,
            claim_id=101,
            version_number=3,
            claim_hash=current_hash,
        )
        _insert_revision(
            connection,
            revision_id="revision-1",
            workspace_id=7,
            claim_id=101,
            version_number=3,
            revision_number=1,
            source_claim_hash=current_hash,
        )
        _insert_revision(
            connection,
            revision_id="revision-2",
            workspace_id=7,
            claim_id=101,
            version_number=3,
            revision_number=2,
            source_claim_hash=current_hash.upper(),
        )

    with Session(engine) as session:
        rows = session.query(UCSClaimSnapshotCurrent).all()

    assert len(rows) == 1
    assert rows[0].snapshot_revision_id == "revision-2"
    assert rows[0].revision_number == 2
    assert rows[0].source_relation == "REVISION"
    assert rows[0].provenance_status == "CURRENT_HASH_MATCH"
    assert rows[0].is_current is True


def test_stale_latest_revision_does_not_fall_back_to_older_matching_revision():
    engine = _make_engine()
    current_hash = "a" * 64

    with engine.begin() as connection:
        _insert_claim(
            connection,
            workspace_id=7,
            claim_id=101,
            version_number=3,
            claim_hash=current_hash,
        )
        _insert_revision(
            connection,
            revision_id="revision-1",
            workspace_id=7,
            claim_id=101,
            version_number=3,
            revision_number=1,
            source_claim_hash=current_hash,
        )
        _insert_revision(
            connection,
            revision_id="revision-2",
            workspace_id=7,
            claim_id=101,
            version_number=3,
            revision_number=2,
            source_claim_hash="b" * 64,
        )

    with Session(engine) as session:
        rows = session.query(UCSClaimSnapshotCurrent).all()

    assert rows == []


def test_legacy_snapshot_is_not_promoted_to_current_without_hash_provenance():
    engine = _make_engine()

    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO ucs_claim_snapshots
                    (id, workspace_id, claim_id, version_number, composite_snapshot_id, bundle_json)
                VALUES (1, 7, 101, 3, 'legacy-composite-id', '{}')
                """
            )
        )
        _insert_claim(
            connection,
            workspace_id=7,
            claim_id=101,
            version_number=3,
            claim_hash="a" * 64,
        )

    with Session(engine) as session:
        rows = session.query(UCSClaimSnapshotCurrent).all()

    assert rows == []


def test_current_projection_is_workspace_and_version_scoped():
    engine = _make_engine()
    current_hash = "a" * 64

    with engine.begin() as connection:
        _insert_claim(
            connection,
            workspace_id=7,
            claim_id=101,
            version_number=3,
            claim_hash=current_hash,
        )
        _insert_claim(
            connection,
            workspace_id=8,
            claim_id=101,
            version_number=3,
            claim_hash="b" * 64,
        )
        _insert_revision(
            connection,
            revision_id="workspace-7-revision",
            workspace_id=7,
            claim_id=101,
            version_number=3,
            revision_number=1,
            source_claim_hash=current_hash,
        )
        _insert_revision(
            connection,
            revision_id="workspace-8-revision",
            workspace_id=8,
            claim_id=101,
            version_number=3,
            revision_number=1,
            source_claim_hash=current_hash,
        )

    with Session(engine) as session:
        rows = session.query(UCSClaimSnapshotCurrent).all()

    assert [row.snapshot_revision_id for row in rows] == ["workspace-7-revision"]


def test_available_projection_labels_legacy_baseline_unverified():
    engine = _make_engine()
    with engine.begin() as connection:
        _insert_claim(connection, workspace_id=7, claim_id=101, version_number=3, claim_hash="a" * 64)
        connection.execute(text("""
            INSERT INTO ucs_claim_snapshots
                (id, workspace_id, claim_id, version_number, composite_snapshot_id, bundle_json)
            VALUES (1, 7, 101, 3, 'legacy-composite-id', '{}')
        """))
    with Session(engine) as session:
        rows = session.query(UCSClaimSnapshotAvailable).all()
    assert len(rows) == 1
    assert rows[0].source_relation == "LEGACY"
    assert rows[0].provenance_status == "LEGACY_HASH_UNVERIFIED"
    assert rows[0].is_current is False
    assert rows[0].snapshot_revision_id is None
    assert rows[0].source_claim_hash is None
    engine.dispose()


def test_available_projection_prefers_current_revision_over_legacy_baseline():
    engine = _make_engine()
    current_hash = "a" * 64
    with engine.begin() as connection:
        _insert_claim(connection, workspace_id=7, claim_id=101, version_number=3, claim_hash=current_hash)
        connection.execute(text("""
            INSERT INTO ucs_claim_snapshots
                (id, workspace_id, claim_id, version_number, composite_snapshot_id, bundle_json)
            VALUES (1, 7, 101, 3, 'legacy-composite-id', '{}')
        """))
        _insert_revision(connection, revision_id="revision-current", workspace_id=7, claim_id=101,
                         version_number=3, revision_number=1, source_claim_hash=current_hash)
    with Session(engine) as session:
        rows = session.query(UCSClaimSnapshotAvailable).all()
    assert len(rows) == 1
    assert rows[0].source_relation == "REVISION"
    assert rows[0].snapshot_revision_id == "revision-current"
    assert rows[0].provenance_status == "CURRENT_HASH_MATCH"
    assert rows[0].is_current is True
    engine.dispose()


def test_available_projection_stale_latest_revision_suppresses_legacy_baseline():
    engine = _make_engine()
    current_hash = "a" * 64
    with engine.begin() as connection:
        _insert_claim(connection, workspace_id=7, claim_id=101, version_number=3, claim_hash=current_hash)
        connection.execute(text("""
            INSERT INTO ucs_claim_snapshots
                (id, workspace_id, claim_id, version_number, composite_snapshot_id, bundle_json)
            VALUES (1, 7, 101, 3, 'legacy-composite-id', '{}')
        """))
        _insert_revision(connection, revision_id="revision-current", workspace_id=7, claim_id=101,
                         version_number=3, revision_number=1, source_claim_hash=current_hash)
        _insert_revision(connection, revision_id="revision-stale", workspace_id=7, claim_id=101,
                         version_number=3, revision_number=2, source_claim_hash="b" * 64)
    with Session(engine) as session:
        rows = session.query(UCSClaimSnapshotAvailable).all()
    assert rows == []
    engine.dispose()
