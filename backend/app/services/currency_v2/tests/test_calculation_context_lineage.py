from app.services.currency_v2.downstream import normalize_registry_context_for_downstream
from app.services.currency_v2.models import CurrencyNormalizationMode


def test_cns_publishes_shared_calculation_lineage():
    projection = normalize_registry_context_for_downstream(
        registry_context={"evidence": {}, "metadata": {}},
        workspace_id=1,
        claim_id=2,
        reporting_currency="USD",
        mode=CurrencyNormalizationMode.HISTORICAL,
        normalization_service=None,
        scope_metadata={
            "calculation_run_id": "calc-1",
            "registry_snapshot_id": "reg-1",
            "provider_source_context_ids": ["psc-1"],
            "engine_versions": {"TPS": "2.8", "DAS": "1.0"},
        },
    )
    context = projection.normalization_context
    assert context.calculation_run_id == "calc-1"
    assert context.registry_snapshot_id == "reg-1"
    assert context.provider_source_context_ids == ("psc-1",)
    assert context.engine_versions["TPS"] == "2.8"
