from __future__ import annotations

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.services.claim_operations_v2.claim_service import (
    _workspace_ti_available_snapshot_source_query,
)


def _make_session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE ucs_claims (
                id INTEGER NOT NULL,
                workspace_id INTEGER NOT NULL,
                version_number INTEGER NOT NULL,
                claim_type VARCHAR(64) NOT NULL,
                claim_hash VARCHAR(128),
                PRIMARY KEY (id, workspace_id, version_number)
            )
        """))
        connection.execute(text("""
            CREATE TABLE ucs_claim_snapshot_revisions (
                snapshot_revision_id VARCHAR(36) PRIMARY KEY,
                workspace_id INTEGER NOT NULL,
                claim_id BIGINT NOT NULL,
                version_number INTEGER NOT NULL,
                revision_number INTEGER NOT NULL,
                composite_snapshot_id VARCHAR(255) NOT NULL,
                source_claim_hash VARCHAR(128) NOT NULL,
                generated_at DATETIME,
                bundle_json JSON NOT NULL,
                trust_projection_json JSON
            )
        """))
        connection.execute(text("""
            CREATE TABLE ucs_claim_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workspace_id INTEGER NOT NULL,
                claim_id BIGINT NOT NULL,
                version_number INTEGER NOT NULL,
                composite_snapshot_id VARCHAR(255) NOT NULL,
                generated_at DATETIME,
                bundle_json JSON NOT NULL,
                trust_projection_json JSON
            )
        """))
    return Session(engine)


def _insert_claim(
    session: Session,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    claim_type: str,
    claim_hash: str,
) -> None:
    session.execute(
        text(
            "INSERT INTO ucs_claims "
            "(id, workspace_id, version_number, claim_type, claim_hash) "
            "VALUES (:id, :workspace_id, :version_number, :claim_type, :claim_hash)"
        ),
        {
            "id": claim_id,
            "workspace_id": workspace_id,
            "version_number": version_number,
            "claim_type": claim_type,
            "claim_hash": claim_hash,
        },
    )


def _insert_legacy(
    session: Session,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    snapshot_id: str,
) -> None:
    session.execute(
        text(
            "INSERT INTO ucs_claim_snapshots "
            "(workspace_id, claim_id, version_number, composite_snapshot_id, bundle_json) "
            "VALUES (:workspace_id, :claim_id, :version_number, :snapshot_id, :bundle_json)"
        ),
        {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "snapshot_id": snapshot_id,
            "bundle_json": '{"composite_snapshot_id": "' + snapshot_id + '"}',
        },
    )


def _insert_revision(
    session: Session,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    revision_number: int,
    source_claim_hash: str,
    snapshot_id: str,
) -> None:
    revision_id = f"revision-{workspace_id}-{claim_id}-{version_number}-{revision_number}"
    session.execute(
        text(
            "INSERT INTO ucs_claim_snapshot_revisions "
            "(snapshot_revision_id, workspace_id, claim_id, version_number, "
            "revision_number, composite_snapshot_id, source_claim_hash, bundle_json) "
            "VALUES (:revision_id, :workspace_id, :claim_id, :version_number, "
            ":revision_number, :snapshot_id, :source_claim_hash, :bundle_json)"
        ),
        {
            "revision_id": revision_id,
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "revision_number": revision_number,
            "snapshot_id": snapshot_id,
            "source_claim_hash": source_claim_hash,
            "bundle_json": '{"composite_snapshot_id": "' + snapshot_id + '"}',
        },
    )


def _read_source(
    session: Session,
    *,
    workspace_id: int,
    claim_versions: tuple[tuple[int, int], ...] | None = None,
):
    source = _workspace_ti_available_snapshot_source_query(
        workspace_id=workspace_id,
        claim_versions=claim_versions,
    )
    if source is None:
        return ()
    rows = session.execute(
        select(
            source.c.workspace_id,
            source.c.claim_id,
            source.c.version_number,
            source.c.composite_snapshot_id,
        ).order_by(source.c.claim_id, source.c.version_number)
    ).all()
    return tuple(tuple(row) for row in rows)


def test_source_preserves_current_revision_and_legacy_availability_semantics():
    session = _make_session()
    try:
        current_hash = "a" * 64

        # Latest current revision wins over both older revisions and legacy rows.
        _insert_claim(session, 7, 101, 3, "RISK", current_hash)
        _insert_legacy(session, 7, 101, 3, "legacy-101-v3")
        _insert_revision(session, 7, 101, 3, 1, current_hash, "revision-101-r1")
        _insert_revision(session, 7, 101, 3, 2, current_hash.upper(), "revision-101-r2")

        # A stale latest revision blocks an older matching revision and legacy fallback.
        _insert_claim(session, 7, 102, 4, "FINANCIAL", "b" * 64)
        _insert_legacy(session, 7, 102, 4, "legacy-102-v4")
        _insert_revision(session, 7, 102, 4, 1, "b" * 64, "revision-102-r1")
        _insert_revision(session, 7, 102, 4, 2, "c" * 64, "revision-102-r2-stale")

        # Legacy is available only if no revision has ever existed.
        _insert_claim(session, 7, 103, 1, "GOVERNANCE", "d" * 64)
        _insert_legacy(session, 7, 103, 1, "legacy-103-v1")

        # Same claim identity in another workspace must not leak.
        _insert_claim(session, 8, 101, 3, "RISK", "e" * 64)
        _insert_legacy(session, 8, 101, 3, "workspace-8-legacy")

        # The canonical TI claim itself is excluded from lower-pillar projections.
        _insert_claim(session, 7, 104, 1, "TRUST_INTELLIGENCE", "f" * 64)
        _insert_legacy(session, 7, 104, 1, "ti-claim-legacy")

        session.commit()

        rows = _read_source(session, workspace_id=7)

        assert rows == (
            (7, 101, 3, "revision-101-r2"),
            (7, 103, 1, "legacy-103-v1"),
        )
    finally:
        session.close()


def test_source_applies_exact_workspace_claim_version_filter_before_projection():
    session = _make_session()
    try:
        _insert_claim(session, 7, 101, 3, "RISK", "a" * 64)
        _insert_legacy(session, 7, 101, 3, "legacy-101-v3")
        _insert_claim(session, 7, 102, 4, "FINANCIAL", "b" * 64)
        _insert_legacy(session, 7, 102, 4, "legacy-102-v4")
        _insert_claim(session, 8, 103, 1, "RISK", "c" * 64)
        _insert_legacy(session, 8, 103, 1, "workspace-8-legacy")
        session.commit()

        rows = _read_source(
            session,
            workspace_id=7,
            claim_versions=((102, 4), (101, 3), (102, 4)),
        )

        assert rows == (
            (7, 101, 3, "legacy-101-v3"),
            (7, 102, 4, "legacy-102-v4"),
        )

        assert _read_source(
            session,
            workspace_id=7,
            claim_versions=(),
        ) == ()
    finally:
        session.close()


def test_source_rejects_more_than_one_hundred_exact_identities():
    session = _make_session()
    try:
        identities = tuple((claim_id, 1) for claim_id in range(1, 102))
        try:
            _workspace_ti_available_snapshot_source_query(
                workspace_id=7,
                claim_versions=identities,
            )
        except ValueError as exc:
            assert "at most 100" in str(exc)
        else:
            raise AssertionError("More than 100 exact identities must be rejected.")
    finally:
        session.close()


def test_source_rejects_invalid_workspace_and_identity_values():
    session = _make_session()
    try:
        for kwargs in (
            {"workspace_id": 0},
            {"workspace_id": 7, "claim_versions": ((1, 0),)},
            {"workspace_id": 7, "claim_versions": ((1,),)},
        ):
            try:
                _workspace_ti_available_snapshot_source_query(**kwargs)
            except ValueError:
                pass
            else:
                raise AssertionError(f"Invalid query arguments were accepted: {kwargs}")
    finally:
        session.close()
