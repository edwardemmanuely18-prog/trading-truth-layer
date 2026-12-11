from time import perf_counter

from app.services.claim_operations_v2 import (
    CanonicalClaimInputs,
    ClaimLifecycle,
    ClaimOperationsEngine,
    ClaimOperationsService,
    ClaimStateAssemblyRequest,
    ClaimStateStatus,
    ClaimType,
    ClaimVisibility,
    EvidenceStateSummary,
    PerformanceStateSummary,
    VerificationStateSummary,
)


def _claim():
    engine = ClaimOperationsEngine()
    specification = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.TRADING,
        name="Trading Claim",
        claim_id=1,
    )
    return engine.create_claim(
        specification
    ).claim


def test_service_assembles_one_canonical_state_from_three_subsystems():
    service = ClaimOperationsService()
    claim = _claim()

    state = service.assemble_claim_state(
        claim,
        evidence=EvidenceStateSummary(
            source_count=3,
            evidence_count=24,
            evidence_type_count=8,
            coverage_ratio=1.0,
            evidence_quality="HIGH",
            freshness_status="FRESH",
            reconciliation_status="RECONCILED",
        ),
        performance=PerformanceStateSummary(
            available=True,
            version="2.0",
            trade_count=8,
            net_profit=62388.0751,
            profit_factor=149.1325,
            max_drawdown=421.164,
        ),
        verification=VerificationStateSummary(
            available=True,
            version="2.0",
            verification_score=58.8,
            verification_band="Developing",
            verification_state="V2_SCORE_READY",
            certificate_id="TVS2-TEST",
        ),
        snapshot_id="registry-snapshot-1",
        generated_at="2026-08-23T08:00:00+00:00",
    )

    assert state.status is ClaimStateStatus.VERIFIED
    assert state.claim_id == 1
    assert state.workspace_id == 1
    assert state.evidence.coverage_ratio == 1.0
    assert state.performance.net_profit == 62388.0751
    assert state.verification.verification_score == 58.8
    assert state.verification.certificate_id == "TVS2-TEST"


def test_request_form_is_equivalent_to_individual_inputs():
    service = ClaimOperationsService()
    claim = _claim()

    request = ClaimStateAssemblyRequest(
        evidence=EvidenceStateSummary(
            source_count=2,
            evidence_count=10,
            coverage_ratio=1.0,
            freshness_status="FRESH",
        ),
        performance=PerformanceStateSummary(
            available=True,
            trade_count=8,
            net_profit=100.0,
        ),
        verification=VerificationStateSummary(
            available=True,
            verification_score=80.0,
            verification_band="Verified",
            verification_state="V2_SCORE_READY",
        ),
        snapshot_id="snapshot-2",
    )

    state = service.assemble_claim_state(
        claim,
        request=request,
    )

    assert state.status is ClaimStateStatus.VERIFIED
    assert state.snapshot_id == "snapshot-2"


def test_assembly_rejects_mixed_request_sources():
    service = ClaimOperationsService()
    claim = _claim()

    request = ClaimStateAssemblyRequest()

    try:
        service.assemble_claim_state(
            claim,
            request=request,
            evidence=EvidenceStateSummary(
                evidence_count=1
            ),
        )
    except ValueError as exc:
        assert "either request= or individual" in str(exc)
    else:
        raise AssertionError(
            "Expected mixed assembly inputs to be rejected."
        )


def test_cached_state_can_be_attached_without_recalculation():
    service = ClaimOperationsService()
    claim = _claim()

    state = service.assemble_claim_state(
        claim,
        evidence=EvidenceStateSummary(
            evidence_count=4,
            source_count=1,
            coverage_ratio=1.0,
        ),
    )

    reused = service.assemble_from_snapshot(
        claim,
        state,
    )

    assert reused is state


def test_workspace_mismatch_is_rejected():
    service = ClaimOperationsService()
    claim = _claim()

    state = service.assemble_claim_state(
        claim,
        evidence=EvidenceStateSummary(
            evidence_count=2
        ),
    )

    from dataclasses import replace

    wrong = replace(
        state,
        workspace_id=999,
    )

    try:
        service.assemble_from_snapshot(
            claim,
            wrong,
        )
    except ValueError as exc:
        assert "workspace" in str(exc)
    else:
        raise AssertionError(
            "Expected workspace mismatch to be rejected."
        )


def test_read_model_is_bounded_and_does_not_query_any_subsystem():
    service = ClaimOperationsService()
    claim = _claim()

    state = service.assemble_claim_state(
        claim,
        evidence=EvidenceStateSummary(
            source_count=1,
            evidence_count=5,
            coverage_ratio=1.0,
        ),
        performance=PerformanceStateSummary(
            available=True,
            trade_count=8,
            net_profit=100.0,
        ),
        verification=VerificationStateSummary(
            available=True,
            verification_score=90.0,
            verification_band="Institutional",
            verification_state="V2_SCORE_READY",
            certificate_id="TVS2-READ",
        ),
    )

    payload = service.materialize_claim_read_model(
        claim,
        state,
    )

    assert payload["claim"]["type"] == "TRADING"
    assert payload["state"]["status"] == "VERIFIED"
    assert payload["performance"]["trade_count"] == 8
    assert payload["verification"]["score"] == 90.0
    assert len(payload["composition"]["chapters"]) == 12


def test_page_assembly_is_sub_second_in_memory():
    service = ClaimOperationsService()
    claim = _claim()

    request = ClaimStateAssemblyRequest(
        evidence=EvidenceStateSummary(
            source_count=3,
            evidence_count=30,
            evidence_type_count=10,
            coverage_ratio=1.0,
        ),
        performance=PerformanceStateSummary(
            available=True,
            trade_count=100,
        ),
        verification=VerificationStateSummary(
            available=True,
            verification_score=82.0,
            verification_band="Verified",
            verification_state="V2_SCORE_READY",
        ),
    )

    started = perf_counter()
    for _ in range(1000):
        state = service.assemble_claim_state(
            claim,
            request=request,
        )
    elapsed = perf_counter() - started

    assert state.status is ClaimStateStatus.VERIFIED
    assert elapsed < 1.0
