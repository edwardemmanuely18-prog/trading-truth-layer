"""Request/session-scoped PostgreSQL RLS context helpers.

The helpers do not authenticate or authorize a principal. Callers must only
set a bootstrap scope after receiving the corresponding request value and
must promote to a verified user/workspace context after resolving the record.
All values are applied with transaction-local set_config(..., true), and the
SQLAlchemy Session listener reapplies them on every new outer transaction.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Iterable, Iterator
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

RLS_CONTEXT_INFO_KEY = "ttl_rls_context"
_UNSET = object()

# Track which RLS context revision was installed by the outer-transaction hook.
# This prevents set_rls_context() from issuing the same SET LOCAL statement a
# second time when its first session.connection() causes after_begin to fire.
_RLS_CONTEXT_REVISION_INFO_KEY = "ttl_rls_context_revision"
_RLS_CONTEXT_APPLIED_REVISION_INFO_KEY = "ttl_rls_context_applied_revision"
_RLS_CONTEXT_APPLIED_TRANSACTION_INFO_KEY = "ttl_rls_context_applied_transaction"


@dataclass(slots=True)
class _ActiveWorkspaceRlsScope:
    """Short-lived, verified workspace scope for synchronous repository work.

    Internal users carry both user_id and workspace_id. Registered API clients
    carry api_client_id and workspace_id while user_id remains empty. The object
    is marked inactive when its route scope exits so copied child-task contexts
    cannot outlive the authorized request.
    """

    user_id: str
    workspace_id: str
    api_client_id: str = ""
    active: bool = True


_ACTIVE_WORKSPACE_RLS_SCOPE: ContextVar[_ActiveWorkspaceRlsScope | None] = ContextVar(
    "ttl_active_verified_workspace_rls_scope",
    default=None,
)

_CONTEXT_KEYS = (
    "user_id",
    "workspace_id",
    "public_verification_workspace_id",
    "public_verification_claim_id",
    "public_verification_version_number",
    "public_verification_certificate_id",
    "session_token_hash",
    "auth_email",
    "email_verification_token_hash",
    "password_reset_token_hash",
    "auth_challenge_token_hash",
    "auth_throttle_email_key_hash",
    "auth_throttle_ip_key_hash",
    "api_client_credential_hash",
    "api_client_id",
    "provider_connector_id",
    "provider_connector_pairing_challenge_hash",
    "provider_connector_credential_token_hash",
    "ti_workspace_projection_worker_id",
    "ti_workspace_projection_lease_token",
    "platform_user_directory",
    "platform_owner_directory",
    "platform_audit_access",
    "market_environment_state_write",
    "iean_invitation_token_hash",
    "iean_session_token_hash",
    "iean_invitation_id",
    "iean_session_id",
    "iean_request_id",
    "iean_participant_id",
    "feedback_platform_access",
    "feedback_record_manage",
    "feedback_investigate_access",
    "feedback_respond_access",
    "feedback_security_access",
    "feedback_access_manage",
    "feedback_access_bootstrap",
    "feedback_shared_read",
    "feedback_attachment_scan_access",
    "feedback_attachment_purge_access",
)

_SET_CONTEXT_SQL = text(
    """
    SELECT
        set_config('ttl.user_id', :user_id, true),
        set_config('ttl.workspace_id', :workspace_id, true),
        set_config('ttl.public_verification_workspace_id', :public_verification_workspace_id, true),
        set_config('ttl.public_verification_claim_id', :public_verification_claim_id, true),
        set_config('ttl.public_verification_version_number', :public_verification_version_number, true),
        set_config('ttl.public_verification_certificate_id', :public_verification_certificate_id, true),
        set_config('ttl.session_token_hash', :session_token_hash, true),
        set_config('ttl.auth_email', :auth_email, true),
        set_config('ttl.email_verification_token_hash', :email_verification_token_hash, true),
        set_config('ttl.password_reset_token_hash', :password_reset_token_hash, true),
        set_config('ttl.auth_challenge_token_hash', :auth_challenge_token_hash, true),
        set_config('ttl.auth_throttle_email_key_hash', :auth_throttle_email_key_hash, true),
        set_config('ttl.auth_throttle_ip_key_hash', :auth_throttle_ip_key_hash, true),
        set_config('ttl.api_client_credential_hash', :api_client_credential_hash, true),
        set_config('ttl.api_client_id', :api_client_id, true),
        set_config('ttl.provider_connector_id', :provider_connector_id, true),
        set_config('ttl.provider_connector_pairing_challenge_hash', :provider_connector_pairing_challenge_hash, true),
        set_config('ttl.provider_connector_credential_token_hash', :provider_connector_credential_token_hash, true),
        set_config('ttl.ti_workspace_projection_worker_id', :ti_workspace_projection_worker_id, true),
        set_config('ttl.ti_workspace_projection_lease_token', :ti_workspace_projection_lease_token, true),
        set_config('ttl.platform_user_directory', :platform_user_directory, true),
        set_config('ttl.platform_owner_directory', :platform_owner_directory, true),
        set_config('ttl.platform_audit_access', :platform_audit_access, true),
        set_config('ttl.market_environment_state_write', :market_environment_state_write, true),
        set_config('ttl.iean_invitation_token_hash', :iean_invitation_token_hash, true),
        set_config('ttl.iean_session_token_hash', :iean_session_token_hash, true),
        set_config('ttl.iean_invitation_id', :iean_invitation_id, true),
        set_config('ttl.iean_session_id', :iean_session_id, true),
        set_config('ttl.iean_request_id', :iean_request_id, true),
        set_config('ttl.iean_participant_id', :iean_participant_id, true),
        set_config('ttl.feedback_platform_access', :feedback_platform_access, true),
        set_config('ttl.feedback_record_manage', :feedback_record_manage, true),
        set_config('ttl.feedback_investigate_access', :feedback_investigate_access, true),
        set_config('ttl.feedback_respond_access', :feedback_respond_access, true),
        set_config('ttl.feedback_security_access', :feedback_security_access, true),
        set_config('ttl.feedback_access_manage', :feedback_access_manage, true),
        set_config('ttl.feedback_access_bootstrap', :feedback_access_bootstrap, true),
        set_config('ttl.feedback_shared_read', :feedback_shared_read, true),
        set_config('ttl.feedback_attachment_scan_access', :feedback_attachment_scan_access, true),
        set_config('ttl.feedback_attachment_purge_access', :feedback_attachment_purge_access, true)
    """
)

_HEX_64_RE = re.compile(r"^[0-9a-f]{64}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+$")
_SCOPE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_TVS_CERTIFICATE_RE = re.compile(r"^TVS2-[0-9a-fA-F]{32}$")


def _positive_id(value: Any, label: str) -> str:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a positive integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} must be a positive integer") from exc
    if parsed <= 0 or str(parsed) != str(value).strip():
        raise ValueError(f"{label} must be a positive integer")
    return str(parsed)


def _uuid_id(value: Any, label: str) -> str:
    normalized = str(value or "").strip().lower()
    try:
        parsed = UUID(normalized)
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"{label} must be a canonical UUID") from exc
    if str(parsed) != normalized:
        raise ValueError(f"{label} must be a canonical UUID")
    return normalized


def _sha256_hex(value: Any, label: str) -> str:
    normalized = str(value or "").strip().lower()
    if not _HEX_64_RE.fullmatch(normalized):
        raise ValueError(f"{label} must be a 64-character SHA-256 hex digest")
    return normalized


def _normalized_email(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if len(normalized) > 320 or not _EMAIL_RE.fullmatch(normalized):
        raise ValueError("auth_email must be a valid normalized email address")
    return normalized


def _scope_id(value: Any, label: str) -> str:
    normalized = str(value or "").strip()
    if not _SCOPE_ID_RE.fullmatch(normalized):
        raise ValueError(f"{label} must be a non-empty bounded identifier")
    return normalized


def _tvs_certificate_id(value: Any) -> str:
    normalized = str(value or "").strip()
    if not _TVS_CERTIFICATE_RE.fullmatch(normalized):
        raise ValueError("public_verification_certificate_id must be a canonical TVS2 certificate ID")
    return normalized


def context_values(session: Session) -> dict[str, str]:
    """Return a normalized, copy-safe view of every transaction-local scope."""
    raw = session.info.get(RLS_CONTEXT_INFO_KEY) or {}
    return {key: str(raw.get(key) or "") for key in _CONTEXT_KEYS}


def apply_rls_context(connection: Any, values: dict[str, str]) -> bool:
    """Apply context to the current PostgreSQL transaction; no-op elsewhere."""
    dialect = getattr(getattr(connection, "dialect", None), "name", None)
    if dialect != "postgresql":
        return False
    connection.execute(_SET_CONTEXT_SQL, values)
    return True


def apply_rls_context_after_begin(session: Session, transaction: Any, connection: Any) -> None:
    """Reapply context only on outer transaction begin (not SAVEPOINT begin).

    Sessions explicitly scoped by their caller keep their own RLS context. A
    fresh repository Session may inherit either a verified internal-user
    (user/workspace) pair or an authenticated API-client (api-client/workspace)
    pair from an active request scope. Bootstrap tokens, session hashes,
    platform flags, IEAN token scopes and other elevated context are never inherited.
    """
    if getattr(transaction, "parent", None) is not None:
        return
    raw = session.info.get(RLS_CONTEXT_INFO_KEY)
    if not isinstance(raw, dict):
        if not inherit_active_workspace_rls_context(session):
            return
    if apply_rls_context(connection, context_values(session)):
        session.info[_RLS_CONTEXT_APPLIED_TRANSACTION_INFO_KEY] = id(transaction)
        session.info[_RLS_CONTEXT_APPLIED_REVISION_INFO_KEY] = int(
            session.info.get(_RLS_CONTEXT_REVISION_INFO_KEY, 0)
        )


def inherit_active_workspace_rls_context(session: Session) -> bool:
    """Attach the active verified user/workspace pair to a fresh Session.

    This function is called by the SQLAlchemy ``after_begin`` listener. It is
    deliberately fail-closed if a Session already carries a different RLS
    context; it never merges or overwrites an explicit bootstrap/elevated scope.
    """
    active = _ACTIVE_WORKSPACE_RLS_SCOPE.get()
    if active is None or not active.active:
        return False

    existing_raw = session.info.get(RLS_CONTEXT_INFO_KEY)
    if isinstance(existing_raw, dict):
        existing = context_values(session)
        if any(existing.values()):
            if (
                existing.get("user_id") == active.user_id
                and existing.get("workspace_id") == active.workspace_id
                and existing.get("api_client_id") == active.api_client_id
                and all(
                    not value
                    for key, value in existing.items()
                    if key not in {"user_id", "workspace_id", "api_client_id"}
                )
            ):
                return False
            raise RuntimeError("RLS_CONTEXT_CONFLICT_WITH_ACTIVE_WORKSPACE_SCOPE")

    inherited = {key: "" for key in _CONTEXT_KEYS}
    inherited["user_id"] = active.user_id
    inherited["workspace_id"] = active.workspace_id
    inherited["api_client_id"] = active.api_client_id
    session.info[RLS_CONTEXT_INFO_KEY] = inherited
    return True


def attach_verified_workspace_rls_context(
    source_session: Session,
    target_session: Session,
    *,
    workspace_id: Any,
) -> dict[str, str]:
    """Copy only an already-authorized internal user/workspace scope into a new Session.

    Unlike the ContextVar repository bridge, this attaches metadata directly to the
    target SQLAlchemy Session. The global ``after_begin`` listener applies it on the
    target transaction, so the scope survives FastAPI worker-thread handoffs.
    It does not issue SQL or set PostgreSQL GUCs directly.
    """
    if source_session is target_session:
        raise RuntimeError("VERIFIED_WORKSPACE_RLS_TRANSFER_REQUIRES_INDEPENDENT_SESSION")
    target_in_transaction = getattr(target_session, "in_transaction", None)
    if callable(target_in_transaction) and target_in_transaction():
        raise RuntimeError("VERIFIED_WORKSPACE_RLS_TRANSFER_REQUIRES_UNSCOPED_TARGET_SESSION")

    source = context_values(source_session)
    source_user_id = source.get("user_id", "")
    source_workspace_id = source.get("workspace_id", "")
    expected_workspace_id = _positive_id(workspace_id, "workspace_id")

    if not source_user_id or not source_workspace_id:
        raise RuntimeError("VERIFIED_WORKSPACE_RLS_CONTEXT_REQUIRED")
    if source.get("api_client_id"):
        raise RuntimeError("VERIFIED_WORKSPACE_RLS_CONTEXT_MUST_NOT_CARRY_API_CLIENT_IDENTITY")
    if source_workspace_id != expected_workspace_id:
        raise RuntimeError("VERIFIED_WORKSPACE_RLS_CONTEXT_MISMATCH")
    _positive_id(source_user_id, "user_id")

    existing = context_values(target_session)
    if any(existing.values()):
        if (
            existing.get("user_id") == source_user_id
            and existing.get("workspace_id") == source_workspace_id
            and existing.get("api_client_id") == ""
            and all(
                not value
                for key, value in existing.items()
                if key not in {"user_id", "workspace_id", "api_client_id"}
            )
        ):
            return existing
        raise RuntimeError("RLS_CONTEXT_CONFLICT_WITH_VERIFIED_WORKSPACE_TRANSFER")

    inherited = {key: "" for key in _CONTEXT_KEYS}
    inherited["user_id"] = source_user_id
    inherited["workspace_id"] = source_workspace_id
    target_session.info[RLS_CONTEXT_INFO_KEY] = inherited
    return dict(inherited)


def attach_verified_public_verification_rls_context(
    source_session: Session,
    target_session: Session,
    *,
    certificate_id: Any,
) -> dict[str, str]:
    """Attach only a verified public-certificate capability to a new Session.

    The target Session receives four public-proof context values and no user,
    API-client, or general workspace identity. RLS is applied by the usual
    ``after_begin`` listener on its next transaction.
    """
    if source_session is target_session:
        raise RuntimeError("VERIFIED_PUBLIC_VERIFICATION_TRANSFER_REQUIRES_INDEPENDENT_SESSION")
    target_in_transaction = getattr(target_session, "in_transaction", None)
    if callable(target_in_transaction) and target_in_transaction():
        raise RuntimeError("VERIFIED_PUBLIC_VERIFICATION_TRANSFER_REQUIRES_UNSCOPED_TARGET_SESSION")

    source = context_values(source_session)
    expected_keys = {
        "public_verification_workspace_id",
        "public_verification_claim_id",
        "public_verification_version_number",
        "public_verification_certificate_id",
    }
    if any(not source.get(key) for key in expected_keys):
        raise RuntimeError("VERIFIED_PUBLIC_VERIFICATION_CONTEXT_REQUIRED")
    if any(value for key, value in source.items() if key not in expected_keys):
        raise RuntimeError("VERIFIED_PUBLIC_VERIFICATION_CONTEXT_MUST_BE_EXCLUSIVE")

    workspace_id = _positive_id(source["public_verification_workspace_id"], "public_verification_workspace_id")
    claim_id = _positive_id(source["public_verification_claim_id"], "public_verification_claim_id")
    version_number = _positive_id(source["public_verification_version_number"], "public_verification_version_number")
    normalized_certificate_id = _tvs_certificate_id(source["public_verification_certificate_id"])
    requested_certificate_id = _tvs_certificate_id(certificate_id)
    if normalized_certificate_id != requested_certificate_id:
        raise RuntimeError("VERIFIED_PUBLIC_VERIFICATION_CERTIFICATE_MISMATCH")

    expected = {
        "public_verification_workspace_id": workspace_id,
        "public_verification_claim_id": claim_id,
        "public_verification_version_number": version_number,
        "public_verification_certificate_id": normalized_certificate_id,
    }
    existing = context_values(target_session)
    if any(existing.values()):
        if (
            all(existing.get(key) == value for key, value in expected.items())
            and all(not value for key, value in existing.items() if key not in expected_keys)
        ):
            return existing
        raise RuntimeError("RLS_CONTEXT_CONFLICT_WITH_VERIFIED_PUBLIC_VERIFICATION_TRANSFER")

    inherited = {key: "" for key in _CONTEXT_KEYS}
    inherited.update({key: str(value) for key, value in expected.items()})
    target_session.info[RLS_CONTEXT_INFO_KEY] = inherited
    return dict(inherited)


@contextmanager
def verified_workspace_rls_scope(
    source_session: Session,
    *,
    workspace_id: Any,
) -> Iterator[dict[str, str]]:
    """Temporarily propagate a previously verified request workspace.

    The source Session must already contain both ``ttl.user_id`` and
    ``ttl.workspace_id`` as a result of a membership or V2 capability check.
    The route workspace must match exactly. This helper does not authenticate
    users or establish authorization; it only transfers an existing verified
    scope to independent synchronous repository Sessions.
    """
    source = context_values(source_session)
    source_user_id = source.get("user_id", "")
    source_workspace_id = source.get("workspace_id", "")
    expected_workspace_id = _positive_id(workspace_id, "workspace_id")

    if not source_user_id or not source_workspace_id:
        raise RuntimeError("VERIFIED_WORKSPACE_RLS_CONTEXT_REQUIRED")
    if source.get("api_client_id"):
        raise RuntimeError("VERIFIED_WORKSPACE_RLS_CONTEXT_MUST_NOT_CARRY_API_CLIENT_IDENTITY")
    if source_workspace_id != expected_workspace_id:
        raise RuntimeError("VERIFIED_WORKSPACE_RLS_CONTEXT_MISMATCH")
    _positive_id(source_user_id, "user_id")

    scope = _ActiveWorkspaceRlsScope(
        user_id=source_user_id,
        workspace_id=source_workspace_id,
    )
    token = _ACTIVE_WORKSPACE_RLS_SCOPE.set(scope)
    try:
        yield {"user_id": scope.user_id, "workspace_id": scope.workspace_id}
    finally:
        # Any child task which inherited this ContextVar holds the same object
        # and will observe active=False after the request scope exits.
        scope.active = False
        _ACTIVE_WORKSPACE_RLS_SCOPE.reset(token)


@contextmanager
def verified_api_client_workspace_rls_scope(
    source_session: Session,
    *,
    workspace_id: Any,
    api_client_id: Any,
) -> Iterator[dict[str, str]]:
    """Propagate an authenticated API_CLIENT workspace scope to repository Sessions.

    The source Session must have been promoted by API-client credential
    authentication. The scope requires a matching workspace and API-client UUID
    while explicitly rejecting a human ``ttl.user_id`` context. It does not
    authorize an operation; the caller must already have passed the exact
    API_CLIENT operation grant and workspace lifecycle checks.
    """
    source = context_values(source_session)
    source_user_id = source.get("user_id", "")
    source_workspace_id = source.get("workspace_id", "")
    source_api_client_id = source.get("api_client_id", "")
    expected_workspace_id = _positive_id(workspace_id, "workspace_id")
    expected_api_client_id = _uuid_id(api_client_id, "api_client_id")

    if source_user_id:
        raise RuntimeError("API_CLIENT_RLS_SCOPE_MUST_NOT_IMPERSONATE_HUMAN_USER")
    if source_workspace_id != expected_workspace_id:
        raise RuntimeError("API_CLIENT_RLS_CONTEXT_WORKSPACE_MISMATCH")
    if source_api_client_id != expected_api_client_id:
        raise RuntimeError("API_CLIENT_RLS_CONTEXT_IDENTITY_MISMATCH")

    scope = _ActiveWorkspaceRlsScope(
        user_id="",
        workspace_id=source_workspace_id,
        api_client_id=source_api_client_id,
    )
    token = _ACTIVE_WORKSPACE_RLS_SCOPE.set(scope)
    try:
        yield {
            "user_id": "",
            "workspace_id": scope.workspace_id,
            "api_client_id": scope.api_client_id,
        }
    finally:
        scope.active = False
        _ACTIVE_WORKSPACE_RLS_SCOPE.reset(token)


def set_rls_public_verification_context(
    session: Session,
    *,
    workspace_id: Any,
    claim_id: Any,
    version_number: Any,
    certificate_id: Any,
) -> dict[str, str]:
    """Set a database-verified, exact-claim public read capability.

    Call only after ``ttl_resolve_public_ucs_certificate`` has returned one
    unambiguous LOCKED/PUBLIC certificate identity. The resulting transaction-
    local GUCs are re-applied from this SQLAlchemy Session's metadata after
    read-transaction rollbacks, and are removed by the request dependency when
    the Session closes. This does not establish a general workspace context.
    """
    if _ACTIVE_WORKSPACE_RLS_SCOPE.get() is not None:
        raise RuntimeError("PUBLIC_VERIFICATION_SCOPE_CANNOT_OVERLAP_VERIFIED_WORKSPACE_SCOPE")

    if any(context_values(session).values()):
        raise RuntimeError("PUBLIC_VERIFICATION_SCOPE_REQUIRES_AN_UNSCOPED_SESSION")

    if not session.in_transaction():
        raise RuntimeError("PUBLIC_VERIFICATION_SCOPE_REQUIRES_ACTIVE_LOCATOR_TRANSACTION")

    return set_rls_context(
        session,
        public_verification_workspace_id=workspace_id,
        public_verification_claim_id=claim_id,
        public_verification_version_number=version_number,
        public_verification_certificate_id=certificate_id,
    )


def set_rls_authorized_public_verification_context(
    session: Session,
    *,
    workspace_id: Any,
    claim_id: Any,
    version_number: Any,
    certificate_id: Any,
) -> dict[str, str]:
    """Add one exact public-claim read capability to an authenticated workspace session.

    This helper is for internal PTL verification only. It requires an existing
    human user/workspace context for the same workspace, rejects API-client
    identities and every unrelated bootstrap/elevated scope, and retains the
    authenticated context while adding the exact claim/version/certificate
    locator. It does not authorize access by itself; the caller must already
    have passed the workspace and PTL artifact-read policy.
    """
    if _ACTIVE_WORKSPACE_RLS_SCOPE.get() is not None:
        raise RuntimeError("AUTHORIZED_PUBLIC_VERIFICATION_SCOPE_CANNOT_OVERLAP_ACTIVE_REPOSITORY_SCOPE")

    values = context_values(session)
    expected_workspace_id = _positive_id(workspace_id, "workspace_id")
    if not values.get("user_id"):
        raise RuntimeError("AUTHORIZED_PUBLIC_VERIFICATION_SCOPE_REQUIRES_HUMAN_USER")
    if values.get("workspace_id") != expected_workspace_id:
        raise RuntimeError("AUTHORIZED_PUBLIC_VERIFICATION_SCOPE_WORKSPACE_MISMATCH")
    if values.get("api_client_id"):
        raise RuntimeError("AUTHORIZED_PUBLIC_VERIFICATION_SCOPE_REJECTS_API_CLIENT_IDENTITY")

    allowed = {"user_id", "workspace_id"}
    unrelated = {key: value for key, value in values.items() if key not in allowed and value}
    if unrelated:
        raise RuntimeError("AUTHORIZED_PUBLIC_VERIFICATION_SCOPE_REJECTS_UNRELATED_RLS_CONTEXT")

    return set_rls_context(
        session,
        public_verification_workspace_id=workspace_id,
        public_verification_claim_id=claim_id,
        public_verification_version_number=version_number,
        public_verification_certificate_id=certificate_id,
    )


def set_rls_context(
    session: Session,
    *,
    user_id: Any = _UNSET,
    workspace_id: Any = _UNSET,
    public_verification_workspace_id: Any = _UNSET,
    public_verification_claim_id: Any = _UNSET,
    public_verification_version_number: Any = _UNSET,
    public_verification_certificate_id: Any = _UNSET,
    session_token_hash: Any = _UNSET,
    auth_email: Any = _UNSET,
    email_verification_token_hash: Any = _UNSET,
    password_reset_token_hash: Any = _UNSET,
    auth_challenge_token_hash: Any = _UNSET,
    auth_throttle_email_key_hash: Any = _UNSET,
    auth_throttle_ip_key_hash: Any = _UNSET,
    api_client_credential_hash: Any = _UNSET,
    api_client_id: Any = _UNSET,
    provider_connector_id: Any = _UNSET,
    provider_connector_pairing_challenge_hash: Any = _UNSET,
    provider_connector_credential_token_hash: Any = _UNSET,
    ti_workspace_projection_worker_id: Any = _UNSET,
    ti_workspace_projection_lease_token: Any = _UNSET,
    platform_user_directory: Any = _UNSET,
    platform_owner_directory: Any = _UNSET,
    platform_audit_access: Any = _UNSET,
    market_environment_state_write: Any = _UNSET,
    iean_invitation_token_hash: Any = _UNSET,
    iean_session_token_hash: Any = _UNSET,
    iean_invitation_id: Any = _UNSET,
    iean_session_id: Any = _UNSET,
    iean_request_id: Any = _UNSET,
    iean_participant_id: Any = _UNSET,
    feedback_platform_access: Any = _UNSET,
    feedback_record_manage: Any = _UNSET,
    feedback_investigate_access: Any = _UNSET,
    feedback_respond_access: Any = _UNSET,
    feedback_security_access: Any = _UNSET,
    feedback_access_manage: Any = _UNSET,
    feedback_access_bootstrap: Any = _UNSET,
    feedback_shared_read: Any = _UNSET,
    feedback_attachment_scan_access: Any = _UNSET,
    feedback_attachment_purge_access: Any = _UNSET,
) -> dict[str, str]:
    """Merge validated context values and apply them to the active transaction.

    Passing None explicitly clears a setting. Omitted settings preserve their
    previous values so a verified user/workspace can survive COMMIT cycles.
    """
    current = context_values(session)
    validators = {
        "user_id": lambda v: _positive_id(v, "user_id"),
        "workspace_id": lambda v: _positive_id(v, "workspace_id"),
        "public_verification_workspace_id": lambda v: _positive_id(v, "public_verification_workspace_id"),
        "public_verification_claim_id": lambda v: _positive_id(v, "public_verification_claim_id"),
        "public_verification_version_number": lambda v: _positive_id(v, "public_verification_version_number"),
        "public_verification_certificate_id": _tvs_certificate_id,
        "session_token_hash": lambda v: _sha256_hex(v, "session_token_hash"),
        "auth_email": _normalized_email,
        "email_verification_token_hash": lambda v: _sha256_hex(v, "email_verification_token_hash"),
        "password_reset_token_hash": lambda v: _sha256_hex(v, "password_reset_token_hash"),
        "auth_challenge_token_hash": lambda v: _sha256_hex(v, "auth_challenge_token_hash"),
        "auth_throttle_email_key_hash": lambda v: _sha256_hex(v, "auth_throttle_email_key_hash"),
        "auth_throttle_ip_key_hash": lambda v: _sha256_hex(v, "auth_throttle_ip_key_hash"),
        "api_client_credential_hash": lambda v: _sha256_hex(v, "api_client_credential_hash"),
        "api_client_id": lambda v: _uuid_id(v, "api_client_id"),
        # Set only after the connector-token verification SQL function returns
        # the connector's authoritative workspace and identity.
        "provider_connector_id": lambda v: _uuid_id(v, "provider_connector_id"),
        "provider_connector_pairing_challenge_hash": lambda v: _sha256_hex(v, "provider_connector_pairing_challenge_hash"),
        "provider_connector_credential_token_hash": lambda v: _sha256_hex(v, "provider_connector_credential_token_hash"),
        "ti_workspace_projection_worker_id": lambda v: _scope_id(v, "ti_workspace_projection_worker_id"),
        "ti_workspace_projection_lease_token": lambda v: _uuid_id(v, "ti_workspace_projection_lease_token"),
        "platform_user_directory": lambda v: "true" if bool(v) else "",
        "platform_owner_directory": lambda v: "true" if bool(v) else "",
        "platform_audit_access": lambda v: "true" if bool(v) else "",
        "market_environment_state_write": lambda v: "true" if bool(v) else "",
        "iean_invitation_token_hash": lambda v: _sha256_hex(v, "iean_invitation_token_hash"),
        "iean_session_token_hash": lambda v: _sha256_hex(v, "iean_session_token_hash"),
        "iean_invitation_id": lambda v: _scope_id(v, "iean_invitation_id"),
        "iean_session_id": lambda v: _scope_id(v, "iean_session_id"),
        "iean_request_id": lambda v: _scope_id(v, "iean_request_id"),
        "iean_participant_id": lambda v: _scope_id(v, "iean_participant_id"),
        "feedback_platform_access": lambda v: "true" if bool(v) else "",
        "feedback_record_manage": lambda v: "true" if bool(v) else "",
        "feedback_investigate_access": lambda v: "true" if bool(v) else "",
        "feedback_respond_access": lambda v: "true" if bool(v) else "",
        "feedback_security_access": lambda v: "true" if bool(v) else "",
        "feedback_access_manage": lambda v: "true" if bool(v) else "",
        "feedback_access_bootstrap": lambda v: "true" if bool(v) else "",
        "feedback_shared_read": lambda v: "true" if bool(v) else "",
        "feedback_attachment_scan_access": lambda v: "true" if bool(v) else "",
        "feedback_attachment_purge_access": lambda v: "true" if bool(v) else "",
    }
    supplied = {
        "user_id": user_id,
        "workspace_id": workspace_id,
        "public_verification_workspace_id": public_verification_workspace_id,
        "public_verification_claim_id": public_verification_claim_id,
        "public_verification_version_number": public_verification_version_number,
        "public_verification_certificate_id": public_verification_certificate_id,
        "session_token_hash": session_token_hash,
        "auth_email": auth_email,
        "email_verification_token_hash": email_verification_token_hash,
        "password_reset_token_hash": password_reset_token_hash,
        "auth_challenge_token_hash": auth_challenge_token_hash,
        "auth_throttle_email_key_hash": auth_throttle_email_key_hash,
        "auth_throttle_ip_key_hash": auth_throttle_ip_key_hash,
        "api_client_credential_hash": api_client_credential_hash,
        "api_client_id": api_client_id,
        "provider_connector_id": provider_connector_id,
        "provider_connector_pairing_challenge_hash": provider_connector_pairing_challenge_hash,
        "provider_connector_credential_token_hash": provider_connector_credential_token_hash,
        "ti_workspace_projection_worker_id": ti_workspace_projection_worker_id,
        "ti_workspace_projection_lease_token": ti_workspace_projection_lease_token,
        "platform_user_directory": platform_user_directory,
        "platform_owner_directory": platform_owner_directory,
        "platform_audit_access": platform_audit_access,
        "market_environment_state_write": market_environment_state_write,
        "iean_invitation_token_hash": iean_invitation_token_hash,
        "iean_session_token_hash": iean_session_token_hash,
        "iean_invitation_id": iean_invitation_id,
        "iean_session_id": iean_session_id,
        "iean_request_id": iean_request_id,
        "iean_participant_id": iean_participant_id,
        "feedback_platform_access": feedback_platform_access,
        "feedback_record_manage": feedback_record_manage,
        "feedback_investigate_access": feedback_investigate_access,
        "feedback_respond_access": feedback_respond_access,
        "feedback_security_access": feedback_security_access,
        "feedback_access_manage": feedback_access_manage,
        "feedback_access_bootstrap": feedback_access_bootstrap,
        "feedback_shared_read": feedback_shared_read,
        "feedback_attachment_scan_access": feedback_attachment_scan_access,
        "feedback_attachment_purge_access": feedback_attachment_purge_access,
    }
    for key, value in supplied.items():
        if value is _UNSET:
            continue
        current[key] = "" if value is None else validators[key](value)

    session.info[RLS_CONTEXT_INFO_KEY] = dict(current)
    context_revision = int(session.info.get(_RLS_CONTEXT_REVISION_INFO_KEY, 0)) + 1
    session.info[_RLS_CONTEXT_REVISION_INFO_KEY] = context_revision
    bind = session.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) == "postgresql":
        # Acquiring the connection starts the outer transaction when necessary.
        # Its after_begin hook applies this just-written context and records the
        # revision. If the transaction already has a connection, the hook will
        # not run, so apply the updated context explicitly exactly once.
        connection_factory = getattr(session, "connection", None)
        if not callable(connection_factory):
            # Preserve the original execute() contract for lightweight
            # test doubles/adapters without SQLAlchemy's connection API.
            session.execute(_SET_CONTEXT_SQL, current)
            return dict(current)
        connection = connection_factory()
        transaction = session.get_transaction()
        transaction_key = id(transaction) if transaction is not None else None
        if (
            transaction_key is None
            or session.info.get(_RLS_CONTEXT_APPLIED_TRANSACTION_INFO_KEY) != transaction_key
            or session.info.get(_RLS_CONTEXT_APPLIED_REVISION_INFO_KEY) != context_revision
        ):
            connection.execute(_SET_CONTEXT_SQL, current)
            session.info[_RLS_CONTEXT_APPLIED_TRANSACTION_INFO_KEY] = transaction_key
            session.info[_RLS_CONTEXT_APPLIED_REVISION_INFO_KEY] = context_revision
    return dict(current)


def set_rls_market_environment_state_write_context(session: Session, enabled: bool = True) -> dict[str, str]:
    """Authorize a single authenticated API operation to mutate global ME state snapshots.

    This flag is set only after the route has performed its workspace/platform authorization.
    It is transaction-local in PostgreSQL and is discarded when the session closes.
    """
    return set_rls_context(session, market_environment_state_write=bool(enabled))


def set_rls_account_security_audit_context(
    session: Session,
    enabled: bool = True,
) -> str:
    """Temporarily authorize one account-security audit INSERT.

    This flag is deliberately not stored in persistent ORM session metadata and is not included
    in the automatic RLS context reapplication. The caller must clear it
    before commit. A rollback also clears this transaction-local setting.
    """
    bind = session.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return ""

    if enabled:
        current = context_values(session)
        if current.get("workspace_id"):
            raise RuntimeError(
                "Account-security audit scope cannot be enabled in a workspace context"
            )
        if current.get("platform_audit_access") == "true":
            raise RuntimeError(
                "Account-security audit scope cannot overlap platform audit access"
            )

    value = "true" if enabled else ""
    session.execute(
        text("SELECT set_config('ttl.account_security_audit_access', :value, true)"),
        {"value": value},
    )
    return value


def _clear_bootstrap_kwargs() -> dict[str, Any]:
    return {
        "auth_email": None,
        "email_verification_token_hash": None,
        "password_reset_token_hash": None,
        "auth_challenge_token_hash": None,
        "auth_throttle_email_key_hash": None,
        "auth_throttle_ip_key_hash": None,
        "api_client_credential_hash": None,
        "api_client_id": None,
        "provider_connector_id": None,
        "provider_connector_pairing_challenge_hash": None,
        "provider_connector_credential_token_hash": None,
    }


def _clear_iean_context_kwargs() -> dict[str, Any]:
    return {
        "iean_invitation_token_hash": None,
        "iean_session_token_hash": None,
        "iean_invitation_id": None,
        "iean_session_id": None,
        "iean_request_id": None,
        "iean_participant_id": None,
    }


def set_rls_user_context(session: Session, user_id: int, *, session_token_hash: Any = _UNSET) -> dict[str, str]:
    """Promote to a verified user; clear bootstrap lookups but retain session hash."""
    kwargs: dict[str, Any] = {
        "user_id": user_id,
        "workspace_id": None,
        "platform_user_directory": None,
        "platform_owner_directory": None,
        "platform_audit_access": None,
        "feedback_access_audit": None,
        **_clear_bootstrap_kwargs(),
        **_clear_iean_context_kwargs(),
    }
    if session_token_hash is not _UNSET:
        kwargs["session_token_hash"] = session_token_hash
    return set_rls_context(session, **kwargs)


def set_rls_session_token_context(session: Session, token_hash: str) -> dict[str, str]:
    """Set the one-row browser-session bootstrap scope before user resolution."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=token_hash,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        feedback_access_audit=None,
        **_clear_bootstrap_kwargs(),
        **_clear_iean_context_kwargs(),
    )


