from pathlib import Path
import re


def _service_source():
    path = Path(__file__).resolve().parents[1] / "services" / "report_distribution.py"
    return path.read_text(encoding="utf-8-sig")


def _sql_root():
    return Path(__file__).resolve().parents[1] / "sql" / "task2_d09_distribution_quorum_v1_0_0"


def test_iis_distribution_persists_legacy_column_and_explicit_two_person_policy():
    source = _service_source()
    assert 'required_schema_approvals = 1 if request.delivery_channel=="INTERNAL_PORTAL" else 2' in source
    assert 'required_distinct_approvers = REQUIRED_DISTINCT_DISTRIBUTION_APPROVERS' in source
    assert 'REQUIRED_DISTINCT_DISTRIBUTION_APPROVERS = 2' in source
    assert '"required_distinct_approvers":int(required_distinct_approvers)' in source
    assert '"quorum_policy":DISTRIBUTION_QUORUM_POLICY' in source


def test_record_approval_uses_two_person_quorum_not_legacy_storage_value():
    source = _service_source()
    method = source.split('    def record_approval(', 1)[1].split('    def record_handoff(', 1)[0]
    assert 'self._required_distinct_approvers(snapshot)' in method
    assert 'if len(unique)>=self._required_distinct_approvers(snapshot):' in method
    assert '"required_distinct_approvers":self._required_distinct_approvers(snapshot)' in method
    assert '"quorum_policy":DISTRIBUTION_QUORUM_POLICY' in method


def test_api_response_exposes_authoritative_quorum_separately_from_legacy_column():
    source = _service_source()
    response = source.split('    def _response(', 1)[1].split('    def request_distribution(', 1)[0]
    assert '"approval_quorum"' in response
    assert '"snapshot":dict(snapshot)' in response
    assert '"required_approvals":required' in response
    assert '"required_distinct_approvers":required' in response
    assert '"legacy_schema_required_approvals"' in response


def test_iis_d09_sql_bundle_is_forward_only_and_additive():
    root = _sql_root()
    preflight = (root / '001_iis_d09_two_approver_quorum_preflight_read_only.sql').read_text(encoding='utf-8')
    apply = (root / '002_iis_d09_two_approver_quorum_additive_apply.sql').read_text(encoding='utf-8')
    postcheck = (root / '003_iis_d09_two_approver_quorum_postcheck_read_only.sql').read_text(encoding='utf-8')
    assert 'IIS_D09_TWO_APPROVER_QUORUM_PREFLIGHT_PASS_READ_ONLY' in preflight
    assert 'ADD CONSTRAINT ck_ttl_task2_iis0806_event_quorum_v2' in apply
    assert 'ADD CONSTRAINT ck_ttl_task2_iis0806_grant_quorum_v2' in apply
    assert 'CREATE FUNCTION public.ttl_task2_iis0806_validate_two_approver_event()' in apply
    assert 'CREATE FUNCTION public.ttl_task2_iis0806_validate_two_approver_grant()' in apply
    assert 'CREATE TRIGGER trg_ttl_task2_iis0806_two_approver_event_v2' in apply
    assert 'CREATE TRIGGER trg_ttl_task2_iis0806_two_approver_grant_v2' in apply
    assert 'DROP ' not in apply.upper()
    assert not re.search(r'(?im)^\s*(DELETE\s+FROM|TRUNCATE\s+|UPDATE\s+public\.)', apply)
    assert 'IIS_D09_TWO_APPROVER_QUORUM_POSTCHECK_PASS_READ_ONLY' in postcheck


def test_revoke_and_protective_controls_remain_distinct_from_new_recipient_quorum():
    source = _service_source()
    revoke = source.split('    def revoke_distribution(', 1)[1]
    assert 'APPROVE_REPORTS' in revoke
    assert 'Only an approved recipient grant can be revoked' in revoke
    assert 'DISTRIBUTION_REVOKED' in revoke