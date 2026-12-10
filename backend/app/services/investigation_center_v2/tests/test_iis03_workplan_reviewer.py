import json
from pathlib import Path

from app.services.investigation_center_v2.contracts.assignment import (
    ROLE_ACTIONS,
    AssignmentValidationError,
    validate_role_separation,
)
from app.services.investigation_center_v2.policies.access_policy import (
    assignment_allows,
    case_action_is_permitted,
)
import importlib.util
import sys
import types


def _load_authorization_scope_module():
    package_name = "_iis_batch1_authorization_v2"
    package_path = Path(__file__).parents[3] / "services" / "authorization_v2"
    package = types.ModuleType(package_name)
    package.__path__ = [str(package_path)]
    sys.modules[package_name] = package
    contracts_spec = importlib.util.spec_from_file_location(
        f"{package_name}.contracts", package_path / "contracts.py",
    )
    contracts_module = importlib.util.module_from_spec(contracts_spec)
    sys.modules[contracts_spec.name] = contracts_module
    contracts_spec.loader.exec_module(contracts_module)
    scope_spec = importlib.util.spec_from_file_location(
        f"{package_name}.scope", package_path / "scope.py",
    )
    scope_module = importlib.util.module_from_spec(scope_spec)
    sys.modules[scope_spec.name] = scope_module
    scope_spec.loader.exec_module(scope_module)
    return contracts_module, scope_module


_authz_contracts, _authz_scope = _load_authorization_scope_module()
ResourceScope = _authz_contracts.ResourceScope
ScopeKind = _authz_contracts.ScopeKind
scope_contains = _authz_scope.scope_contains

CASE = {
    "case_classification": "CONFIDENTIAL",
    "subject_reference_json": {"type": "INSTITUTION", "id": "synthetic-issuer-01"},
    "claim_id": 72,
    "version_number": 3,
}
BOUNDARY = {
    "subject_reference": {"type": "INSTITUTION", "id": "synthetic-issuer-01"},
    "claim_id": 72,
    "claim_version": 3,
}


def assignment(role="WORKPLAN_REVIEWER", actions=None):
    return {
        "role": role,
        "actions_json": json.dumps(actions or ["READ", "REVIEW", "DECLARE_CONFLICT"]),
        "clearance_level": "CONFIDENTIAL",
        "access_boundary_json": BOUNDARY,
    }


def test_workplan_reviewer_is_a_distinct_non_approver_case_role():
    assert "WORKPLAN_REVIEWER" in ROLE_ACTIONS
    assert "APPROVE" not in ROLE_ACTIONS["WORKPLAN_REVIEWER"]
    assert set(ROLE_ACTIONS["WORKPLAN_REVIEWER"]) == {"READ", "REVIEW", "DECLARE_CONFLICT"}


def test_workplan_reviewer_can_only_read_declare_conflict_and_review_workplan():
    narrow = assignment()
    assert assignment_allows(narrow, CASE, "READ")
    assert assignment_allows(narrow, CASE, "DECLARE_CONFLICT")
    assert assignment_allows(narrow, CASE, "REVIEW_WORKPLAN")
    assert assignment_allows(narrow, CASE, "REVIEW_CONFLICT")
    for forbidden in (
        "REVIEW", "REVIEW_ANALYSIS", "REVIEW_REPORTS", "REVIEW_TEMPORAL",
        "VERIFY_PRESERVATION", "APPROVE_DERIVED_EVIDENCE", "APPROVE",
        "MANAGE_EVIDENCE", "MANAGE_ANALYSIS", "MANAGE_REPORTS",
    ):
        assert not assignment_allows(narrow, CASE, forbidden), forbidden


def test_general_reviewer_retains_existing_review_scope_and_workplan_compatibility():
    general = assignment(
        role="REVIEWER",
        actions=["READ", "REVIEW", "DECLARE_CONFLICT", "READ_ANALYSIS", "REVIEW_ANALYSIS", "READ_REPORTS", "REVIEW_REPORTS"],
    )
    assert assignment_allows(general, CASE, "REVIEW_WORKPLAN")
    assert assignment_allows(general, CASE, "REVIEW_CONFLICT")
    assert assignment_allows(general, CASE, "REVIEW_ANALYSIS")
    assert assignment_allows(general, CASE, "REVIEW_REPORTS")


