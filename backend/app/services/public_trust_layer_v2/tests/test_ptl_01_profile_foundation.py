from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from uuid import UUID

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base
from app.models.user import User
from app.models.workspace import Workspace
from app.models.institutional_evidence_connectivity import IECInstitutionalProfileModel
from app.services.institutional_source_topology.persistence import (
    WorkspaceAccountModel,
    WorkspaceAccountSourceBindingModel,
)
from app.models.public_trust_layer_v2 import (
    PTLProfileConfigurationV2,
    PTLPublicationSnapshotV2,
    PTLPublicationV2,
    PTLSubjectRelationshipV2,
    PTLSubjectV2,
)
from app.services.public_trust_layer_v2.domain.snapshot import (
    build_draft_snapshot,
    canonical_snapshot_sha256,
)
from app.services.public_trust_layer_v2.domain.subject_rules import (
    normalize_subject_code,
    validate_profile_sections,
    validate_subject_relationship,
    validate_website_url,
)
from app.services.public_trust_layer_v2 import commercial_entitlements
from app.services.public_trust_layer_v2.services import profile_service
from app.services.public_trust_layer_v2.services.profile_service import (
    PTLConflict,
    PTLNotFound,
    PTLValidationError,
    create_draft_snapshot,
    create_account_subject,
    create_publication_draft,
    list_account_subject_candidates,
    create_relationship,
    create_subject,
    end_relationship,
    get_profile_configuration,
    get_subject,
    list_publication_drafts,
    set_profile_configuration,
    update_subject,
)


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
        WorkspaceAccountModel.__table__,
        WorkspaceAccountSourceBindingModel.__table__,
        PTLSubjectV2.__table__,
        PTLSubjectRelationshipV2.__table__,
        PTLProfileConfigurationV2.__table__,
        PTLPublicationV2.__table__,
        PTLPublicationSnapshotV2.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    # Exercise PTL profile-domain behavior independently of commercial gating.
    # This SQLite fixture intentionally does not provision Entitlements V2 tables or mappings.
    monkeypatch.setattr(commercial_entitlements, "entitlements_v2_enabled", lambda: False)
    monkeypatch.setattr(profile_service, "entitlements_v2_enabled", lambda: False)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session: Session = factory()
    session.add(Workspace(id=11, name="PTL test workspace"))
    session.add(User(id=21, email="ptl-test@example.invalid", name="PTL test actor"))
    session.commit()
    monkeypatch.setattr(profile_service, "_record_audit", lambda *_args, **_kwargs: None)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _subject(db: Session, subject_type: str, code: str, name: str):
    return create_subject(
        db,
        workspace_id=11,
        actor_user_id=21,
        subject_type=subject_type,
        subject_code=code,
        display_name=name,
    )


def _iec_profile(db: Session, profile_id: str, workspace_id: int = 11):
    profile = IECInstitutionalProfileModel(
        institutional_profile_id=profile_id,
        workspace_id=workspace_id,
        legal_name=f"{profile_id} Legal Entity",
        institution_type="ASSET_MANAGER",
        jurisdiction="Tanzania",
        operating_model="TEST",
        metadata_json={"fixture": True},
    )
    db.add(profile)
    db.commit()
    return profile


def test_institution_subject_can_link_existing_same_workspace_iec_identity(db: Session, monkeypatch: pytest.MonkeyPatch):
    profile = _iec_profile(db, "institution:iec-linked-001")
    audit_events = []
    monkeypatch.setattr(profile_service, "_record_audit", lambda _db, **kwargs: audit_events.append(kwargs))

    linked = create_subject(
        db,
        workspace_id=11,
        actor_user_id=21,
        subject_type="INSTITUTION",
        subject_code="linked-institution",
        display_name="PTL Profile Display Name",
        legal_name="PTL Declared Legal Name",
        iec_institutional_profile_id=profile.institutional_profile_id,
    )

    assert linked["subject_type"] == "INSTITUTION"
    assert linked["iec_institutional_profile_id"] == profile.institutional_profile_id
    assert linked["display_name"] == "PTL Profile Display Name"
    assert linked["legal_name"] == "PTL Declared Legal Name"
    assert audit_events[0]["event_type"] == "ptl.subject.created"
    assert audit_events[0]["new_state"]["iec_institutional_profile_id"] == profile.institutional_profile_id


def test_iec_identity_link_rejects_cross_workspace_and_non_institution_subjects(db: Session):
    _iec_profile(db, "institution:iec-private-002", workspace_id=12)

    with pytest.raises(PTLNotFound, match="not found in this workspace"):
        create_subject(
            db,
            workspace_id=11,
            actor_user_id=21,
            subject_type="INSTITUTION",
            subject_code="cross-workspace-link",
            display_name="Must Not Link",
            iec_institutional_profile_id="institution:iec-private-002",
        )

    _iec_profile(db, "institution:iec-valid-003")
    with pytest.raises(PTLValidationError, match="Only an institution subject"):
        create_subject(
            db,
            workspace_id=11,
            actor_user_id=21,
            subject_type="FUND",
            subject_code="fund-with-iec-link",
            display_name="Invalid Fund Link",
            iec_institutional_profile_id="institution:iec-valid-003",
        )


