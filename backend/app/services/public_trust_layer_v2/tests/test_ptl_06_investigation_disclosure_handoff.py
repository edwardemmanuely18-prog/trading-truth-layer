from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

import pytest

from app.services.investigation_center_v2.domain.report_distribution import (
    ReportDistributionConflict,
    distribution_event_hash,
    sha256_json,
)
from app.services.public_trust_layer_v2.services.investigation_disclosure_handoff_service import (
    PTLIISHandoffIntegrityNotEstablished,
    PTLIISHandoffNotFound,
    _ALLOCATOR_DISCLOSURE_LAYERS,
    _CHAIN_SQL,
    _DETAIL_SQL,
    _LIST_SQL,
    _verify_candidate,
    get_ptl_iis_disclosure_handoff,
    list_ptl_iis_disclosure_handoffs,
)


def _hex(seed: str) -> str:
    return sha256_json(seed)


def _build_bundle(*, expires_delta: timedelta | None = None):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    expires_at = now + (expires_delta or timedelta(days=2))
    workspace_id = 731
    investigation_id = "IIS-CASE-PTL06-0001"
    distribution_id = "IIS-RPT-DIST-PTL06-0001"
    report_id = "IIS-RPT-PTL06-0001"
    disclosure_id = "IIS-RPT-DISC-PTL06-0001"
    recipient_ref = "PTL-PUBLICATION-AUTHORITY-REFERENCE"
    disclosure_layer = "EXECUTIVE_SUMMARY"
    recipient_class = "ALLOCATOR"
    recipient_type = "PTL_PUBLICATION_AUTHORITY"
    purpose_code = "PUBLICATION_REVIEW"
    delivery_channel = "PTL_PUBLICATION_HANDOFF"

    document = {
        "schema_version": "1.0",
        "metadata": {"title": "Internal source report metadata"},
        "sections": [
            {"section_id": "executive_summary", "title": "Executive Summary", "content": "Source report body."},
            {"section_id": "limitations", "title": "Limitations", "content": "Source report limitations."},
        ],
        "source_lineage": {"internal_reference": "not projected"},
    }
    document_hash = sha256_json(document)
    contract_hash = _hex("report-contract")
    source_snapshot_hash = _hex("report-source-snapshot")

    projection = {
        "schema_version": "1.0",
        "disclosure_id": disclosure_id,
        "disclosure_layer": disclosure_layer,
        "recipient_class": "ALLOCATOR",
        "projection_status": "PROJECTION_CREATED_NOT_PUBLISHED",
        "publication_authorized": False,
        "publication_route": "NONE; PUBLIC OR ALLOCATOR DISTRIBUTION REQUIRES PTL AUTHORIZATION",
        "source_report": {"version_number": 1},
        "metadata": {
            "title": "Institutional Investigation — Executive Summary",
            "report_type": "INVESTIGATION_REPORT",
            "version": "1",
            "created_at": now.isoformat(),
            "effective_at": now.isoformat(),
        },
        "source_lineage": {
            "captured_at": now.isoformat(),
            "source_count": 2,
            "method_count": 1,
            "method_summaries": ["Approved report method summary"],
            "limitations": ["A historical source limitation remains."],
            "evidence_reference_policy": "PERMITTED_REFERENCE_SUMMARY_ONLY",
        },
        "sections": [
            {"section_id": "executive_summary", "title": "Executive Summary", "summary": "Redacted and approved summary."},
            {"section_id": "limitations", "title": "Limitations", "summary": "Known limitations are disclosed."},
        ],
        "projection_created_at": now.isoformat(),
    }
    redactions = {"schema_version": "1.0", "entries": [], "redaction_count": 0, "reason_counts": {}}
    policy = {
        "policy_id": "IIS_REPORT_DISCLOSURE_POLICY",
        "policy_version": "1.0.0",
        "disclosure_layer": disclosure_layer,
        "recipient_class": "ALLOCATOR",
        "publication_authorized": False,
        "public_projection_supported": False,
        "external_distribution_supported": False,
        "section_selection": "SERVER_ALLOWLIST_WITH_OPTIONAL_REQUESTED_SUBSET",
        "field_policy": "RECURSIVE_FIELD_RESTRICTIONS_AND_FAIL_CLOSED_SECTION_PROJECTION",
        "manual_redactions_are_additive_only": True,
        "canonical_source_payloads_copied": False,
        "authorization_rechecked_at_access": True,
    }
    projection_hash = sha256_json(projection)
    redaction_hash = sha256_json(redactions)
    policy_hash = sha256_json(policy)

    snapshot = {
        "workspace_id": workspace_id,
        "investigation_id": investigation_id,
        "distribution_id": distribution_id,
        "report_id": report_id,
        "version_number": 1,
        "disclosure_id": disclosure_id,
        "disclosure_layer": disclosure_layer,
        "recipient_class": recipient_class,
        "recipient_type": recipient_type,
        "recipient_ref": recipient_ref,
        "purpose_code": purpose_code,
        "delivery_channel": delivery_channel,
        "required_approvals": 2,
        "projection_sha256": projection_hash,
        "redaction_manifest_sha256": redaction_hash,
        "policy_sha256": policy_hash,
        "document_sha256": document_hash,
        "contract_hash": contract_hash,
        "source_snapshot_sha256": source_snapshot_hash,
        "expires_at": expires_at.isoformat(),
        "publication_authorized": False,
        "external_delivery_performed_by_iis": False,
    }

    events: list[dict] = []
    previous_hash = None

    def append_event(event_type: str, event_payload: dict, actor: str, assignment: str):
        nonlocal previous_hash
        sequence = len(events) + 1
        event_id = f"IIS-RPT-DIST-EVT-PTL06-{sequence:02d}"
        digest = distribution_event_hash(
            distribution_id=distribution_id,
            sequence=sequence,
            event_type=event_type,
            snapshot=snapshot,
            payload=event_payload,
            previous_hash=previous_hash,
            actor_user_id=actor,
            actor_assignment_id=assignment,
        )
        row = {
            "distribution_event_id": event_id,
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "distribution_id": distribution_id,
            "event_sequence": sequence,
            "event_type": event_type,
            "distribution_snapshot_json": copy.deepcopy(snapshot),
            "event_payload_json": copy.deepcopy(event_payload),
            "event_sha256": digest,
            "previous_event_sha256": previous_hash,
            "actor_user_id": actor,
            "actor_assignment_id": assignment,
        }
        events.append(row)
        previous_hash = digest
        return row

    append_event("DISTRIBUTION_REQUESTED", {"request": "PTL review request"}, "requester-1", "assignment-requester")
    first_payload = {
        "decision": "APPROVE",
        "rationale": "Independent reviewer one approves the scoped handoff.",
        "recipient_identity_confirmed": True,
        "purpose_scope_confirmed": True,
        "projection_integrity_confirmed": True,
    }
    first_approval = append_event("DISTRIBUTION_APPROVAL_RECORDED", first_payload, "approver-1", "assignment-1")
    second_payload = {
        "decision": "APPROVE",
        "rationale": "Independent reviewer two approves the scoped handoff.",
        "recipient_identity_confirmed": True,
        "purpose_scope_confirmed": True,
        "projection_integrity_confirmed": True,
    }
    second_approval = append_event("DISTRIBUTION_APPROVAL_RECORDED", second_payload, "approver-2", "assignment-2")
    manifest = [
        {
            "approver_user_id": "approver-1",
            "approval_event_id": first_approval["distribution_event_id"],
            "approval_event_sha256": first_approval["event_sha256"],
            "rationale_sha256": sha256_json(first_payload["rationale"]),
            "recipient_identity_confirmed": True,
            "purpose_scope_confirmed": True,
            "projection_integrity_confirmed": True,
        },
        {
            "approver_user_id": "approver-2",
            "approval_event_id": second_approval["distribution_event_id"],
            "approval_event_sha256": second_approval["event_sha256"],
            "rationale_sha256": sha256_json(second_payload["rationale"]),
            "recipient_identity_confirmed": True,
            "purpose_scope_confirmed": True,
            "projection_integrity_confirmed": True,
        },
    ]
    manifest_hash = sha256_json(manifest)
    approved_event = append_event(
        "DISTRIBUTION_APPROVED",
        {
            "approved_count": 2,
            "required_approvals": 2,
            "approval_manifest_sha256": manifest_hash,
            "approval_manifest": manifest,
        },
        "approver-2",
        "assignment-2",
    )
    handoff_payload = {
        "result": "ACCEPTED",
        "ptl_intake_ref": "PTL-INTAKE-REFERENCE-01",
        "receipt_ref": "IIS-RECEIPT-REFERENCE-01",
        "rationale": "The controlled report disclosure is handed to PTL for independent review.",
        "publication_status": "PENDING_PTL_INDEPENDENT_REVIEW_NOT_PUBLISHED",
        "public_url_created": False,
    }
    handoff_event = append_event("PTL_HANDOFF_RECORDED", handoff_payload, "iis-officer", "assignment-iis-officer")

    case_payload = {
        "distribution_id": distribution_id,
        "distribution_event_id": handoff_event["distribution_event_id"],
        "distribution_event_sha256": handoff_event["event_sha256"],
        "event_sequence": handoff_event["event_sequence"],
        "event_type": "PTL_HANDOFF_RECORDED",
        "report_id": report_id,
        "version_number": 1,
        "disclosure_id": disclosure_id,
        "recipient_ref": recipient_ref,
        "purpose_code": purpose_code,
        "delivery_channel": delivery_channel,
        **handoff_payload,
    }
    case_event_hash = _hex("immutable-case-event-hash")

    candidate = {
        "distribution_event_id": handoff_event["distribution_event_id"],
        "workspace_id": workspace_id,
        "investigation_id": investigation_id,
        "distribution_id": distribution_id,
        "event_sequence": handoff_event["event_sequence"],
        "event_type": handoff_event["event_type"],
        "report_id": report_id,
        "version_number": 1,
        "disclosure_id": disclosure_id,
        "disclosure_layer": disclosure_layer,
        "recipient_class": recipient_class,
        "recipient_type": recipient_type,
        "recipient_ref": recipient_ref,
        "purpose_code": purpose_code,
        "delivery_channel": delivery_channel,
        "required_approvals": 2,
        "distribution_snapshot_json": copy.deepcopy(snapshot),
        "event_payload_json": copy.deepcopy(handoff_payload),
        "event_sha256": handoff_event["event_sha256"],
        "previous_event_sha256": handoff_event["previous_event_sha256"],
        "actor_user_id": handoff_event["actor_user_id"],
        "actor_assignment_id": handoff_event["actor_assignment_id"],
        "case_event_id": "iis-event:PTL06-CASE-EVENT",
        "case_event_hash": case_event_hash,
        "handoff_event_created_at": now,
        "grant_id": "IIS-RPT-GRANT-PTL06-0001",
        "grant_report_id": report_id,
        "grant_version_number": 1,
        "grant_disclosure_id": disclosure_id,
        "grant_disclosure_layer": disclosure_layer,
        "grant_recipient_class": recipient_class,
        "grant_recipient_type": recipient_type,
        "grant_recipient_ref": recipient_ref,
        "grant_purpose_code": purpose_code,
        "grant_delivery_channel": delivery_channel,
        "grant_projection_sha256": projection_hash,
        "grant_redaction_manifest_sha256": redaction_hash,
        "grant_policy_sha256": policy_hash,
        "grant_document_sha256": document_hash,
        "grant_contract_hash": contract_hash,
        "grant_source_snapshot_sha256": source_snapshot_hash,
        "grant_required_approvals": 2,
        "grant_approved_count": 2,
        "grant_approval_manifest_json": manifest,
        "grant_approval_manifest_sha256": manifest_hash,
        "grant_approval_event_id": approved_event["distribution_event_id"],
        "grant_approval_event_sha256": approved_event["event_sha256"],
        "grant_expires_at": expires_at,
        "disclosure_document_id": "IIS-RPT-DOC-PTL06-0001",
        "stored_disclosure_layer": disclosure_layer,
        "stored_disclosure_recipient_class": "ALLOCATOR",
        "disclosure_projection_status": "PROJECTION_CREATED_NOT_PUBLISHED",
        "disclosure_projection_json": projection,
        "disclosure_projection_sha256": projection_hash,
        "disclosure_redaction_count": 0,
        "disclosure_redaction_manifest_json": redactions,
        "disclosure_redaction_manifest_sha256": redaction_hash,
        "disclosure_policy_snapshot_json": policy,
        "disclosure_policy_sha256": policy_hash,
        "disclosure_document_sha256": document_hash,
        "disclosure_contract_hash": contract_hash,
        "disclosure_source_snapshot_sha256": source_snapshot_hash,
        "disclosure_created_at": now,
        "report_workflow_status": "APPROVED",
        "report_source_audience": "INTERNAL_REVIEWER",
        "report_source_disclosure_layer": disclosure_layer,
        "report_contract_hash": contract_hash,
        "report_source_snapshot_sha256": source_snapshot_hash,
        "source_document_json": document,
        "source_document_id": "IIS-RPT-DOC-PTL06-0001",
        "source_document_sha256": document_hash,
        "source_document_contract_hash": contract_hash,
        "source_document_snapshot_sha256": source_snapshot_hash,
        "source_document_section_count": 2,
        "case_event_joined_id": "iis-event:PTL06-CASE-EVENT",
        "case_event_workspace_id": workspace_id,
        "case_event_investigation_id": investigation_id,
        "case_event_actor_id": handoff_event["actor_user_id"],
        "case_event_type": "INVESTIGATION_REPORT_PTL_HANDOFF_RECORDED",
        "case_event_stored_hash": case_event_hash,
        "case_event_payload_json": case_payload,
        "case_event_aggregate_type": "CASE",
        "case_event_aggregate_id": investigation_id,
    }
    return candidate, events, workspace_id


