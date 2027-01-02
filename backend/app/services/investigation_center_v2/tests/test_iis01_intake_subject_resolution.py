from __future__ import annotations

import pytest

from app.services.investigation_center_v2.services.intake_subject_resolution import (
    IntakeSubjectResolutionError,
    normalize_iec_source_context_selection,
    normalize_intake_subject_reference,
)


def test_reported_subject_without_canonical_id_is_pending_and_has_no_fake_id():
    subject, status = normalize_intake_subject_reference({
        "type": "institution",
        "reported_label": "Aurum Capital Management",
    })
    assert status == "PENDING"
    assert subject == {"type": "INSTITUTION", "reported_label": "Aurum Capital Management"}
    assert "id" not in subject


def test_user_supplied_institution_id_is_only_a_candidate_until_owner_verifies_it():
    subject, status = normalize_intake_subject_reference({
        "type": "institution",
        "id": "institution-profile-001",
        "reported_label": "Aurum Capital Management",
    })
    assert status == "PENDING"
    assert subject == {
        "type": "INSTITUTION",
        "reported_label": "Aurum Capital Management",
        "candidate_id": "institution-profile-001",
    }


def test_fund_and_strategy_are_not_primary_intake_subject_types():
    for subject_type in ("FUND", "STRATEGY", "MANAGER", "PORTFOLIO", "PROVIDER", "MARKET", "OTHER"):
        with pytest.raises(ValueError, match="primary subject type"):
            normalize_intake_subject_reference({
                "type": subject_type,
                "reported_label": "Reported related entity",
            })


def test_related_ptl_subject_ids_are_limited_to_institution_primary_subjects():
    subject, status = normalize_intake_subject_reference({
        "type": "INSTITUTION",
        "id": "institution-profile-001",
        "reported_label": "Aurum Capital Management",
        "related_subject_ids": ["fund-ptl-001", "strategy-ptl-001"],
    })
    assert status == "PENDING"
    assert subject["related_subject_ids"] == ["fund-ptl-001", "strategy-ptl-001"]

    with pytest.raises(ValueError, match="only be attached to an Institution"):
        normalize_intake_subject_reference({
            "type": "ACCOUNT",
            "reported_label": "Verified workspace account",
            "related_subject_ids": ["fund-ptl-001"],
        })

    with pytest.raises(ValueError, match="before related PTL Funds"):
        normalize_intake_subject_reference({
            "type": "INSTITUTION",
            "reported_label": "Reported institution",
            "related_subject_ids": ["fund-ptl-001"],
        })


def test_subject_requires_a_canonical_id_or_reported_label():
    with pytest.raises(ValueError, match="reported subject name"):
        normalize_intake_subject_reference({"type": "INSTITUTION"})


def test_subject_rejects_unapproved_fields_and_oversized_label():
    with pytest.raises(ValueError, match="unsupported fields"):
        normalize_intake_subject_reference({"type": "INSTITUTION", "reported_label": "Institution A", "canonical_source": "made-up"})
    with pytest.raises(ValueError, match="512 characters"):
        normalize_intake_subject_reference({"type": "INSTITUTION", "reported_label": "x" * 513})


def test_iec_selection_accepts_only_unique_profile_scoped_parent_identifiers():
    selection = normalize_iec_source_context_selection({
        "institutional_profile_id": "profile-001",
        "parent_system_connection_ids": ["parent-connection-001", "parent-connection-002"],
    })
    assert selection == {
        "institutional_profile_id": "profile-001",
        "parent_system_connection_ids": ["parent-connection-001", "parent-connection-002"],
    }


def test_iec_selection_is_optional_but_rejects_duplicate_or_unbounded_ids():
    assert normalize_iec_source_context_selection({}) == {}
    with pytest.raises(ValueError, match="duplicates"):
        normalize_iec_source_context_selection({
            "institutional_profile_id": "profile-001",
            "parent_system_connection_ids": ["parent-001", "parent-001"],
        })
    with pytest.raises(ValueError, match="at most 20"):
        normalize_iec_source_context_selection({
            "institutional_profile_id": "profile-001",
            "parent_system_connection_ids": [f"parent-{index:03d}" for index in range(21)],
        })
    with pytest.raises(ValueError, match="unsupported fields"):
        normalize_iec_source_context_selection({
            "institutional_profile_id": "profile-001",
            "parent_system_connection_ids": ["parent-001"],
            "base_url": "https://untrusted.invalid",
        })


