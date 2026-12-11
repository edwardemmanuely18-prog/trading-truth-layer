from __future__ import annotations

from app.services.public_trust_layer_v2.commercial_entitlements import ptl_features_required

import json
import re
from datetime import datetime, timezone
from typing import Any, Mapping

from sqlalchemy import text

from app.services.investigation_center_v2.domain.report_distribution import (
    ReportDistributionConflict,
    sha256_json,
    verify_event_chain,
)


class PTLIISHandoffNotFound(LookupError):
    """No active, accepted IIS-to-PTL handoff exists in this workspace."""


class PTLIISHandoffIntegrityNotEstablished(RuntimeError):
    """The IIS handoff or its exact approved disclosure cannot be verified."""


class PTLIISHandoffSourceUnavailable(RuntimeError):
    """The canonical IIS disclosure/handoff source cannot be read."""


_HEX_64 = re.compile(r"^[0-9a-f]{64}$", re.IGNORECASE)
_ALLOCATOR_DISCLOSURE_LAYERS = frozenset({"EXECUTIVE_SUMMARY", "INVESTIGATIVE_ASSESSMENT"})
_FORBIDDEN_ALLOCATOR_KEYS = (
    "canonical_id",
    "source_snapshot_ref",
    "content_sha256",
    "source_snapshot_sha256",
    "contract_hash",
    "document_sha256",
    "workspace_id",
    "workspace_ref",
    "investigation_id",
    "report_id",
    "document_id",
    "artifact_id",
    "generated_by",
    "hypothesis",
    "workpaper",
    "remediation_comment",
    "raw_payload",
    "provider_name",
    "counterparty_name",
    "account_number",
)


