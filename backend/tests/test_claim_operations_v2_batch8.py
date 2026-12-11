from types import SimpleNamespace

from app.services.claim_operations_v2 import (
    CanonicalIntegrationEnvelope,
    ClaimLifecycle,
    ClaimOperationsEngine,
    ClaimOperationsService,
    ClaimType,
)


def _claim():
    engine = ClaimOperationsEngine()
    spec = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.TRADING,
        name="Trading Claim",
        claim_id=1,
    )
    return engine.create_claim(spec).claim


def test_registry_snapshot_does_not_infer_source_count_from_provider_labels():
    service = ClaimOperationsService()
    claim = _claim()

    envelope = CanonicalIntegrationEnvelope(
        registry_snapshot={
            "source_snapshot_id": "registry-001",
            "evidence_profile": {
                "total_objects": 25,
                "providers": {"MT5": 20, "IBKR": 5},
                "evidence_types": {
                    "TRADE": 8,
                    "EXECUTION": 8,
                    "POSITION": 9,
                },
                "coverage": {"coverage_ratio": 1.0},
                "evidence_quality": "HIGH",
                "primary_tier": "tier_3",
                "freshness_status": "FRESH",
                "reconciliation_status": "RECONCILED",
                "missing_required": (),
                "conflicts": (),
                "registry_snapshot_id": "registry-001",
            },
        }
    )

    state = service.assemble_from_canonical_sources(
        claim,
        envelope=envelope,
    )

    assert state.evidence.evidence_count == 25
    # Provider family labels are not proof of distinct/independent source count.
    # This snapshot supplies no observed_scope/provenance source_count.
    assert state.evidence.source_count == 0
    assert state.evidence.source_count_state == "UNRESOLVED"
    assert state.evidence.evidence_type_count == 3
    assert state.evidence.coverage_ratio == 1.0
    assert state.evidence.registry_snapshot_id == "registry-001"


def test_tps_v2_result_is_adapted_without_recalculation():
    service = ClaimOperationsService()
    claim = _claim()

    tps = SimpleNamespace(
        mode="CLAIM",
        claim_metrics=SimpleNamespace(
            trade_count=8,
            performance_band="STRONG",
            profitability=SimpleNamespace(
                net_profit=62388.0751,
                gross_profit=62809.2391,
                gross_loss=421.164,
                profit_factor=149.1325,
                expectancy=7798.5094,
            ),
            win_loss=SimpleNamespace(
                average_win=8972.7484,
                average_loss=421.164,
                payoff_ratio=21.3046,
                winning_trades=7,
                losing_trades=1,
                win_rate=0.875,
                loss_rate=0.125,
            ),
            risk=SimpleNamespace(
                max_drawdown=421.164,
                recovery_factor=148.1325,
            ),
        ),
    )

    state = service.assemble_from_canonical_sources(
        claim,
        envelope=CanonicalIntegrationEnvelope(
            tps_result=tps
        ),
    )

    assert state.performance.available is True
    assert state.performance.trade_count == 8
    assert state.performance.net_profit == 62388.0751
    assert state.performance.win_rate == 0.875


def test_tvs_v2_certificate_is_adapted_without_recalculation():
    service = ClaimOperationsService()
    claim = _claim()

    tvs = SimpleNamespace(
        certificate_id="TVS2-001",
        tvs_version="2.0",
        result=SimpleNamespace(
            verification_score=58.8,
            verification_band="Developing",
            verification_state="V2_SCORE_READY",
            components=SimpleNamespace(
                evidence=SimpleNamespace(earned_points=8.7),
                integrity=SimpleNamespace(earned_points=10.5),
                governance=SimpleNamespace(earned_points=12.0),
                transparency=SimpleNamespace(earned_points=4.0),
                stability=SimpleNamespace(earned_points=8.0),
                network=SimpleNamespace(earned_points=6.0),
                reviews=SimpleNamespace(earned_points=1.6),
                disputes=SimpleNamespace(earned_points=8.0),
            ),
        ),
    )

    state = service.assemble_from_canonical_sources(
        claim,
        envelope=CanonicalIntegrationEnvelope(
            tvs_certificate=tvs
        ),
    )

    assert state.verification.available is True
    assert state.verification.verification_score == 58.8
    assert state.verification.verification_band == "Developing"
    assert state.verification.certificate_id == "TVS2-001"
    assert state.verification.evidence_score == 8.7
    assert state.verification.integrity_score == 10.5


def test_real_boundary_assembly_combines_registry_tps_and_tvs():
    service = ClaimOperationsService()
    claim = _claim()

    envelope = CanonicalIntegrationEnvelope(
        registry_snapshot={
            "source_snapshot_id": "registry-002",
            "evidence_profile": {
                "total_objects": 25,
                "providers": {"MT5": 15, "IBKR": 10},
                "evidence_types": {
                    "TRADE": 8,
                    "EXECUTION": 8,
                    "POSITION": 9,
                },
                "coverage": {"coverage_ratio": 1.0},
                "freshness_status": "FRESH",
            },
        },
        tps_result=SimpleNamespace(
            mode="CLAIM",
            claim_metrics=SimpleNamespace(
                trade_count=8,
                performance_band="STRONG",
                profitability=SimpleNamespace(net_profit=100.0),
            ),
        ),
        tvs_certificate=SimpleNamespace(
            certificate_id="TVS2-002",
            tvs_version="2.0",
            result=SimpleNamespace(
                verification_score=80.0,
                verification_band="Verified",
                verification_state="V2_SCORE_READY",
                components=SimpleNamespace(),
            ),
        ),
        snapshot_id="registry-002",
    )

    state = service.assemble_from_canonical_sources(
        claim,
        envelope=envelope,
    )

    assert state.status.value == "VERIFIED"
    assert state.evidence.evidence_count == 25
    assert state.performance.net_profit == 100.0
    assert state.verification.verification_score == 80.0
    assert state.snapshot_id == "registry-002"


def test_empty_envelope_does_not_fabricate_state():
    service = ClaimOperationsService()
    claim = _claim()

    state = service.assemble_from_canonical_sources(
        claim,
        envelope=CanonicalIntegrationEnvelope(),
    )

    assert state.status.value == "DEFINED"
    assert state.evidence.evidence_count == 0
    assert state.performance.available is False
    assert state.verification.available is False


def test_integration_boundary_is_in_memory_and_fast():
    service = ClaimOperationsService()
    claim = _claim()

    envelope = CanonicalIntegrationEnvelope(
        registry_snapshot={
            "evidence_profile": {
                "total_objects": 20,
                "providers": {"MT5": 20},
                "evidence_types": {"TRADE": 20},
                "coverage": {"coverage_ratio": 1.0},
            }
        },
        tps_result=SimpleNamespace(
            mode="CLAIM",
            claim_metrics=SimpleNamespace(
                trade_count=1,
                profitability=SimpleNamespace(net_profit=10.0),
            ),
        ),
        tvs_certificate=SimpleNamespace(
            certificate_id="TVS2",
            result=SimpleNamespace(
                verification_score=80.0,
                verification_band="Verified",
                verification_state="V2_SCORE_READY",
                components=SimpleNamespace(),
            ),
        ),
    )

    for _ in range(1000):
        state = service.assemble_from_canonical_sources(
            claim,
            envelope=envelope,
        )

    assert state.status.value == "VERIFIED"
