from __future__ import annotations

from sqlalchemy import create_engine, inspect
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateTable

from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotRevision  # noqa: F401 - register FK target
from app.models.ucs_ti_materialized_state_projection import UCSClaimTIMaterializedStateProjection


def test_materialized_state_table_uses_bytea_postgres_and_binary_sqlite():
    table = UCSClaimTIMaterializedStateProjection.__table__
    postgres_ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
    sqlite_ddl = str(CreateTable(table).compile(dialect=sqlite.dialect()))
    assert "BYTEA" in postgres_ddl
    assert "BLOB" in sqlite_ddl
    assert "jsonb_typeof" not in sqlite_ddl
    assert "fk_ucs_ti_materialized_state_revision_scope" in postgres_ddl


def test_materialized_state_binary_payload_and_json_missing_fields_round_trip_on_sqlite():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    table = UCSClaimTIMaterializedStateProjection.__table__
    table.create(engine)
    values = {
        "workspace_id": 1,
        "claim_id": 61,
        "version_number": 1,
        "composite_snapshot_id": "legacy-ti-snapshot",
        "projection_schema_version": 1,
        "snapshot_revision_id": None,
        "source_kind": "LEGACY_SNAPSHOT",
        "source_claim_hash": None,
        "source_hash_verified": False,
        "projection_status": "PARTIAL",
        "missing_fields": ["elite_analytics"],
        "payload_zlib": b"compressed-json-envelope",
        "payload_sha256": "a" * 64,
        "payload_uncompressed_bytes": 1024,
        "payload_compressed_bytes": 24,
    }
    with engine.begin() as connection:
        connection.execute(table.insert().values(**values))
        row = connection.execute(table.select()).mappings().one()
    assert row["payload_zlib"] == values["payload_zlib"]
    assert row["missing_fields"] == ["elite_analytics"]
    assert "payload_zlib" in {column["name"] for column in inspect(engine).get_columns(table.name)}