def test_service_intake_payload_retains_a_pending_subject_without_inventing_an_id():
    from app.services.investigation_center_v2.services.intake_triage import IntakeTriageService

    normalized = IntakeTriageService._normalize_intake_payload({
        "intake_source": "INTERNAL_USER",
        "case_type": "INSTITUTIONAL_REVIEW",
        "title": "Reported institutional discrepancy",
        "summary": "The reporting party identified an unresolved institutional discrepancy.",
        "purpose": "Preliminary triage of the reported discrepancy.",
        "classification": "CONFIDENTIAL",
        "subject_reference": {"type": "INSTITUTION", "reported_label": "Example institution"},
        "iec_source_context": {
            "institutional_profile_id": "profile-001",
            "parent_system_connection_ids": ["parent-connection-001"],
        },
        "idempotency_key": "test-pending-intake-001",
    })
    assert normalized["subject_resolution_status"] == "PENDING"
    assert normalized["subject_reference"] == {
        "type": "INSTITUTION",
        "reported_label": "Example institution",
        "candidate_id": "profile-001",
    }
    assert "id" not in normalized["subject_reference"]
    assert normalized["iec_source_context_selection"] == {
        "institutional_profile_id": "profile-001",
        "parent_system_connection_ids": ["parent-connection-001"],
    }



def test_related_ptl_subjects_are_verified_against_workspace_and_current_relationships():
    from uuid import UUID
    from app.services.investigation_center_v2.services.canonical_subject_resolution import (
        _verify_related_ptl_subjects,
    )

    institution_id = UUID("10000000-0000-4000-8000-000000000001")
    fund_id = UUID("20000000-0000-4000-8000-000000000002")
    strategy_id = UUID("30000000-0000-4000-8000-000000000003")

    class _Mappings:
        def __init__(self, first=None, all_rows=None):
            self._first = first
            self._all = all_rows or []

        def first(self):
            return self._first

        def all(self):
            return self._all

    class _Result:
        def __init__(self, mappings):
            self._mappings = mappings

        def mappings(self):
            return self._mappings

    class _DB:
        def __init__(self):
            self.results = [
                _Result(_Mappings(first={"subject_id": institution_id})),
                _Result(_Mappings(all_rows=[
                    {"subject_id": fund_id, "subject_type": "FUND", "display_name": "Aurum Macro Fund", "profile_status": "DRAFT"},
                    {"subject_id": strategy_id, "subject_type": "STRATEGY", "display_name": "Global Macro", "profile_status": "ACTIVE"},
                ])),
                _Result(_Mappings(all_rows=[
                    {"target_subject_id": fund_id, "relationship_type": "INSTITUTION_MANAGES_FUND", "source_subject_id": institution_id},
                    {"target_subject_id": strategy_id, "relationship_type": "FUND_HAS_STRATEGY", "source_subject_id": fund_id},
                ])),
            ]

        def execute(self, statement, params=None):
            return self.results.pop(0)

    verified = _verify_related_ptl_subjects(
        _DB(),
        workspace_id=7,
        iec_institutional_profile_id="profile-001",
        related_subject_ids=[str(fund_id), str(strategy_id)],
    )
    assert [item["id"] for item in verified] == [str(fund_id), str(strategy_id)]
    assert [item["relationship_type"] for item in verified] == [
        "INSTITUTION_MANAGES_FUND",
        "FUND_HAS_STRATEGY",
    ]
    assert verified[0]["profile_status"] == "DRAFT"


def test_related_ptl_subject_without_current_institution_relationship_is_rejected():
    from uuid import UUID
    from app.services.investigation_center_v2.services.canonical_subject_resolution import (
        CanonicalSubjectResolutionError,
        _verify_related_ptl_subjects,
    )

    institution_id = UUID("10000000-0000-4000-8000-000000000001")
    fund_id = UUID("20000000-0000-4000-8000-000000000002")

    class _Mappings:
        def __init__(self, first=None, all_rows=None):
            self._first = first
            self._all = all_rows or []

        def first(self):
            return self._first

        def all(self):
            return self._all

    class _Result:
        def __init__(self, mappings):
            self._mappings = mappings

        def mappings(self):
            return self._mappings

    class _DB:
        def __init__(self):
            self.results = [
                _Result(_Mappings(first={"subject_id": institution_id})),
                _Result(_Mappings(all_rows=[
                    {"subject_id": fund_id, "subject_type": "FUND", "display_name": "Unlinked Fund", "profile_status": "DRAFT"},
                ])),
                _Result(_Mappings(all_rows=[])),
            ]

        def execute(self, statement, params=None):
            return self.results.pop(0)

    with pytest.raises(CanonicalSubjectResolutionError, match="current PTL relationship"):
        _verify_related_ptl_subjects(
            _DB(),
            workspace_id=7,
            iec_institutional_profile_id="profile-001",
            related_subject_ids=[str(fund_id)],
        )