def set_rls_auth_email_context(session: Session, email: str) -> dict[str, str]:
    """Permit only a matching normalized-email bootstrap lookup in users."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=email,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        **_clear_iean_context_kwargs(),
    )


def set_rls_email_verification_context(session: Session, token_hash: str) -> dict[str, str]:
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=token_hash,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_iean_context_kwargs(),
    )


def set_rls_password_reset_context(session: Session, token_hash: str) -> dict[str, str]:
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=token_hash,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_iean_context_kwargs(),
    )


def set_rls_auth_challenge_context(session: Session, token_hash: str) -> dict[str, str]:
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=token_hash,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_iean_context_kwargs(),
    )


def set_rls_auth_throttle_context(session: Session, key_hashes: Iterable[str]) -> dict[str, str]:
    keys = list(key_hashes)
    if len(keys) > 2:
        raise ValueError("auth throttle context accepts at most an email and IP key hash")
    email_key = keys[0] if keys else None
    ip_key = keys[1] if len(keys) > 1 else None
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=email_key,
        auth_throttle_ip_key_hash=ip_key,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_iean_context_kwargs(),
    )



def set_rls_feedback_context(
    session: Session,
    *,
    platform_access: bool = False,
    record_manage: bool = False,
    investigate_access: bool = False,
    respond_access: bool = False,
    security_access: bool = False,
    access_manage: bool = False,
    access_bootstrap: bool = False,
    shared_read: bool = False,
    attachment_scan_access: bool = False,
    attachment_purge_access: bool = False,
) -> dict[str, str]:
    """Set request-local Feedback Centre RLS context after server authorization.

    This helper does not authenticate or authorize. Callers must first resolve
    an authenticated user and, for platform flags, verify the matching active
    ttl_feedback_platform_access_grants_v1 row. It must never be driven by
    request-body/query values. PostgreSQL receives the values with
    transaction-local set_config(..., true); the session hook reapplies them
    only for this request-bound SQLAlchemy Session.
    """
    values = context_values(session)
    if not values.get("user_id"):
        raise RuntimeError("FEEDBACK_RLS_CONTEXT_REQUIRES_VERIFIED_USER")
    if values.get("api_client_id"):
        raise RuntimeError("FEEDBACK_RLS_CONTEXT_REQUIRES_INTERNAL_USER")
    if record_manage and not platform_access:
        raise RuntimeError("FEEDBACK_RECORD_MANAGE_REQUIRES_PLATFORM_CONTEXT")
    if investigate_access and not platform_access:
        raise RuntimeError("FEEDBACK_INVESTIGATE_ACCESS_REQUIRES_PLATFORM_CONTEXT")
    if respond_access and not platform_access:
        raise RuntimeError("FEEDBACK_RESPOND_ACCESS_REQUIRES_PLATFORM_CONTEXT")
    if security_access and not platform_access:
        raise RuntimeError("FEEDBACK_SECURITY_CONTEXT_REQUIRES_PLATFORM_CONTEXT")
    if access_manage and not platform_access:
        raise RuntimeError("FEEDBACK_ACCESS_MANAGE_REQUIRES_PLATFORM_CONTEXT")
    if access_bootstrap and not platform_access:
        raise RuntimeError("FEEDBACK_ACCESS_BOOTSTRAP_REQUIRES_PLATFORM_CONTEXT")
    if access_manage and access_bootstrap:
        raise RuntimeError("FEEDBACK_ACCESS_MANAGER_AND_BOOTSTRAP_SCOPES_ARE_MUTUALLY_EXCLUSIVE")
    if shared_read and not values.get("workspace_id"):
        raise RuntimeError("FEEDBACK_SHARED_READ_REQUIRES_VERIFIED_WORKSPACE")
    if attachment_scan_access and not values.get("workspace_id"):
        raise RuntimeError("FEEDBACK_ATTACHMENT_SCAN_REQUIRES_VERIFIED_WORKSPACE")
    if attachment_purge_access and not (platform_access and record_manage):
        raise RuntimeError("FEEDBACK_ATTACHMENT_PURGE_REQUIRES_PLATFORM_MANAGE_CONTEXT")
    if attachment_purge_access and attachment_scan_access:
        raise RuntimeError("FEEDBACK_ATTACHMENT_PURGE_AND_SCAN_SCOPES_ARE_MUTUALLY_EXCLUSIVE")
    return set_rls_context(
        session,
        feedback_platform_access=platform_access,
        feedback_record_manage=record_manage,
        feedback_investigate_access=investigate_access,
        feedback_respond_access=respond_access,
        feedback_security_access=security_access,
        feedback_access_manage=access_manage,
        feedback_access_bootstrap=access_bootstrap,
        feedback_shared_read=shared_read,
        feedback_attachment_scan_access=attachment_scan_access,
        feedback_attachment_purge_access=attachment_purge_access,
    )

def set_rls_feedback_access_audit_context(
    session: Session,
    enabled: bool = True,
) -> str:
    """Temporarily enable only the allow-listed TTL staff-access audit INSERT.

    Unlike general RLS context, this one-shot flag is deliberately not stored in
    Session.info and is never reapplied by the after-begin hook. Callers must
    clear it after the audit INSERT; rollback also clears the transaction-local
    setting automatically.
    """
    bind = session.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return ""

    if enabled:
        values = context_values(session)
        if not values.get("user_id"):
            raise RuntimeError("FEEDBACK_ACCESS_AUDIT_REQUIRES_VERIFIED_USER")
        if values.get("api_client_id"):
            raise RuntimeError("FEEDBACK_ACCESS_AUDIT_REQUIRES_INTERNAL_USER")
        if values.get("workspace_id"):
            raise RuntimeError("FEEDBACK_ACCESS_AUDIT_REQUIRES_PLATFORM_CONTEXT")
        if values.get("platform_audit_access") == "true":
            raise RuntimeError("FEEDBACK_ACCESS_AUDIT_CANNOT_OVERLAP_PLATFORM_OWNER_AUDIT")

    value = "true" if enabled else ""
    session.execute(
        text("SELECT set_config('ttl.feedback_access_audit', :value, true)"),
        {"value": value},
    )
    return value


_FEEDBACK_PLATFORM_AUDIT_EVENT_TYPES = frozenset({
    "FEEDBACK_TRIAGED",
    "FEEDBACK_ASSIGNED",
    "FEEDBACK_INTERNAL_NOTE_ADDED",
    "FEEDBACK_CUSTOMER_RESPONSE_SENT",
    "FEEDBACK_DECISION_RECORDED",
    "FEEDBACK_STATUS_CHANGED",
    "FEEDBACK_AI_ASSESSMENT_CREATED",
    "FEEDBACK_AI_ASSESSMENT_REVIEWED",
    "FEEDBACK_IMPROVEMENT_LINK_CREATED",
    "FEEDBACK_IMPROVEMENT_LINK_RETIRED",
})


def set_rls_feedback_platform_audit_context(
    session: Session,
    *,
    event_type: str,
    enabled: bool = True,
) -> str:
    """Temporarily permit one allow-listed Feedback Operations PLATFORM audit INSERT.

    The general platform-audit policy is intentionally broader and reserved for
    platform-owner operations. Feedback staff instead receive this one-shot
    bridge only after the request has verified the Feedback Centre grant and
    established the exact operation context. The flag is not stored in
    Session.info, is never reapplied after transaction rollover, and must be
    cleared immediately after the single audit row is flushed.
    """
    normalized_event_type = str(event_type or "").strip().upper()
    if normalized_event_type not in _FEEDBACK_PLATFORM_AUDIT_EVENT_TYPES:
        raise RuntimeError("FEEDBACK_PLATFORM_AUDIT_EVENT_NOT_ALLOWED")

    bind = session.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return ""

    if enabled:
        values = context_values(session)
        if not values.get("user_id"):
            raise RuntimeError("FEEDBACK_PLATFORM_AUDIT_REQUIRES_VERIFIED_USER")
        if values.get("api_client_id"):
            raise RuntimeError("FEEDBACK_PLATFORM_AUDIT_REQUIRES_INTERNAL_USER")
        if values.get("feedback_platform_access") != "true":
            raise RuntimeError("FEEDBACK_PLATFORM_AUDIT_REQUIRES_FEEDBACK_PLATFORM_GRANT")
        if (
            values.get("feedback_record_manage") != "true"
            and values.get("feedback_investigate_access") != "true"
        ):
            raise RuntimeError("FEEDBACK_PLATFORM_AUDIT_REQUIRES_OPERATION_GRANT")
        if (
            normalized_event_type == "FEEDBACK_CUSTOMER_RESPONSE_SENT"
            and values.get("feedback_respond_access") != "true"
        ):
            raise RuntimeError("FEEDBACK_PLATFORM_AUDIT_REQUIRES_RESPONSE_GRANT")
        if (
            normalized_event_type in {
                "FEEDBACK_AI_ASSESSMENT_CREATED",
                "FEEDBACK_AI_ASSESSMENT_REVIEWED",
                "FEEDBACK_INTERNAL_NOTE_ADDED",
            }
            and values.get("feedback_investigate_access") != "true"
        ):
            raise RuntimeError("FEEDBACK_PLATFORM_AUDIT_REQUIRES_INVESTIGATION_GRANT")
        if values.get("platform_audit_access") == "true":
            raise RuntimeError("FEEDBACK_PLATFORM_AUDIT_CANNOT_OVERLAP_PLATFORM_OWNER_AUDIT")

    value = "true" if enabled else ""
    session.execute(
        text("SELECT set_config('ttl.platform_audit_access', :value, true)"),
        {"value": value},
    )
    return value


def set_rls_platform_user_directory_context(session: Session) -> dict[str, str]:
    """Enable the platform user-directory scope after platform-owner authorization."""
    if not context_values(session).get("user_id"):
        raise RuntimeError("Platform user-directory scope requires a verified user context")
    return set_rls_context(session, platform_user_directory=True, platform_owner_directory=None, platform_audit_access=None)


def set_rls_platform_owner_directory_context(session: Session) -> dict[str, str]:
    """Enable the read-only platform-owner directory after full owner authorization."""
    current = context_values(session)
    if not current.get("user_id") or current.get("platform_user_directory") != "true":
        raise RuntimeError("Platform owner directory requires a verified platform-owner context")
    return set_rls_context(session, platform_owner_directory=True, platform_audit_access=None)


def set_rls_platform_audit_context(
    session: Session,
    enabled: bool = True,
) -> str:
    """Temporarily enable event-scoped owner-console audit reads.

    This flag is deliberately not stored in Session.info and is never
    reapplied by the after-begin hook. Callers must clear it after the
    audit read or insert; rollback also clears the transaction-local value.
    """
    bind = session.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return ""

    if enabled:
        current = context_values(session)
        if not current.get("user_id"):
            raise RuntimeError("PLATFORM_OWNER_AUDIT_REQUIRES_VERIFIED_USER")
        if current.get("api_client_id"):
            raise RuntimeError("PLATFORM_OWNER_AUDIT_REQUIRES_INTERNAL_USER")
        if current.get("platform_user_directory") != "true":
            raise RuntimeError("PLATFORM_OWNER_AUDIT_REQUIRES_USER_DIRECTORY_SCOPE")
        if current.get("platform_owner_directory") != "true":
            raise RuntimeError("PLATFORM_OWNER_AUDIT_REQUIRES_OWNER_DIRECTORY_SCOPE")

    value = "true" if enabled else ""
    session.execute(
        text("SELECT set_config('ttl.platform_audit_access', :value, true)"),
        {"value": value},
    )
    return value

def set_rls_platform_owner_audit_read_context(
    session: Session,
    enabled: bool = True,
) -> str:
    """Temporarily grant only the event-scoped owner-console audit SELECT policy.

    This is a distinct transaction-local flag. It is not stored in Session.info
    and does not activate the broader platform-audit INSERT policy.
    """
    bind = session.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return ""

    if enabled:
        current = context_values(session)
        if not current.get("user_id"):
            raise RuntimeError("PLATFORM_OWNER_AUDIT_READ_REQUIRES_VERIFIED_USER")
        if current.get("api_client_id"):
            raise RuntimeError("PLATFORM_OWNER_AUDIT_READ_REQUIRES_INTERNAL_USER")
        if current.get("platform_user_directory") != "true":
            raise RuntimeError("PLATFORM_OWNER_AUDIT_READ_REQUIRES_USER_DIRECTORY_SCOPE")
        if current.get("platform_owner_directory") != "true":
            raise RuntimeError("PLATFORM_OWNER_AUDIT_READ_REQUIRES_OWNER_DIRECTORY_SCOPE")

    value = "true" if enabled else ""
    session.execute(
        text("SELECT set_config('ttl.platform_owner_audit_read', :value, true)"),
        {"value": value},
    )
    return value


def set_rls_workspace_context(session: Session, user_id: int, workspace_id: int) -> dict[str, str]:
    """Set workspace only after caller has verified the user's membership."""
    return set_rls_context(
        session,
        user_id=user_id,
        workspace_id=workspace_id,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_bootstrap_kwargs(),
        **_clear_iean_context_kwargs(),
    )


