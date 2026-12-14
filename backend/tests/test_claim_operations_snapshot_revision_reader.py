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



def _read_ti_overview(session: Session, workspace_id: int, claim_id: int, version: int):
    return SQLAlchemyUCSApplicationPersistence(session).get_trust_intelligence_overview_projection(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version,
    )


def test_ti_overview_reader_returns_latest_hash_current_revision_without_availability_union():
    session = _make_session()
    try:
        current_hash = "a" * 64
        _insert_claim(session, 7, 101, 3, current_hash)
        _insert_legacy(session, 7, 101, 3, "legacy-101-v3")
        _insert_revision(session, 7, 101, 3, 1, current_hash, "revision-101-v3-r1")
        _insert_revision(session, 7, 101, 3, 2, current_hash.upper(), "revision-101-v3-r2")

        result = _read_ti_overview(session, 7, 101, 3)

        assert result is not None
        assert result["composite_snapshot_id"] == "revision-101-v3-r2"
        assert result["trust_intelligence"]["canonical_state"] == {}
    finally:
        session.close()


def test_ti_overview_reader_blocks_stale_latest_revision_and_legacy_fallback():
    session = _make_session()
    try:
        current_hash = "a" * 64
        _insert_claim(session, 7, 101, 3, current_hash)
        _insert_legacy(session, 7, 101, 3, "legacy-101-v3")
        _insert_revision(session, 7, 101, 3, 1, current_hash, "revision-101-v3-r1")
        _insert_revision(session, 7, 101, 3, 2, "b" * 64, "revision-101-v3-r2-stale")

        result = _read_ti_overview(session, 7, 101, 3)

        assert result is None
    finally:
        session.close()


def test_ti_overview_reader_uses_legacy_only_when_exact_identity_has_no_revision():
    session = _make_session()
    try:
        _insert_claim(session, 7, 101, 3, "a" * 64)
        _insert_legacy(session, 7, 101, 3, "legacy-101-v3")

        result = _read_ti_overview(session, 7, 101, 3)

        assert result is not None
        assert result["composite_snapshot_id"] == "legacy-101-v3"
    finally:
        session.close()


def test_ti_overview_reader_never_crosses_workspace_scope():
    session = _make_session()
    try:
        _insert_claim(session, 7, 101, 3, "a" * 64)
        _insert_claim(session, 8, 101, 3, "b" * 64)
        _insert_revision(session, 7, 101, 3, 1, "a" * 64, "workspace-7-revision")
        _insert_legacy(session, 8, 101, 3, "workspace-8-legacy")

        result_7 = _read_ti_overview(session, 7, 101, 3)
        result_8 = _read_ti_overview(session, 8, 101, 3)

        assert result_7 is not None
        assert result_7["composite_snapshot_id"] == "workspace-7-revision"
        assert result_8 is not None
        assert result_8["composite_snapshot_id"] == "workspace-8-legacy"
    finally:
        session.close()



_PILLAR_FIXTURE_NAMES = (
    "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK",
    "GOVERNANCE", "DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY",
    "COMPLIANCE", "REPUTATION",
)


def _compact_ti01_fixture_rows():
    return [
        {
            "pillar": pillar,
            "lifecycle": "LOCKED" if index == 0 else "DRAFT",
            "snapshot_state": "CURRENT",
            "verification_state": "VERIFIED" if index == 0 else "NOT_ESTABLISHED",
            "verification_band": "HIGH" if index == 0 else "LIMITED",
            "dependency_health": "CURRENT_ESTABLISHED" if index == 0 else "CURRENT_LIMITED",
            "pillar_posture": "SUPPORTED" if index == 0 else "LIMITED",
            "freshness_state": "CURRENT",
            "dependency_state": "CURRENT_ESTABLISHED" if index == 0 else "CURRENT_LIMITED",
            "coverage_state": "COVERED",
            "analytics_materialized": True,
            "intelligence": {"signals": [{"private": "must not be hydrated"}]},
        }
        for index, pillar in enumerate(_PILLAR_FIXTURE_NAMES)
    ]