# This is a read-only projection over the existing IIS-08-05/08-06 objects.
# It deliberately selects only the exact PTL publication-authority handoff
# channel and the immutable report/disclosure/source-document bindings.
_HANDOFF_FROM_SQL = r"""
WITH latest AS (
    SELECT DISTINCT ON (workspace_id, investigation_id, distribution_id) *
    FROM ttl_iis_report_distribution_events_v2
    WHERE workspace_id = :workspace_id
      AND delivery_channel = 'PTL_PUBLICATION_HANDOFF'
      AND recipient_type = 'PTL_PUBLICATION_AUTHORITY'
      AND recipient_class = 'ALLOCATOR'
      AND purpose_code = 'PUBLICATION_REVIEW'
    ORDER BY workspace_id, investigation_id, distribution_id, event_sequence DESC
)
SELECT
    l.distribution_event_id,
    l.workspace_id,
    l.investigation_id,
    l.distribution_id,
    l.event_sequence,
    l.event_type,
    l.report_id,
    l.version_number,
    l.disclosure_id,
    l.disclosure_layer,
    l.recipient_class,
    l.recipient_type,
    l.recipient_ref,
    l.purpose_code,
    l.delivery_channel,
    l.required_approvals,
    l.distribution_snapshot_json,
    l.event_payload_json,
    l.event_sha256,
    l.previous_event_sha256,
    l.actor_user_id,
    l.actor_assignment_id,
    l.case_event_id,
    l.case_event_hash,
    l.created_at AS handoff_event_created_at,

    g.grant_id AS grant_id,
    g.report_id AS grant_report_id,
    g.version_number AS grant_version_number,
    g.disclosure_id AS grant_disclosure_id,
    g.disclosure_layer AS grant_disclosure_layer,
    g.recipient_class AS grant_recipient_class,
    g.recipient_type AS grant_recipient_type,
    g.recipient_ref AS grant_recipient_ref,
    g.purpose_code AS grant_purpose_code,
    g.delivery_channel AS grant_delivery_channel,
    g.projection_sha256 AS grant_projection_sha256,
    g.redaction_manifest_sha256 AS grant_redaction_manifest_sha256,
    g.policy_sha256 AS grant_policy_sha256,
    g.document_sha256 AS grant_document_sha256,
    g.contract_hash AS grant_contract_hash,
    g.source_snapshot_sha256 AS grant_source_snapshot_sha256,
    g.required_approvals AS grant_required_approvals,
    g.approved_count AS grant_approved_count,
    g.approval_manifest_json AS grant_approval_manifest_json,
    g.approval_manifest_sha256 AS grant_approval_manifest_sha256,
    g.approval_event_id AS grant_approval_event_id,
    g.approval_event_sha256 AS grant_approval_event_sha256,
    g.expires_at AS grant_expires_at,

    d.document_id AS disclosure_document_id,
    d.disclosure_layer AS stored_disclosure_layer,
    d.recipient_class AS stored_disclosure_recipient_class,
    d.projection_status AS disclosure_projection_status,
    d.projection_json AS disclosure_projection_json,
    d.projection_sha256 AS disclosure_projection_sha256,
    d.redaction_count AS disclosure_redaction_count,
    d.redaction_manifest_json AS disclosure_redaction_manifest_json,
    d.redaction_manifest_sha256 AS disclosure_redaction_manifest_sha256,
    d.policy_snapshot_json AS disclosure_policy_snapshot_json,
    d.policy_sha256 AS disclosure_policy_sha256,
    d.document_sha256 AS disclosure_document_sha256,
    d.contract_hash AS disclosure_contract_hash,
    d.source_snapshot_sha256 AS disclosure_source_snapshot_sha256,
    d.created_at AS disclosure_created_at,

    v.workflow_status AS report_workflow_status,
    v.audience AS report_source_audience,
    v.disclosure_layer AS report_source_disclosure_layer,
    v.contract_hash AS report_contract_hash,
    v.source_snapshot_sha256 AS report_source_snapshot_sha256,

    doc.document_json AS source_document_json,
    doc.document_id AS source_document_id,
    doc.document_sha256 AS source_document_sha256,
    doc.contract_hash AS source_document_contract_hash,
    doc.source_snapshot_sha256 AS source_document_snapshot_sha256,
    doc.section_count AS source_document_section_count,

    ce.event_id AS case_event_joined_id,
    ce.workspace_id AS case_event_workspace_id,
    ce.investigation_id AS case_event_investigation_id,
    ce.actor_id AS case_event_actor_id,
    ce.event_type AS case_event_type,
    ce.event_hash AS case_event_stored_hash,
    ce.payload_json AS case_event_payload_json,
    ce.aggregate_type AS case_event_aggregate_type,
    ce.aggregate_id AS case_event_aggregate_id
FROM latest l
LEFT JOIN ttl_iis_report_recipient_grants_v2 g
  ON g.workspace_id = l.workspace_id
 AND g.investigation_id = l.investigation_id
 AND g.distribution_id = l.distribution_id
LEFT JOIN ttl_iis_report_disclosures_v2 d
  ON d.workspace_id = l.workspace_id
 AND d.investigation_id = l.investigation_id
 AND d.report_id = l.report_id
 AND d.version_number = l.version_number
 AND d.disclosure_id = l.disclosure_id
LEFT JOIN ttl_iis_report_versions_v2 v
  ON v.workspace_id = l.workspace_id
 AND v.investigation_id = l.investigation_id
 AND v.report_id = l.report_id
 AND v.version_number = l.version_number
LEFT JOIN ttl_iis_report_documents_v2 doc
  ON doc.workspace_id = l.workspace_id
 AND doc.investigation_id = l.investigation_id
 AND doc.report_id = l.report_id
 AND doc.version_number = l.version_number
 AND doc.document_id = d.document_id
LEFT JOIN ttl_investigation_events_v2 ce
  ON ce.workspace_id = l.workspace_id
 AND ce.investigation_id = l.investigation_id
 AND ce.event_id = l.case_event_id
WHERE l.event_type = 'PTL_HANDOFF_RECORDED'
  AND l.event_payload_json ->> 'result' = 'ACCEPTED'
"""

_LIST_SQL = _HANDOFF_FROM_SQL + r"""
ORDER BY l.created_at DESC, l.distribution_id ASC
LIMIT :limit OFFSET :offset
"""

_DETAIL_SQL = _HANDOFF_FROM_SQL + r"""
  AND l.distribution_id = :distribution_id
ORDER BY l.created_at DESC
LIMIT 1
"""

_CHAIN_SQL = r"""
SELECT *
FROM ttl_iis_report_distribution_events_v2
WHERE workspace_id = :workspace_id
  AND investigation_id = :investigation_id
  AND distribution_id = :distribution_id
ORDER BY event_sequence ASC
"""


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError) as exc:
            raise PTLIISHandoffIntegrityNotEstablished(f"Stored {name} is not valid JSON.") from exc
    if not isinstance(value, Mapping):
        raise PTLIISHandoffIntegrityNotEstablished(f"Stored {name} is not a JSON object.")
    return dict(value)


def _sequence(value: Any, name: str) -> list[Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError) as exc:
            raise PTLIISHandoffIntegrityNotEstablished(f"Stored {name} is not valid JSON.") from exc
    if not isinstance(value, list):
        raise PTLIISHandoffIntegrityNotEstablished(f"Stored {name} is not a JSON array.")
    return value


