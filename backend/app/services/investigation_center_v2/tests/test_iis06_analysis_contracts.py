from __future__ import annotations
import ast
import os
from pathlib import Path
import pytest
from app.services.investigation_center_v2.contracts.analysis import (
    AnalysisValidationError, ANALYTICAL_VIEWS, normalize_workpaper,
    normalize_discrepancy, normalize_hypothesis_examination,
    normalize_output_reference, safe_ucs_output_references,
)
from app.services.investigation_center_v2.domain.analysis import require_analysis_ready, require_view
from app.services.investigation_center_v2.policies.analysis_policy import require_review_separation, AnalysisPolicyConflict


def base_workpaper(**extra):
    value = {"analysis_code":"AN-01","view_code":"OUTCOMES","title":"Outcome reconciliation workpaper",
      "objective":"Compare source-anchored outcome observations across the approved scope.",
      "methodology_name":"Cross-source reconciliation","methodology_version":"1.0",
      "evidence_link_ids":["ev-001"],"idempotency_key":"analysis-key-0001"}
    value.update(extra); return value


def test_six_blueprint_views_are_exactly_registered():
    assert ANALYTICAL_VIEWS == {"MARKET_ENVIRONMENT","STRATEGY_PORTFOLIO_EXPOSURES","FINANCING_LIQUIDITY","OBSERVED_EVENTS","OUTCOMES","EVIDENCE_CLAIM_CONTEXT"}

@pytest.mark.parametrize("view", sorted(ANALYTICAL_VIEWS))
def test_workpaper_accepts_each_analytical_view(view):
    assert normalize_workpaper(base_workpaper(view_code=view))["view_code"] == view

def test_claim_linked_workpaper_requires_exact_composite_snapshot():
    with pytest.raises(AnalysisValidationError): normalize_workpaper(base_workpaper(claim_id=9,claim_version=2))

def test_claim_version_without_claim_id_is_rejected():
    with pytest.raises(AnalysisValidationError): normalize_workpaper(base_workpaper(claim_version=2))

def test_workpaper_requires_governed_input_reference():
    with pytest.raises(AnalysisValidationError): normalize_workpaper(base_workpaper(evidence_link_ids=[]))

def test_duplicate_input_references_are_rejected():
    with pytest.raises(AnalysisValidationError): normalize_workpaper(base_workpaper(evidence_link_ids=["ev-1","ev-1"]))

def test_invalid_view_is_rejected():
    with pytest.raises(AnalysisValidationError): normalize_workpaper(base_workpaper(view_code="CUSTOM_METRICS"))

def test_discrepancy_requires_two_source_references():
    with pytest.raises(AnalysisValidationError): normalize_discrepancy({"discrepancy_type":"VALUE_MISMATCH","statement":"This is a material source discrepancy.","observed_difference":"Difference","materiality_context":"May affect reported outcome","source_reference_ids":["one"],"idempotency_key":"discrepancy-001"})

def test_discrepancy_normalizes_alternative_explanations():
    item=normalize_discrepancy({"discrepancy_type":"TIMESTAMP_MISMATCH","statement":"Two source timestamps materially differ.","observed_difference":"One hour","materiality_context":"Potentially changes knowledge time","source_reference_ids":["one","two"],"alternative_explanations":["Timezone offset","Different event definition"],"idempotency_key":"discrepancy-001"})
    assert item["discrepancy_type"]=="TIMESTAMP_MISMATCH" and len(item["alternative_explanations"])==2

def test_hypothesis_examination_states_do_not_use_finding_states():
    item=normalize_hypothesis_examination({"hypothesis_id":"hyp-001","support_assessment":"MIXED","examination_basis":"Compare at least two independent source records.","reasoning":"The source records support only part of the proposed explanation.","source_reference_ids":["ev-001"],"idempotency_key":"hypothesis-001"})
    assert item["support_assessment"]=="MIXED"

def test_unsupported_hypothesis_state_is_rejected():
    with pytest.raises(AnalysisValidationError): normalize_hypothesis_examination({"hypothesis_id":"hyp-001","support_assessment":"FINDING_CONFIRMED","examination_basis":"Compare at least two independent source records.","reasoning":"The source records support only part of the proposed explanation.","source_reference_ids":["ev-001"],"idempotency_key":"hypothesis-001"})

