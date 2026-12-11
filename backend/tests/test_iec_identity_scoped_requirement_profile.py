from __future__ import annotations

import pytest

from app.services.claim_operations_v2.evidence_eligibility import (
    ClaimEvidenceEligibilityResolver,
)
from app.services.claim_operations_v2.models import (
    CLAIM_EVIDENCE_MATRIX,
    ClaimScope,
    ClaimType,
    EvidenceRequirementLevel,
    ScopeBoundary,
    ScopeBoundaryType,
    ScopeInclusionMode,
    ScopeResolutionStatus,
)
from app.services.source_native_contract_v2 import DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG


def _scope(*, institutional: bool = True, period_start: str = "2026-10-01", period_end: str = "2026-10-31") -> ClaimScope:
    boundaries = ()
    resolution = ScopeResolutionStatus.DEFINED
    if institutional:
        boundaries = (
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION,
                mode=ScopeInclusionMode.INCLUDE,
                values=("iec-identity-connection-1",),
                required=True,
            ),
        )
    return ClaimScope(
        period_start=period_start,
        period_end=period_end,
        boundaries=boundaries,
        resolution_status=resolution,
    )


def _legal_entity(*, source_system: str = "meridian-crown-identity-api", schema: str = "mcc-identity-v1", environment: str | None = "TEST", observed_at: str = "2026-10-15T12:00:00") -> dict:
    metadata = {
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": schema,
        "source_system_id": source_system,
        "institutional_source_record_type": "LEGAL_ENTITY",
        "institutional_source_connection_id": "iec-identity-connection-1",
        "institutional_source_fields": {"legal_entity_name": "Example Fund"},
        "institutional_source_scope": {"entity_id": "example-fund-entity"},
        "observed_at": observed_at,
        "effective_at": observed_at,
    }
    if environment is not None:
        metadata["institutional_source_environment"] = environment
    return {
        "canonical_evidence_id": "iec-identity-legal-entity-1",
        "workspace_id": 1,
        "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "origin": "ACQUISITION",
        "metadata": metadata,
    }


def _resolve(record: dict, *, claim_type: ClaimType = ClaimType.IDENTITY, scope: ClaimScope | None = None):
    return ClaimEvidenceEligibilityResolver().resolve(
        claim_type=claim_type,
        scope=scope or _scope(),
        registry_context={"evidence": {"institutional_source_records": [record]}},
    )


def test_iec_scoped_identity_uses_explicit_legal_entity_primary_profile():
    result = _resolve(_legal_entity())

    assert result.metadata["requirement_profile_id"] == "IEC_IDENTITY_SCOPED_V1"
    assert result.metadata["required_evidence_types"] == ("LEGAL_ENTITY",)
    assert result.missing_required_requirements == ()
    assert result.eligible_count == 1
    assert result.records[0].matched_requirements == ("LEGAL_ENTITY",)
    descriptor = result.records[0].metadata["source_native_descriptor"]
    assert descriptor["mapping_status"] == "APPROVED"
    assert descriptor["evidence_role"] == "REQUIRED"
    assert descriptor["mapping_version"] == "TTL_IEC_SCOPED_IDENTITY_PRIMARY_V1"


def test_iec_legal_entity_mapping_fails_closed_without_registration_environment():
    result = _resolve(_legal_entity(environment=None))

    assert result.eligible_count == 0
    assert result.missing_required_requirements == ("LEGAL_ENTITY",)
    descriptor = result.records[0].metadata["source_native_descriptor"]
    assert descriptor["mapping_status"] == "MAPPING_CONTRACT_MISMATCH"
    assert descriptor["mapping_reason"] == "SOURCE_ENVIRONMENT_NOT_ALLOWED_OR_MISSING"
    assert result.records[0].matched_requirements == ()


def test_iec_identity_exact_map_does_not_accept_unknown_source_identity():
    result = _resolve(_legal_entity(source_system="unapproved-identity-api"))

    assert result.eligible_count == 0
    assert result.missing_required_requirements == ("LEGAL_ENTITY",)
    descriptor = result.records[0].metadata["source_native_descriptor"]
    assert descriptor["mapping_status"] == "UNMAPPED"
    assert descriptor["mapping_reason"] == "NO_APPROVED_EXACT_MAPPING"


def test_iec_identity_profile_retains_temporal_scope_exclusion():
    result = _resolve(_legal_entity(observed_at="2026-09-30T23:59:59"))

    assert result.eligible_count == 0
    assert result.missing_required_requirements == ("LEGAL_ENTITY",)
    assert "OUTSIDE_TEMPORAL_SCOPE" in result.records[0].excluded_reasons
    assert result.records[0].metadata["source_native_descriptor"]["mapping_status"] == "APPROVED"


def test_legacy_identity_scope_keeps_original_required_account_and_authentication():
    result = _resolve(_legal_entity(), scope=_scope(institutional=False))

    assert result.metadata["requirement_profile_id"] == "CANONICAL_MATRIX_V1"
    required = {
        requirement.evidence_type.upper()
        for requirement in result.requirements
        if requirement.level is EvidenceRequirementLevel.REQUIRED
    }
    assert required == {"ACCOUNT", "AUTHENTICATION"}
    # The original canonical matrix may still admit this item as SUPPORTING, but
    # it must not promote IEC evidence to satisfy the legacy ACCOUNT/AUTHENTICATION
    # requirements.
    assert result.missing_required_requirements == ("ACCOUNT", "AUTHENTICATION")


def test_unconfigured_future_iec_claim_profile_is_explicit_in_result_metadata():
    result = _resolve(_legal_entity(), claim_type=ClaimType.FINANCIAL)
    assert result.metadata["requirement_profile_id"] == "IEC_PROFILE_NOT_CONFIGURED_FINANCIAL"
    # The canonical Financial matrix remains unchanged until its primary
    # source-native evidence semantics are approved.
    assert any(
        req.level is EvidenceRequirementLevel.REQUIRED
        for req in result.requirements
    )


def test_global_catalog_legal_entity_rule_remains_supporting_and_unchanged():
    rules = [
        rule for rule in DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG.rules
        if rule.approved
        and rule.native_object_kind == "INSTITUTIONAL_SOURCE_RECORD"
        and rule.native_key == "LEGAL_ENTITY"
        and rule.source_system_id == "meridian-crown-identity-api"
        and rule.source_schema_version == "mcc-identity-v1"
    ]
    assert len(rules) == 1
    assert rules[0].evidence_role == "SUPPORTING"
    assert rules[0].mapping_version == "TTL_SYNTHETIC_TEST_SOURCE_RECORDS_V1"


def test_institutional_profile_does_not_change_legacy_matrix_object():
    legacy_required = {
        req.evidence_type.upper()
        for req in CLAIM_EVIDENCE_MATRIX[ClaimType.IDENTITY]
        if req.level is EvidenceRequirementLevel.REQUIRED
    }
    assert legacy_required == {"ACCOUNT", "AUTHENTICATION"}
