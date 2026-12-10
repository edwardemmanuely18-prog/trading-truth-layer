from __future__ import annotations

from copy import deepcopy

import pytest

from app.services.investigation_center_v2.policies.lifecycle_policy import validate_transition
from app.services.investigation_center_v2.domain.case_closure import (
    CaseClosureConflict,
    CLOSURE_STATUS_BY_DISPOSITION,
    evaluate_closure_readiness,
    lifecycle_event_hash,
    sha256_json,
    verify_lifecycle_chain,
)


def _ready_inputs():
    return {
        "case": {"status": "REPORTING", "authority_status": "AUTHORIZED"},
        "mandate": {"status": "APPROVED", "mandate_version": 1},
        "scope": {"status": "APPROVED", "scope_version_id": "IIS-SCOPE-01"},
        "jurisdiction": {"total": 1, "in_scope": 1, "blocking": 0},
        "workplan": {"status": "APPROVED", "workplan_id": "IIS-WP-01"},
        "findings": [{"finding_id": "F-1", "workflow_status": "APPROVED"}],
        "conclusions": [{"conclusion_id": "C-1", "workflow_status": "APPROVED"}],
        "actions": [],
        "approved_report": {"workflow_status": "APPROVED", "contract_hash": "a" * 64,
                             "source_snapshot_sha256": "b" * 64,
                             "source_snapshot_json": {"snapshot_id": "IIS-SNAPSHOT-01"}},
        "generation": {"generation_run_id": "IIS-RPT-GEN-00000001", "document_id": "DOC-1",
                        "artifact_id": "ART-1", "document_sha256": "c" * 64,
                        "artifact_sha256": "d" * 64, "artifact_byte_length": 100,
                        "report_contract_hash": "a" * 64, "source_snapshot_sha256": "b" * 64,
                        "source_snapshot_id": "IIS-SNAPSHOT-01"},
        "referrals": [],
    }


def test_readiness_requires_reporting_stage_and_exact_generation_lineage():
    values = _ready_inputs()
    result = evaluate_closure_readiness(**values)
    assert result["ready"] is True
    values["generation"]["source_snapshot_sha256"] = "e" * 64
    result = evaluate_closure_readiness(**values)
    assert result["ready"] is False
    assert "REPORT_GENERATION_ARTIFACT" in {b["code"] for b in result["blockers"]}


def test_readiness_blocks_unreviewed_findings_incomplete_jurisdiction_and_unaccountable_actions():
    values = _ready_inputs()
    values["findings"].append({"finding_id": "F-2", "workflow_status": "UNDER_REVIEW"})
    values["jurisdiction"] = {"total": 2, "in_scope": 1, "blocking": 1}
    values["actions"] = [{"action_id": "A-1", "current_status": "OUTSTANDING", "action_plan": {}}]
    result = evaluate_closure_readiness(**values)
    codes = {b["code"] for b in result["blockers"]}
    assert {"FINDINGS_REVIEWED", "JURISDICTION_IN_SCOPE", "OUTSTANDING_ACTION_ACCOUNTABILITY"} <= codes


def test_closure_dispositions_map_to_distinct_case_states():
    assert CLOSURE_STATUS_BY_DISPOSITION == {
        "RESOLVED": "RESOLVED",
        "CLOSED_WITH_OUTSTANDING_ACTIONS": "CLOSED",
        "REFERRED": "REFERRED",
        "DEFERRED": "DEFERRED",
        "CANCELLED": "CANCELLED",
    }


def test_lifecycle_chain_detects_tampering_and_sequence_gaps():
    payload1 = {"request": "closure"}
    h1 = lifecycle_event_hash(lifecycle_id="L-1", sequence=1, event_type="CLOSURE_REQUESTED",
                              payload=payload1, previous_hash=None, actor_user_id="U1", actor_assignment_id="AS1")
    payload2 = {"decision": "approve"}
    h2 = lifecycle_event_hash(lifecycle_id="L-1", sequence=2, event_type="CLOSURE_APPROVAL_RECORDED",
                              payload=payload2, previous_hash=h1, actor_user_id="U2", actor_assignment_id="AS2")
    rows = [
        {"lifecycle_id": "L-1", "event_sequence": 1, "event_type": "CLOSURE_REQUESTED", "event_payload_json": payload1,
         "actor_user_id": "U1", "actor_assignment_id": "AS1", "event_sha256": h1, "previous_event_sha256": None},
        {"lifecycle_id": "L-1", "event_sequence": 2, "event_type": "CLOSURE_APPROVAL_RECORDED", "event_payload_json": payload2,
         "actor_user_id": "U2", "actor_assignment_id": "AS2", "event_sha256": h2, "previous_event_sha256": h1},
    ]
    assert verify_lifecycle_chain(rows)["verified"] is True
    tampered = deepcopy(rows)
    tampered[1]["event_payload_json"]["decision"] = "reject"
    with pytest.raises(CaseClosureConflict):
        verify_lifecycle_chain(tampered)
    gap = deepcopy(rows)
    gap[1]["event_sequence"] = 3
    with pytest.raises(CaseClosureConflict):
        verify_lifecycle_chain(gap)


def test_all_final_dispositions_support_only_approved_reopening_path():
    for closed_state in ("CLOSED", "RESOLVED", "REFERRED", "DEFERRED", "CANCELLED"):
        assert validate_transition(closed_state, "REOPENED") == (closed_state, "REOPENED")
    with pytest.raises(Exception):
        validate_transition("CANCELLED", "ACTIVE_INVESTIGATION")
