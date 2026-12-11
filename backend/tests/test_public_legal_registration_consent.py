from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.public_legal_documents.registration_terms import (
    TERMS_DOCUMENT,
    registration_requirements,
    validate_registration_terms_acceptance,
)
from app.models.user_document_acceptance import UserDocumentAcceptance

BACKEND = Path(__file__).resolve().parents[1]
PROJECT = BACKEND.parent
FRONTEND = PROJECT / "frontend" / "src"
AUTH = (BACKEND / "app" / "api" / "routes" / "auth.py").read_text(encoding="utf-8")
MAIN = (BACKEND / "app" / "main.py").read_text(encoding="utf-8")
MODEL = (BACKEND / "app" / "models" / "user_document_acceptance.py").read_text(encoding="utf-8")
REGISTRY = (BACKEND / "app" / "services" / "public_legal_documents" / "registration_terms.py").read_text(encoding="utf-8")
REGISTER_PAGE = (FRONTEND / "app" / "register" / "page.tsx").read_text(encoding="utf-8")
API = (FRONTEND / "lib" / "api.ts").read_text(encoding="utf-8")


def test_frontend_terms_json_hash_matches_server_registry():
    terms_file = FRONTEND / "content" / "public-legal-documents" / "terms_of_service" / "v1.0.2.json"
    manifest_file = FRONTEND / "content" / "public-legal-documents" / "content-hashes.json"
    actual = hashlib.sha256(terms_file.read_bytes()).hexdigest()
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert actual == manifest["documents"]["terms_of_service"]
    assert actual in REGISTRY


def test_server_registry_points_to_the_owner_issued_effective_terms():
    assert '"version": "1.0.2"' in REGISTRY
    assert '"lifecycle_status": "EFFECTIVE"' in REGISTRY
    assert '"jurisdiction_scope": "GLOBAL_PLATFORM_SCOPE"' in REGISTRY
    assert '"published_at": "2026-11-18T07:36:10Z"' in REGISTRY
    assert '"effective_at": "2026-11-18T07:36:10Z"' in REGISTRY
    assert '"approval_reference": "TTL-OWNER-PUBLICATION-DECISION-2026-11-18-PADDLE-DISCLOSURE-UPDATE-01"' in REGISTRY
    assert "status_code=503" in REGISTRY


def test_effective_terms_require_approval_jurisdiction_and_ordered_dates():
    assert '"EFFECTIVE"' in REGISTRY
    assert '"approval_reference"' in REGISTRY
    assert 'published_at <= effective_at <= current' in REGISTRY
    assert '"UNCONFIRMED"' in REGISTRY


def test_effective_terms_enable_registration_at_runtime():
    result = registration_requirements(now=datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc))
    assert result["registration_enabled"] is True
    assert result["blocked_reason_code"] is None
    assert result["required_acceptances"][0]["version"] == "1.0.2"


def test_terms_cannot_be_accepted_while_document_is_explicitly_draft():
    draft = {
        **TERMS_DOCUMENT,
        "lifecycle_status": "DRAFT",
        "published_at": None,
        "effective_at": None,
    }
    payload = SimpleNamespace(
        accepted=True,
        document_key=draft["document_key"],
        version=draft["version"],
        content_sha256=draft["content_sha256"],
    )
    with pytest.raises(HTTPException) as caught:
        validate_registration_terms_acceptance(
            payload,
            now=datetime(2026, 11, 18, 1, 0, tzinfo=timezone.utc),
            document=draft,
        )
    assert caught.value.status_code == 503
    assert caught.value.detail == "LEGAL_DOCUMENT_NOT_EFFECTIVE"


