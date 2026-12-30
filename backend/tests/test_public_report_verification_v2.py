from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4, uuid1

import pytest
from pydantic import ValidationError

from app.services.public_report_verification_v2.contracts import (
    PublicReportArtifactProof,
    PublicReportPublication,
    PublicReportSummary,
    PublicReportVerificationContractError,
    PublicReportVerificationResponse,
    PublicReportSummaryDisclosureError,
    validate_public_report_id,
    validate_public_report_summary,
)
from app.services.public_report_verification_v2 import service


NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def report_id() -> str:
    return f"RPT2-{uuid4().hex}"


def test_report_id_requires_canonical_uuid4_token():
    value = report_id()
    assert validate_public_report_id(value) == value
    with pytest.raises(PublicReportVerificationContractError):
        validate_public_report_id("RPT2-not-a-uuid")
    with pytest.raises(PublicReportVerificationContractError):
        validate_public_report_id(f"RPT2-{uuid1().hex}")
    with pytest.raises(PublicReportVerificationContractError):
        validate_public_report_id(value.upper())


def test_public_contract_is_strict_and_summary_only():
    report = PublicReportSummary(
        report_id=report_id(),
        report_series_id=str(uuid4()),
        report_type="IIS_INVESTIGATION_REPORT",
        report_title="Independent investigation report",
        report_version=1,
        public_summary="A public-safe summary approved for publication.",
        disclosure_mode="SUMMARY_ONLY",
        generated_at=NOW,
        published_at=NOW,
    )
    publication = PublicReportPublication(
        status="PUBLISHED",
        disclosure_mode="SUMMARY_ONLY",
    )
    proof = PublicReportArtifactProof(
        verification_status="VERIFIED",
        signature_valid=True,
        signing_key_trusted_at_issuance=True,
        signature_algorithm="ED25519",
        manifest_sha256="a" * 64,
        content_sha256="b" * 64,
        byte_length=1200,
        media_type="application/pdf",
        artifact_status="NOT_REVOKED",
    )
    response = PublicReportVerificationResponse(
        report=report,
        publication=publication,
        artifact_integrity=proof,
    )
    assert "document_access" not in response.model_dump()["publication"]
    assert "notices" not in response.model_dump()
    assert "workspace_id" not in response.model_dump()
    assert "storage_key" not in response.model_dump()
    assert "artifact_id" not in response.model_dump()
    assert "artifact_role" not in response.model_dump()["artifact_integrity"]


def test_public_contract_rejects_access_control_fields_and_extra_fields():
    with pytest.raises(ValidationError):
        PublicReportPublication(
            status="PUBLISHED",
            disclosure_mode="SUMMARY_ONLY",
            document_access="AUTHORIZED",
        )
    with pytest.raises(ValidationError):
        PublicReportSummary(
            report_id=report_id(),
            report_series_id=str(uuid4()),
            report_type="EXECUTIVE_REPORT",
            report_title="Executive report",
            report_version=1,
            public_summary="Approved summary.",
            disclosure_mode="SUMMARY_ONLY",
            generated_at=NOW,
            published_at=NOW,
            workspace_id=7,
        )


def test_public_summary_rejects_internal_preview_and_document_access_boilerplate():
    clean = "The report assesses the manager's mandate history, risk oversight and verified operating record."
    assert validate_public_report_summary(clean) == clean

    forbidden = [
        "This document is an internal preview and is not published.",
        "Document access is not authorized.",
        "Confidential source documents and internal assessments are excluded from this publication.",
        "Access to those materials remains separately governed.",
        "Publication of this summary does not authorize access to the original report PDF.",
        "The original report document is not made available by this verification page.",
        "The source PDF remains private and requires a separate recipient-file-access grant.",
    ]
    for summary in forbidden:
        with pytest.raises(PublicReportSummaryDisclosureError):
            validate_public_report_summary(summary)