def test_exact_accepted_two_approver_handoff_returns_unpublished_redacted_projection():
    candidate, events, workspace_id = _build_bundle()
    result = _verify_candidate(candidate, events, workspace_id)
    assert result["review_state"] == "PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW"
    assert result["publication_state"] == "NOT_PUBLISHED"
    assert result["publication_authorized"] is False
    assert result["public_url_created"] is False
    assert result["approval"] == {"quorum_status": "VERIFIED", "required_approvals": 2, "approved_count": 2}
    assert result["integrity"]["distribution_event_chain"] == "VERIFIED"
    assert result["integrity"]["case_event_binding"] == "VERIFIED"
    assert len(result["projection"]["sections"]) == 2
    serialized = str(result).lower()
    for forbidden in ("investigation_id", "report_id", "document_id", "recipient_ref", "source_snapshot_sha256", "receipt_ref", "ptl_intake_ref", "approver_user_id"):
        assert forbidden not in serialized


def test_wrong_workspace_fails_closed():
    candidate, events, workspace_id = _build_bundle()
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id + 1)


def test_modified_latest_row_payload_cannot_diverge_from_immutable_chain():
    candidate, events, workspace_id = _build_bundle()
    candidate["event_payload_json"]["public_url_created"] = True
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_missing_case_event_pairing_fails_closed():
    candidate, events, workspace_id = _build_bundle()
    candidate["case_event_joined_id"] = "iis-event:different-event"
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_recipient_grant_expiry_must_match_immutable_distribution_snapshot():
    candidate, events, workspace_id = _build_bundle()
    candidate["grant_expires_at"] = datetime.now(timezone.utc) + timedelta(days=10)
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_approval_quorum_must_have_two_distinct_approvers():
    candidate, events, workspace_id = _build_bundle()
    manifest = candidate["grant_approval_manifest_json"]
    manifest[1]["approver_user_id"] = manifest[0]["approver_user_id"]
    candidate["grant_approval_manifest_sha256"] = sha256_json(manifest)
    # Keep the grant event and manifest intentionally inconsistent.
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_projection_must_remain_unpublished_and_policy_restricted():
    candidate, events, workspace_id = _build_bundle()
    projection = copy.deepcopy(candidate["disclosure_projection_json"])
    projection["publication_authorized"] = True
    candidate["disclosure_projection_json"] = projection
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_non_approved_internal_report_version_is_not_disclosable():
    candidate, events, workspace_id = _build_bundle()
    candidate["report_workflow_status"] = "DRAFT"
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_immutable_source_document_hash_is_required():
    candidate, events, workspace_id = _build_bundle()
    candidate["source_document_json"]["sections"][0]["content"] = "Changed source document"
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_distribution_event_chain_tampering_is_rejected():
    candidate, events, workspace_id = _build_bundle()
    events[1]["event_payload_json"]["rationale"] = "Mutated after approval"
    # PTL deliberately normalizes canonical IIS chain failures into its own
    # fail-closed integrity boundary; raw IIS exception details do not escape.
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_detailed_workpapers_never_enter_allocator_projection():
    candidate, events, workspace_id = _build_bundle()
    candidate["disclosure_layer"] = "DETAILED_WORKPAPERS"
    candidate["distribution_snapshot_json"]["disclosure_layer"] = "DETAILED_WORKPAPERS"
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_expired_grant_remains_withheld_in_list_projection():
    candidate, events, workspace_id = _build_bundle(expires_delta=timedelta(days=-1))
    result = _verify_candidate(candidate, events, workspace_id)
    assert result["review_state"] == "PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW"
    assert result["grant_expires_at"] < datetime.now(timezone.utc).isoformat()


