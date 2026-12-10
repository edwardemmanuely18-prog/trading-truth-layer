from pathlib import Path
PACKAGE=Path(__file__).resolve().parents[1]
def test_iis06_migration_creates_workpaper_and_append_only_records():
    sql=(PACKAGE/"sql"/"007_iis_investigative_analysis.sql").read_text(encoding="utf-8")
    assert "BEGIN;" in sql and "COMMIT;" in sql
    assert "ttl_iis_analysis_workpapers_v2" in sql and "ttl_iis_analysis_reviews_v2" in sql
    assert "ttl_iis_analysis_append_only" in sql
    assert "ON DELETE CASCADE" not in sql.upper()
def test_workpaper_content_immutable_after_submission():
    sql=(PACKAGE/"sql"/"007_iis_investigative_analysis.sql").read_text(encoding="utf-8")
    assert "ttl_iis_analysis_workpaper_payload_guard" in sql
    assert "Submitted IIS-06 workpaper content is immutable" in sql


def test_ucs_snapshot_reference_type_is_permitted():
    sql=(PACKAGE/"sql"/"007_iis_investigative_analysis.sql").read_text(encoding="utf-8")
    assert "UCS_SNAPSHOT" in sql