def test_workplan_reviewer_is_separate_from_operational_and_other_reviewer_roles():
    for existing in ({"CASE_LEAD"}, {"CASE_MANAGER"}, {"INVESTIGATOR"}, {"APPROVER"}, {"REVIEWER"}, {"WORKPLAN_REVIEWER"}):
        try:
            validate_role_separation(existing, "WORKPLAN_REVIEWER")
        except AssignmentValidationError:
            continue
        raise AssertionError(f"Expected role separation to reject {existing}")
    validate_role_separation(set(), "WORKPLAN_REVIEWER")


def test_case_scoped_review_grant_cannot_cross_investigations():
    first = ResourceScope(
        workspace_id=1,
        scope_kind=ScopeKind.INVESTIGATION,
        scope_resource_kind="investigation",
        scope_resource_id="iis:case-001",
    )
    same_case = ResourceScope(
        workspace_id=1,
        scope_kind=ScopeKind.INVESTIGATION,
        scope_resource_kind="investigation",
        scope_resource_id="iis:case-001",
    )
    other_case = ResourceScope(
        workspace_id=1,
        scope_kind=ScopeKind.INVESTIGATION,
        scope_resource_kind="investigation",
        scope_resource_id="iis:case-002",
    )
    assert scope_contains(first, same_case) == (True, "investigation_scope")
    assert scope_contains(first, other_case) == (False, "scope_resource_mismatch")


def test_case_scoped_grant_uses_existing_investigation_scope_without_new_table():
    model = Path(__file__).parents[3] / "models" / "authorization_v2_grant.py"
    source = model.read_text(encoding="utf-8")
    assert "scope_resource_kind" in source
    assert "scope_resource_id" in source
    assert "class AuthorizationV2Grant" in source


def test_workplan_review_route_uses_investigation_scoped_capability_dependency():
    route = Path(__file__).parents[3] / "api" / "routes" / "investigation_center_v2.py"
    source = route.read_text(encoding="utf-8")
    assert "_IIS_PLAN_REVIEW = _iis_route_access(" in source
    assert "require_v2_investigation_capability(INVESTIGATION_PLAN_REVIEW)" in source
    assert "FEATURE_IIS_INSTITUTIONAL_GOVERNANCE" in source
    assert "FEATURE_IIS_CASE_REVIEW" in source
    review_handler = source.split("def review_case_workplan", 1)[1].split("def decide_case_workplan", 1)[0]
    assert "Depends(_IIS_PLAN_REVIEW)" in review_handler


def test_workplan_review_uses_dedicated_case_action_and_grant_is_linked_to_assignment():
    service = Path(__file__).parents[1] / "services" / "case_governance_planning.py"
    source = service.read_text(encoding="utf-8")
    review_handler = source.split("def review_workplan", 1)[1].split("def decide_workplan", 1)[0]
    assert 'action="REVIEW_WORKPLAN"' in review_handler
    assert "_issue_workplan_review_grant" in source
    assert "_revoke_workplan_review_grant" in source
    assert 'scope_kind="investigation"' in source
    assert 'scope_resource_id=investigation_id' in source
    assert 'grant_id = self._workplan_review_grant_id(assignment_id)' in source


def test_preflight_is_registered_and_does_not_replace_backend_revalidation():
    route = Path(__file__).parents[3] / "api" / "routes" / "investigation_center_v2.py"
    source = route.read_text(encoding="utf-8")
    assert "/assignments/preflight" in source
    service = Path(__file__).parents[1] / "services" / "case_governance_planning.py"
    service_source = service.read_text(encoding="utf-8")
    assert "def preflight_assignment" in service_source
    create_handler = service_source.split("def assign_member", 1)[1].split("def revoke_assignment", 1)[0]
    assert "_require_member_capability" in create_handler
    assert "_issue_workplan_review_grant" in create_handler


def test_target_membership_lifecycle_is_validated_before_assignment():
    service = Path(__file__).parents[1] / "services" / "case_governance_planning.py"
    source = service.read_text(encoding="utf-8")
    membership = source.split("def _membership", 1)[1].split("def _require_member_capability", 1)[0]
    assert "membership_status" in membership
    assert 'status != "active"' in membership


