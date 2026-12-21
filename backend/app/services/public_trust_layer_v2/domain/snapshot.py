from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID


def canonical_snapshot_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=_json_default)


def _json_default(value: Any) -> Any:
    if isinstance(value, (datetime,)):
        return value.astimezone(timezone.utc).isoformat() if value.tzinfo else value.replace(tzinfo=timezone.utc).isoformat()
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(f"Unsupported snapshot value type: {type(value).__name__}")


def canonical_snapshot_sha256(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_snapshot_json(payload).encode("utf-8")).hexdigest()


def build_draft_snapshot(
    *,
    publication_id: UUID,
    publication_version: int,
    workspace_id: int,
    subject: dict[str, Any],
    profile_configuration: dict[str, Any],
    relationships: list[dict[str, Any]],
    created_by_user_id: int,
    ownership_structure: dict[str, Any] | None = None,
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Build a non-public draft snapshot; no recipient or disclosure is implied."""
    captured_at = created_at or datetime.now(timezone.utc)
    ownership_included = "ownership_and_structure" in set(profile_configuration.get("included_sections", []))
    ownership_projection = None
    if ownership_included:
        if ownership_structure is None:
            ownership_projection = {
                "availability": "NOT_RECORDED",
                "lifecycle_state": "NOT_ASSESSED",
                "source_classification": "NO_SUBJECT_DECLARATION",
                "independent_verification": "NOT_ESTABLISHED",
                "structure_payload": None,
                "payload_sha256": None,
            }
        else:
            ownership_projection = {
                "availability": "AVAILABLE",
                "lifecycle_state": ownership_structure.get("lifecycle_state"),
                "source_classification": ownership_structure.get("source_classification"),
                "independent_verification": "NOT_ESTABLISHED",
                "record_version": ownership_structure.get("record_version"),
                "structure_payload": ownership_structure.get("structure_payload"),
                "payload_sha256": ownership_structure.get("payload_sha256"),
                "attestation": ownership_structure.get("attestation"),
                "review": ownership_structure.get("review"),
                "withdrawal": ownership_structure.get("withdrawal"),
            }
    payload = {
        "schema_version": 1,
        "snapshot_kind": "DRAFT_PREVIEW",
        "identity": {
            "publication_id": str(publication_id),
            "publication_version": int(publication_version),
            "publication_type": "SUBJECT_PROFILE",
            "workspace_id": int(workspace_id),
            "subject_id": str(subject["subject_id"]),
            "subject_type": str(subject["subject_type"]),
            "subject_code": str(subject["subject_code"]),
        },
        "scope": {
            "profile_version": int(subject["version"]),
            "subject_status": str(subject["profile_status"]),
            "included_sections": list(profile_configuration.get("included_sections", [])),
            "section_order": list(profile_configuration.get("section_order", [])),
        },
        "canonical_sources": {
            "claim_operations": [],
            "verification": [],
            "evidence_registry": [],
            "trust_intelligence": [],
            "market_environment": [],
            "investigation_centre": [],
        },
        "disclosure": {
            "audience_class": None,
            "purpose_code": None,
            "permitted_fields": [],
            "redactions": [],
            "external_access_enabled": False,
        },
        "approval": {
            "publication_eligibility": "NOT_EVALUATED",
            "institutional_approval": "NOT_REQUESTED",
            "ttl_approval": "NOT_REQUESTED",
        },
        "publication": {
            "lifecycle_state": "DRAFT",
            "published_at": None,
            "valid_from": None,
            "valid_to": None,
            "public_route": None,
        },
        "subject_projection": {
            "display_name": str(subject["display_name"]),
            "legal_name": subject.get("legal_name"),
            "jurisdiction": subject.get("jurisdiction"),
            "website_url": subject.get("website_url"),
            "description": subject.get("description"),
            **({"account_identity": subject.get("account_identity")} if str(subject.get("subject_type") or "").upper() == "ACCOUNT" and isinstance(subject.get("account_identity"), dict) else {}),
            **({"ownership_and_structure": ownership_projection} if ownership_projection is not None else {}),
        },
        "subject_relationships": list(relationships),
        "audit": {
            "created_by_user_id": int(created_by_user_id),
            "created_at": captured_at.astimezone(timezone.utc).isoformat(),
        },
    }
    return payload