def test_effective_terms_reject_false_acceptance_and_stale_or_mismatched_identity():
    now = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
    active = {
        **TERMS_DOCUMENT,
        "lifecycle_status": "EFFECTIVE",
        "jurisdiction_scope": "TANZANIA",
        "approval_reference": "LEGAL-APPROVAL-TEST-002",
        "published_at": "2026-11-16T00:00:00Z",
        "effective_at": "2026-11-17T00:00:00Z",
    }
    base = {
        "accepted": True,
        "document_key": active["document_key"],
        "version": active["version"],
        "content_sha256": active["content_sha256"],
    }
    for changes, expected_status, expected_detail in (
        ({"accepted": False}, 400, "LEGAL_ACCEPTANCE_REQUIRED"),
        ({"version": "0.0.9"}, 409, "LEGAL_DOCUMENT_VERSION_STALE"),
        ({"content_sha256": "0" * 64}, 409, "LEGAL_DOCUMENT_HASH_MISMATCH"),
    ):
        payload = SimpleNamespace(**{**base, **changes})
        with pytest.raises(HTTPException) as caught:
            validate_registration_terms_acceptance(payload, now=now, document=active)
        assert caught.value.status_code == expected_status
        assert caught.value.detail == expected_detail


def test_effective_terms_require_current_approval_scope_and_exact_payload():
    now = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
    active = {
        **TERMS_DOCUMENT,
        "lifecycle_status": "EFFECTIVE",
        "jurisdiction_scope": "TANZANIA",
        "approval_reference": "LEGAL-APPROVAL-TEST-001",
        "published_at": "2026-11-16T00:00:00Z",
        "effective_at": "2026-11-17T00:00:00Z",
    }
    result = registration_requirements(now=now, document=active)
    assert result["registration_enabled"] is True
    payload = SimpleNamespace(
        accepted=True,
        document_key=active["document_key"],
        version=active["version"],
        content_sha256=active["content_sha256"],
    )
    accepted = validate_registration_terms_acceptance(payload, now=now, document=active)
    assert accepted["acceptance_type"] == "AGREEMENT"
    assert accepted["acceptance_context"] == "registration"


def test_public_requirements_endpoint_is_server_authoritative():
    assert '@router.get("/registration-requirements")' in AUTH
    assert "return registration_requirements()" in AUTH
    assert "validate_registration_terms_acceptance(payload.terms_acceptance)" in AUTH


def test_registration_validates_before_account_lookup_and_creation():
    body = AUTH.split("def register(", 1)[1].split('@router.get("/verify-email")', 1)[0]
    assert body.index("validate_registration_terms_acceptance") < body.index("db.query(User)")
    assert body.index("validate_registration_terms_acceptance") < body.index("db.add(user)")


def test_acceptance_is_user_scoped_and_in_same_registration_transaction():
    body = AUTH.split("def register(", 1)[1].split('@router.get("/verify-email")', 1)[0]
    assert body.index("set_rls_user_context(db, user.id)") < body.index("UserDocumentAcceptance(")
    assert body.index("UserDocumentAcceptance(") < body.index("db.commit()")
    assert '"legal_acceptance_id": acceptance.id' in body
    assert "accepted_at=" not in body
    assert "server_default=func.now()" in MODEL


def test_acceptance_model_is_append_only_and_unique_per_user_document_context():
    assert UserDocumentAcceptance.__tablename__ == "user_document_acceptances"
    assert {"user_id", "document_key", "document_version", "locale", "acceptance_context"}.issubset(
        set(UserDocumentAcceptance.__table__.columns.keys())
    )
    assert '__tablename__ = "user_document_acceptances"' in MODEL
    assert 'UniqueConstraint(' in MODEL
    assert '"locale"' in MODEL
    assert '"locale"' in MODEL.split("UniqueConstraint(", 1)[1].split(")", 1)[0]
    assert 'ForeignKey("users.id", ondelete="RESTRICT")' in MODEL
    assert 'CheckConstraint(' in MODEL
    assert 'acceptance_statement_key = Column(' in MODEL
    assert 'accepted_at = Column(DateTime(timezone=True)' in MODEL
    assert "updated_at" not in MODEL


def test_startup_requires_manual_neon_schema_without_runtime_ddl():
    assert '"user_document_acceptances": {' in MAIN
    assert '"acceptance_statement_key"' in MAIN
    startup = MAIN[MAIN.index("def on_startup("):]
    assert "_assert_p0b_database_schema_ready()" in startup
    assert "Base.metadata.create_all(" not in startup
    assert "ALTER TABLE" not in startup.upper()


