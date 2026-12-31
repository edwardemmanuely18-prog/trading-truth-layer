import gc
from typing import Any, Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rls_context import set_rls_user_context, set_rls_workspace_context, set_rls_platform_user_directory_context
from app.services.workspace_lifecycle_v2.access_gate import assert_workspace_operational
from app.core.security import decode_access_token
from app.models.user import User
from app.models.workspace_membership import WorkspaceMembership
from app.services.authentication_v2.sessions import (
    load_browser_session,
    session_cookie_name,
)
from app.services.authentication_v2.mfa import user_requires_mfa
from app.services.claim_operations_v2 import (
    ClaimOperationsService,
    InMemoryCanonicalAuthoringContractCache,
    InMemoryCanonicalClaimCache,
    InMemoryCanonicalSnapshotCache,
    SQLAlchemyUCSApplicationPersistence,
)

bearer_scheme = HTTPBearer(auto_error=False)


def _request_mfa_required(request: Request, db: Session, user: User) -> bool:
    """Resolve the MFA requirement once within this authenticated request.

    Only the boolean policy result is retained on Request.state. It is never
    shared across requests, users, workspaces, or application workers.
    """
    normalized_user_id = int(user.id)
    cached = getattr(request.state, "ttl_mfa_required", None)
    cached_user_id = getattr(request.state, "ttl_mfa_requirement_user_id", None)
    if isinstance(cached, bool) and cached_user_id == normalized_user_id:
        return cached

    from app.services.dashboard_v2.diagnostics import timed_stage

    with timed_stage("authentication.mfa_requirement"):
        # Preserve the canonical identity-bound call used by the legacy auth contract.
        required = bool(user_requires_mfa(db, user.id))
    request.state.ttl_mfa_requirement_user_id = normalized_user_id
    request.state.ttl_mfa_required = required
    return required


def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    from app.services.dashboard_v2.diagnostics import timed_stage

    # Browser identity is established only by an opaque, server-managed cookie.
    raw_session_token = request.cookies.get(session_cookie_name())
    if raw_session_token:
        with timed_stage("authentication.browser_session_lookup"):
            session_row = load_browser_session(db, raw_session_token, touch=True)
        if session_row is not None:
            # load_browser_session establishes the session-token lookup scope;
            # now promote it to the authenticated user scope before loading
            # the user row or touching user-owned records.
            set_rls_user_context(db, session_row.user_id)
            with timed_stage("authentication.user_lookup"):
                user = db.query(User).filter(User.id == session_row.user_id).first()
            if user is not None and user.email_verified is True:
                mfa_verified = session_row.mfa_verified_at is not None
                # Enforce privileged MFA at the identity boundary as well as the
                # V2 capability boundary, so legacy protected routes cannot bypass it.
                mfa_required = _request_mfa_required(request, db, user)
                if mfa_required and not mfa_verified:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={
                            "code": "mfa_required",
                            "message": "Multi-factor authentication is required for this account.",
                        },
                    )
                request.state.ttl_auth_type = "browser_session"
                request.state.ttl_auth_session_id = session_row.id
                request.state.ttl_session_mfa_verified = mfa_verified
                return user

    # Bearer JWTs are retained only for server-minted service/test integrations.
    # The browser login route no longer issues bearer tokens.
    if credentials and credentials.credentials:
        try:
            payload = decode_access_token(credentials.credentials)
            if payload.get("auth_type") != "service":
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Bearer authentication is reserved for service clients.",
                )
            subject = payload.get("sub")
            if not subject:
                raise HTTPException(status_code=401, detail="Invalid access token")
            parsed_user_id = int(subject)
            # Service JWT signature/version are verified before establishing
            # the request-local database principal.
            set_rls_user_context(db, parsed_user_id, session_token_hash=None)
            user = db.query(User).filter(User.id == parsed_user_id).first()
            if user is None or user.email_verified is not True:
                raise HTTPException(status_code=401, detail="Authenticated user is unavailable")
            token_version = int(payload.get("auth_version", 1))
            current_version = int(getattr(user, "auth_version", 1) or 1)
            if token_version != current_version:
                raise HTTPException(status_code=401, detail="Service token has been revoked")
            request.state.ttl_auth_type = "service"
            request.state.ttl_auth_session_id = None
            request.state.ttl_session_mfa_verified = True
            return user
        except (JWTError, ValueError, TypeError):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired access token",
            )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
    )


def get_workspace_membership(workspace_id: int, current_user: User, db: Session) -> WorkspaceMembership:
    from app.services.dashboard_v2.diagnostics import timed_stage

    with timed_stage("authorization.legacy.membership_query"):
        membership = (
            db.query(WorkspaceMembership)
            .filter(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == current_user.id,
            )
            .first()
        )
    if not membership:
        raise HTTPException(status_code=403, detail="User is not a member of this workspace")

    # Workspace context is established only after the membership row has been
    # successfully resolved for the authenticated user.
    with timed_stage("authorization.legacy.rls_context_establishment"):
        set_rls_workspace_context(db, current_user.id, workspace_id)
    with timed_stage("authorization.legacy.workspace_operational_gate"):
        assert_workspace_operational(db, workspace_id)
    return membership


