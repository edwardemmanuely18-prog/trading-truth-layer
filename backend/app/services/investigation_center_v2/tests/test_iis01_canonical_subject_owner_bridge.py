from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.investigation_center_v2.services.canonical_subject_resolution import (
    resolve_intake_subject_reference,
)


class _Mappings:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row


class _Result:
    def __init__(self, row):
        self._row = row

    def mappings(self):
        return _Mappings(self._row)


class _PTLSubjectDB:
    def __init__(self, row=None, *, error=None):
        self.row = row
        self.error = error
        self.calls = []

    def execute(self, statement, params):
        self.calls.append((str(statement), dict(params)))
        if self.error is not None:
            raise self.error
        row = self.row
        if row is not None:
            if int(params["workspace_id"]) != row["workspace_id"]:
                row = None
            elif str(params["subject_id"]) != row["subject_id"]:
                row = None
            elif params["subject_type"] != row["subject_type"]:
                row = None
        return _Result(row)


def _ptl_row(*, subject_type="FUND", profile_status="ACTIVE"):
    return {
        "subject_id": str(uuid4()),
        "workspace_id": 41,
        "subject_type": subject_type,
        "subject_code": f"{subject_type}-001",
        "display_name": f"Canonical {subject_type.title()}",
        "profile_status": profile_status,
        "version": 3,
    }


def _resolve(db, *, subject_type="FUND", candidate_id=None, workspace_id=41):
    reference = {
        "type": subject_type,
        "reported_label": f"Reported {subject_type.title()}",
    }
    if candidate_id is not None:
        reference["candidate_id"] = candidate_id
    return resolve_intake_subject_reference(
        db,
        workspace_id=workspace_id,
        subject_reference=reference,
    )


@pytest.mark.parametrize("subject_type", ["FUND", "STRATEGY"])
def test_active_ptl_subject_resolves_with_exact_owner_reference(subject_type):
    row = _ptl_row(subject_type=subject_type)
    db = _PTLSubjectDB(row)

    subject, status = _resolve(db, subject_type=subject_type, candidate_id=row["subject_id"])

    assert status == "RESOLVED"
    assert subject["type"] == subject_type
    assert subject["id"] == row["subject_id"]
    assert subject["reported_label"] == f"Reported {subject_type.title()}"
    resolution = subject["resolution"]
    assert resolution["status"] == "RESOLVED"
    assert resolution["owner_domain"] == "PTL_SUBJECT_REGISTRY"
    assert resolution["canonical_label"] == row["display_name"]
    assert resolution["subject_code"] == row["subject_code"]
    assert resolution["subject_version"] == 3
    assert resolution["canonical_reference"] == {
        "workspace_id": 41,
        "domain": "PTL_SUBJECT_REGISTRY",
        "object_type": subject_type,
        "canonical_id": row["subject_id"],
        "version": "3",
        "snapshot_id": None,
    }
    assert db.calls[0][1] == {
        "workspace_id": 41,
        "subject_id": row["subject_id"],
        "subject_type": subject_type,
    }


@pytest.mark.parametrize("profile_status", ["DRAFT", "ARCHIVED"])
def test_non_active_ptl_subject_remains_pending_without_canonical_id(profile_status):
    row = _ptl_row(profile_status=profile_status)
    db = _PTLSubjectDB(row)

    subject, status = _resolve(db, candidate_id=row["subject_id"])

    assert status == "PENDING"
    assert "id" not in subject
    assert subject["candidate_id"] == row["subject_id"]
    assert subject["resolution"]["owner_domain"] == "PTL_SUBJECT_REGISTRY"
    assert profile_status in subject["resolution"]["reason"]
    assert subject["resolution"]["profile_status"] == profile_status


def test_cross_workspace_ptl_subject_is_not_resolved():
    row = _ptl_row()
    db = _PTLSubjectDB(row)

    subject, status = _resolve(db, candidate_id=row["subject_id"], workspace_id=99)

    assert status == "PENDING"
    assert "id" not in subject
    assert subject["candidate_id"] == row["subject_id"]
    assert "exists in the requested workspace" in subject["resolution"]["reason"]
    assert db.calls[0][1]["workspace_id"] == 99


def test_wrong_ptl_subject_kind_is_not_resolved():
    row = _ptl_row(subject_type="STRATEGY")
    db = _PTLSubjectDB(row)

    subject, status = _resolve(db, subject_type="FUND", candidate_id=row["subject_id"])

    assert status == "PENDING"
    assert "id" not in subject
    assert "exists in the requested workspace" in subject["resolution"]["reason"]
    assert db.calls[0][1]["subject_type"] == "FUND"