def test_iec_identity_can_be_linked_to_only_one_ptl_subject_per_workspace(db: Session):
    _iec_profile(db, "institution:iec-single-link-004")
    create_subject(
        db,
        workspace_id=11,
        actor_user_id=21,
        subject_type="INSTITUTION",
        subject_code="first-iec-link",
        display_name="First PTL Institution",
        iec_institutional_profile_id="institution:iec-single-link-004",
    )
    with pytest.raises(PTLConflict, match="already linked"):
        create_subject(
            db,
            workspace_id=11,
            actor_user_id=21,
            subject_type="INSTITUTION",
            subject_code="second-iec-link",
            display_name="Second PTL Institution",
            iec_institutional_profile_id="institution:iec-single-link-004",
        )


def test_iec_identity_reference_is_not_included_in_draft_or_public_projection(db: Session):
    _iec_profile(db, "institution:iec-private-snapshot-005")
    subject = create_subject(
        db,
        workspace_id=11,
        actor_user_id=21,
        subject_type="INSTITUTION",
        subject_code="private-iec-reference",
        display_name="Internal Profile",
        iec_institutional_profile_id="institution:iec-private-snapshot-005",
    )
    publication = create_publication_draft(
        db, workspace_id=11, subject_id=subject["subject_id"], actor_user_id=21
    )
    snapshot = create_draft_snapshot(
        db,
        workspace_id=11,
        publication_id=publication["publication_id"],
        actor_user_id=21,
    )
    import json
    serialized_snapshot = json.dumps(snapshot["snapshot_payload"], sort_keys=True)
    assert "iec_institutional_profile_id" not in serialized_snapshot
    assert "institution:iec-private-snapshot-005" not in serialized_snapshot
    assert snapshot["external_access_enabled"] is False


def test_subject_types_remain_distinct_and_workspace_scoped(db: Session):
    institution = _subject(db, "INSTITUTION", "Aurum Capital", "Aurum Capital")
    fund = _subject(db, "FUND", "Aurum Global Fund", "Aurum Global Fund")
    strategy = _subject(db, "STRATEGY", "Macro Trend", "Macro Trend")

    assert institution["subject_type"] == "INSTITUTION"
    assert fund["subject_type"] == "FUND"
    assert strategy["subject_type"] == "STRATEGY"
    assert len({institution["subject_id"], fund["subject_id"], strategy["subject_id"]}) == 3
    assert get_subject(db, workspace_id=11, subject_id=institution["subject_id"])["display_name"] == "Aurum Capital"
    with pytest.raises(PTLNotFound):
        get_subject(db, workspace_id=12, subject_id=institution["subject_id"])


def test_subject_codes_normalize_to_stable_workspace_identifiers():
    assert normalize_subject_code(" Aurum / Global Fund ") == "aurum-global-fund"
    with pytest.raises(ValueError):
        normalize_subject_code("---")


def test_website_url_rejects_non_http_and_embedded_credentials():
    assert validate_website_url("https://example.com/profile") == "https://example.com/profile"
    with pytest.raises(ValueError):
        validate_website_url("javascript:alert(1)")
    with pytest.raises(ValueError):
        validate_website_url("https://user:secret@example.com")


def test_relationship_direction_is_explicit_and_rejects_invalid_pair(db: Session):
    institution = _subject(db, "INSTITUTION", "institution-a", "Institution A")
    fund = _subject(db, "FUND", "fund-a", "Fund A")
    strategy = _subject(db, "STRATEGY", "strategy-a", "Strategy A")

    link = create_relationship(
        db,
        workspace_id=11,
        actor_user_id=21,
        source_subject_id=institution["subject_id"],
        target_subject_id=fund["subject_id"],
        relationship_type="INSTITUTION_MANAGES_FUND",
        effective_from=date(2026, 1, 1),
    )
    assert link["status"] == "ACTIVE"
    assert link["effective_from"] == "2026-01-01"

    strategy_link = create_relationship(
        db,
        workspace_id=11,
        actor_user_id=21,
        source_subject_id=fund["subject_id"],
        target_subject_id=strategy["subject_id"],
        relationship_type="FUND_HAS_STRATEGY",
        effective_from=date(2026, 2, 1),
    )
    assert strategy_link["relationship_type"] == "FUND_HAS_STRATEGY"

    with pytest.raises(PTLValidationError):
        create_relationship(
            db,
            workspace_id=11,
            actor_user_id=21,
            source_subject_id=fund["subject_id"],
            target_subject_id=institution["subject_id"],
            relationship_type="INSTITUTION_MANAGES_FUND",
            effective_from=date(2026, 1, 1),
        )


