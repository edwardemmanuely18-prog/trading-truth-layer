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


def test_user_supplied_canonical_id_is_only_a_candidate_until_owner_verifies_it():
    subject, status = normalize_intake_subject_reference({
        "type": "fund",
        "id": "fund-canonical-001",
        "reported_label": "Aurum Macro Fund",
    })
    assert status == "PENDING"
    assert subject == {
        "type": "FUND",
        "reported_label": "Aurum Macro Fund",
        "candidate_id": "fund-canonical-001",
    }


def test_subject_requires_a_canonical_id_or_reported_label():
    with pytest.raises(ValueError, match="reported subject name"):
        normalize_intake_subject_reference({"type": "INSTITUTION"})


def test_subject_rejects_unapproved_fields_and_oversized_label():
    with pytest.raises(ValueError, match="unsupported fields"):
        normalize_intake_subject_reference({"type": "FUND", "reported_label": "Fund A", "canonical_source": "made-up"})
    with pytest.raises(ValueError, match="512 characters"):
        normalize_intake_subject_reference({"type": "FUND", "reported_label": "x" * 513})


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
    assert normalized["subject_reference"] == {"type": "INSTITUTION", "reported_label": "Example institution"}
    assert "id" not in normalized["subject_reference"]
    assert normalized["iec_source_context_selection"] == {
        "institutional_profile_id": "profile-001",
        "parent_system_connection_ids": ["parent-connection-001"],
    }
