from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[2]
SERVICE = ROOT / "app/services/data_governance_v2/legal_holds.py"
MIGRATION = ROOT / "app/services/data_governance_v2/sql/011_dg08_legal_hold_preservation_governance_apply.sql"
ROUTES = ROOT / "app/api/routes/workspace_settings_v2.py"
INVENTORY = ROOT / "app/services/authorization_v2/route_policy_inventory.json"
EVALUATOR = ROOT / "app/services/data_governance_v2/retention_evaluation.py"
FRONTEND = ROOT.parent / "frontend/src/components/settings-v2/LegalHoldRegister.tsx"


def test_dg08_migration_is_workspace_scoped_and_immutable():
    sql = MIGRATION.read_text()
    lifecycle = (ROOT / "app/services/data_governance_v2/sql/012_dg08_legal_hold_lifecycle_guards.sql").read_text()
    assert "FORCE ROW LEVEL SECURITY" in sql
    assert "ttl_dg_legal_hold_events_v2" in sql
    assert "BEFORE UPDATE OR DELETE" in sql
    assert "BEFORE TRUNCATE" in sql
    assert "ON DELETE RESTRICT" in sql
    assert "GRANT SELECT,INSERT ON TABLE public.ttl_dg_legal_hold_events_v2" in sql
    assert "non-contiguous ledger sequence" in lifecycle
    assert "event digest verification failed" in lifecycle
    assert "invalid transition or actor separation" in lifecycle


def test_hold_lifecycle_requires_independent_actors_and_separate_release():
    source = SERVICE.read_text()
    assert "actor_user_id==author" in source
    assert "actor_user_id in {author,int(row[\"submitted_by_user_id\"])}" in source
    assert "actor_user_id in {author,int(row[\"submitted_by_user_id\"]),int(row[\"approved_by_user_id\"])}" in source
    assert 'action=="request_release"' in source and 'action=="release"' in source
    assert "No automatic" not in source


def test_dg07_evaluation_exposes_holds_without_mutating_history():
    source = EVALUATOR.read_text()
    assert "active_hold_matches(" in source
    assert '"active_legal_hold": bool(matching_holds)' in source
    assert "ttl_dg_retention_evaluations_v2" in source


def test_all_legal_hold_routes_are_registered_in_authorization_inventory():
    inventory = json.loads(INVENTORY.read_text())
    routes = {route["route_id"] for route in inventory["routes"]}
    expected = {
        "GET|/api/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds|app.api.routes.workspace_settings_v2.read_workspace_legal_holds",
        "POST|/api/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds|app.api.routes.workspace_settings_v2.post_workspace_legal_hold",
        "GET|/api/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}|app.api.routes.workspace_settings_v2.read_workspace_legal_hold",
        "POST|/api/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/submit|app.api.routes.workspace_settings_v2.submit_workspace_legal_hold",
        "POST|/api/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/approve|app.api.routes.workspace_settings_v2.approve_workspace_legal_hold",
        "POST|/api/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/activate|app.api.routes.workspace_settings_v2.activate_workspace_legal_hold",
        "POST|/api/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/request-release|app.api.routes.workspace_settings_v2.request_workspace_legal_hold_release",
        "POST|/api/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/release|app.api.routes.workspace_settings_v2.release_workspace_legal_hold",
        "POST|/api/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/acknowledgements|app.api.routes.workspace_settings_v2.acknowledge_workspace_legal_hold",
    }
    assert expected <= routes


def test_legal_hold_register_is_mounted_in_settings_panel():
    panel = (ROOT.parent / "frontend/src/components/settings-v2/DataGovernancePanel.tsx").read_text()
    assert 'import LegalHoldRegister from "./LegalHoldRegister"' in panel
    assert "<LegalHoldRegister workspaceId={workspaceId} />" in panel
    assert FRONTEND.exists()