def test_relationship_end_preserves_history_and_rejects_invalid_date(db: Session):
    institution = _subject(db, "INSTITUTION", "institution-b", "Institution B")
    fund = _subject(db, "FUND", "fund-b", "Fund B")
    link = create_relationship(
        db,
        workspace_id=11,
        actor_user_id=21,
        source_subject_id=institution["subject_id"],
        target_subject_id=fund["subject_id"],
        relationship_type="INSTITUTION_MANAGES_FUND",
        effective_from=date(2026, 3, 1),
    )
    with pytest.raises(PTLValidationError):
        end_relationship(
            db,
            workspace_id=11,
            relationship_id=link["relationship_id"],
            actor_user_id=21,
            effective_to=date(2026, 2, 28),
        )
    ended = end_relationship(
        db,
        workspace_id=11,
        relationship_id=link["relationship_id"],
        actor_user_id=21,
        effective_to=date(2026, 6, 30),
    )
    assert ended["status"] == "ENDED"
    assert ended["effective_to"] == "2026-06-30"
    with pytest.raises(PTLConflict):
        create_relationship(
            db,
            workspace_id=11,
            actor_user_id=21,
            source_subject_id=institution["subject_id"],
            target_subject_id=fund["subject_id"],
            relationship_type="INSTITUTION_MANAGES_FUND",
            effective_from=date(2026, 6, 30),
        )
    restarted = create_relationship(
        db,
        workspace_id=11,
        actor_user_id=21,
        source_subject_id=institution["subject_id"],
        target_subject_id=fund["subject_id"],
        relationship_type="INSTITUTION_MANAGES_FUND",
        effective_from=date(2026, 7, 1),
    )
    assert restarted["status"] == "ACTIVE"


def test_duplicate_active_relationship_is_rejected(db: Session):
    institution = _subject(db, "INSTITUTION", "institution-c", "Institution C")
    fund = _subject(db, "FUND", "fund-c", "Fund C")
    kwargs = dict(
        workspace_id=11,
        actor_user_id=21,
        source_subject_id=institution["subject_id"],
        target_subject_id=fund["subject_id"],
        relationship_type="INSTITUTION_MANAGES_FUND",
        effective_from=date(2026, 4, 1),
    )
    create_relationship(db, **kwargs)
    with pytest.raises(PTLConflict):
        create_relationship(db, **kwargs)


def test_profile_sections_are_subject_specific_and_ordered():
    included, order = validate_profile_sections(
        "INSTITUTION",
        ["governance", "institutional_identity"],
        ["institutional_identity", "governance"],
    )
    assert set(included) == {"governance", "institutional_identity"}
    assert order == ["institutional_identity", "governance"]
    with pytest.raises(ValueError):
        validate_profile_sections("STRATEGY", ["ownership_and_structure"], ["ownership_and_structure"])
    with pytest.raises(ValueError):
        validate_profile_sections("INSTITUTION", ["governance"], [])


def test_profile_configuration_uses_optimistic_versioning(db: Session):
    institution = _subject(db, "INSTITUTION", "institution-d", "Institution D")
    initial = get_profile_configuration(db, workspace_id=11, subject_id=institution["subject_id"])
    assert initial["version"] == 0

    saved = set_profile_configuration(
        db,
        workspace_id=11,
        subject_id=institution["subject_id"],
        actor_user_id=21,
        expected_version=0,
        included_sections=["institutional_identity", "governance"],
        section_order=["governance", "institutional_identity"],
    )
    assert saved["version"] == 1
    assert saved["section_order"] == ["governance", "institutional_identity"]

    with pytest.raises(PTLConflict):
        set_profile_configuration(
            db,
            workspace_id=11,
            subject_id=institution["subject_id"],
            actor_user_id=21,
            expected_version=0,
            included_sections=["institutional_identity"],
            section_order=["institutional_identity"],
        )


def test_subject_update_uses_optimistic_versioning(db: Session):
    institution = _subject(db, "INSTITUTION", "institution-e", "Institution E")
    updated = update_subject(
        db,
        workspace_id=11,
        subject_id=institution["subject_id"],
        actor_user_id=21,
        expected_version=1,
        display_name="Institution E Holdings",
    )
    assert updated["version"] == 2
    with pytest.raises(PTLConflict):
        update_subject(
            db,
            workspace_id=11,
            subject_id=institution["subject_id"],
            actor_user_id=21,
            expected_version=1,
            display_name="Stale write",
        )


def test_account_subject_update_requires_page_and_account_operation_entitlements(
    db: Session, monkeypatch: pytest.MonkeyPatch
):
    account = _workspace_account(db)
    subject = PTLSubjectV2(
        workspace_id=11,
        subject_type="ACCOUNT",
        workspace_account_id=account.workspace_account_id,
        subject_code="account-subject-update-entitlement",
        display_name="cTrader account …8956",
        profile_status="ACTIVE",
        created_by_user_id=21,
        updated_by_user_id=21,
    )
    db.add(subject)
    db.commit()

    monkeypatch.setattr(profile_service, "entitlements_v2_enabled", lambda: True)
    checked_entitlements = []
    monkeypatch.setattr(
        profile_service,
        "require_ptl_feature_entitlement",
        lambda _db, **kwargs: checked_entitlements.append(kwargs),
    )

    updated = update_subject(
        db,
        workspace_id=11,
        subject_id=subject.subject_id,
        actor_user_id=21,
        expected_version=1,
        display_name="cTrader Demo account · EUR · …8956",
        description="Verified cTrader demo account; currency EUR; active authoritative provider connection. Account holder, ownership, mandate and broker-account reconciliation are not yet established.",
    )

    assert updated["version"] == 2
    assert [item["entitlement_key"] for item in checked_entitlements] == [
        "feature.public_trust.page.fund_institution_strategy_profile.access",
        "feature.public_trust.account_subject.manage",
    ]
    assert all(item["workspace_id"] == 11 for item in checked_entitlements)


