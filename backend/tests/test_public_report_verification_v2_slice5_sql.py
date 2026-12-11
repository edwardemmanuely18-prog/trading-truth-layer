from pathlib import Path


def _sql(name: str) -> str:
    root = Path(__file__).parents[1]
    return (root / "sql" / "public_report_verification_v2_slice_5" / name).read_text(encoding="utf-8")


def test_slice5_preflight_is_target_pinned_and_read_only():
    sql = _sql("00_preflight_ptl_report_rpt2_identity_v2.sql")
    assert "br-round-dust-al1pfdjf" in sql
    assert "delicate-cake-62865462" in sql
    assert "ttl_ptl_report_publication_reviews_v2" in sql
    assert "v_review_count <> 0" in sql
    for forbidden in ("ALTER TABLE", "CREATE TABLE", "DROP TABLE", "TRUNCATE", "DELETE FROM", "UPDATE "):
        assert forbidden not in sql


def test_slice5_migration_is_additive_and_preserves_ptl_review_rows():
    sql = _sql("01_install_ptl_report_rpt2_identity_v2.sql")
    assert "ADD COLUMN public_report_id varchar(37) NOT NULL" in sql
    assert "ck_ttl_ptl_report_review_public_report_id_v2" in sql
    assert "uq_ttl_ptl_report_review_public_report_id_v2" in sql
    assert "v_review_count <> 0" in sql
    assert "CREATE OR REPLACE FUNCTION public.ttl_ptl_report_review_source_guard_v2()" in sql
    for forbidden in ("DROP TABLE", "TRUNCATE TABLE", "DELETE FROM", "UPDATE PUBLIC.TTL_PTL_REPORT_PUBLICATION_REVIEWS_V2"):
        assert forbidden not in sql.upper()


def test_slice5_source_guard_matches_exact_embedded_rpt2_locator_and_aiv2_identity():
    sql = _sql("01_install_ptl_report_rpt2_identity_v2.sql")
    for required in (
        "public_report_verification_v2",
        "NEW.public_report_id",
        "verification_path",
        "PENDING_PUBLICATION",
        "PUBLIC_REPORT_VERIFICATION_LOCATOR_V2",
        "NEW.ptl_artifact_id IS DISTINCT FROM NEW.integrity_artifact_id",
        "NEW.integrity_artifact_version",
        "v_aiv2.manifest_sha256",
        "producer_domain",
        "producer_kind",
    ):
        assert required in sql


def test_slice5_postcheck_preserves_rls_and_runtime_mutation_restrictions():
    sql = _sql("02_verify_ptl_report_rpt2_identity_v2.sql")
    for required in (
        "relrowsecurity",
        "relforcerowsecurity",
        "ttl_app_runtime",
        "has_function_privilege",
        "trg_ttl_ptl_report_review_source_guard_v2",
    ):
        assert required in sql
