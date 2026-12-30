from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from types import SimpleNamespace

import pytest

from app.services.public_report_verification_v2 import report_publication_approval as approval


def _event(*, workspace_id, review_id, sequence, event_type, stage, decision, actor,
           reason, previous_hash, created_at=None):
    event_id = uuid4()
    created_at = created_at or (datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc) + timedelta(seconds=sequence))
    digest = approval._event_digest(
        workspace_id=workspace_id,
        event_id=event_id,
        review_id=review_id,
        event_sequence=sequence,
        event_type=event_type,
        approval_stage=stage,
        decision=decision,
        reason=reason,
        actor_user_id=actor,
        previous_event_sha256=previous_hash,
        created_at=created_at,
    )
    return {
        "workspace_id": workspace_id,
        "event_id": event_id,
        "review_id": review_id,
        "event_sequence": sequence,
        "event_type": event_type,
        "approval_stage": stage,
        "decision": decision,
        "reason": reason,
        "actor_user_id": actor,
        "previous_event_sha256": previous_hash,
        "event_sha256": digest,
        "created_at": created_at,
    }


def _approved_chain(submitter=7, disclosure_reviewer=8, publication_reviewer=9):
    workspace_id = 41
    review_id = uuid4()
    first = _event(
        workspace_id=workspace_id, review_id=review_id, sequence=1,
        event_type="SUBMITTED", stage=None, decision=None, actor=submitter,
        reason="Submitted for independent PTL report review", previous_hash=None,
    )
    second = _event(
        workspace_id=workspace_id, review_id=review_id, sequence=2,
        event_type="DECISION_RECORDED", stage="DISCLOSURE_REVIEW", decision="APPROVED",
        actor=disclosure_reviewer, reason="Disclosure reviewed and approved",
        previous_hash=first["event_sha256"],
    )
    third = _event(
        workspace_id=workspace_id, review_id=review_id, sequence=3,
        event_type="DECISION_RECORDED", stage="PUBLICATION_AUTHORIZATION", decision="APPROVED",
        actor=publication_reviewer, reason="Publication independently authorized",
        previous_hash=second["event_sha256"],
    )
    return {
        "workspace_id": workspace_id,
        "review_id": review_id,
        "submitted_by_user_id": submitter,
    }, [first, second, third]


def test_two_stage_approval_chain_verifies_and_binds_distinct_reviewers():
    review, events = _approved_chain()
    assert approval._verify_event_chain(review, events) is True
    assert approval._status_from_events(events) == "APPROVED_FOR_PUBLICATION"
    assert events[0]["actor_user_id"] != events[1]["actor_user_id"]
    assert events[1]["actor_user_id"] != events[2]["actor_user_id"]


@pytest.mark.parametrize(
    "submitter,disclosure_reviewer,publication_reviewer",
    [
        (7, 7, 9),  # submitter cannot approve
        (7, 8, 8),  # same reviewer cannot approve both stages
    ],
)
def test_two_stage_approval_chain_rejects_insufficient_actor_separation(
    submitter, disclosure_reviewer, publication_reviewer
):
    review, events = _approved_chain(submitter, disclosure_reviewer, publication_reviewer)
    assert approval._verify_event_chain(review, events) is False


def test_two_stage_approval_chain_rejects_event_tampering():
    review, events = _approved_chain()
    events[1] = {**events[1], "reason": "Changed after approval"}
    assert approval._verify_event_chain(review, events) is False


def test_two_stage_approval_chain_rejects_broken_previous_hash():
    review, events = _approved_chain()
    events[2] = {**events[2], "previous_event_sha256": "f" * 64}
    assert approval._verify_event_chain(review, events) is False


def test_rejected_disclosure_review_is_terminal():
    workspace_id = 41
    review_id = uuid4()
    first = _event(
        workspace_id=workspace_id, review_id=review_id, sequence=1,
        event_type="SUBMITTED", stage=None, decision=None, actor=7,
        reason="Submitted", previous_hash=None,
    )
    second = _event(
        workspace_id=workspace_id, review_id=review_id, sequence=2,
        event_type="DECISION_RECORDED", stage="DISCLOSURE_REVIEW", decision="REJECTED",
        actor=8, reason="Insufficient disclosure redaction", previous_hash=first["event_sha256"],
    )
    chain = [first, second]
    assert approval._verify_event_chain({
        "workspace_id": workspace_id,
        "review_id": review_id,
        "submitted_by_user_id": 7,
    }, chain) is True
    assert approval._status_from_events(chain) == "REJECTED_AT_DISCLOSURE_REVIEW"


