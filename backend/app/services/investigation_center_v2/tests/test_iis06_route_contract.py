from pathlib import Path
import ast
PACKAGE=Path(__file__).resolve().parents[1]
APP_ROOT=PACKAGE.parents[1]
ROUTER=APP_ROOT/"api"/"routes"/"investigation_center_v2.py"

def test_iis06_uses_existing_single_router():
    source=ROUTER.read_text(encoding="utf-8")
    assert "InvestigativeAnalysisService" in source
    assert 'tags=["Institutional Investigation Centre V2"]' in source
    assert "institutional_investigation_v2" not in source

def test_iis06_uses_two_layer_authorization():
    source=ROUTER.read_text(encoding="utf-8")
    assert "_IIS_ANALYSIS_READ = _iis_route_access(" in source
    assert "_IIS_ANALYSIS_MANAGE = _iis_route_access(" in source
    assert "_IIS_ANALYSIS_REVIEW = _iis_route_access(" in source
    assert "require_v2_capability(INVESTIGATION_ANALYSIS_READ)" in source
    assert "require_v2_capability(INVESTIGATION_ANALYSIS_MANAGE)" in source
    assert "require_v2_capability(INVESTIGATION_ANALYSIS_REVIEW)" in source
    assert "FEATURE_IIS_ADVANCED_ANALYSIS" in source
    service=(PACKAGE/"services"/"investigative_analysis.py").read_text(encoding="utf-8")
    assert 'action="READ_ANALYSIS"' in service and 'action="MANAGE_ANALYSIS"' in service and 'action="REVIEW_ANALYSIS"' in service

def test_iis06_has_expected_route_count():
    tree=ast.parse(ROUTER.read_text(encoding="utf-8"))
    count=sum(1 for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and any(isinstance(d,ast.Call) and isinstance(d.func,ast.Attribute) and isinstance(d.func.value,ast.Name) and d.func.value.id=="router" for d in n.decorator_list))
    assert count==145
