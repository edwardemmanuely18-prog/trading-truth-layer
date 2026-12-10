from pathlib import Path

SQL = Path(__file__).parents[1] / "sql" / "012_iis01_intake_subject_resolution_iec_source_context.sql"


def test_migration_is_additive_and_supports_pending_subjects_without_canonical_ids():
    sql = SQL.read_text(encoding="utf-8").lower()
    for token in (
        "begin;", "commit;", "add column if not exists subject_resolution_status",
        "add column if not exists iec_source_context_json", "subject_resolution_status in ('pending', 'resolved')",
        "subject_resolution_status = 'pending'", "not (subject_reference_json ? 'id')",
        "subject_reference_json->>'reported_label'", "subject_reference_json ? 'type'",
        "subject_reference_json ? 'reported_label'",
        "coalesce(length(trim(subject_reference_json->>'reported_label')), 0) between 1 and 512",
        "subject_resolution_status = 'resolved'", "jsonb_typeof(iec_source_context_json) = 'object'",
    ):
        assert token in sql
    assert "drop table" not in sql
    assert "delete from" not in sql
    assert "truncate" not in sql


def test_migration_does_not_copy_iec_secrets_or_evidence_payloads():
    sql = SQL.read_text(encoding="utf-8").lower()
    for token in ("credential_reference", "secret_reference", "base_url", "authorization_grant", "evidence_payload"):
        assert token not in sql