def test_allocator_disclosure_layer_allowlist_excludes_detailed_workpapers():
    assert _ALLOCATOR_DISCLOSURE_LAYERS == {"EXECUTIVE_SUMMARY", "INVESTIGATIVE_ASSESSMENT"}
    assert "DETAILED_WORKPAPERS" not in _ALLOCATOR_DISCLOSURE_LAYERS


def test_sql_projection_is_select_only_and_explicitly_workspace_scoped():
    for statement in (_LIST_SQL, _DETAIL_SQL, _CHAIN_SQL):
        normalized = statement.upper()
        assert "SELECT" in normalized
        assert "WHERE WORKSPACE_ID = :WORKSPACE_ID" in normalized or "WHERE WORKSPACE_ID=:WORKSPACE_ID" in normalized
        assert not any(token in normalized for token in (" INSERT ", " UPDATE ", " DELETE ", " CREATE ", " ALTER ", " DROP "))
    assert "PTL_PUBLICATION_HANDOFF" in _LIST_SQL
    assert "PTL_PUBLICATION_AUTHORITY" in _LIST_SQL
    assert "PUBLICATION_REVIEW" in _LIST_SQL


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None


class _FakeDB:
    def __init__(self, candidate, events):
        self.candidate = candidate
        self.events = events
        self.calls = []

    def execute(self, statement, params):
        self.calls.append((str(statement), params))
        sql = str(statement)
        if "FROM ttl_iis_report_distribution_events_v2" in sql and "ORDER BY event_sequence ASC" in sql:
            assert params["workspace_id"] == self.candidate["workspace_id"]
            return _FakeResult(self.events)
        if "AND l.distribution_id = :distribution_id" in sql:
            if params["workspace_id"] != self.candidate["workspace_id"] or params["distribution_id"] != self.candidate["distribution_id"]:
                return _FakeResult([])
            return _FakeResult([self.candidate])
        if "LIMIT :limit OFFSET :offset" in sql:
            assert params["workspace_id"] == self.candidate["workspace_id"]
            return _FakeResult([self.candidate])
        raise AssertionError(f"Unexpected SQL: {sql[:160]}")


