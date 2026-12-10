import pytest

from app.services.investigation_center_v2.integrations.evidence_registry import (
    EvidenceRegistryAdapter,
    EvidenceRegistryUnavailable,
)
from app.services.investigation_center_v2.integrations.institutional_evidence_connectivity import (
    IECRequestValidationError,
    InstitutionalEvidenceConnectivityAdapter,
)
from app.services.investigation_center_v2.policies.access_policy import assignment_allows


def _registry_record():
    return {
        "canonical_evidence_id": "canonical-evidence-001",
        "workspace_id": 7,
        "evidence_type": "BANK_STATEMENT",
        "evidence_version": 3,
        "evidence_hash": "a" * 64,
        "lifecycle": "REGISTERED",
        "registered_at": "2026-03-01T00:00:00Z",
        "provider": {"provider_id": "provider-001", "provider_name": "Bank"},
        "metadata": {"institutional_source_connection_id": "conn-001"},
        "canonical_payload": {"private_source_payload": {"secret": "not copied"}},
        "provenance_payload": {"source_references": [{"canonical_evidence_id": "input-evidence-001"}]},
    }


def test_registry_adapter_uses_workspace_scoped_lookup_and_minimal_snapshot():
    calls = []
    adapter = EvidenceRegistryAdapter(lookup=lambda workspace_id, evidence_id: calls.append((workspace_id, evidence_id)) or _registry_record())
    identity = adapter.get_identity(
        workspace_id=7, canonical_evidence_id="canonical-evidence-001", expected_version=3
    )
    assert calls == [(7, "canonical-evidence-001")]
    assert identity.snapshot()["evidence_hash"] == "a" * 64
    assert "canonical_payload" not in identity.snapshot()
    assert "provenance_payload" not in identity.snapshot()


def test_registry_adapter_rejects_wrong_workspace_and_version():
    adapter = EvidenceRegistryAdapter(lookup=lambda *_: _registry_record())
    with pytest.raises(KeyError):
        adapter.get_identity(workspace_id=8, canonical_evidence_id="canonical-evidence-001")
    with pytest.raises(ValueError):
        adapter.get_identity(workspace_id=7, canonical_evidence_id="canonical-evidence-001", expected_version=2)


def test_derived_artifact_requires_registry_owned_provenance_for_each_input():
    adapter = EvidenceRegistryAdapter(lookup=lambda *_: _registry_record())
    identity = adapter.validate_derived_lineage(
        workspace_id=7, canonical_evidence_id="canonical-evidence-001",
        expected_version=3, required_input_ids={"input-evidence-001"},
    )
    assert identity.canonical_evidence_id == "canonical-evidence-001"
    with pytest.raises(EvidenceRegistryUnavailable, match="provenance"):
        adapter.validate_derived_lineage(
            workspace_id=7, canonical_evidence_id="canonical-evidence-001",
            expected_version=3, required_input_ids={"missing-input-001"},
        )


def test_iec_adapter_prepares_exact_server_contract_without_dispatch():
    intent = InstitutionalEvidenceConnectivityAdapter.prepare_general_acquisition(
        workspace_id=7, profile_id="profile-001", system_connection_id="connection-001"
    )
    assert intent.method == "POST"
    assert intent.endpoint_path == (
        "/api/workspaces/7/institutional-evidence-connectivity/profiles/profile-001/"
        "institutional-sources/connection-001/general-acquisitions"
    )
    assert set(intent.request_body) == {"idempotency_key", "correlation_id"}
    assert intent.dispatch_performed_by_iis is False
    assert intent.execution_owner == "INSTITUTIONAL_EVIDENCE_CONNECTIVITY"


def test_iec_adapter_rejects_untrusted_route_identifiers():
    with pytest.raises(IECRequestValidationError):
        InstitutionalEvidenceConnectivityAdapter.prepare_general_acquisition(
            workspace_id=7, profile_id="../../profiles", system_connection_id="connection-001"
        )


def _case():
    return {
        "case_classification": "CONFIDENTIAL",
        "subject_reference_json": {"type": "FUND", "id": "fund-001"},
        "claim_id": None,
        "version_number": None,
    }


def _assignment(role, actions, clearance="CONFIDENTIAL"):
    return {
        "role": role,
        "actions_json": actions,
        "clearance_level": clearance,
        "access_boundary_json": {
            "subject_reference": {"type": "FUND", "id": "fund-001"},
            "claim_id": None,
            "claim_version": None,
        },
    }


def test_evidence_actions_are_bounded_by_existing_assignment_action_ceiling():
    investigator = _assignment("INVESTIGATOR", ["READ", "UPDATE", "CONTRIBUTE", "DECLARE_CONFLICT"])
    assert assignment_allows(investigator, _case(), "LINK_EVIDENCE")
    assert assignment_allows(investigator, _case(), "COORDINATE_EVIDENCE")
    assert not assignment_allows(investigator, _case(), "PRESERVE_EVIDENCE")