def test_iec_source_context_profile_must_match_primary_institution_candidate():
    from app.services.investigation_center_v2.services.intake_triage import IntakeTriageService

    payload = {
        "intake_source": "INTERNAL_USER",
        "case_type": "INSTITUTIONAL_REVIEW",
        "title": "Reported institutional discrepancy",
        "summary": "The reporting party identified an unresolved institutional discrepancy.",
        "purpose": "Preliminary triage of the reported discrepancy.",
        "classification": "CONFIDENTIAL",
        "subject_reference": {
            "type": "INSTITUTION",
            "id": "profile-002",
            "reported_label": "Example institution",
        },
        "iec_source_context": {
            "institutional_profile_id": "profile-001",
            "parent_system_connection_ids": ["parent-connection-001"],
        },
        "idempotency_key": "test-profile-mismatch-001",
    }
    with pytest.raises(ValueError, match="must match the Institution"):
        IntakeTriageService._normalize_intake_payload(payload)


def test_referral_intake_keeps_existing_subject_reference_contract():
    from app.services.investigation_center_v2.services.intake_triage import IntakeTriageService

    normalized = IntakeTriageService._normalize_intake_payload({
        "intake_source": "DOMAIN_REFERRAL",
        "referral_id": "referral-001",
        "case_type": "INSTITUTIONAL_REVIEW",
        "title": "Referred fund investigation",
        "summary": "The originating domain referred a canonical fund investigation.",
        "purpose": "Preserve the existing domain referral subject contract.",
        "classification": "CONFIDENTIAL",
        "subject_reference": {
            "type": "FUND",
            "id": "20000000-0000-4000-8000-000000000002",
            "reported_label": "Aurum Macro Fund",
        },
        "idempotency_key": "test-domain-referral-001",
    })
    assert normalized["subject_reference"] == {
        "type": "FUND",
        "id": "20000000-0000-4000-8000-000000000002",
        "reported_label": "Aurum Macro Fund",
    }
    assert normalized["subject_resolution_status"] == "PENDING"



def test_account_primary_subject_can_retain_iec_source_context_selection():
    from app.services.investigation_center_v2.services.intake_triage import IntakeTriageService

    normalized = IntakeTriageService._normalize_intake_payload({
        "intake_source": "INTERNAL_USER",
        "case_type": "INSTITUTIONAL_REVIEW",
        "title": "Account reconciliation concern",
        "summary": "The reporting party identified an unresolved account reconciliation concern.",
        "purpose": "Preliminary triage of the account discrepancy.",
        "classification": "CONFIDENTIAL",
        "subject_reference": {
            "type": "ACCOUNT",
            "id": "workspace-account-001",
            "reported_label": "Verified institutional account",
        },
        "iec_source_context": {
            "institutional_profile_id": "profile-001",
            "parent_system_connection_ids": ["parent-connection-001"],
        },
        "idempotency_key": "test-account-iec-context-001",
    })
    assert normalized["subject_reference"] == {
        "type": "ACCOUNT",
        "reported_label": "Verified institutional account",
        "candidate_id": "workspace-account-001",
    }
    assert normalized["iec_source_context_selection"] == {
        "institutional_profile_id": "profile-001",
        "parent_system_connection_ids": ["parent-connection-001"],
    }


def test_claim_primary_subject_rejects_iec_source_context_selection():
    from app.services.investigation_center_v2.services.intake_triage import IntakeTriageService

    with pytest.raises(ValueError, match="Institution and Account primary subjects only"):
        IntakeTriageService._normalize_intake_payload({
            "intake_source": "INTERNAL_USER",
            "case_type": "CLAIM_REVIEW",
            "title": "Canonical claim review",
            "summary": "The reporting party identified a concern about an existing canonical claim.",
            "purpose": "Preliminary triage of the reported claim concern.",
            "classification": "CONFIDENTIAL",
            "subject_reference": {
                "type": "CLAIM",
                "id": "123",
                "reported_label": "Canonical claim 123",
            },
            "iec_source_context": {
                "institutional_profile_id": "profile-001",
                "parent_system_connection_ids": ["parent-connection-001"],
            },
            "claim_id": 123,
            "claim_version": 1,
            "composite_snapshot_id": "snapshot-123-v1",
            "idempotency_key": "test-claim-iec-context-001",
        })
