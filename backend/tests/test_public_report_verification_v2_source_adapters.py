from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.services.public_report_verification_v2 import source_adapters as adapters
from app.services.public_report_verification_v2.publication_authorization import (
    PublicReportAuthorizationDecision,
    PublicReportAuthorizationError,
    public_report_decision_sha256,
    public_report_projection_sha256,
    validate_decision_binding,
    publish_authorized_public_report_v2,
)
from app.services.public_report_verification_v2.source_adapters import ReportSourceAssessment
from app.services.public_report_verification_v2.verification_urls import (
    PublicReportVerificationURLError,
    build_public_report_verification_url,
    public_report_verification_path,
)


class _Mappings:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return _Mappings(self._rows)


class _Session:
    def __init__(self, row=None):
        self.row = row
        self.calls = []

    def execute(self, statement, params=None):
        self.calls.append((str(statement), params or {}))
        return _Result([self.row] if self.row else [])


def _ptl_row(artifact_type="ALLOCATOR_DUE_DILIGENCE_REPORT"):
    artifact_id = uuid4()
    public_report_id = f"RPT2-{uuid4().hex}"
    return {
        "artifact_id": artifact_id,
        "artifact_version": 2,
        "artifact_type": artifact_type,
        "title": "Allocator due diligence report",
        "classification": "CONFIDENTIAL",
        "intended_audience": "ALLOCATOR",
        "purpose_code": "ALLOCATOR_DUE_DILIGENCE",
        "artifact_status": "GENERATED_INTERNAL_PREVIEW",
        "artifact_metadata_json": {
            "publication_authorized": False,
            "public_report_verification_v2": {
                "report_id": public_report_id,
                "verification_path": f"/verify/report/{public_report_id}",
                "status": "PENDING_PUBLICATION",
                "qr_role": "PUBLIC_REPORT_VERIFICATION_LOCATOR_V2",
            },
        },
        "source_lineage_json": {"sources": []},
        "publication_authorized": False,
        "external_access_enabled": False,
        "integrity_artifact_id": artifact_id,
        "integrity_artifact_version": 2,
        "integrity_manifest_sha256": "a" * 64,
        "created_at": datetime(2026, 12, 7, tzinfo=timezone.utc),
    }


def _assessment(*, ready=False, blockers=None):
    return ReportSourceAssessment(
        source_domain="PUBLIC_TRUST_LAYER",
        source_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
        workspace_id=17,
        source_reference="PTL_ARTIFACT:6e7c",
        source_version="2",
        artifact_id=uuid4(),
        artifact_version=2,
        manifest_sha256="a" * 64,
        classification="CONFIDENTIAL",
        title="Allocator due diligence report",
        public_report_id=f"RPT2-{uuid4().hex}",
        aiv2_verification_status="VERIFIED",
        publication_ready=ready,
        blockers=tuple(blockers if blockers is not None else (() if ready else ("PTL_APPROVAL_REQUIRED",))),
    )


def _decision_for(assessment):
    decision = PublicReportAuthorizationDecision(
        decision_ref="PTL-RPT-PUB-DECISION-0001",
        report_id=assessment.public_report_id,
        decision_status="APPROVED",
        source_domain=assessment.source_domain,
        source_type=assessment.source_type,
        source_reference=assessment.source_reference,
        source_version=assessment.source_version,
        artifact_id=assessment.artifact_id,
        artifact_version=assessment.artifact_version,
        manifest_sha256=assessment.manifest_sha256,
        source_classification=assessment.classification,
        report_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
        report_title="Approved allocator due diligence summary",
        public_summary="A public-safe summary approved through the PTL report publication process.",
        disclosure_mode="SUMMARY_ONLY",
        report_version=1,
        report_series_id=uuid4(),
        projection_sha256="0" * 64,
        decision_sha256="1" * 64,
        approval_ledger_sha256="b" * 64,
        authorized_by_user_id=93,
        approved_at=datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc),
    )
    decision = decision.model_copy(update={"projection_sha256": public_report_projection_sha256(decision)})
    return decision.model_copy(update={"decision_sha256": public_report_decision_sha256(decision)})


