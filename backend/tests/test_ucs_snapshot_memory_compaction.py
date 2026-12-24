from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.services.claim_operations_v2.claim_service import (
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