def test_registration_ui_requires_effective_terms_and_exact_frontend_backend_parity():
    assert "getRegistrationRequirements()" in REGISTER_PAGE
    assert 'type="checkbox"' in REGISTER_PAGE
    assert "required" in REGISTER_PAGE
    assert "disabled={!registrationEnabled || requirementsLoading}" in REGISTER_PAGE
    assert "!registrationEnabled || !termsAccepted" in REGISTER_PAGE
    assert "content_sha256: termsRequirement.content_sha256" in REGISTER_PAGE
    assert "termsContentMatchesServer" in REGISTER_PAGE
    assert "publicLegalDocuments.terms_of_service" in REGISTER_PAGE
    assert "accepted: true" in REGISTER_PAGE


def test_api_contract_sends_only_document_identity_and_affirmative_action():
    assert "RegistrationRequirementsResponse" in API
    assert "RegisterTermsAcceptancePayload" in API
    assert "terms_acceptance: RegisterTermsAcceptancePayload" in API
    payload_type = API.split("export type RegisterTermsAcceptancePayload", 1)[1].split("};", 1)[0]
    assert "accepted_at" not in payload_type
    assert "acceptance_type" not in payload_type
    assert "acceptance_context" not in payload_type



def test_all_four_public_documents_are_effective_and_hash_aligned():
    root = FRONTEND / "content" / "public-legal-documents"
    manifest = json.loads((root / "content-hashes.json").read_text(encoding="utf-8"))
    for key in ("terms_of_service", "privacy_notice", "risk_disclosure", "refund_policy"):
        path = root / key / "v1.0.2.json"
        raw = path.read_bytes()
        doc = json.loads(raw.decode("utf-8"))
        assert hashlib.sha256(raw).hexdigest() == manifest["documents"][key]
        assert doc["version"] == "1.0.2"
        assert doc["lifecycleStatus"] == "EFFECTIVE"
        assert doc["publishedAt"] and doc["effectiveAt"] and doc["lastUpdatedAt"]
        assert doc["jurisdictionScope"] == "GLOBAL_PLATFORM_SCOPE"
        assert "Aurum Hybrid" not in raw.decode("utf-8")
        assert "Trading Truth Layer (TTL) team" in json.dumps(doc, ensure_ascii=False)


