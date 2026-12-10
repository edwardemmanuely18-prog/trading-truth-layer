from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SQL=ROOT/"sql"/"016_iis_report_distribution_publication_governance.sql"
PREFLIGHT=ROOT/"sql"/"IIS08_06_NEON_PREFLIGHT.sql"
POSTCHECK=ROOT/"sql"/"IIS08_06_NEON_POSTCHECK.sql"
def test_migration_is_additive_transaction_wrapped_append_only():
 s=SQL.read_text(encoding="utf-8")
 assert s.strip().startswith("-- IIS-08-06") and s.rstrip().endswith("COMMIT;")
 assert "BEGIN;" in s and "SET LOCAL search_path TO public;" in s
 assert "CREATE TABLE ttl_iis_report_distribution_events_v2" in s
 assert "CREATE TABLE ttl_iis_report_recipient_grants_v2" in s
 assert s.count("CREATE TRIGGER trg_iis0806_")+s.count("CREATE CONSTRAINT TRIGGER trg_iis0806_")==7
 assert "BEFORE UPDATE" in s and "BEFORE DELETE" in s and "DEFERRABLE INITIALLY DEFERRED" in s

def test_distribution_requires_approved_disclosure_and_report_and_approver_quorum():
 s=SQL.read_text(encoding="utf-8")
 for x in ("workflow_status", "PROJECTION_CREATED_NOT_PUBLISHED", "external_distribution_supported",
           "DISTRIBUTION_APPROVED", "required_approvals", "ck_iis0806_event_recipient", "ck_iis0806_grant_purpose", "ix_iis0806_approver_decision", "ttl_iis07_assignment_eligible",
           "ttl_iis07_has_active_conflict", "'INVESTIGATION_REPORT_'||NEW.event_type"):
  assert x in s
 pre=PREFLIGHT.read_text(encoding="utf-8")
 assert "ttl_iis07_assignment_eligible(integer,text,character varying,character varying,character varying,character varying,timestamp with time zone)" in pre

def test_preflight_and_postcheck_are_read_only_and_have_markers():
 pre=PREFLIGHT.read_text(encoding="utf-8").lower(); post=POSTCHECK.read_text(encoding="utf-8").lower()
 assert "ready_for_iis08_06_migration" in pre and "create table" not in pre and "insert into" not in pre
 assert "iis08_06_postcheck_passed" in post and "count(*)" in post
