from __future__ import annotations

from typing import Iterable

from .models.domain import ProviderEvidenceProfile


class EvidenceProfileValidationError(ValueError):
    pass


def _dedupe(values: Iterable[str]) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        token = str(value).strip()
        if token and token not in seen:
            result.append(token)
            seen.add(token)
    return tuple(result)


def validate_evidence_profile(profile: ProviderEvidenceProfile) -> None:
    if not profile.profile_id.strip():
        raise EvidenceProfileValidationError("profile_id is required")
    if not profile.report_family.strip():
        raise EvidenceProfileValidationError("report_family is required")
    if profile.version < 1:
        raise EvidenceProfileValidationError("profile version must be >= 1")


def normalize_evidence_profile(profile: ProviderEvidenceProfile) -> ProviderEvidenceProfile:
    validate_evidence_profile(profile)
    return ProviderEvidenceProfile(
        profile_id=profile.profile_id,
        workspace_id=profile.workspace_id,
        psc_id=profile.psc_id,
        report_family=profile.report_family.strip(),
        version=profile.version,
        source_format=profile.source_format.strip() if profile.source_format else None,
        expected_fields=_dedupe(profile.expected_fields),
        native_identifiers=_dedupe(profile.native_identifiers),
        schema_identity=profile.schema_identity.strip() if profile.schema_identity else None,
        fingerprints=dict(profile.fingerprints),
        coverage_rules=dict(profile.coverage_rules),
        acquisition_methods=_dedupe(profile.acquisition_methods),
        active=profile.active,
        effective_from=profile.effective_from,
        effective_to=profile.effective_to,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


__all__ = ["EvidenceProfileValidationError", "validate_evidence_profile", "normalize_evidence_profile"]