def test_workplan_review_case_action_enforces_initiator_operational_and_approver_separation():
    policy = Path(__file__).parents[1] / "policies" / "access_policy.py"
    source = policy.read_text(encoding="utf-8")
    review_block = source.split('if action in {', 1)[1].split('case_classification =', 1)[0]
    assert '"REVIEW_WORKPLAN"' in review_block
    assert 'elif action in {"REVIEW_WORKPLAN", "REVIEW_CONFLICT"}' in review_block
    assert 'incompatible_roles = incompatible_roles + ("APPROVER",)' in review_block
    assert '"CASE_LEAD", "CASE_MANAGER", "INVESTIGATOR"' in review_block
    assert 'initiated_by_user_id' in review_block


def test_iis_workplan_reviewer_sql_is_guarded_and_does_not_weaken_rls():
    sql_dir = Path(__file__).parents[1] / "sql"
    migration = (sql_dir / "018_iis_workplan_reviewer_role.sql").read_text(encoding="utf-8").lower()
    preflight = (sql_dir / "018_iis_workplan_reviewer_role_preflight.sql").read_text(encoding="utf-8").lower()
    postcheck = (sql_dir / "018_iis_workplan_reviewer_role_postcheck.sql").read_text(encoding="utf-8").lower()
    assert "investigation.plan.review" in migration or "workplan_reviewer" in migration
    assert "unexpected existing iis role catalogue" in migration
    assert "authorization_v2_scope_kind" in migration
    assert "authorization_v2_scope_resource" in migration
    assert "workplan_reviewer" in preflight
    assert "rls_enabled" in preflight and "can_insert" in preflight and "can_update" in preflight
    assert "enable row level security" not in migration
    assert "force row level security" not in migration
    executable_sql = "\n".join(line.split("--", 1)[0] for line in migration.splitlines())
    assert "grant on" not in executable_sql
    assert "revoke on" not in executable_sql
    assert "workplan_reviewer_role_constraint_validated" in postcheck


class _FakeMappingsResult:
    def __init__(self, *, first=None, rows=None):
        self._first = first
        self._rows = list(rows or [])

    def mappings(self):
        return self

    def first(self):
        return self._first

    def all(self):
        return self._rows


class _FakePolicyDb:
    def __init__(self, *, case, assignments, conflicts=()):
        self.case = case
        self.assignments = list(assignments)
        self.conflicts = list(conflicts)

    def execute(self, statement, params=None):
        sql = str(statement)
        if "FROM ttl_investigation_cases_v2" in sql:
            return _FakeMappingsResult(first=self.case)
        if "FROM ttl_iis_case_access_v2" in sql:
            return _FakeMappingsResult(rows=self.assignments)
        if "FROM ttl_iis_case_conflicts_v2" in sql:
            return _FakeMappingsResult(rows=self.conflicts)
        raise AssertionError(f"Unexpected SQL in policy eligibility check: {sql}")


def test_conflict_review_eligibility_is_narrow_and_investigation_scoped():
    case = {
        **CASE,
        "investigation_id": "iis:test-case",
        "workspace_id": 1,
        "initiated_by_user_id": "99",
    }
    workplan_reviewer = {
        **assignment("WORKPLAN_REVIEWER"),
        "assignment_id": "assignment-14",
    }
    general_reviewer = {
        **assignment(
            "REVIEWER",
            actions=["READ", "REVIEW", "DECLARE_CONFLICT", "READ_ANALYSIS", "REVIEW_ANALYSIS", "READ_REPORTS", "REVIEW_REPORTS"],
        ),
        "assignment_id": "assignment-reviewer",
    }
    context = {
        "workspace_id": 1,
        "investigation_id": "iis:test-case",
        "purpose": "Independent conflict review acceptance test",
    }

    assert case_action_is_permitted(
        _FakePolicyDb(case=case, assignments=[workplan_reviewer]),
        principal_id="14", action="REVIEW_CONFLICT", **context,
    )
    assert case_action_is_permitted(
        _FakePolicyDb(case=case, assignments=[general_reviewer]),
        principal_id="21", action="REVIEW_CONFLICT", **context,
    )

    approver = {
        **assignment("APPROVER", actions=["READ", "APPROVE", "DECLARE_CONFLICT", "READ_REPORTS", "APPROVE_REPORTS"]),
        "assignment_id": "assignment-approver",
    }
    case_manager = {
        **assignment("CASE_MANAGER", actions=["READ", "UPDATE", "TRIAGE", "MANAGE_CASE", "ASSIGN", "DECLARE_CONFLICT"]),
        "assignment_id": "assignment-manager",
    }
    assert not case_action_is_permitted(
        _FakePolicyDb(case=case, assignments=[approver]),
        principal_id="17", action="REVIEW_CONFLICT", **context,
    )
    assert not case_action_is_permitted(
        _FakePolicyDb(case=case, assignments=[case_manager]),
        principal_id="1", action="REVIEW_CONFLICT", **context,
    )
    # A revoked Reviewer is absent from the active-assignment result.
    assert not case_action_is_permitted(
        _FakePolicyDb(case=case, assignments=[]),
        principal_id="18", action="REVIEW_CONFLICT", **context,
    )