def test_detail_endpoint_service_returns_exact_active_handoff():
    candidate, events, workspace_id = _build_bundle()
    db = _FakeDB(candidate, events)
    result = get_ptl_iis_disclosure_handoff(db, workspace_id=workspace_id, handoff_id=candidate["distribution_id"])
    assert result["review_authority_required"] == "PUBLIC_TRUST_LAYER:PUBLISH"
    assert result["publication_performed"] is False


def test_detail_lookup_does_not_reveal_unrecognized_handoff_reference():
    candidate, events, workspace_id = _build_bundle()
    db = _FakeDB(candidate, events)
    with pytest.raises(PTLIISHandoffNotFound):
        get_ptl_iis_disclosure_handoff(db, workspace_id=workspace_id, handoff_id="not-a-handoff")
    assert db.calls == []


def test_list_is_bounded_and_does_not_return_expired_report_content():
    candidate, events, workspace_id = _build_bundle(expires_delta=timedelta(days=-1))
    db = _FakeDB(candidate, events)
    result = list_ptl_iis_disclosure_handoffs(db, workspace_id=workspace_id, page=1, page_size=25)
    assert result["items"][0]["review_state"] == "EXPIRED_BEFORE_PTL_REVIEW"
    assert result["items"][0]["report"] is None
    assert result["items"][0]["projection"] is None
    assert result["publication_performed"] is False