def test_non_account_subject_updates_remain_fail_closed_when_entitlements_v2_is_enabled(
    db: Session, monkeypatch: pytest.MonkeyPatch
):
    institution = _subject(db, "INSTITUTION", "institution-v2-update", "Institution V2 Update")
    monkeypatch.setattr(profile_service, "entitlements_v2_enabled", lambda: True)

    with pytest.raises(HTTPException) as error:
        update_subject(
            db,
            workspace_id=11,
            subject_id=institution["subject_id"],
            actor_user_id=21,
            expected_version=1,
            display_name="Must remain gated",
        )

    assert error.value.status_code == 503
    assert error.value.detail["code"] == "ptl_operation_entitlement_mapping_pending"


def test_account_profile_configuration_update_requires_page_and_account_operation_entitlements(
    db: Session, monkeypatch: pytest.MonkeyPatch
):
    account = _workspace_account(db)
    subject = PTLSubjectV2(
        workspace_id=11,
        subject_type="ACCOUNT",
        workspace_account_id=account.workspace_account_id,
        subject_code="account-profile-configuration-entitlement",
        display_name="cTrader account …8956",
        profile_status="ACTIVE",
        created_by_user_id=21,
        updated_by_user_id=21,
    )
    db.add(subject)
    db.commit()

    monkeypatch.setattr(profile_service, "entitlements_v2_enabled", lambda: True)
    checked_entitlements = []
    monkeypatch.setattr(
        profile_service,
        "require_ptl_feature_entitlement",
        lambda _db, **kwargs: checked_entitlements.append(kwargs),
    )
    account_sections = [
        "account_identity",
        "account_provider",
        "account_association",
        "account_ownership",
        "account_mandate",
        "account_connections",
        "account_documents",
        "account_access_disclosure",
    ]

    saved = set_profile_configuration(
        db,
        workspace_id=11,
        subject_id=subject.subject_id,
        actor_user_id=21,
        expected_version=0,
        included_sections=account_sections,
        section_order=account_sections,
    )

    assert saved["version"] == 1
    assert saved["included_sections"] == account_sections
    assert saved["section_order"] == account_sections
    assert [item["entitlement_key"] for item in checked_entitlements] == [
        "feature.public_trust.page.fund_institution_strategy_profile.access",
        "feature.public_trust.account_subject.manage",
    ]
    assert all(item["workspace_id"] == 11 for item in checked_entitlements)


def test_non_account_profile_configuration_remains_fail_closed_when_entitlements_v2_is_enabled(
    db: Session, monkeypatch: pytest.MonkeyPatch
):
    institution = _subject(db, "INSTITUTION", "institution-v2-configuration", "Institution V2 Configuration")
    monkeypatch.setattr(profile_service, "entitlements_v2_enabled", lambda: True)

    with pytest.raises(HTTPException) as error:
        set_profile_configuration(
            db,
            workspace_id=11,
            subject_id=institution["subject_id"],
            actor_user_id=21,
            expected_version=0,
            included_sections=["institutional_identity"],
            section_order=["institutional_identity"],
        )

    assert error.value.status_code == 503
    assert error.value.detail["code"] == "ptl_operation_entitlement_mapping_pending"
    assert error.value.detail["operation_id"] == (
        "PTL-PROF-05 profile configuration commercial capability not mapped"
    )


def test_draft_publication_and_snapshot_never_enable_external_access(db: Session):
    institution = _subject(db, "INSTITUTION", "institution-f", "Institution F")
    fund = _subject(db, "FUND", "fund-f", "Fund F")
    create_relationship(
        db,
        workspace_id=11,
        actor_user_id=21,
        source_subject_id=institution["subject_id"],
        target_subject_id=fund["subject_id"],
        relationship_type="INSTITUTION_MANAGES_FUND",
        effective_from=date(2026, 1, 1),
    )
    set_profile_configuration(
        db,
        workspace_id=11,
        subject_id=institution["subject_id"],
        actor_user_id=21,
        expected_version=0,
        included_sections=["institutional_identity"],
        section_order=["institutional_identity"],
    )
    publication = create_publication_draft(
        db,
        workspace_id=11,
        subject_id=institution["subject_id"],
        actor_user_id=21,
    )
    assert publication["lifecycle_state"] == "DRAFT"
    assert publication["external_access_enabled"] is False
    assert publication["audience_class"] is None

    snapshot = create_draft_snapshot(
        db,
        workspace_id=11,
        publication_id=publication["publication_id"],
        actor_user_id=21,
    )
    assert snapshot["snapshot_kind"] == "DRAFT_PREVIEW"
    assert snapshot["external_access_enabled"] is False
    assert snapshot["snapshot_payload"]["disclosure"]["audience_class"] is None
    assert snapshot["snapshot_payload"]["disclosure"]["external_access_enabled"] is False
    assert len(snapshot["snapshot_payload"]["subject_relationships"]) == 1
    assert snapshot["snapshot_payload"]["subject_relationships"][0]["relationship_type"] == "INSTITUTION_MANAGES_FUND"
    assert snapshot["snapshot_sha256"] == canonical_snapshot_sha256(snapshot["snapshot_payload"])
    assert list_publication_drafts(db, workspace_id=11, subject_id=institution["subject_id"])[0]["latest_snapshot"]["snapshot_sha256"] == snapshot["snapshot_sha256"]


