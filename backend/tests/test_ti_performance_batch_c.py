from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.api.routes.trust_intelligence_v2 import (
    _load_pillar_scoped_workspace_ti_projections,
)
from app.services.trust_intelligence_v2.pillar_intelligence import (
    build_workspace_pillar_claim_history,
)


def _claim(claim_id: int, version: int, claim_type: str) -> Any:
    return SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(
                claim_id=claim_id,
                version_number=version,
                root_claim_id=None,
                parent_claim_id=None,
                version_relationship=None,
                claim_number=None,
            ),
            claim_type=SimpleNamespace(value=claim_type),
            name=f"{claim_type}-{claim_id}-{version}",
            purpose=None,
            institutional_question=None,
            decision_context=None,
        ),
        lifecycle=SimpleNamespace(lifecycle="ACTIVE", visibility="WORKSPACE"),
        lineage=SimpleNamespace(claim_hash=None, root_claim_id=None, parent_claim_id=None),
        effective_at=None,
        created_at=None,
        updated_at=None,
        verified_at=None,
        published_at=None,
        locked_at=None,
    )


class _FakeClaimOperations:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def load_workspace_trust_intelligence_claim_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> dict[tuple[int, int], dict[str, Any]]:
        self.calls.append(
            {"workspace_id": workspace_id, "claim_versions": claim_versions}
        )
        return {
            identity: {
                "analytics": {
                    "metrics": [{"key": "metric", "value": identity[0]}],
                    "series": [1, 2, 3],
                    "domain_outputs": {"retained": ["a", "b"]},
                },
                "performance": {"distribution": [0.1, 0.2, 0.7]},
                "verification": {"verification_state": "VERIFIED"},
                "claim_intelligence": {"temporal_posture": {"revalidation_required": False}},
            }
            for identity in claim_versions
        }


def test_batch_c_loads_only_requested_pillar_versions() -> None:
    claims = (
        _claim(11, 1, "RISK"),
        _claim(12, 1, "RISK"),
        _claim(13, 1, "FINANCIAL"),
    )
    available = ((11, 1), (12, 1), (13, 1))
    ucs = _FakeClaimOperations()

    projections, metrics = _load_pillar_scoped_workspace_ti_projections(
        workspace_id=73,
        pillar="RISK",
        claims=claims,
        available_snapshot_identities=available,
        ucs=ucs,
    )

    assert len(ucs.calls) == 1
    assert ucs.calls[0] == {
        "workspace_id": 73,
        "claim_versions": ((11, 1), (12, 1)),
    }
    assert set(projections) == {(11, 1), (12, 1), (13, 1)}
    assert projections[(13, 1)] == {"_snapshot_availability_only": True}
    assert metrics["requested_claim_version_count"] == 2
    assert metrics["full_projection_count"] == 2
    assert metrics["snapshot_identity_count"] == 3


def test_batch_c_chunks_full_projection_reads_at_one_hundred() -> None:
    claims = tuple(_claim(index, 1, "RISK") for index in range(1, 206))
    available = tuple((index, 1) for index in range(1, 206))
    ucs = _FakeClaimOperations()

    projections, metrics = _load_pillar_scoped_workspace_ti_projections(
        workspace_id=912,
        pillar="RISK",
        claims=claims,
        available_snapshot_identities=available,
        ucs=ucs,
    )

    assert [len(call["claim_versions"]) for call in ucs.calls] == [100, 100, 5]
    assert all(call["workspace_id"] == 912 for call in ucs.calls)
    assert len(projections) == 205
    assert metrics["projection_batch_count"] == 3
    assert metrics["projection_batch_size"] == 100
    assert metrics["full_projection_count"] == 205


def test_batch_c_preserves_complete_projection_values_and_arrays() -> None:
    ucs = _FakeClaimOperations()
    projections, _ = _load_pillar_scoped_workspace_ti_projections(
        workspace_id=8,
        pillar="RISK",
        claims=(_claim(44, 3, "RISK"),),
        available_snapshot_identities=((44, 3),),
        ucs=ucs,
    )

    projection = projections[(44, 3)]
    assert projection["analytics"]["series"] == [1, 2, 3]
    assert projection["analytics"]["domain_outputs"] == {"retained": ["a", "b"]}
    assert projection["performance"]["distribution"] == [0.1, 0.2, 0.7]
    assert projection["verification"]["verification_state"] == "VERIFIED"


def test_batch_c_does_not_read_unmaterialized_target_versions() -> None:
    claims = (_claim(51, 1, "RISK"), _claim(52, 1, "RISK"))
    ucs = _FakeClaimOperations()

    projections, metrics = _load_pillar_scoped_workspace_ti_projections(
        workspace_id=4,
        pillar="RISK",
        claims=claims,
        available_snapshot_identities=((51, 1),),
        ucs=ucs,
    )

    assert len(ucs.calls) == 1
    assert ucs.calls[0]["claim_versions"] == ((51, 1),)
    assert (52, 1) not in projections
    assert metrics["requested_claim_version_count"] == 1


def test_batch_c_validates_batch_size_and_workspace_scope() -> None:
    ucs = _FakeClaimOperations()
    with pytest.raises(ValueError, match="workspace_id must be positive"):
        _load_pillar_scoped_workspace_ti_projections(
            workspace_id=0,
            pillar="RISK",
            claims=(),
            available_snapshot_identities=(),
            ucs=ucs,
        )
    with pytest.raises(ValueError, match="between 1 and 100"):
        _load_pillar_scoped_workspace_ti_projections(
            workspace_id=1,
            pillar="RISK",
            claims=(),
            available_snapshot_identities=(),
            ucs=ucs,
            batch_size=101,
        )
    assert ucs.calls == []


class _IncompleteClaimOperations(_FakeClaimOperations):
    def load_workspace_trust_intelligence_claim_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> dict[tuple[int, int], dict[str, Any]]:
        self.calls.append({"workspace_id": workspace_id, "claim_versions": claim_versions})
        return {}


def test_batch_c_fails_closed_when_a_materialized_projection_is_missing() -> None:
    ucs = _IncompleteClaimOperations()
    with pytest.raises(RuntimeError, match="omitted requested materialized identities"):
        _load_pillar_scoped_workspace_ti_projections(
            workspace_id=9,
            pillar="RISK",
            claims=(_claim(99, 1, "RISK"),),
            available_snapshot_identities=((99, 1),),
            ucs=ucs,
        )


def test_batch_c_preserves_workspace_wide_snapshot_monitoring_counts() -> None:
    claims = (
        _claim(71, 1, "RISK"),
        _claim(72, 1, "RISK"),
        _claim(73, 1, "FINANCIAL"),
    )
    ucs = _FakeClaimOperations()
    projections, _ = _load_pillar_scoped_workspace_ti_projections(
        workspace_id=27,
        pillar="RISK",
        claims=claims,
        available_snapshot_identities=((71, 1), (73, 1)),
        ucs=ucs,
    )

    _, monitoring = build_workspace_pillar_claim_history(
        claims=claims,
        projections=projections,
    )

    assert monitoring["total_workspace_claims"] == 3
    assert monitoring["lower_pillar_claim_versions"] == 3
    assert monitoring["materialized_claim_versions"] == 2
    assert monitoring["unresolved_claim_versions"] == 1
