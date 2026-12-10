import ast
from pathlib import Path

BACKEND = Path(__file__).parents[4]
ROUTE = BACKEND / "app" / "api" / "routes" / "investigation_center_v2.py"
AUTHORITY = BACKEND / "app" / "services" / "investigation_center_v2" / "services" / "authority_scope_planning.py"
COMPAT = BACKEND / "app" / "api" / "routes" / "authorization_v2_deps.py"
UI = Path(__file__).parents[5] / "frontend" / "src" / "components" / "institutional-investigation-v2" / "authority" / "AuthorityPlanningWorkbench.tsx"
API = Path(__file__).parents[5] / "frontend" / "src" / "lib" / "institutional-investigation-v2-api.ts"


def test_case_mutations_require_iis_base_read_and_case_specific_action():
    source = ROUTE.read_text(encoding="utf-8")
    assert '_IIS_BASE_ACCESS = _iis_route_access(require_v2_domain_access("iis", "read_only"))' in source
    assert "FEATURE_IIS_ACCESS" in source
    assert "require_v2_workspace_access" not in source
    for name, next_name in (
        ("preflight_case_member_assignment", "assign_case_member"),
        ("assign_case_member", "revoke_case_assignment"),
        ("revoke_case_assignment", "get_case_planning_bundle"),
    ):
        body = source.split(f"def {name}", 1)[1]
        if next_name:
            body = body.split(f"def {next_name}", 1)[0]
        assert "Depends(_IIS_BASE_ACCESS)" in body
    service = (BACKEND / "app" / "services" / "investigation_center_v2" / "services" / "case_governance_planning.py").read_text(encoding="utf-8")
    manager_gate = service.split("def _authorize_assignment_manager", 1)[1].split("def list_conflicts", 1)[0]
    assert 'action="ASSIGN"' in manager_gate
    assert 'action="MANAGE_CASE"' in source


def test_case_scoped_decision_routes_retain_iis_base_read_guard():
    source = ROUTE.read_text(encoding="utf-8")
    for name, next_name, capability in (
        ("decide_authority_package", "create_scope_amendment", "_IIS_AUTHORITY_DECIDE"),
        ("decide_scope_amendment", "assign_authority_approver", "_IIS_AUTHORITY_DECIDE"),
        ("review_case_workplan", "decide_case_workplan", "_IIS_PLAN_REVIEW"),
        ("decide_case_workplan", "", "_IIS_PLAN_DECIDE"),
    ):
        body = source.split(f"def {name}", 1)[1]
        if next_name:
            body = body.split(f"def {next_name}", 1)[0]
        assert f"Depends({capability})" in body
        assert "Depends(_IIS_BASE_ACCESS)" in body


def test_approver_grant_ids_preserve_full_capability_and_are_distinct():
    source = AUTHORITY.read_text(encoding="utf-8")
    assert 'replace(".", "-")' in source
    assert 'return f"iis-approver-{slug}:{assignment_id}"' in source
    def grant_id(capability):
        slug = capability.strip().lower().replace(".", "-").replace("_", "-")
        return f"iis-approver-{slug}:assignment-123"
    assert grant_id("investigation.authority.decide") != grant_id("investigation.plan.decide")


def test_approver_grants_are_exact_investigation_scoped_and_assignment_linked():
    source = AUTHORITY.read_text(encoding="utf-8")
    for fragment in (
        'scope_kind="investigation"',
        'scope_resource_kind="investigation"',
        'scope_resource_id=investigation_id',
        '"assignment_id": assignment_id',
        'INVESTIGATION_AUTHORITY_DECIDE, INVESTIGATION_PLAN_DECIDE',
        "def reconcile_approver_case_capabilities",
    ):
        assert fragment in source
    assert "workspace-level IIS approve elevation" in source
    assert "def _revoke_approver_decision_grants" in source


def test_grant_reconciliation_is_idempotent_and_never_reactivates_conflicting_history():
    source = AUTHORITY.read_text(encoding="utf-8")
    issue = source.split("def _issue_approver_decision_grants", 1)[1].split(
        "def _has_active_approver_decision_grants", 1
    )[0]
    reconcile = source.split("def reconcile_approver_case_capabilities", 1)[1].split(
        "def create_authority_package", 1
    )[0]
    assert "will not be reactivated" in issue
    assert "grants_already_complete" in reconcile
    assert '"already_reconciled": True' in reconcile
    assert '"event": None' in reconcile
    assert "scope_resource_id == investigation_id" in issue


def test_approver_requires_verified_member_iis_read_and_case_independence():
    source = AUTHORITY.read_text(encoding="utf-8")
    eligibility = source.split("def _assert_authority_approver_eligible", 1)[1].split(
        "def _require_active_authority_approver", 1
    )[0]
    assert "email_verified" in eligibility
    assert "INVESTIGATION_AUTHORITY_READ" in eligibility
    assert "conflict_status IN ('DECLARED','UNDER_REVIEW','RECUSAL_REQUIRED','RECUSAL_ACCEPTED')" in eligibility
    assert "role IN ('CASE_LEAD','CASE_MANAGER','INVESTIGATOR','REVIEWER','WORKPLAN_REVIEWER')" in eligibility


def test_authority_bundle_exposes_readiness_before_reconciliation():
    source = AUTHORITY.read_text(encoding="utf-8")
    assert "def _approver_authorization_projection" in source
    for field in ("workspace_iis_read_ready", "case_eligibility_ready", "decision_grants_ready", "authorization_ready"):
        assert f'"{field}"' in source


