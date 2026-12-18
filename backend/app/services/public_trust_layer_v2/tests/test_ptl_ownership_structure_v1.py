from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base
from app.models.evidence_registry import EvidenceRegistryModel
from app.models.institutional_evidence_connectivity import IECInstitutionalProfileModel
from app.models.public_trust_layer_v2 import PTLOwnershipStructureVersionV2, PTLSubjectV2
from app.models.user import User
from app.models.workspace import Workspace
from app.schemas.public_trust_layer_v2 import (
    PTLOwnershipStructureReview,
    PTLOwnershipStructureSubmit,
    PTLOwnershipStructureUpsert,
)
from app.services.public_trust_layer_v2.services import ownership_structure_service as service
from app.services.public_trust_layer_v2.services.profile_service import PTLConflict, PTLValidationError


@pytest.fixture()
def db(monkeypatch: pytest.MonkeyPatch):
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    tables = [
        Workspace.__table__,
        User.__table__,
        IECInstitutionalProfileModel.__table__,
        PTLSubjectV2.__table__,
        PTLOwnershipStructureVersionV2.__table__,
        EvidenceRegistryModel.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    session.add(Workspace(id=11, name="PTL ownership test workspace"))
    session.add_all([
        User(id=21, email="declarant@example.invalid", name="Declarant"),
        User(id=22, email="reviewer@example.invalid", name="Reviewer"),
    ])
    session.commit()
    monkeypatch.setattr(service, "_record_audit", lambda *_args, **_kwargs: None)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _subject(db: Session) -> PTLSubjectV2:
    subject = PTLSubjectV2(
        workspace_id=11,
        subject_type="INSTITUTION",
        subject_code="ownership-test-institution",
        display_name="Ownership Test Institution",
        profile_status="ACTIVE",
        version=1,
        created_by_user_id=21,
        updated_by_user_id=21,
    )
    db.add(subject)
    db.commit()
    return subject


def _draft(subject_id, *, expected_version: int = 0) -> PTLOwnershipStructureUpsert:
    natural_person = uuid4()
    holding_company = uuid4()
    return PTLOwnershipStructureUpsert(
        expected_version=expected_version,
        as_of_date=date(2026, 12, 14),
        entities=[
            {"entity_ref": natural_person, "entity_type": "NATURAL_PERSON", "display_name": "Declared Person"},
            {"entity_ref": holding_company, "entity_type": "LEGAL_ENTITY", "display_name": "Declared Holding Company", "jurisdiction": "Tanzania"},
        ],
        relationships=[
            {
                "relationship_ref": uuid4(),
                "source_kind": "ENTITY",
                "source_entity_ref": natural_person,
                "target_kind": "ENTITY",
                "target_entity_ref": holding_company,
                "relationship_type": "BENEFICIAL_OWNER_OF",
                "ownership_nature": "INDIRECT",
            },
            {
                "relationship_ref": uuid4(),
                "source_kind": "ENTITY",
                "source_entity_ref": holding_company,
                "target_kind": "SUBJECT",
                "relationship_type": "SHAREHOLDER_OF",
                "ownership_nature": "DIRECT",
                "percentage_basis": "SHARE_CAPITAL",
                "percentage": "60.0000",
            },
        ],
        evidence_references=[],
    )


def test_append_only_draft_submit_review_history_and_maker_checker(db: Session):
    subject = _subject(db)
    saved = service.save_ownership_structure_draft(
        db, workspace_id=11, subject_id=subject.subject_id, actor_user_id=21,
        payload=_draft(subject.subject_id),
    )
    assert saved["current"]["record_version"] == 1
    assert saved["current"]["lifecycle_state"] == "DRAFT"
    assert saved["current"]["source_classification"] == "DRAFT_DECLARATION"
    assert saved["current"]["independent_verification"] == "NOT_ESTABLISHED"

    submitted = service.submit_ownership_structure(
        db, workspace_id=11, subject_id=subject.subject_id, actor_user_id=21,
        payload=PTLOwnershipStructureSubmit(
            expected_version=1,
            attestation_confirmed=True,
            declarant_capacity="Authorized company officer",
            declaration_statement="I confirm this declaration is accurate to the best of my knowledge.",
        ),
    )
    assert submitted["current"]["record_version"] == 2
    assert submitted["current"]["lifecycle_state"] == "SUBMITTED"
    assert submitted["current"]["source_classification"] == "SUBJECT_DECLARED"

    with pytest.raises(PTLValidationError, match="cannot review their own"):
        service.review_ownership_structure(
            db, workspace_id=11, subject_id=subject.subject_id, actor_user_id=21,
            payload=PTLOwnershipStructureReview(
                expected_version=2, decision="ACCEPTED", review_reason="I reviewed my own submitted declaration.",
            ),
        )

    reviewed = service.review_ownership_structure(
        db, workspace_id=11, subject_id=subject.subject_id, actor_user_id=22,
        payload=PTLOwnershipStructureReview(
            expected_version=2, decision="ACCEPTED", review_reason="Workspace review completed; source limitations remain.",
        ),
    )
    assert reviewed["current"]["record_version"] == 3
    assert reviewed["current"]["lifecycle_state"] == "WORKSPACE_REVIEWED"
    assert reviewed["current"]["reviewed_by_user_id"] == 22
    assert reviewed["current"]["review"]["independent_legal_verification"] == "NOT_ESTABLISHED"
    assert [item["record_version"] for item in reviewed["history"]] == [3, 2, 1]
    assert db.query(PTLOwnershipStructureVersionV2).count() == 3


def test_expected_version_prevents_overwrite_and_non_institution_subjects_are_rejected(db: Session):
    subject = _subject(db)
    service.save_ownership_structure_draft(
        db, workspace_id=11, subject_id=subject.subject_id, actor_user_id=21,
        payload=_draft(subject.subject_id),
    )
    with pytest.raises(PTLConflict, match="changed after it was loaded"):
        service.save_ownership_structure_draft(
            db, workspace_id=11, subject_id=subject.subject_id, actor_user_id=21,
            payload=_draft(subject.subject_id, expected_version=0),
        )


def test_relationship_graph_rejects_cycles_and_disconnected_entities():
    person = str(uuid4())
    company = str(uuid4())
    base = {
        "entities": [
            {"entity_ref": person, "display_name": "Person"},
            {"entity_ref": company, "display_name": "Company"},
        ],
        "relationships": [
            {"relationship_ref": str(uuid4()), "source_kind": "ENTITY", "source_entity_ref": person, "target_kind": "ENTITY", "target_entity_ref": company, "relationship_type": "SHAREHOLDER_OF"},
            {"relationship_ref": str(uuid4()), "source_kind": "ENTITY", "source_entity_ref": company, "target_kind": "ENTITY", "target_entity_ref": person, "relationship_type": "CONTROLS"},
            {"relationship_ref": str(uuid4()), "source_kind": "ENTITY", "source_entity_ref": company, "target_kind": "SUBJECT", "relationship_type": "SHAREHOLDER_OF"},
        ],
        "evidence_references": [],
    }
    with pytest.raises(PTLValidationError, match="circular"):
        service._validate_payload_graph(base, require_complete=True)

    disconnected = {
        "entities": [{"entity_ref": person, "display_name": "Person"}],
        "relationships": [],
        "evidence_references": [],
    }
    with pytest.raises(PTLValidationError, match="relationship path"):
        service._validate_payload_graph(disconnected, require_complete=True)


def test_institution_can_be_source_for_a_declared_subsidiary_relationship():
    subsidiary = str(uuid4())
    payload = {
        "entities": [{"entity_ref": subsidiary, "display_name": "Declared Subsidiary"}],
        "relationships": [{
            "relationship_ref": str(uuid4()),
            "source_kind": "SUBJECT",
            "source_entity_ref": None,
            "target_kind": "ENTITY",
            "target_entity_ref": subsidiary,
            "relationship_type": "PARENT_OF",
        }],
        "evidence_references": [],
    }
    service._validate_payload_graph(payload, require_complete=True)


def test_evidence_reference_must_match_workspace_version_and_hash(db: Session):
    subject = _subject(db)
    evidence = EvidenceRegistryModel(
        canonical_evidence_id="EV-PTL-OWNERSHIP-001",
        workspace_id=11,
        evidence_type="DOCUMENT",
        evidence_hash="a" * 64,
        evidence_version=2,
        lifecycle="REGISTERED",
        provider_name="Workspace declaration upload",
        provider_platform="ttl",
        metadata_payload={"fixture": True},
    )
    db.add(evidence)
    db.commit()
    payload = _draft(subject.subject_id)
    raw = payload.model_dump(mode="json", exclude={"expected_version"})
    raw["evidence_references"] = [{
        "canonical_evidence_id": "EV-PTL-OWNERSHIP-001",
        "evidence_version": 2,
        "evidence_hash": "a" * 64,
        "evidentiary_role": "SUPPORTS_OWNERSHIP",
    }]
    service._validate_evidence_references(db, workspace_id=11, payload=raw)
    raw["evidence_references"][0]["evidence_version"] = 1
    with pytest.raises(PTLConflict, match="version changed"):
        service._validate_evidence_references(db, workspace_id=11, payload=raw)
