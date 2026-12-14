from __future__ import annotations

import re
from collections.abc import Mapping
from uuid import UUID
from typing import Any

PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY = "provider_reporting_artifact_lineage"
PROVIDER_REPORTING_ARTIFACT_LINEAGE_VERSION = "TTL_PROVIDER_REPORTING_ARTIFACT_LINEAGE_V1"
_ALLOWED_CLASSIFICATIONS = {"INTERNAL", "CONFIDENTIAL", "RESTRICTED"}
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def validate_provider_reporting_artifact_lineage(
    value: Any,
    *,
    workspace_id: int | None,
) -> dict[str, Any] | None:
    """Validate and return the bounded Provider Reporting ownership reference.

    The source artifact identity and Artifact Integrity V2 identity deliberately
    remain separate. This object is a lineage pointer, not a storage pointer or
    a second artifact registry record.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError("Provider Reporting artifact lineage must be a mapping")
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
        raise ValueError("Provider Reporting lineage requires a positive evidence workspace")

    required_text = (
        "reporting_connection_id",
        "provider_connection_id",
        "provider_id",
        "report_id",
        "source_artifact_id",
        "artifact_integrity_artifact_id",
        "artifact_integrity_manifest_sha256",
        "artifact_integrity_registration_key",
        "artifact_integrity_classification",
    )
    result: dict[str, Any] = {
        "contract_version": value.get("contract_version"),
        "workspace_id": value.get("workspace_id"),
    }
    if result["contract_version"] != PROVIDER_REPORTING_ARTIFACT_LINEAGE_VERSION:
        raise ValueError("Provider Reporting artifact lineage contract version is unsupported")
    observed_workspace = result["workspace_id"]
    if isinstance(observed_workspace, bool) or not isinstance(observed_workspace, int):
        raise ValueError("Provider Reporting lineage workspace_id must be an integer")
    if observed_workspace != workspace_id:
        raise ValueError("Provider Reporting artifact lineage workspace does not match evidence workspace")

    for key in required_text:
        observed = value.get(key)
        if not isinstance(observed, str) or not observed.strip():
            raise ValueError(f"Provider Reporting artifact lineage field {key} is required")
        result[key] = observed.strip()

    for key in ("source_artifact_sha256", "artifact_integrity_manifest_sha256"):
        digest = value.get(key)
        if not isinstance(digest, str) or not _SHA256_PATTERN.fullmatch(digest.lower()):
            raise ValueError(f"Provider Reporting artifact lineage field {key} must be a SHA-256 digest")
        result[key] = digest.lower()

    try:
        result["source_artifact_id"] = str(UUID(result["source_artifact_id"]))
        result["artifact_integrity_artifact_id"] = str(UUID(result["artifact_integrity_artifact_id"]))
        result["artifact_integrity_registration_key"] = str(UUID(result["artifact_integrity_registration_key"]))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("Provider Reporting artifact lineage contains an invalid artifact UUID") from exc

    version = value.get("artifact_integrity_artifact_version")
    if isinstance(version, bool) or not isinstance(version, int) or version <= 0:
        raise ValueError("Provider Reporting artifact_integrity_artifact_version must be a positive integer")
    result["artifact_integrity_artifact_version"] = version

    classification = result["artifact_integrity_classification"].upper()
    if classification not in _ALLOWED_CLASSIFICATIONS:
        raise ValueError("Provider Reporting artifact lineage classification is invalid")
    result["artifact_integrity_classification"] = classification

    source_context_id = value.get("provider_source_context_id")
    if source_context_id not in (None, ""):
        result["provider_source_context_id"] = str(source_context_id).strip()

    return result


__all__ = [
    "PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY",
    "PROVIDER_REPORTING_ARTIFACT_LINEAGE_VERSION",
    "validate_provider_reporting_artifact_lineage",
]