def set_rls_api_client_credential_context(session: Session, credential_hash: str) -> dict[str, str]:
    """Set a one-row API-client credential bootstrap scope.

    Call only after receiving a bearer credential. RLS policies must bind
    credential-table bootstrap reads to this exact SHA-256 digest. The raw
    credential is never placed in a GUC or persisted.
    """
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        public_verification_workspace_id=None,
        public_verification_claim_id=None,
        public_verification_version_number=None,
        public_verification_certificate_id=None,
        session_token_hash=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        api_client_credential_hash=credential_hash,
        api_client_id=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        market_environment_state_write=None,
        iean_invitation_token_hash=None,
        iean_session_token_hash=None,
        iean_invitation_id=None,
        iean_session_id=None,
        iean_request_id=None,
        iean_participant_id=None,
    )


def set_rls_api_client_workspace_context(
    session: Session, workspace_id: int, api_client_id: Any | None = None
) -> dict[str, str]:
    """Promote an authenticated API client to identity-bound workspace RLS scope.

    API clients are not human users and therefore retain ``ttl.user_id`` as
    NULL. The credential-hash bootstrap scope is cleared before tenant reads.
    When supplied, the canonical API-client UUID is retained in the dedicated
    ``ttl.api_client_id`` context setting for safe repository-scope propagation.
    """
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=workspace_id,
        api_client_id=api_client_id,
        public_verification_workspace_id=None,
        public_verification_claim_id=None,
        public_verification_version_number=None,
        public_verification_certificate_id=None,
        session_token_hash=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        api_client_credential_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        market_environment_state_write=None,
        iean_invitation_token_hash=None,
        iean_session_token_hash=None,
        iean_invitation_id=None,
        iean_session_id=None,
        iean_request_id=None,
        iean_participant_id=None,
    )


