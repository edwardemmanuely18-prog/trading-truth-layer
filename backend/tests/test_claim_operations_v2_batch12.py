from types import SimpleNamespace

from app.services.claim_operations_v2 import (
    CanonicalIntegrationEnvelope,
    ClaimOperationsService,
    ClaimType,
    InMemoryCanonicalSnapshotCache,
)


def _envelope_factory(claim_type):
    # All domains receive canonical upstream summaries. The acceptance test
    # validates integration, not domain-specific score calculation.
    return CanonicalIntegrationEnvelope(
        registry_snapshot={
            "source_snapshot_id": f"registry-{claim_type.value}",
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
            certificate_id=f"TVS2-{claim_type.value}",
            tvs_version="2.0",
            result=SimpleNamespace(
                verification_score=80.0,
                verification_band="Verified",
                verification_state="V2_SCORE_READY",
                components=SimpleNamespace(),
            ),
        ),
        snapshot_id=f"bundle-{claim_type.value}",
    )


def test_all_12_claim_types_are_present():
    service = ClaimOperationsService()

    cases = service.build_e2e_acceptance_cases()

    assert len(cases) == 12
    assert {
        case.claim_type
        for case in cases
    } == set(ClaimType)


def test_every_claim_type_has_canonical_layer_and_pillar():
    service = ClaimOperationsService()

    cases = service.build_e2e_acceptance_cases()

    for case in cases:
        assert case.expected_pillar_number >= 1
        assert case.expected_pillar_number <= 12
        assert case.expected_layer is not None
        assert case.expected_chapter_count == 12


def test_all_12_claim_types_pass_full_e2e_acceptance():
    service = ClaimOperationsService()

    results = service.run_12_pillar_e2e_acceptance(
        envelope_factory=_envelope_factory,
        workspace_id=1,
    )

    assert len(results) == 12
    assert all(
        result.passed
        for result in results
    )


def test_all_12_outputs_have_twelve_chapter_composition():
    service = ClaimOperationsService()

    results = service.run_12_pillar_e2e_acceptance(
        envelope_factory=_envelope_factory,
    )

    assert all(
        result.composition_valid
        for result in results
    )


def test_all_12_outputs_integrate_tvs():
    service = ClaimOperationsService()

    results = service.run_12_pillar_e2e_acceptance(
        envelope_factory=_envelope_factory,
    )

    assert all(
        result.tvs_integrated
        for result in results
    )


def test_trading_risk_financial_and_trust_claims_integrate_tps():
    service = ClaimOperationsService()

    results = service.run_12_pillar_e2e_acceptance(
        envelope_factory=_envelope_factory,
    )

    required = {
        ClaimType.TRADING,
        ClaimType.RISK,
        ClaimType.FINANCIAL,
        ClaimType.TRUST_INTELLIGENCE,
    }

    by_type = {
        result.claim_type: result
        for result in results
    }

    for claim_type in required:
        assert by_type[
            claim_type
        ].tps_integrated is True


def test_e2e_acceptance_summary_reports_all_cases():
    service = ClaimOperationsService()

    results = service.run_12_pillar_e2e_acceptance(
        envelope_factory=_envelope_factory,
    )
    summary = service.acceptance_summary(
        results
    )

    assert summary["case_count"] == 12
    assert summary["passed_cases"] == 12
    assert summary["failed_cases"] == 0
    assert summary["passed"] is True


def test_single_claim_e2e_warm_path_remains_sub_second():
    service = ClaimOperationsService(
        snapshot_cache=InMemoryCanonicalSnapshotCache()
    )

    results = service.run_12_pillar_e2e_acceptance(
        envelope_factory=_envelope_factory,
    )

    assert max(
        result.latency_seconds
        for result in results
    ) < 1.0
