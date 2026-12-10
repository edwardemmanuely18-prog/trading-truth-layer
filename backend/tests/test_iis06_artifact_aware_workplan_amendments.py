from pathlib import Path
import ast

# Load the two pure contract modules directly. The collector may omit optional
# application dependencies from neighboring IIS domains; these tests do not
# need to import the entire application package tree.
_ROOT = Path(__file__).resolve().parents[1]
_TYPE_SOURCE = (_ROOT / "app/services/investigation_center_v2/contracts/derived_artifact_types.py").read_text(encoding="utf-8")
_TYPE_NS = {"__name__": "iis_derived_artifact_types_under_test"}
exec(compile(_TYPE_SOURCE, "derived_artifact_types.py", "exec"), _TYPE_NS)
DERIVED_ARTIFACT_TYPE_CATALOG = _TYPE_NS["DERIVED_ARTIFACT_TYPE_CATALOG"]
normalize_derived_artifact_type = _TYPE_NS["normalize_derived_artifact_type"]
normalize_supported_artifact_types = _TYPE_NS["normalize_supported_artifact_types"]
procedure_supports_artifact_type = _TYPE_NS["procedure_supports_artifact_type"]

_PLANNING_SOURCE = (_ROOT / "app/services/investigation_center_v2/contracts/planning.py").read_text(encoding="utf-8")
_PLANNING_SOURCE = "\n".join(line for line in _PLANNING_SOURCE.splitlines() if "from app.services.investigation_center_v2.contracts.derived_artifact_types import" not in line)
_PLANNING_NS = {"__name__": "iis_planning_contract_under_test", "normalize_supported_artifact_types": normalize_supported_artifact_types}
exec(compile(_PLANNING_SOURCE, "planning.py", "exec"), _PLANNING_NS)
PlanningValidationError = _PLANNING_NS["PlanningValidationError"]
normalize_workplan = _PLANNING_NS["normalize_workplan"]


def _valid_plan(procedure_overrides=None):
    procedure = {
        "title": "Balance and position reconciliation",
        "method": "Compare only compatible entity, period and valuation-basis records.",
        "permitted_activity": "Analyze approved evidence and prepare investigative outputs",
        "question_ids": ["question-001"],
        "hypothesis_ids": [],
        "evidence_needs": ["Registered Balance and Position source records"],
        "expected_output": "Traceable reconciliation report and discrepancy schedule",
        "owner_assignment_id": "iis-assignment:owner-001",
        "due_at": "2026-12-01T12:00:00+03:00",
        "dependencies": [],
        "sequence": 1,
        **(procedure_overrides or {}),
    }
    return {
        "title": "Current approved investigation workplan",
        "rationale": "Create an immutable successor workplan with an additional controlled analytical procedure.",
        "objectives": ["Investigate the approved scope objective exactly as authorized."],
        "assumptions": ["Source records are reviewed at their registered versions."],
        "exclusions": ["No unsupported conclusions are inferred."],
        "question_ids": ["question-001"],
        "hypothesis_ids": [],
        "hypothesis_mode": "NOT_REQUIRED",
        "hypothesis_rationale": "The workplan uses direct source reconciliation and does not require a separate explanatory hypothesis.",
        "procedures": [procedure],
        "milestones": [{
            "title": "Complete source reconciliation",
            "description": "Complete the planned comparison and document supported differences.",
            "owner_assignment_id": "iis-assignment:owner-001",
            "due_at": "2026-12-01T12:00:00+03:00",
            "acceptance_criteria": ["Evidence versions and material limitations are recorded."],
            "dependencies": [],
            "sequence": 1,
        }],
    }


def test_artifact_catalog_covers_multiple_output_families_not_only_balance_or_position():
    categories = {item["category"] for item in DERIVED_ARTIFACT_TYPE_CATALOG}
    codes = {item["code"] for item in DERIVED_ARTIFACT_TYPE_CATALOG}
    assert len(codes) >= 25
    assert {"Analytical reports", "Evidence compilations", "Data derivatives", "Redacted derivatives", "Technical and forensic outputs", "Visualizations and models"}.issubset(categories)
    assert {"RECONCILIATION_REPORT", "EVIDENCE_BUNDLE", "NORMALIZED_DATASET", "REDACTED_DOCUMENT", "DIGITAL_FORENSIC_IMAGE", "TIMELINE_VISUALIZATION", "AUTHORITY_VALIDATION_REPORT", "CONTROL_TEST_REPORT", "GOVERNANCE_ASSURANCE_REPORT", "AUDIT_TRAIL_EXPORT", "EXECUTION_MANIFEST"}.issubset(codes)


def test_artifact_type_normalization_is_catalog_controlled_and_stable():
    assert normalize_derived_artifact_type("reconciliation_report") == "RECONCILIATION_REPORT"
    assert normalize_supported_artifact_types(["RECONCILIATION_REPORT", "EVIDENCE_BUNDLE"]) == ["RECONCILIATION_REPORT", "EVIDENCE_BUNDLE"]
    try:
        normalize_derived_artifact_type("SOME_UNREGISTERED_OUTPUT")
    except ValueError as exc:
        assert "catalogue" in str(exc)
    else:
        raise AssertionError("Unregistered artifact type must fail closed")


