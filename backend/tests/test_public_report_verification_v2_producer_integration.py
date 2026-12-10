from __future__ import annotations

from uuid import uuid4

import pytest

from app.services.public_report_verification_v2 import producer_integration
from app.services.public_report_verification_v2.verification_urls import configured_public_report_verification_origin
from app.services.reporting_v2.verification.presentation import get_verification_presentation


def test_pending_identity_builds_canonical_rpt2_url_before_publication(monkeypatch):
    report_id = f"RPT2-{uuid4().hex}"
    monkeypatch.setattr(producer_integration, "new_public_report_id", lambda: report_id)

    identity = producer_integration.create_pending_public_report_verification_identity(
        "https://reports.example", 
    )

    assert identity.report_id == report_id
    assert identity.verification_path == f"/verify/report/{report_id}"
    assert identity.verification_url == f"https://reports.example/verify/report/{report_id}"
    assert identity.verification_kind == "PUBLIC_REPORT_V2"
    assert identity.status == "PENDING_PUBLICATION"
    assert identity.metadata() == {
        "report_id": report_id,
        "verification_path": f"/verify/report/{report_id}",
        "status": "PENDING_PUBLICATION",
        "qr_role": "PUBLIC_REPORT_VERIFICATION_LOCATOR_V2",
    }


def test_pending_identity_rejects_untrusted_origin():
    with pytest.raises(ValueError):
        producer_integration.create_pending_public_report_verification_identity(
            "http://public.example",
        )


def test_v2_report_qr_presentation_is_distinct_from_claim_and_artifact_qr():
    presentation = get_verification_presentation("PUBLIC_REPORT_V2")
    assert presentation.page_id == "public-report-verification-v2"
    assert "publication approval" in presentation.description.lower()
    assert "never grants document access" in presentation.description.lower()

    claim = get_verification_presentation("TVS_CLAIM")
    artifact = get_verification_presentation("REPORT_ARTIFACT")
    assert claim.page_id != presentation.page_id
    assert artifact.page_id != presentation.page_id


def test_ptl_nonclaim_producer_embeds_pending_rpt2_locator_before_aiv2_registration():
    from pathlib import Path

    path = Path(__file__).parents[1] / "app" / "services" / "public_trust_layer_v2" / "services" / "artifact_service.py"
    source = path.read_text(encoding="utf-8")

    assert 'artifact_type in {"ALLOCATOR_DUE_DILIGENCE_REPORT", "INVESTIGATION_REPORT_PROJECTION"}' in source
    assert 'metadata["public_report_verification_v2"] = pending_identity.metadata()' in source
    assert 'verification_kind = "PUBLIC_REPORT_V2"' in source
    assert source.index('metadata["public_report_verification_v2"] = pending_identity.metadata()') < source.index('renderer.render_with_verification(')
    locator_index = source.index('metadata["public_report_verification_v2"] = pending_identity.metadata()')
    aiv2_registration_index = source.index('register_and_store_ptl_artifact(', locator_index)
    assert locator_index < aiv2_registration_index
    assert "VERIFICATION_CERTIFICATE" in source and "INSTITUTIONAL_CLAIM_REPORT" in source


def test_v1_report_qr_and_registry_sources_are_outside_the_v2_patch():
    from pathlib import Path

    root = Path(__file__).parents[1]
    assert (root / "app" / "api" / "routes" / "report_registry.py").is_file()
    assert (root / "app" / "services" / "pdf" / "executive_pdf_service.py").is_file()
    assert (root / "app" / "services" / "pdf" / "allocator_pdf_service.py").is_file()
    assert (root / "app" / "services" / "pdf" / "investigation_pdf_service.py").is_file()
    assert (root / "app" / "services" / "claim_operations_v2" / "public_verification.py").is_file()


def test_public_report_origin_resolver_prefers_explicit_v2_setting(monkeypatch):
    monkeypatch.setenv("TTL_PUBLIC_REPORT_VERIFICATION_ORIGIN", "https://reports-v2.example")
    assert configured_public_report_verification_origin() == "https://reports-v2.example"


def test_public_report_origin_resolver_falls_back_to_established_frontend_origin(monkeypatch):
    monkeypatch.delenv("TTL_PUBLIC_REPORT_VERIFICATION_ORIGIN", raising=False)
    from app.services.public_report_verification_v2 import verification_urls

    from app.core.config import settings
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", "https://ttl.example", raising=False)
    assert configured_public_report_verification_origin() == "https://ttl.example"