def _install_adapter_mocks(monkeypatch, *, source_row):
    source_session = _Session(source_row)
    integrity_session = _Session()
    monkeypatch.setattr(adapters, "context_values", lambda session: {"workspace_id": "17", "user_id": "93", "api_client_id": ""})
    monkeypatch.setattr(adapters, "attach_verified_workspace_rls_context", lambda *args, **kwargs: {"workspace_id": "17"})

    def verify(*args, **kwargs):
        return {
            "verification_status": "VERIFIED",
            "artifact_id": str(source_row["integrity_artifact_id"]),
            "artifact_version": int(source_row["integrity_artifact_version"]),
            "manifest_sha256": source_row["integrity_manifest_sha256"],
            "producer_domain": "PUBLIC_TRUST_LAYER",
            "producer_kind": source_row["artifact_type"],
            "artifact_role": "PTL_INTERNAL_ARTIFACT",
        }

    monkeypatch.setattr(adapters, "verify_registered_artifact", verify)
    return source_session, integrity_session



def test_ptl_nonclaim_adapter_blocks_current_internal_preview(monkeypatch):
    row = _ptl_row()
    source_session, integrity_session = _install_adapter_mocks(monkeypatch, source_row=row)

    assessment = adapters.PTLNonClaimReportAdapter().inspect(
        source_session,
        integrity_session,
        workspace_id=17,
        artifact_id=row["artifact_id"],
        artifact_version=2,
    )

    assert assessment.aiv2_verification_status == "VERIFIED"
    assert assessment.publication_ready is False
    assert "PTL_ARTIFACT_REMAINS_INTERNAL_PREVIEW" in assessment.blockers
    assert "PTL_REPORT_LEVEL_PUBLICATION_AUTHORIZATION_NOT_AVAILABLE" in assessment.blockers
    assert "storage_key" not in assessment.internal_summary()


def test_ptl_claim_artifact_is_rejected_from_nonclaim_registry(monkeypatch):
    row = _ptl_row("INSTITUTIONAL_CLAIM_REPORT")
    source_session, integrity_session = _install_adapter_mocks(monkeypatch, source_row=row)

    with pytest.raises(adapters.PublicReportSourceIntegrityError, match="claim-scoped"):
        adapters.PTLNonClaimReportAdapter().inspect(
            source_session, integrity_session,
            workspace_id=17, artifact_id=row["artifact_id"], artifact_version=2,
        )


def test_ptl_evidence_bundle_is_not_misclassified_as_a_report(monkeypatch):
    row = _ptl_row("EVIDENCE_BUNDLE")
    source_session, integrity_session = _install_adapter_mocks(monkeypatch, source_row=row)

    with pytest.raises(adapters.PublicReportSourceIntegrityError, match="artifact packages"):
        adapters.PTLNonClaimReportAdapter().inspect(
            source_session, integrity_session,
            workspace_id=17, artifact_id=row["artifact_id"], artifact_version=2,
        )


def test_ptl_adapter_requires_human_workspace_context(monkeypatch):
    row = _ptl_row()
    source_session, integrity_session = _install_adapter_mocks(monkeypatch, source_row=row)
    monkeypatch.setattr(adapters, "context_values", lambda session: {"workspace_id": "17", "user_id": "", "api_client_id": ""})

    with pytest.raises(PermissionError, match="human user/workspace"):
        adapters.PTLNonClaimReportAdapter().inspect(
            source_session, integrity_session,
            workspace_id=17, artifact_id=row["artifact_id"], artifact_version=2,
        )


