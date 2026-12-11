import ast
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ROUTER=ROOT.parents[2]/"app"/"api"/"routes"/"investigation_center_v2.py"
def _routes():
    tree=ast.parse(ROUTER.read_text(encoding="utf-8"))
    out=[]
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and isinstance(dec.func.value, ast.Name) and dec.func.value.id=="router" and dec.args and isinstance(dec.args[0],ast.Constant):
                    out.append((dec.func.attr.lower(),str(dec.args[0].value),node.name))
    return out
def test_four_disclosure_operations_are_on_the_existing_router():
    routes=_routes()
    names={x[2] for x in routes}
    assert {"create_iis_investigation_report_disclosure","list_iis_investigation_report_disclosures","get_iis_investigation_report_disclosure","verify_iis_investigation_report_disclosure"} <= names
    assert len(routes)==145
def test_every_disclosure_endpoint_requires_purpose_and_read_or_manage_capability():
    source=ROUTER.read_text(encoding="utf-8")
    for fn in ("create_iis_investigation_report_disclosure","list_iis_investigation_report_disclosures","get_iis_investigation_report_disclosure","verify_iis_investigation_report_disclosure"):
        node=next(n for n in ast.walk(ast.parse(source)) if isinstance(n,ast.FunctionDef) and n.name==fn)
        segment=ast.get_source_segment(source,node)
        assert 'alias="X-IIS-Access-Purpose"' in segment
        assert "Depends(_IIS_REPORT_" in segment
    assert "publication_authorized" not in source[source.index("def create_iis_investigation_report_disclosure"): ]