def test_second_open_publication_draft_is_rejected(db: Session):
    institution = _subject(db, "INSTITUTION", "institution-g", "Institution G")
    create_publication_draft(db, workspace_id=11, subject_id=institution["subject_id"], actor_user_id=21)
    with pytest.raises(PTLConflict):
        create_publication_draft(db, workspace_id=11, subject_id=institution["subject_id"], actor_user_id=21)


def test_snapshot_hash_is_deterministic_for_same_canonical_payload():
    payload = {
        "schema_version": 1,
        "identity": {"workspace_id": 11, "subject_id": "subject-a"},
        "disclosure": {"external_access_enabled": False, "audience_class": None},
    }
    assert canonical_snapshot_sha256(payload) == canonical_snapshot_sha256(dict(reversed(list(payload.items()))))


def test_subject_type_and_relationship_contracts_are_closed():
    assert validate_subject_relationship("INSTITUTION", "FUND", "INSTITUTION_MANAGES_FUND", __import__("uuid").uuid4(), __import__("uuid").uuid4()) == "INSTITUTION_MANAGES_FUND"
    with pytest.raises(ValueError):
        validate_subject_relationship("STRATEGY", "INSTITUTION", "AFFILIATED_WITH", __import__("uuid").uuid4(), __import__("uuid").uuid4())


def test_later_profile_change_creates_new_snapshot_without_rewriting_prior_snapshot(db: Session):
    institution = _subject(db, "INSTITUTION", "institution-h", "Institution H")
    publication = create_publication_draft(
        db, workspace_id=11, subject_id=institution["subject_id"], actor_user_id=21
    )
    first = create_draft_snapshot(
        db, workspace_id=11, publication_id=publication["publication_id"], actor_user_id=21
    )
    update_subject(
        db, workspace_id=11, subject_id=institution["subject_id"], actor_user_id=21,
        expected_version=1, display_name="Institution H Updated",
    )
    second = create_draft_snapshot(
        db, workspace_id=11, publication_id=publication["publication_id"], actor_user_id=21
    )
    assert second["publication_version"] == first["publication_version"] + 1
    prior = db.query(PTLPublicationSnapshotV2).filter(
        PTLPublicationSnapshotV2.workspace_id == 11,
        PTLPublicationSnapshotV2.snapshot_id == UUID(first["snapshot_id"]),
    ).first()
    assert prior.snapshot_payload["subject_projection"]["display_name"] == "Institution H"
    assert prior.snapshot_sha256 == first["snapshot_sha256"]
    assert second["snapshot_payload"]["subject_projection"]["display_name"] == "Institution H Updated"



def test_subject_activation_is_explicit_versioned_and_audited(db: Session, monkeypatch: pytest.MonkeyPatch):
    # This test exercises the lifecycle contract independently of commercial authorization.
    monkeypatch.setattr(profile_service, "entitlements_v2_enabled", lambda: False)
    draft = _subject(db, "INSTITUTION", "activation-institution", "Activation Institution")
    audit_events = []
    monkeypatch.setattr(profile_service, "_record_audit", lambda _db, **kwargs: audit_events.append(kwargs))

    activated = profile_service.activate_subject(
        db,
        workspace_id=11,
        subject_id=draft["subject_id"],
        actor_user_id=21,
        expected_version=draft["version"],
        reason="Identity record reviewed for internal allocator due diligence.",
    )

    assert activated["profile_status"] == "ACTIVE"
    assert activated["version"] == draft["version"] + 1
    assert activated["updated_by_user_id"] == 21
    assert audit_events == [{
        "workspace_id": 11,
        "actor_user_id": 21,
        "event_type": "ptl.subject.activated",
        "entity_type": "ptl_subject",
        "entity_id": draft["subject_id"],
        "old_state": {"profile_status": "DRAFT", "version": draft["version"]},
        "new_state": {
            "profile_status": "ACTIVE",
            "version": draft["version"] + 1,
            "activation_reason": "Identity record reviewed for internal allocator due diligence.",
        },
    }]

    persisted = db.query(PTLSubjectV2).filter(PTLSubjectV2.subject_id == UUID(draft["subject_id"])).one()
    assert persisted.profile_status == "ACTIVE"
    assert persisted.version == draft["version"] + 1
    assert persisted.updated_by_user_id == 21


