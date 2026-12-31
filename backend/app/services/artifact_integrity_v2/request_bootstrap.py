"""Request-scoped bootstrap for shared TTL artifact-integrity producer runtimes.

Production authenticates and authorizes the request through its existing Session.
A separate, verified-scope Artifact Integrity Session owns registry and signing-key
persistence. This module binds both sessions to one request runtime; it does not
authenticate principals, manually set RLS variables, provision keys, choose a
production vendor, or enable the integrity enforcement flag.
"""
from __future__ import annotations

import inspect
import os
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import V2WorkspaceAuthorization, get_v2_workspace_authorization
from app.core.db import get_db
from app.core.rls_context import attach_verified_workspace_rls_context
from .database import (
    ArtifactIntegrityDatabaseUnavailable,
    close_artifact_integrity_session,
    get_artifact_integrity_session,
)
from .integration_mode import ArtifactIntegrityMode
from .key_registry import SqlAlchemySigningKeyDirectory
from .preservation_store import ImmutableBlobStore
from .producer_runtime import (
    ArtifactIntegrityProducerRuntime,
    RUNTIME_SESSION_INFO_KEY,
    bind_artifact_integrity_runtime,
    create_artifact_integrity_producer_runtime,
)
from .signing import Ed25519ManifestSigner


PROVIDER_FACTORY_APP_STATE_ATTR = "ttl_artifact_integrity_provider_factory_v2"
BOOTSTRAP_CONTEXT_SESSION_INFO_KEY = "ttl_artifact_integrity_runtime_bootstrap_context_v2"


class ArtifactIntegrityBootstrapError(RuntimeError):
    """The request cannot safely construct or reuse an integrity runtime."""


@dataclass(frozen=True, slots=True)
class ArtifactIntegrityProviderBundle:
    """Provider material returned by the application-owned provider factory.

    ``immutable_store`` must implement the shared ImmutableBlobStore protocol.
    ``private_key_provider`` must implement ``sign(key_id, canonical_bytes)``.
    It may be None only while the global mode is DISABLED, where the runtime is
    bound solely to read already-shared pointers. The signing key directory is
    always constructed here from the exact request SQLAlchemy Session.
    """

    immutable_store: ImmutableBlobStore
    private_key_provider: Any | None


class ArtifactIntegrityProviderFactory(Protocol):
    def __call__(
        self,
        *,
        session: Session,
        workspace_id: int,
        actor_user_id: int,
        producer: str,
    ) -> ArtifactIntegrityProviderBundle: ...


class _UnavailableSigningProvider:
    """Read-only-mode placeholder; signing cannot succeed through this object."""

    def sign(self, key_id: str, message: bytes) -> bytes:
        raise ArtifactIntegrityBootstrapError(
            "No private-key signing provider is configured while integrity mode is DISABLED"
        )


def _mode() -> ArtifactIntegrityMode:
    raw = os.environ.get("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED").strip().upper()
    try:
        return ArtifactIntegrityMode(raw)
    except ValueError as exc:
        raise ArtifactIntegrityBootstrapError(
            "TTL_ARTIFACT_INTEGRITY_V2_MODE must be DISABLED or ENFORCE"
        ) from exc


def _legacy_storage(producer: str, session: Session) -> Any:
    """Return the owning producer's existing local-storage adapter."""
    if producer == "PTL":
        # Lazy import avoids a cycle: artifact_service imports ptl_integration.
        from app.services.public_trust_layer_v2.services.artifact_service import _storage
        storage = _storage()
    elif producer == "IIS":
        # Reuse the canonical IIS root/configuration without creating a second
        # repository/session. ReportAssemblyService stores the adapter on itself.
        from app.services.investigation_center_v2.services.report_assembly import ReportAssemblyService
        storage = ReportAssemblyService(session).storage
    elif producer in {"PROVIDER_REPORTING", "DG_ARCHIVAL"}:
        # These producers do not own a historical local blob namespace. New
        # archive evidence is addressed through the shared immutable store;
        # the compatibility adapter fails closed for non-CAS legacy pointers.
        from app.services.provider_reporting_engine.artifact_integrity_bridge import (
            ProviderReportingLegacyArtifactStorage,
        )
        storage = ProviderReportingLegacyArtifactStorage()
    else:  # pragma: no cover - guarded by the public factory below
        raise ArtifactIntegrityBootstrapError("Unsupported artifact-integrity producer")

    if not callable(getattr(storage, "get", None)) or not callable(getattr(storage, "delete", None)):
        raise ArtifactIntegrityBootstrapError(
            f"The existing {producer} legacy storage adapter does not implement get/delete"
        )
    return storage


