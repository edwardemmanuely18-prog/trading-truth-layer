import ast
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ROUTER=ROOT.parents[2]/"app"/"api"/"routes"/"investigation_center_v2.py"
def operations():
 tree=ast.parse(ROUTER.read_text(encoding="utf-8")); out=[]
 for n in ast.walk(tree):
  if isinstance(n,ast.FunctionDef):
   for d in n.decorator_list:
    if isinstance(d,ast.Call) and isinstance(d.func,ast.Attribute) and isinstance(d.func.value,ast.Name) and d.func.value.id=="router" and d.args and isinstance(d.args[0],ast.Constant): out.append((d.func.attr.lower(),str(d.args[0].value),n.name))
 return out

def test_six_distribution_operations_are_registered_on_the_current_155_operation_router():
 r=operations(); names={x[2] for x in r}
 assert len(r)==155
 assert {"request_iis_investigation_report_distribution","list_iis_investigation_report_distributions","get_iis_investigation_report_distribution","decide_iis_investigation_report_distribution","record_iis_investigation_report_distribution_handoff","revoke_iis_investigation_report_distribution"} <= names

def test_distribution_routes_use_existing_report_capabilities_and_purpose_header():
 source=ROUTER.read_text(encoding="utf-8")
 for fn in ("request_iis_investigation_report_distribution","list_iis_investigation_report_distributions","get_iis_investigation_report_distribution","decide_iis_investigation_report_distribution","record_iis_investigation_report_distribution_handoff","revoke_iis_investigation_report_distribution"):
  n=next(x for x in ast.walk(ast.parse(source)) if isinstance(x,ast.FunctionDef) and x.name==fn)
  seg=ast.get_source_segment(source,n)
  assert 'alias="X-IIS-Access-Purpose"' in seg
  assert "Depends(_IIS_REPORT_" in seg
 assert "ReportDistributionService" in source
 assert "institutional_investigation_v2" not in source