def test_register_public_report_rejects_internal_access_boilerplate_before_persistence():
    session = _workspace_session()
    with pytest.raises(PublicReportSummaryDisclosureError):
        service.register_public_report_v2(
            session,
            workspace_id=12,
            actor_user_id=5,
            integrity_artifact_id=UUID("b33b71cc-7c84-461a-9994-bf4a05fc6e59"),
            integrity_artifact_version=1,
            source_classification="INTERNAL",
            report_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
            report_title="Allocator due-diligence report",
            public_summary=(
                "Confidential source documents, underlying evidence and internal assessments "
                "are excluded from this publication. Access to those materials remains separately governed."
            ),
        )
    assert session.inserted == []


def test_public_verification_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", raising=False)
    monkeypatch.delenv("TTL_PUBLIC_REPORT_VERIFICATION_V2_MODE", raising=False)
    assert service.public_report_verification_enabled() is False


def test_public_verification_requires_exact_explicit_enable(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "ENFORCE")
    assert service.public_report_verification_enabled() is False
    monkeypatch.setenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "ENABLED")
    assert service.public_report_verification_enabled() is True





def test_legacy_public_report_mode_is_fallback_only(monkeypatch):
    monkeypatch.delenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", raising=False)
    monkeypatch.setenv("TTL_PUBLIC_REPORT_VERIFICATION_V2_MODE", "ENABLED")
    assert service.public_report_verification_enabled() is True

    monkeypatch.setenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "DISABLED")
    assert service.public_report_verification_enabled() is False

    monkeypatch.setenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "ENABLED")
    monkeypatch.setenv("TTL_PUBLIC_REPORT_VERIFICATION_V2_MODE", "DISABLED")
    assert service.public_report_verification_enabled() is True

def test_disabled_public_resolution_does_not_touch_session(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "DISABLED")

    class NoTouchSession:
        def execute(self, *args, **kwargs):
            raise AssertionError("disabled resolver must not open a database transaction")

    assert service.resolve_public_report_verification(NoTouchSession(), report_id=report_id()) is None


class _Mappings:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None


class _Result:
    def __init__(self, rows=None):
        self._rows = rows or []

    def mappings(self):
        return _Mappings(self._rows)


class _Session:
    def __init__(self, report_row, revoked=False, report_revoked=False):
        self.report_row = report_row
        self.revoked = revoked
        self.report_revoked = report_revoked
        self.calls = []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.calls.append((sql, params or {}))
        if "set_config('ttl.public_report_verification_id'" in sql:
            return _Result()
        if "FROM public.ttl_public_report_registry_v2 AS r" in sql:
            return _Result([self.report_row] if self.report_row else [])
        if "FROM public.ttl_artifact_integrity_events_v2 AS e" in sql:
            return _Result([{"revoked": self.revoked}])
        if "FROM public.ttl_public_report_registry_events_v2 AS e" in sql:
            return _Result([{"revoked": self.report_revoked}])
        raise AssertionError(f"unexpected SQL in fake session: {sql[:120]}")


def _report_row():
    return {
        "workspace_id": 12,
        "report_id": report_id(),
        "report_series_id": uuid4(),
        "report_type": "IIS_INVESTIGATION_REPORT",
        "report_title": "Independent investigation report",
        "report_version": 1,
        "public_summary": "Public-safe summary, separated from restricted case workpapers.",
        "disclosure_mode": "SUMMARY_ONLY",
        "integrity_artifact_id": uuid4(),
        "integrity_artifact_version": 1,
        "integrity_manifest_sha256": "a" * 64,
        "source_producer_domain": "INSTITUTIONAL_INVESTIGATION",
        "source_producer_kind": "IIS_PUBLIC_REPORT_PROJECTION",
        "source_producer_artifact_ref": "iis-public-projection-001",
        "source_producer_version": "IIS-PRV2/1.0.0",
        "source_artifact_role": "IIS_PUBLIC_REPORT_PROJECTION",
        "generated_at": NOW,
        "published_at": NOW,
    }