def _validate_provider_bundle(bundle: Any, mode: ArtifactIntegrityMode) -> ArtifactIntegrityProviderBundle:
    if not isinstance(bundle, ArtifactIntegrityProviderBundle):
        raise ArtifactIntegrityBootstrapError(
            "Provider factory must return ArtifactIntegrityProviderBundle"
        )
    store = bundle.immutable_store
    if not isinstance(store, ImmutableBlobStore):
        raise ArtifactIntegrityBootstrapError(
            "Immutable storage provider does not implement the shared ImmutableBlobStore contract"
        )
    provider_id = str(getattr(store, "provider_id", "") or "").strip()
    caps = getattr(store, "capabilities", None)
    required = ("write_once", "versioned_reads", "read_after_write", "retention_locked")
    if not provider_id or caps is None or any(getattr(caps, name, None) is not True for name in required):
        raise ArtifactIntegrityBootstrapError(
            "Immutable storage provider must prove write-once, versioned reads, read-after-write and provider retention lock"
        )
    signer = bundle.private_key_provider
    if mode is ArtifactIntegrityMode.ENFORCE and not callable(getattr(signer, "sign", None)):
        raise ArtifactIntegrityBootstrapError(
            "ENFORCE mode requires an approved private-key signing provider"
        )
    if signer is not None and not callable(getattr(signer, "sign", None)):
        raise ArtifactIntegrityBootstrapError(
            "Private-key signing provider does not implement sign(key_id, message)"
        )
    return bundle



def _request_transaction(session: Session) -> Any:
    """Return the active root transaction established by V2 authorization."""
    getter = getattr(session, "get_transaction", None)
    if not callable(getter):
        # Lightweight test doubles may omit SQLAlchemy's transaction API.
        return None
    transaction = getter()
    if transaction is None:
        raise ArtifactIntegrityBootstrapError(
            "V2 authorization must establish the request transaction before runtime bootstrap"
        )
    return transaction


def _assert_request_transaction_unchanged(session: Session, expected: Any) -> None:
    """Reject provider/legacy-adapter code that commits or replaces the request transaction."""
    if expected is None:
        return
    getter = getattr(session, "get_transaction", None)
    if not callable(getter) or getter() is not expected:
        raise ArtifactIntegrityBootstrapError(
            "Artifact-integrity bootstrap must preserve the authorization-owned request transaction"
        )

def _session_runtime(
    session: Session,
    *,
    producer: str,
    workspace_id: int,
    actor_user_id: int,
    mode: ArtifactIntegrityMode,
) -> ArtifactIntegrityProducerRuntime | None:
    info = getattr(session, "info", None)
    if not isinstance(info, dict):
        raise ArtifactIntegrityBootstrapError("Request SQLAlchemy Session does not expose Session.info")
    existing = info.get(RUNTIME_SESSION_INFO_KEY)
    context = info.get(BOOTSTRAP_CONTEXT_SESSION_INFO_KEY)
    if existing is None and context is None:
        return None
    if not isinstance(existing, ArtifactIntegrityProducerRuntime) or not isinstance(context, dict):
        raise ArtifactIntegrityBootstrapError(
            "The request Session contains an unrecognized or incomplete artifact-integrity runtime binding"
        )
    if existing.session is not session:
        raise ArtifactIntegrityBootstrapError("Bound integrity runtime belongs to a different SQLAlchemy Session")
    if (
        existing.workspace_id != workspace_id
        or context.get("workspace_id") != workspace_id
        or context.get("actor_user_id") != actor_user_id
        or context.get("producer") != producer
        or context.get("mode") != mode.value
    ):
        raise ArtifactIntegrityBootstrapError(
            "The request Session is already bound to a different actor, workspace or producer runtime"
        )
    return existing