def _as_utc(value: Any, name: str) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise PTLIISHandoffIntegrityNotEstablished(f"Stored {name} is not a valid timestamp.") from exc
    if not isinstance(value, datetime):
        raise PTLIISHandoffIntegrityNotEstablished(f"Stored {name} is not a timestamp.")
    if value.tzinfo is None or value.utcoffset() is None:
        raise PTLIISHandoffIntegrityNotEstablished(f"Stored {name} has no timezone.")
    return value.astimezone(timezone.utc)


def _digest(value: Any, name: str) -> str:
    rendered = str(value or "").strip().lower()
    if not _HEX_64.fullmatch(rendered):
        raise PTLIISHandoffIntegrityNotEstablished(f"Stored {name} is not a valid SHA-256 digest.")
    return rendered


def _equal(left: Any, right: Any) -> bool:
    return str(left if left is not None else "") == str(right if right is not None else "")


def _verify_approval_quorum(row: Mapping[str, Any], events: list[Mapping[str, Any]], snapshot: Mapping[str, Any]) -> None:
    required = int(snapshot.get("required_approvals") or 0)
    if required != 2 or int(row.get("grant_required_approvals") or 0) != required:
        raise PTLIISHandoffIntegrityNotEstablished("The PTL handoff is not bound to the IIS two-approver quorum.")

    manifest = _sequence(row.get("grant_approval_manifest_json"), "approval_manifest_json")
    if len(manifest) < required or len(manifest) != int(row.get("grant_approved_count") or 0):
        raise PTLIISHandoffIntegrityNotEstablished("The IIS approval manifest count does not match the recipient grant.")
    manifest_hash = _digest(row.get("grant_approval_manifest_sha256"), "grant approval manifest hash")
    if sha256_json(manifest) != manifest_hash:
        raise PTLIISHandoffIntegrityNotEstablished("The IIS approval manifest failed its canonical hash check.")

    by_event_id = {str(item.get("distribution_event_id") or ""): item for item in events}
    approval_event_id = str(row.get("grant_approval_event_id") or "")
    approval_event = by_event_id.get(approval_event_id)
    if approval_event is None or str(approval_event.get("event_type") or "") != "DISTRIBUTION_APPROVED":
        raise PTLIISHandoffIntegrityNotEstablished("The recipient grant does not resolve to its exact IIS approval event.")
    if str(approval_event.get("event_sha256") or "").lower() != _digest(
        row.get("grant_approval_event_sha256"), "grant approval event hash"
    ):
        raise PTLIISHandoffIntegrityNotEstablished("The recipient grant approval-event hash does not match the IIS event chain.")

    approval_payload = _mapping(approval_event.get("event_payload_json"), "approval event payload")
    if (
        int(approval_payload.get("approved_count") or 0) != len(manifest)
        or int(approval_payload.get("required_approvals") or 0) != required
        or str(approval_payload.get("approval_manifest_sha256") or "").lower() != manifest_hash
        or approval_payload.get("approval_manifest") != manifest
    ):
        raise PTLIISHandoffIntegrityNotEstablished("The approved IIS event does not bind the exact recipient-grant approval manifest.")

    approvals = [item for item in events if str(item.get("event_type") or "") == "DISTRIBUTION_APPROVAL_RECORDED"]
    approvals_by_user: dict[str, Mapping[str, Any]] = {}
    for item in approvals:
        payload = _mapping(item.get("event_payload_json"), "distribution approval payload")
        if str(payload.get("decision") or "").upper() != "APPROVE":
            continue
        user_id = str(item.get("actor_user_id") or "")
        if not user_id or user_id in approvals_by_user:
            raise PTLIISHandoffIntegrityNotEstablished("IIS approval events contain a missing or duplicate approving actor.")
        approvals_by_user[user_id] = item

    manifest_users: set[str] = set()
    for entry in manifest:
        if not isinstance(entry, Mapping):
            raise PTLIISHandoffIntegrityNotEstablished("The IIS approval manifest contains a malformed entry.")
        user_id = str(entry.get("approver_user_id") or "")
        if not user_id or user_id in manifest_users:
            raise PTLIISHandoffIntegrityNotEstablished("The IIS approval manifest contains a missing or duplicate approver.")
        manifest_users.add(user_id)
        approval = approvals_by_user.get(user_id)
        if approval is None:
            raise PTLIISHandoffIntegrityNotEstablished("An IIS approval manifest actor has no matching approved event.")
        if (
            str(entry.get("approval_event_id") or "") != str(approval.get("distribution_event_id") or "")
            or str(entry.get("approval_event_sha256") or "").lower() != str(approval.get("event_sha256") or "").lower()
        ):
            raise PTLIISHandoffIntegrityNotEstablished("An IIS approval manifest entry does not match its exact approval event.")
        payload = _mapping(approval.get("event_payload_json"), "distribution approval payload")
        if (
            str(entry.get("rationale_sha256") or "").lower() != sha256_json(payload.get("rationale"))
            or payload.get("recipient_identity_confirmed") is not True
            or payload.get("purpose_scope_confirmed") is not True
            or payload.get("projection_integrity_confirmed") is not True
        ):
            raise PTLIISHandoffIntegrityNotEstablished("An IIS approval event is missing its exact approval attestations.")

    if len(manifest_users) < required:
        raise PTLIISHandoffIntegrityNotEstablished("The PTL handoff approval quorum is not met.")


