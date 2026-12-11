from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.services.investigation_center_v2.contracts.case_closure import (
    CaseClosureRequest,
    CaseClosureDecision,
    CaseReopeningRequest,
    CaseReopeningDecision,
)


def test_closed_with_outstanding_actions_requires_explicit_owned_due_date_treatment():
    with pytest.raises(ValidationError):
        CaseClosureRequest(
            disposition="CLOSED_WITH_OUTSTANDING_ACTIONS",
            rationale="The investigation is complete within scope and outstanding actions remain accountable.",
            idempotency_key="close-req-0001",
        )
    request = CaseClosureRequest(
        disposition="CLOSED_WITH_OUTSTANDING_ACTIONS",
        rationale="The investigation is complete within scope and outstanding actions remain accountable.",
        outstanding_action_treatment="OWNED_WITH_DUE_DATES",
        idempotency_key="close-req-0002",
    )
    assert request.disposition == "CLOSED_WITH_OUTSTANDING_ACTIONS"


def test_closure_and_decision_rationales_reject_contact_details():
    with pytest.raises(ValidationError):
        CaseClosureRequest(
            disposition="RESOLVED",
            rationale="The investigation is complete; contact owner@example.com for more details.",
            idempotency_key="close-req-0003",
        )
    with pytest.raises(ValidationError):
        CaseClosureDecision(
            decision="APPROVE",
            rationale="Approved; see https://example.com for further information.",
            idempotency_key="close-dec-0001",
        )


def test_reopening_requires_opaque_source_reference_and_reason():
    with pytest.raises(ValidationError):
        CaseReopeningRequest(
            reason_code="MATERIAL_NEW_EVIDENCE",
            rationale="A material new source record changes the prior investigative basis.",
            trigger_references=({
                "source_domain": "EVIDENCE_REGISTRY",
                "object_type": "EVIDENCE_RECORD",
                "canonical_ref": "https://example.com/evidence/1",
                "relevance_statement": "The source contradicts a material prior conclusion.",
            },),
            idempotency_key="reopen-req-0001",
        )
    request = CaseReopeningRequest(
        reason_code="FAILED_ACTION",
        rationale="The previously validated corrective action has failed and requires reassessment.",
        trigger_references=({
            "source_domain": "IIS",
            "object_type": "ACTION",
            "canonical_ref": "IIS-ACT-00000001",
            "version_ref": "2",
            "relevance_statement": "The action failure may materially affect the closed investigation outcome.",
        },),
        idempotency_key="reopen-req-0002",
    )
    assert request.reason_code == "FAILED_ACTION"
    with pytest.raises(ValidationError):
        CaseReopeningDecision(
            decision="APPROVE",
            rationale="The reopening is approved under the documented trigger and reassessment scope.",
            idempotency_key="reopen-dec-0001",
            extra="forbidden",
        )