def clear_rls_context(session: Session) -> None:
    """Clear in-memory metadata; caller must close/rollback the Session."""
    session.info.pop(RLS_CONTEXT_INFO_KEY, None)


def set_rls_iean_invitation_token_context(session: Session, token_hash: str) -> dict[str, str]:
    """Set an external invitation-token bootstrap scope, never an internal user/workspace scope."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        iean_invitation_token_hash=token_hash,
        iean_session_token_hash=None,
        iean_invitation_id=None,
        iean_session_id=None,
        iean_request_id=None,
        iean_participant_id=None,
    )


def set_rls_iean_session_token_context(session: Session, token_hash: str) -> dict[str, str]:
    """Set a distinct external submission-session token bootstrap scope."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        iean_invitation_token_hash=None,
        iean_session_token_hash=token_hash,
        iean_invitation_id=None,
        iean_session_id=None,
        iean_request_id=None,
        iean_participant_id=None,
    )


def set_rls_iean_invitation_scope(
    session: Session,
    *,
    invitation_id: str,
    request_id: str,
    participant_id: str,
) -> dict[str, str]:
    """Promote a verified invitation token to its exact request/participant chain."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_bootstrap_kwargs(),
        iean_invitation_token_hash=None,
        iean_session_token_hash=None,
        iean_invitation_id=invitation_id,
        iean_session_id=None,
        iean_request_id=request_id,
        iean_participant_id=participant_id,
    )


def set_rls_iean_session_scope(
    session: Session,
    *,
    session_id: str,
    invitation_id: str,
    participant_id: str,
) -> dict[str, str]:
    """Promote a verified session token to its session/invitation/participant chain."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_bootstrap_kwargs(),
        iean_invitation_token_hash=None,
        iean_session_token_hash=None,
        iean_invitation_id=invitation_id,
        iean_session_id=session_id,
        iean_request_id=None,
        iean_participant_id=participant_id,
    )