def test_rejected_publication_authorization_is_terminal():
    review, events = _approved_chain()
    events[2] = _event(
        workspace_id=41, review_id=events[0]["review_id"], sequence=3,
        event_type="DECISION_RECORDED", stage="PUBLICATION_AUTHORIZATION", decision="REJECTED",
        actor=9, reason="Publication authorization denied", previous_hash=events[1]["event_sha256"],
    )
    assert approval._verify_event_chain(review, events) is True
    assert approval._status_from_events(events) == "REJECTED_AT_PUBLICATION_AUTHORIZATION"


def test_review_migration_is_additive_and_preserves_immutability_and_rls():
    sql_path = Path(__file__).parents[1] / "sql" / "public_report_verification_v2_slice_3" / "01_install_ptl_report_publication_review_v2.sql"
    sql = sql_path.read_text(encoding="utf-8").upper()
    assert "CREATE TABLE PUBLIC.TTL_PTL_REPORT_PUBLICATION_REVIEWS_V2" in sql
    assert "CREATE TABLE PUBLIC.TTL_PTL_REPORT_PUBLICATION_REVIEW_EVENTS_V2" in sql
    assert sql.count("ENABLE ROW LEVEL SECURITY") == 2
    assert sql.count("FORCE ROW LEVEL SECURITY") == 2
    assert "TTL_PTL08_REJECT_MUTATION_V2" in sql
    assert "BEFORE TRUNCATE" in sql
    assert "REVOKE ALL PRIVILEGES ON TABLE" in sql
    assert "GRANT SELECT, INSERT" in sql
    for forbidden in ("DROP TABLE", "TRUNCATE TABLE", "DELETE FROM", "UPDATE PUBLIC.TTL_PTL_REPORT_PUBLICATION"):
        assert forbidden not in sql


def test_report_publication_route_uses_parent_ptl_prefix_and_distinct_entitlement():
    route_path = Path(__file__).parents[1] / "app" / "api" / "routes" / "ptl_report_publication_v2.py"
    source = route_path.read_text(encoding="utf-8")
    assert '"/report-publication-reviews"' in source
    assert '"/workspaces/{workspace_id}/public-trust-layer/report-publication-reviews"' not in source
    assert 'entitlement_key=PTL_REPORTS_PUBLISH_KEY' in source
    assert "public_report_verification_enabled()" in source
    assert "PUBLICATION_AUTHORIZATION" in source


def test_ptl_governance_router_includes_report_review_router_without_changing_main_router_prefix():
    route_path = Path(__file__).parents[1] / "app" / "api" / "routes" / "ptl_governance_v2.py"
    source = route_path.read_text(encoding="utf-8")
    assert 'APIRouter(prefix="/workspaces/{workspace_id}/public-trust-layer"' in source
    assert "TTL_PRV2_SLICE3_REPORT_PUBLICATION_REVIEW_ROUTER" in source
    assert "router.include_router(ptl_report_publication_v2_router)" in source


def test_confidential_and_restricted_artifacts_require_redacted_summary_disclosure():
    from app.services.public_report_verification_v2.source_adapters import ReportSourceAssessment

    assessment = ReportSourceAssessment(
        source_domain="PUBLIC_TRUST_LAYER",
        source_type="INVESTIGATION_REPORT_PROJECTION",
        workspace_id=41,
        source_reference="PTL_IIS_HANDOFF:IIS-RPT-DIST-EXAMPLE",
        source_version="3",
        artifact_id=uuid4(),
        artifact_version=3,
        manifest_sha256="a" * 64,
        classification="RESTRICTED",
        title="Internal investigation report",
        public_report_id=f"RPT2-{uuid4().hex}",
        aiv2_verification_status="VERIFIED",
        publication_ready=False,
        blockers=("PTL_REPORT_LEVEL_PUBLICATION_AUTHORIZATION_NOT_AVAILABLE",),
        review_eligible=True,
    )
    assert assessment.review_eligible is True
    assert assessment.publication_ready is False
    with pytest.raises(approval.PTLReportReviewValidationError, match="REDACTED_SUMMARY"):
        approval.create_report_publication_review_v2(
            SimpleNamespace(info={"ttl_rls_context": {"workspace_id": "41", "user_id": "12"}}),
            assessment=assessment, workspace_id=41, actor_user_id=12,
            ptl_artifact_id=uuid4(), ptl_artifact_version=3,
            report_title="Public-safe summary", public_summary="Only approved high-level findings.",
            disclosure_mode="SUMMARY_ONLY",
        )