def test_subject_activation_rejects_stale_version_and_repeated_activation(db: Session, monkeypatch: pytest.MonkeyPatch):
    # Keep this lifecycle regression independent from the separate activation entitlement gate.
    monkeypatch.setattr(profile_service, "entitlements_v2_enabled", lambda: False)
    draft = _subject(db, "FUND", "activation-fund", "Activation Fund")

    with pytest.raises(PTLConflict, match="changed after it was loaded"):
        profile_service.activate_subject(
            db, workspace_id=11, subject_id=draft["subject_id"], actor_user_id=21,
            expected_version=draft["version"] + 1, reason="Stale request test",
        )
    unchanged = db.query(PTLSubjectV2).filter(PTLSubjectV2.subject_id == UUID(draft["subject_id"])).one()
    assert unchanged.profile_status == "DRAFT"
    assert unchanged.version == draft["version"]

    active = profile_service.activate_subject(
        db, workspace_id=11, subject_id=draft["subject_id"], actor_user_id=21,
        expected_version=draft["version"], reason="Approved for internal reporting",
    )
    with pytest.raises(PTLConflict, match="already active"):
        profile_service.activate_subject(
            db, workspace_id=11, subject_id=draft["subject_id"], actor_user_id=21,
            expected_version=active["version"], reason="Repeated action",
        )
    persisted = db.query(PTLSubjectV2).filter(PTLSubjectV2.subject_id == UUID(draft["subject_id"])).one()
    assert persisted.profile_status == "ACTIVE"
    assert persisted.version == active["version"]


def test_subject_activation_rejects_archived_cross_workspace_and_blank_reason(db: Session, monkeypatch: pytest.MonkeyPatch):
    # Keep this lifecycle regression independent from the separate activation entitlement gate.
    monkeypatch.setattr(profile_service, "entitlements_v2_enabled", lambda: False)
    archived = _subject(db, "STRATEGY", "activation-archived", "Archived Strategy")
    archived_row = db.query(PTLSubjectV2).filter(PTLSubjectV2.subject_id == UUID(archived["subject_id"])).one()
    archived_row.profile_status = "ARCHIVED"
    archived_row.version = archived["version"] + 1
    db.commit()
    with pytest.raises(PTLConflict, match="Archived profile subjects"):
        profile_service.activate_subject(
            db, workspace_id=11, subject_id=archived["subject_id"], actor_user_id=21,
            expected_version=archived_row.version, reason="Archived record review",
        )

    draft = _subject(db, "INSTITUTION", "activation-reason", "Reason Test Institution")
    with pytest.raises(PTLValidationError, match="Activation reason"):
        profile_service.activate_subject(
            db, workspace_id=11, subject_id=draft["subject_id"], actor_user_id=21,
            expected_version=draft["version"], reason="   ",
        )
    with pytest.raises(PTLNotFound, match="not found"):
        profile_service.activate_subject(
            db, workspace_id=12, subject_id=draft["subject_id"], actor_user_id=21,
            expected_version=draft["version"], reason="Cross-workspace isolation test",
        )
    persisted = db.query(PTLSubjectV2).filter(PTLSubjectV2.subject_id == UUID(draft["subject_id"])).one()
    assert persisted.profile_status == "DRAFT"
    assert persisted.version == draft["version"]