def set_rls_iean_request_scope(
    session: Session,
    *,
    request_id: str,
    participant_id: str,
) -> dict[str, str]:
    """Bind external access to one verified IEAN request and participant."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_bootstrap_kwargs(),
        iean_invitation_token_hash=None,
        iean_session_token_hash=None,
        iean_request_id=request_id,
        iean_participant_id=participant_id,
    )


def set_provider_connector_pairing_challenge_context(
    session: Session,
    challenge_hash: Any,
) -> dict[str, str]:
    """Bootstrap a single pending connector lookup using an untrusted one-time challenge.

    The database RLS policy matches the digest against one pending, unexpired
    connector row. This does not verify a device signature or grant general
    workspace access; it only allows reading the matching public-key record.
    """
    if any(context_values(session).values()):
        raise RuntimeError("PROVIDER_CONNECTOR_PAIRING_BOOTSTRAP_REQUIRES_EXCLUSIVE_CONTEXT")
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        api_client_id=None,
        provider_connector_id=None,
        provider_connector_pairing_challenge_hash=challenge_hash,
        provider_connector_credential_token_hash=None,
    )


def set_provider_connector_credential_bootstrap_context(
    session: Session,
    credential_token_hash: Any,
) -> dict[str, str]:
    """Bootstrap a single connector lookup using a supplied bearer-token digest.

    The database RLS policy matches only an operational, unexpired connector row.
    The caller must promote the returned exact row identity to connector scope
    before reading or updating any further row.
    """
    if any(context_values(session).values()):
        raise RuntimeError("PROVIDER_CONNECTOR_CREDENTIAL_BOOTSTRAP_REQUIRES_EXCLUSIVE_CONTEXT")
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        api_client_id=None,
        provider_connector_id=None,
        provider_connector_pairing_challenge_hash=None,
        provider_connector_credential_token_hash=credential_token_hash,
    )


def set_verified_provider_connector_rls_context(
    session: Session,
    *,
    workspace_id: Any,
    connector_id: Any,
) -> dict[str, str]:
    """Apply the connector scope only after a DB verifier has authenticated its token.

    Callers must first invoke the security-definer connector credential or pairing
    verifier. The verifier's returned workspace and connector identity must be
    passed unchanged here. This function never authenticates a bearer itself.
    """
    expected_workspace_id = _positive_id(workspace_id, "workspace_id")
    expected_connector_id = _uuid_id(connector_id, "provider_connector_id")
    existing = context_values(session)
    allowed_existing = {
        "workspace_id",
        "provider_connector_id",
        "provider_connector_pairing_challenge_hash",
        "provider_connector_credential_token_hash",
    }
    if any(value for key, value in existing.items() if key not in allowed_existing):
        raise RuntimeError("PROVIDER_CONNECTOR_RLS_SCOPE_REQUIRES_EXCLUSIVE_CONNECTOR_CONTEXT")
    if existing.get("workspace_id") and existing["workspace_id"] != expected_workspace_id:
        raise RuntimeError("PROVIDER_CONNECTOR_RLS_WORKSPACE_CONTEXT_MISMATCH")
    if existing.get("provider_connector_id") and existing["provider_connector_id"] != expected_connector_id:
        raise RuntimeError("PROVIDER_CONNECTOR_RLS_IDENTITY_CONTEXT_MISMATCH")

    return set_rls_context(
        session,
        user_id=None,
        workspace_id=expected_workspace_id,
        api_client_credential_hash=None,
        api_client_id=None,
        provider_connector_id=expected_connector_id,
        provider_connector_pairing_challenge_hash=None,
        provider_connector_credential_token_hash=None,
    )


def set_rls_market_environment_state_write_context(session: Session, enabled: bool = True) -> dict[str, str]:
    """Authorize a single authenticated API operation to mutate global ME state snapshots.

    This flag is set only after the route has performed its workspace/platform authorization.
    It is transaction-local in PostgreSQL and is discarded when the session closes.
    """
    return set_rls_context(session, market_environment_state_write=bool(enabled))


def set_rls_account_security_audit_context(
    session: Session,
    enabled: bool = True,
) -> str:
    """Temporarily authorize one account-security audit INSERT.

    This flag is deliberately not stored in persistent ORM session metadata and is not included
    in the automatic RLS context reapplication. The caller must clear it
    before commit. A rollback also clears this transaction-local setting.
    """
    bind = session.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return ""

    if enabled:
        current = context_values(session)
        if current.get("workspace_id"):
            raise RuntimeError(
                "Account-security audit scope cannot be enabled in a workspace context"
            )
        if current.get("platform_audit_access") == "true":
            raise RuntimeError(
                "Account-security audit scope cannot overlap platform audit access"
            )

    value = "true" if enabled else ""
    session.execute(
        text("SELECT set_config('ttl.account_security_audit_access', :value, true)"),
        {"value": value},
    )
    return value


def _clear_iean_context_kwargs() -> dict[str, Any]:
    return {
        "iean_invitation_token_hash": None,
        "iean_session_token_hash": None,
        "iean_invitation_id": None,
        "iean_session_id": None,
        "iean_request_id": None,
        "iean_participant_id": None,
    }


def set_rls_user_context(session: Session, user_id: int, *, session_token_hash: Any = _UNSET) -> dict[str, str]:
    """Promote to a verified user; clear bootstrap lookups but retain session hash."""
    kwargs: dict[str, Any] = {
        "user_id": user_id,
        "workspace_id": None,
        "platform_user_directory": None,
        "platform_owner_directory": None,
        "platform_audit_access": None,
        **_clear_bootstrap_kwargs(),
        **_clear_iean_context_kwargs(),
    }
    if session_token_hash is not _UNSET:
        kwargs["session_token_hash"] = session_token_hash
    return set_rls_context(session, **kwargs)


def set_rls_session_token_context(session: Session, token_hash: str) -> dict[str, str]:
    """Set the one-row browser-session bootstrap scope before user resolution."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=token_hash,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_bootstrap_kwargs(),
        **_clear_iean_context_kwargs(),
    )


