from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SQL=ROOT/"sql"/"015_iis_report_disclosure_projection.sql"
PREFLIGHT=ROOT/"sql"/"IIS08_05_NEON_PREFLIGHT.sql"
POSTCHECK=ROOT/"sql"/"IIS08_05_NEON_POSTCHECK.sql"
def test_migration_is_additive_and_transaction_wrapped():
    text=SQL.read_text(encoding="utf-8")
    assert text.lstrip().startswith("--") and "BEGIN;" in text and "COMMIT;" in text
    assert "CREATE TABLE ttl_iis_report_disclosures_v2" in text
    assert "BEFORE UPDATE" in text and "BEFORE DELETE" in text
    assert "INVESTIGATION_REPORT_DISCLOSURE_PROJECTED" in text
def test_preflight_and_postcheck_are_read_only_and_have_explicit_markers():
    pre=PREFLIGHT.read_text(encoding="utf-8").lower()
    post=POSTCHECK.read_text(encoding="utf-8").lower()
    assert "ready_for_iis08_05_migration" in pre and "create " not in pre and "insert " not in pre
    assert "iis08_05_postcheck_passed" in post and "count(*)=27" in post and "create " not in post and "insert " not in post
def test_disclosure_cannot_grant_publication_or_external_delivery():
    text=SQL.read_text(encoding="utf-8")
    assert "publication_authorized" in text and "IS DISTINCT FROM 'false'" in text
    assert "PROJECTION_CREATED_NOT_PUBLISHED" in text
    assert "external_distribution_supported" in text
