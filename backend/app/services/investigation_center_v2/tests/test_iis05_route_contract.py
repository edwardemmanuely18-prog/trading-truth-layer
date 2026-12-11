from pathlib import Path
import ast

PACKAGE = Path(__file__).resolve().parents[1]
APP_ROOT = PACKAGE.parents[1]
ROUTER = APP_ROOT / "api" / "routes" / "investigation_center_v2.py"


def test_iis05_uses_the_existing_single_router_file():
    source = ROUTER.read_text(encoding="utf-8")
    assert "TemporalReconstructionService" in source
    assert 'tags=["Institutional Investigation Centre V2"]' in source
    assert "institutional_investigation_v2" not in source


def test_iis05_registers_timeline_temporal_record_and_window_routes():
    source = ROUTER.read_text(encoding="utf-8")
    assert '/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/timeline' in source
    assert '/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/temporal/records' in source
    assert '/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/temporal/records/{temporal_record_id}/windows' in source


def test_iis05_registers_strategy_reconstruction_and_replay_routes():
    source = ROUTER.read_text(encoding="utf-8")
    assert '/temporal/strategy-lifecycle' in source
    assert '/temporal/records/{temporal_record_id}/reconstructions' in source
    assert '/temporal/replays' in source
    assert '/temporal/replays/{replay_id}' in source


def test_temporal_routes_use_separate_workspace_and_case_capability_gates():
    source = ROUTER.read_text(encoding="utf-8")
    assert "_IIS_TEMPORAL_READ = _iis_route_access(" in source
    assert "_IIS_TEMPORAL_MANAGE = _iis_route_access(" in source
    assert "_IIS_TEMPORAL_RECONSTRUCT = _iis_route_access(" in source
    assert "require_v2_capability(INVESTIGATION_TEMPORAL_READ)" in source
    assert "require_v2_capability(INVESTIGATION_TEMPORAL_MANAGE)" in source
    assert "require_v2_capability(INVESTIGATION_TEMPORAL_RECONSTRUCT)" in source
    assert "FEATURE_IIS_ADVANCED_ANALYSIS" in source
    service = PACKAGE / "services" / "temporal_reconstruction.py"
    assert service.exists()
    service_source = service.read_text(encoding="utf-8")
    assert 'action="READ_TEMPORAL"' in service_source
    assert 'action="MANAGE_TEMPORAL"' in service_source
    assert 'action="RECONSTRUCT_TEMPORAL"' in service_source


def test_single_iis_router_has_expected_current_gate_route_count():
    tree = ast.parse(ROUTER.read_text(encoding="utf-8"))
    route_count = sum(1 for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and any(
        isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and
        isinstance(dec.func.value, ast.Name) and dec.func.value.id == "router"
        for dec in node.decorator_list))
    assert route_count == 145