def bootstrap_artifact_integrity_runtime(
    request: Request,
    session: Session,
    authorization: V2WorkspaceAuthorization,
    *,
    producer: str,
    integrity_session: Session | None = None,
) -> ArtifactIntegrityProducerRuntime | None:
    """Bind a provider-backed runtime to the exact authorized request session.

    In DISABLED mode, no factory is required and the legacy producer path stays
    active. If a factory is present, a runtime may still be bound for reads of
    previously shared pointers; the producer services' global mode resolver
    continues to return None and therefore does not register new artifacts.
    In ENFORCE mode, the factory and both production providers are mandatory.
    """
    normalized_producer = str(producer or "").strip().upper()
    if normalized_producer not in {"PTL", "IIS", "PROVIDER_REPORTING", "DG_ARCHIVAL"}:
        raise ArtifactIntegrityBootstrapError("producer must be PTL, IIS, PROVIDER_REPORTING or DG_ARCHIVAL")
    if not isinstance(authorization, V2WorkspaceAuthorization):
        raise ArtifactIntegrityBootstrapError("Canonical V2 workspace authorization is required")
    if (
        isinstance(authorization.workspace_id, bool)
        or not isinstance(authorization.workspace_id, int)
        or authorization.workspace_id <= 0
        or isinstance(authorization.user_id, bool)
        or not isinstance(authorization.user_id, int)
        or authorization.user_id <= 0
    ):
        raise ArtifactIntegrityBootstrapError("Authorized workspace and actor identifiers must be positive integers")

    mode = _mode()
    existing = _session_runtime(
        session,
        producer=normalized_producer,
        workspace_id=authorization.workspace_id,
        actor_user_id=authorization.user_id,
        mode=mode,
    )
    if existing is not None:
        return existing

    factory = getattr(request.app.state, PROVIDER_FACTORY_APP_STATE_ATTR, None)
    if not callable(factory):
        if mode is ArtifactIntegrityMode.DISABLED:
            return None
        raise ArtifactIntegrityBootstrapError(
            "ENFORCE mode requires app.state.ttl_artifact_integrity_provider_factory_v2"
        )

    if integrity_session is None or integrity_session is session:
        if mode is ArtifactIntegrityMode.ENFORCE:
            raise ArtifactIntegrityBootstrapError(
                "ENFORCE mode requires an independent Artifact Integrity V2 persistence Session"
            )
        integrity_session = session

    request_transaction = _request_transaction(session)
    try:
        try:
            bundle = factory(
                session=session,
                workspace_id=authorization.workspace_id,
                actor_user_id=authorization.user_id,
                producer=normalized_producer,
            )
        finally:
            _assert_request_transaction_unchanged(session, request_transaction)
        if inspect.isawaitable(bundle):
            # A provider factory is deliberately synchronous. Close a coroutine
            # object before rejecting it so the event loop does not emit an
            # un-awaited-coroutine warning during request teardown.
            close = getattr(bundle, "close", None)
            if callable(close):
                close()
            raise ArtifactIntegrityBootstrapError(
                "Artifact-integrity provider factory must be synchronous and request-scoped"
            )
        bundle = _validate_provider_bundle(bundle, mode)
        key_provider = bundle.private_key_provider or _UnavailableSigningProvider()
        key_directory = SqlAlchemySigningKeyDirectory(integrity_session)
        signer = Ed25519ManifestSigner(key_provider, key_directory)
        legacy_storage = _legacy_storage(normalized_producer, session)
        _assert_request_transaction_unchanged(session, request_transaction)
        runtime = create_artifact_integrity_producer_runtime(
            session,
            authorization.workspace_id,
            immutable_store=bundle.immutable_store,
            signer=signer,
            legacy_storage=legacy_storage,
            allow_application_append_only=False,
            integrity_session=integrity_session,
        )
        bind_artifact_integrity_runtime(session, runtime)
        session.info[BOOTSTRAP_CONTEXT_SESSION_INFO_KEY] = {
            "producer": normalized_producer,
            "workspace_id": authorization.workspace_id,
            "actor_user_id": authorization.user_id,
            "provider_id": str(bundle.immutable_store.provider_id),
            "mode": mode.value,
        }
        return runtime
    except ArtifactIntegrityBootstrapError:
        raise
    except Exception as exc:
        # Do not expose provider exception text, secret references or paths in
        # an HTTP response. The request must fail closed in ENFORCE mode.
        raise ArtifactIntegrityBootstrapError(
            "Artifact-integrity provider initialization failed"
        ) from exc


