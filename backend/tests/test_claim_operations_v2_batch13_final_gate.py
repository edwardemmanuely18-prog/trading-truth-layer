from types import SimpleNamespace

from app.services.claim_operations_v2 import (
    CanonicalIntegrationEnvelope,
    ClaimOperationsService,
    ClaimType,
)


def envelope_factory(claim_type):
    return CanonicalIntegrationEnvelope(
        registry_snapshot={
            "source_snapshot_id": f"registry-final-{claim_type.value}",
            "evidence_profile": {
                "total_objects": 12,
                "providers": {
                    "MT5": 8,
                    "IBKR": 4,
                },
                "evidence_types": {
                    "CANONICAL": 6,
                    "SUPPORTING": 6,
                },
                "coverage": {
                    "coverage_ratio": 1.0,
                },
                "evidence_quality": "HIGH",
                "primary_tier": "tier_3",
                "freshness_status": "FRESH",
                "reconciliation_status": "RECONCILED",
            },
        },
        tps_result=SimpleNamespace(
            mode="CLAIM",
            version="2.0",
            claim_metrics=SimpleNamespace(
                trade_count=8,
                performance_band="STRONG",
                profitability=SimpleNamespace(
                    net_profit=100.0,
                    gross_profit=120.0,
                    gross_loss=20.0,
                    profit_factor=6.0,
                    expectancy=12.5,
                ),
                win_loss=SimpleNamespace(
                    winning_trades=6,
                    losing_trades=2,
                    win_rate=0.75,
                    loss_rate=0.25,
                ),
                risk=SimpleNamespace(
                    max_drawdown=20.0,
                    recovery_factor=5.0,
                ),
            ),
        ),
        tvs_certificate=SimpleNamespace(
            certificate_id=f"TVS2-FINAL-{claim_type.value}",
            tvs_version="2.0",
            result=SimpleNamespace(
                verification_score=80.0,
                verification_band="Verified",
                verification_state="V2_SCORE_READY",
                components=SimpleNamespace(),
            ),
        ),
        snapshot_id=f"final-bundle-{claim_type.value}",
    )


def test_final_gate_passes():
    service = ClaimOperationsService()

    result = service.run_final_gate(
        envelope_factory=envelope_factory,
        workspace_id=1,
    )

    assert result.passed is True
    assert result.twelve_pillar_passed is True
    assert result.lifecycle_passed is True
    assert result.persistence_boundary_passed is True
    assert result.warm_path_passed is True
    assert result.case_count == 12
    assert result.passed_case_count == 12
    assert result.max_claim_latency_seconds < 1.0
    assert result.failures == ()


def test_final_gate_reports_all_twelve_cases():
    service = ClaimOperationsService()

    result = service.run_final_gate(
        envelope_factory=envelope_factory,
    )

    assert result.case_count == 12
    assert result.passed_case_count == 12
    assert result.total_claim_latency_seconds >= 0.0


def test_final_gate_is_the_last_ucs_backend_contract():
    service = ClaimOperationsService()

    result = service.run_final_gate(
        envelope_factory=envelope_factory,
    )

    assert {
        "twelve_pillar_passed",
        "lifecycle_passed",
        "persistence_boundary_passed",
        "warm_path_passed",
    } <= set(result.__dataclass_fields__)
