"""Deferred B4.3 Institutional Assurance unit/contract tests.

These tests are included in the installation package but are intentionally not
executed during schema/application installation. Run them only in the later
integrated B1-B4 acceptance phase with the approved test environment.
"""
from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone
from uuid import uuid4

from app.services.artifact_integrity_v2 import assurance
from app.services.artifact_integrity_v2.canonical import canonical_json_sha256


class _FakeResult:
    def __init__(self, rows=None, scalar=None):
        self._rows = list(rows or [])
        self._scalar = scalar

    def mappings(self):
        return self

    def all(self):
        return list(self._rows)

    def scalar_one_or_none(self):
        return self._scalar


class _EventSession:
    """Small deterministic session fake for event-chain boundary tests only."""

    def __init__(self):
        self.events = []

    def execute(self, statement, params=None):
        sql = str(statement)
        params = dict(params or {})
        if "pg_advisory_xact_lock" in sql:
            return _FakeResult(scalar=None)
        if "FROM public.ttl_artifact_integrity_assurance_events_v2" in sql:
            if "idempotency_key=:idempotency_key" in sql:
                rows = [
                    event for event in self.events
                    if event["idempotency_key"] == params.get("idempotency_key")
                ]
            else:
                rows = sorted(self.events, key=lambda item: item["sequence_number"])
                limit = params.get("max_events_plus_one")
                if limit is not None:
                    rows = rows[:limit]
            return _FakeResult(rows=rows)
        if "INSERT INTO public.ttl_artifact_integrity_assurance_events_v2" in sql:
            self.events.append(params)
            return _FakeResult()
        raise AssertionError(f"Unexpected SQL in fake session: {sql[:160]}")