def test_report_review_rejects_internal_access_boilerplate_before_persisting():
    from app.services.public_report_verification_v2.source_adapters import ReportSourceAssessment

    assessment = ReportSourceAssessment(
        source_domain="PUBLIC_TRUST_LAYER",
        source_type="INVESTIGATION_REPORT_PROJECTION",
        workspace_id=41,
        source_reference="PTL_IIS_HANDOFF:IIS-RPT-DIST-EXAMPLE",
        source_version="3",
        artifact_id=uuid4(),
        artifact_version=3,
        manifest_sha256="a" * 64,
        classification="RESTRICTED",
        title="Investigation report projection",
        public_report_id=f"RPT2-{uuid4().hex}",
        aiv2_verification_status="VERIFIED",
        publication_ready=False,
        blockers=("PTL_REPORT_LEVEL_PUBLICATION_AUTHORIZATION_NOT_AVAILABLE",),
        review_eligible=True,
    )
    session = SimpleNamespace(
        info={"ttl_rls_context": {"workspace_id": "41", "user_id": "12"}}
    )
    with pytest.raises(
        approval.PTLReportReviewValidationError,
        match="internal workflow or document-access restriction language",
    ):
        approval.create_report_publication_review_v2(
            session,
            assessment=assessment,
            workspace_id=41,
            actor_user_id=12,
            ptl_artifact_id=uuid4(),
            ptl_artifact_version=3,
            report_title="Allocator due diligence",
            public_summary=(
                "Confidential source documents, underlying evidence and internal assessments "
                "are excluded from this publication. Access to those materials remains separately governed."
            ),
            disclosure_mode="REDACTED_SUMMARY",
        )


def test_event_chain_rejects_event_attached_to_another_review_or_workspace():
    review, events = _approved_chain()
    tampered_event = {**events[2], "workspace_id": events[2]["workspace_id"] + 1}
    assert approval._verify_event_chain(review, [events[0], events[1], tampered_event]) is False

    other_review = {**review, "review_id": uuid4()}
    assert approval._verify_event_chain(other_review, events) is False


def test_report_review_service_requires_verified_user_workspace_context_before_loading_approval():
    session = SimpleNamespace(info={"ttl_rls_context": {"workspace_id": "41", "user_id": ""}})
    with pytest.raises(PermissionError, match="verified matching human user/workspace RLS context"):
        approval.get_approved_report_authorization_decision_v2(
            session, workspace_id=41, review_id=uuid4(), actor_user_id=8,
        )


def test_source_binding_hardening_migration_binds_ptl_and_aiv2_identity_and_redaction():
    sql_path = Path(__file__).parents[1] / "sql" / "public_report_verification_v2_slice_3" / "03_harden_report_review_source_binding_v2.sql"
    sql = sql_path.read_text(encoding="utf-8").upper()
    assert "CK_TTL_PTL_REPORT_REVIEW_CLASSIFICATION_DISCLOSURE_V2" in sql
    assert "TRG_TTL_PTL_REPORT_REVIEW_SOURCE_GUARD_V2" in sql
    assert "NEW.PTL_ARTIFACT_ID IS DISTINCT FROM NEW.INTEGRITY_ARTIFACT_ID" in sql
    assert "TTL_PTL_REPORT_REVIEW_IIS_HANDOFF_BINDING_MISMATCH" in sql
    assert "TTL_PTL_REPORT_REVIEW_AIV2_PRODUCER_BINDING_MISMATCH" in sql
    assert "GENERATED_INTERNAL_PREVIEW" in sql
    assert "PUBLICATION_AUTHORIZED IS DISTINCT FROM FALSE" in sql
    assert "EXTERNAL_ACCESS_ENABLED IS DISTINCT FROM FALSE" in sql
    assert "DROP TABLE" not in sql and "TRUNCATE TABLE" not in sql and "DELETE FROM" not in sql