def require_workspace_member(workspace_id: int, current_user: User, db: Session) -> WorkspaceMembership:
    return get_workspace_membership(workspace_id, current_user, db)


def require_workspace_operator_or_owner(workspace_id: int, current_user: User, db: Session) -> WorkspaceMembership:
    membership = get_workspace_membership(workspace_id, current_user, db)
    if membership.role not in {"owner", "operator"}:
        raise HTTPException(status_code=403, detail="Operator or owner role required for this workspace")
    return membership


def require_workspace_owner(workspace_id: int, current_user: User, db: Session) -> WorkspaceMembership:
    membership = get_workspace_membership(workspace_id, current_user, db)
    if membership.role != "owner":
        raise HTTPException(status_code=403, detail="Owner role required for this workspace")
    return membership


def require_workspace_auditor_operator_or_owner(workspace_id: int, current_user: User, db: Session) -> WorkspaceMembership:
    membership = get_workspace_membership(workspace_id, current_user, db)
    if membership.role not in {"owner", "operator", "auditor"}:
        raise HTTPException(status_code=403, detail="Workspace access role required")
    return membership


def require_platform_owner(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    if current_user.email.lower() != "owner@tradingtruthlayer.com":
        raise HTTPException(status_code=403, detail="Platform owner access required")
    set_rls_platform_user_directory_context(db)
    return current_user


_ucs_claim_cache = InMemoryCanonicalClaimCache()
_ucs_snapshot_cache = InMemoryCanonicalSnapshotCache()
_ucs_authoring_contract_cache = InMemoryCanonicalAuthoringContractCache()


def reclaim_ucs_read_caches_for_memory_pressure() -> dict[str, Any]:
    """Evict disposable process-local read caches, then reclaim free heap pages.

    Canonical claims, immutable revisions, certificates, evidence, and durable
    request rows remain in the database and are never changed here. A cache miss
    after this operation transparently reloads the same canonical data.
    """
    from app.services.claim_operations_v2.memory_telemetry import (
        process_memory_snapshot,
        trim_process_heap,
    )
    from app.services.trust_intelligence_v2.materialized_state_projection import (
        TI_MATERIALIZED_STATE_PAYLOAD_CACHE,
    )
    from app.services.trust_intelligence_v2.workspace_inventory_cache import (
        WORKSPACE_CLAIM_DIRECTORY_CACHE,
        WORKSPACE_CLAIM_INVENTORY_CACHE,
    )

    memory_before = process_memory_snapshot()
    removed = {
        "canonical_claim_entries": _ucs_claim_cache.clear(),
        "canonical_snapshot_entries": _ucs_snapshot_cache.clear(),
        "authoring_contract_entries": _ucs_authoring_contract_cache.clear(),
    }
    ti_before = TI_MATERIALIZED_STATE_PAYLOAD_CACHE.stats()
    TI_MATERIALIZED_STATE_PAYLOAD_CACHE.clear(reset_stats=False)
    removed["ti_payload_cache_entries"] = int(ti_before.get("entries", 0))
    removed["ti_payload_cache_bytes"] = int(ti_before.get("bytes", 0))
    inventory_before = WORKSPACE_CLAIM_INVENTORY_CACHE.stats()
    directory_before = WORKSPACE_CLAIM_DIRECTORY_CACHE.stats()
    WORKSPACE_CLAIM_INVENTORY_CACHE.clear()
    WORKSPACE_CLAIM_DIRECTORY_CACHE.clear()
    removed["workspace_inventory_cache_entries"] = int(inventory_before.get("entries", 0))
    removed["workspace_directory_cache_entries"] = int(directory_before.get("entries", 0))

    collected_objects = gc.collect()
    heap_trim_result = trim_process_heap()
    memory_after = process_memory_snapshot()
    return {
        "memory_before": memory_before,
        "memory_after": memory_after,
        "removed_cache_entries": removed,
        "gc_collected_objects": int(collected_objects),
        "heap_trim_result": heap_trim_result,
        "cache_policy": {
            "claim_max_entries": _ucs_claim_cache.max_entries,
            "snapshot_max_entries": _ucs_snapshot_cache.max_entries,
            "authoring_contract_max_entries": _ucs_authoring_contract_cache.max_entries,
        },
    }


def get_ucs_service(db: Session = Depends(get_db)) -> ClaimOperationsService:
    return ClaimOperationsService(
        persistence=SQLAlchemyUCSApplicationPersistence(db),
        claim_cache=_ucs_claim_cache,
        snapshot_cache=_ucs_snapshot_cache,
        authoring_contract_cache=_ucs_authoring_contract_cache,
    )
