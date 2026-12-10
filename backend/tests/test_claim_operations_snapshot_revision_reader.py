from __future__ import annotations

import json

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.claim_operations_v2.claim_service import (
    SQLAlchemyUCSApplicationPersistence,
    _canonical_to_json,
)


def _make_session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE ucs_claims (
                id INTEGER NOT NULL, workspace_id INTEGER NOT NULL,
                version_number INTEGER NOT NULL, claim_hash VARCHAR(128),
                PRIMARY KEY (id, workspace_id, version_number)
            )
        """))
        connection.execute(text("""
            CREATE TABLE ucs_claim_snapshot_revisions (
                snapshot_revision_id VARCHAR(36) PRIMARY KEY,
                workspace_id INTEGER NOT NULL, claim_id BIGINT NOT NULL,
                version_number INTEGER NOT NULL, revision_number INTEGER NOT NULL,
                request_id VARCHAR(36) NOT NULL, operation_id VARCHAR(36) NOT NULL,
                composite_snapshot_id VARCHAR(255) NOT NULL,
                source_claim_hash VARCHAR(128) NOT NULL,
                supersedes_snapshot_revision_id VARCHAR(36),
                supersedes_composite_snapshot_id VARCHAR(255),
                evidence_snapshot_id VARCHAR(255), performance_snapshot_id VARCHAR(255),
                verification_snapshot_id VARCHAR(255), generated_at DATETIME,
                recorded_at DATETIME NOT NULL, bundle_json JSON NOT NULL,
                trust_projection_json JSON, public_claim_directory_projection_json JSON,
                data_governance_context_json JSON
            )
        """))
        connection.execute(text("""
            CREATE TABLE ucs_claim_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workspace_id INTEGER NOT NULL, claim_id BIGINT NOT NULL,
                version_number INTEGER NOT NULL, composite_snapshot_id VARCHAR(255) NOT NULL,
                evidence_snapshot_id VARCHAR(255), performance_snapshot_id VARCHAR(255),
                verification_snapshot_id VARCHAR(255), generated_at DATETIME,
                bundle_json JSON NOT NULL, trust_projection_json JSON,
                public_claim_directory_projection_json JSON, data_governance_context_json JSON
            )
        """))
    return Session(engine)


def _insert_claim(session: Session, workspace_id: int, claim_id: int, version: int, claim_hash: str) -> None:
    session.execute(text(
        "INSERT INTO ucs_claims (id, workspace_id, version_number, claim_hash) "
        "VALUES (:claim_id, :workspace_id, :version, :claim_hash)"
    ), {"claim_id": claim_id, "workspace_id": workspace_id, "version": version, "claim_hash": claim_hash})
    session.flush()


def _insert_legacy(session: Session, workspace_id: int, claim_id: int, version: int, snapshot_id: str) -> None:
    session.execute(text("""
        INSERT INTO ucs_claim_snapshots (
            workspace_id, claim_id, version_number, composite_snapshot_id, bundle_json
        ) VALUES (:workspace_id, :claim_id, :version, :snapshot_id, :bundle_json)
    """), {
        "workspace_id": workspace_id, "claim_id": claim_id, "version": version,
        "snapshot_id": snapshot_id, "bundle_json": json.dumps({"composite_snapshot_id": snapshot_id}),
    })
    session.flush()


def _insert_revision(session: Session, workspace_id: int, claim_id: int, version: int,
                     revision_number: int, source_claim_hash: str, snapshot_id: str) -> None:
    revision_id = f"revision-{workspace_id}-{claim_id}-{version}-{revision_number}"
    session.execute(text("""
        INSERT INTO ucs_claim_snapshot_revisions (
            snapshot_revision_id, workspace_id, claim_id, version_number,
            revision_number, request_id, operation_id, composite_snapshot_id,
            source_claim_hash, generated_at, recorded_at, bundle_json
        ) VALUES (
            :revision_id, :workspace_id, :claim_id, :version,
            :revision_number, :request_id, :operation_id, :snapshot_id,
            :source_claim_hash, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, :bundle_json
        )
    """), {
        "revision_id": revision_id, "workspace_id": workspace_id, "claim_id": claim_id,
        "version": version, "revision_number": revision_number,
        "request_id": f"request-{revision_id}", "operation_id": f"operation-{revision_id}",
        "snapshot_id": snapshot_id, "source_claim_hash": source_claim_hash,
        "bundle_json": json.dumps({"composite_snapshot_id": snapshot_id}),
    })
    session.flush()


def _read(session: Session, workspace_id: int, claim_id: int, version: int):
    return SQLAlchemyUCSApplicationPersistence(session).get_snapshot_bundle(
        workspace_id=workspace_id, claim_id=claim_id, version_number=version,
    )


def test_legacy_compatibility_is_used_only_when_no_revision_exists():
    session = _make_session()
    try:
        _insert_claim(session, 7, 101, 3, "a" * 64)
        _insert_legacy(session, 7, 101, 3, "legacy-101-v3")
        bundle = _read(session, 7, 101, 3)
        assert bundle is not None
        assert bundle.composite_snapshot_id == "legacy-101-v3"
        assert bundle.source_relation == "LEGACY"
        assert bundle.provenance_status == "LEGACY_HASH_UNVERIFIED"
        assert bundle.is_current is False
        assert bundle.snapshot_revision_id is None
    finally:
        session.close()


def test_current_latest_revision_is_preferred_over_legacy_row():
    session = _make_session()
    try:
        current_hash = "a" * 64
        _insert_claim(session, 7, 101, 3, current_hash)
        _insert_legacy(session, 7, 101, 3, "legacy-101-v3")
        _insert_revision(session, 7, 101, 3, 1, current_hash, "revision-101-v3-r1")
        _insert_revision(session, 7, 101, 3, 2, current_hash.upper(), "revision-101-v3-r2")
        bundle = _read(session, 7, 101, 3)
        assert bundle is not None
        assert bundle.composite_snapshot_id == "revision-101-v3-r2"
        assert bundle.source_relation == "REVISION"
        assert bundle.provenance_status == "CURRENT_HASH_MATCH"
        assert bundle.is_current is True
        assert bundle.snapshot_revision_id == "revision-7-101-3-2"
        canonical_payload = _canonical_to_json(bundle)
        assert not {
            "snapshot_revision_id",
            "source_relation",
            "provenance_status",
            "is_current",
            "source_claim_hash",
            "current_claim_hash",
        }.intersection(canonical_payload)
    finally:
        session.close()


def test_stale_latest_revision_blocks_older_matching_revision_and_legacy_fallback():
    session = _make_session()
    try:
        current_hash = "a" * 64
        _insert_claim(session, 7, 101, 3, current_hash)
        _insert_legacy(session, 7, 101, 3, "legacy-101-v3")
        _insert_revision(session, 7, 101, 3, 1, current_hash, "revision-101-v3-r1")
        _insert_revision(session, 7, 101, 3, 2, "b" * 64, "revision-101-v3-r2-stale")
        bundle = _read(session, 7, 101, 3)
        assert bundle is None
    finally:
        session.close()


def test_revision_lookup_is_scoped_to_exact_workspace_claim_and_version():
    session = _make_session()
    try:
        _insert_claim(session, 7, 101, 3, "a" * 64)
        _insert_claim(session, 8, 101, 3, "b" * 64)
        _insert_revision(session, 7, 101, 3, 1, "a" * 64, "workspace-7-revision")
        _insert_legacy(session, 8, 101, 3, "workspace-8-legacy")
        bundle_7 = _read(session, 7, 101, 3)
        bundle_8 = _read(session, 8, 101, 3)
        assert bundle_7 is not None and bundle_7.composite_snapshot_id == "workspace-7-revision"
        assert bundle_8 is not None and bundle_8.composite_snapshot_id == "workspace-8-legacy"
    finally:
        session.close()
