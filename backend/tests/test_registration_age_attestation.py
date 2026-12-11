from __future__ import annotations

import ast
import re
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
FRONTEND = PROJECT / "frontend" / "src"
BACKEND = PROJECT / "backend"
PAGE = (FRONTEND / "app" / "register" / "page.tsx").read_text(encoding="utf-8")
API = (FRONTEND / "lib" / "api.ts").read_text(encoding="utf-8")
AUTH = (BACKEND / "app" / "api" / "routes" / "auth.py").read_text(encoding="utf-8")
USER_MODEL = (BACKEND / "app" / "models" / "user.py").read_text(encoding="utf-8")
MAIN = (BACKEND / "app" / "main.py").read_text(encoding="utf-8")


def test_age_checkbox_is_separate_unchecked_and_required():
    assert 'const [ageConfirmed, setAgeConfirmed] = useState(false);' in PAGE
    assert 'id="register-age-confirmation"' in PAGE
    assert 'checked={ageConfirmed}' in PAGE
    assert 'onChange={(event) => setAgeConfirmed(event.target.checked)}' in PAGE
    assert 'I confirm that I am at least 18 years old' in PAGE
    assert 'aria-describedby="register-age-description"' in PAGE
    assert 'register-age-confirmation' in PAGE and 'required' in PAGE
    assert '!termsAccepted || !ageConfirmed' in PAGE
    assert 'if (!ageConfirmed)' in PAGE
    assert 'age_confirmed: true' in PAGE
    assert 'terms_acceptance: {' in PAGE


def test_api_requires_only_an_affirmative_age_value():
    register_type = API.split("export type RegisterPayload", 1)[1].split("};", 1)[0]
    assert "age_confirmed: true;" in register_type
    assert "age_attested_at" not in register_type
    assert "age_attestation_statement_key" not in register_type


def test_backend_uses_strict_bool_and_rejects_false_before_account_lookup():
    register_type = AUTH.split("class RegisterPayload", 1)[1].split("class LoginPayload", 1)[0]
    assert "age_confirmed: StrictBool" in register_type
    body = AUTH.split("def register(", 1)[1].split('@router.get("/verify-email")', 1)[0]
    guard = body.index('if payload.age_confirmed is not True:')
    assert guard < body.index("validate_registration_terms_acceptance")
    assert guard < body.index("db.query(User)")
    assert 'detail="AGE_CONFIRMATION_REQUIRED"' in body


def test_attestation_is_server_timestamped_and_persisted_with_account_insert():
    assert 'from sqlalchemy import func, text' in AUTH
    assert 'AGE_ATTESTATION_STATEMENT_KEY = "age_eligibility.minimum_18.registration.v1"' in AUTH
    assert 'age_attested_at=func.now()' in AUTH
    assert 'age_attestation_statement_key=AGE_ATTESTATION_STATEMENT_KEY' in AUTH
    assert '"age_attestation_statement_key": AGE_ATTESTATION_STATEMENT_KEY' in AUTH
    user_insert = AUTH.split("user = User(", 1)[1].split("db.add(user)", 1)[0]
    assert 'age_attested_at=func.now()' in user_insert
    assert 'age_attestation_statement_key=AGE_ATTESTATION_STATEMENT_KEY' in user_insert


def test_user_attestation_columns_are_nullable_and_do_not_backfill_legacy_accounts():
    assert re.search(r"age_attested_at\s*=\s*Column\(DateTime\(timezone=True\),\s*nullable=True\)", USER_MODEL)
    assert re.search(r"age_attestation_statement_key\s*=\s*Column\(String\(100\),\s*nullable=True\)", USER_MODEL)
    assert "default=" not in USER_MODEL.split("age_attested_at", 1)[1].split("created_at", 1)[0]


def test_startup_schema_gate_checks_attestation_columns_without_runtime_ddl():
    users_required = MAIN.split('"users": {', 1)[1].split("},", 1)[0]
    assert '"age_attested_at"' in users_required
    assert '"age_attestation_statement_key"' in users_required

    tree = ast.parse(MAIN)
    startup = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "on_startup"
    )
    startup_source = ast.get_source_segment(MAIN, startup)
    assert "_assert_p0b_database_schema_ready()" in startup_source
    assert "Base.metadata.create_all" not in MAIN
    assert "ALTER TABLE" not in startup_source.upper()


def test_age_attestation_is_not_exposed_in_public_auth_user_serialization():
    serializer = AUTH.split("def serialize_user(", 1)[1].split("def get_user_workspaces", 1)[0]
    assert "age_attested_at" not in serializer
    assert "age_attestation_statement_key" not in serializer


def test_terms_acceptance_contract_and_document_registry_remain_untouched():
    assert "validate_registration_terms_acceptance(payload.terms_acceptance)" in AUTH
    assert "content_sha256: termsRequirement.content_sha256" in PAGE
    assert "document_key: termsRequirement.document_key" in PAGE
    assert "terms_acceptance: RegisterTermsAcceptancePayload" in API
