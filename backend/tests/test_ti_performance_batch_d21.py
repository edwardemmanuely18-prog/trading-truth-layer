from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.services.claim_operations_v2.claim_service import (
    _workspace_ti_available_snapshot_source_query,
)


def test_postgresql_workspace_projection_uses_correlated_latest_revision_lookup():
    source = _workspace_ti_available_snapshot_source_query(
        workspace_id=73,
        claim_versions=((501, 2), (502, 1), (501, 2)),
        prefer_lateral=True,
    )

    assert source is not None

    statement = select(
        source.c.workspace_id,
        source.c.claim_id,
        source.c.version_number,
        source.c.composite_snapshot_id,
    )
    compiled = statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    )
    sql = " ".join(str(compiled).split()).upper()

    # PostgreSQL must perform a correlated latest-revision lookup for each
    # already-filtered canonical claim identity, not rank all matching rows.
    assert "JOIN LATERAL" in sql
    assert "ORDER BY UCS_CLAIM_SNAPSHOT_REVISIONS.REVISION_NUMBER DESC" in sql
    assert "LIMIT 1" in sql
    assert "ROW_NUMBER()" not in sql

    # A stale latest revision is discarded by source-hash comparison, while
    # legacy fallback remains blocked whenever any revision exists.
    assert "SOURCE_CLAIM_HASH" in sql
    assert "CLAIM_HASH" in sql
    assert "NOT (EXISTS" in sql

    # Workspace and exact claim/version identity filters remain in the query.
    assert "UCS_CLAIMS.WORKSPACE_ID" in sql
    assert "UCS_CLAIMS.ID" in sql
    assert "UCS_CLAIMS.VERSION_NUMBER" in sql
    assert "TRUST_INTELLIGENCE" in sql

    # The legacy suppression check is correlated on the complete composite identity.
    assert "UCS_CLAIM_SNAPSHOTS.WORKSPACE_ID" in sql
    assert "UCS_CLAIM_SNAPSHOTS.CLAIM_ID" in sql
    assert "UCS_CLAIM_SNAPSHOTS.VERSION_NUMBER" in sql

    # The global availability selectable must not re-enter this read path.
    assert "UCS_CLAIM_SNAPSHOT_AVAILABLE" not in sql
