from __future__ import annotations

import pytest

from app.services.authorization_v2.capabilities import (
    ALL_CAPABILITIES,
    INVESTIGATION_AUTHORITY_DECIDE,
    INVESTIGATION_AUTHORITY_MANAGE,
    INVESTIGATION_AUTHORITY_READ,
    INVESTIGATION_SCOPE_MANAGE,
    INVESTIGATION_SCOPE_READ,
)
from app.services.authorization_v2.policies import POLICY_REGISTRY
from app.services.investigation_center_v2.contracts.authority import normalize_authority_package
from app.services.investigation_center_v2.contracts.identifiers import ContractValidationError
from app.services.investigation_center_v2.contracts.scope import normalize_scope_amendment
from app.services.investigation_center_v2.domain.authority import JurisdictionDetermination
from app.services.investigation_center_v2.policies.authority_policy import (
    normalize_authority_basis,
    normalize_jurisdiction_assessments,
    normalize_mandate,
    validate_jurisdiction_approval,
)
from app.services.investigation_center_v2.policies.scope_policy import normalize_scope


CASE = {
    "investigation_id": "iis:case-1",
    "workspace_id": 12,
    "status": "AUTHORIZATION_PENDING",
    "authority_status": "PENDING",
    "subject_reference_json": {"type": "FUND", "id": "fund-001"},
    "claim_id": None,
    "version_number": None,
    "composite_snapshot_id": None,
}

MANDATE = {
    "title": "Institutional evidence discrepancy investigation",
    "authority_type": "INTERNAL_GOVERNANCE",
    "authority_basis": {
        "type": "INTERNAL_GOVERNANCE",
        "reference_id": "policy:investigations-v4",
        "issuer": "Institutional Governance Committee",
        "issued_at": "2026-10-01T09:00:00+03:00",
        "effective_from": "2026-10-01T09:00:00+03:00",
        "effective_to": None,
        "description": "Approved institutional investigation policy",
    },
    "purpose": "Establish the facts and limits of an institutional evidence discrepancy.",
    "permitted_activities": ["REVIEW_CANONICAL_EVIDENCE", "INTERVIEW_AUTHORIZED_PERSONNEL", "RECONSTRUCT_TIMELINE"],
    "limitations": ["No legal determination", "No source-system modification"],
    "objectives": ["Establish the discrepancy and source limitations"],
}

JURISDICTIONS = [
    {
        "jurisdiction_code": "TZ",
        "jurisdiction_name": "Tanzania",
        "determination": "IN_SCOPE",
        "rationale": "The institution and the relevant records are within this approved review perimeter.",
        "basis_reference": {"type": "INTERNAL_POLICY", "reference_id": "policy:jurisdiction-01", "issuer": "Governance Committee"},
    },
    {
        "jurisdiction_code": "GB",
        "jurisdiction_name": "United Kingdom",
        "determination": "OUT_OF_SCOPE",
        "rationale": "This jurisdiction is not covered by the authority provided for this investigation.",
        "basis_reference": {"type": "MANDATE_LIMIT", "reference_id": "mandate-limit:02", "issuer": "Governance Committee"},
    },
]

SCOPE = {
    "objective": "Establish what happened in the identified evidence discrepancy and determine the limitations of the records available.",
    "questions": ["Which canonical records conflict and what periods do they represent?"],
    "included_subjects": [{"type": "FUND", "id": "fund-001"}],
    "claim_reference": None,
    "jurisdictions": ["TZ"],
    "time_window": {"start_at": "2026-01-01T00:00:00+03:00", "end_at": "2026-10-31T23:59:59+03:00"},
    "included_matter_types": ["BROKER_ADMINISTRATOR_RECORD_DISCREPANCY"],
    "permitted_activities": ["REVIEW_CANONICAL_EVIDENCE", "RECONSTRUCT_TIMELINE"],
    "excluded_matters": ["UK-based source acquisition without separate authority"],
    "limitations": ["No legal conclusion", "No automatic claim-verification change"],
    "basis": "The scope is bounded to the stated subject, period, jurisdiction and investigative purpose.",
}


def test_valid_authority_basis_and_mandate_normalize():
    basis = normalize_authority_basis(MANDATE["authority_basis"])
    mandate = normalize_mandate(MANDATE)
    assert basis["reference_id"] == "policy:investigations-v4"
    assert mandate["authority_type"] == "INTERNAL_GOVERNANCE"
    assert "REVIEW_CANONICAL_EVIDENCE" in mandate["permitted_activities"]


def test_authority_type_must_match_authority_basis_type():
    bad = {**MANDATE, "authority_type": "STATUTORY"}
    with pytest.raises(ContractValidationError, match="must match"):
        normalize_mandate(bad)


def test_authority_basis_requires_typed_reference_and_issuer():
    bad = {**MANDATE["authority_basis"], "reference_id": ""}
    with pytest.raises(ContractValidationError):
        normalize_authority_basis(bad)