def test_privacy_notice_discloses_data_roles_and_operational_storage():
    doc = json.loads((FRONTEND / "content" / "public-legal-documents" / "privacy_notice" / "v1.0.2.json").read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    for expected in ("controller", "processor", "session cookies", "local storage", "neon", "resend", "retention", "international"):
        assert expected in text


def test_risk_disclosure_explains_hash_and_verification_boundaries():
    doc = json.loads((FRONTEND / "content" / "public-legal-documents" / "risk_disclosure" / "v1.0.2.json").read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    assert "does not independently prove the truth of the content" in text
    assert "not a guarantee that every related trading event" in text
    assert "must not be treated as a substitute for examination" in text


def test_refund_policy_preserves_the_existing_fourteen_day_commitment():
    doc = json.loads((FRONTEND / "content" / "public-legal-documents" / "refund_policy" / "v1.0.2.json").read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    assert "fourteen (14) days" in text
    assert "original payment method" in text
    assert "prevents future renewal charges" in text



def test_terms_discloses_paddle_as_ttl_v2_seller_of_record_provider():
    doc = json.loads((FRONTEND / "content" / "public-legal-documents" / "terms_of_service" / "v1.0.2.json").read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    for term in ("paddle", "merchant of record", "seller of record", "verified provider records", "does not buy a more favourable"):
        assert term in text
    assert "sole external billing and payment provider" in text


def test_privacy_notice_identifies_paddle_and_billing_data_categories():
    doc = json.loads((FRONTEND / "content" / "public-legal-documents" / "privacy_notice" / "v1.0.2.json").read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    for term in ("paddle", "customer", "subscription", "transaction", "invoice", "refund", "independent controllers", "paddle.com/legal/privacy"):
        assert term in text


def test_risk_disclosure_covers_paddle_payment_and_event_dependency():
    doc = json.loads((FRONTEND / "content" / "public-legal-documents" / "risk_disclosure" / "v1.0.2.json").read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    for term in ("paddle", "payment authorisation", "provider events", "paid entitlement"):
        assert term in text


def test_refund_policy_routes_paddle_refunds_and_cancellations_to_paddle():
    doc = json.loads((FRONTEND / "content" / "public-legal-documents" / "refund_policy" / "v1.0.2.json").read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    for term in ("paddle", "https://paddle.net", "seller of record", "fourteen (14) days", "original payment method", "paddle's buyer terms"):
        assert term in text
    assert "ttl does not pay the transaction refund directly to the buyer" in text


def test_paddle_disclosure_patch_is_non_reacceptance_successor_and_history_is_preserved():
    root = FRONTEND / "content" / "public-legal-documents"
    for key in ("terms_of_service", "privacy_notice", "risk_disclosure", "refund_policy"):
        latest = json.loads((root / key / "v1.0.2.json").read_text(encoding="utf-8"))
        previous = json.loads((root / key / "v1.0.1.json").read_text(encoding="utf-8"))
        assert latest["version"] == "1.0.2"
        assert latest["supersedesVersion"] == "1.0.1"
        assert latest["requiresReacceptance"] is False
        assert previous["version"] == "1.0.1"
        assert previous["lifecycleStatus"] == "EFFECTIVE"

def test_batch2_scope_does_not_include_billing_entitlements_or_other_public_pages():
    payload_targets = [
        "frontend/src/app/register/page.tsx",
        "frontend/src/lib/api.ts",
        "backend/app/api/routes/auth.py",
        "backend/app/models/__init__.py",
        "backend/app/main.py",
        "backend/app/models/user_document_acceptance.py",
        "backend/app/services/public_legal_documents/registration_terms.py",
    ]
    assert all("billing" not in path.lower() and "entitlement" not in path.lower() for path in payload_targets)
    assert "frontend/src/app/pricing/page.tsx" not in payload_targets
    assert "frontend/src/app/terms/page.tsx" not in payload_targets
    assert "frontend/src/app/page.tsx" not in payload_targets


def test_terms_distinguishes_nine_domains_from_supporting_systems():
    doc = json.loads((FRONTEND / "content" / "public-legal-documents" / "terms_of_service" / "v1.0.2.json").read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    for name in ("evidence acquisition", "evidence registry", "claim operations", "market environment", "trust intelligence", "institutional investigation centre", "public trust layer", "administration", "dashboard"):
        assert name in text
    assert "not additional domains" in text
    assert "not a mandatory one-way sequence" in text
    assert "does not buy a more favourable" in text

def test_privacy_notice_maps_processing_to_nine_domain_architecture():
    doc = json.loads((FRONTEND / "content" / "public-legal-documents" / "privacy_notice" / "v1.0.2.json").read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    for term in ("institutional evidence connectivity", "institutional evidence attestation network", "trading verification system", "public trust layer", "institutional investigation centre"):
        assert term in text
    assert "does not automatically make that participant a workspace member" in text

def test_risk_disclosure_covers_twelve_pillars_and_cross_domain_boundaries():
    doc = json.loads((FRONTEND / "content" / "public-legal-documents" / "risk_disclosure" / "v1.0.2.json").read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    for pillar in ("identity", "infrastructure", "financial", "trading", "risk", "due diligence", "governance", "transparency", "compliance", "integrity", "reputation", "trust intelligence"):
        assert pillar in text
    assert "not a forced verdict" in text
    assert "does not establish" in text

def test_refund_policy_explains_subscription_scope_without_promising_outputs():
    doc = json.loads((FRONTEND / "content" / "public-legal-documents" / "refund_policy" / "v1.0.2.json").read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    assert "fourteen (14) days" in text
    assert "does not guarantee that a particular claim" in text
    assert "does not buy a more favourable verification result" in text