def test_public_resolver_returns_safe_projection_and_exact_aiv2_proof(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "ENABLED")
    row = _report_row()
    fake_session = _Session(row)
    captured = {}

    def fake_verify(session, **kwargs):
        captured.update(kwargs)
        return {
            "verification_status": "VERIFIED",
            "signature_valid": True,
            "signing_key_trusted_at_issuance": True,
            "signature_algorithm": "ED25519",
            "manifest_sha256": "a" * 64,
            "content_sha256": "b" * 64,
            "byte_length": 1200,
            "media_type": "application/pdf",
            "artifact_role": "IIS_PUBLIC_REPORT_PROJECTION",
            "artifact_id": str(row["integrity_artifact_id"]),
            "artifact_version": 1,
            "producer_domain": row["source_producer_domain"],
            "producer_kind": row["source_producer_kind"],
            "producer_artifact_ref": row["source_producer_artifact_ref"],
        }

    monkeypatch.setattr(service, "verify_registered_artifact", fake_verify)
    result = service.resolve_public_report_verification(fake_session, report_id=row["report_id"])

    assert result["report"]["report_id"] == row["report_id"]
    assert result["artifact_integrity"]["verification_status"] == "VERIFIED"
    assert "document_access" not in result["publication"]
    assert "notices" not in result
    assert captured["workspace_id"] == row["workspace_id"]
    assert captured["artifact_id"] == row["integrity_artifact_id"]
    assert captured["expected_manifest_sha256"] == row["integrity_manifest_sha256"]
    assert "workspace_id" not in result
    assert "integrity_artifact_id" not in str(result)
    assert "source_producer_artifact_ref" not in str(result)


def test_aiv2_revocation_overrides_valid_signature(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "ENABLED")
    row = _report_row()
    fake_session = _Session(row, revoked=True)
    monkeypatch.setattr(service, "verify_registered_artifact", lambda *args, **kwargs: {
        "verification_status": "VERIFIED",
        "signature_valid": True,
        "signing_key_trusted_at_issuance": True,
        "signature_algorithm": "ED25519",
        "manifest_sha256": "a" * 64,
        "content_sha256": "b" * 64,
        "byte_length": 1200,
        "media_type": "application/pdf",
        "artifact_role": "IIS_PUBLIC_REPORT_PROJECTION",
    })

    result = service.resolve_public_report_verification(fake_session, report_id=row["report_id"])
    assert result["artifact_integrity"]["verification_status"] == "NOT_VERIFIED"
    assert result["artifact_integrity"]["artifact_status"] == "REVOKED"


def test_report_revocation_during_proof_check_suppresses_public_result(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "ENABLED")
    row = _report_row()
    fake_session = _Session(row, report_revoked=True)
    monkeypatch.setattr(service, "verify_registered_artifact", lambda *args, **kwargs: {
        "verification_status": "VERIFIED",
        "signature_valid": True,
        "signing_key_trusted_at_issuance": True,
        "signature_algorithm": "ED25519",
        "manifest_sha256": "a" * 64,
        "content_sha256": "b" * 64,
        "byte_length": 1200,
        "media_type": "application/pdf",
        "artifact_role": "IIS_PUBLIC_REPORT_PROJECTION",
    })

    assert service.resolve_public_report_verification(fake_session, report_id=row["report_id"]) is None


def test_unresolved_aiv2_proof_is_not_misreported_as_invalid_signature(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "ENABLED")
    row = _report_row()
    fake_session = _Session(row)

    def unavailable(*args, **kwargs):
        raise service.ArtifactIntegrityVerificationError("exact AIV2 record not visible")

    monkeypatch.setattr(service, "verify_registered_artifact", unavailable)
    result = service.resolve_public_report_verification(fake_session, report_id=row["report_id"])
    proof = result["artifact_integrity"]
    assert proof["verification_status"] == "NOT_VERIFIED"
    assert proof["signature_valid"] is None
    assert proof["signing_key_trusted_at_issuance"] is None
    assert proof["artifact_status"] == "UNRESOLVED"


