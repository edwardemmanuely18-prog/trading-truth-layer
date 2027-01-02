from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.services.investigation_center_v2.contracts.identifiers import (
    CanonicalReference,
    ContractValidationError,
    validate_positive_integer,
)
from app.services.investigation_center_v2.contracts.referral import (
    json_safe,
    normalize_referral_payload,
    payload_hash,
)
from app.services.investigation_center_v2.domain.case import CaseLifecycle
from app.services.investigation_center_v2.policies.access_policy import assignment_allows
from app.services.investigation_center_v2.services.intake_triage import IntakeTriageService
from app.services.investigation_center_v2.policies.lifecycle_policy import (
    InvalidCaseTransition,
    validate_iis01_transition,
    validate_transition,
)


def test_canonical_reference_preserves_exact_source_identity():
    item = CanonicalReference.from_mapping(
        {
            "domain": "evidence_registry",
            "object_type": "evidence_record",
            "canonical_id": "ev:123",
            "version": "4",
            "snapshot_id": "snap:44",
        }
    )
    assert item.domain == "EVIDENCE_REGISTRY"
    assert item.canonical_id == "ev:123"
    assert item.version == "4"
    assert item.snapshot_id == "snap:44"


def test_canonical_reference_rejects_missing_identity():
    with pytest.raises(ContractValidationError):
        CanonicalReference.from_mapping({"domain": "ER", "object_type": "EVIDENCE"})


def test_positive_identifier_rejects_fractional_and_boolean_values():
    with pytest.raises(ContractValidationError):
        validate_positive_integer(1.5, "claim_id")
    with pytest.raises(ContractValidationError):
        validate_positive_integer(True, "claim_id")


def test_referral_keeps_source_timestamps_distinct_and_timezone_aware():
    occurred = datetime(2026, 11, 9, 8, 0, tzinfo=timezone.utc)
    detected = datetime(2026, 11, 9, 8, 5, tzinfo=timezone.utc)
    published = datetime(2026, 11, 9, 7, 30, tzinfo=timezone.utc)
    normalized = normalize_referral_payload(
        {
            "producer_domain": "trust_intelligence",
            "event_type": "MATERIAL_PILLAR_CONCERN",
            "reason": "A source observation requires independent institutional examination.",
            "idempotency_key": "referral:request:0001",
            "claim_id": 101,
            "claim_version": 3,
            "composite_snapshot_id": "ucs-snapshot:88",
            "source_occurred_at": occurred,
            "source_detected_at": detected,
            "source_published_at": published,
            "canonical_references": [],
            "limitations": ["Source coverage is incomplete"],
            "scope": {"period": "2026-Q3"},
            "subject_reference": {"type": "INSTITUTION", "id": "iec-profile:1", "reported_label": "Example institution"},
        }
    )
    assert normalized["source_occurred_at"] == occurred
    assert normalized["source_detected_at"] == detected
    assert normalized["source_published_at"] == published
    assert normalized["source_occurred_at"] != normalized["source_published_at"]
    assert "received_at" not in normalized


def test_referral_rejects_naive_timestamp_and_unpaired_claim_version():
    base = {
        "producer_domain": "TI",
        "event_type": "REFERRAL",
        "reason": "An institutional signal requires investigation.",
        "idempotency_key": "referral:request:0002",
        "subject_reference": {"type": "FUND", "id": "fund:1"},
    }
    with pytest.raises(ContractValidationError):
        normalize_referral_payload({**base, "source_occurred_at": datetime(2026, 11, 9, 8, 0)})
    with pytest.raises(ContractValidationError):
        normalize_referral_payload({**base, "claim_id": 123})
    with pytest.raises(ContractValidationError, match="composite_snapshot_id"):
        normalize_referral_payload({**base, "claim_id": 123, "claim_version": 1})
    with pytest.raises(ContractValidationError, match="subject_reference"):
        normalize_referral_payload({**base, "subject_reference": {}})


def test_referral_hash_is_deterministic_and_sets_are_sorted():
    payload = {"producer_domain": "TI", "event_type": "REFERRAL", "claim_id": 3}
    assert payload_hash(payload) == payload_hash(payload)
    assert json_safe({"values": {"z", "a"}}) == {"values": ["a", "z"]}


def test_non_finite_json_number_is_rejected():
    with pytest.raises(ContractValidationError):
        json_safe({"score": float("nan")})


def _case(classification="CONFIDENTIAL"):
    return {
        "case_classification": classification,
        "subject_reference_json": {"type": "FUND", "id": "fund:1"},
        "claim_id": 101,
        "version_number": 3,
    }


def _assignment(*, clearance="CONFIDENTIAL", actions=None, boundary=None):
    return {
        "role": "CASE_LEAD",
        "actions_json": ["READ"] if actions is None else actions,
        "clearance_level": clearance,
        "access_boundary_json": (
            {
                "subject_reference": {"type": "FUND", "id": "fund:1"},
                "claim_id": 101,
                "claim_version": 3,
            }
            if boundary is None
            else boundary
        ),
    }


def test_case_access_requires_role_action_clearance_and_exact_scope():
    assert assignment_allows(_assignment(), _case(), "READ")
    assert not assignment_allows(_assignment(actions=[]), _case(), "READ")
    assert not assignment_allows(_assignment(clearance="INTERNAL"), _case(), "READ")
    assert not assignment_allows(
        _assignment(boundary={"subject_reference": {"type": "FUND", "id": "fund:2"}, "claim_id": 101, "claim_version": 3}),
        _case(),
        "READ",
    )