def test_iis_handoff_adapter_keeps_accepted_handoff_unpublished(monkeypatch):
    row = _ptl_row("INVESTIGATION_REPORT_PROJECTION")
    row["classification"] = "RESTRICTED"
    row["purpose_code"] = "PUBLICATION_REVIEW"
    row["title"] = "Investigation report projection"
    source_session, integrity_session = _install_adapter_mocks(monkeypatch, source_row=row)
    handoff_id = "IIS-RPT-DIST-12345678"
    monkeypatch.setattr(adapters, "get_ptl_iis_disclosure_handoff", lambda *args, **kwargs: {
        "handoff_id": handoff_id,
        "review_state": "PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW",
        "publication_state": "NOT_PUBLISHED",
        "publication_authorized": False,
        "public_url_created": False,
        "review_authority_required": "PUBLIC_TRUST_LAYER:PUBLISH",
        "publication_performed": False,
        "report": {"version_number": 4},
        "projection": {"sections": []},
        "integrity": {"distribution_event_chain": "VERIFIED"},
    })

    assessment = adapters.IISReportHandoffAdapter().inspect(
        source_session,
        integrity_session,
        workspace_id=17,
        handoff_id=handoff_id,
        ptl_artifact_id=row["artifact_id"],
        artifact_version=2,
    )

    assert assessment.source_type == "INVESTIGATION_REPORT_PROJECTION"
    assert assessment.source_version == "4"
    assert assessment.publication_ready is False
    assert "IIS_HANDOFF_IS_NOT_A_PUBLICATION_DECISION" in assessment.blockers
    assert "PTL_INDEPENDENT_REPORT_PUBLICATION_REVIEW_REQUIRED" in assessment.blockers


def test_iis_handoff_adapter_rejects_unexpected_publication_state(monkeypatch):
    row = _ptl_row("INVESTIGATION_REPORT_PROJECTION")
    row["classification"] = "RESTRICTED"
    row["purpose_code"] = "PUBLICATION_REVIEW"
    source_session, integrity_session = _install_adapter_mocks(monkeypatch, source_row=row)
    monkeypatch.setattr(adapters, "get_ptl_iis_disclosure_handoff", lambda *args, **kwargs: {
        "review_state": "APPROVED",
        "publication_state": "PUBLISHED",
        "publication_authorized": True,
        "public_url_created": False,
        "review_authority_required": "PUBLIC_TRUST_LAYER:PUBLISH",
        "publication_performed": True,
        "report": {"version_number": 4},
        "projection": {},
        "integrity": {},
    })

    with pytest.raises(adapters.PublicReportSourceIntegrityError, match="accepted, unpublished"):
        adapters.IISReportHandoffAdapter().inspect(
            source_session, integrity_session,
            workspace_id=17, handoff_id="IIS-RPT-DIST-12345678",
            ptl_artifact_id=row["artifact_id"], artifact_version=2,
        )


def test_authorization_decision_binds_exact_source_and_approved_projection_hashes():
    assessment = _assessment(ready=True)
    decision = _decision_for(assessment)

    validate_decision_binding(assessment, decision)

    mismatched_classification = decision.model_copy(update={"source_classification": "RESTRICTED"})
    with pytest.raises(PublicReportAuthorizationError, match="exact inspected source"):
        validate_decision_binding(assessment, mismatched_classification)

    mismatched = decision.model_copy(update={"artifact_version": 3})
    with pytest.raises(PublicReportAuthorizationError, match="exact inspected source"):
        validate_decision_binding(assessment, mismatched)

    tampered = decision.model_copy(update={"public_summary": "Changed after approval"})
    with pytest.raises(PublicReportAuthorizationError, match="projection hash"):
        validate_decision_binding(assessment, tampered)


def test_authorization_decision_rejects_non_approved_status():
    assessment = _assessment(ready=True)
    decision = _decision_for(assessment)
    payload = decision.model_dump()
    payload["decision_status"] = "PENDING"
    with pytest.raises(ValidationError):
        PublicReportAuthorizationDecision.model_validate(payload)


def test_publication_pipeline_fails_closed_when_source_adapter_reports_blockers(monkeypatch):
    assessment = _assessment(ready=False, blockers=("PTL_REPORT_APPROVAL_REQUIRED",))
    decision = _decision_for(assessment)
    called = {"verifier": False}

    def verifier(*args, **kwargs):
        called["verifier"] = True
        return True

    with pytest.raises(PublicReportAuthorizationError, match="has not established publication readiness"):
        publish_authorized_public_report_v2(
            _Session(),
            assessment=assessment,
            decision=decision,
            workspace_id=17,
            actor_user_id=93,
            decision_verifier=verifier,
            public_origin="https://ttl.example",
            reason="Reviewed publication authorization",
        )
    assert called["verifier"] is False