def _runtime_dependency(producer: str):
    def dependency(
        request: Request,
        workspace_id: int,
        authorization: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
        db: Session = Depends(get_db),
    ):
        try:
            if authorization.workspace_id != workspace_id:
                raise ArtifactIntegrityBootstrapError(
                    "Authorized workspace does not match the requested route workspace"
                )
            mode = _mode()
            factory = getattr(request.app.state, PROVIDER_FACTORY_APP_STATE_ATTR, None)
            if mode is ArtifactIntegrityMode.DISABLED and not callable(factory):
                yield None
                return

            integrity_session = None
            try:
                integrity_session = get_artifact_integrity_session()
                try:
                    attach_verified_workspace_rls_context(
                        db,
                        integrity_session,
                        workspace_id=authorization.workspace_id,
                    )
                except (RuntimeError, ValueError) as exc:
                    raise ArtifactIntegrityBootstrapError(
                        "The Production request has no verified workspace RLS context"
                    ) from exc
                runtime = bootstrap_artifact_integrity_runtime(
                    request,
                    db,
                    authorization,
                    producer=producer,
                    integrity_session=integrity_session,
                )
                yield runtime
            finally:
                if integrity_session is not None:
                    close_artifact_integrity_session(integrity_session)
        except ArtifactIntegrityDatabaseUnavailable as exc:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "artifact_integrity_database_unavailable",
                    "message": "The Artifact Integrity V2 database is not available for this request.",
                },
            ) from exc
        except ArtifactIntegrityBootstrapError as exc:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "artifact_integrity_runtime_unavailable",
                    "message": "The artifact-integrity runtime is not available for this request.",
                },
            ) from exc

    dependency.__name__ = f"get_{producer.lower()}_artifact_integrity_runtime"
    dependency.__qualname__ = dependency.__name__
    return dependency


get_ptl_artifact_integrity_runtime = _runtime_dependency("PTL")
get_iis_artifact_integrity_runtime = _runtime_dependency("IIS")
get_provider_reporting_artifact_integrity_runtime = _runtime_dependency("PROVIDER_REPORTING")
get_dg_archival_artifact_integrity_runtime = _runtime_dependency("DG_ARCHIVAL")


__all__ = [
    "ArtifactIntegrityBootstrapError",
    "ArtifactIntegrityProviderBundle",
    "ArtifactIntegrityProviderFactory",
    "BOOTSTRAP_CONTEXT_SESSION_INFO_KEY",
    "PROVIDER_FACTORY_APP_STATE_ATTR",
    "bootstrap_artifact_integrity_runtime",
    "get_iis_artifact_integrity_runtime",
    "get_dg_archival_artifact_integrity_runtime",
    "get_ptl_artifact_integrity_runtime",
    "get_provider_reporting_artifact_integrity_runtime",
]