def test_ti_overview_reader_rebuilds_all_eleven_pillars_from_compact_ti01_rows(monkeypatch) -> None:
    from datetime import datetime, timezone

    from app.services.claim_operations_v2.claim_service import (
        SQLAlchemyUCSApplicationPersistence,
    )

    source_subdomains = {"TI-01": {"pillars": _compact_ti01_fixture_rows()}}

    class QueryRecorder:
        def __init__(self, columns):
            self.columns = columns

        def select_from(self, *args, **kwargs): return self
        def join(self, *args, **kwargs): return self
        def filter(self, *args, **kwargs): return self
        def order_by(self, *args, **kwargs): return self

        def first(self):
            row = [None] * len(self.columns)
            for index, column in enumerate(self.columns):
                name = getattr(column, "name", None)
                if name == "composite_snapshot_id": row[index] = "snapshot-current"
                elif name == "generated_at": row[index] = datetime(2026, 12, 12, tzinfo=timezone.utc)
                elif name == "projection_version": row[index] = 13
                elif name == "source_claim_hash": row[index] = "a" * 64
                elif name == "claim_hash": row[index] = "a" * 64
            # The first selected subdomain candidate is the canonical projection.
            row[4] = source_subdomains
            return tuple(row)

    class SessionRecorder:
        def query(self, *columns):
            self.last_columns = columns
            return QueryRecorder(columns)

    session = SessionRecorder()
    monkeypatch.setattr(
        "app.services.dashboard_v2.diagnostics.emit_database_identity",
        lambda *args, **kwargs: None,
    )

    result = SQLAlchemyUCSApplicationPersistence(session).get_trust_intelligence_overview_projection(
        workspace_id=7,
        claim_id=101,
        version_number=3,
    )

    assert result is not None
    profiles = result["trust_intelligence"]["pillar_intelligence"]
    assert tuple(profiles) == _PILLAR_FIXTURE_NAMES
    assert len(profiles) == 11
    assert profiles["IDENTITY"]["state"] == {
        "posture": "SUPPORTED",
        "snapshot_state": "CURRENT",
        "lifecycle": "LOCKED",
        "dependency_health": "CURRENT_ESTABLISHED",
        "coverage_state": "COVERED",
    }
    assert profiles["IDENTITY"]["verification"] == {"state": "VERIFIED", "band": "HIGH"}
    assert "analytics" not in profiles["IDENTITY"]
    assert "intelligence" not in profiles["IDENTITY"]
    selected_names = {getattr(column, "name", None) for column in session.last_columns}
    assert not any(name and "pillar_intelligence" in name for name in selected_names)


def test_ti_overview_reader_uses_existing_compact_rows_without_full_analytical_payload(monkeypatch) -> None:
    from datetime import datetime, timezone

    from app.services.claim_operations_v2.claim_service import (
        SQLAlchemyUCSApplicationPersistence,
    )

    rows = _compact_ti01_fixture_rows()
    rows[0]["canonical_ti"] = {
        "state": {"posture": "ESTABLISHED"},
        "verification": {"state": "VERIFIED", "band": "HIGH"},
        "analytics": {"signals": [{"private": "must not leak"}]},
    }
    rows[0].pop("pillar_posture")
    rows[0].pop("verification_state")
    rows[0].pop("verification_band")
    source_subdomains = {"TI-01": {"pillars": rows}}

    class QueryRecorder:
        def __init__(self, columns): self.columns = columns
        def select_from(self, *args, **kwargs): return self
        def join(self, *args, **kwargs): return self
        def filter(self, *args, **kwargs): return self
        def order_by(self, *args, **kwargs): return self
        def first(self):
            row = [None] * len(self.columns)
            for index, column in enumerate(self.columns):
                name = getattr(column, "name", None)
                if name == "composite_snapshot_id": row[index] = "snapshot-current"
                elif name == "generated_at": row[index] = datetime(2026, 12, 12, tzinfo=timezone.utc)
                elif name == "projection_version": row[index] = 13
                elif name == "source_claim_hash": row[index] = "a" * 64
                elif name == "claim_hash": row[index] = "a" * 64
            row[4] = source_subdomains
            return tuple(row)

    class SessionRecorder:
        def query(self, *columns): return QueryRecorder(columns)

    monkeypatch.setattr(
        "app.services.dashboard_v2.diagnostics.emit_database_identity",
        lambda *args, **kwargs: None,
    )
    result = SQLAlchemyUCSApplicationPersistence(SessionRecorder()).get_trust_intelligence_overview_projection(
        workspace_id=7,
        claim_id=101,
        version_number=3,
    )

    assert result is not None
    identity = result["trust_intelligence"]["pillar_intelligence"]["IDENTITY"]
    assert identity["state"]["posture"] == "ESTABLISHED"
    assert identity["verification"] == {"state": "VERIFIED", "band": "HIGH"}
    assert "analytics" not in identity
    assert "canonical_ti" not in identity