def set_rls_auth_email_context(session: Session, email: str) -> dict[str, str]:
    """Permit only a matching normalized-email bootstrap lookup in users."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=email,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        **_clear_iean_context_kwargs(),
    )


def set_rls_email_verification_context(session: Session, token_hash: str) -> dict[str, str]:
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=token_hash,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_iean_context_kwargs(),
    )


def set_rls_password_reset_context(session: Session, token_hash: str) -> dict[str, str]:
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=token_hash,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_iean_context_kwargs(),
    )


def set_rls_auth_challenge_context(session: Session, token_hash: str) -> dict[str, str]:
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=token_hash,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_iean_context_kwargs(),
    )


def set_rls_auth_throttle_context(session: Session, key_hashes: Iterable[str]) -> dict[str, str]:
    keys = list(key_hashes)
    if len(keys) > 2:
        raise ValueError("auth throttle context accepts at most an email and IP key hash")
    email_key = keys[0] if keys else None
    ip_key = keys[1] if len(keys) > 1 else None
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=email_key,
        auth_throttle_ip_key_hash=ip_key,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_iean_context_kwargs(),
    )


def set_rls_platform_user_directory_context(session: Session) -> dict[str, str]:
    """Enable the platform user-directory scope after platform-owner authorization."""
    if not context_values(session).get("user_id"):
        raise RuntimeError("Platform user-directory scope requires a verified user context")
    return set_rls_context(session, platform_user_directory=True, platform_audit_access=None)


def set_rls_platform_audit_context(
    session: Session,
    enabled: bool = True,
) -> str:
    """Temporarily enable event-scoped owner-console audit reads.

    This flag is deliberately not stored in Session.info and is never
    reapplied by the after-begin hook. Callers must clear it after the
    audit read or insert; rollback also clears the transaction-local value.
    """
    bind = session.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return ""

    if enabled:
        current = context_values(session)
        if not current.get("user_id"):
            raise RuntimeError("PLATFORM_OWNER_AUDIT_REQUIRES_VERIFIED_USER")
        if current.get("api_client_id"):
            raise RuntimeError("PLATFORM_OWNER_AUDIT_REQUIRES_INTERNAL_USER")
        if current.get("platform_user_directory") != "true":
            raise RuntimeError("PLATFORM_OWNER_AUDIT_REQUIRES_USER_DIRECTORY_SCOPE")
        if current.get("platform_owner_directory") != "true":
            raise RuntimeError("PLATFORM_OWNER_AUDIT_REQUIRES_OWNER_DIRECTORY_SCOPE")

    value = "true" if enabled else ""
    session.execute(
        text("SELECT set_config('ttl.platform_audit_access', :value, true)"),
        {"value": value},
    )
    return value

def set_rls_platform_owner_audit_read_context(
    session: Session,
    enabled: bool = True,
) -> str:
    """Temporarily grant only the event-scoped owner-console audit SELECT policy.

    This is a distinct transaction-local flag. It is not stored in Session.info
    and does not activate the broader platform-audit INSERT policy.
    """
    bind = session.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return ""

    if enabled:
        current = context_values(session)
        if not current.get("user_id"):
            raise RuntimeError("PLATFORM_OWNER_AUDIT_READ_REQUIRES_VERIFIED_USER")
        if current.get("api_client_id"):
            raise RuntimeError("PLATFORM_OWNER_AUDIT_READ_REQUIRES_INTERNAL_USER")
        if current.get("platform_user_directory") != "true":
            raise RuntimeError("PLATFORM_OWNER_AUDIT_READ_REQUIRES_USER_DIRECTORY_SCOPE")
        if current.get("platform_owner_directory") != "true":
            raise RuntimeError("PLATFORM_OWNER_AUDIT_READ_REQUIRES_OWNER_DIRECTORY_SCOPE")

    value = "true" if enabled else ""
    session.execute(
        text("SELECT set_config('ttl.platform_owner_audit_read', :value, true)"),
        {"value": value},
    )
    return value


def set_rls_workspace_context(session: Session, user_id: int, workspace_id: int) -> dict[str, str]:
    """Set workspace only after caller has verified the user's membership."""
    return set_rls_context(
        session,
        user_id=user_id,
        workspace_id=workspace_id,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_bootstrap_kwargs(),
        **_clear_iean_context_kwargs(),
    )


