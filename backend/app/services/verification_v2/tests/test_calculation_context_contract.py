from app.services.verification_v2.verification_context import build_verification_context
from app.services.verification_v2.verification_models import VerificationScope


def test_tvs_context_accepts_cns_tps_das_and_reasoning():
    cns = {"calculation_run_id": "calc-1"}
    reasoning = {"status": "OBSERVED"}
    das = {"computed_output_count": 1}
    context = build_verification_context(
        scope=VerificationScope(claim_schema_id=1, workspace_id=1),
        registry_context={"evidence": {}, "metadata": {}},
        tps_performance={"net_profit": 1},
        das_result=das,
        normalized_calculation_context=cns,
        evidence_reasoning_context=reasoning,
    )
    assert context.tps_performance["net_profit"] == 1
    assert context.das_result["computed_output_count"] == 1
    assert context.normalized_calculation_context["calculation_run_id"] == "calc-1"
    assert context.evidence_reasoning_context["status"] == "OBSERVED"
