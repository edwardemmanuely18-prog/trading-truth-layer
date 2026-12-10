from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.rls_context import (
    RLS_CONTEXT_INFO_KEY,
    apply_rls_context_after_begin,
    context_values,
    set_rls_context,
    set_rls_public_verification_context,
)
from app.services.claim_operations_v2.public_verification import (
    PublicClaimVerificationService,
    PublicVerificationNotFound,
)


CERTIFICATE_ID = "TVS2-c7c08ef4cd494f6daf6d2d436b187ffa"


@pytest.fixture()
def sqlite_session():
    engine = create_engine("sqlite:///:memory:")
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_public_verification_scope_is_exact_and_not_a_general_workspace_scope(sqlite_session):
    sqlite_session.begin()
    values = set_rls_public_verification_context(
        sqlite_session,
        workspace_id=1,
        claim_id=61,
        version_number=1,
        certificate_id=CERTIFICATE_ID,
    )

    assert values["workspace_id"] == ""
    assert values["user_id"] == ""
    assert values["public_verification_workspace_id"] == "1"
    assert values["public_verification_claim_id"] == "61"
    assert values["public_verification_version_number"] == "1"
    assert values["public_verification_certificate_id"] == CERTIFICATE_ID


def test_public_verification_scope_rejects_existing_authenticated_scope(sqlite_session):
    set_rls_context(sqlite_session, user_id=7, workspace_id=1)
    sqlite_session.begin()

    with pytest.raises(RuntimeError, match="UNSCOPED_SESSION"):
        set_rls_public_verification_context(
            sqlite_session,
            workspace_id=1,
            claim_id=61,
            version_number=1,
            certificate_id=CERTIFICATE_ID,
        )


def test_public_verification_scope_rejects_invalid_certificate(sqlite_session):
    sqlite_session.begin()
    with pytest.raises(ValueError, match="canonical TVS2 certificate"):
        set_rls_public_verification_context(
            sqlite_session,
            workspace_id=1,
            claim_id=61,
            version_number=1,
            certificate_id="TVS2-61",
        )


def test_public_verification_scope_requires_active_locator_transaction(sqlite_session):
    with pytest.raises(RuntimeError, match="ACTIVE_LOCATOR_TRANSACTION"):
        set_rls_public_verification_context(
            sqlite_session,
            workspace_id=1,
            claim_id=61,
            version_number=1,
            certificate_id=CERTIFICATE_ID,
        )


def test_after_begin_reapplies_public_verification_scope_values():
    class FakeSession:
        def __init__(self):
            self.info = {
                RLS_CONTEXT_INFO_KEY: {
                    "user_id": "",
                    "workspace_id": "",
                    "public_verification_workspace_id": "1",
                    "public_verification_claim_id": "61",
                    "public_verification_version_number": "1",
                    "public_verification_certificate_id": CERTIFICATE_ID,
                }
            }

    class FakeConnection:
        dialect = SimpleNamespace(name="postgresql")

        def __init__(self):
            self.statement = None
            self.parameters = None

        def execute(self, statement, parameters):
            self.statement = statement
            self.parameters = parameters
            return None

    session = FakeSession()
    connection = FakeConnection()
    transaction = SimpleNamespace(parent=None)

    apply_rls_context_after_begin(session, transaction, connection)

    assert connection.parameters["public_verification_workspace_id"] == "1"
    assert connection.parameters["public_verification_claim_id"] == "61"
    assert connection.parameters["public_verification_version_number"] == "1"
    assert connection.parameters["public_verification_certificate_id"] == CERTIFICATE_ID


