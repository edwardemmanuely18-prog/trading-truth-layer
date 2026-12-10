from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKeyConstraint, Integer, UniqueConstraint
from sqlalchemy.orm import configure_mappers

from app.models import (
    ExternalParticipant,
    IEANEvidenceRequest,
    IEANInvitation,
    IEANSubmission,
    IEANSubmissionSession,
)


def _named_constraint(table, name):
    matches = [constraint for constraint in table.constraints if constraint.name == name]
    assert len(matches) == 1, f"Expected exactly one {name} on {table.name}; found {len(matches)}"
    return matches[0]


def _columns(constraint):
    return tuple(column.name for column in constraint.columns)


def _remote_columns(constraint):
    return tuple(element.target_fullname for element in constraint.elements)


def test_all_five_iean_primary_keys_are_bigint():
    models = (ExternalParticipant, IEANEvidenceRequest, IEANInvitation, IEANSubmissionSession, IEANSubmission)
    assert all(isinstance(model.__table__.c.id.type, BigInteger) for model in models)


def test_non_primary_key_integer_columns_retain_their_existing_types():
    assert isinstance(ExternalParticipant.__table__.c.workspace_id.type, Integer)
    assert isinstance(ExternalParticipant.__table__.c.created_by_user_id.type, Integer)
    assert isinstance(IEANEvidenceRequest.__table__.c.workspace_id.type, Integer)
    assert isinstance(IEANEvidenceRequest.__table__.c.requested_by_user_id.type, Integer)
    assert isinstance(IEANEvidenceRequest.__table__.c.claim_id.type, Integer)
    assert isinstance(IEANEvidenceRequest.__table__.c.claim_version.type, Integer)
    assert isinstance(IEANInvitation.__table__.c.issued_by_user_id.type, Integer)
    assert isinstance(IEANSubmission.__table__.c.revision.type, Integer)


def test_external_participant_composite_candidate_key_metadata():
    constraint = _named_constraint(ExternalParticipant.__table__, "uq_external_participants_participant_workspace")
    assert isinstance(constraint, UniqueConstraint)
    assert _columns(constraint) == ("participant_id", "workspace_id")


def test_request_composite_candidate_keys_metadata():
    pair = _named_constraint(IEANEvidenceRequest.__table__, "uq_iean_evidence_requests_request_participant")
    triple = _named_constraint(IEANEvidenceRequest.__table__, "uq_iean_evidence_requests_request_participant_evidence_class")
    assert isinstance(pair, UniqueConstraint) and _columns(pair) == ("request_id", "participant_id")
    assert isinstance(triple, UniqueConstraint) and _columns(triple) == ("request_id", "participant_id", "evidence_class")


def test_request_participant_workspace_composite_foreign_key_metadata():
    constraint = _named_constraint(IEANEvidenceRequest.__table__, "fk_iean_evidence_requests_participant_workspace")
    assert isinstance(constraint, ForeignKeyConstraint)
    assert _columns(constraint) == ("participant_id", "workspace_id")
    assert _remote_columns(constraint) == ("external_participants.participant_id", "external_participants.workspace_id")


def test_invitation_request_participant_composite_integrity_metadata():
    unique = _named_constraint(IEANInvitation.__table__, "uq_iean_invitations_invitation_participant")
    fk = _named_constraint(IEANInvitation.__table__, "fk_iean_invitations_request_participant")
    assert isinstance(unique, UniqueConstraint) and _columns(unique) == ("invitation_id", "participant_id")
    assert isinstance(fk, ForeignKeyConstraint)
    assert _columns(fk) == ("request_id", "participant_id")
    assert _remote_columns(fk) == ("iean_evidence_requests.request_id", "iean_evidence_requests.participant_id")


def test_submission_session_invitation_participant_composite_integrity_metadata():
    fk = _named_constraint(IEANSubmissionSession.__table__, "fk_iean_submission_sessions_invitation_participant")
    assert isinstance(fk, ForeignKeyConstraint)
    assert _columns(fk) == ("invitation_id", "participant_id")
    assert _remote_columns(fk) == ("iean_invitations.invitation_id", "iean_invitations.participant_id")


def test_submission_request_participant_evidence_class_composite_integrity_metadata():
    fk = _named_constraint(IEANSubmission.__table__, "fk_iean_submissions_request_participant_evidence_class")
    assert isinstance(fk, ForeignKeyConstraint)
    assert _columns(fk) == ("request_id", "participant_id", "evidence_class")
    assert _remote_columns(fk) == (
        "iean_evidence_requests.request_id",
        "iean_evidence_requests.participant_id",
        "iean_evidence_requests.evidence_class",
    )


def test_iean_relationship_mappers_configure_without_ambiguous_foreign_keys():
    configure_mappers()


def test_single_column_foreign_keys_are_preserved_alongside_composite_guards():
    assert any(fk.target_fullname == "external_participants.participant_id" for fk in IEANEvidenceRequest.__table__.c.participant_id.foreign_keys)
    assert any(fk.target_fullname == "iean_evidence_requests.request_id" for fk in IEANInvitation.__table__.c.request_id.foreign_keys)
    assert any(fk.target_fullname == "external_participants.participant_id" for fk in IEANSubmissionSession.__table__.c.participant_id.foreign_keys)
    assert any(fk.target_fullname == "iean_evidence_requests.request_id" for fk in IEANSubmission.__table__.c.request_id.foreign_keys)