def test_list_and_detail_reject_unbounded_pagination_or_identifier():
    candidate, events, workspace_id = _build_bundle()
    db = _FakeDB(candidate, events)
    with pytest.raises(ValueError):
        list_ptl_iis_disclosure_handoffs(db, workspace_id=workspace_id, page=0, page_size=25)
    with pytest.raises(ValueError):
        list_ptl_iis_disclosure_handoffs(db, workspace_id=workspace_id, page=1, page_size=51)
    with pytest.raises(PTLIISHandoffNotFound):
        get_ptl_iis_disclosure_handoff(db, workspace_id=workspace_id, handoff_id="IIS-RPT-DIST-" + ("x" * 300))


def test_rejected_handoff_payload_is_not_accepted_for_ptl_review():
    candidate, events, workspace_id = _build_bundle()
    candidate["event_payload_json"]["result"] = "REJECTED"
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_grant_must_match_exact_report_version_and_disclosure():
    candidate, events, workspace_id = _build_bundle()
    candidate["grant_version_number"] = 2
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_missing_recipient_grant_withholds_all_report_content():
    candidate, events, workspace_id = _build_bundle()
    candidate["grant_id"] = None
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_case_event_payload_must_bind_exact_distribution_event_hash():
    candidate, events, workspace_id = _build_bundle()
    candidate["case_event_payload_json"]["distribution_event_sha256"] = _hex("different-handoff-event")
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)


