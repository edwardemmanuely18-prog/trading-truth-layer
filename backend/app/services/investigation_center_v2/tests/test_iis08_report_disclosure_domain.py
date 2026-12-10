from app.services.investigation_center_v2.contracts.report_disclosure import ReportDisclosureRequest
from app.services.investigation_center_v2.domain.report_disclosure import build_disclosure_projection, ReportDisclosureValidationError
import pytest

def _doc():
    return {
        "schema_version":"1.0",
        "metadata":{"report_id":"R-1","report_type":"INVESTIGATION_REPORT","title":"Internal report","version":"1","subject":"Fund A","purpose":"Review"},
        "source_lineage":{"captured_at":"2026-11-12T00:00:00Z","sources":[{"source_ref":"SRC-1","provider_name":"Restricted Custodian","coverage":"2026-Q3"}],"methods":[{"method_name":"Reconciliation","method_version":"2.1"}],"limitations":["Coverage is partial"]},
        "sections":[
            {"section_id":"executive_summary","title":"Executive summary","body":"Key conclusion; contact analyst@example.com; Restricted Custodian account 12345678","finding_id":"F-1","account_number":"12345678","email":"analyst@example.com"},
            {"section_id":"evidence_assessment","title":"Evidence assessment","coverage":"Partial","source_ref":"SRC-2","provider_name":"Restricted Provider"},
            {"section_id":"detailed_workpapers","title":"Detailed workpapers","workpaper":"Sensitive working note","hypothesis":"Unapproved possibility"},
            {"section_id":"internal_notes","title":"Internal notes","body":"not for summary"},
            {"section_id":"raw_payload","title":"Raw payload","raw_payload":{"x":1}},
            {"section_id":"source_register","title":"Source register","description":"Detailed source metadata and dependency history","source_ref":"SRC-3"},
            {"section_id":"audit_history","title":"Audit history","description":"Detailed review history","reviewer_private_comment":"Internal reviewer note"},
        ]
    }

def _build(layer, recipient, **kw):
    payload={"disclosure_layer":layer,"recipient_class":recipient,"rationale":"Prepare a controlled projection for the requested audience.","idempotency_key":"disclosure-domain-0001",**kw}
    return build_disclosure_projection(document=_doc(), request=ReportDisclosureRequest.model_validate(payload), disclosure_id="IIS-RPT-DISC-test", report_id="R-1", version_number=1, document_id="DOC-1", document_sha256="a"*64, contract_hash="b"*64, source_snapshot_sha256="c"*64, generated_at="2026-11-12T00:00:00Z")

def test_allocator_projection_is_sanitized_and_never_publication_authorized():
    projection, manifest, policy = _build("EXECUTIVE_SUMMARY","ALLOCATOR")
    serialized=str(projection).lower()
    assert projection["publication_authorized"] is False
    assert projection["projection_status"] == "PROJECTION_CREATED_NOT_PUBLISHED"
    assert "account_number" not in serialized and "12345678" not in serialized
    assert "provider_name" not in serialized and "restricted provider" not in serialized
    assert "source_snapshot_sha256" not in serialized and "document_sha256" not in serialized
    assert "hypothesis" not in serialized and "workpaper" not in serialized
    assert manifest["redaction_count"] > 0
    assert policy["external_distribution_supported"] is False

def test_executive_and_investigative_layers_are_distinct():
    executive, _, _ = _build("EXECUTIVE_SUMMARY","MANAGEMENT")
    investigative, _, _ = _build("INVESTIGATIVE_ASSESSMENT","MANAGEMENT")
    assert [x["section_id"] for x in executive["sections"]] == ["executive_summary"]
    assert [x["section_id"] for x in investigative["sections"]] == ["evidence_assessment"]

def test_detailed_workpaper_projection_is_internal_and_preserves_specialist_context():
    projection, _, _ = _build("DETAILED_WORKPAPERS","INTERNAL_REVIEWER")
    ids={x["section_id"] for x in projection["sections"]}
    assert "detailed_workpapers" in ids and "internal_notes" in ids
    assert projection["publication_authorized"] is False

def test_management_projection_redacts_personal_and_restricted_source_fields():
    projection, manifest, _ = _build("INVESTIGATIVE_ASSESSMENT","MANAGEMENT")
    serialized=str(projection).lower()
    assert "analyst@example.com" not in serialized
    assert "provider_name" not in serialized and "source_ref" not in serialized
    assert manifest["redaction_count"] > 0

def test_extra_redaction_is_applied_only_to_projected_copy_and_recorded():
    projection, manifest, _ = _build("EXECUTIVE_SUMMARY","MANAGEMENT", additional_redactions=[{"pointer":"/sections/0/body","reason_code":"OTHER","rationale":"Remove the field from the projection for this audience."}])
    assert projection["sections"][0]["body"] == "[REDACTED:ADDITIONAL_RESTRICTION]"
    assert any(x["action"] == "REDACTED_BY_REQUEST" for x in manifest["entries"])

def test_requested_section_outside_server_allowlist_is_rejected():
    with pytest.raises(ReportDisclosureValidationError):
        _build("EXECUTIVE_SUMMARY","MANAGEMENT",section_ids=("detailed_workpapers",))

def test_manual_redaction_cannot_mutate_publication_or_identity_envelope():
    with pytest.raises(ReportDisclosureValidationError):
        _build("EXECUTIVE_SUMMARY","MANAGEMENT",additional_redactions=[{"pointer":"/publication_authorized","reason_code":"OTHER","rationale":"Attempted system envelope mutation must fail closed."}])


def test_non_detailed_layers_drop_internal_block_types_and_log_text_redactions():
    doc = _doc()
    doc["sections"].append({"section_id":"executive_additional","title":"Executive finding","block_type":"HYPOTHESIS","body":"Unapproved hypothesis must not leak"})
    req = ReportDisclosureRequest.model_validate({
        "disclosure_layer":"EXECUTIVE_SUMMARY", "recipient_class":"MANAGEMENT",
        "rationale":"Prepare a controlled management summary projection.",
        "idempotency_key":"disclosure-domain-0002"
    })
    projection, manifest, _ = build_disclosure_projection(
        document=doc, request=req, disclosure_id="IIS-RPT-DISC-test-2", report_id="R-1",
        version_number=1, document_id="DOC-1", document_sha256="a"*64,
        contract_hash="b"*64, source_snapshot_sha256="c"*64, generated_at="2026-11-12T00:00:00Z"
    )
    rendered = str(projection).lower()
    assert "unapproved hypothesis must not leak" not in rendered
    assert "analyst@example.com" not in rendered
    assert "restricted custodian" not in rendered
    assert "12345678" not in rendered
    assert any(x["action"] == "OMITTED_BLOCK" for x in manifest["entries"])
    assert any(x["action"] == "REDACTED_IN_TEXT" for x in manifest["entries"])

def test_detailed_internal_layer_can_include_source_and_review_history_but_not_raw_payload():
    projection, _, _ = _build("DETAILED_WORKPAPERS", "INTERNAL_REVIEWER")
    ids = {x["section_id"] for x in projection["sections"]}
    assert "source_register" in ids
    assert "audit_history" in ids
    assert "raw_payload" not in ids


def test_management_projection_does_not_expose_document_or_snapshot_identity_envelope():
    projection, _, _ = _build("INVESTIGATIVE_ASSESSMENT", "MANAGEMENT")
    assert projection["source_report"] == {"version_number": 1}
    assert "document_sha256" not in str(projection)
    assert "source_snapshot_sha256" not in str(projection)
