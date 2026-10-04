from __future__ import annotations

import re
from typing import Any, Mapping

from .models import ArtifactAssurance


def _lower_headers(headers: list[str]) -> set[str]:
    return {str(value).strip().lower() for value in headers}


def assess(
    *,
    sha256: str,
    filename: str,
    content_type: str,
    headers: list[str],
    profile: Mapping[str, Any],
    context_match: str,
) -> ArtifactAssurance:
    fingerprints = profile.get("fingerprints_json") or {}

    trusted = fingerprints.get("sha256") if isinstance(fingerprints, Mapping) else None
    if isinstance(trusted, str):
        trusted = [trusted.lower()]
    elif isinstance(trusted, (list, tuple, set)):
        trusted = [str(value).lower() for value in trusted]
    else:
        trusted = []

    trusted_reference = (
        "MATCH" if sha256.lower() in trusted else "MISMATCH" if trusted else "NO_REFERENCE"
    )

    expected_fields = profile.get("expected_fields_json") or []
    normalized_headers = _lower_headers(headers)
    missing = [
        str(field)
        for field in expected_fields
        if str(field).strip().lower() not in normalized_headers
    ]

    filename_regex = fingerprints.get("filename_regex") if isinstance(fingerprints, Mapping) else None
    provider_fingerprint = (
        "MATCH"
        if filename_regex and re.search(str(filename_regex), filename)
        else "MISMATCH"
        if filename_regex
        else "UNKNOWN"
    )

    semantic = "CONSISTENT" if not missing else "INCOMPLETE"
    authenticity = (
        "CONDITIONALLY_ESTABLISHED"
        if trusted_reference == "MATCH" and provider_fingerprint in {"MATCH", "UNKNOWN"}
        else "UNESTABLISHED"
    )

    limitations: list[str] = []
    if not trusted:
        limitations.append(
            "No trusted cryptographic reference was registered in the Provider Evidence Profile."
        )
    if missing:
        limitations.append(f"Expected fields not observed: {', '.join(missing)}")
    limitations.append(
        "Context match does not establish artifact authenticity; connection/PSC authority is not inherited by the uploaded artifact."
    )

    return ArtifactAssurance(
        cryptographic_integrity="VALID",
        trusted_reference_comparison=trusted_reference,
        provider_fingerprint=provider_fingerprint,
        structural_forensics="NORMAL",
        metadata_consistency="CONSISTENT",
        semantic_consistency=semantic,
        cross_source_corroboration="UNAVAILABLE",
        temporal_consistency="UNKNOWN",
        context_match=context_match,
        authenticity_posture=authenticity,
        limitations=tuple(limitations),
        metadata={"missing_expected_fields": missing, "content_type": content_type},
    )