def test_publication_decision_hash_binds_the_approval_ledger_head():
    from app.services.public_report_verification_v2.publication_authorization import (
        PublicReportAuthorizationDecision,
        public_report_decision_sha256,
        public_report_projection_sha256,
    )

    base = PublicReportAuthorizationDecision(
        decision_ref=f"PTL-REPORT-REVIEW:{uuid4()}",
        report_id=f"RPT2-{uuid4().hex}",
        decision_status="APPROVED",
        source_domain="PUBLIC_TRUST_LAYER",
        source_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
        source_reference=f"PTL_ARTIFACT:{uuid4()}",
        source_version="1",
        artifact_id=uuid4(),
        artifact_version=1,
        manifest_sha256="a" * 64,
        source_classification="CONFIDENTIAL",
        report_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
        report_title="Approved allocator report",
        public_summary="A public-safe summary, approved through two independent report review stages.",
        disclosure_mode="REDACTED_SUMMARY",
        report_version=1,
        report_series_id=uuid4(),
        projection_sha256="0" * 64,
        decision_sha256="0" * 64,
        approval_ledger_sha256="b" * 64,
        authorized_by_user_id=11,
        approved_at=datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc),
    )
    base = base.model_copy(update={"projection_sha256": public_report_projection_sha256(base)})
    changed_ledger = base.model_copy(update={"approval_ledger_sha256": "c" * 64})
    assert public_report_decision_sha256(base) != public_report_decision_sha256(changed_ledger)


def test_slice5_review_snapshot_persists_and_hash_binds_pre_rendered_rpt2_identity():
    from pathlib import Path

    source = Path(__file__).parents[1] / "app" / "services" / "public_report_verification_v2" / "report_publication_approval.py"
    text = source.read_text(encoding="utf-8")
    assert "public_report_id" in text
    assert '"public_report_id": assessment.public_report_id' in text
    assert '"public_report_id": str(review["public_report_id"])' in text

    sql = Path(__file__).parents[1] / "sql" / "public_report_verification_v2_slice_5" / "01_install_ptl_report_rpt2_identity_v2.sql"
    sql_text = sql.read_text(encoding="utf-8")
    preflight = Path(__file__).parents[1] / "sql" / "public_report_verification_v2_slice_5" / "00_preflight_ptl_report_rpt2_identity_v2.sql"
    preflight_text = preflight.read_text(encoding="utf-8")
    assert "ADD COLUMN public_report_id" in sql_text
    assert "ck_ttl_ptl_report_review_public_report_id_v2" in sql_text
    assert "trg_ttl_ptl_report_review_source_guard_v2" in preflight_text
    assert "DROP TABLE" not in sql_text and "TRUNCATE TABLE" not in sql_text and "DELETE FROM" not in sql_text


def test_report_publication_review_listing_is_workspace_scoped_and_returns_actual_registry_state():
    from pathlib import Path

    service_path = Path(__file__).parents[1] / "app" / "services" / "public_report_verification_v2" / "report_publication_approval.py"
    service = service_path.read_text(encoding="utf-8")
    assert "def list_report_publication_reviews_v2(" in service
    assert "_SELECT_REVIEW_IDS" in service
    assert "_COUNT_REVIEWS" in service
    assert "_SELECT_REPORT_PUBLICATION_STATE" in service
    assert '"publication_status": publication_status' in service

    route_path = Path(__file__).parents[1] / "app" / "api" / "routes" / "ptl_report_publication_v2.py"
    route = route_path.read_text(encoding="utf-8")
    assert '@router.get("/report-publication-reviews")' in route
    assert 'require_route_policy("ptl.governance.publications.read")' in route
    assert "list_report_publication_reviews_v2(" in route


def test_ptl_artifact_publication_readiness_fails_closed_for_unsupported_types():
    from pathlib import Path

    service_path = Path(__file__).parents[1] / "app" / "services" / "public_trust_layer_v2" / "services" / "artifact_service.py"
    service = service_path.read_text(encoding="utf-8")
    assert "def _publication_readiness(" in service
    assert '"candidate_for_review": bool(candidate)' in service
    assert '"pdf_file_access_authorized": False' in service
    assert "A claim-specific report-publication source adapter is not yet implemented." in service
    assert "Evidence Bundles are private packages, not public report-summary records." in service