def test_v1_report_registry_is_not_referenced_by_v2_install_scripts():
    root = Path(__file__).resolve().parents[1]
    scripts = list((root / "sql" / "public_report_verification_v2").glob("*.sql"))
    assert len(scripts) == 3
    combined = "\n".join(path.read_text(encoding="utf-8") for path in scripts).lower()
    assert "ttl_public_report_registry_v2" in combined
    assert "public.ttl_report_registry" not in combined
    assert "public.ttl_report_registry_events" not in combined
    assert "public.ttl_report_registry_service" not in combined


def test_v2_report_router_exposes_only_the_public_read_endpoint():
    root = Path(__file__).resolve().parents[1]
    source = (root / "app" / "api" / "routes" / "public_report_verification_v2.py").read_text(encoding="utf-8")
    assert "@router.get(\n    \"/public/verify/report/{report_id}\"" in source
    assert "@router.post(" not in source
    assert "@router.put(" not in source
    assert "@router.delete(" not in source


def test_main_registers_a_separate_v2_report_router():
    root = Path(__file__).resolve().parents[1]
    source = (root / "app" / "main.py").read_text(encoding="utf-8")
    assert "public_report_verification_v2_router" in source
    assert "public_verification_v2_router" in source
    assert source.index("public_verification_v2_router") < source.index("public_report_verification_v2_router")


def _workspace_session():
    from app.core.rls_context import RLS_CONTEXT_INFO_KEY, _CONTEXT_KEYS

    class WorkspaceSession(_Session):
        def __init__(self):
            super().__init__(None)
            values = {key: "" for key in _CONTEXT_KEYS}
            values["user_id"] = "5"
            values["workspace_id"] = "12"
            self.info = {RLS_CONTEXT_INFO_KEY: values}
            self.inserted = []

        def execute(self, statement, params=None):
            sql = str(statement)
            values = params or {}
            self.calls.append((sql, values))
            if "SELECT classification" in sql:
                return _Result([{"classification": "INTERNAL"}])
            if "pg_advisory_xact_lock" in sql:
                return _Result()
            if "SELECT r.workspace_id, r.report_id" in sql:
                return _Result([{
                    "workspace_id": 12,
                    "report_id": values["report_id"],
                    "report_series_id": uuid4(),
                    "report_type": "IIS_INVESTIGATION_REPORT",
                    "report_title": "Public investigation summary",
                    "report_version": 1,
                    "public_summary": "A separately approved public-safe investigation summary.",
                    "disclosure_mode": "SUMMARY_ONLY",
                    "source_classification": "INTERNAL",
                    "integrity_artifact_id": UUID("b33b71cc-7c84-461a-9994-bf4a05fc6e59"),
                    "integrity_artifact_version": 1,
                    "integrity_manifest_sha256": "a" * 64,
                    "source_producer_domain": "INSTITUTIONAL_INVESTIGATION",
                    "source_producer_kind": "IIS_PUBLIC_REPORT_PROJECTION",
                    "source_producer_artifact_ref": "iis-public-projection-001",
                    "source_producer_version": "IIS-PRV2/1.0.0",
                    "source_artifact_role": "IIS_PUBLIC_REPORT_PROJECTION",
                    "registered": True,
                    "published": False,
                    "revoked": False,
                }])
            if "SELECT EXISTS" in sql and "ttl_artifact_integrity_events_v2" in sql:
                return _Result([{"revoked": False}])
            if "INSERT INTO public.ttl_public_report_registry_v2" in sql or "INSERT INTO public.ttl_public_report_registry_events_v2" in sql:
                self.inserted.append((sql, values))
                return _Result()
            raise AssertionError(f"unexpected writer SQL: {sql[:160]}")

    return WorkspaceSession()