def test_preservation_verification_requires_independent_reviewer_assignment():
    reviewer = _assignment("REVIEWER", ["READ", "REVIEW", "DECLARE_CONFLICT"])
    assert assignment_allows(reviewer, _case(), "VERIFY_PRESERVATION")
    assert not assignment_allows(reviewer, _case(), "PRESERVE_EVIDENCE")


def test_iec_route_identifiers_allow_underscore_but_reject_path_separators():
    intent = InstitutionalEvidenceConnectivityAdapter.prepare_general_acquisition(
        workspace_id=7, profile_id="profile_alpha", system_connection_id="connection_beta"
    )
    assert "/profiles/profile_alpha/" in intent.endpoint_path
    assert "/institutional-sources/connection_beta/" in intent.endpoint_path
    with pytest.raises(IECRequestValidationError):
        InstitutionalEvidenceConnectivityAdapter.prepare_general_acquisition(
            workspace_id=7, profile_id="profile/alpha", system_connection_id="connection_beta"
        )


def test_registry_snapshot_excludes_registry_account_and_trade_record_identifiers():
    record = _registry_record()
    record["provider"].update({
        "broker_account_id": "sensitive-account-id",
        "broker_account_name": "private-account-name",
        "original_ticket_id": "ticket-123",
        "original_deal_id": "deal-123",
    })
    record["metadata"].update({
        "institutional_source_record_id": "source-record-secret",
        "provider_reference": "provider-reference-secret",
        "native_identifier": "native-identifier-secret",
        "source_metric_id": "source-metric-secret",
    })
    record["provenance_payload"] = {
        "source_references": [
            "untyped-raw-source-reference-secret",
            {
                "canonical_evidence_id": "canonical-upstream-evidence-001",
                "source_record_id": "provenance-source-record-secret",
                "source_id": "ambiguous-source-id-secret",
                "provider_id": "provider-001",
                "source_system": "broker-gateway",
            },
        ]
    }
    snapshot = EvidenceRegistryAdapter(lookup=lambda *_: record).get_identity(
        workspace_id=7, canonical_evidence_id="canonical-evidence-001"
    ).snapshot()
    rendered = str(snapshot)
    for secret in (
        "sensitive-account-id", "private-account-name", "ticket-123", "deal-123",
        "source-record-secret", "provider-reference-secret", "native-identifier-secret",
        "source-metric-secret", "untyped-raw-source-reference-secret",
        "provenance-source-record-secret", "ambiguous-source-id-secret",
    ):
        assert secret not in rendered
    assert "canonical-upstream-evidence-001" in rendered
    assert "broker-gateway" in rendered
    assert "provider-001" in rendered


def test_iec_response_identity_matches_stable_general_acquisition_contract():
    adapter = InstitutionalEvidenceConnectivityAdapter
    client_key = "iis04-iec:prepared-request-001"
    expected = adapter.expected_general_acquisition_response_identity(
        workspace_id=7, profile_id="profile-001",
        system_connection_id="connection-001", client_idempotency_key=client_key,
    )
    response = {
        "contract": "TTL_IEC_GENERAL_SOURCE_ACQUISITION_RESPONSE",
        "contract_version": "1.1",
        "workspace_id": 7,
        "institutional_profile_id": "profile-001",
        "system_connection_id": "connection-001",
        "idempotency_key": expected["idempotency_key"],
        "request_id": expected["request_id"],
        "correlation_id": "iis04-corr:prepared-request-001",
    }
    assert adapter.validate_general_acquisition_response_identity(
        response=response, workspace_id=7, profile_id="profile-001",
        system_connection_id="connection-001", client_idempotency_key=client_key,
        correlation_id="iis04-corr:prepared-request-001",
    ) == expected


@pytest.mark.parametrize(("field", "value"), [
    ("workspace_id", 8),
    ("institutional_profile_id", "profile-other"),
    ("system_connection_id", "connection-other"),
    ("idempotency_key", "iec-source-forged"),
    ("request_id", "iec-source-request:forged"),
    ("correlation_id", "iis04-corr:other"),
    ("contract_version", "1.0"),
])
def test_iec_response_identity_rejects_cross_scope_or_forged_correlations(field, value):
    adapter = InstitutionalEvidenceConnectivityAdapter
    client_key = "iis04-iec:prepared-request-001"
    expected = adapter.expected_general_acquisition_response_identity(
        workspace_id=7, profile_id="profile-001",
        system_connection_id="connection-001", client_idempotency_key=client_key,
    )
    response = {
        "contract": "TTL_IEC_GENERAL_SOURCE_ACQUISITION_RESPONSE",
        "contract_version": "1.1",
        "workspace_id": 7,
        "institutional_profile_id": "profile-001",
        "system_connection_id": "connection-001",
        "idempotency_key": expected["idempotency_key"],
        "request_id": expected["request_id"],
        "correlation_id": "iis04-corr:prepared-request-001",
    }
    response[field] = value
    with pytest.raises(IECRequestValidationError):
        adapter.validate_general_acquisition_response_identity(
            response=response, workspace_id=7, profile_id="profile-001",
            system_connection_id="connection-001", client_idempotency_key=client_key,
            correlation_id="iis04-corr:prepared-request-001",
        )
