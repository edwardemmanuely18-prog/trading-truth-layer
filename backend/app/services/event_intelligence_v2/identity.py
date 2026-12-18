from __future__ import annotations

"""Deterministic source identity helpers for Canonical Event Intelligence V2.

These functions deduplicate observations from the same exact source-native key.
They deliberately do not infer that different source records describe the same
real-world occurrence. Cross-source event identity requires explicit governed
adjudication.
"""

from collections.abc import Mapping
from hashlib import sha256
import json
from typing import Any

from app.schemas.subject_pillar_profile_v2 import CanonicalObjectReference


def _reference_identity(reference: CanonicalObjectReference | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(reference, CanonicalObjectReference):
        value = reference.model_dump()
    elif isinstance(reference, Mapping):
        value = dict(reference)
    else:
        raise TypeError("source_reference must be a canonical object reference.")
    required = ("workspace_id", "owner_domain", "object_type", "canonical_id")
    if any(value.get(key) in (None, "") for key in required):
        raise ValueError("source_reference must include workspace, owner domain, object type and canonical ID.")
    normalized = {
        "workspace_id": int(value["workspace_id"]),
        "owner_domain": str(value["owner_domain"]).strip().upper(),
        "object_type": str(value["object_type"]).strip().upper(),
        "canonical_id": str(value["canonical_id"]).strip(),
    }
    if (
        not normalized["owner_domain"]
        or len(normalized["owner_domain"]) > 96
        or not normalized["object_type"]
        or len(normalized["object_type"]) > 64
        or not normalized["canonical_id"]
        or len(normalized["canonical_id"]) > 512
    ):
        raise ValueError("source_reference fields must remain non-empty and within canonical limits after normalization.")
    version = value.get("version")
    snapshot_id = value.get("snapshot_id")
    normalized["version"] = (str(version).strip() or None) if version is not None else None
    normalized["snapshot_id"] = (str(snapshot_id).strip() or None) if snapshot_id is not None else None
    if normalized["version"] is not None and len(normalized["version"]) > 128:
        raise ValueError("source_reference version exceeds 128 characters.")
    if normalized["snapshot_id"] is not None and len(normalized["snapshot_id"]) > 512:
        raise ValueError("source_reference snapshot_id exceeds 512 characters.")
    return normalized


def source_event_identity_fingerprint(
    *,
    workspace_id: int,
    source_reference: CanonicalObjectReference | Mapping[str, Any],
    source_event_id: str,
) -> str:
    """Return a stable fingerprint for one exact source-native event identity.

    Event title, description, event time, observed time and ingestion time are
    intentionally excluded. Different source IDs are never silently merged.
    """
    if isinstance(workspace_id, bool) or int(workspace_id) < 1:
        raise ValueError("workspace_id must be positive.")
    reference = _reference_identity(source_reference)
    if reference["workspace_id"] != int(workspace_id):
        raise ValueError("source_reference workspace_id does not match workspace_id.")
    normalized_source_event_id = str(source_event_id or "").strip()
    if not normalized_source_event_id or len(normalized_source_event_id) > 512:
        raise ValueError("source_event_id must contain 1 to 512 characters.")

    identity = {
        "workspace_id": int(workspace_id),
        "source_owner_domain": reference["owner_domain"],
        "source_object_type": reference["object_type"],
        "source_canonical_id": reference["canonical_id"],
        "source_event_id": normalized_source_event_id,
        "identity_contract": "TTL-EVENT-SOURCE-IDENTITY-1",
    }
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return "sha256:" + sha256(canonical.encode("utf-8")).hexdigest()


def source_observation_fingerprint(
    *,
    workspace_id: int,
    source_reference: CanonicalObjectReference | Mapping[str, Any],
    observation_idempotency_key: str,
) -> str:
    """Return a stable idempotency fingerprint for one observation in a source vintage."""
    if isinstance(workspace_id, bool) or int(workspace_id) < 1:
        raise ValueError("workspace_id must be positive.")
    reference = _reference_identity(source_reference)
    if reference["workspace_id"] != int(workspace_id):
        raise ValueError("source_reference workspace_id does not match workspace_id.")
    key = str(observation_idempotency_key or "").strip()
    if len(key) < 8 or len(key) > 256:
        raise ValueError("observation_idempotency_key must contain 8 to 256 characters.")
    identity = {
        "workspace_id": int(workspace_id),
        "source_owner_domain": reference["owner_domain"],
        "source_object_type": reference["object_type"],
        "source_canonical_id": reference["canonical_id"],
        "source_version": reference["version"],
        "source_snapshot_id": reference["snapshot_id"],
        "observation_idempotency_key": key,
        "identity_contract": "TTL-EVENT-OBSERVATION-2",
    }
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return "sha256:" + sha256(canonical.encode("utf-8")).hexdigest()


__all__ = [
    "source_event_identity_fingerprint",
    "source_observation_fingerprint",
]
