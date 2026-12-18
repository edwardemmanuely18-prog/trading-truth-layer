from __future__ import annotations

from sqlalchemy import create_engine, inspect
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateTable

from app.models.ucs_ti_history_projection import UCSClaimTIHistoryProjection


def test_sidecar_model_uses_jsonb_on_postgres_and_json_on_sqlite():
    table = UCSClaimTIHistoryProjection.__table__
    postgres_ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
    sqlite_ddl = str(CreateTable(table).compile(dialect=sqlite.dialect()))

    assert "JSONB" in postgres_ddl
    assert "JSONB" not in sqlite_ddl
    assert "jsonb_typeof" in postgres_ddl
    assert "jsonb_typeof" not in sqlite_ddl
    assert "source_claim_hash ~" in postgres_ddl
    assert "source_claim_hash ~" not in sqlite_ddl


def test_sidecar_model_creates_and_round_trips_json_with_sqlite():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    table = UCSClaimTIHistoryProjection.__table__
    table.create(engine)
    payload = {
        "workspace_id": 12,
        "claim_id": 47,
        "version_number": 3,
        "composite_snapshot_id": "legacy-47-v3",
        "projection_schema_version": 1,
        "snapshot_revision_id": None,
        "source_kind": "LEGACY_SNAPSHOT",
        "source_claim_hash": None,
        "source_hash_verified": False,
        "source_projection_version": 12,
        "analytics_available": True,
        "analytics_json": {"domain_outputs": {"financial_health": {"score": 0.82}}},
        "performance_json": {"trade_count": 18},
        "verification_json": {"verification_score": 92},
        "claim_intelligence_json": {"confidence": 0.9},
        "coverage_json": {"complete": True},
        "projection_status": "COMPLETE",
        "missing_fields": [],
    }
    with engine.begin() as connection:
        connection.execute(table.insert().values(**payload))
        row = connection.execute(table.select()).mappings().one()

    assert row["analytics_json"] == payload["analytics_json"]
    assert row["performance_json"] == payload["performance_json"]
    assert row["missing_fields"] == []

    indexes = {item["name"]: item for item in inspect(engine).get_indexes(table.name)}
    assert indexes["uq_ucs_ti_history_projection_revision_version"]["unique"] == 1
    assert indexes["uq_ucs_ti_history_projection_revision_version"].get("dialect_options", {}).get("sqlite_where") is not None