def test_authorization_reconcile_endpoint_delegates_single_case_gate_to_service():
    source = ROUTE.read_text(encoding="utf-8")
    body = source.split("def reconcile_authority_approver_authorization", 1)[1].split(
        "# ---------------------------------------------------------------------------", 1
    )[0]
    assert "Depends(_IIS_BASE_ACCESS)" in body
    assert "reconcile_approver_case_capabilities(" in body
    assert "_case_access_or_raise(" not in body


def test_authority_and_plan_decisions_are_case_scoped_not_workspace_approve_elevation():
    source = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(source)

    expected = {
        "decide_authority_package": "_IIS_AUTHORITY_DECIDE",
        "decide_scope_amendment": "_IIS_AUTHORITY_DECIDE",
        "decide_case_workplan": "_IIS_PLAN_DECIDE",
    }
    for function_name, case_capability in expected.items():
        matches = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == function_name
        ]
        assert len(matches) == 1, f"Expected exactly one route function: {function_name}"
        function = matches[0]
        function_source = ast.get_source_segment(source, function)
        dependencies = {
            ast.unparse(default.args[0])
            for default in (
                [None] * (len(function.args.args) - len(function.args.defaults))
                + list(function.args.defaults)
                + list(function.args.kw_defaults)
            )
            if isinstance(default, ast.Call)
            and isinstance(default.func, ast.Name)
            and default.func.id == "Depends"
            and default.args
        }
        assert case_capability in dependencies
        assert "_IIS_BASE_ACCESS" in dependencies
        assert "_IIS_APPROVE_ACTION" not in dependencies
        assert "require_v2_elevated_permission" not in function_source

    authority_decision = ast.get_source_segment(
        source, next(node for node in ast.walk(tree)
                     if isinstance(node, ast.FunctionDef) and node.name == "decide_authority_package")
    )
    scope_decision = ast.get_source_segment(
        source, next(node for node in ast.walk(tree)
                     if isinstance(node, ast.FunctionDef) and node.name == "decide_scope_amendment")
    )
    workplan_decision = ast.get_source_segment(
        source, next(node for node in ast.walk(tree)
                     if isinstance(node, ast.FunctionDef) and node.name == "decide_case_workplan")
    )

    # Authority and scope decisions still invoke the case-level APPROVE policy.
    assert 'action="APPROVE"' in authority_decision
    assert 'action="APPROVE"' in scope_decision
    # Workplan decision remains delegated to the case governance service with
    # the exact investigation, actor, purpose and version.
    assert "CaseGovernancePlanningService(db).decide_workplan(" in workplan_decision

    # Separate workspace approval gates remain available for distinct workflows.
    assert '_IIS_APPROVE_ACTION = require_v2_elevated_permission("iis", "approve")' in source


def test_frontend_uses_governed_reconciliation_endpoint_and_does_not_claim_ready_early():
    api = API.read_text(encoding="utf-8")
    ui = UI.read_text(encoding="utf-8")
    assert "reconcileAuthorityApproverAuthorization" in api
    assert "/authorization/reconcile" in api
    assert "workspace_iis_read_ready" in ui
    assert "approver.decision_grants_ready === true" in ui
    assert "Reconcile case decision authorization" in ui

    # The register must also be rendered in the AUTHORIZED branch. The page uses
    # approved = authorityStatus === "AUTHORIZED", so a copy left only inside
    # the {!approved ? ...} branch is unreachable for this case.
    authorized_branch = ui.split("Initial authority has been approved", 1)[1]
    register_position = authorized_branch.find('title="Independent authority approver register"')
    mandate_position = authorized_branch.find("Current mandate")
    assert register_position >= 0
    assert mandate_position >= 0
    assert register_position < mandate_position
    assert "Reconcile decision grants" in authorized_branch
    assert "Do not grant elevated permissions" in ui


def test_workplan_current_version_pointer_moves_only_on_approval():
    source = (BACKEND / "app" / "services" / "investigation_center_v2" / "services" / "case_governance_planning.py").read_text(encoding="utf-8")
    decide = source.split("def decide_workplan", 1)[1].split("def get_planning_bundle", 1)[0]
    assert 'if decision == "APPROVE":' in decide
    assert "current_workplan_version=:version_number" in decide
    submit = source.split("def submit_workplan", 1)[1].split("def review_workplan", 1)[0]
    assert "current_workplan_version" not in submit


def test_authorized_case_keeps_approver_grant_reconciliation_register_available():
    ui = UI.read_text(encoding="utf-8")
    authority = AUTHORITY.read_text(encoding="utf-8")
    route = ROUTE.read_text(encoding="utf-8")

    # The persisted approver register must remain mounted after authority is approved.
    # Only the initial assignment form is hidden once the case becomes AUTHORIZED.
    assert '{latestMandate ? <div className="space-y-3">' in ui
    assert '{authorityStatus !== "AUTHORIZED" ? <form className=' in ui
    assert 'title="Independent authority approver register"' in ui
    assert 'Reconcile case decision authorization' in ui

    # Keep the reconciliation operation restricted to the already-authorized case,
    # an existing exact APPROVER assignment, and a case manager with MANAGE_CASE.
    reconcile = authority.split("def reconcile_approver_case_capabilities", 1)[1].split(
        "def create_authority_package", 1
    )[0]
    assert 'authority_status' in reconcile
    assert '"AUTHORIZED"' in reconcile
    assert 'action="MANAGE_CASE"' in reconcile
    assert "assignment_id=:assignment_id" in reconcile
    assert "role='APPROVER'" in reconcile

    route_reconcile = route.split("def reconcile_authority_approver_authorization", 1)[1].split(
        "# ---------------------------------------------------------------------------", 1
    )[0]
    assert "Depends(_IIS_BASE_ACCESS)" in route_reconcile
    assert "reconcile_approver_case_capabilities(" in route_reconcile