def _verify_candidate(row: Mapping[str, Any], events: list[Mapping[str, Any]], workspace_id: int) -> dict[str, Any]:
    """Verify IIS distribution, recipient grant, case event, disclosure and immutable report source."""
    events = sorted((dict(item) for item in events), key=lambda item: int(item.get("event_sequence") or 0))
    try:
        chain = verify_event_chain(events)
    except ReportDistributionConflict as exc:
        raise PTLIISHandoffIntegrityNotEstablished("The IIS distribution event chain failed canonical verification.") from exc
    if not chain.get("integrity_verified") or not chain.get("snapshot"):
        raise PTLIISHandoffIntegrityNotEstablished("The IIS distribution event chain is empty or cannot be verified.")

    snapshot = dict(chain["snapshot"])
    if str(snapshot.get("disclosure_layer") or "") not in _ALLOCATOR_DISCLOSURE_LAYERS:
        raise PTLIISHandoffIntegrityNotEstablished("The IIS disclosure layer is not permitted for allocator-facing PTL review.")
    stored_snapshot = _mapping(row.get("distribution_snapshot_json"), "distribution_snapshot_json")
    payload = _mapping(row.get("event_payload_json"), "handoff event payload")
    if snapshot != stored_snapshot:
        raise PTLIISHandoffIntegrityNotEstablished("The latest IIS handoff row differs from the immutable distribution snapshot.")

    # Workspace, case and report identities are compared raw internally; they are never emitted as PTL display fields.
    if int(snapshot.get("workspace_id") or -1) != int(workspace_id) or int(row.get("workspace_id") or -1) != int(workspace_id):
        raise PTLIISHandoffIntegrityNotEstablished("The IIS handoff workspace binding does not match the active PTL workspace.")
    for key in ("investigation_id", "distribution_id", "report_id", "version_number", "disclosure_id"):
        if not _equal(snapshot.get(key), row.get(key)):
            raise PTLIISHandoffIntegrityNotEstablished(f"The IIS handoff {key} binding is inconsistent.")
    for key in (
        "disclosure_layer",
        "recipient_class",
        "recipient_type",
        "recipient_ref",
        "purpose_code",
        "delivery_channel",
        "required_approvals",
    ):
        if not _equal(snapshot.get(key), row.get(key)):
            raise PTLIISHandoffIntegrityNotEstablished(f"The IIS handoff {key} row does not match its immutable snapshot.")

    if (
        str(row.get("event_type") or "") != "PTL_HANDOFF_RECORDED"
        or str(payload.get("result") or "").upper() != "ACCEPTED"
        or str(payload.get("publication_status") or "") != "PENDING_PTL_INDEPENDENT_REVIEW_NOT_PUBLISHED"
        or payload.get("public_url_created") is not False
        or str(snapshot.get("delivery_channel") or "") != "PTL_PUBLICATION_HANDOFF"
        or str(snapshot.get("recipient_type") or "") != "PTL_PUBLICATION_AUTHORITY"
        or str(snapshot.get("recipient_class") or "") != "ALLOCATOR"
        or str(snapshot.get("purpose_code") or "") != "PUBLICATION_REVIEW"
        or snapshot.get("publication_authorized") is not False
        or snapshot.get("external_delivery_performed_by_iis") is not False
    ):
        raise PTLIISHandoffIntegrityNotEstablished("The IIS handoff does not satisfy the accepted, unpublished PTL publication-authority contract.")

    latest_event = events[-1] if events else {}
    if str(latest_event.get("event_type") or "") != "PTL_HANDOFF_RECORDED":
        raise PTLIISHandoffIntegrityNotEstablished("A later IIS event supersedes or revokes this PTL handoff.")
    if (
        str(latest_event.get("distribution_event_id") or "") != str(row.get("distribution_event_id") or "")
        or int(latest_event.get("event_sequence") or 0) != int(row.get("event_sequence") or 0)
        or str(latest_event.get("event_sha256") or "").lower() != str(row.get("event_sha256") or "").lower()
        or str(latest_event.get("previous_event_sha256") or "") != str(row.get("previous_event_sha256") or "")
        or str(latest_event.get("actor_user_id") or "") != str(row.get("actor_user_id") or "")
        or str(latest_event.get("actor_assignment_id") or "") != str(row.get("actor_assignment_id") or "")
        or _mapping(latest_event.get("event_payload_json"), "latest distribution event payload") != payload
    ):
        raise PTLIISHandoffIntegrityNotEstablished("The selected handoff row differs from its exact final IIS distribution event.")

    # Bind the handoff event back to the canonical append-only case event ledger.
    case_payload = _mapping(row.get("case_event_payload_json"), "case event payload")
    if (
        str(row.get("case_event_joined_id") or "") != str(row.get("case_event_id") or "")
        or int(row.get("case_event_workspace_id") or -1) != int(workspace_id)
        or str(row.get("case_event_investigation_id") or "") != str(row.get("investigation_id") or "")
        or str(row.get("case_event_actor_id") or "") != str(row.get("actor_user_id") or "")
        or str(row.get("case_event_type") or "") != "INVESTIGATION_REPORT_PTL_HANDOFF_RECORDED"
        or str(row.get("case_event_aggregate_type") or "") != "CASE"
        or str(row.get("case_event_aggregate_id") or "") != str(row.get("investigation_id") or "")
        or str(row.get("case_event_stored_hash") or "").lower() != _digest(row.get("case_event_hash"), "distribution case-event hash")
        or str(case_payload.get("distribution_id") or "") != str(row.get("distribution_id") or "")
        or str(case_payload.get("distribution_event_id") or "") != str(row.get("distribution_event_id") or "")
        or str(case_payload.get("distribution_event_sha256") or "").lower() != str(row.get("event_sha256") or "").lower()
        or int(case_payload.get("event_sequence") or 0) != int(row.get("event_sequence") or 0)
        or str(case_payload.get("event_type") or "") != "PTL_HANDOFF_RECORDED"
    ):
        raise PTLIISHandoffIntegrityNotEstablished("The PTL handoff event is not bound to its exact IIS case-event ledger entry.")

    # The grant must match the exact immutable disclosure and report version.
    grant_required = (
        ("grant_report_id", "report_id"),
        ("grant_version_number", "version_number"),
        ("grant_disclosure_id", "disclosure_id"),
        ("grant_disclosure_layer", "disclosure_layer"),
        ("grant_recipient_class", "recipient_class"),
        ("grant_recipient_type", "recipient_type"),
        ("grant_recipient_ref", "recipient_ref"),
        ("grant_purpose_code", "purpose_code"),
        ("grant_delivery_channel", "delivery_channel"),
    )
    if not row.get("grant_id"):
        raise PTLIISHandoffIntegrityNotEstablished("The accepted IIS handoff has no active recipient grant.")
    for grant_key, snapshot_key in grant_required:
        if not _equal(row.get(grant_key), snapshot.get(snapshot_key)):
            raise PTLIISHandoffIntegrityNotEstablished("The IIS recipient grant does not match the immutable handoff snapshot.")

    for grant_key, snapshot_key in (
        ("grant_projection_sha256", "projection_sha256"),
        ("grant_redaction_manifest_sha256", "redaction_manifest_sha256"),
        ("grant_policy_sha256", "policy_sha256"),
        ("grant_document_sha256", "document_sha256"),
        ("grant_contract_hash", "contract_hash"),
        ("grant_source_snapshot_sha256", "source_snapshot_sha256"),
    ):
        if _digest(row.get(grant_key), grant_key) != _digest(snapshot.get(snapshot_key), snapshot_key):
            raise PTLIISHandoffIntegrityNotEstablished("The IIS recipient grant source hashes differ from the immutable handoff snapshot.")

    grant_expiry = _as_utc(row.get("grant_expires_at"), "recipient grant expiry")
    snapshot_expiry = _as_utc(snapshot.get("expires_at"), "immutable handoff snapshot expiry")
    if grant_expiry != snapshot_expiry:
        raise PTLIISHandoffIntegrityNotEstablished("The IIS recipient grant expiry differs from the immutable handoff snapshot.")

    _verify_approval_quorum(row, events, snapshot)

    # Exact IIS-08-05 disclosure projection, redaction manifest and policy snapshot.
    if (
        str(row.get("disclosure_projection_status") or "") != "PROJECTION_CREATED_NOT_PUBLISHED"
        or str(row.get("stored_disclosure_layer") or "") != str(snapshot.get("disclosure_layer") or "")
        or str(row.get("stored_disclosure_recipient_class") or "") != "ALLOCATOR"
        or not row.get("disclosure_document_id")
        or str(row.get("disclosure_document_id")) != str(row.get("source_document_id") or "")
    ):
        raise PTLIISHandoffIntegrityNotEstablished("The IIS disclosure is not the exact unpublished projection bound to this report version.")

    projection = _mapping(row.get("disclosure_projection_json"), "disclosure projection")
    redactions = _mapping(row.get("disclosure_redaction_manifest_json"), "disclosure redaction manifest")
    policy = _mapping(row.get("disclosure_policy_snapshot_json"), "disclosure policy snapshot")
    projection_hash = _digest(row.get("disclosure_projection_sha256"), "disclosure projection hash")
    redaction_hash = _digest(row.get("disclosure_redaction_manifest_sha256"), "disclosure redaction manifest hash")
    policy_hash = _digest(row.get("disclosure_policy_sha256"), "disclosure policy hash")
    if sha256_json(projection) != projection_hash or sha256_json(redactions) != redaction_hash or sha256_json(policy) != policy_hash:
        raise PTLIISHandoffIntegrityNotEstablished("The IIS projection, redaction manifest or policy snapshot failed canonical hash verification.")
    if (
        projection.get("schema_version") != "1.0"
        or str(projection.get("disclosure_id") or "") != str(row.get("disclosure_id") or "")
        or str(projection.get("disclosure_layer") or "") != str(row.get("disclosure_layer") or "")
        or projection.get("recipient_class") != "ALLOCATOR"
        or projection.get("projection_status") != "PROJECTION_CREATED_NOT_PUBLISHED"
        or projection.get("publication_authorized") is not False
        or not str(projection.get("publication_route") or "").startswith("NONE;")
        or not isinstance(projection.get("metadata"), Mapping)
        or not isinstance(projection.get("sections"), list)
        or not projection.get("sections")
        or not isinstance(projection.get("source_lineage"), Mapping)
    ):
        raise PTLIISHandoffIntegrityNotEstablished("The IIS disclosure projection does not satisfy the accepted PTL-safe projection contract.")
    if (
        policy.get("policy_id") != "IIS_REPORT_DISCLOSURE_POLICY"
        or policy.get("disclosure_layer") != str(snapshot.get("disclosure_layer") or "")
        or policy.get("recipient_class") != "ALLOCATOR"
        or policy.get("publication_authorized") is not False
        or policy.get("public_projection_supported") is not False
        or policy.get("external_distribution_supported") is not False
        or policy.get("canonical_source_payloads_copied") is not False
        or policy.get("authorization_rechecked_at_access") is not True
    ):
        raise PTLIISHandoffIntegrityNotEstablished("The IIS disclosure policy snapshot is not the approved projection-only policy.")
    manifest_entries = _sequence(redactions.get("entries"), "redaction manifest entries")
    if int(redactions.get("redaction_count") or 0) != int(row.get("disclosure_redaction_count") or 0) or len(manifest_entries) != int(row.get("disclosure_redaction_count") or 0):
        raise PTLIISHandoffIntegrityNotEstablished("The IIS redaction manifest count does not match its immutable disclosure row.")
    serialized_projection = json.dumps(projection, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).lower()
    if any(key in serialized_projection for key in _FORBIDDEN_ALLOCATOR_KEYS):
        raise PTLIISHandoffIntegrityNotEstablished("The allocator-safe IIS projection contains a forbidden internal identifier or source field.")

    # Report version and immutable source document remain exact and internally approved.
    if (
        str(row.get("report_workflow_status") or "").upper() != "APPROVED"
        or str(row.get("report_source_audience") or "").upper() not in {"INTERNAL_REVIEWER", "MANAGEMENT"}
        or str(row.get("report_source_disclosure_layer") or "") != str(row.get("disclosure_layer") or "")
        or _digest(row.get("report_contract_hash"), "report contract hash") != _digest(row.get("disclosure_contract_hash"), "disclosure contract hash")
        or _digest(row.get("report_source_snapshot_sha256"), "report source snapshot hash") != _digest(row.get("disclosure_source_snapshot_sha256"), "disclosure source snapshot hash")
    ):
        raise PTLIISHandoffIntegrityNotEstablished("The IIS report version is not the exact internally approved source for this handoff.")

    document = _mapping(row.get("source_document_json"), "immutable source report document")
    document_hash = _digest(row.get("source_document_sha256"), "source document hash")
    if (
        sha256_json(document) != document_hash
        or document_hash != _digest(row.get("disclosure_document_sha256"), "disclosure source document hash")
        or _digest(row.get("source_document_contract_hash"), "source document contract hash") != _digest(row.get("report_contract_hash"), "report contract hash")
        or _digest(row.get("source_document_snapshot_sha256"), "source document snapshot hash") != _digest(row.get("report_source_snapshot_sha256"), "report source snapshot hash")
        or len(_sequence(document.get("sections"), "source document sections")) != int(row.get("source_document_section_count") or -1)
    ):
        raise PTLIISHandoffIntegrityNotEstablished("The immutable IIS source report document failed its exact version/hash binding.")
    if int(_mapping(projection.get("source_report"), "projection source report").get("version_number") or 0) != int(snapshot.get("version_number") or 0):
        raise PTLIISHandoffIntegrityNotEstablished("The IIS disclosure projection source version does not match the handoff.")

    # The PTL surface receives only the already-redacted allocator projection and
    # explicit non-publication state. It never receives recipient refs, case IDs,
    # actor/assignment IDs, receipt refs, opaque source identifiers or raw PDFs.
    metadata = dict(projection["metadata"])
    lineage = dict(projection["source_lineage"])
    sections = list(projection["sections"])
    return {
        "handoff_id": str(snapshot["distribution_id"]),
        "review_state": "PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW",
        "publication_state": "NOT_PUBLISHED",
        "publication_authorized": False,
        "public_url_created": False,
        "handoff_recorded_at": _as_utc(row.get("handoff_event_created_at"), "handoff event creation time").isoformat(),
        "grant_expires_at": grant_expiry.isoformat(),
        "report": {
            "title": str(metadata.get("title") or "Institutional Investigation Disclosure"),
            "report_type": str(metadata.get("report_type") or "INVESTIGATION_REPORT"),
            "version_number": int(snapshot["version_number"]),
            "disclosure_layer": str(snapshot["disclosure_layer"]),
            "source_report_version": str(metadata.get("version") or snapshot["version_number"]),
            "effective_at": metadata.get("effective_at"),
            "created_at": metadata.get("created_at"),
        },
        "approval": {
            "quorum_status": "VERIFIED",
            "required_approvals": int(row.get("grant_required_approvals") or 0),
            "approved_count": int(row.get("grant_approved_count") or 0),
        },
        "integrity": {
            "distribution_event_chain": "VERIFIED",
            "case_event_binding": "VERIFIED",
            "recipient_grant": "VERIFIED",
            "approval_manifest": "VERIFIED",
            "disclosure_projection": "VERIFIED",
            "redaction_manifest": "VERIFIED",
            "disclosure_policy": "VERIFIED",
            "immutable_source_document": "VERIFIED",
            "projection_sha256_prefix": projection_hash[:16],
            "document_sha256_prefix": document_hash[:16],
            "redaction_count": int(row.get("disclosure_redaction_count") or 0),
        },
        "projection": {
            "metadata": metadata,
            "source_lineage": lineage,
            "sections": sections,
        },
        "disclosure_created_at": _as_utc(row.get("disclosure_created_at"), "disclosure creation time").isoformat(),
        "purpose": "PUBLICATION_REVIEW",
        "audience": "ALLOCATOR_REDACTED_PREVIEW",
        "limitations": [
            "This handoff is an IIS-approved internal report disclosure projection, not a PTL publication approval.",
            "PTL has not approved public or allocator access through this handoff.",
            "No public URL, share link or recipient access route has been created by PTL.",
            "The report's canonical findings, conclusions and evidence links remain governed by IIS and their source domains.",
            "No automatic association to a PTL institution, fund, strategy or public claim is inferred.",
        ],
    }