def test_authority_basis_rejects_timezone_naive_timestamps():
    bad = {**MANDATE["authority_basis"], "issued_at": "2026-10-01T09:00:00"}
    with pytest.raises(ContractValidationError, match="timezone offset"):
        normalize_authority_basis(bad)


def test_authority_basis_rejects_invalid_effective_period():
    bad = {**MANDATE["authority_basis"], "effective_to": "2026-09-30T09:00:00+03:00"}
    with pytest.raises(ContractValidationError, match="later"):
        normalize_authority_basis(bad)


def test_jurisdiction_assessments_normalize_with_distinct_dispositions():
    rows = normalize_jurisdiction_assessments(JURISDICTIONS)
    assert rows[0]["determination"] == JurisdictionDetermination.IN_SCOPE.value
    assert rows[1]["determination"] == JurisdictionDetermination.OUT_OF_SCOPE.value


def test_jurisdiction_codes_are_validated():
    bad = [{**JURISDICTIONS[0], "jurisdiction_code": "T Z"}]
    with pytest.raises(ContractValidationError, match="Invalid jurisdiction code"):
        normalize_jurisdiction_assessments(bad)


def test_jurisdiction_assessments_reject_duplicate_codes():
    with pytest.raises(ContractValidationError, match="Duplicate"):
        normalize_jurisdiction_assessments([JURISDICTIONS[0], JURISDICTIONS[0]])


def test_jurisdiction_assessment_requires_basis_reference():
    bad = [{**JURISDICTIONS[0], "basis_reference": None}]
    with pytest.raises(ContractValidationError, match="basis_reference"):
        normalize_jurisdiction_assessments(bad)


def test_undetermined_jurisdiction_blocks_approval():
    assessments = normalize_jurisdiction_assessments([
        {**JURISDICTIONS[0], "determination": "UNDETERMINED"}
    ])
    with pytest.raises(ContractValidationError, match="UNDETERMINED"):
        validate_jurisdiction_approval(assessments, {"jurisdictions": ["TZ"]})


def test_no_in_scope_jurisdiction_blocks_approval():
    assessments = normalize_jurisdiction_assessments([
        {**JURISDICTIONS[0], "determination": "OUT_OF_SCOPE"}
    ])
    with pytest.raises(ContractValidationError, match="No jurisdiction"):
        validate_jurisdiction_approval(assessments, {"jurisdictions": ["TZ"]})


def test_scope_must_include_primary_case_subject():
    bad = {**SCOPE, "included_subjects": [{"type": "STRATEGY", "id": "strat-1"}]}
    with pytest.raises(ContractValidationError, match="primary subject"):
        normalize_scope(bad, case=CASE)


def test_scope_normalizes_canonical_primary_subject():
    result = normalize_scope(SCOPE, case=CASE)
    assert result["included_subjects"][0] == {"type": "FUND", "id": "fund-001"}
    assert result["jurisdictions"] == ["TZ"]


def test_scope_requires_valid_timezone_aware_time_window():
    bad = {**SCOPE, "time_window": {"start_at": "2026-01-01T00:00:00", "end_at": "2026-10-01T00:00:00+03:00"}}
    with pytest.raises(ContractValidationError, match="timezone offset"):
        normalize_scope(bad, case=CASE)


def test_scope_requires_end_after_start():
    bad = {**SCOPE, "time_window": {"start_at": "2026-10-01T00:00:00+03:00", "end_at": "2026-01-01T00:00:00+03:00"}}
    with pytest.raises(ContractValidationError, match="later"):
        normalize_scope(bad, case=CASE)


def test_claim_linked_scope_must_retain_exact_ucs_snapshot():
    claim_case = {**CASE, "claim_id": 45, "version_number": 3, "composite_snapshot_id": "ucs-snapshot:45-v3"}
    good = {**SCOPE, "claim_reference": {"claim_id": 45, "version_number": 3, "composite_snapshot_id": "ucs-snapshot:45-v3"}}
    assert normalize_scope(good, case=claim_case)["claim_reference"]["claim_id"] == 45
    bad = {**good, "claim_reference": {"claim_id": 45, "version_number": 2, "composite_snapshot_id": "ucs-snapshot:45-v2"}}
    with pytest.raises(ContractValidationError, match="exactly match"):
        normalize_scope(bad, case=claim_case)


def test_non_claim_linked_case_rejects_claim_reference():
    bad = {**SCOPE, "claim_reference": {"claim_id": 45, "version_number": 3, "composite_snapshot_id": "ucs-snapshot:45-v3"}}
    with pytest.raises(ContractValidationError, match="not permitted"):
        normalize_scope(bad, case=CASE)


def test_scope_must_not_include_jurisdiction_not_determined_in_scope():
    payload = {"mandate": MANDATE, "jurisdiction_assessments": JURISDICTIONS,
               "scope": {**SCOPE, "jurisdictions": ["TZ", "GB"]}, "idempotency_key": "authority-package-001"}
    with pytest.raises(ContractValidationError, match="not determined IN_SCOPE"):
        normalize_authority_package(payload, CASE)