def _workspace_account(
    db: Session,
    *,
    account_id: str = "workspace-account-001",
    workspace_id: int = 11,
    identity_state: str = "VERIFIED",
):
    now = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)
    row = WorkspaceAccountModel(
        workspace_account_id=account_id,
        workspace_id=workspace_id,
        account_key=f"provider|{account_id}|DEMO",
        provider_id="provider:mt5",
        provider_name="MetaTrader 5",
        platform="MT5",
        environment="DEMO",
        provider_account_id="123456789",
        account_name="QA Account",
        account_type="HEDGING",
        currency="USD",
        identity_state=identity_state,
        first_seen_at=now,
        last_seen_at=now,
        metadata_json={"must_not_be_projected": "sensitive-provider-metadata"},
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.commit()
    return row


def _account_projection(
    account_id: str,
    *,
    workspace_id: int = 11,
    identity_state: str = "VERIFIED",
    active_bindings: int = 1,
):
    return {
        "workspace_id": workspace_id,
        "workspace_account_id": account_id,
        "provider_id": "provider:mt5",
        "provider_name": "MetaTrader 5",
        "platform": "MT5",
        "environment": "DEMO",
        "provider_account_id_masked": "…6789",
        "account_name": "QA Account",
        "account_type": "HEDGING",
        "currency": "USD",
        "identity_state": identity_state,
        "first_seen_at": "2026-12-21T09:00:00+00:00",
        "last_seen_at": "2026-12-21T09:00:00+00:00",
        "source_count": active_bindings,
        "active_source_count": active_bindings,
        "active_provider_connection_count": active_bindings,
        "active_provider_source_context_count": 0,
        "active_authoritative_binding_count": active_bindings,
        "broker_account_reconciliation": {
            "state": "NOT_RECONCILED",
            "notice": "BrokerAccount identities remain separate until explicit reconciliation.",
        },
    }


def test_account_subject_creation_uses_verified_workspace_identity_and_is_draft(
    db: Session, monkeypatch: pytest.MonkeyPatch
):
    _workspace_account(db)
    projection = _account_projection("workspace-account-001")
    monkeypatch.setattr(
        profile_service,
        "_get_account_identity_projection",
        lambda _db, **_kwargs: dict(projection),
    )

    result = create_account_subject(
        db,
        workspace_id=11,
        actor_user_id=21,
        workspace_account_id="workspace-account-001",
    )

    assert result["subject_type"] == "ACCOUNT"
    assert result["workspace_account_id"] == "workspace-account-001"
    assert result["profile_status"] == "DRAFT"
    assert result["account_identity"]["identity_state"] == "VERIFIED"
    assert result["account_identity"]["provider_account_id_masked"] == "…6789"
    assert "provider_account_id" not in result["account_identity"]
    assert "metadata_json" not in result["account_identity"]
    assert result["profile_configuration"]["included_sections"] == [
        "account_identity",
        "account_provider",
        "account_association",
        "account_ownership",
        "account_mandate",
        "account_connections",
        "account_documents",
        "account_access_disclosure",
    ]
    assert result["account_identity"]["broker_account_reconciliation"]["state"] == "NOT_RECONCILED"


def test_account_subject_creation_rejects_unverified_identity_and_missing_authoritative_binding(
    db: Session, monkeypatch: pytest.MonkeyPatch
):
    _workspace_account(db, account_id="workspace-account-unverified")
    _workspace_account(db, account_id="workspace-account-no-binding")
    projections = {
        "workspace-account-unverified": _account_projection(
            "workspace-account-unverified", identity_state="DISCOVERED", active_bindings=1
        ),
        "workspace-account-no-binding": _account_projection(
            "workspace-account-no-binding", identity_state="VERIFIED", active_bindings=0
        ),
    }
    monkeypatch.setattr(
        profile_service,
        "_get_account_identity_projection",
        lambda _db, **kwargs: dict(projections[kwargs["workspace_account_id"]]),
    )

    with pytest.raises(PTLConflict, match="VERIFIED"):
        create_account_subject(
            db, workspace_id=11, actor_user_id=21,
            workspace_account_id="workspace-account-unverified",
        )
    with pytest.raises(PTLConflict, match="active provider-connection"):
        create_account_subject(
            db, workspace_id=11, actor_user_id=21,
            workspace_account_id="workspace-account-no-binding",
        )
    assert db.query(PTLSubjectV2).filter(PTLSubjectV2.subject_type == "ACCOUNT").count() == 0


def test_account_subject_reference_is_workspace_scoped_and_unique(db: Session):
    _workspace_account(db)
    foreign_account = _workspace_account(
        db, account_id="workspace-account-foreign", workspace_id=12
    )
    assert foreign_account.workspace_id == 12

    invalid = PTLSubjectV2(
        workspace_id=11,
        subject_type="ACCOUNT",
        workspace_account_id="workspace-account-foreign",
        subject_code="foreign-account-reference",
        display_name="Must not link foreign workspace account",
        profile_status="DRAFT",
        created_by_user_id=21,
        updated_by_user_id=21,
    )
    db.add(invalid)
    with pytest.raises(Exception):
        db.flush()
    db.rollback()


def test_account_subject_candidates_report_readiness_and_existing_links(
    db: Session, monkeypatch: pytest.MonkeyPatch
):
    _workspace_account(db, account_id="workspace-account-ready")
    _workspace_account(db, account_id="workspace-account-unverified")
    _workspace_account(db, account_id="workspace-account-no-binding")
    existing = PTLSubjectV2(
        workspace_id=11,
        subject_type="ACCOUNT",
        workspace_account_id="workspace-account-ready",
        subject_code="existing-account-subject",
        display_name="Existing account subject",
        profile_status="DRAFT",
        created_by_user_id=21,
        updated_by_user_id=21,
    )
    db.add(existing)
    db.commit()
    rows = [
        _account_projection("workspace-account-ready"),
        _account_projection("workspace-account-unverified", identity_state="DISCOVERED"),
        _account_projection("workspace-account-no-binding", active_bindings=0),
    ]
    monkeypatch.setattr(
        profile_service,
        "_account_identity_projections",
        lambda _db, **kwargs: {
            "workspace_id": 11,
            "items": rows,
            "page": kwargs["page"],
            "page_size": kwargs["page_size"],
            "total": len(rows),
            "has_more": False,
            "source_of_truth": "INSTITUTIONAL_SOURCE_TOPOLOGY",
        },
    )

    result = list_account_subject_candidates(db, workspace_id=11, page=1, page_size=50)

    by_id = {item["workspace_account_id"]: item for item in result["items"]}
    assert by_id["workspace-account-ready"]["eligibility_state"] == "ALREADY_LINKED"
    assert by_id["workspace-account-unverified"]["eligibility_state"] == "IDENTITY_NOT_VERIFIED"
    assert by_id["workspace-account-no-binding"]["eligibility_state"] == "AUTHORITATIVE_SOURCE_BINDING_REQUIRED"
    assert result["source_of_truth"] == "INSTITUTIONAL_SOURCE_TOPOLOGY"
    assert result["broker_account_reconciliation"] == "NOT_RECONCILED"


def test_account_subject_activation_rechecks_identity_and_binding_state(
    db: Session, monkeypatch: pytest.MonkeyPatch
):
    _workspace_account(db)
    verified_projection = _account_projection("workspace-account-001")
    monkeypatch.setattr(
        profile_service,
        "_get_account_identity_projection",
        lambda _db, **_kwargs: dict(verified_projection),
    )
    draft = create_account_subject(
        db,
        workspace_id=11,
        actor_user_id=21,
        workspace_account_id="workspace-account-001",
    )
    stale_projection = _account_projection(
        "workspace-account-001", identity_state="REVOKED", active_bindings=0
    )
    monkeypatch.setattr(
        profile_service,
        "_get_account_identity_projection",
        lambda _db, **_kwargs: dict(stale_projection),
    )

    with pytest.raises(PTLConflict, match="VERIFIED identity"):
        profile_service.activate_subject(
            db,
            workspace_id=11,
            subject_id=draft["subject_id"],
            actor_user_id=21,
            expected_version=draft["version"],
            reason="Account identity is revalidated before activation.",
        )
    persisted = db.query(PTLSubjectV2).filter(
        PTLSubjectV2.subject_id == UUID(draft["subject_id"])
    ).one()
    assert persisted.profile_status == "DRAFT"


def test_account_profile_configuration_exposes_all_eight_account_sections():
    expected = [
        "account_identity",
        "account_provider",
        "account_association",
        "account_ownership",
        "account_mandate",
        "account_connections",
        "account_documents",
        "account_access_disclosure",
    ]
    included, order = validate_profile_sections("ACCOUNT", expected, expected)
    assert included == expected
    assert order == expected
    with pytest.raises(ValueError):
        validate_profile_sections("ACCOUNT", ["institutional_identity"], ["institutional_identity"])
    with pytest.raises(ValueError):
        validate_profile_sections("ACCOUNT", ["account_identity", "governance"], ["account_identity", "governance"])


def test_account_activation_sql_locks_canonical_identity_and_active_binding_rows():
    sql_path = Path(__file__).resolve().parent.parent / "sql" / "014_ptl_p01_activation_replace_apply.sql"
    sql = sql_path.read_text(encoding="utf-8")
    account_guard = sql.split("SELECT a.identity_state", 1)[1].split(
        "IF NOT FOUND OR v_account_identity_state", 1
    )[0]
    binding_guard = sql.split("SELECT b.binding_id", 1)[1].split(
        "IF NOT FOUND THEN", 1
    )[0]
    assert "FOR SHARE" in account_guard
    assert "FOR SHARE" in binding_guard
    assert "b.state = 'ACTIVE'" in binding_guard
    assert "b.source_type IN ('PROVIDER_CONNECTION','PROVIDER_SOURCE_CONTEXT')" in binding_guard


def test_generic_subject_creation_does_not_accept_account_type(db: Session):
    with pytest.raises(PTLValidationError, match="supports Institution, Fund or Strategy only"):
        create_subject(
            db,
            workspace_id=11,
            actor_user_id=21,
            subject_type="ACCOUNT",
            subject_code="generic-account-create",
            display_name="Must use dedicated account operation",
        )

def test_account_subject_candidates_accept_future_provider_with_active_source_context(
    db: Session, monkeypatch: pytest.MonkeyPatch
):
    # Provider identity is data from Institutional Source Topology, not a hard-coded allowlist.
    future_provider_projection = {
        **_account_projection("workspace-account-future-provider"),
        "provider_id": "provider:future-exchange",
        "provider_name": "Future Exchange",
        "platform": "FEX",
        "active_provider_connection_count": 0,
        "active_provider_source_context_count": 1,
        "active_authoritative_binding_count": 1,
    }
    monkeypatch.setattr(
        profile_service,
        "_account_identity_projections",
        lambda _db, **kwargs: {
            "workspace_id": 11,
            "items": [future_provider_projection],
            "page": kwargs["page"],
            "page_size": kwargs["page_size"],
            "total": 1,
            "has_more": False,
            "source_of_truth": "INSTITUTIONAL_SOURCE_TOPOLOGY",
        },
    )

    result = list_account_subject_candidates(db, workspace_id=11, page=1, page_size=50)

    assert result["source_of_truth"] == "INSTITUTIONAL_SOURCE_TOPOLOGY"
    assert result["items"][0]["provider_name"] == "Future Exchange"
    assert result["items"][0]["active_provider_connection_count"] == 0
    assert result["items"][0]["active_provider_source_context_count"] == 1
    assert result["items"][0]["available_for_profile"] is True

