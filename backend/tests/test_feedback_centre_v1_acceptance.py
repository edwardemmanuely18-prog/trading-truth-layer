from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SQL_ROOT = BACKEND_ROOT / "app/services/feedback_centre_v1/sql"


def test_fc_p07_read_only_acceptance_checks_security_regression_and_tenant_isolation():
    acceptance = (SQL_ROOT / "028_fc_p07_security_regression_production_acceptance_read_only.sql").read_text(encoding="utf-8")
    assert "DO $fc_p07_acceptance$" in acceptance
    assert "relrowsecurity" in acceptance and "relforcerowsecurity" in acceptance
    assert "ttl_feedback_satisfaction_v1" in acceptance
    assert "ttl_feedback_links_v1" in acceptance
    assert "ttl_feedback_attachments_v1" in acceptance
    assert "trg_ttl_feedback_attachment_guard_v1" in acceptance
    assert "workspace_id" in acceptance
    assert "has_table_privilege" in acceptance
    assert "has_column_privilege" in acceptance
    assert "CREATE POLICY" not in acceptance.upper()
    assert "GRANT " not in acceptance.upper()
    assert "DELETE FROM" not in acceptance.upper()
