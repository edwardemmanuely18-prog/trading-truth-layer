from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[4]
POLICIES = BACKEND_ROOT / "app" / "services" / "authorization_v2" / "policies.py"
CAPABILITIES = BACKEND_ROOT / "app" / "services" / "authorization_v2" / "capabilities.py"
ACCESS = BACKEND_ROOT / "app" / "services" / "investigation_center_v2" / "policies" / "access_policy.py"
ASSIGNMENT = BACKEND_ROOT / "app" / "services" / "investigation_center_v2" / "contracts" / "assignment.py"

def test_four_report_capabilities_are_registered():
    source = CAPABILITIES.read_text(encoding="utf-8")
    for name in ("INVESTIGATION_REPORT_READ", "INVESTIGATION_REPORT_MANAGE", "INVESTIGATION_REPORT_REVIEW", "INVESTIGATION_REPORT_APPROVE"):
        assert f"{name}: Final[str]" in source
        assert name in source[source.index("ALL_CAPABILITIES"):]

def test_workspace_role_capabilities_are_least_privilege():
    source = POLICIES.read_text(encoding="utf-8")
    assert "V2_ROLE_CLAIM_OPERATIONS_OFFICER: ROLE_CAPABILITIES" in source
    assert "V2_ROLE_INDEPENDENT_REVIEWER: ROLE_CAPABILITIES" in source
    assert "INVESTIGATION_REPORT_READ, INVESTIGATION_REPORT_REVIEW" in source
    assert "INVESTIGATION_REPORT_READ, INVESTIGATION_REPORT_MANAGE" in source
    # Report role blocks are independently declared. REVIEWER must not acquire manage/approve.
    reviewer_block = source.split("V2_ROLE_INDEPENDENT_REVIEWER: ROLE_CAPABILITIES", 1)[1].split("V2_ROLE_OBSERVER:", 1)[0]
    assert "INVESTIGATION_REPORT_MANAGE" not in reviewer_block
    assert "INVESTIGATION_REPORT_APPROVE" not in reviewer_block

def test_case_access_role_actions_and_action_ceilings_are_separate():
    source = ACCESS.read_text(encoding="utf-8")
    for role in ("CASE_LEAD", "CASE_MANAGER", "INVESTIGATOR"):
        assert f'"{role}"' in source and '"MANAGE_REPORTS"' in source
    assert '"REVIEWER"' in source and '"REVIEW_REPORTS"' in source
    assert '"APPROVER"' in source and '"APPROVE_REPORTS"' in source
    assert '"MANAGE_REPORTS": "UPDATE"' in source
    assert '"REVIEW_REPORTS": "REVIEW"' in source
    assert '"APPROVE_REPORTS": "APPROVE"' in source

def test_approver_remains_authority_managed_not_generic_assignable():
    source = ASSIGNMENT.read_text(encoding="utf-8")
    assert 'if role == "APPROVER": raise AssignmentValidationError("APPROVER must use the IIS-02 authority approver endpoint")' in source
