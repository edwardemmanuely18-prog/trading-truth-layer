"""Enrollment-first cTrader OAuth, discovery and finalization adapter.

This module deliberately scopes OAuth state and encrypted tokens to a
ProviderEnrollment record. The canonical ProviderConnection is created only
after a fresh authorized-account snapshot has been explicitly selected.
"""
from __future__ import annotations

import hmac
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from typing import Any, Mapping

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.provider_enrollment import (
    ProviderAuthorizationModel,
    ProviderAccountDiscoverySnapshotModel,
    ProviderConnectionAccountBindingModel,
)
from app.services.provider_connections.credential_references import (
    CredentialReferenceError,
    open_provider_enrollment_credentials,
    seal_provider_enrollment_credentials,
)
from app.services.provider_connections.ctrader_oauth_authorization import (
    CTraderOAuthAuthorizationError,
    build_ctrader_authorization_url,
    create_signed_oauth_state,
    exchange_ctrader_authorization_code,
    normalize_authorized_accounts,
    oauth_state_digest,
    verify_signed_oauth_state,
)
from app.services.provider_connections.ctrader_token_lifecycle import (
    CTraderReauthorizationRequired,
    CTraderTokenLifecycleError,
    refresh_token_bundle,
    token_bundle_due_for_refresh,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.ctrader_adapter import (
    CTraderAdapter,
    CTraderSdkUnavailableError,
)
from app.services.provider_connections.enrollment_v2 import (
    ProviderEnrollmentError,
    provider_enrollment_service,
)
from app.services.provider_connections.service import provider_connections_service


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _secret_value(value: Any) -> str:
    getter = getattr(value, "get_secret_value", None)
    return str(getter() if callable(getter) else value or "").strip()


def _ctrader_credentials() -> tuple[str, str]:
    client_id = str(getattr(settings, "CTRADER_CLIENT_ID", "") or "").strip()
    client_secret = _secret_value(getattr(settings, "CTRADER_CLIENT_SECRET", None))
    if not client_id or not client_secret:
        raise CTraderOAuthAuthorizationError(
            "oauth_app_not_configured",
            "The TTL cTrader Open API application credentials are not configured on the backend.",
        )
    return client_id, client_secret


def _state_signing_secret() -> str:
    value = _secret_value(getattr(settings, "CTRADER_OAUTH_STATE_SIGNING_KEY", None))
    if not value:
        value = _secret_value(getattr(settings, "SECRET_KEY", None))
    if len(value) < 32:
        raise CTraderOAuthAuthorizationError(
            "oauth_state_signing_unavailable",
            "Configure CTRADER_OAUTH_STATE_SIGNING_KEY with at least 32 characters on the backend.",
        )
    return value


def _token_expiry_context(envelope: Mapping[str, Any]) -> str:
    value = str(envelope.get("expires_at") or "").strip()
    if not value:
        raise CTraderOAuthAuthorizationError(
            "oauth_exchange_incomplete",
            "cTrader did not return a valid token expiry.",
        )
    try:
        expiry = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if expiry.tzinfo is None or expiry.utcoffset() is None:
            raise ValueError("naive token expiry")
    except (TypeError, ValueError):
        raise CTraderOAuthAuthorizationError(
            "oauth_exchange_incomplete",
            "cTrader did not return a valid token expiry.",
        ) from None
    return expiry.astimezone(timezone.utc).isoformat()


class CTraderEnrollmentAdapter:
    """Provider-specific adapter over the common enrollment lifecycle."""

    def start_authorization(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
        browser_origin: str | None,
    ) -> dict[str, Any]:
        row = provider_enrollment_service._get(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            lock=True,
        )
        provider_enrollment_service._require_owner(row, user_id=user_id)
        if row.provider_key != "ctrader":
            raise ProviderEnrollmentError(
                "provider_mismatch",
                "This enrollment is not a cTrader enrollment.",
                http_status=422,
            )
        if row.status not in {"created", "authorizing", "account_discovery_required", "account_selection_required"}:
            raise ProviderEnrollmentError(
                "enrollment_state_conflict",
                "This cTrader enrollment cannot start authorization in its current state.",
            )
        client_id, _client_secret = _ctrader_credentials()
        environment_name = str(getattr(settings, "environment_name", "production") or "production").strip().lower()
        redirect_uri = provider_connections_service._ctrader_oauth_redirect_uri(browser_origin=browser_origin)
        signing_secret = _state_signing_secret()
        state = create_signed_oauth_state(signing_secret=signing_secret)
        state_payload = verify_signed_oauth_state(signing_secret=signing_secret, state=state)
        allow_local_http = environment_name in {"local", "development"}
        authorization_url = build_ctrader_authorization_url(
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            allow_local_http=allow_local_http,
        )
        expires_at = datetime.fromtimestamp(
            int(state_payload["exp"]),
            tz=timezone.utc,
        )
        now = _utcnow()
        authorization = (
            db.query(ProviderAuthorizationModel)
            .filter(
                ProviderAuthorizationModel.workspace_id == int(workspace_id),
                ProviderAuthorizationModel.enrollment_id == row.id,
            )
            .with_for_update()
            .first()
        )
        if authorization is None:
            authorization = ProviderAuthorizationModel(
                id=str(uuid4()),
                workspace_id=int(workspace_id),
                enrollment_id=row.id,
                provider_key="ctrader",
                status="pending",
                created_at=now,
            )
            db.add(authorization)
        authorization.status = "pending"
        authorization.state_hash = oauth_state_digest(state)
        authorization.scopes = ["accounts"]
        authorization.revoked_at = None
        authorization.credential_ciphertext = None
        authorization.authorization_context_json = {
            "redirect_uri": redirect_uri,
            "environment": str((row.metadata_json or {}).get("environment") or "demo"),
            "state_expires_at": expires_at.isoformat(),
            "initiated_by_user_id": int(user_id),
            "access_token_expires_at": None,
        }
        authorization.updated_at = now
        row.status = "authorizing"
        row.updated_at = now
        db.flush()
        return {
            "authorization_url": authorization_url,
            "status": "PENDING",
            "expires_at": expires_at.isoformat(),
            "_oauth_cookie_secure": redirect_uri.lower().startswith("https://"),
        }

    def complete_authorization(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
        code: str,
        state: str,
    ) -> dict[str, Any]:
        signing_secret = _state_signing_secret()
        verify_signed_oauth_state(signing_secret=signing_secret, state=state)
        row = provider_enrollment_service._get(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            lock=True,
        )
        provider_enrollment_service._require_owner(row, user_id=user_id)
        if row.provider_key != "ctrader":
            raise ProviderEnrollmentError("provider_mismatch", "This enrollment is not a cTrader enrollment.", http_status=422)
        authorization = (
            db.query(ProviderAuthorizationModel)
            .filter(
                ProviderAuthorizationModel.workspace_id == int(workspace_id),
                ProviderAuthorizationModel.enrollment_id == row.id,
            )
            .with_for_update()
            .first()
        )
        if authorization is None or authorization.status != "pending":
            raise CTraderOAuthAuthorizationError(
                "oauth_state_replayed",
                "This cTrader enrollment authorization is no longer pending. Start authorization again.",
            )
        context = dict(authorization.authorization_context_json or {})
        expected_digest = str(authorization.state_hash or "")
        if not expected_digest or not hmac.compare_digest(expected_digest, oauth_state_digest(state)):
            raise CTraderOAuthAuthorizationError(
                "oauth_state_invalid",
                "The cTrader callback state does not match this enrollment.",
            )
        try:
            expires = datetime.fromisoformat(str(context.get("state_expires_at") or "").replace("Z", "+00:00"))
            if expires.tzinfo is None or expires <= _utcnow():
                raise ValueError("expired")
        except (TypeError, ValueError):
            authorization.status = "expired"
            authorization.state_hash = None
            authorization.credential_ciphertext = None
            authorization.updated_at = _utcnow()
            row.status = "created"
            row.updated_at = _utcnow()
            db.flush()
            raise CTraderOAuthAuthorizationError(
                "oauth_state_expired",
                "The cTrader enrollment authorization expired. Start again.",
            ) from None
        if int(context.get("initiated_by_user_id", -1)) != int(user_id):
            raise PermissionError("Only the member who started this cTrader enrollment may complete its authorization.")
        redirect_uri = str(context.get("redirect_uri") or "")
        if not redirect_uri:
            raise CTraderOAuthAuthorizationError("oauth_redirect_uri_invalid", "The cTrader enrollment callback URI is missing.")
        # Consume the one-time state durably before contacting Spotware.
        # The row remains in the allowed "pending" lifecycle state, but the
        # digest is cleared; concurrent/replayed callbacks can no longer pass.
        authorization.state_hash = None
        authorization.authorization_context_json = {
            **context,
            "callback_consumed_at": _utcnow().isoformat(),
        }
        authorization.updated_at = _utcnow()
        db.flush()
        client_id, client_secret = _ctrader_credentials()
        try:
            token_pair = exchange_ctrader_authorization_code(
                code=code,
                client_id=client_id,
                client_secret=client_secret,
                redirect_uri=redirect_uri,
            )
            scope = str(token_pair.get("scope") or "accounts").strip().lower()
            if scope != "accounts":
                raise CTraderOAuthAuthorizationError(
                    "oauth_scope_invalid",
                    "cTrader returned a permission set outside the approved read-only accounts scope.",
                )
            expiry = (_utcnow() + timedelta(seconds=int(token_pair["expires_in"]))).isoformat()
            result = provider_enrollment_service.persist_authorization(
                db,
                workspace_id=workspace_id,
                enrollment_id=enrollment_id,
                user_id=user_id,
                access_token=str(token_pair["access_token"]),
                refresh_token=str(token_pair["refresh_token"]),
                scopes=["accounts"],
                expires_at=None,
            )
            authorization = (
                db.query(ProviderAuthorizationModel)
                .filter(
                    ProviderAuthorizationModel.workspace_id == int(workspace_id),
                    ProviderAuthorizationModel.enrollment_id == row.id,
                )
                .with_for_update()
                .one()
            )
            authorization.state_hash = None
            authorization.authorization_context_json = {
                "redirect_uri": redirect_uri,
                "environment": str(context.get("environment") or "demo"),
                "authorized_at": _utcnow().isoformat(),
                "access_token_expires_at": expiry,
                "initiated_by_user_id": int(user_id),
            }
            authorization.updated_at = _utcnow()
            db.flush()
            return {
                "status": "ACCOUNT_DISCOVERY_REQUIRED",
                "enrollment_id": result["enrollment_id"],
                "expires_at": expiry,
                "scope": "accounts",
                "_oauth_cookie_secure": redirect_uri.lower().startswith("https://"),
            }
        except Exception:
            authorization = (
                db.query(ProviderAuthorizationModel)
                .filter(
                    ProviderAuthorizationModel.workspace_id == int(workspace_id),
                    ProviderAuthorizationModel.enrollment_id == row.id,
                )
                .with_for_update()
                .first()
            )
            if authorization is not None:
                authorization.status = "failed"
                authorization.state_hash = None
                authorization.credential_ciphertext = None
                authorization.updated_at = _utcnow()
            row.status = "created"
            row.updated_at = _utcnow()
            db.flush()
            # State consumption must survive a failed exchange; otherwise a
            # callback code could be replayed after the request rollback.
            db.commit()
            raise

    def _fresh_tokens(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
    ) -> dict[str, str]:
        row = provider_enrollment_service._get(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            lock=True,
        )
        provider_enrollment_service._require_owner(row, user_id=user_id)
        if row.provider_key != "ctrader":
            raise ProviderEnrollmentError("provider_mismatch", "This enrollment is not a cTrader enrollment.", http_status=422)
        authorization = (
            db.query(ProviderAuthorizationModel)
            .filter(
                ProviderAuthorizationModel.workspace_id == int(workspace_id),
                ProviderAuthorizationModel.enrollment_id == row.id,
                ProviderAuthorizationModel.status == "authorized",
            )
            .with_for_update()
            .first()
        )
        if authorization is None or not authorization.credential_ciphertext:
            raise ProviderEnrollmentError("authorization_required", "Authorize cTrader before account discovery.")
        try:
            tokens = open_provider_enrollment_credentials(authorization.credential_ciphertext)
        except CredentialReferenceError:
            raise ProviderEnrollmentError("authorization_vault_unavailable", "The encrypted cTrader enrollment grant could not be opened.", http_status=503) from None
        context = dict(authorization.authorization_context_json or {})
        expiry = context.get("access_token_expires_at")
        if token_bundle_due_for_refresh(expiry):
            client_id, client_secret = _ctrader_credentials()
            try:
                refreshed = refresh_token_bundle(
                    client_id=client_id,
                    client_secret=client_secret,
                    refresh_token=tokens["refresh_token"],
                )
            except (CTraderReauthorizationRequired, CTraderTokenLifecycleError) as exc:
                authorization.status = "expired"
                authorization.credential_ciphertext = None
                authorization.authorization_context_json = {**context, "refresh_failure": "reauthorization_required"}
                authorization.updated_at = _utcnow()
                row.status = "created"
                row.updated_at = _utcnow()
                db.flush()
                raise ProviderEnrollmentError("reauthorization_required", str(exc), http_status=409) from None
            except Exception:
                raise ProviderEnrollmentError("token_refresh_unavailable", "cTrader token refresh is temporarily unavailable.", http_status=503) from None
            tokens = {
                "access_token": str(refreshed["access_token"]),
                "refresh_token": str(refreshed["refresh_token"]),
            }
            authorization.credential_ciphertext = seal_provider_enrollment_credentials(tokens)
            authorization.authorization_context_json = {
                **context,
                "access_token_expires_at": str(refreshed["expires_at"]),
                "last_token_refresh_at": _utcnow().isoformat(),
            }
            authorization.updated_at = _utcnow()
            db.flush()
        return tokens

    def discover_accounts(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
    ) -> dict[str, Any]:
        row = provider_enrollment_service._get(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            lock=True,
        )
        tokens = self._fresh_tokens(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            user_id=user_id,
        )
        client_id, client_secret = _ctrader_credentials()
        environment = str((row.metadata_json or {}).get("environment") or "demo")
        try:
            raw_accounts = CTraderAdapter.discover_authorized_accounts(
                client_id=client_id,
                client_secret=client_secret,
                access_token=tokens["access_token"],
                environment=environment,
            )
        except CTraderSdkUnavailableError:
            raise ProviderEnrollmentError(
                "provider_sdk_unavailable",
                "The hosted TTL backend does not have the official cTrader Open API SDK available. Redeploy the backend with the cTrader SDK installed before retrying account discovery.",
                http_status=503,
            ) from None
        except Exception:
            raise ProviderEnrollmentError(
                "account_discovery_failed",
                "TTL could not retrieve accounts granted to this cTrader authorization. Reauthorize the intended cTrader identity and retry.",
                http_status=503,
            ) from None
        normalized = normalize_authorized_accounts(raw_accounts, environment=environment)
        accounts = [
            {
                "account_id": item["account_id"],
                "account_name": " · ".join(
                    str(value) for value in (item.get("broker_title_short"), item.get("trader_login"))
                    if value not in (None, "")
                ) or "cTrader account",
                "account_type": "cTrader trading account",
                "currency": None,
                "status": "authorized",
                "environment": item.get("environment") or "unknown",
                "eligible": bool(item.get("eligible")),
            }
            for item in normalized
        ]
        return provider_enrollment_service.persist_discovery_snapshot(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            user_id=user_id,
            accounts=accounts,
        )

    def select_account(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
        snapshot_id: str,
        revision: str,
        account_ref: str,
    ) -> dict[str, Any]:
        return provider_enrollment_service.select_account(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            user_id=user_id,
            snapshot_id=snapshot_id,
            revision=revision,
            account_ref=account_ref,
        )

    def finalize(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
    ) -> dict[str, Any]:
        row = provider_enrollment_service._get(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            lock=True,
        )
        provider_enrollment_service._require_owner(row, user_id=user_id)
        if row.provider_key != "ctrader":
            raise ProviderEnrollmentError("provider_mismatch", "This enrollment is not a cTrader enrollment.", http_status=422)
        if row.status == "completed":
            binding = (
                db.query(ProviderConnectionAccountBindingModel)
                .filter_by(workspace_id=int(workspace_id), enrollment_id=row.id)
                .first()
            )
            if binding is None:
                raise ProviderEnrollmentError("finalization_incomplete", "The completed cTrader enrollment has no account binding.", http_status=503)
            # Completed legacy enrollments may predate the canonical OAuth
            # AUTHENTICATION projection. Re-run the idempotent reconciliation
            # so the existing authorization becomes claim-eligible evidence.
            authentication_evidence = (
                provider_enrollment_service.reconcile_completed_enrollment_authentication_evidence(
                    db,
                    workspace_id=workspace_id,
                    enrollment_id=enrollment_id,
                    user_id=user_id,
                )
            )
            db.flush()
            return {
                "enrollment_id": row.id,
                "provider_connection_id": binding.provider_connection_id,
                "status": "completed",
                "account_ref": binding.account_ref,
                "authentication_evidence": authentication_evidence,
            }
        if row.status != "account_selected":
            raise ProviderEnrollmentError("account_selection_required", "Select a cTrader account before finalizing.")
        tokens = self._fresh_tokens(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            user_id=user_id,
        )
        account_id = provider_enrollment_service.selected_account_identity(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            user_id=user_id,
        )
        snapshot = (
            db.query(ProviderAccountDiscoverySnapshotModel)
            .filter(
                ProviderAccountDiscoverySnapshotModel.workspace_id == int(workspace_id),
                ProviderAccountDiscoverySnapshotModel.id == row.selected_snapshot_id,
                ProviderAccountDiscoverySnapshotModel.enrollment_id == row.id,
            )
            .first()
        )
        selected = next(
            (x for x in (snapshot.accounts_json or []) if x.get("account_ref") == row.selected_account_ref),
            None,
        ) if snapshot else None
        if selected is None:
            raise ProviderEnrollmentError("account_snapshot_stale", "The selected cTrader account snapshot is unavailable. Discover accounts again.")
        environment = str((row.metadata_json or {}).get("environment") or "demo").lower()
        authorization = (
            db.query(ProviderAuthorizationModel)
            .filter(
                ProviderAuthorizationModel.workspace_id == int(workspace_id),
                ProviderAuthorizationModel.enrollment_id == row.id,
                ProviderAuthorizationModel.status == "authorized",
            )
            .with_for_update()
            .first()
        )
        if authorization is None:
            raise ProviderEnrollmentError("authorization_required", "The cTrader authorization is no longer active.")
        authorization_context = dict(authorization.authorization_context_json or {})
        expiry_value = str(authorization_context.get("access_token_expires_at") or "")
        try:
            expiry_dt = datetime.fromisoformat(expiry_value.replace("Z", "+00:00"))
            if expiry_dt.tzinfo is None:
                raise ValueError("naive token expiry")
            expires_in = max(1, min(2_700_000, int((expiry_dt - _utcnow()).total_seconds())))
        except (TypeError, ValueError):
            raise ProviderEnrollmentError("token_expiry_unavailable", "The cTrader access-token expiry is unavailable. Reauthorize before finalizing.", http_status=409) from None
        # Only non-secret runtime metadata is passed through the ordinary
        # Desktop credential validator. OAuth tokens use a dedicated
        # server-only handoff and are sealed by ProviderConnectionsService.
        credentials = {
            "account_id": account_id,
            "expires_in": expires_in,
        }
        account_identity_ciphertext = str(selected.get("account_identity_ciphertext") or "")
        if not account_identity_ciphertext:
            raise ProviderEnrollmentError(
                "account_identity_unavailable",
                "The selected cTrader account identity is unavailable. Discover accounts again.",
                http_status=503,
            )
        account_ref = str(row.selected_account_ref or "")
        safe_projection = {
            "account_ref": account_ref,
            "account_name": selected.get("account_name"),
            "account_type": selected.get("account_type"),
            "currency": selected.get("currency"),
            "status": selected.get("status"),
            "environment": selected.get("environment"),
        }
        # The canonical ID is deterministic; recover only an exact connection
        # already created by this same enrollment/account. This closes the
        # commit gap between ProviderConnection creation and enrollment binding.
        deterministic_connection_id = f"{int(workspace_id)}:cTrader:{row.connection_name}"
        existing_connection = next(
            (
                item
                for item in provider_connections_service.persistence.workspace_connections(int(workspace_id))
                if str(item.id) == deterministic_connection_id
            ),
            None,
        )
        if existing_connection is not None:
            existing_configuration = dict(existing_connection.configuration or {})
            if (
                str(existing_connection.provider).strip().lower() not in {"ctrader", "c trader"}
                or str(existing_configuration.get("ctrader_enrollment_id") or "") != str(row.id)
                or str(existing_configuration.get("ctrader_account_ref") or "") != account_ref
            ):
                raise ProviderEnrollmentError(
                    "connection_name_conflict",
                    "A cTrader Provider Connection with this name already exists but is not owned by this enrollment and account. Choose a different name.",
                )
            connection_id = str(existing_connection.id)
        else:
            result = provider_connections_service.create_desktop_connection(
                workspace_id=int(workspace_id),
                provider="cTrader",
                connection_name=row.connection_name,
                environment=environment,
                synchronization_profile=row.synchronization_profile,
                evidence_categories=list(row.requested_evidence_categories or []),
                credentials=credentials,
                credential_reference=None,
                db=db,
                actor_user_id=int(user_id),
                defer_runtime_activation=True,
                ctrader_enrollment_token_bundle={
                    "access_token": tokens["access_token"],
                    "refresh_token": tokens["refresh_token"],
                },
                ctrader_account_identity_ciphertext=account_identity_ciphertext,
                ctrader_account_ref=account_ref,
                ctrader_enrollment_id=str(row.id),
                ctrader_account_projection=safe_projection,
            )
            connection_id = str(getattr(result, "id", "") or "")
            if not connection_id:
                raise ProviderEnrollmentError(
                    "connection_finalization_failed",
                    "TTL did not create the canonical cTrader Provider Connection.",
                    http_status=503,
                )
        binding = provider_enrollment_service.finalize_enrollment(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            user_id=user_id,
            provider_connection_id=connection_id,
        )
        try:
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {
            **binding,
            "connection": {
                "id": connection_id,
                "provider": "cTrader",
                "connection_name": row.connection_name,
                "environment": environment,
                "status": "disconnected",
                "verified": False,
            },
        }


ctrader_enrollment_adapter = CTraderEnrollmentAdapter()


__all__ = ["CTraderEnrollmentAdapter", "ctrader_enrollment_adapter"]