def test_tps_output_reference_accepts_lineage_only():
    item=normalize_output_reference({"output_owner":"TPS","output_type":"PERFORMANCE_RESULT","output_id":"perf-result-1","reference_metadata":{"result_id":"perf-result-1","engine_version":"2.1","methodology_version":"3.0","generated_at":"2026-11-01T00:00:00Z","limitations":["partial scope"]},"idempotency_key":"output-ref-0001"})
    assert item["output_owner"]=="TPS" and "metrics" not in item["reference_metadata"]

def test_owner_and_output_type_must_match():
    with pytest.raises(AnalysisValidationError): normalize_output_reference({"output_owner":"TPS","output_type":"DOMAIN_ANALYTICS_RESULT","output_id":"x-001","reference_metadata":{"result_id":"x-001"},"idempotency_key":"output-ref-0001"})

def test_metric_payload_is_rejected_from_output_reference():
    with pytest.raises(AnalysisValidationError): normalize_output_reference({"output_owner":"TPS","output_type":"PERFORMANCE_RESULT","output_id":"x-001","reference_metadata":{"result_id":"x-001","metrics":{"sharpe":1.4}},"idempotency_key":"output-ref-0001"})

def test_raw_provider_payload_and_account_id_are_rejected():
    for key in ("canonical_payload","account_id","ticket_id","native_identifier"):
        with pytest.raises(AnalysisValidationError): normalize_output_reference({"output_owner":"DAS","output_type":"DOMAIN_ANALYTICS_RESULT","output_id":"x-001","reference_metadata":{"result_id":"x-001",key:"secret"},"idempotency_key":"output-ref-0001"})

def test_unknown_descriptive_metadata_fields_are_dropped_not_copied():
    item=normalize_output_reference({"output_owner":"TVS","output_type":"VERIFICATION_CERTIFICATE","output_id":"cert-001","reference_metadata":{"certificate_id":"cert-001","provider_friendly_name":"private label","limitations":["not a metric"]},"idempotency_key":"output-ref-0001"})
    assert "provider_friendly_name" not in item["reference_metadata"]
    assert item["reference_metadata"]["certificate_id"] == "cert-001"


def test_verification_score_metadata_is_rejected():
    with pytest.raises(AnalysisValidationError):
        normalize_output_reference({"output_owner":"TVS","output_type":"VERIFICATION_CERTIFICATE","output_id":"cert-001","reference_metadata":{"certificate_id":"cert-001","verification_score":99},"idempotency_key":"output-ref-0001"})

def test_ucs_adapter_requires_exact_snapshot_identity():
    snapshot={"workspace_id":2,"claim_id":3,"version_number":4,"composite_snapshot_id":"ucs:3:4:abc","calculation_run_id":"run-1","performance_meta":{"snapshot_id":"tps-snap","engine_version":"2"},"verification_meta":{"certificate_id":"cert-1"},"das_result":{"result_id":"das-1","analytics_version":"1"}}
    safe=safe_ucs_output_references(snapshot,workspace_id=2,claim_id=3,version_number=4,composite_snapshot_id="ucs:3:4:abc")
    assert safe["TPS"]["snapshot_id"]=="tps-snap" and safe["TVS"]["certificate_id"]=="cert-1"

def test_ucs_adapter_rejects_wrong_claim_version():
    with pytest.raises(AnalysisValidationError): safe_ucs_output_references({"workspace_id":2,"claim_id":3,"version_number":4,"composite_snapshot_id":"s"},workspace_id=2,claim_id=3,version_number=5,composite_snapshot_id="s")

def test_ucs_adapter_does_not_copy_metrics():
    snapshot={"workspace_id":2,"claim_id":3,"version_number":4,"composite_snapshot_id":"s","performance_meta":{"snapshot_id":"p","sharpe":2.4,"max_drawdown":9}}
    safe=safe_ucs_output_references(snapshot,workspace_id=2,claim_id=3,version_number=4,composite_snapshot_id="s")
    assert "sharpe" not in safe["TPS"] and "max_drawdown" not in safe["TPS"]