def test_register_public_report_binds_exact_verified_aiv2_record(monkeypatch):
    session = _workspace_session()
    artifact_id = UUID("b33b71cc-7c84-461a-9994-bf4a05fc6e59")
    monkeypatch.setattr(service, "verify_registered_artifact", lambda *args, **kwargs: {
        "verification_status": "VERIFIED",
        "manifest_sha256": "a" * 64,
        "producer_domain": "INSTITUTIONAL_INVESTIGATION",
        "producer_kind": "IIS_PUBLIC_REPORT_PROJECTION",
        "producer_artifact_ref": "iis-public-projection-001",
        "producer_version": "IIS-PRV2/1.0.0",
        "artifact_role": "IIS_PUBLIC_REPORT_PROJECTION",
    })
    result = service.register_public_report_v2(
        session,
        workspace_id=12,
        actor_user_id=5,
        integrity_artifact_id=artifact_id,
        integrity_artifact_version=1,
        source_classification="INTERNAL",
        report_type="IIS_INVESTIGATION_REPORT",
        report_title="Public investigation summary",
        public_summary="A separately approved public-safe report summary.",
        reason="Register approved summary artifact",
    )
    assert result["report_id"].startswith("RPT2-")
    assert result["publication_status"] == "NOT_PUBLISHED"
    registry_insert = next(item for item in session.inserted if "ttl_public_report_registry_v2" in item[0])
    assert registry_insert[1]["integrity_artifact_id"] == artifact_id
    assert registry_insert[1]["integrity_manifest_sha256"] == "a" * 64
    event_insert = next(item for item in session.inserted if "ttl_public_report_registry_events_v2" in item[0])
    assert event_insert[1]["event_type"] == "REGISTERED"
    assert event_insert[1]["publication_authorization_ref"] is None
    assert len(event_insert[1]["event_sha256"]) == 64


def test_register_rejects_claim_ptl_artifacts_from_report_registry(monkeypatch):
    session = _workspace_session()
    monkeypatch.setattr(service, "verify_registered_artifact", lambda *args, **kwargs: {
        "verification_status": "VERIFIED",
        "manifest_sha256": "a" * 64,
        "producer_domain": "PUBLIC_TRUST_LAYER",
        "producer_kind": "INSTITUTIONAL_CLAIM_REPORT",
        "producer_artifact_ref": "claim-artifact-001",
        "producer_version": "PTL/2.0.0",
        "artifact_role": "PTL_INTERNAL_ARTIFACT",
    })
    with pytest.raises(ValueError, match="Claim-scoped PTL artifacts"):
        service.register_public_report_v2(
            session,
            workspace_id=12,
            actor_user_id=5,
            integrity_artifact_id=UUID("b33b71cc-7c84-461a-9994-bf4a05fc6e59"),
            integrity_artifact_version=1,
            source_classification="INTERNAL",
            report_type="TRADING_REPORT",
            report_title="Not a claim report",
            public_summary="This must not enter the non-claim report registry.",
        )
    assert not session.inserted


def test_register_rejects_iis_internal_review_pdf(monkeypatch):
    session = _workspace_session()
    monkeypatch.setattr(service, "verify_registered_artifact", lambda *args, **kwargs: {
        "verification_status": "VERIFIED",
        "manifest_sha256": "a" * 64,
        "producer_domain": "INSTITUTIONAL_INVESTIGATION",
        "producer_kind": "IIS_REPORT_PDF",
        "producer_artifact_ref": "iis-report-001",
        "producer_version": "IIS-08-03/1.0.0",
        "artifact_role": "IIS_INTERNAL_REVIEW_REPORT",
    })
    with pytest.raises(ValueError, match="internal review copy"):
        service.register_public_report_v2(
            session,
            workspace_id=12,
            actor_user_id=5,
            integrity_artifact_id=UUID("b33b71cc-7c84-461a-9994-bf4a05fc6e59"),
            integrity_artifact_version=1,
            source_classification="INTERNAL",
            report_type="IIS_INVESTIGATION_REPORT",
            report_title="Internal review report",
            public_summary="This internal report is not approved for public verification.",
        )
    assert not session.inserted


