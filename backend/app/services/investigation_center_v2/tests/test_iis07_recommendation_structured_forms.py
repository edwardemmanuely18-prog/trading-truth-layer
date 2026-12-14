from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[5]


def _page_source() -> str:
    path = (
        _repo_root()
        / "frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2"
        / "cases/[investigationId]/recommendations-actions/page.tsx"
    )
    return path.read_text(encoding="utf-8")


def _workbench_source() -> str:
    path = (
        _repo_root()
        / "frontend/src/components/institutional-investigation-v2/operations"
        / "IISOperationalWorkbench.tsx"
    )
    return path.read_text(encoding="utf-8")


def test_recommendation_references_come_from_authorized_case_registers():
    source = _page_source()
    assert 'api.listFindings(context)' in source
    assert 'api.getPlanningBundle(context)' in source
    assert 'api.listAssignments(context)' in source
    assert 'status === "APPROVED"' in source
    assert 'scopeNumber === currentScope' in source
    assert 'workplan.amendment_seed' in source
    assert 'workplanObjectives(context.datasets).includes(objective)' in source


def test_recommendation_payload_uses_exact_references_and_ttl_context():
    source = _page_source()
    assert 'finding_reference: findingReference' in source
    assert 'workplan_reference: workplanReference' in source
    assert 'objective_text: objectiveText' in source
    assert 'investigation_id: normalizeCasePathId(caseContext.investigationId)' in source
    assert 'scope_version_id: scopeVersionId' in source
    assert 'scope_version_number: scopeVersionNumber' in source
    assert 'recommendation_version: revision ? Number(selectedRecommendation.current_version || 0) + 1 : 1' in source
    assert 'supersedes_version: revision ? Number(selectedRecommendation.current_version || 0) : null' in source
    assert 'recommendation_id: recommendationId' in source
    assert 'iis-recommendation:${token}' in source
    assert 'createRecommendationIdentity(context.idempotencyKey)' in source


def test_recommendation_create_and_revision_share_one_structured_operation():
    source = _page_source()
    assert 'id: "create-revise-recommendation"' in source
    assert 'fields: recommendationManagementFields()' in source
    assert 'api.createRecommendation(context, body)' in source
    assert 'api.reviseRecommendation(context, asText(body.recommendation_id), body)' in source
    assert 'api.getRecommendation(context, recommendationId)' in source
    assert 'recommendationId' in source and 'target: "path"' in source


def test_action_plan_is_structured_and_binds_an_exact_active_owner_assignment():
    source = _page_source()
    for field in (
        'action_rationale', 'required_outcome', 'responsible_party',
        'owner_assignment_id', 'dependency_action_ids', 'acceptance_criteria',
        'milestone_code', 'milestone_1_due_at', 'milestone_1_acceptance_criteria',
    ):
        assert field in source
    assert 'party_type: "INTERNAL_USER"' in source
    assert 'owner_assignment_id: assignmentId' in source
    assert 'findAssignment(datasets, assignmentId)' in source
    assert 'Milestone due dates must be in chronological order.' in source
    assert 'The overall action-plan due date must be on or after every milestone due date.' in source


def test_conditional_milestone_and_response_fields_are_not_sent_when_hidden():
    source = _workbench_source()
    assert 'if (field.visibleWhen && !field.visibleWhen(fieldContext)) continue;' in source
    assert 'if (field.visibleWhen && !field.visibleWhen(context)) return null;' in source
    page = _page_source()
    assert 'decision).toUpperCase() === "MODIFY"' in page
    assert 'decision).toUpperCase() === "DEFER"' in page
    assert 'decision).toUpperCase() === "REFER"' in page


def test_management_response_uses_only_submitted_recommendations_and_documented_authority():
    source = _page_source()
    assert 'recommendationOptions(context.datasets, "SUBMITTED")' in source
    assert 'MANAGEMENT_DECISIONS = ["ACCEPT", "REJECT", "MODIFY", "DEFER", "REFER"]' in source
    assert 'authorization_reference: requiredText(values.authorization_reference, "Management authority reference", 8)' in source
    assert 'Select an active Case Manager assignment belonging to the signed-in responding user.' in source
    assert 'api.recordManagementResponse(context, ids.recommendationId, body)' in source


def test_system_context_and_idempotency_are_not_manual_form_fields():
    source = _page_source()
    assert 'idempotency_key: context.idempotencyKey' in source
    assert 'investigation_id: normalizeCasePathId(caseContext.investigationId)' in source
    assert 'scope_version_id: scopeVersionId' in source
    assert 'recommendation_id: recommendationId' in source
    assert 'recommendation_version' not in [line.strip() for line in source.splitlines() if 'label:' in line]


def test_recommendation_and_response_operations_are_grouped_without_backend_mutations():
    source = _page_source()
    assert source.count('group: "Recommendation management"') == 3
    assert source.count('group: "Corrective-action management"') == 3
    assert source.count('group: "Evidence, validation & resolution"') == 4
    assert 'fullWidthDatasets' in source
    assert 'collapsibleDatasets' in source
    # The existing action APIs remain available until their structured Batch 3 replacement.
    for method in (
        'createRecommendation', 'getRecommendation', 'reviseRecommendation',
        'submitRecommendation', 'recordManagementResponse', 'getAction',
        'updateActionStatus', 'reviseActionPlan', 'getActionCompletionHistory',
        'submitActionCompletionEvidence', 'validateActionCompletionEvidence',
        'assessActionIssueResolution',
    ):
        assert f'api.{method}(' in source
