from __future__ import annotations

from types import SimpleNamespace

from app.services.verification_v2.runtime import runtime_service
from app.services.verification_v2.runtime.cache import (
    TPS_PERFORMANCE_METADATA_KEY,
    VerificationSnapshotCache,
)
from app.services.verification_v2.runtime.runtime_service import TVSRuntime


def test_tvs_runtime_forwards_precomputed_tps_into_verification_context(monkeypatch):
    captured: dict[str, object] = {}

    def fake_build_verification_context(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            scope=kwargs["scope"],
            tps_performance=kwargs["tps_performance"],
        )

    class FakeEngine:
        def compute_verification_certificate(self, context):
            captured["engine_context"] = context
            return SimpleNamespace(
                certificate_id="TVS-TEST-001",
            )

    monkeypatch.setattr(
        runtime_service,
        "build_verification_context",
        fake_build_verification_context,
    )

    tps_result = SimpleNamespace(
        mode="CLAIM",
        claim_metrics=SimpleNamespace(
            trade_count=4,
            profitability=SimpleNamespace(
                net_profit=1250.0,
            ),
        ),
    )

    cache = VerificationSnapshotCache()

    snapshot = cache.put(
        workspace_id=1,
        claim_schema_id=99,
        claim=SimpleNamespace(id=99),
        workspace=SimpleNamespace(id=1),
        registry_context={
            "evidence": {
                "trades": (
                    SimpleNamespace(id="trade-1"),
                ),
            },
        },
        source_snapshot_id="registry-test-001",
        metadata={
            "purpose": "CLAIM_VERIFICATION",
            "period_start": None,
            "period_end": None,
        },
        tps_performance=tps_result,
    )

    result = TVSRuntime(
        cache=cache,
        engine=FakeEngine(),
    ).verify_snapshot(snapshot)

    assert result.certificate.certificate_id == "TVS-TEST-001"
    assert captured["tps_performance"] is tps_result
    assert (
        snapshot.metadata[TPS_PERFORMANCE_METADATA_KEY]
        is tps_result
    )
