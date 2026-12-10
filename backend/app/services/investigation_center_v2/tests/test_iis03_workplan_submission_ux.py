from pathlib import Path


def test_planning_bundle_projects_only_current_actors_workplan_eligibility():
    service = Path(__file__).parents[1] / "services" / "case_governance_planning.py"
    source = service.read_text(encoding="utf-8")
    method = source.split("def get_planning_bundle", 1)[1].split("__all__", 1)[0]

    assert 'principal_id=str(actor_id), action="UPDATE"' in method
    assert 'principal_id=str(actor_id), action="REVIEW_WORKPLAN"' in method
    assert 'principal_id=str(actor_id), action="APPROVE"' in method
    assert '"actor_workplan_eligibility": actor_workplan_eligibility' in method
    assert "UI-only eligibility projection" in method
    assert "mutation endpoints repeat" in method
    assert '"actor_id": actor_id' not in method
    assert '"principal_id": str(actor_id)' not in method


def test_workplan_submission_guidance_is_role_aware_and_conflict_reconciles_register():
    frontend = Path(__file__).parents[5] / "frontend" / "src" / "components" / "institutional-investigation-v2" / "authority" / "AuthorityPlanningWorkbench.tsx"
    source = frontend.read_text(encoding="utf-8")

    assert "actor_workplan_eligibility?.can_submit === true" in source
    assert "actor_workplan_eligibility?.can_review === true" in source
    assert "actor_workplan_eligibility?.can_approve === true" in source
    assert "Workspace ownership alone does not grant case-level submission authority." in source
    assert "active Case Lead, Case Manager or Investigator" in source
    assert "The case-team assignment register could not be loaded" in source
    assert "No active independent reviewer assignment is currently listed" in source
    assert "No active Approver assignment is currently listed" in source
    assert "APPROVER is not assigned through ordinary Governance & Access" in source
    assert "workplanSubmitInFlightRef.current.size > 0" in source
    assert "getPlanningBundle(apiContext)" in source
    assert "current status" in source or "already submitted" in source.lower()
    assert "no duplicate submission was made" in source.lower()
    assert 'status === "DRAFT" && actorCanSubmitWorkplans' in source
    assert 'status === "SUBMITTED" && actorCanReviewWorkplans' in source
    assert 'status === "REVIEWED" && actorCanApproveWorkplans' in source
    submit_handler = source.split("async function submitWorkplanVersion", 1)[1].split("function applyScopeDecisionResult", 1)[0]
    assert "catch (submitError)" in submit_handler
    assert "reconcileWorkplanSubmission(version, false, submitError)" in submit_handler


def test_workplan_eligibility_projection_is_non_authoritative_and_backend_still_revalidates():
    service = Path(__file__).parents[1] / "services" / "case_governance_planning.py"
    source = service.read_text(encoding="utf-8")
    method = source.split("def get_planning_bundle", 1)[1].split("__all__", 1)[0]

    assert "case_action_is_permitted" in method
    assert '"can_submit"' in method and 'action="UPDATE"' in method
    assert '"can_review"' in method and 'action="REVIEW_WORKPLAN"' in method
    assert '"can_approve"' in method and 'action="APPROVE"' in method
    # The true submit/review/approve methods retain transactional enforcement.
    submit = source.split("def submit_workplan", 1)[1].split("def review_workplan", 1)[0]
    review = source.split("def review_workplan", 1)[1].split("def decide_workplan", 1)[0]
    decide = source.split("def decide_workplan", 1)[1].split("def get_planning_bundle", 1)[0]
    assert 'action="UPDATE"' in submit
    assert 'action="REVIEW_WORKPLAN"' in review
    assert 'action="APPROVE"' in decide
    assert "require_status(plan[\"status\"], \"DRAFT\", \"Submit\")" in submit
    assert "validate_reviewer_independence" in review
    assert "validate_approver_independence" in decide


def test_conflict_dependency_is_declared_before_route_use():
    route = Path(__file__).parents[3] / "api" / "routes" / "investigation_center_v2.py"
    source = route.read_text(encoding="utf-8")
    declaration = source.find("_IIS_CONFLICT_DECLARE =")
    usage = source.find("Depends(_IIS_CONFLICT_DECLARE)")
    assert declaration >= 0
    assert usage > declaration


def test_workplan_mutation_routes_keep_authorization_v2_guards():
    route = Path(__file__).parents[3] / "api" / "routes" / "investigation_center_v2.py"
    source = route.read_text(encoding="utf-8")
    submit = source.split("def submit_case_workplan", 1)[1].split("def review_case_workplan", 1)[0]
    review = source.split("def review_case_workplan", 1)[1].split("def decide_case_workplan", 1)[0]
    decide = source.split("def decide_case_workplan", 1)[1].split("# ---------------------------------------------------------------------------", 1)[0]
    assert "Depends(_IIS_BASE_ACCESS)" in submit
    assert "Depends(_IIS_PLAN_REVIEW)" in review
    assert "Depends(_IIS_PLAN_DECIDE)" in decide
