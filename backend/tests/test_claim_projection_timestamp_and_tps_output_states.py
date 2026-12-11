from __future__ import annotations

from types import SimpleNamespace

from app.services.claim_operations_v2.claim_service import ClaimOperationsService


def test_compact_registry_projection_timestamp_survives_snapshot_hydration() -> None:
    projection = {
        "workspace_id": 1,
        "claim_id": 53,
        "version_number": 1,
        "source_snapshot_id": "registry-workspace-1:claim-53:type-TRADING",
        "generated_at": "2026-10-31T14:00:00+00:00",
        "registry_generated_at": None,
        "evidence_profile": {
            "claim_scoped": True,
            "registered_object_count": 8,
            "evidence_type_count": 5,
            "evidence_type_counts": {"TRADE": 4, "ORDER": 2, "POSITION": 2},
            "generated_at": "2026-10-31T14:00:00+00:00",
            "registry_generated_at": None,
        },
        "provenance": {},
        "metadata": {},
    }

    compact = ClaimOperationsService._compact_registry_snapshot_for_persistence(
        projection,
        workspace_id=1,
        claim_id=53,
        version_number=1,
    )
    summary = ClaimOperationsService._adapt_registry_snapshot(compact)

    assert summary.generated_at == "2026-10-31T14:00:00+00:00"
    # A TTL projection timestamp must never be passed off as a Registry source
    # snapshot timestamp when the Registry did not supply one.
    assert summary.registry_generated_at is None


def test_registry_source_timestamp_is_preserved_independently() -> None:
    projection = {
        "workspace_id": 1,
        "claim_id": 53,
        "version_number": 1,
        "source_snapshot_id": "registry-snapshot-123",
        "generated_at": "2026-10-31T14:00:00+00:00",
        "evidence_profile": {
            "registered_object_count": 8,
            "evidence_type_counts": {"TRADE": 8},
            "generated_at": "2026-10-31T14:00:00+00:00",
            "registry_generated_at": "2026-10-31T13:58:00+00:00",
        },
        "provenance": {},
        "metadata": {},
    }

    compact = ClaimOperationsService._compact_registry_snapshot_for_persistence(
        projection,
        workspace_id=1,
        claim_id=53,
        version_number=1,
    )
    summary = ClaimOperationsService._adapt_registry_snapshot(compact)

    assert summary.generated_at == "2026-10-31T14:00:00+00:00"
    assert summary.registry_generated_at == "2026-10-31T13:58:00+00:00"



def test_root_timestamps_are_preserved_when_profile_omits_them() -> None:
    projection = {
        "workspace_id": 1,
        "claim_id": 53,
        "version_number": 1,
        "source_snapshot_id": "registry-snapshot-root-timestamps",
        "generated_at": "2026-10-31T14:00:00+00:00",
        "registry_generated_at": "2026-10-31T13:58:00+00:00",
        "evidence_profile": {
            "registered_object_count": 8,
            "evidence_type_counts": {"TRADE": 8},
        },
        "provenance": {},
        "metadata": {},
    }

    compact = ClaimOperationsService._compact_registry_snapshot_for_persistence(
        projection,
        workspace_id=1,
        claim_id=53,
        version_number=1,
    )
    summary = ClaimOperationsService._adapt_registry_snapshot(compact)

    assert summary.generated_at == "2026-10-31T14:00:00+00:00"
    assert summary.registry_generated_at == "2026-10-31T13:58:00+00:00"

def test_tps_output_states_survive_claim_summary_adaptation() -> None:
    output_states = {
        "pnl_distribution": "COMPUTED",
        "p_and_l_distribution": "COMPUTED",
        "profit_factor": "INSUFFICIENT",
    }
    metadata = SimpleNamespace(
        derived_output_states=output_states,
        derived_output_metadata={},
        generated_at="2026-10-31T14:00:00+00:00",
    )
    metrics = SimpleNamespace(
        metadata=metadata,
        derived_outputs={
            "pnl_distribution": {
                "observations": 4,
                "minimum": 10.0,
                "maximum": 200.0,
                "mean": 123.75,
            }
        },
    )
    result = SimpleNamespace(
        mode=SimpleNamespace(value="CLAIM"),
        claim_metrics=metrics,
        metadata=metadata,
    )

    summary = ClaimOperationsService._adapt_tps_result(result)

    assert summary.derived_output_states == output_states
    assert summary.derived_outputs["pnl_distribution"]["observations"] == 4
    assert summary.derived_output_metadata == {}
