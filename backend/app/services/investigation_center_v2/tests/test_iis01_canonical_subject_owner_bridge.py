from __future__ import annotations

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
    assert "does not exist in the requested workspace" in subject["resolution"]["reason"]
    assert db.calls[0][1]["workspace_id"] == 99


def test_wrong_ptl_subject_kind_is_not_resolved():
    row = _ptl_row(subject_type="STRATEGY")
    db = _PTLSubjectDB(row)

    subject, status = _resolve(db, subject_type="FUND", candidate_id=row["subject_id"])

    assert status == "PENDING"
    assert "id" not in subject
    assert "does not exist in the requested workspace" in subject["resolution"]["reason"]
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