def test_certificate_locator_sets_exact_scope_after_database_resolution(sqlite_session, monkeypatch):
    sqlite_session.begin()
    captured = {}

    class FakeResult:
        def first(self):
            return (1, 61, 1, "ucs-v2:61:1:registry")

    def fake_execute(statement, parameters=None, **kwargs):
        captured["sql"] = str(statement)
        captured["parameters"] = parameters
        return FakeResult()

    monkeypatch.setattr(sqlite_session, "execute", fake_execute)
    service = PublicClaimVerificationService(db=sqlite_session, ucs=object())

    located = service._locate_snapshot(CERTIFICATE_ID)

    assert located == (1, 61, 1)
    assert "ttl_resolve_public_ucs_certificate" in captured["sql"]
    assert captured["parameters"] == {"certificate_id": CERTIFICATE_ID}
    values = context_values(sqlite_session)
    assert values["public_verification_workspace_id"] == "1"
    assert values["public_verification_claim_id"] == "61"
    assert values["public_verification_version_number"] == "1"
    assert values["public_verification_certificate_id"] == CERTIFICATE_ID
    assert values["workspace_id"] == ""


def test_certificate_locator_does_not_create_scope_when_not_found(sqlite_session, monkeypatch):
    sqlite_session.begin()

    class FakeResult:
        def first(self):
            return None

    monkeypatch.setattr(sqlite_session, "execute", lambda *args, **kwargs: FakeResult())
    service = PublicClaimVerificationService(db=sqlite_session, ucs=object())

    assert service._locate_snapshot(CERTIFICATE_ID) is None
    assert not any(context_values(sqlite_session).values())

def test_public_locator_validation_uses_narrow_locator_without_loading_claim_state(sqlite_session, monkeypatch):
    sqlite_session.begin()
    calls = []

    def fake_locate(certificate_id):
        calls.append(certificate_id)
        return (1, 61, 1)

    def forbidden_load(**kwargs):
        pytest.fail("QR locator validation must not load the full canonical claim state")

    service = PublicClaimVerificationService(
        db=sqlite_session,
        ucs=SimpleNamespace(load_claim_state=forbidden_load),
    )
    monkeypatch.setattr(service, "_locate_snapshot", fake_locate)

    assert service.validate_public_locator(CERTIFICATE_ID) is None
    assert calls == [CERTIFICATE_ID]


def test_public_locator_validation_rejects_missing_or_ineligible_certificate(sqlite_session, monkeypatch):
    sqlite_session.begin()
    service = PublicClaimVerificationService(db=sqlite_session, ucs=object())

    with pytest.raises(PublicVerificationNotFound, match="certificate is required"):
        service.validate_public_locator("   ")

    monkeypatch.setattr(service, "_locate_snapshot", lambda value: None)
    with pytest.raises(PublicVerificationNotFound, match="could not be located"):
        service.validate_public_locator(CERTIFICATE_ID)


def test_qr_route_uses_locator_validation_not_full_verification_resolution():
    route_path = Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "public_verification_v2.py"
    source = route_path.read_text(encoding="utf-8-sig")
    tree = ast.parse(source)
    lines = source.splitlines()
    qr_function = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "get_public_ucs_verification_qr"
    )
    qr_source = "\n".join(lines[qr_function.lineno - 1:qr_function.end_lineno])

    assert "verifier.validate_public_locator(certificate_id)" in qr_source
    assert "verifier.resolve(certificate_id)" not in qr_source
    assert "verifier.build_qr_png(certificate_id)" in qr_source
    assert "ttl.public_verification.performance endpoint=qr" in qr_source


def test_main_public_verification_route_emits_stage_timings_without_certificate_identity():
    route_path = Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "public_verification_v2.py"
    source = route_path.read_text(encoding="utf-8-sig")
    tree = ast.parse(source)
    lines = source.splitlines()
    main_function = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "get_public_ucs_verification"
    )
    main_source = "\n".join(lines[main_function.lineno - 1:main_function.end_lineno])

    assert "ttl.public_verification.performance endpoint=record" in main_source
    assert "resolve_ms" in main_source
    assert "artifact_integrity_ms" in main_source
    assert "serialization_ms" in main_source
    assert "certificate_id" not in main_source.split("logger.info(", 1)[-1]

