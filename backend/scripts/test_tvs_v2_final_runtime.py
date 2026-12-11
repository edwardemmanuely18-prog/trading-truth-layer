from time import time

from backend.app.services.verification_v2.acceptance.acceptance_cases import (
    build_acceptance_cases,
)
from backend.app.services.verification_v2.runtime import (
    TVSRuntime,
    VerificationSnapshot,
)


def test_runtime_cache_is_warm_on_second_request():
    case = build_acceptance_cases()[1]

    runtime = TVSRuntime(
        max_seconds=1.0
    )

    snapshot = VerificationSnapshot(
        claim_schema_id=1,
        workspace_id=1,
        claim=None,
        workspace=None,
        registry_context=case.registry_context,
        created_at=time(),
        source_snapshot_id="test",
    )

    calls = {"count": 0}

    def loader():
        calls["count"] += 1
        return snapshot

    first = runtime.verify_claim(
        workspace_id=1,
        claim_schema_id=1,
        snapshot_loader=loader,
    )

    second = runtime.verify_claim(
        workspace_id=1,
        claim_schema_id=1,
        snapshot_loader=loader,
    )

    assert first.measurement.cache_hit is False
    assert second.measurement.cache_hit is True
    assert calls["count"] == 1
    assert second.measurement.total_seconds < 1.0