def test_unknown_ptl_subject_is_pending_and_keeps_candidate_out_of_canonical_id():
    db = _PTLSubjectDB()

    candidate_id = str(uuid4())
    subject, status = _resolve(db, candidate_id=candidate_id)

    assert status == "PENDING"
    assert "id" not in subject
    assert subject["candidate_id"] == candidate_id
    assert subject["resolution"]["owner_domain"] == "PTL_SUBJECT_REGISTRY"


def test_malformed_ptl_candidate_is_pending_without_querying_registry():
    db = _PTLSubjectDB()

    subject, status = _resolve(db, candidate_id="not-a-uuid")

    assert status == "PENDING"
    assert "id" not in subject
    assert subject["candidate_id"] == "not-a-uuid"
    assert "valid canonical UUID" in subject["resolution"]["reason"]
    assert db.calls == []


def test_ptl_registry_unavailable_fails_closed_to_pending():
    db = _PTLSubjectDB(error=RuntimeError("database unavailable"))
    candidate_id = str(uuid4())

    subject, status = _resolve(db, candidate_id=candidate_id)

    assert status == "PENDING"
    assert "id" not in subject
    assert subject["candidate_id"] == candidate_id
    assert subject["resolution"]["outcome"] == "SOURCE_UNAVAILABLE"


def test_ptl_subject_without_candidate_stays_pending_without_registry_lookup():
    db = _PTLSubjectDB()

    subject, status = _resolve(db)

    assert status == "PENDING"
    assert "id" not in subject
    assert subject["resolution"]["owner_domain"] == "PTL_SUBJECT_REGISTRY"
    assert db.calls == []


def test_investment_mandate_alias_normalizes_to_explicit_pending_type():
    db = _PTLSubjectDB()

    subject, status = _resolve(db, subject_type="MANDATE", candidate_id="mandate-ref-9")

    assert status == "PENDING"
    assert subject["type"] == "INVESTMENT_MANDATE"
    assert subject["candidate_id"] == "mandate-ref-9"
    assert subject["resolution"]["owner_domain"] == "UNRESOLVED_OWNER"
    assert "IIS case mandate" in subject["resolution"]["reason"]
    assert db.calls == []

def test_investment_mandate_is_not_confused_with_strategy_or_iis_case_mandate():
    db = _PTLSubjectDB()

    subject, status = _resolve(db, subject_type="MANDATE", candidate_id="reported-mandate-1")

    assert status == "PENDING"
    assert subject["type"] == "INVESTMENT_MANDATE"
    assert "id" not in subject
    assert subject["candidate_id"] == "reported-mandate-1"
    assert subject["resolution"]["owner_domain"] == "UNRESOLVED_OWNER"
    assert "IIS case mandate" in subject["resolution"]["reason"]
    assert db.calls == []



class _FixedRowDB:
    def __init__(self, row):
        self.row = row
        self.calls = []

    def execute(self, statement, params):
        self.calls.append((str(statement), dict(params)))
        return _Result(self.row)


def test_account_subject_resolves_only_from_verified_workspace_account_with_active_source_binding(monkeypatch):
    from app.services.institutional_source_topology import persistence as account_persistence
    from app.services.institutional_source_topology.models import (
        AccountBindingState,
        AccountIdentityState,
        AccountSourceType,
    )

    account_id = "workspace-account-41-001"
    account = SimpleNamespace(
        workspace_account_id=account_id,
        identity_state=AccountIdentityState.VERIFIED,
    )
    binding = SimpleNamespace(
        binding_id="binding-41-001",
        state=AccountBindingState.ACTIVE,
        source_type=AccountSourceType.PROVIDER_CONNECTION,
        source_id="provider-connection-001",
        provider_connection_id="provider-connection-001",
        psc_id=None,
    )
    repository = account_persistence.workspace_account_repository
    monkeypatch.setattr(repository, "list_workspace_accounts", lambda workspace_id: [account])
    monkeypatch.setattr(repository, "list_bindings", lambda workspace_id, workspace_account_id: [binding])

    subject, status = resolve_intake_subject_reference(
        object(),
        workspace_id=41,
        subject_reference={
            "type": "ACCOUNT",
            "candidate_id": account_id,
            "reported_label": "Broker account 001",
        },
    )

    assert status == "RESOLVED"
    assert subject["id"] == account_id
    assert subject["resolution"]["owner_domain"] == "INSTITUTIONAL_SOURCE_TOPOLOGY"
    assert subject["resolution"]["canonical_reference"] == {
        "workspace_id": 41,
        "domain": "INSTITUTIONAL_SOURCE_TOPOLOGY",
        "object_type": "ACCOUNT",
        "canonical_id": account_id,
        "version": None,
        "snapshot_id": None,
    }
    assert subject["resolution"]["source_bindings"][0]["binding_id"] == binding.binding_id


