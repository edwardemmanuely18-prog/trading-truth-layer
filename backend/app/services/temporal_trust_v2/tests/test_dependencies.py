from types import SimpleNamespace

from app.services.temporal_trust_v2.service import TemporalTrustService


def test_dependency_extraction_includes_calculation_context_and_evidence():
    bundle = SimpleNamespace(
        calculation_run_id="calc-1",
        composite_snapshot_id="snap-1",
        normalized_calculation_context=SimpleNamespace(
            registry_snapshot_id="reg-1",
            normalization_id="cns-1",
            provider_source_context_ids=("psc-1",),
            engine_versions={"TPS": "2.1", "DAS": "2.1"},
            entries=(
                SimpleNamespace(
                    rate_provider="ECB",
                    rate_source="DAILY",
                    rate_date="2026-09-21",
                    rate_timestamp=None,
                    source_currency="EUR",
                    normalized_currency="USD",
                ),
            ),
        ),
        evidence={
            "trade": (
                SimpleNamespace(
                    canonical_evidence_id="ev-1",
                    provider_source_context_id="psc-1",
                    source_integrity_hash="abc",
                ),
            )
        },
        evidence_reasoning_context=None,
    )

    dependencies = TemporalTrustService.dependency_keys_for_bundle(
        workspace_id=1,
        claim_id=10,
        version_number=1,
        bundle=bundle,
    )
    keys = {item.dependency_key for item in dependencies}

    assert "calc:calc-1" in keys
    assert "snapshot:snap-1" in keys
    assert "registry:reg-1" in keys
    assert "cns:cns-1" in keys
    assert "psc:psc-1" in keys
    assert "evidence:ev-1" in keys
    assert "engine:TPS:2.1" in keys
    assert any(key.startswith("fx:ECB:DAILY:2026-09-21") for key in keys)