def test_workplan_procedure_persists_multiple_supported_artifact_types():
    plan = normalize_workplan(_valid_plan({"supported_artifact_types": ["RECONCILIATION_REPORT", "RECONCILED_DATASET"]}))
    assert plan["procedures"][0]["supported_artifact_types"] == ["RECONCILIATION_REPORT", "RECONCILED_DATASET"]
    procedure = plan["procedures"][0]
    assert procedure_supports_artifact_type(procedure, "RECONCILIATION_REPORT")
    assert procedure_supports_artifact_type(procedure, "RECONCILED_DATASET")
    assert not procedure_supports_artifact_type(procedure, "EVIDENCE_BUNDLE")


def test_legacy_workplan_procedure_without_artifact_types_remains_valid_but_supports_none():
    plan = normalize_workplan(_valid_plan())
    procedure = plan["procedures"][0]
    assert procedure["supported_artifact_types"] == []
    assert not procedure_supports_artifact_type(procedure, "RECONCILIATION_REPORT")


def test_workplan_rejects_duplicate_or_unknown_supported_artifact_types():
    for values in (["RECONCILIATION_REPORT", "RECONCILIATION_REPORT"], ["UNREGISTERED_OUTPUT"]):
        try:
            normalize_workplan(_valid_plan({"supported_artifact_types": values}))
        except PlanningValidationError as exc:
            assert "supported_artifact_types" in str(exc)
        else:
            raise AssertionError(f"Invalid output type declaration accepted: {values}")


def _source(root: Path, relative: str) -> str:
    return (root / relative).read_text(encoding="utf-8")


def test_planning_bundle_exposes_successor_seed_only_to_case_update_eligible_actor():
    root = Path(__file__).resolve().parents[1]
    source = _source(root, "app/services/investigation_center_v2/services/case_governance_planning.py")
    tree = ast.parse(source)
    service = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "CaseGovernancePlanningService")
    method = next(node for node in service.body if isinstance(node, ast.FunctionDef) and node.name == "get_planning_bundle")
    method_source = ast.get_source_segment(source, method) or ""
    assert '"can_create_successor": case_action_is_permitted(' in method_source
    assert 'action="UPDATE"' in method_source
    assert 'if actor_workplan_eligibility["can_create_successor"]:' in method_source
    assert 'current_approved_workplan["amendment_seed"]' in method_source
    assert '"rationale"' not in method_source.split('current_approved_workplan["amendment_seed"] = {', 1)[1].split('\n                        }', 1)[0]
    assert '"supported_artifact_types": list(procedure.get("supported_artifact_types") or [])' in method_source
    assert '"supported_artifact_types": list(item.get("supported_artifact_types") or [])' in method_source
    assert '"owner_assignment_id": str(item.get("owner_assignment_id") or "")' in method_source
    assert '"milestones": [' in method_source
    assert '"procedures": [' in method_source


def test_derived_artifact_methodology_resolution_checks_procedure_output_compatibility():
    root = Path(__file__).resolve().parents[1]
    source = _source(root, "app/services/investigation_center_v2/services/evidence_coordination.py")
    assert "p.workplan_payload_json" in source
    assert "WORKPAPER_PROCEDURE_DOES_NOT_SUPPORT_ARTIFACT_TYPE" in source
    assert 'procedure.get("supported_artifact_types")' in source
    assert 'normalized_artifact_type in {str(value).strip().upper() for value in supported}' in source
    assert 'methodology_version.startswith(expected_prefix)' in source
    assert 'str(item.get("procedure_code") or "") == procedure_code' in source
    assert '"supported_artifact_type": normalized_artifact_type' in source


def test_derived_artifact_context_route_accepts_output_type_without_adding_new_route():
    root = Path(__file__).resolve().parents[1]
    source = _source(root, "app/api/routes/investigation_center_v2.py")
    start = source.index('def get_derived_artifact_registration_context(')
    end = source.index('\n\n@router.', start)
    block = source[start:end]
    assert 'artifact_type: str | None = Query(default=None, max_length=96)' in block
    assert 'input_evidence_link_ids=input_evidence_link_ids, artifact_type=artifact_type' in block
    assert 'Depends(_IIS_EVIDENCE_MANAGE)' in block


def test_frontend_and_backend_derived_artifact_catalogues_remain_identical():
    root = Path(__file__).resolve().parents[2]
    frontend_source = (root / "frontend/src/components/institutional-investigation-v2/shared/derivedArtifactTypes.ts").read_text(encoding="utf-8")
    import re
    frontend_codes = set(re.findall(r'value: \"([A-Z0-9_]+)\"', frontend_source))
    backend_codes = {item["code"] for item in DERIVED_ARTIFACT_TYPE_CATALOG}
    assert frontend_codes == backend_codes