def test_account_subject_without_verified_identity_remains_pending(monkeypatch):
    from app.services.institutional_source_topology import persistence as account_persistence
    from app.services.institutional_source_topology.models import AccountIdentityState

    account_id = "workspace-account-41-discovered"
    account = SimpleNamespace(
        workspace_account_id=account_id,
        identity_state=AccountIdentityState.DISCOVERED,
    )
    repository = account_persistence.workspace_account_repository
    monkeypatch.setattr(repository, "list_workspace_accounts", lambda workspace_id: [account])
    monkeypatch.setattr(
        repository,
        "list_bindings",
        lambda workspace_id, workspace_account_id: pytest.fail("unverified identity must not load bindings"),
    )

    subject, status = resolve_intake_subject_reference(
        object(),
        workspace_id=41,
        subject_reference={
            "type": "ACCOUNT",
            "id": account_id,
            "reported_label": "Discovered broker account",
        },
    )

    assert status == "PENDING"
    assert "id" not in subject
    assert subject["candidate_id"] == account_id
    assert "not VERIFIED" in subject["resolution"]["reason"]


def test_institution_subject_resolves_with_workspace_bound_iec_reference():
    profile_id = "iec-profile-41-001"
    db = _FixedRowDB({
        "institutional_profile_id": profile_id,
        "legal_name": "Canonical Institutional Profile",
        "institution_type": "ASSET_MANAGER",
        "jurisdiction": "TZ",
        "operating_model": "DISCRETIONARY",
    })

    subject, status = resolve_intake_subject_reference(
        db,
        workspace_id=41,
        subject_reference={
            "type": "INSTITUTION",
            "id": profile_id,
            "reported_label": "Reported institution",
        },
    )

    assert status == "RESOLVED"
    assert subject["id"] == profile_id
    assert subject["resolution"]["owner_domain"] == "IEC_INSTITUTIONAL_PROFILE"
    assert subject["resolution"]["canonical_reference"] == {
        "workspace_id": 41,
        "domain": "IEC_INSTITUTIONAL_PROFILE",
        "object_type": "INSTITUTION",
        "canonical_id": profile_id,
        "version": None,
        "snapshot_id": None,
    }
    assert db.calls[0][1] == {"workspace_id": 41, "profile_id": profile_id}


def test_claim_subject_resolves_exact_claim_version_and_snapshot_with_workspace_reference():
    generated_at = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)
    claim_id = 501
    claim_version = 4
    snapshot_id = "ucs-composite-snapshot-501-v4"
    db = _FixedRowDB({
        "claim_id": claim_id,
        "workspace_id": 41,
        "version_number": claim_version,
        "claim_type": "PERFORMANCE",
        "name": "Audited performance claim",
        "lifecycle": "ACTIVE",
        "claim_hash": "a" * 64,
        "composite_snapshot_id": snapshot_id,
        "generated_at": generated_at,
        "snapshot_revision_id": "snapshot-revision-501",
        "revision_number": 2,
        "source_claim_hash": "b" * 64,
        "snapshot_storage_kind": "REVISION",
        "exact_match_count": 1,
    })

    subject, status = resolve_intake_subject_reference(
        db,
        workspace_id=41,
        subject_reference={
            "type": "CLAIM",
            "id": str(claim_id),
            "reported_label": "Reported performance claim",
        },
        claim_id=claim_id,
        claim_version=claim_version,
        composite_snapshot_id=snapshot_id,
    )

    assert status == "RESOLVED"
    assert subject["id"] == str(claim_id)
    assert subject["resolution"]["owner_domain"] == "CLAIM_OPERATIONS"
    assert subject["resolution"]["canonical_reference"] == {
        "workspace_id": 41,
        "domain": "CLAIM_OPERATIONS",
        "object_type": "CLAIM",
        "canonical_id": str(claim_id),
        "version": str(claim_version),
        "snapshot_id": snapshot_id,
    }
    assert subject["resolution"]["snapshot_revision_id"] == "snapshot-revision-501"
    assert db.calls[0][1] == {
        "workspace_id": 41,
        "claim_id": claim_id,
        "claim_version": claim_version,
        "snapshot_id": snapshot_id,
    }