def test_publication_pipeline_requires_callable_domain_verifier():
    assessment = _assessment(ready=True)
    decision = _decision_for(assessment)
    with pytest.raises(ValueError, match="mandatory"):
        publish_authorized_public_report_v2(
            _Session(), assessment=assessment, decision=decision,
            workspace_id=17, actor_user_id=93, decision_verifier=None,
            public_origin="https://ttl.example", reason="Approved",
        )


def test_canonical_public_report_url_uses_only_v2_route():
    report_id = f"RPT2-{uuid4().hex}"
    assert public_report_verification_path(report_id) == f"/verify/report/{report_id}"
    assert build_public_report_verification_url("https://www.tradingtruthlayer.com", report_id) == (
        f"https://www.tradingtruthlayer.com/verify/report/{report_id}"
    )
    assert build_public_report_verification_url("http://localhost:3001/", report_id) == (
        f"http://localhost:3001/verify/report/{report_id}"
    )


@pytest.mark.parametrize("origin", [
    "http://ttl.example",
    "https://ttl.example/report",
    "https://user:pass@ttl.example",
    "https://ttl.example?x=1",
    "https://ttl.example#fragment",
])
def test_canonical_public_report_url_rejects_non_origin_or_insecure_production_origin(origin):
    with pytest.raises(PublicReportVerificationURLError):
        build_public_report_verification_url(origin, f"RPT2-{uuid4().hex}")


def test_canonical_public_report_url_rejects_claim_or_legacy_identities():
    with pytest.raises(Exception):
        public_report_verification_path("TVS2/certificate-123")
    with pytest.raises(Exception):
        public_report_verification_path("EXE-20260721-347D402A")


def test_publication_decision_digest_covers_source_classification():
    assessment = _assessment(ready=True)
    decision = _decision_for(assessment)
    changed = decision.model_copy(update={"source_classification": "RESTRICTED"})
    assert public_report_projection_sha256(decision) != public_report_projection_sha256(changed)
    assert public_report_decision_sha256(decision) != public_report_decision_sha256(changed)


def test_ptl_adapter_rejects_artifact_without_pre_rendered_rpt2_identity(monkeypatch):
    row = _ptl_row()
    row["artifact_metadata_json"] = {"publication_authorized": False}
    source_session, integrity_session = _install_adapter_mocks(monkeypatch, source_row=row)
    with pytest.raises(adapters.PublicReportSourceIntegrityError, match="not rendered with a V2 non-claim report verification identity"):
        adapters.PTLNonClaimReportAdapter().inspect(
            source_session, integrity_session,
            workspace_id=17, artifact_id=row["artifact_id"], artifact_version=2,
        )


def test_ptl_adapter_rejects_rpt2_identity_path_mismatch(monkeypatch):
    row = _ptl_row()
    row["artifact_metadata_json"]["public_report_verification_v2"]["verification_path"] = "/verify/claim/not-this-report"
    source_session, integrity_session = _install_adapter_mocks(monkeypatch, source_row=row)
    with pytest.raises(adapters.PublicReportSourceIntegrityError, match="path does not match"):
        adapters.PTLNonClaimReportAdapter().inspect(
            source_session, integrity_session,
            workspace_id=17, artifact_id=row["artifact_id"], artifact_version=2,
        )


def test_authorization_decision_cannot_substitute_another_rpt2_qr_identity():
    assessment = _assessment(ready=True)
    decision = _decision_for(assessment)
    changed = decision.model_copy(update={"report_id": f"RPT2-{uuid4().hex}"})
    changed = changed.model_copy(update={"projection_sha256": public_report_projection_sha256(changed)})
    changed = changed.model_copy(update={"decision_sha256": public_report_decision_sha256(changed)})
    with pytest.raises(PublicReportAuthorizationError, match="RPT2 identity"):
        validate_decision_binding(assessment, changed)


def test_public_report_identity_is_included_in_authorization_decision_hash():
    assessment = _assessment(ready=True)
    decision = _decision_for(assessment)
    changed = decision.model_copy(update={"report_id": f"RPT2-{uuid4().hex}"})
    assert public_report_decision_sha256(decision) != public_report_decision_sha256(changed)