def test_current_approved_plan_required():
    case={"authority_status":"AUTHORIZED","status":"PLANNING"}
    scope={"mandate_status":"APPROVED","scope_version_number":2}
    plan={"status":"APPROVED","scope_version_number":2}
    require_analysis_ready(case,scope,plan)
    with pytest.raises(Exception): require_analysis_ready(case,scope,{"status":"DRAFT","scope_version_number":2})

def test_workplan_scope_must_match_current_scope():
    with pytest.raises(Exception): require_analysis_ready({"authority_status":"AUTHORIZED","status":"PLANNING"},{"mandate_status":"APPROVED","scope_version_number":3},{"status":"APPROVED","scope_version_number":2})

def test_unapproved_authority_blocks_analysis():
    with pytest.raises(Exception): require_analysis_ready({"authority_status":"PENDING","status":"PLANNING"},{"mandate_status":"APPROVED","scope_version_number":1},{"status":"APPROVED","scope_version_number":1})

def test_independent_review_separation_enforced():
    require_review_separation(author_id="author",reviewer_id="reviewer",case_initiator_id="initiator",reviewer_role="REVIEWER")
    with pytest.raises(AnalysisPolicyConflict): require_review_separation(author_id="same",reviewer_id="same",case_initiator_id=None,reviewer_role="REVIEWER")

def test_non_reviewer_cannot_review_analysis():
    with pytest.raises(AnalysisPolicyConflict): require_review_separation(author_id="author",reviewer_id="reviewer",case_initiator_id=None,reviewer_role="INVESTIGATOR")

def test_all_six_view_codes_resolve():
    for view in ANALYTICAL_VIEWS: assert require_view(view)==view

def test_unknown_view_rejected():
    with pytest.raises(Exception): require_view("RETURN_ON_CAPITAL")

def test_analysis_service_does_not_mutate_canonical_engines_or_findings():
    service=(Path(__file__).parents[1]/"services"/"investigative_analysis.py").read_text(encoding="utf-8")
    assert "ttl_iis_findings_v2" not in service
    assert "UPDATE ttl_iis_hypotheses_v2" not in service
    assert "UPDATE ttl_ucs_claim_snapshots" not in service

def test_route_contract_has_all_six_views_and_one_router():
    path=Path(__file__).parents[3]/"api"/"routes"/"investigation_center_v2.py"
    source=path.read_text(encoding="utf-8")
    for route in ("market-environment","strategy-portfolio-exposures","financing-liquidity","observed-events","outcomes","evidence-claim-context"):
        assert f"/analysis/views/{route}" in source
    assert "institutional_investigation_v2" not in source
    tree=ast.parse(source)
    count=sum(1 for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and any(isinstance(d,ast.Call) and isinstance(d.func,ast.Attribute) and isinstance(d.func.value,ast.Name) and d.func.value.id=="router" for d in n.decorator_list))
    assert count == 155

