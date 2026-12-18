from __future__ import annotations

from sqlalchemy import create_engine, inspect
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateTable

from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotRevision  # register the FK target
from app.models.ucs_ti_history_projection import UCSClaimTIHistoryProjection


def test_v2_payload_is_bytea_on_postgres_and_binary_on_sqlite():
    table = UCSClaimTIHistoryProjection.__table__
    postgres_ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
    sqlite_ddl = str(CreateTable(table).compile(dialect=sqlite.dialect()))
    assert "BYTEA" in postgres_ddl
    assert "BLOB" in sqlite_ddl or "payload_zlib BLOB" in sqlite_ddl
    assert "projection_schema_version < 2 OR payload_zlib IS NOT NULL" in postgres_ddl
    assert "jsonb_typeof" not in sqlite_ddl


def test_v2_binary_payload_round_trips_without_changing_v1_nullable_support():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    table = UCSClaimTIHistoryProjection.__table__
    table.create(engine)
    payload = {
        "workspace_id": 12,
        "claim_id": 47,
        "version_number": 3,
        "composite_snapshot_id": "legacy-47-v3",
        "projection_schema_version": 2,
        "snapshot_revision_id": None,
        "source_kind": "LEGACY_SNAPSHOT",
        "source_claim_hash": None,
        "source_hash_verified": False,
        "analytics_available": True,
        "analytics_json": {"domain_outputs": {}},
        "performance_json": {},
        "verification_json": {},
        "claim_intelligence_json": {},
        "coverage_json": {},
        "projection_status": "PARTIAL",
        "missing_fields": ["performance", "claim_intelligence"],
        "payload_zlib": b"zlib-envelope-bytes",
    }
    with engine.begin() as connection:
        connection.execute(table.insert().values(**payload))
        row = connection.execute(table.select()).mappings().one()
    assert row["payload_zlib"] == payload["payload_zlib"]
    assert row["projection_schema_version"] == 2
    assert "payload_zlib" in {column["name"] for column in inspect(engine).get_columns(table.name)}


def test_legacy_v1_rows_can_retain_null_compressed_payload():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    table = UCSClaimTIHistoryProjection.__table__
    table.create(engine)
    payload = {
        "workspace_id": 12, "claim_id": 48, "version_number": 1,
        "composite_snapshot_id": "legacy-v1-row", "projection_schema_version": 1,
        "snapshot_revision_id": None, "source_kind": "LEGACY_SNAPSHOT",
        "source_claim_hash": None, "source_hash_verified": False,
        "analytics_available": False, "analytics_json": {}, "performance_json": {},
        "verification_json": {}, "claim_intelligence_json": {}, "coverage_json": {},
        "projection_status": "PARTIAL", "missing_fields": ["analytics"],
        "payload_zlib": None,
    }
    with engine.begin() as connection:
        connection.execute(table.insert().values(**payload))
        row = connection.execute(table.select().where(table.c.claim_id == 48)).mappings().one()
    assert row["projection_schema_version"] == 1
    assert row["payload_zlib"] is None