def test_scope_activities_must_be_subset_of_mandate():
    payload = {"mandate": MANDATE, "jurisdiction_assessments": JURISDICTIONS,
               "scope": {**SCOPE, "permitted_activities": ["REVIEW_CANONICAL_EVIDENCE", "EXECUTE_TRADES"]},
               "idempotency_key": "authority-package-002"}
    with pytest.raises(ContractValidationError, match="exceed the authority mandate"):
        normalize_authority_package(payload, CASE)


def test_valid_authority_package_normalizes_and_hashes_deterministically():
    payload = {"mandate": MANDATE, "jurisdiction_assessments": JURISDICTIONS,
               "scope": SCOPE, "idempotency_key": "authority-package-003"}
    first = normalize_authority_package(payload, CASE)
    second = normalize_authority_package(payload, CASE)
    assert first["canonical_payload"] == second["canonical_payload"]
    assert first["scope"]["claim_reference"] is None


def test_authority_package_requires_idempotency_key():
    payload = {"mandate": MANDATE, "jurisdiction_assessments": JURISDICTIONS, "scope": SCOPE}
    with pytest.raises(ContractValidationError, match="idempotency_key"):
        normalize_authority_package(payload, CASE)


def test_scope_amendment_requires_material_change_reason():
    mandate_row = {"mandate_payload_json": MANDATE}
    bad = {"scope": SCOPE, "change_reason": "change", "idempotency_key": "scope-amendment-001"}
    with pytest.raises(ContractValidationError, match="change_reason"):
        normalize_scope_amendment(bad, case=CASE, mandate=mandate_row)


def test_scope_amendment_may_not_expand_mandate_activities():
    mandate_row = {"mandate_payload_json": MANDATE}
    bad_scope = {**SCOPE, "permitted_activities": ["EXECUTE_TRADES"]}
    bad = {"scope": bad_scope, "change_reason": "Add trading activity to the investigation perimeter", "idempotency_key": "scope-amendment-002"}
    with pytest.raises(ContractValidationError, match="exceeds the currently approved mandate"):
        normalize_scope_amendment(bad, case=CASE, mandate=mandate_row)


def test_scope_amendment_accepts_activity_within_mandate():
    mandate_row = {"mandate_payload_json": MANDATE}
    payload = {"scope": SCOPE, "change_reason": "Narrow the reviewed time window after evidence assessment", "idempotency_key": "scope-amendment-003"}
    result = normalize_scope_amendment(payload, case=CASE, mandate=mandate_row)
    assert result["scope"]["jurisdictions"] == ["TZ"]


def test_authority_and_scope_capabilities_are_registered():
    expected = {
        INVESTIGATION_AUTHORITY_READ,
        INVESTIGATION_AUTHORITY_MANAGE,
        INVESTIGATION_AUTHORITY_DECIDE,
        INVESTIGATION_SCOPE_READ,
        INVESTIGATION_SCOPE_MANAGE,
    }
    assert expected.issubset(ALL_CAPABILITIES)
    expected_policies = {
        "investigation.authority.read", "investigation.authority.manage",
        "investigation.authority.decide", "investigation.scope.read", "investigation.scope.manage",
    }
    assert expected_policies.issubset(POLICY_REGISTRY)


def test_authority_basis_must_be_issued_and_effective_when_approved():
    from datetime import datetime, timezone
    from app.services.investigation_center_v2.policies.authority_policy import validate_mandate_effective

    fixed_now = datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc)
    validate_mandate_effective(MANDATE, now=fixed_now)
    future = {**MANDATE, "authority_basis": {**MANDATE["authority_basis"],
              "effective_from": "2026-12-01T00:00:00+00:00"}}
    with pytest.raises(ContractValidationError, match="not yet effective"):
        validate_mandate_effective(future, now=fixed_now)
    expired = {**MANDATE, "authority_basis": {**MANDATE["authority_basis"],
               "effective_to": "2026-11-01T00:00:00+00:00"}}
    with pytest.raises(ContractValidationError, match="expired"):
        validate_mandate_effective(expired, now=fixed_now)


def test_approver_provisioning_checks_authorization_v2_decision_capability():
    from pathlib import Path

    source_path = (
        Path(__file__).resolve().parents[1]
        / "services"
        / "authority_scope_planning.py"
    )
    source = source_path.read_text(encoding="utf-8")
    assert "require_member_capability(" in source
    assert "capability=INVESTIGATION_AUTHORITY_READ" in source
    assert "MemberCapabilityAuthorizationError" in source
    assert "Designated approver needs an active V2 workspace assignment" in source

    # The shared resolver evaluates the target member's current Administration
    # V2 assignment and Authorization V2 capability without legacy role fields.
    member_capability = (Path(__file__).resolve().parents[5] / "backend/app/services/authorization_v2/member_capability.py").read_text(encoding="utf-8")
    assert "resolve_member_access(db, membership, workspace_id)" in member_capability
    assert "AuthorizationService(" in member_capability
    assert "authorization.require(context, request)" in member_capability
    assert "finally:" in member_capability
    assert "_restore_rls_context(db, original)" in member_capability