def test_case_access_rejects_empty_subject_boundary_even_when_claim_scope_matches():
    case = {"case_classification": "CONFIDENTIAL", "subject_reference_json": {}, "claim_id": None, "version_number": None}
    assignment = {
        "role": "CASE_LEAD",
        "actions_json": ["READ"],
        "clearance_level": "CONFIDENTIAL",
        "access_boundary_json": {"subject_reference": {}, "claim_id": None, "claim_version": None},
    }
    assert not assignment_allows(assignment, case, "READ")


def test_restricted_case_requires_restricted_clearance():
    assert not assignment_allows(_assignment(clearance="CONFIDENTIAL"), _case("RESTRICTED"), "READ")
    assert assignment_allows(_assignment(clearance="RESTRICTED"), _case("RESTRICTED"), "READ")


def test_lifecycle_rejects_skipping_authority_gate():
    with pytest.raises(InvalidCaseTransition):
        validate_transition(CaseLifecycle.AUTHORIZATION_PENDING.value, CaseLifecycle.ACTIVE_INVESTIGATION.value)


def test_iis01_generic_status_endpoint_only_allows_safe_triage_return():
    assert validate_iis01_transition("AUTHORIZATION_PENDING", "TRIAGE") == (
        "AUTHORIZATION_PENDING",
        "TRIAGE",
    )
    with pytest.raises(InvalidCaseTransition):
        validate_iis01_transition("AUTHORIZATION_PENDING", "AUTHORIZED")
    with pytest.raises(InvalidCaseTransition):
        validate_iis01_transition("RESOLVED", "REOPENED")


def test_migration_is_additive_and_uses_canonical_bigint_claim_reference():
    sql_path = Path(__file__).resolve().parents[1] / "sql" / "002_iis_intake_foundation.sql"
    sql = sql_path.read_text(encoding="utf-8")
    assert "DROP TABLE" not in sql.upper()
    assert "ALTER COLUMN claim_id TYPE BIGINT" in sql
    assert "ADD COLUMN IF NOT EXISTS composite_snapshot_id VARCHAR(256)" in sql
    assert "CREATE TABLE IF NOT EXISTS ttl_iis_referrals_v2" in sql
    assert "CREATE TABLE IF NOT EXISTS ttl_iis_intakes_v2" in sql
    assert "CREATE TABLE IF NOT EXISTS ttl_iis_idempotency_v2" in sql
    assert "access_boundary_json JSONB" in sql
    assert "ck_iis_intake_snapshot_pair" in sql
    assert "ck_iis_referral_subject" in sql
    assert "ck_iis_case_access_boundary" in sql


def test_iis_capabilities_are_registered_in_authorization_v2_with_case_policy_as_second_gate():
    auth_root = Path(__file__).resolve().parents[3] / "services" / "authorization_v2"
    capabilities = (auth_root / "capabilities.py").read_text(encoding="utf-8")
    policies = (auth_root / "policies.py").read_text(encoding="utf-8")
    for capability in (
        "INVESTIGATION_READ",
        "INVESTIGATION_INTAKE_CREATE",
        "INVESTIGATION_INTAKE_READ",
        "INVESTIGATION_TRIAGE",
    ):
        assert f"{capability}: Final[str]" in capabilities
        assert capability in policies
    for policy in (
        '"investigation.read"',
        '"investigation.intake.create"',
        '"investigation.intake.read"',
        '"investigation.triage"',
    ):
        assert policy in policies
    assert "V2_ROLE_CLAIM_OPERATIONS_OFFICER" in policies
    assert "V2_ROLE_INSTITUTIONAL_GOVERNOR" in policies
    assert "V2_ROLE_INDEPENDENT_REVIEWER" in policies
    assert "V2_ROLE_OBSERVER" in policies



def test_internal_intake_requires_subject_and_exact_snapshot_for_claim_linkage():
    base = {
        "intake_source": "INTERNAL_USER",
        "case_type": "SOURCE_DISCREPANCY",
        "title": "Broker and administrator discrepancy",
        "summary": "Two canonical sources report different values for the same claim period.",
        "purpose": "Determine the source of the reported difference.",
        "idempotency_key": "intake:test:0001",
    }
    with pytest.raises(ValueError, match="subject_reference"):
        IntakeTriageService._normalize_intake_payload(base)
    with pytest.raises(ValueError, match="composite_snapshot_id"):
        IntakeTriageService._normalize_intake_payload({
            **base,
            "subject_reference": {"type": "INSTITUTION", "id": "iec-profile:1"},
            "claim_id": 123,
            "claim_version": 2,
        })

def test_external_request_intake_is_iean_gated_not_directly_admitted_by_iis01():
    with pytest.raises(ValueError, match="IEAN"):
        IntakeTriageService._normalize_intake_payload(
            {
                "intake_source": "EXTERNAL_REQUEST",
                "case_type": "SOURCE_DISCREPANCY",
                "title": "External participant referral",
                "summary": "An external request needs formal investigation review.",
                "purpose": "Review this external matter",
                "idempotency_key": "intake:external:0001",
            }
        )
