from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from app.services.workspace_settings_v2.service import build_settings_overview


BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
PAGE = REPO / "frontend/src/components/settings-v2/WorkspaceSettingsV2Page.tsx"
PANEL = REPO / "frontend/src/components/settings-v2/WorkspaceLifecyclePanel.tsx"
API = REPO / "frontend/src/lib/workspace-settings-v2-api.ts"
SETTINGS_SERVICE = BACKEND / "app/services/workspace_settings_v2/service.py"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def test_settings_v2_renders_lifecycle_panel_inside_existing_lifecycle_section():
    page = _read(PAGE)
    assert 'import WorkspaceLifecyclePanel from "./WorkspaceLifecyclePanel";' in page
    assert 'activeSection === "lifecycle" && workspaceId' in page
    assert "<WorkspaceLifecyclePanel" in page
    assert 'activeSection !== "lifecycle" && getImplementationStatus' in page
    assert "Workspace lifecycle" in page


def test_lifecycle_api_client_reuses_existing_canonical_routes():
    api = _read(API)
    expected = (
        "/workspaces/${workspaceId}/lifecycle",
        "/workspaces/${workspaceId}/lifecycle/events",
        "/workspaces/${workspaceId}/lifecycle/requests",
        "/assess",
        "/approve",
        "/reject",
        "/execute",
    )
    for route in expected:
        assert route in api
    assert "workspace.lifecycle" not in api  # no new API namespace or parallel route family


def test_request_submission_is_versioned_idempotent_and_state_scoped():
    panel = _read(PANEL)
    assert "expected_state_version: status.state_version" in panel
    assert "idempotency_key: crypto.randomUUID()" in panel
    assert 'ACTIVE: ["SUSPEND", "QUARANTINE"]' in panel
    assert 'SUSPENDED: ["RESTORE", "DISPOSITION"]' in panel
    assert 'DECOMMISSIONED: []' in panel


def test_disposition_is_never_exposed_from_an_active_workspace_and_approval_requires_ready():
    panel = _read(PANEL)
    assert 'ACTIVE: ["SUSPEND", "QUARANTINE"]' in panel
    assert 'const canApprove = selectedRequest?.status === "ASSESSED" && assessment?.outcome === "READY";' in panel
    assert 'selectedRequest.request_type === "DISPOSITION" && assessment?.outcome !== "READY"' in panel
    assert 'request_type === "DISPOSITION" && selectedRequest.status === "REVIEW_REQUIRED"' in panel


def test_controls_are_server_authoritative_and_preservation_boundaries_are_visible():
    panel = _read(PANEL)
    assert "The backend enforces requester / approver / executor separation" in panel
    assert "No workspace records or memberships are deleted" in panel
    assert "No archive execution, hard delete, cascade" in panel
    assert "Billing V2 / Entitlements V2 mutation is performed" in panel
    assert 'method: "DELETE"' not in panel
    assert "/delete" not in panel.lower()


def test_settings_service_reports_lifecycle_as_operational_while_enforcing_decommission_safety_gates():
    service = _read(SETTINGS_SERVICE)
    assert '"workspace_lifecycle": "operational"' in service
    assert '"workspace_lifecycle": "controlled_operations_with_decommission_safety_gates"' in service



def test_internal_reason_and_event_codes_are_humanized_only_at_the_display_boundary():
    panel = _read(PANEL)
    assert "function formatLifecycleCode(" in panel
    assert "function toCanonicalReasonCode(" in panel
    assert "formatLifecycleCode(status.last_reason_code)" in panel
    assert "formatLifecycleCode(event.event_type)" in panel
    assert "formatLifecycleCode(event.reason_code)" in panel
    assert 'value={formatLifecycleCode(requestDraft.reason_code, "")}' in panel
    assert "reason_code: toCanonicalReasonCode(requestDraft.reason_code)" in panel
    assert "OPERATOR_REQUEST" in panel  # canonical internal default remains unchanged
    assert "value={requestDraft.reason_code}" not in panel
    assert "event.reason_code}" not in panel


def test_assessment_evidence_keys_and_enum_values_are_humanized_for_display():
    panel = _read(PANEL)
    assert "function formatAssessmentEvidenceForDisplay(value: unknown)" in panel
    assert "formatLifecycleCode(key)" in panel
    assert "formatLifecycleDisplayText(value)" in panel
    assert "JSON.stringify(formatAssessmentEvidenceForDisplay(parseAssessmentDetails(assessment.details_json)), null, 2)" in panel


def test_lifecycle_panel_is_recreated_for_each_selected_workspace():
    page = _read(PAGE)
    panel = _read(PANEL)
    assert "key={workspaceId}" in page
    assert "workspaceId={workspaceId}" in page
    assert "getWorkspaceLifecycleStatus(workspaceId)" in panel
    assert "getWorkspaceLifecycleEvents(workspaceId)" in panel
    assert "getWorkspaceLifecycleRequests(workspaceId)" in panel
    assert "getWorkspaceLifecycleRequest(workspaceId, requestId)" in panel
    assert "workspaceId = 2" not in panel
    assert "workspace_id = 2" not in panel

def test_lifecycle_maturity_is_workspace_agnostic_and_keeps_per_workspace_safety_gates():
    now = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    for workspace_id in (1, 2, 3, 13, 101):
        overview = build_settings_overview(
            SimpleNamespace(
                id=workspace_id,
                name=f"Workspace {workspace_id}",
                description=None,
                created_at=now,
                updated_at=now,
            ),
            None,
            can_manage_identity=True,
        )
        assert overview["workspace"]["workspace_id"] == workspace_id
        assert overview["implementation_status"]["workspace_lifecycle"] == "operational"
        assert overview["configuration"]["workspace_lifecycle"] == (
            "controlled_operations_with_decommission_safety_gates"
        )