def test_ptl_report_publication_listing_and_private_report_verification_are_in_source_route_inventory():
    import json
    from pathlib import Path

    inventory_path = Path(__file__).parents[1] / "app" / "services" / "authorization_v2" / "route_policy_inventory.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    by_id = {row["route_id"]: row for row in inventory["routes"]}

    list_route = by_id[
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/report-publication-reviews|app.api.routes.ptl_report_publication_v2.list_ptl_report_publication_reviews"
    ]
    assert list_route["policy_id"] == "ptl.governance.publications.read"
    assert list_route["security_class"] == "workspace_user"
    assert list_route["coverage_status"] == "v2_route_policy_registry"
    assert "require_route_policy_ptl_governance_publications_read" in list_route["dependencies"]
    assert "_GOVERNANCE_PAGE" in list_route["dependencies"]
    assert list_route["query_aliases"] == ["page", "page_size"]

    private_route = by_id[
        "GET|/report/{report_id}/private|app.api.routes.report_registry.verify_private_report"
    ]
    assert private_route["policy_id"] is None
    assert private_route["security_class"] == "workspace_user"
    assert private_route["coverage_status"] == "existing_v2_dependency_review"
    assert "get_current_user" in private_route["dependencies"]
    assert "get_db" in private_route["dependencies"]
    assert private_route["required_domain"] == "public_trust_layer"



@pytest.mark.parametrize("publisher_id", [7, 8, 9])
def test_workspace_owner_publisher_must_be_distinct_from_submitter_and_both_approvers(publisher_id):
    review, events = _approved_chain(submitter=7, disclosure_reviewer=8, publication_reviewer=9)
    with pytest.raises(PermissionError, match="Workspace Owner publisher must be different"):
        approval._require_independent_workspace_owner_publisher(
            review, events, actor_user_id=publisher_id,
        )


def test_distinct_workspace_owner_publisher_is_accepted_by_actor_separation_guard():
    review, events = _approved_chain(submitter=7, disclosure_reviewer=8, publication_reviewer=9)
    approval._require_independent_workspace_owner_publisher(
        review, events, actor_user_id=10,
    )


def test_publisher_guard_rejects_an_approval_chain_with_duplicate_prior_actors():
    review, events = _approved_chain(submitter=7, disclosure_reviewer=8, publication_reviewer=8)
    with pytest.raises(approval.PTLReportReviewConflict, match="three distinct actors"):
        approval._require_independent_workspace_owner_publisher(
            review, events, actor_user_id=10,
        )


def test_final_publisher_must_have_the_canonical_active_workspace_owner_assignment():
    assignment = SimpleNamespace(
        id=810,
        workspace_id=41,
        membership_id=510,
        status="active",
        baseline_code="workspace_owner_v2",
    )
    approval._require_workspace_owner_assignment(
        assignment, workspace_id=41, membership_id=510, assignment_id=810,
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"baseline_code": None},
        {"baseline_code": "customer_pre_subscription_v2"},
        {"status": "suspended"},
        {"workspace_id": 42},
        {"membership_id": 511},
        {"id": 811},
    ],
)
def test_final_publisher_rejects_non_owner_or_mismatched_assignments(changes):
    assignment = SimpleNamespace(
        id=810,
        workspace_id=41,
        membership_id=510,
        status="active",
        baseline_code="workspace_owner_v2",
    )
    for key, value in changes.items():
        setattr(assignment, key, value)
    with pytest.raises(PermissionError, match="designated active Workspace Owner"):
        approval._require_workspace_owner_assignment(
            assignment, workspace_id=41, membership_id=510, assignment_id=810,
        )


def test_publication_route_requires_owner_assignment_in_addition_to_elevated_permission_and_entitlement():
    from pathlib import Path

    route_path = Path(__file__).parents[1] / "app" / "api" / "routes" / "ptl_report_publication_v2.py"
    source = route_path.read_text(encoding="utf-8")
    assert "WorkspaceMemberAccessAssignment" in source
    assert "access.effective_access.assignment_id" in source
    assert "_require_workspace_owner_assignment(" in source
    assert 'require_route_policy("ptl.governance.publications.publish")' in source
    assert "entitlement_key=PTL_REPORTS_PUBLISH_KEY" in source