def test_detail_does_not_return_expired_recipient_grant():
    candidate, events, workspace_id = _build_bundle(expires_delta=timedelta(days=-1))
    db = _FakeDB(candidate, events)
    with pytest.raises(PTLIISHandoffNotFound):
        get_ptl_iis_disclosure_handoff(db, workspace_id=workspace_id, handoff_id=candidate["distribution_id"])


def test_list_withholds_projection_for_a_corrupt_candidate():
    candidate, events, workspace_id = _build_bundle()
    candidate["source_document_json"]["sections"][0]["content"] = "Tampered source report"
    db = _FakeDB(candidate, events)
    result = list_ptl_iis_disclosure_handoffs(db, workspace_id=workspace_id, page=1, page_size=25)
    assert result["items"][0]["review_state"] == "BLOCKED_INTEGRITY_NOT_ESTABLISHED"
    assert result["items"][0]["report"] is None
    assert result["items"][0]["projection"] is None
    assert "withheld" in result["items"][0]["limitations"][0].lower()


def test_later_iis_revocation_event_removes_handoff_from_reviewable_state():
    candidate, events, workspace_id = _build_bundle()
    previous = events[-1]
    payload = {"rationale": "Recipient access was revoked after handoff."}
    sequence = int(previous["event_sequence"]) + 1
    digest = distribution_event_hash(
        distribution_id=candidate["distribution_id"],
        sequence=sequence,
        event_type="DISTRIBUTION_REVOKED",
        snapshot=candidate["distribution_snapshot_json"],
        payload=payload,
        previous_hash=previous["event_sha256"],
        actor_user_id="iis-revoker",
        actor_assignment_id="assignment-revoker",
    )
    events.append({
        "distribution_event_id": "IIS-RPT-DIST-EVT-PTL06-REVOKED",
        "workspace_id": workspace_id,
        "investigation_id": candidate["investigation_id"],
        "distribution_id": candidate["distribution_id"],
        "event_sequence": sequence,
        "event_type": "DISTRIBUTION_REVOKED",
        "distribution_snapshot_json": copy.deepcopy(candidate["distribution_snapshot_json"]),
        "event_payload_json": payload,
        "event_sha256": digest,
        "previous_event_sha256": previous["event_sha256"],
        "actor_user_id": "iis-revoker",
        "actor_assignment_id": "assignment-revoker",
    })
    with pytest.raises(PTLIISHandoffIntegrityNotEstablished):
        _verify_candidate(candidate, events, workspace_id)
