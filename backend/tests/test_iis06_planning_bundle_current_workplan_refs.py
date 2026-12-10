from pathlib import Path
import ast


def _method_source():
    root = Path(__file__).resolve().parents[1]
    source_path = root / "app/services/investigation_center_v2/services/case_governance_planning.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    service_class = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "CaseGovernancePlanningService"
    )
    method = next(
        node for node in service_class.body
        if isinstance(node, ast.FunctionDef) and node.name == "get_planning_bundle"
    )
    return ast.get_source_segment(source, method) or ""


def test_planning_bundle_projects_current_approved_workplan_reference_ids_only():
    method = _method_source()
    assert "self.repo.get_current_scope" in method
    assert "self.repo.get_workplan" in method
    assert 'str(workplan.get("status") or "").upper() == "APPROVED"' in method
    assert 'str(workplan.get("scope_version_id") or "") == str(current_scope.get("scope_version_id") or "")' in method
    assert '"question_ids": list(workplan_payload.get("question_ids") or [])' in method
    assert '"hypothesis_ids": list(workplan_payload.get("hypothesis_ids") or [])' in method
    assert '"current_approved_workplan": current_approved_workplan' in method


def test_planning_bundle_does_not_return_full_workplan_payload():
    method = _method_source()
    assert '"workplan_payload_json": workplan_payload' not in method
    assert '"procedures": workplan_payload.get("procedures")' not in method
    assert '"internal_notes"' not in method


def test_planning_bundle_fails_closed_for_missing_or_unapproved_workplan_context():
    method = _method_source()
    assert "current_approved_workplan = None" in method
    assert 'except (KeyError, TypeError, ValueError):' in method
    assert "current_approved_workplan = None" in method.split("except (KeyError, TypeError, ValueError):", 1)[1]


def test_planning_bundle_projects_only_approved_methodology_procedure_fields():
    method = _method_source()
    assert 'for procedure in workplan_payload.get("procedures") or []' in method
    assert '"procedure_code": procedure_code' in method
    assert '"title": procedure_title' in method
    assert '"method": procedure_method' in method
    assert '"methodology_procedures": methodology_procedures' in method
    assert 'procedure.get("owner_assignment_id")' not in method
    assert 'procedure.get("due_at")' not in method
    assert '"workplan_payload_json": workplan_payload' not in method
