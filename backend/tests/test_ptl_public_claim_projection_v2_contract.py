from __future__ import annotations

from pathlib import Path


def test_database_backfill_uses_the_same_bounded_v2_projection_contract() -> None:
    backend_root = Path(__file__).resolve().parents[1]
    sql = (
        backend_root
        / "sql"
        / "public_trust_layer_v2"
        / "ptl_public_claim_directory_projection"
        / "02_backfill_projection_batch.sql"
    ).read_text(encoding="utf-8")

    assert "'projection_version', 2" in sql
    assert "'projection_contract', 'PTL_PUBLIC_CLAIM_DIRECTORY_V2'" in sql
    assert "LIMIT 3" in sql
    assert "FOR UPDATE" in sql
    assert "FOR UPDATE SKIP LOCKED" not in sql
    assert "octet_length(p.projection_json::text) <= 65536" in sql

    # The SQL backfill must extract only the same compact fields as the Python
    # canonical builder; it must never copy whole nested documents.
    for field in (
        "'certificate_id'", "'state'", "'band'", "'score'", "'maximum'",
        "'version'", "'generated_at'", "'limitations'", "'notes'",
        "'evidence_count'", "'evidence_type_count'", "'source_count'",
        "'coverage_ratio'", "'required_evidence_coverage_ratio'",
        "'evidence_quality'", "'period_start'", "'period_end'",
        "'asset_classes'", "'symbols'", "'strategies'", "'currencies'",
        "'jurisdictions'", "'evidence_types'",
    ):
        assert field in sql
    assert "'verification', COALESCE(" not in sql
    assert "'evidence', COALESCE(" not in sql


def test_postchecks_require_v2_marker_and_projection_size_limit() -> None:
    backend_root = Path(__file__).resolve().parents[1]
    sql_root = backend_root / "sql" / "public_trust_layer_v2" / "ptl_public_claim_directory_projection"
    postcheck = (sql_root / "03_verify_projection.sql").read_text(encoding="utf-8")
    ready = (sql_root / "04_verify_projection_ready_for_runtime.sql").read_text(encoding="utf-8")
    assert "projection_payload_mismatches" in postcheck
    assert "bundle_json" in postcheck
    assert "IS DISTINCT FROM expected_projection" in postcheck
    for sql in (postcheck, ready):
        assert "projection_version' IS DISTINCT FROM '2" in sql or "projection_version'='2" in sql
        assert "PTL_PUBLIC_CLAIM_DIRECTORY_V2" in sql
        assert "65536" in sql
