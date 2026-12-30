from __future__ import annotations

import pytest

from app.services.public_trust_layer_v2.services import artifact_service
from app.services.reporting_v2.contracts.report_blocks import SemanticCodeValue, TableBlock
from app.services.reporting_v2.components.tables.renderer import render_table
from app.services.reporting_v2.presentation import format_semantic_label


def test_claim_verification_url_uses_configured_frontend_base_and_encodes_exact_certificate(monkeypatch):
    monkeypatch.setattr(artifact_service.settings, "FRONTEND_BASE_URL", "https://ttl.example")
    url = artifact_service._canonical_claim_verification_url("TVS2/certificate 61")
    assert url == "https://ttl.example/verify/claim/TVS2%2Fcertificate%2061"


def test_claim_verification_url_rejects_missing_or_untrusted_base(monkeypatch):
    monkeypatch.setattr(artifact_service.settings, "FRONTEND_BASE_URL", "")
    with pytest.raises(artifact_service.PTLArtifactSourceUnavailable):
        artifact_service._canonical_claim_verification_url("TVS2-61")
    monkeypatch.setattr(artifact_service.settings, "FRONTEND_BASE_URL", "http://example.com")
    with pytest.raises(artifact_service.PTLArtifactSourceUnavailable):
        artifact_service._canonical_claim_verification_url("TVS2-61")
    with pytest.raises(artifact_service.PTLArtifactSourceUnavailable):
        artifact_service._canonical_claim_verification_url("  ")


def test_semantic_code_table_values_are_humanized_without_mutating_the_code():
    raw_code = "NOT_CLASSIFIED_BY_PTL"
    value = artifact_service._semantic_table_value(raw_code)
    assert isinstance(value, SemanticCodeValue)
    assert value.code == raw_code
    rendered = render_table(TableBlock(
        block_id="semantic-status-table",
        columns=("Field", "Value"),
        rows=(("Condition status", value),),
    ))
    assert "Not Classified by PTL" in rendered
    assert raw_code not in rendered
    assert value.code == raw_code


def test_tvs_report_labels_are_readable_and_canonical_strings_are_not_mutated():
    canonical = "TVS_V2"
    assert format_semantic_label(canonical) == "TVS 2.0"
    assert canonical == "TVS_V2"
    assert format_semantic_label("GENERATED_INTERNAL_PREVIEW") == "Generated Internal Preview"


def test_ptl_qr_is_bound_only_to_an_exact_resolved_single_claim_verification():
    from pathlib import Path

    source = Path(artifact_service.__file__).read_text(encoding="utf-8")
    claim_report = source.split("def _build_claim_report(", 1)[1].split("def _build_allocator_report(", 1)[0]
    create = source.split("def create_artifact(", 1)[1]
    assert 'verification.get("available") is True and verification.get("certificate_id")' in claim_report
    assert 'proof_eligible_type = artifact_type in {' in create
    assert '"ALLOCATOR_DUE_DILIGENCE_REPORT"' in create
    assert "_canonical_claim_verification_url(verification_ref)" in create
    assert 'verification_kind="TVS_CLAIM"' in create
    assert '"pdf_byte_integrity": "SEPARATE_ARTIFACT_SHA256"' in create
    assert "publication_authorized=False" in source
    assert "external_access_enabled=False" in source