def _load_candidate_bundle(db, workspace_id: int, row: Mapping[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    events = db.execute(
        text(_CHAIN_SQL),
        {
            "workspace_id": int(workspace_id),
            "investigation_id": str(row.get("investigation_id") or ""),
            "distribution_id": str(row.get("distribution_id") or ""),
        },
    ).mappings().all()
    return dict(row), [dict(item) for item in events]


@ptl_features_required('feature.public_trust.page.institutional_reports_certificates_evidence_packages.access')
def list_ptl_iis_disclosure_handoffs(
    db,
    *,
    workspace_id: int,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    if page < 1 or page_size < 1 or page_size > 50:
        raise ValueError("page must be at least 1 and page_size must be between 1 and 50")
    try:
        rows = db.execute(
            text(_LIST_SQL),
            {"workspace_id": int(workspace_id), "limit": int(page_size) + 1, "offset": (int(page) - 1) * int(page_size)},
        ).mappings().all()
        has_next = len(rows) > page_size
        items: list[dict[str, Any]] = []
        for candidate in rows[:page_size]:
            row, events = _load_candidate_bundle(db, workspace_id, candidate)
            try:
                item = _verify_candidate(row, events, workspace_id)
            except (PTLIISHandoffIntegrityNotEstablished, ReportDistributionConflict, ValueError, TypeError, KeyError):
                # Keep a minimal internal integrity alert in this elevated-only
                # inbox; never return unverified report metadata or projection content.
                item = {
                    "handoff_id": str(candidate.get("distribution_id") or ""),
                    "review_state": "BLOCKED_INTEGRITY_NOT_ESTABLISHED",
                    "publication_state": "NOT_PUBLISHED",
                    "publication_authorized": False,
                    "public_url_created": False,
                    "handoff_recorded_at": _as_utc(candidate.get("handoff_event_created_at"), "handoff event creation time").isoformat(),
                    "report": None,
                    "approval": {"quorum_status": "NOT_ESTABLISHED"},
                    "integrity": {"status": "NOT_ESTABLISHED"},
                    "projection": None,
                    "limitations": ["The IIS handoff could not be completely verified. Its report content is withheld from this PTL review response."],
                }
            if item["review_state"] == "PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW":
                expiry = _as_utc(item["grant_expires_at"], "recipient grant expiry")
                if expiry <= datetime.now(timezone.utc):
                    item = {
                        "handoff_id": item["handoff_id"],
                        "review_state": "EXPIRED_BEFORE_PTL_REVIEW",
                        "publication_state": "NOT_PUBLISHED",
                        "publication_authorized": False,
                        "public_url_created": False,
                        "handoff_recorded_at": item["handoff_recorded_at"],
                        "report": None,
                        "approval": {"quorum_status": "VERIFIED"},
                        "integrity": {"status": "VERIFIED"},
                        "projection": None,
                        "limitations": ["The IIS recipient grant expired before PTL independent review. Report content is withheld."],
                    }
            items.append(item)
        return {
            "items": items,
            "page": int(page),
            "page_size": int(page_size),
            "has_next": has_next,
            "items_returned": len(items),
            "review_authority_required": "PUBLIC_TRUST_LAYER:PUBLISH",
            "publication_performed": False,
        }
    except (PTLIISHandoffIntegrityNotEstablished, ReportDistributionConflict):
        raise
    except Exception as exc:
        raise PTLIISHandoffSourceUnavailable("The canonical IIS disclosure handoff source is temporarily unavailable.") from exc


@ptl_features_required('feature.public_trust.page.institutional_reports_certificates_evidence_packages.access')
def get_ptl_iis_disclosure_handoff(
    db,
    *,
    workspace_id: int,
    handoff_id: str,
) -> dict[str, Any]:
    normalized = str(handoff_id or "").strip()
    if not normalized or len(normalized) > 256 or not normalized.startswith("IIS-RPT-DIST-"):
        raise PTLIISHandoffNotFound("Investigation disclosure handoff not found.")
    try:
        candidate = db.execute(
            text(_DETAIL_SQL),
            {"workspace_id": int(workspace_id), "distribution_id": normalized},
        ).mappings().first()
        if candidate is None:
            raise PTLIISHandoffNotFound("Investigation disclosure handoff not found.")
        row, events = _load_candidate_bundle(db, workspace_id, candidate)
        item = _verify_candidate(row, events, workspace_id)
        if _as_utc(item["grant_expires_at"], "recipient grant expiry") <= datetime.now(timezone.utc):
            raise PTLIISHandoffNotFound("Investigation disclosure handoff not found.")
        return {**item, "review_authority_required": "PUBLIC_TRUST_LAYER:PUBLISH", "publication_performed": False}
    except PTLIISHandoffNotFound:
        raise
    except (PTLIISHandoffIntegrityNotEstablished, ReportDistributionConflict):
        raise
    except (ValueError, TypeError, KeyError) as exc:
        raise PTLIISHandoffIntegrityNotEstablished("The IIS handoff contains malformed or inconsistent source fields.") from exc
    except Exception as exc:
        raise PTLIISHandoffSourceUnavailable("The canonical IIS disclosure handoff source is temporarily unavailable.") from exc


__all__ = [
    "PTLIISHandoffNotFound",
    "PTLIISHandoffIntegrityNotEstablished",
    "PTLIISHandoffSourceUnavailable",
    "list_ptl_iis_disclosure_handoffs",
    "get_ptl_iis_disclosure_handoff",
]