def test_conflict_review_eligibility_rejects_initiator_and_conflicted_reviewer():
    base_case = {
        **CASE,
        "investigation_id": "iis:test-case",
        "workspace_id": 1,
        "initiated_by_user_id": "14",
    }
    reviewer = {**assignment("WORKPLAN_REVIEWER"), "assignment_id": "assignment-14"}
    context = {
        "workspace_id": 1,
        "investigation_id": "iis:test-case",
        "action": "REVIEW_CONFLICT",
        "purpose": "Independent conflict review acceptance test",
    }
    assert not case_action_is_permitted(
        _FakePolicyDb(case=base_case, assignments=[reviewer]),
        principal_id="14", **context,
    )

    non_initiator_case = {**base_case, "initiated_by_user_id": "99"}
    own_active_conflict = [{"conflict_id": "iis-conflict:own", "conflict_status": "DECLARED"}]
    assert not case_action_is_permitted(
        _FakePolicyDb(case=non_initiator_case, assignments=[reviewer], conflicts=own_active_conflict),
        principal_id="14", **context,
    )


def test_conflict_review_service_uses_dedicated_action_and_projects_eligibility():
    service = Path(__file__).parents[1] / "services" / "case_governance_planning.py"
    source = service.read_text(encoding="utf-8")
    review_handler = source.split("def review_conflict", 1)[1].split("# Questions and hypothesis registers", 1)[0]
    assert 'action="REVIEW_CONFLICT"' in review_handler

    list_handler = source.split("def list_conflicts", 1)[1].split("def _validate_assignment_owner", 1)[0]
    assert "case_action_is_permitted" in list_handler
    assert '"can_review_conflicts": can_review_conflicts' in list_handler


def test_conflict_review_action_is_distinct_from_general_and_workplan_review():
    policy = Path(__file__).parents[1] / "policies" / "access_policy.py"
    source = policy.read_text(encoding="utf-8")
    assert '"REVIEW_CONFLICT": "REVIEW"' in source
    assert '"REVIEWER": frozenset({' in source
    assert '"REVIEW_CONFLICT"' in source
    assert '"WORKPLAN_REVIEWER": frozenset({"READ", "REVIEW_WORKPLAN", "REVIEW_CONFLICT", "DECLARE_CONFLICT"})' in source
    review_block = source.split('if action in {', 1)[1].split('case_classification =', 1)[0]
    assert '"REVIEW_CONFLICT"' in review_block
    assert 'elif action in {"REVIEW_WORKPLAN", "REVIEW_CONFLICT"}' in review_block



def test_conflict_review_ui_uses_backend_eligibility_projection():
    frontend = Path(__file__).parents[5] / "frontend" / "src"
    api = frontend / "lib" / "institutional-investigation-v2-api.ts"
    component = frontend / "components" / "institutional-investigation-v2" / "governance" / "CaseGovernanceWorkbench.tsx"
    api_source = api.read_text(encoding="utf-8")
    component_source = component.read_text(encoding="utf-8")
    assert "can_review_conflicts: boolean" in api_source
    assert "conflictResult.can_review_conflicts === true" in component_source
    assert "if (!canReviewConflicts)" in component_source
    assert "REVIEW (WORKPLAN + CONFLICT ONLY)" in component_source