def test_sql_migration_is_additive_and_creates_six_tables():
    p=Path(__file__).parents[1]/"sql"/"007_iis_investigative_analysis.sql"
    sql=p.read_text(encoding="utf-8")
    for table in ("ttl_iis_analysis_workpapers_v2","ttl_iis_analysis_input_refs_v2","ttl_iis_analysis_discrepancies_v2","ttl_iis_hypothesis_examinations_v2","ttl_iis_analysis_output_refs_v2","ttl_iis_analysis_reviews_v2"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in sql
    assert "DROP TABLE" not in sql.upper()
    assert "ON DELETE CASCADE" not in sql.upper()


def test_ucs_snapshot_table_pointers_are_preserved_as_safe_lineage_only():
    snapshot={"workspace_id":2,"claim_id":3,"version_number":4,"composite_snapshot_id":"ucs:3:4:abc",
      "performance_snapshot_id":"tps-snapshot-4","verification_snapshot_id":"tvs-certificate-4",
      "evidence_snapshot_id":"registry-snapshot-4","bundle_json":{},"generated_at":"2026-11-01T00:00:00Z"}
    safe=safe_ucs_output_references(snapshot,workspace_id=2,claim_id=3,version_number=4,composite_snapshot_id="ucs:3:4:abc")
    assert safe["TPS"]["snapshot_id"] == "tps-snapshot-4"
    assert safe["TVS"]["snapshot_id"] == "tvs-certificate-4"
    assert safe["EVIDENCE"]["snapshot_id"] == "registry-snapshot-4"
    assert "metrics" not in safe["TPS"]


def test_analysis_service_loads_exact_ucs_snapshot_and_registers_pointer_refs():
    service=(Path(__file__).parents[1]/"services"/"investigative_analysis.py").read_text(encoding="utf-8")
    assert "UCSAnalysisAdapter.load_exact" in service
    assert '"reference_type": "UCS_SNAPSHOT"' in service
    assert '"canonical_ucs_output_lineage": safe_ucs' in service
    assert 'ucs-auto:{owner}:' in service and "identity['composite_snapshot_id']" in service


def test_manual_canonical_output_reference_must_match_exact_ucs_snapshot():
    service=(Path(__file__).parents[1]/"services"/"investigative_analysis.py").read_text(encoding="utf-8")
    assert "Output identifier is not present in the exact canonical UCS snapshot for this case" in service


def test_ucs_snapshot_input_type_is_allowed_by_migration():
    sql=(Path(__file__).parents[1]/"sql"/"007_iis_investigative_analysis.sql").read_text(encoding="utf-8")
    assert "'UCS_SNAPSHOT'" in sql


def test_market_environment_snapshot_reference_accepts_only_lineage_metadata():
    item = normalize_output_reference({
        "output_owner": "MARKET_ENVIRONMENT", "output_type": "MARKET_CONTEXT_SNAPSHOT",
        "output_id": "me-context-001", "output_version": "2",
        "reference_metadata": {"snapshot_id": "me-context-001", "snapshot_version": 2,
            "snapshot_hash": "a" * 64, "context_status": "MATERIALIZED",
            "market_scope_code": "GLOBAL", "scope_period_start": "2026-01-01",
            "scope_period_end": "2026-01-31"},
        "idempotency_key": "me-output-ref-0001"})
    assert item["output_owner"] == "MARKET_ENVIRONMENT"
    assert item["reference_metadata"]["snapshot_hash"] == "a" * 64
    assert "context_payload" not in item["reference_metadata"]


def test_market_environment_adapter_uses_exact_snapshot_identity_and_no_payload():
    adapter=(Path(__file__).parents[1]/"integrations"/"ucs_analysis.py").read_text(encoding="utf-8")
    assert "FROM market_environment_claim_context_snapshots" in adapter
    assert "WHERE id=:snapshot_id AND workspace_id=:workspace_id" in adapter
    assert "AND claim_id=:claim_id AND version_number=:version_number" in adapter
    assert "context_payload" not in adapter


def test_analysis_service_uses_exact_market_environment_snapshot_not_latest():
    service=(Path(__file__).parents[1]/"services"/"investigative_analysis.py").read_text(encoding="utf-8")
    assert "MarketEnvironmentAnalysisAdapter.load_exact_claim_context" in service
    assert 'context_snapshot_id=str(item["output_id"])' in service
    assert "MarketEnvironmentAnalysisAdapter.verify_reference" in service


def test_market_environment_snapshot_version_is_checked():
    adapter=(Path(__file__).parents[1]/"integrations"/"ucs_analysis.py").read_text(encoding="utf-8")
    assert 'str(reference.get("output_version")) != str(canonical["version"])' in adapter


def test_generated_at_is_not_mislabelled_as_calculated_at():
    service=(Path(__file__).parents[1]/"services"/"investigative_analysis.py").read_text(encoding="utf-8")
    assert '"calculated": safe_meta.get("calculated_at"),' in service
    assert '"calculated_at": safe_meta.get("calculated_at"),' in service
    assert 'safe_meta.get("calculated_at") or safe_meta.get("generated_at")' not in service


def test_market_environment_prerequisites_are_explicit_in_neon_preflight():
    package_root = os.environ.get("IIS06_PACKAGE_ROOT")
    if not package_root:
        pytest.skip("IIS06_PACKAGE_ROOT is optional outside the IIS-06 release verifier")
    preflight=(Path(package_root)/"IIS06_NEON_PREFLIGHT.sql").read_text(encoding="utf-8")
    assert "market_environment_claim_context_snapshots" in preflight
    assert "snapshot_hash" in preflight