def test_publish_requires_publication_authorization_reference(monkeypatch):
    session = _workspace_session()
    with pytest.raises(ValueError, match="publication_authorization_ref"):
        service.publish_public_report_v2(
            session,
            workspace_id=12,
            actor_user_id=5,
            report_id=report_id(),
            publication_authorization_sha256=("a" * 64),
            publication_authorization_ref=" ",
            authorization_verifier=lambda *_: True,
            reason="Publish summary",
        )
    assert not session.inserted


def test_publish_records_domain_authorization_reference_after_aiv2_recheck(monkeypatch):
    session = _workspace_session()
    rid = report_id()
    monkeypatch.setattr(service, "verify_registered_artifact", lambda *args, **kwargs: {
        "verification_status": "VERIFIED",
    })
    result = service.publish_public_report_v2(
        session,
        workspace_id=12,
        actor_user_id=5,
        report_id=rid,
        publication_authorization_sha256=("a" * 64),
        publication_authorization_ref="IIS-DISTRIBUTION-APPROVAL:CASE-2207:V3",
        authorization_verifier=lambda _session, context, reference, actor: (
            context["report_type"] == "IIS_INVESTIGATION_REPORT"
            and context["report_version"] == 1
            and context["public_summary"] == "A separately approved public-safe investigation summary."
            and reference == "IIS-DISTRIBUTION-APPROVAL:CASE-2207:V3"
            and actor == 5
        ),
        reason="Approved public-safe investigation summary",
    )
    assert result["publication_status"] == "PUBLISHED"
    event_insert = next(item for item in session.inserted if "ttl_public_report_registry_events_v2" in item[0])
    assert event_insert[1]["event_type"] == "PUBLISHED"
    assert event_insert[1]["publication_authorization_ref"].startswith("IIS-DISTRIBUTION-APPROVAL:")


def test_publish_fails_closed_when_domain_authorization_is_not_verified(monkeypatch):
    session = _workspace_session()
    rid = report_id()
    monkeypatch.setattr(service, "verify_registered_artifact", lambda *args, **kwargs: {
        "verification_status": "VERIFIED",
    })
    with pytest.raises(PermissionError, match="did not authorize"):
        service.publish_public_report_v2(
            session,
            workspace_id=12,
            actor_user_id=5,
            report_id=rid,
            publication_authorization_sha256=("a" * 64),
            publication_authorization_ref="IIS-DISTRIBUTION-APPROVAL:CASE-2207:V3",
            authorization_verifier=lambda *_: False,
            reason="Unapproved projection must not publish",
        )
    assert not any("INSERT INTO public.ttl_public_report_registry_events_v2" in sql for sql, _ in session.inserted)


def test_workspace_actor_must_match_verified_rls_context():
    session = _workspace_session()
    with pytest.raises(PermissionError, match="matching user/workspace"):
        service.publish_public_report_v2(
            session,
            workspace_id=13,
            actor_user_id=5,
            report_id=report_id(),
            publication_authorization_sha256=("a" * 64),
            publication_authorization_ref="EXECUTIVE-PUBLICATION-APPROVAL:42",
            authorization_verifier=lambda *_: True,
            reason="Attempted cross-workspace publish",
        )


def test_public_event_select_privileges_are_column_limited():
    root = Path(__file__).resolve().parents[1]
    sql = (root / "sql" / "public_report_verification_v2" / "01_install_public_report_verification_v2.sql").read_text(encoding="utf-8")
    assert "GRANT SELECT (workspace_id, event_id, report_id, event_type, created_at)" in sql
    assert "publication_authorization_ref" in sql
    assert "CREATE POLICY ttl_prv2_events_public_select" in sql
    assert "AND event_type IN ('PUBLISHED', 'REVOKED')" in sql
    assert "AND ttl_artifact_integrity_events_v2.event_type = 'REVOKED'" in sql
    assert "pg_advisory_xact_lock" in sql
    assert "uq_ttl_public_report_registry_aiv2_identity_v2" in sql
    assert "FOR UPDATE OF r" not in sql
