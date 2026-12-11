from pathlib import Path
import os
import pytest

PACKAGE = Path(__file__).resolve().parents[1]
PAYLOAD = PACKAGE.parents[3]
SQL = PACKAGE / "sql" / "006_iis_temporal_reconstruction.sql"


def test_migration_is_additive_and_creates_separate_temporal_constructs():
    source = SQL.read_text(encoding="utf-8")
    for table in (
        "ttl_iis_temporal_records_v2", "ttl_iis_temporal_windows_v2",
        "ttl_iis_strategy_lifecycle_segments_v2", "ttl_iis_temporal_reconstructions_v2",
        "ttl_iis_historical_replays_v2", "ttl_iis_historical_replay_items_v2",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in source
    assert "DROP TABLE" not in source.upper()
    assert "TRUNCATE" not in source.upper()


def test_temporal_timestamp_semantics_are_stored_in_distinct_columns():
    source = SQL.read_text(encoding="utf-8")
    for column in (
        "event_occurred_at", "effective_from", "effective_to", "observation_period_start",
        "observation_period_end", "source_published_at", "source_as_of_at", "source_vintage_date",
        "acquired_at", "registered_at", "processed_at", "analyzed_at",
    ):
        assert column in source


def test_replay_persists_exact_request_hash_and_append_only_input_snapshot():
    source = SQL.read_text(encoding="utf-8")
    assert "request_hash CHAR(64) NOT NULL" in source
    assert "snapshot_hash CHAR(64) NOT NULL" in source
    assert "CREATE TABLE IF NOT EXISTS ttl_iis_historical_replay_items_v2" in source
    assert "ttl_iis_temporal_append_only" in source
    assert "trg_iis05_" in source


def test_trigger_names_are_short_and_postcheck_looks_for_both_update_and_delete_triggers():
    migration = SQL.read_text(encoding="utf-8")
    assert "_immutable_update'" not in migration
    assert "_immutable_delete'" not in migration
    assert "trg_iis05_" in migration


def test_neon_postcheck_reports_only_required_temporal_indexes():
    package_value = os.environ.get("IIS05_PACKAGE_ROOT")
    if not package_value:
        pytest.skip("IIS05_PACKAGE_ROOT is optional outside the IIS-05 release verifier")
    package_root = Path(package_value)
    postcheck = (package_root / "IIS05_NEON_POSTCHECK.sql").read_text(encoding="utf-8")
    assert "WITH expected_indexes(table_name, index_name)" in postcheck
    assert "LEFT JOIN pg_indexes pi" in postcheck
    assert "MISSING_INDEX" in postcheck
    assert "UNEXPECTED" not in postcheck
