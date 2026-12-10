from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.api.workspace_rls_scope import with_api_client_workspace_rls_context
from app.core.rls_context import (
    context_values,
    inherit_active_workspace_rls_context,
    set_rls_api_client_credential_context,
    set_rls_api_client_workspace_context,
    set_rls_context,
    set_rls_workspace_context,
    verified_api_client_workspace_rls_scope,
)


API_CLIENT_ID = "5d3a32e8-78df-4ce8-a1f3-2c51f2f8c101"
OTHER_API_CLIENT_ID = "be4c4d79-61e1-4b11-b5bc-761ad11c6ca2"


class _SQLiteSession:
    def __init__(self) -> None:
        self.info: dict[str, object] = {}

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))


def test_api_client_promotion_binds_client_uuid_without_human_user():
    session = _SQLiteSession()
    values = set_rls_api_client_workspace_context(session, 57, API_CLIENT_ID)
    assert values["workspace_id"] == "57"
    assert values["api_client_id"] == API_CLIENT_ID
    assert values["user_id"] == ""
    assert values["api_client_credential_hash"] == ""


def test_api_client_credential_bootstrap_clears_prior_client_identity():
    session = _SQLiteSession()
    set_rls_api_client_workspace_context(session, 57, API_CLIENT_ID)
    values = set_rls_api_client_credential_context(session, "a" * 64)
    assert values["api_client_credential_hash"] == "a" * 64
    assert values["api_client_id"] == ""
    assert values["workspace_id"] == ""
    assert values["user_id"] == ""


def test_verified_api_client_scope_inherits_workspace_and_client_to_repository_sessions():
    source = _SQLiteSession()
    set_rls_api_client_workspace_context(source, 57, API_CLIENT_ID)

    with verified_api_client_workspace_rls_scope(
        source, workspace_id=57, api_client_id=API_CLIENT_ID
    ):
        repository_session = _SQLiteSession()
        assert inherit_active_workspace_rls_context(repository_session) is True
        values = context_values(repository_session)
        assert values["workspace_id"] == "57"
        assert values["api_client_id"] == API_CLIENT_ID
        assert values["user_id"] == ""
        assert values["api_client_credential_hash"] == ""

    after_scope_session = _SQLiteSession()
    assert inherit_active_workspace_rls_context(after_scope_session) is False


def test_api_client_scope_rejects_human_user_context():
    source = _SQLiteSession()
    set_rls_workspace_context(source, user_id=9, workspace_id=57)
    with pytest.raises(RuntimeError, match="MUST_NOT_IMPERSONATE_HUMAN_USER"):
        with verified_api_client_workspace_rls_scope(
            source, workspace_id=57, api_client_id=API_CLIENT_ID
        ):
            pass


def test_api_client_scope_rejects_workspace_mismatch():
    source = _SQLiteSession()
    set_rls_api_client_workspace_context(source, 57, API_CLIENT_ID)
    with pytest.raises(RuntimeError, match="WORKSPACE_MISMATCH"):
        with verified_api_client_workspace_rls_scope(
            source, workspace_id=58, api_client_id=API_CLIENT_ID
        ):
            pass


def test_api_client_scope_rejects_client_identity_mismatch():
    source = _SQLiteSession()
    set_rls_api_client_workspace_context(source, 57, API_CLIENT_ID)
    with pytest.raises(RuntimeError, match="IDENTITY_MISMATCH"):
        with verified_api_client_workspace_rls_scope(
            source, workspace_id=57, api_client_id=OTHER_API_CLIENT_ID
        ):
            pass


def test_api_client_scope_rejects_noncanonical_client_uuid():
    source = _SQLiteSession()
    set_rls_api_client_workspace_context(source, 57, API_CLIENT_ID)
    with pytest.raises(ValueError, match="canonical UUID"):
        with verified_api_client_workspace_rls_scope(
            source, workspace_id=57, api_client_id="not-a-uuid"
        ):
            pass


def test_api_client_decorator_checks_identity_and_propagates_repository_scope():
    source = _SQLiteSession()
    set_rls_api_client_workspace_context(source, 57, API_CLIENT_ID)
    access = SimpleNamespace(
        identity=SimpleNamespace(workspace_id=57, api_client_id=API_CLIENT_ID)
    )

    @with_api_client_workspace_rls_context
    def endpoint(*, workspace_id, api_client_access, db):
        repository_session = _SQLiteSession()
        assert inherit_active_workspace_rls_context(repository_session) is True
        return context_values(repository_session)

    result = endpoint(workspace_id=57, api_client_access=access, db=source)
    assert result["workspace_id"] == "57"
    assert result["api_client_id"] == API_CLIENT_ID
    assert result["user_id"] == ""


def test_api_client_decorator_rejects_path_identity_mismatch():
    source = _SQLiteSession()
    set_rls_api_client_workspace_context(source, 57, API_CLIENT_ID)
    access = SimpleNamespace(
        identity=SimpleNamespace(workspace_id=57, api_client_id=API_CLIENT_ID)
    )

    @with_api_client_workspace_rls_context
    def endpoint(*, workspace_id, api_client_access, db):
        return "must_not_run"

    with pytest.raises(RuntimeError, match="ROUTE_WORKSPACE_IDENTITY_MISMATCH"):
        endpoint(workspace_id=58, api_client_access=access, db=source)


def test_api_client_auth_promotes_exact_credential_client_uuid():
    from pathlib import Path

    backend_root = Path(__file__).resolve().parents[1]
    source = (backend_root / "app/api/api_client_auth_v2_deps.py").read_text(encoding="utf-8")
    assert "set_rls_api_client_workspace_context(db, workspace_id, credential.api_client_id)" in source


def test_existing_human_workspace_scope_remains_user_scoped_without_api_client_id():
    from app.core.rls_context import verified_workspace_rls_scope

    source = _SQLiteSession()
    set_rls_workspace_context(source, user_id=9, workspace_id=57)

    with verified_workspace_rls_scope(source, workspace_id=57):
        repository_session = _SQLiteSession()
        assert inherit_active_workspace_rls_context(repository_session) is True
        values = context_values(repository_session)
        assert values["user_id"] == "9"
        assert values["workspace_id"] == "57"
        assert values["api_client_id"] == ""


def test_promotion_from_api_client_context_to_human_scope_clears_api_client_identity():
    session = _SQLiteSession()
    set_rls_api_client_workspace_context(session, 57, API_CLIENT_ID)
    values = set_rls_workspace_context(session, user_id=9, workspace_id=57)
    assert values["user_id"] == "9"
    assert values["workspace_id"] == "57"
    assert values["api_client_id"] == ""


def test_human_scope_rejects_context_that_still_carries_api_client_identity():
    from app.core.rls_context import verified_workspace_rls_scope

    source = _SQLiteSession()
    set_rls_context(
        source, user_id=9, workspace_id=57, api_client_id=API_CLIENT_ID
    )
    with pytest.raises(RuntimeError, match="MUST_NOT_CARRY_API_CLIENT_IDENTITY"):
        with verified_workspace_rls_scope(source, workspace_id=57):
            pass
