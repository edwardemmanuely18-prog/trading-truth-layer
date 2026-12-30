from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.services.claim_operations_v2.claim_service import (
    ClaimOperationsService,
    _compact_trust_intelligence_for_persistence,
    _prepare_snapshot_bundle_for_persistence,
)


@dataclass(frozen=True)
class _SnapshotBundle:
    trust_intelligence: dict[str, Any]
    snapshot_marker: str = "preserve"


def _trust_intelligence_payload() -> dict[str, Any]:
    return {
        "claim_scoped_marker": {"claim_id": 59, "version_number": 1},
        "workspace_claim_monitoring": {
            "pillar_intelligence": [{"pillar": "TRADING", "history": [1, 2, 3]}],
            "workspace_claims": [{"claim_id": index} for index in range(100)],
        },
        "workspace_claim_lineage_graph": {"nodes": [{"id": index} for index in range(100)]},
        "pillar_trust_state_evolution_graph": {"states": [{"state": "ESTABLISHED"}]},
        "canonical_state": {
            "claim_id": 59,
            "pillar_states": [
                {"pillar": "TRADING", "state": "ESTABLISHED", "intelligence": {"large": [1, 2, 3]}}
            ],
        },
        "subdomains": {"TI-01": {"pillar_relationships": [{"from": "TRADING", "to": "RISK"}]}},
    }


def test_ti_persistence_compactor_removes_only_workspace_read_model_expansions():
    source = _trust_intelligence_payload()
    compact = _compact_trust_intelligence_for_persistence(source)

    assert "workspace_claim_monitoring" in source
    assert "workspace_claim_lineage_graph" in source
    assert "pillar_trust_state_evolution_graph" in source

    assert "workspace_claim_monitoring" not in compact
    assert "workspace_claim_lineage_graph" not in compact
    assert "pillar_trust_state_evolution_graph" not in compact
    assert compact["claim_scoped_marker"] == source["claim_scoped_marker"]
    assert compact["canonical_state"]["claim_id"] == 59
    assert compact["canonical_state"]["pillar_states"][0]["state"] == "ESTABLISHED"
    assert "intelligence" not in compact["canonical_state"]["pillar_states"][0]


def test_snapshot_bundle_is_compacted_before_serialization_without_mutating_live_bundle():
    source = _trust_intelligence_payload()
    bundle = _SnapshotBundle(trust_intelligence=source)

    persistence_bundle = _prepare_snapshot_bundle_for_persistence(bundle)

    assert persistence_bundle is not bundle
    assert persistence_bundle.snapshot_marker == "preserve"
    assert "workspace_claim_monitoring" not in persistence_bundle.trust_intelligence
    assert "workspace_claim_lineage_graph" not in persistence_bundle.trust_intelligence

    # The live bundle remains complete for materialization output and PTL reads.
    assert bundle.trust_intelligence is source
    assert "workspace_claim_monitoring" in bundle.trust_intelligence
    assert "workspace_claim_lineage_graph" in bundle.trust_intelligence



def test_persisted_evidence_snapshot_is_summary_only_and_does_not_copy_registry_records():
    raw_record = {
        "canonical_evidence_id": "ev-1",
        "canonical_payload": {"statement": "large retained source payload"},
        "provenance_payload": {"provider": "example"},
    }
    source = {
        "workspace_id": 7,
        "claim_id": 59,
        "version_number": 1,
        "source_snapshot_id": "registry-snapshot-1",
        "evidence": {"identity": [raw_record]},
        "evidence_profile": {"registered_object_count": 1},
        "observed_scope": {"evidence_count": 1},
        "provenance": {"source_count": 1},
        "metadata": {"projection_mode": "CANONICAL_SUMMARY_ONLY"},
    }

    persisted = ClaimOperationsService._compact_registry_snapshot_for_persistence(
        source,
        workspace_id=7,
        claim_id=59,
        version_number=1,
    )

    assert persisted["evidence_profile"]["registered_object_count"] == 1
    assert "evidence" not in persisted
    assert "canonical_payload" not in str(persisted)
    assert "provenance_payload" not in str(persisted)
    # Compaction is a persistence-boundary projection and must not mutate the
    # in-memory registry envelope used by materialization and verification.
    assert source["evidence"]["identity"][0] is raw_record