def test_claim_report_source_ref_contains_tvs_certificate_only_when_exact_verification_is_available(monkeypatch):
    claim_context = {
        "public_claim": {
            "claim": {
                "name": "Institutional Trust Assessment",
                "claim_number": "CLM-061",
                "claim_type": "TRUST_INTELLIGENCE",
                "version": 1,
                "purpose": "Assess institutional readiness",
            },
            "claim_lifecycle": {"status": "LOCKED", "visibility": "PUBLIC"},
            "verification": {
                "available": False,
                "certificate_id": "TVS2-certificate-61",
                "state": "ESTABLISHMENT_READY",
                "band": "TRUSTED",
                "version": "TVS_V2",
                "authority": "TVS",
                "limitations": [],
            },
            "evidence_basis": {"condition_status": "NOT_CLASSIFIED_BY_PTL"},
        },
        "scope": {
            "period_start": None,
            "period_end": None,
            "asset_classes": [],
            "symbols": [],
            "strategies": [],
            "currencies": [],
            "jurisdictions": [],
            "aggregation_level": None,
            "resolution_status": None,
            "account_reference_count": 0,
            "entity_reference_count": 0,
        },
        "method": {},
        "canonical_snapshot_ref": "ucs-v2:61:1:registry",
        "claim_hash": "a" * 64,
        "claim_number": "CLM-061",
        "claim_id": 61,
        "version_number": 1,
        "claim_type": "TRUST_INTELLIGENCE",
        "claim_name": "Institutional Trust Assessment",
    }
    monkeypatch.setattr(artifact_service, "_clean_source_claim", lambda **kwargs: claim_context)
    monkeypatch.setattr(artifact_service, "_load_enrichment", lambda *_args, **_kwargs: None)

    _, unavailable_lineage, _, _ = artifact_service._build_claim_report(
        db=object(),
        ucs=object(),
        workspace_id=1,
        claim_ref=type("ClaimRef", (), {"claim_id": 61, "version_number": 1})(),
        artifact_type="INSTITUTIONAL_CLAIM_REPORT",
        artifact_id=__import__("uuid").uuid4(),
        artifact_version=1,
    )
    assert "verification_certificate_id" not in unavailable_lineage["internal_source_refs"]
    assert not any(source["source_domain"] == "TVS" for source in unavailable_lineage["sources"])

    available_context = {
        **claim_context,
        "public_claim": {
            **claim_context["public_claim"],
            "verification": {
                **claim_context["public_claim"]["verification"],
                "available": True,
            },
        },
    }
    monkeypatch.setattr(artifact_service, "_clean_source_claim", lambda **kwargs: available_context)
    _, available_lineage, _, _ = artifact_service._build_claim_report(
        db=object(),
        ucs=object(),
        workspace_id=1,
        claim_ref=type("ClaimRef", (), {"claim_id": 61, "version_number": 1})(),
        artifact_type="INSTITUTIONAL_CLAIM_REPORT",
        artifact_id=__import__("uuid").uuid4(),
        artifact_version=1,
    )
    assert available_lineage["internal_source_refs"]["verification_certificate_id"] == "TVS2-certificate-61"
    assert any(source["source_domain"] == "TVS" for source in available_lineage["sources"])



def test_evidence_limitation_is_a_native_table_note_for_coherent_pagination():
    context = {
        "public_claim": {
            "claim": {},
            "claim_lifecycle": {"status": "LOCKED", "visibility": "PUBLIC"},
            "verification": {},
            "evidence_basis": {
                "evidence_count": 1153,
                "evidence_type_count": 2,
                "source_count": 25,
                "coverage_ratio": None,
                "condition_status": "NOT_CLASSIFIED_BY_PTL",
            },
        },
        "scope": {},
        "method": {},
    }
    sections = artifact_service._claim_sections(context, include_evidence=True)
    evidence_section = next(section for section in sections if section.section_id == "evidence")
    table = next(block for block in evidence_section.blocks if isinstance(block, TableBlock))

    assert table.note == (
        "Evidence counts and coverage are source projections. "
        "PTL does not reclassify evidence condition or infer completeness from missing values."
    )
    assert not any(getattr(block, "block_id", "") == "evidence-limits" for block in evidence_section.blocks)
    assert len(table.rows) == 5



def test_allocator_report_qr_uses_exact_artifact_integrity_locator_not_public_report_registry():
    from pathlib import Path

    source = Path(artifact_service.__file__).read_text(encoding="utf-8")
    create = source.split("def create_artifact(", 1)[1]
    retry = source.split("def load_artifact_bytes(", 1)[1].split("def _build_claim_report(", 1)[0]

    assert '"ALLOCATOR_DUE_DILIGENCE_REPORT"' in create
    assert '"public_artifact_proof_reference_id": str(proof_verification_id)' in create
    assert "_canonical_artifact_verification_url(proof_verification_id)" in create
    assert 'verification_kind = "REPORT_ARTIFACT"' in create
    assert 'if artifact_type == "INVESTIGATION_REPORT_PROJECTION" and integrity_runtime is not None' in create
    assert "ensure_public_artifact_verification(" in retry
    assert "ALLOCATOR_DUE_DILIGENCE_REPORT" in retry
    assert "publication_authorized=False" in create
    assert "external_access_enabled=False" in create