def set_rls_api_client_credential_context(session: Session, credential_hash: str) -> dict[str, str]:
    """Set a one-row API-client credential bootstrap scope.

    Call only after receiving a bearer credential. RLS policies must bind
    credential-table bootstrap reads to this exact SHA-256 digest. The raw
    credential is never placed in a GUC or persisted.
    """
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        public_verification_workspace_id=None,
        public_verification_claim_id=None,
        public_verification_version_number=None,
        public_verification_certificate_id=None,
        session_token_hash=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        api_client_credential_hash=credential_hash,
        api_client_id=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        market_environment_state_write=None,
        iean_invitation_token_hash=None,
        iean_session_token_hash=None,
        iean_invitation_id=None,
        iean_session_id=None,
        iean_request_id=None,
        iean_participant_id=None,
    )


def set_rls_api_client_workspace_context(
    session: Session, workspace_id: int, api_client_id: Any | None = None
) -> dict[str, str]:
    """Promote an authenticated API client to identity-bound workspace RLS scope.

    API clients are not human users and therefore retain ``ttl.user_id`` as
    NULL. The credential-hash bootstrap scope is cleared before tenant reads.
    When supplied, the canonical API-client UUID is retained in the dedicated
    ``ttl.api_client_id`` context setting for safe repository-scope propagation.
    """
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=workspace_id,
        api_client_id=api_client_id,
        public_verification_workspace_id=None,
        public_verification_claim_id=None,
        public_verification_version_number=None,
        public_verification_certificate_id=None,
        session_token_hash=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        api_client_credential_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        market_environment_state_write=None,
        iean_invitation_token_hash=None,
        iean_session_token_hash=None,
        iean_invitation_id=None,
        iean_session_id=None,
        iean_request_id=None,
        iean_participant_id=None,
    )