class AssuranceCanonicalizationTests(unittest.TestCase):
    def test_derived_idempotency_key_is_bounded_and_safe(self):
        original = "request-key-" + "x" * 100
        key = assurance._derived_idempotency("case-close", original)
        self.assertLessEqual(len(key), 128)
        self.assertRegex(key, r"^[A-Za-z0-9._:-]{8,128}$")

    def test_json_object_rejects_non_object(self):
        with self.assertRaises(assurance.AssuranceIntegrityError):
            assurance._json_object(["not", "an", "object"], "assessment")

    def test_json_object_rejects_noncanonical_key(self):
        with self.assertRaises(ValueError):
            assurance._json_object({"contains space": True}, "assessment")

    def test_finding_snapshot_is_order_stable(self):
        row_a = {
            "finding_id": uuid4(), "sequence_number": 1, "finding_code": "OBJECT_MISSING",
            "severity": "HIGH", "certainty": "CANDIDATE", "provider_id": "provider-a",
            "object_key": "workspaces/7/a", "version_id": "v1", "artifact_id": None,
            "artifact_version": None, "expected_sha256": None, "observed_sha256": None,
            "expected_byte_length": None, "observed_byte_length": None, "detail_json": {},
        }
        row_b = {
            **row_a, "finding_id": uuid4(), "sequence_number": 2,
            "finding_code": "OBJECT_ORPHAN_CANDIDATE", "severity": "MEDIUM",
        }
        digest_forward, _ = assurance._finding_snapshot([row_a, row_b])
        digest_reverse, _ = assurance._finding_snapshot([row_b, row_a])
        self.assertEqual(digest_forward, digest_reverse)
        self.assertEqual(len(digest_forward), 64)

    def test_proposal_state_machine_retains_decision_link(self):
        proposal_id = uuid4()
        decision_id = uuid4()
        events = [
            {
                "event_id": proposal_id, "event_type": "DISPOSITION_PROPOSED",
                "actor_user_id": 10,
                "event_payload_json": {
                    "finding_id": "finding-1",
                    "disposition_code": "ESCALATE",
                    "rationale": "Escalate this unresolved preservation discrepancy.",
                },
            },
            {
                "event_id": decision_id, "event_type": "DISPOSITION_APPROVED",
                "actor_user_id": 11, "related_event_id": proposal_id,
                "event_payload_json": {
                    "proposal_event_id": str(proposal_id),
                    "decision": "APPROVE",
                    "rationale": "Approve escalation pending independent evidence review.",
                },
            },
        ]
        states = assurance._proposal_states(events)
        state = states[str(proposal_id)]
        self.assertEqual(state["decision"], "APPROVED")
        self.assertEqual(state["decided_by_user_id"], 11)
        self.assertEqual(state["decision_event_id"], str(decision_id))

    def test_proposal_state_machine_rejects_duplicate_pending_finding(self):
        finding_id = str(uuid4())
        events = [
            {
                "event_id": uuid4(), "event_type": "DISPOSITION_PROPOSED", "actor_user_id": 10,
                "event_payload_json": {"finding_id": finding_id, "disposition_code": "ESCALATE", "rationale": "Escalate pending independent evidence review."},
            },
            {
                "event_id": uuid4(), "event_type": "DISPOSITION_PROPOSED", "actor_user_id": 12,
                "event_payload_json": {"finding_id": finding_id, "disposition_code": "EVIDENCE_INSUFFICIENT", "rationale": "Request additional evidence before the disposition decision."},
            },
        ]
        with self.assertRaises(assurance.AssuranceIntegrityError):
            assurance._proposal_states(events)

    def test_proposal_state_machine_rejects_a_second_approval_for_same_finding(self):
        finding_id = str(uuid4())
        first_proposal = uuid4()
        first_decision = uuid4()
        second_proposal = uuid4()
        events = [
            {
                "event_id": first_proposal, "event_type": "DISPOSITION_PROPOSED", "actor_user_id": 10,
                "event_payload_json": {"finding_id": finding_id, "disposition_code": "ESCALATE", "rationale": "Escalate this unresolved preservation discrepancy."},
            },
            {
                "event_id": first_decision, "event_type": "DISPOSITION_APPROVED", "actor_user_id": 11,
                "related_event_id": first_proposal,
                "event_payload_json": {"proposal_event_id": str(first_proposal), "decision": "APPROVE", "rationale": "Approve escalation pending independent provider evidence."},
            },
            {
                "event_id": second_proposal, "event_type": "DISPOSITION_PROPOSED", "actor_user_id": 12,
                "event_payload_json": {"finding_id": finding_id, "disposition_code": "EVIDENCE_INSUFFICIENT", "rationale": "Attempt a second disposition after approval."},
            },
        ]
        with self.assertRaises(assurance.AssuranceIntegrityError):
            assurance._proposal_states(events)

    def test_proposal_state_machine_rejects_decision_without_prior_proposal(self):
        proposal_id = uuid4()
        events = [{
            "event_id": uuid4(), "event_type": "DISPOSITION_APPROVED", "actor_user_id": 11,
            "related_event_id": proposal_id,
            "event_payload_json": {"proposal_event_id": str(proposal_id), "decision": "APPROVE", "rationale": "Decision cannot refer to a nonexistent proposal."},
        }]
        with self.assertRaises(assurance.AssuranceIntegrityError):
            assurance._proposal_states(events)

    def test_event_chain_accepts_initial_open_event_and_verifies_hash(self):
        session = _EventSession()
        workspace_id = 7
        case_id = uuid4()
        actor_id = 10
        receipt = assurance._append_event(
            session,
            workspace_id=workspace_id,
            case_id=case_id,
            event_type="CASE_OPENED",
            actor_user_id=actor_id,
            payload={"source_result_status": "LIMITED", "finding_count": 0},
            idempotency_key="open:test-key-001",
        )
        self.assertEqual(receipt.sequence_number, 1)
        self.assertIsNone(receipt.previous_event_sha256)
        verified = assurance._verified_event_chain(session, workspace_id, case_id)
        self.assertEqual(len(verified), 1)
        self.assertEqual(verified[0]["event_type"], "CASE_OPENED")
        self.assertEqual(verified[0]["event_sha256"], receipt.event_sha256)

    def test_event_chain_rejects_payload_tampering(self):
        session = _EventSession()
        workspace_id = 7
        case_id = uuid4()
        assurance._append_event(
            session,
            workspace_id=workspace_id,
            case_id=case_id,
            event_type="CASE_OPENED",
            actor_user_id=10,
            payload={"source_result_status": "LIMITED"},
            idempotency_key="open:test-key-002",
        )
        session.events[0]["event_payload_json"] = json.dumps({"source_result_status": "COMPLETE"})
        with self.assertRaises(assurance.AssuranceIntegrityError):
            assurance._verified_event_chain(session, workspace_id, case_id)

    def test_event_payload_size_is_bounded(self):
        session = _EventSession()
        with self.assertRaises(ValueError):
            assurance._append_event(
                session,
                workspace_id=7,
                case_id=uuid4(),
                event_type="CASE_OPENED",
                actor_user_id=10,
                payload={"reason": "x" * assurance._MAX_EVENT_PAYLOAD_BYTES},
                idempotency_key="open:test-key-003",
            )
        self.assertEqual(session.events, [])

    def test_canonical_hash_function_is_sha256_hex(self):
        digest = canonical_json_sha256({"event_type": "CASE_OPENED", "sequence_number": 1})
        self.assertRegex(digest, r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
