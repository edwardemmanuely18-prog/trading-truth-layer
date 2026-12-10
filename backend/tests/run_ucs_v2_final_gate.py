from types import SimpleNamespace

from app.services.claim_operations_v2 import (
    CanonicalIntegrationEnvelope,
    ClaimOperationsService,
)


def envelope_factory(claim_type):
    return CanonicalIntegrationEnvelope(
        registry_snapshot={
            "source_snapshot_id": f"registry-final-{claim_type.value}",
            "evidence_profile": {
                "total_objects": 12,
                "providers": {"MT5": 8, "IBKR": 4},
                "evidence_types": {
                    "CANONICAL": 6,
                    "SUPPORTING": 6,
                },
                "coverage": {"coverage_ratio": 1.0},
                "evidence_quality": "HIGH",
                "primary_tier": "tier_3",
                "freshness_status": "FRESH",
                "reconciliation_status": "RECONCILED",
            },
        },
        tps_result=SimpleNamespace(
            mode="CLAIM",
            claim_metrics=SimpleNamespace(
                trade_count=8,
                performance_band="STRONG",
                profitability=SimpleNamespace(
                    net_profit=100.0,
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


def main():
    service = ClaimOperationsService()

    result = service.run_final_gate(
        envelope_factory=envelope_factory,
        workspace_id=1,
    )

    print("=" * 88)
    print("UCS V2 FINAL GATE")
    print("=" * 88)
    print(f"12-pillar acceptance:       {result.twelve_pillar_passed}")
    print(f"Lifecycle compatibility:    {result.lifecycle_passed}")
    print(f"Persistence boundary:       {result.persistence_boundary_passed}")
    print(f"Warm-path max latency:      {result.max_claim_latency_seconds:.6f}s")
    print(f"Sub-second runtime gate:    {result.warm_path_passed}")
    print(f"Cases:                      {result.passed_case_count}/{result.case_count}")
    print(
        "UCS V2 FINAL GATE:          "
        + ("PASS" if result.passed else "FAIL")
    )
    if result.failures:
        print("\nFAILURES:")
        for failure in result.failures:
            print(f"  - {failure}")
    print("=" * 88)

    if not result.passed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