def clear_rls_context(session: Session) -> None:
    """Clear in-memory metadata; caller must close/rollback the Session."""
    session.info.pop(RLS_CONTEXT_INFO_KEY, None)


def set_rls_iean_invitation_token_context(session: Session, token_hash: str) -> dict[str, str]:
    """Set an external invitation-token bootstrap scope, never an internal user/workspace scope."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        iean_invitation_token_hash=token_hash,
        iean_session_token_hash=None,
        iean_invitation_id=None,
        iean_session_id=None,
        iean_request_id=None,
        iean_participant_id=None,
    )


def set_rls_iean_session_token_context(session: Session, token_hash: str) -> dict[str, str]:
    """Set a distinct external submission-session token bootstrap scope."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        api_client_credential_hash=None,
        api_client_id=None,
        auth_email=None,
        email_verification_token_hash=None,
        password_reset_token_hash=None,
        auth_challenge_token_hash=None,
        auth_throttle_email_key_hash=None,
        auth_throttle_ip_key_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        iean_invitation_token_hash=None,
        iean_session_token_hash=token_hash,
        iean_invitation_id=None,
        iean_session_id=None,
        iean_request_id=None,
        iean_participant_id=None,
    )


def set_rls_iean_invitation_scope(
    session: Session,
    *,
    invitation_id: str,
    request_id: str,
    participant_id: str,
) -> dict[str, str]:
    """Promote a verified invitation token to its exact request/participant chain."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_bootstrap_kwargs(),
        iean_invitation_token_hash=None,
        iean_session_token_hash=None,
        iean_invitation_id=invitation_id,
        iean_session_id=None,
        iean_request_id=request_id,
        iean_participant_id=participant_id,
    )


def set_rls_iean_session_scope(
    session: Session,
    *,
    session_id: str,
    invitation_id: str,
    participant_id: str,
) -> dict[str, str]:
    """Promote a verified session token to its session/invitation/participant chain."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_bootstrap_kwargs(),
        iean_invitation_token_hash=None,
        iean_session_token_hash=None,
        iean_invitation_id=invitation_id,
        iean_session_id=session_id,
        iean_request_id=None,
        iean_participant_id=participant_id,
    )


def set_rls_iean_request_scope(
    session: Session,
    *,
    request_id: str,
    participant_id: str,
) -> dict[str, str]:
    """Bind external access to one verified IEAN request and participant."""
    return set_rls_context(
        session,
        user_id=None,
        workspace_id=None,
        session_token_hash=None,
        platform_user_directory=None,
        platform_owner_directory=None,
        platform_audit_access=None,
        **_clear_bootstrap_kwargs(),
        iean_invitation_token_hash=None,
        iean_session_token_hash=None,
        iean_request_id=request_id,
        iean_participant_id=participant_id,
    )
