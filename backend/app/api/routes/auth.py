from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal, Optional
import hashlib
import ipaddress
import logging
import json
import os
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field, StrictBool, model_validator
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.password_recovery_urls import build_password_reset_url
from app.core.db import get_db
from app.core.rls_context import (
    set_rls_auth_email_context,
    set_rls_email_verification_context,
    set_rls_password_reset_context,
    set_rls_auth_challenge_context,
    set_rls_user_context,
)
from app.core.rate_limit import limiter
from app.core.security import (
    generate_email_verification_token,
    generate_password_reset_token,
    hash_password,
    hash_token,
    password_hash_needs_upgrade,
    verify_password,
)
from app.models.user import User
from app.models.user_document_acceptance import UserDocumentAcceptance
from app.models.audit_event import AuditEvent
from app.models.user_auth_secret import UserAuthSecret
from app.models.user_email_verification_token import UserEmailVerificationToken
from app.models.user_password_reset_token import UserPasswordResetToken
from app.models.user_mfa_authenticator import UserMFAAuthenticator
from app.models.user_auth_challenge import UserAuthChallenge
from app.models.user_session import UserSession
from app.models.user_webauthn_credential import UserWebAuthnCredential
from app.models.workspace import Workspace
from app.models.workspace_membership import WorkspaceMembership
from app.services.administration_v2.workspace_provisioning import provision_workspace_with_owner
from app.services.authentication_v2.mfa import (
    build_otpauth_uri,
    build_qr_data_url,
    consume_recovery_code,
    create_auth_challenge,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_secret,
    get_valid_auth_challenge,
    issue_recovery_codes,
    record_challenge_failure,
    user_requires_mfa,
    verify_totp_code,
)
from app.services.authentication_v2.webauthn import (
    registration_options as build_passkey_registration_options,
    authentication_options as build_passkey_authentication_options,
    verify_registration as verify_passkey_registration,
    verify_authentication as verify_passkey_authentication,
    credential_id_to_text,
    public_key_to_text,
    enum_text,
)
from app.services.authentication_v2.rate_limits import (
    clear_login_failures,
    enforce_login_throttle,
    record_login_failure,
)
from app.services.authentication_v2.sessions import (
    csrf_token_for_session,
    issue_browser_session,
    require_browser_session,
    revoke_browser_session,
    session_cookie_name,
    utc_now,
)
from app.services.email_service import (
    send_password_reset_email,
    send_password_reset_confirmation_email,
    send_verification_email,
    send_welcome_email,
)
from app.services.security_audit import log_security_event
from app.services.public_legal_documents.registration_terms import (
    registration_requirements,
    validate_registration_terms_acceptance,
)

logger = logging.getLogger(__name__)
AGE_ATTESTATION_STATEMENT_KEY = "age_eligibility.minimum_18.registration.v1"

router = APIRouter(prefix="/auth", tags=["auth"])


class RegistrationTermsAcceptancePayload(BaseModel):
    document_key: str = Field(min_length=1, max_length=80)
    version: str = Field(min_length=1, max_length=32)
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    accepted: StrictBool


class RegisterPayload(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=12, max_length=200)
    age_confirmed: StrictBool
    workspace_name: Optional[str] = Field(default=None, min_length=3, max_length=200)
    # These fields preserve the visitor's public-pricing selection through signup.
    # They only influence the next Billing-page selection; they never activate or
    # grant a paid subscription.
    billing_plan_key: Optional[Literal["professional", "firm", "institutional"]] = None
    billing_interval: Optional[Literal["month", "year"]] = None
    terms_acceptance: Optional[RegistrationTermsAcceptancePayload] = None


class LoginPayload(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class EmailPayload(BaseModel):
    email: EmailStr


class VerifyEmailPayload(BaseModel):
    token: str = Field(min_length=32, max_length=512)


class ResetPasswordPayload(BaseModel):
    token: str = Field(min_length=32, max_length=512)
    password: str = Field(min_length=12, max_length=200)
    password_confirmation: str = Field(min_length=12, max_length=200)

    @model_validator(mode="after")
    def passwords_must_match(self) -> "ResetPasswordPayload":
        if self.password != self.password_confirmation:
            raise ValueError("Password confirmation does not match")
        return self


class MFAChallengePayload(BaseModel):
    challenge_token: str = Field(min_length=32, max_length=512)


class MFAVerifyPayload(MFAChallengePayload):
    code: str = Field(min_length=6, max_length=32)


def serialize_user(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "email_verified": user.email_verified,
    }


def get_user_workspaces(db: Session, user_id: int) -> list[dict]:
    rows = (
        db.query(WorkspaceMembership, Workspace)
        .join(Workspace, Workspace.id == WorkspaceMembership.workspace_id)
        .filter(
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.membership_status == "active",
        )
        .order_by(Workspace.id.asc())
        .all()
    )
    return [
        {
            "workspace_id": workspace.id,
            "workspace_name": workspace.name,
            "workspace_role": membership.role,
        }
        for membership, workspace in rows
    ]


def _client_ip(request: Request) -> Optional[str]:
    return request.client.host if request.client else None


def _generic_registration_response() -> dict:
    return {
        "status": "verification_required",
        "message": "If the account can be registered, verification instructions will be sent.",
    }


def _session_response(
    db: Session,
    user: User,
    request: Request,
    response: Response,
    *,
    mfa_verified: bool,
) -> dict:
    now = utc_now() if mfa_verified else None
    issue_browser_session(
        db,
        user.id,
        request,
        response,
        mfa_verified_at=now,
    )
    return {
        "status": "authenticated",
        "user": serialize_user(user),
        "workspaces": get_user_workspaces(db, user.id),
    }


@router.get("/registration-requirements")
def get_registration_requirements():
    """Return the server-authoritative Terms revision required for signup."""
    return registration_requirements()


@router.post("/register")
@limiter.limit("3/hour")
def register(
    payload: RegisterPayload,
    request: Request,
    db: Session = Depends(get_db),
):
    # Age eligibility is a separate, mandatory registration declaration.
    # StrictBool rejects coercion; the server never accepts a browser-supplied timestamp.
    if payload.age_confirmed is not True:
        raise HTTPException(status_code=400, detail="AGE_CONFIRMATION_REQUIRED")

    # The backend independently validates the exact effective Terms revision.
    # A frontend checkbox alone is never sufficient evidence of acceptance.
    accepted_terms = validate_registration_terms_acceptance(payload.terms_acceptance)

    normalized_email = str(payload.email).strip().lower()
    set_rls_auth_email_context(db, normalized_email)
    existing = db.query(User).filter(User.email.ilike(normalized_email)).first()
    if existing:
        return _generic_registration_response()

    raw_token, hashed_token = generate_email_verification_token()
    user = User(
        email=normalized_email,
        name=payload.name.strip(),
        role="member",
        email_verified=False,
        auth_version=1,
        age_attested_at=func.now(),
        age_attestation_statement_key=AGE_ATTESTATION_STATEMENT_KEY,
    )
    db.add(user)
    db.flush()
    set_rls_user_context(db, user.id)

    # Persist user-level Terms agreement evidence in the same transaction as
    # the account, credentials, verification token and optional workspace.
    acceptance = UserDocumentAcceptance(
        user_id=user.id,
        document_key=accepted_terms["document_key"],
        document_version=accepted_terms["version"],
        content_sha256=accepted_terms["content_sha256"],
        acceptance_type=accepted_terms["acceptance_type"],
        acceptance_context=accepted_terms["acceptance_context"],
        acceptance_statement_key="terms_of_service.registration.agreement.v1",
        locale=accepted_terms["locale"],
        # accepted_at is populated by PostgreSQL now(), not by the browser.
    )
    db.add(acceptance)
    db.flush()

    db.add(
        UserAuthSecret(
            user_id=user.id,
            password_hash=hash_password(payload.password),
        )
    )
    db.add(
        UserEmailVerificationToken(
            user_id=user.id,
            token_hash=hashed_token,
            expires_at=datetime.utcnow() + timedelta(minutes=settings.EMAIL_VERIFICATION_EXPIRE_MINUTES),
        )
    )

    workspace_name = (payload.workspace_name or "").strip()
    if workspace_name:
        # Use the same controlled provisioner as the authenticated workspace
        # route. It creates the root rows through the existing SECURITY DEFINER
        # function and issues the customer pre-subscription baseline atomically.
        provision_workspace_with_owner(
            db,
            user_id=int(user.id),
            workspace_name=workspace_name,
            # New customer accounts start on the published, free Sandbox
            # contract. Paid plan selection happens later in workspace Billing;
            # never infer a paid plan from an unauthenticated registration form.
            workspace_overrides={
                "plan_code": "sandbox",
                "billing_status": "inactive",
                "claim_limit": 3,
                "trade_limit": 1000,
                "member_limit": 1,
                "storage_limit_mb": 100,
            },
            materialize_entitlements=True,
        )
        # Restore user scope before account-level audit and registration work;
        # workspace-local RLS context must not leak into account-level writes.
        set_rls_user_context(db, user.id)

    # Pending invitations are intentionally not consumed during registration.
    db.commit()
    db.refresh(user)

    log_security_event(
        db=db,
        event_type="register",
        user_id=user.id,
        ip_address=_client_ip(request),
        metadata={
            "legal_acceptance_id": acceptance.id,
            "legal_document_key": accepted_terms["document_key"],
            "legal_document_version": accepted_terms["version"],
            "age_attestation_statement_key": AGE_ATTESTATION_STATEMENT_KEY,
        },
    )

    onboarding_query = ""
    if workspace_name:
        query = ["onboarding=billing"]
        if payload.billing_plan_key and payload.billing_interval:
            query.append(f"plan={payload.billing_plan_key}")
            query.append(f"interval={payload.billing_interval}")
        onboarding_query = "?" + "&".join(query)
    verification_url = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/verify-email{onboarding_query}#token={raw_token}"
    send_verification_email(user.email, user.name, verification_url)
    return _generic_registration_response()


@router.get("/verify-email")
def verify_email_preview(token: str, db: Session = Depends(get_db)):
    # A GET from an email security scanner must never consume the token.
    if not token or len(token) > 512:
        raise HTTPException(status_code=400, detail="Verification token is invalid")
    return {"status": "confirmation_required"}


@router.post("/verify-email")
def verify_email(payload: VerifyEmailPayload, db: Session = Depends(get_db)):
    token_hash = hash_token(payload.token)
    set_rls_email_verification_context(db, token_hash)
    token_row = (
        db.query(UserEmailVerificationToken)
        .filter(UserEmailVerificationToken.token_hash == token_hash)
        .first()
    )
    if token_row is None:
        raise HTTPException(status_code=400, detail="Invalid verification token")
    set_rls_user_context(db, token_row.user_id)
    user = db.query(User).filter(User.id == token_row.user_id).first()
    if user is None:
        raise HTTPException(status_code=400, detail="Invalid verification token")
    if user.email_verified:
        return {"status": "already_verified"}
    expiry = token_row.expires_at
    if expiry is None or expiry <= datetime.utcnow():
        raise HTTPException(status_code=400, detail="Verification token expired")

    user.email_verified = True
    token_row.token_hash = None
    token_row.expires_at = None
    db.commit()

    log_security_event(db=db, event_type="email_verified", user_id=user.id)
    send_welcome_email(user.email, user.name)
    return {"status": "verified"}


@router.post("/resend-verification")
@limiter.limit("5/hour")
def resend_verification(
    payload: EmailPayload,
    request: Request,
    db: Session = Depends(get_db),
):
    normalized_email = str(payload.email).strip().lower()
    set_rls_auth_email_context(db, normalized_email)
    user = db.query(User).filter(User.email.ilike(normalized_email)).first()
    if user is not None and user.email_verified is not True:
        set_rls_user_context(db, user.id)
        token_row = db.query(UserEmailVerificationToken).filter(UserEmailVerificationToken.user_id == user.id).with_for_update().first()
        if token_row is None:
            token_row = UserEmailVerificationToken(user_id=user.id)
            db.add(token_row)
        raw_token, hashed_token = generate_email_verification_token()
        token_row.token_hash = hashed_token
        token_row.expires_at = datetime.utcnow() + timedelta(minutes=settings.EMAIL_VERIFICATION_EXPIRE_MINUTES)
        db.commit()
        url = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/verify-email#token={raw_token}"
        send_verification_email(user.email, user.name, url)
        log_security_event(db=db, event_type="verification_resent", user_id=user.id)

    return {"message": "If an unverified account exists, verification instructions will be sent."}


@router.post("/forgot-password")
@limiter.limit("3/hour")
def forgot_password(
    payload: EmailPayload,
    request: Request,
    db: Session = Depends(get_db),
):
    """Request recovery without exposing account existence or accepting a destination override.

    The submitted email is only an account identifier. Delivery is restricted to the
    canonical, verified email address stored on the matching user record. An active
    reset token is never replaced by a second request, preventing reset-link invalidation
    and inbox flooding by someone who only knows the account email.
    """
    normalized_email = str(payload.email).strip().lower()
    set_rls_auth_email_context(db, normalized_email)
    user = db.query(User).filter(User.email == normalized_email).first()
    if user is not None:
        # Bootstrap email scope is read-only. Promote to the resolved user's RLS
        # scope before taking a row lock for per-account request serialization.
        set_rls_user_context(db, user.id)
        user = db.query(User).filter(User.id == user.id).with_for_update().first()

    if user is not None and user.email_verified is True:
        now = datetime.utcnow()
        token_row = (
            db.query(UserPasswordResetToken)
            .filter(UserPasswordResetToken.user_id == user.id)
            .with_for_update()
            .first()
        )
        if token_row is None:
            token_row = UserPasswordResetToken(user_id=user.id)
            db.add(token_row)
            db.flush()

        active_token = bool(
            token_row.token_hash
            and token_row.expires_at is not None
            and token_row.expires_at > now
        )
        cooldown_seconds = max(0, int(settings.PASSWORD_RESET_REQUEST_COOLDOWN_SECONDS))
        recently_requested = bool(
            token_row.requested_at is not None
            and token_row.requested_at > now - timedelta(seconds=cooldown_seconds)
        )

        # Do not rotate or resend an active token. This means a requester who only
        # knows the account email cannot invalidate a legitimate user's existing link.
        if not active_token and not recently_requested:
            raw_token, hashed_token = generate_password_reset_token()
            try:
                reset_url = build_password_reset_url(
                    settings.APP_ENV, settings.FRONTEND_BASE_URL, raw_token
                )
            except ValueError as exc:
                # A local backend must never email a production reset URL (or vice versa).
                # Keep the public response generic and record only a fixed error class.
                token_row.token_hash = None
                token_row.expires_at = None
                token_row.requested_at = None
                token_row.delivery_status = "failed"
                token_row.provider_message_id = None
                token_row.delivery_error_type = "frontend_url_configuration"
                db.commit()
                logger.error(
                    "Password recovery URL configuration rejected (app_env=%s, reason=%s)",
                    settings.APP_ENV,
                    str(exc)[:80],
                )
                log_security_event(
                    db=db,
                    event_type="password_reset_delivery_failed",
                    user_id=user.id,
                    metadata={"error_type": "frontend_url_configuration"},
                )
            else:
                token_row.token_hash = hashed_token
                token_row.expires_at = now + timedelta(minutes=settings.PASSWORD_RESET_EXPIRE_MINUTES)
                token_row.requested_at = now
                token_row.delivery_status = "pending"
                token_row.provider_message_id = None
                token_row.delivery_error_type = None

                delivery = send_password_reset_email(user.email, user.name, reset_url)

                if delivery.accepted:
                    token_row.delivery_status = "accepted"
                    token_row.provider_message_id = delivery.provider_message_id
                    token_row.delivery_error_type = None
                    db.commit()
                    log_security_event(
                        db=db,
                        event_type="password_reset_requested",
                        user_id=user.id,
                        metadata={
                            "email_provider": "resend",
                            "provider_message_id": delivery.provider_message_id,
                            "delivery_status": "accepted_by_provider",
                        },
                    )
                else:
                    # Do not leave an unusable active token behind when Resend rejects
                    # the request. Preserve a short per-account cooldown.
                    token_row.token_hash = None
                    token_row.expires_at = None
                    token_row.delivery_status = "failed"
                    token_row.provider_message_id = None
                    token_row.delivery_error_type = (delivery.error_type or "provider_error")[:80]
                    db.commit()
                    log_security_event(
                        db=db,
                        event_type="password_reset_delivery_failed",
                        user_id=user.id,
                        metadata={
                            "email_provider": "resend",
                            "error_type": token_row.delivery_error_type,
                            "provider_status_code": delivery.provider_status_code,
                        },
                    )

    # Same public response for unknown, unverified, throttled, and eligible accounts.
    return {"message": "If an eligible account exists, recovery instructions will be sent to its verified email address."}


@router.post("/reset-password")
@limiter.limit("5/hour")
def reset_password(payload: ResetPasswordPayload, request: Request, db: Session = Depends(get_db)):
    token_hash = hash_token(payload.token)
    set_rls_password_reset_context(db, token_hash)
    token_row = (
        db.query(UserPasswordResetToken)
        .filter(UserPasswordResetToken.token_hash == token_hash)
        .with_for_update()
        .first()
    )
    if token_row is None:
        raise HTTPException(status_code=400, detail="Invalid reset token")
    set_rls_user_context(db, token_row.user_id)
    user = db.query(User).filter(User.id == token_row.user_id).first()
    if user is None:
        raise HTTPException(status_code=400, detail="Invalid reset token")
    expiry = token_row.expires_at
    if expiry is None or expiry <= datetime.utcnow():
        raise HTTPException(status_code=400, detail="Reset token expired")

    if user.email_verified is not True:
        raise HTTPException(status_code=400, detail="Invalid reset token")
    secret = db.query(UserAuthSecret).filter(UserAuthSecret.user_id == user.id).with_for_update().first()
    if secret is None:
        raise RuntimeError("User authentication secrets record is missing")
    secret.password_hash = hash_password(payload.password)
    token_row.token_hash = None
    token_row.expires_at = None
    token_row.requested_at = None
    token_row.delivery_status = "consumed"
    user.auth_version = int(getattr(user, "auth_version", 1) or 1) + 1
    now = utc_now()
    revoked = (
        db.query(UserSession)
        .filter(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .update(
            {UserSession.revoked_at: now, UserSession.revocation_reason: "password_reset"},
            synchronize_session=False,
        )
    )
    # A pre-reset password proof must not remain usable to finish a pending MFA
    # challenge after the credential has changed.
    invalidated_challenges = (
        db.query(UserAuthChallenge)
        .filter(
            UserAuthChallenge.user_id == user.id,
            UserAuthChallenge.consumed_at.is_(None),
        )
        .update({UserAuthChallenge.consumed_at: now}, synchronize_session=False)
    )
    # Password change, service-token version increment, browser-session
    # revocation and pending MFA-challenge invalidation commit atomically.
    db.commit()
    log_security_event(
        db=db,
        event_type="password_reset_completed",
        user_id=user.id,
        metadata={"revoked_browser_sessions": revoked, "invalidated_mfa_challenges": invalidated_challenges},
    )
    # Notification failure must never roll back or misreport a completed password change.
    send_password_reset_confirmation_email(user.email, user.name)
    return {"status": "password_reset_successful"}


@router.post("/login")
@limiter.limit("5/minute")
def login(
    payload: LoginPayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    email = str(payload.email).strip().lower()
    ip_address = _client_ip(request)
    enforce_login_throttle(db, email, ip_address)
    set_rls_auth_email_context(db, email)

    user = db.query(User).filter(User.email.ilike(email)).first()
    secret = None
    if user is not None:
        set_rls_user_context(db, user.id)
        secret = db.query(UserAuthSecret).filter(UserAuthSecret.user_id == user.id).first()
    valid_password = bool(
        user is not None
        and secret is not None
        and secret.password_hash
        and verify_password(payload.password, secret.password_hash)
    )
    if not valid_password:
        record_login_failure(db, email, ip_address)
        log_security_event(
            db=db,
            event_type="login_failed",
            user_id=user.id if user else None,
            ip_address=ip_address,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    assert user is not None
    if user.email_verified is not True:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address",
        )

    # Existing bcrypt hashes may correspond to legacy passwords shorter than
    # the new 12-character minimum. Let those users sign in and require a reset
    # before upgrading; never turn a valid legacy login into a 500 response.
    if secret is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if password_hash_needs_upgrade(secret.password_hash) and len(payload.password) >= 12:
        secret.password_hash = hash_password(payload.password)
        db.commit()

    clear_login_failures(db, email, ip_address)
    # The throttle operation switches to a hashed-key context; restore the
    # authenticated user scope before MFA/passkey and membership lookups.
    set_rls_user_context(db, user.id)
    mfa_row = (
        db.query(UserMFAAuthenticator)
        .filter(UserMFAAuthenticator.user_id == user.id)
        .first()
    )
    mfa_enabled = bool(mfa_row and mfa_row.enabled_at)
    passkey_enabled = (
        db.query(UserWebAuthnCredential.id)
        .filter(
            UserWebAuthnCredential.user_id == user.id,
            UserWebAuthnCredential.revoked_at.is_(None),
        )
        .first()
        is not None
    )
    mfa_configured = mfa_enabled or passkey_enabled
    if user_requires_mfa(db, user.id) or mfa_configured:
        purpose = "mfa_login" if mfa_configured else "mfa_enroll"
        challenge = create_auth_challenge(db, user.id, purpose, lifetime_seconds=300)
        log_security_event(db=db, event_type="login_mfa_challenge_issued", user_id=user.id)
        return {
            "status": "mfa_required" if mfa_configured else "mfa_setup_required",
            "mfa_required": True,
            "mfa_setup_required": not mfa_configured,
            "passkey_available": passkey_enabled,
            "totp_available": mfa_enabled,
            "challenge_token": challenge,
        }

    log_security_event(db=db, event_type="login_success", user_id=user.id, ip_address=ip_address)
    return _session_response(db, user, request, response, mfa_verified=False)


@router.post("/mfa/setup")
@limiter.limit("5/minute")
def mfa_setup(
    payload: MFAChallengePayload,
    request: Request,
    db: Session = Depends(get_db),
):
    challenge = get_valid_auth_challenge(db, payload.challenge_token, "mfa_enroll")
    user = db.query(User).filter(User.id == challenge.user_id).first()
    if user is None or user.email_verified is not True:
        raise HTTPException(status_code=401, detail="Authentication challenge is invalid")

    row = (
        db.query(UserMFAAuthenticator)
        .filter(UserMFAAuthenticator.user_id == user.id)
        .with_for_update()
        .first()
    )
    if row is not None and row.enabled_at is not None:
        raise HTTPException(status_code=409, detail="Authenticator is already enabled")
    if row is None:
        secret = generate_totp_secret()
        row = UserMFAAuthenticator(
            user_id=user.id,
            secret_ciphertext=encrypt_totp_secret(secret),
            key_version=1,
            created_at=utc_now(),
            enabled_at=None,
            last_used_step=0,
        )
        db.add(row)
    else:
        # Retried setup requests reuse the same pending secret.
        secret = decrypt_totp_secret(row.secret_ciphertext)
    db.commit()

    uri = build_otpauth_uri(user.email, secret)
    return {
        "status": "mfa_setup_pending",
        "qr_data_url": build_qr_data_url(uri),
        "manual_key_available": True,
        "totp_digits": 6,
        "totp_period_seconds": 30,
    }


@router.post("/mfa/setup/rotate")
@limiter.limit("2/hour")
def mfa_setup_rotate(
    payload: MFAChallengePayload,
    request: Request,
    db: Session = Depends(get_db),
):
    """Rotate an unverified TOTP seed after an exposed QR/manual key or setup failure."""
    challenge = get_valid_auth_challenge(db, payload.challenge_token, "mfa_enroll")
    user = db.query(User).filter(User.id == challenge.user_id).first()
    if user is None or user.email_verified is not True:
        raise HTTPException(status_code=401, detail="Authentication challenge is invalid")
    authenticator = (
        db.query(UserMFAAuthenticator)
        .filter(UserMFAAuthenticator.user_id == user.id)
        .with_for_update()
        .first()
    )
    if authenticator is None or authenticator.enabled_at is not None:
        raise HTTPException(status_code=409, detail="No pending authenticator enrollment can be rotated")
    secret = generate_totp_secret()
    authenticator.secret_ciphertext = encrypt_totp_secret(secret)
    authenticator.last_used_step = 0
    db.commit()
    log_security_event(
        db=db, event_type="mfa_pending_secret_rotated", user_id=user.id,
        ip_address=_client_ip(request),
    )
    uri = build_otpauth_uri(user.email, secret)
    return {
        "status": "mfa_setup_pending",
        "qr_data_url": build_qr_data_url(uri),
        "manual_key_available": True,
        "totp_digits": 6,
        "totp_period_seconds": 30,
    }


@router.post("/mfa/setup/manual-key")
@limiter.limit("3/minute")
def mfa_setup_manual_key(
    payload: MFAChallengePayload,
    request: Request,
    db: Session = Depends(get_db),
):
    """Reveal the pending TOTP seed only after an explicit, rate-limited user action."""
    challenge = get_valid_auth_challenge(db, payload.challenge_token, "mfa_enroll")
    user = db.query(User).filter(User.id == challenge.user_id).first()
    if user is None or user.email_verified is not True:
        raise HTTPException(status_code=401, detail="Authentication challenge is invalid")
    authenticator = (
        db.query(UserMFAAuthenticator)
        .filter(UserMFAAuthenticator.user_id == user.id)
        .with_for_update()
        .first()
    )
    if authenticator is None or authenticator.enabled_at is not None:
        raise HTTPException(status_code=409, detail="No pending authenticator enrollment exists")
    secret = decrypt_totp_secret(authenticator.secret_ciphertext)
    log_security_event(db=db, event_type="mfa_manual_key_revealed", user_id=user.id, ip_address=_client_ip(request))
    return {"manual_key": secret, "warning": "Keep this key private. Anyone with it can generate your authenticator codes."}


@router.post("/mfa/verify")
@limiter.limit("5/minute")
def mfa_verify(
    payload: MFAVerifyPayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    challenge = get_valid_auth_challenge(db, payload.challenge_token)
    user = db.query(User).filter(User.id == challenge.user_id).first()
    if user is None or user.email_verified is not True:
        raise HTTPException(status_code=401, detail="Authentication challenge is invalid")

    authenticator = (
        db.query(UserMFAAuthenticator)
        .filter(UserMFAAuthenticator.user_id == user.id)
        .with_for_update()
        .first()
    )
    if authenticator is None:
        record_challenge_failure(db, challenge)
        raise HTTPException(status_code=401, detail="Authenticator setup is required")

    recovery_codes: list[str] = []
    verified = False
    if challenge.purpose == "mfa_enroll":
        if authenticator.enabled_at is not None:
            raise HTTPException(status_code=400, detail="Authenticator is already enabled")
        secret = decrypt_totp_secret(authenticator.secret_ciphertext)
        accepted_step = verify_totp_code(
            secret,
            payload.code,
            last_used_step=int(authenticator.last_used_step or 0),
        )
        if accepted_step is not None:
            authenticator.enabled_at = utc_now()
            authenticator.last_used_step = accepted_step
            recovery_codes = issue_recovery_codes(db, user.id)
            verified = True
    elif challenge.purpose == "mfa_login":
        if authenticator.enabled_at is None:
            raise HTTPException(status_code=401, detail="Authenticator setup is required")
        secret = decrypt_totp_secret(authenticator.secret_ciphertext)
        accepted_step = verify_totp_code(
            secret,
            payload.code,
            last_used_step=int(authenticator.last_used_step or 0),
        )
        if accepted_step is not None:
            authenticator.last_used_step = accepted_step
            verified = True
        elif consume_recovery_code(db, user.id, payload.code):
            verified = True
    else:
        raise HTTPException(status_code=401, detail="Authentication challenge is invalid")

    if not verified:
        record_challenge_failure(db, challenge)
        raise HTTPException(status_code=401, detail="Code did not match. Confirm the authenticator uses time-based six-digit codes, check your phone clock, and try a fresh code.")

    challenge.consumed_at = utc_now()
    db.commit()
    log_security_event(
        db=db,
        event_type="mfa_enrolled" if challenge.purpose == "mfa_enroll" else "mfa_login_success",
        user_id=user.id,
    )
    result = _session_response(db, user, request, response, mfa_verified=True)
    if recovery_codes:
        result["recovery_codes"] = recovery_codes
        result["recovery_codes_notice"] = "Save these codes now. They are displayed only once."
    return result


# ---------------------------------------------------------------------------
# P0-B.2 WebAuthn / passkeys. Password login remains the first factor; the
# passkey is the privileged-user second factor. TOTP remains a supported fallback.
# ---------------------------------------------------------------------------

class PasskeyRegistrationOptionsPayload(BaseModel):
    display_name: str = Field(default="This device", min_length=1, max_length=120)


class PasskeyChallengePayload(BaseModel):
    challenge_token: str = Field(min_length=32, max_length=512)


class PasskeyRegistrationVerifyPayload(PasskeyChallengePayload):
    credential: dict
    display_name: str = Field(default="This device", min_length=1, max_length=120)


class PasskeyLoginOptionsPayload(PasskeyChallengePayload):
    pass


class PasskeyLoginVerifyPayload(BaseModel):
    challenge_token: str = Field(min_length=32, max_length=512)
    parent_challenge_token: str = Field(min_length=32, max_length=512)
    credential: dict


def _passkey_runtime_config(request: Request) -> tuple[str, str, str]:
    rp_id = str(os.getenv("TTL_WEBAUTHN_RP_ID", "")).strip().lower()
    rp_name = str(os.getenv("TTL_WEBAUTHN_RP_NAME", "Trading Truth Layer")).strip()
    allowed_origins = {
        item.strip().rstrip("/")
        for item in str(os.getenv("TTL_WEBAUTHN_ORIGINS", "")).split(",")
        if item.strip()
    }
    origin = str(request.headers.get("origin", "")).strip().rstrip("/")
    if not rp_id or not allowed_origins:
        raise HTTPException(
            status_code=503,
            detail="Passkeys are not configured. Set TTL_WEBAUTHN_RP_ID and TTL_WEBAUTHN_ORIGINS.",
        )
    if not origin or origin not in allowed_origins:
        raise HTTPException(status_code=403, detail="Untrusted WebAuthn origin")
    return rp_id, rp_name, origin


def _require_recent_mfa(session: UserSession) -> None:
    verified_at = session.mfa_verified_at
    if verified_at is None:
        raise HTTPException(status_code=403, detail="Recent multi-factor verification is required")
    if verified_at.tzinfo is None:
        verified_at = verified_at.replace(tzinfo=utc_now().tzinfo)
    if verified_at < utc_now() - timedelta(minutes=15):
        raise HTTPException(status_code=403, detail="Please verify MFA again before managing passkeys")


def _step_up_challenge_matches_session(challenge: UserAuthChallenge, browser_session: UserSession) -> None:
    """Require a step-up challenge to belong to this exact browser session."""
    if challenge.user_id != browser_session.user_id or challenge.purpose != "mfa_step_up":
        raise HTTPException(status_code=401, detail="Step-up challenge is invalid or expired")
    try:
        metadata = json.loads(challenge.metadata_json or "{}")
        bound_session_id = int(metadata.get("session_id"))
    except (TypeError, ValueError, json.JSONDecodeError, AttributeError):
        raise HTTPException(status_code=401, detail="Step-up challenge is invalid or expired")
    if bound_session_id != browser_session.id:
        raise HTTPException(status_code=401, detail="Step-up challenge belongs to a different session")


def _lock_live_browser_session(db: Session, browser_session: UserSession) -> UserSession:
    now = utc_now()
    row = (
        db.query(UserSession)
        .filter(
            UserSession.id == browser_session.id,
            UserSession.user_id == browser_session.user_id,
            UserSession.revoked_at.is_(None),
            UserSession.idle_expires_at > now,
            UserSession.absolute_expires_at > now,
        )
        .with_for_update()
        .first()
    )
    if row is None:
        raise HTTPException(status_code=401, detail="Browser session is no longer active")
    return row


def _record_step_up_failure(db: Session, user_id: int, request: Request, method: str) -> None:
    log_security_event(
        db=db,
        event_type="mfa_step_up_failed",
        user_id=user_id,
        ip_address=_client_ip(request),
        metadata={"method": method},
    )


def _complete_step_up(
    db: Session,
    challenge: UserAuthChallenge,
    browser_session: UserSession,
    request: Request,
    method: str,
    *,
    child_challenge: UserAuthChallenge | None = None,
) -> dict:
    now = utc_now()
    live_session = _lock_live_browser_session(db, browser_session)
    challenge.consumed_at = now
    if child_challenge is not None:
        child_challenge.consumed_at = now
    live_session.mfa_verified_at = now
    db.commit()
    log_security_event(
        db=db,
        event_type="mfa_step_up_success",
        user_id=browser_session.user_id,
        ip_address=_client_ip(request),
        metadata={"session_id": live_session.id, "method": method},
    )
    return {
        "status": "mfa_step_up_verified",
        "mfa_verified_at": now.isoformat(),
        "method": method,
    }


def _masked_session_ip(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = ipaddress.ip_address(str(value).strip())
    except ValueError:
        return None
    if isinstance(parsed, ipaddress.IPv4Address):
        parts = str(parsed).split(".")
        return ".".join(parts[:3] + ["x"])
    return ":".join(parsed.exploded.split(":")[:4]) + "::"


def _safe_user_agent(value: str | None) -> str | None:
    if not value:
        return None
    # Strip control characters and bound the value before returning it to the UI.
    cleaned = "".join(ch for ch in str(value) if ch >= " " and ch != "\x7f")
    return cleaned[:300] or None


def _create_webauthn_challenge(
    db: Session, user_id: int, purpose: str, challenge: str, *, parent_challenge_id: int | None = None
) -> str:
    raw = secrets.token_urlsafe(40)
    row = UserAuthChallenge(
        user_id=user_id,
        token_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        purpose=purpose,
        created_at=utc_now(),
        expires_at=utc_now() + timedelta(minutes=3),
        attempts=0,
        metadata_json=json.dumps({
            "challenge": challenge,
            "parent_challenge_id": parent_challenge_id,
        }),
    )
    db.add(row)
    db.commit()
    return raw


def _load_webauthn_challenge(db: Session, raw_token: str, purpose: str) -> UserAuthChallenge:
    token_hash = hashlib.sha256(str(raw_token).encode("utf-8")).hexdigest()
    set_rls_auth_challenge_context(db, token_hash)
    row = (
        db.query(UserAuthChallenge)
        .filter(UserAuthChallenge.token_hash == token_hash)
        .with_for_update()
        .first()
    )
    now = utc_now()
    if (
        row is None or row.purpose != purpose or row.consumed_at is not None
        or row.expires_at is None or row.expires_at <= now or int(row.attempts or 0) >= 5
    ):
        raise HTTPException(status_code=401, detail="Passkey challenge is invalid or expired")
    set_rls_user_context(db, row.user_id)
    return row


def _require_webauthn_dependency() -> None:
    try:
        import webauthn  # noqa: F401
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="Passkey dependency is missing. Install webauthn==3.0.1.") from exc


@router.post("/passkeys/registration/options")
@limiter.limit("5/minute")
def passkey_registration_options(
    payload: PasskeyRegistrationOptionsPayload,
    request: Request,
    db: Session = Depends(get_db),
):
    _require_webauthn_dependency()
    _rp_id, rp_name, _origin = _passkey_runtime_config(request)
    _raw_session, browser_session = require_browser_session(request, db)
    _require_recent_mfa(browser_session)
    user = db.query(User).filter(User.id == browser_session.user_id).first()
    if user is None or user.email_verified is not True:
        raise HTTPException(status_code=401, detail="Authenticated user is unavailable")
    all_existing = (
        db.query(UserWebAuthnCredential)
        .filter(UserWebAuthnCredential.user_id == user.id)
        .all()
    )
    existing = [row for row in all_existing if row.revoked_at is None]
    if len(existing) >= 10:
        raise HTTPException(status_code=409, detail="Maximum of ten active passkeys reached")
    try:
        public_key = build_passkey_registration_options(
            rp_id=_rp_id,
            rp_name=rp_name,
            user_id=user.id,
            user_name=user.email,
            display_name=user.name or user.email,
            excluded_credential_ids=[row.credential_id for row in all_existing],
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    handle = _create_webauthn_challenge(
        db, user.id, "webauthn_register", public_key["challenge"]
    )
    return {"challenge_token": handle, "public_key": public_key}


@router.post("/passkeys/registration/verify")
@limiter.limit("5/minute")
def passkey_registration_verify(
    payload: PasskeyRegistrationVerifyPayload,
    request: Request,
    db: Session = Depends(get_db),
):
    _require_webauthn_dependency()
    rp_id, _rp_name, origin = _passkey_runtime_config(request)
    _raw_session, browser_session = require_browser_session(request, db)
    _require_recent_mfa(browser_session)
    challenge = _load_webauthn_challenge(db, payload.challenge_token, "webauthn_register")
    if challenge.user_id != browser_session.user_id:
        raise HTTPException(status_code=401, detail="Passkey challenge is invalid")
    metadata = json.loads(challenge.metadata_json or "{}")
    try:
        verification = verify_passkey_registration(
            credential=payload.credential,
            challenge=str(metadata.get("challenge", "")),
            rp_id=rp_id,
            origin=origin,
        )
    except Exception as exc:
        challenge.attempts = int(challenge.attempts or 0) + 1
        if challenge.attempts >= 5:
            challenge.consumed_at = utc_now()
        db.commit()
        raise HTTPException(status_code=400, detail="Passkey registration could not be verified. Retry the registration ceremony.") from exc
    credential_id = credential_id_to_text(verification.credential_id)
    if db.query(UserWebAuthnCredential.id).filter(UserWebAuthnCredential.credential_id == credential_id).first():
        raise HTTPException(status_code=409, detail="This passkey is already registered")
    active_count = db.query(UserWebAuthnCredential.id).filter(
        UserWebAuthnCredential.user_id == browser_session.user_id,
        UserWebAuthnCredential.revoked_at.is_(None),
    ).count()
    if active_count >= 10:
        raise HTTPException(status_code=409, detail="Maximum of ten active passkeys reached")
    response_data = payload.credential.get("response") or {}
    transports = response_data.get("transports") or []
    if not isinstance(transports, list):
        transports = []
    row = UserWebAuthnCredential(
        user_id=browser_session.user_id,
        credential_id=credential_id,
        credential_public_key=public_key_to_text(verification.credential_public_key),
        sign_count=int(verification.sign_count or 0),
        transports=[str(value) for value in transports if isinstance(value, str)],
        device_type=enum_text(getattr(verification, "credential_device_type", None)),
        backed_up=bool(getattr(verification, "credential_backed_up", False)),
        display_name=payload.display_name.strip() or "This device",
        created_at=utc_now(),
    )
    db.add(row)
    challenge.consumed_at = utc_now()
    db.commit()
    log_security_event(db=db, event_type="passkey_registered", user_id=browser_session.user_id, ip_address=_client_ip(request))
    return {"status": "passkey_registered", "passkey": {"id": row.id, "display_name": row.display_name}}


@router.get("/passkeys")
def list_passkeys(request: Request, db: Session = Depends(get_db)):
    _raw_session, browser_session = require_browser_session(request, db)
    rows = (
        db.query(UserWebAuthnCredential)
        .filter(
            UserWebAuthnCredential.user_id == browser_session.user_id,
            UserWebAuthnCredential.revoked_at.is_(None),
        )
        .order_by(UserWebAuthnCredential.created_at.desc())
        .all()
    )
    return {"passkeys": [
        {
            "id": row.id,
            "display_name": row.display_name,
            "device_type": row.device_type,
            "backed_up": row.backed_up,
            "transports": row.transports or [],
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
        }
        for row in rows
    ]}


@router.delete("/passkeys/{passkey_id}")
@limiter.limit("5/minute")
def revoke_passkey(passkey_id: int, request: Request, db: Session = Depends(get_db)):
    _raw_session, browser_session = require_browser_session(request, db)
    _require_recent_mfa(browser_session)
    row = (
        db.query(UserWebAuthnCredential)
        .filter(
            UserWebAuthnCredential.id == passkey_id,
            UserWebAuthnCredential.user_id == browser_session.user_id,
            UserWebAuthnCredential.revoked_at.is_(None),
        )
        .with_for_update()
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Passkey not found")
    other_passkeys = db.query(UserWebAuthnCredential.id).filter(
        UserWebAuthnCredential.user_id == browser_session.user_id,
        UserWebAuthnCredential.revoked_at.is_(None),
        UserWebAuthnCredential.id != row.id,
    ).count()
    totp_enabled = db.query(UserMFAAuthenticator.id).filter(
        UserMFAAuthenticator.user_id == browser_session.user_id,
        UserMFAAuthenticator.enabled_at.is_not(None),
    ).first() is not None
    if user_requires_mfa(db, browser_session.user_id) and not totp_enabled and other_passkeys == 0:
        raise HTTPException(status_code=409, detail="Cannot remove the last active MFA factor from a privileged account")
    row.revoked_at = utc_now()
    db.commit()
    log_security_event(db=db, event_type="passkey_revoked", user_id=browser_session.user_id, ip_address=_client_ip(request))
    return {"status": "passkey_revoked"}


@router.post("/mfa/passkey/options")
@limiter.limit("5/minute")
def mfa_passkey_options(
    payload: PasskeyLoginOptionsPayload,
    request: Request,
    db: Session = Depends(get_db),
):
    _require_webauthn_dependency()
    rp_id, _rp_name, _origin = _passkey_runtime_config(request)
    parent = get_valid_auth_challenge(db, payload.challenge_token, "mfa_login")
    rows = db.query(UserWebAuthnCredential).filter(
        UserWebAuthnCredential.user_id == parent.user_id,
        UserWebAuthnCredential.revoked_at.is_(None),
    ).all()
    if not rows:
        raise HTTPException(status_code=404, detail="No active passkey is registered for this account")
    try:
        public_key = build_passkey_authentication_options(
            rp_id=rp_id,
            credentials=[
                {"credential_id": row.credential_id, "transports": row.transports or []}
                for row in rows
            ],
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    handle = _create_webauthn_challenge(
        db, parent.user_id, "webauthn_login", public_key["challenge"],
        parent_challenge_id=parent.id,
    )
    return {"challenge_token": handle, "public_key": public_key}


@router.post("/mfa/passkey/verify")
@limiter.limit("5/minute")
def mfa_passkey_verify(
    payload: PasskeyLoginVerifyPayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    _require_webauthn_dependency()
    rp_id, _rp_name, origin = _passkey_runtime_config(request)
    passkey_challenge = _load_webauthn_challenge(db, payload.challenge_token, "webauthn_login")
    metadata = json.loads(passkey_challenge.metadata_json or "{}")
    parent = (
        db.query(UserAuthChallenge)
        .filter(
            UserAuthChallenge.id == metadata.get("parent_challenge_id"),
            UserAuthChallenge.user_id == passkey_challenge.user_id,
            UserAuthChallenge.purpose == "mfa_login",
        )
        .with_for_update()
        .first()
    )
    now = utc_now()
    supplied_parent_hash = hashlib.sha256(payload.parent_challenge_token.encode("utf-8")).hexdigest()
    if (
        parent is None or not secrets.compare_digest(str(parent.token_hash), supplied_parent_hash)
        or parent.consumed_at is not None or parent.expires_at is None
        or parent.expires_at <= now or int(parent.attempts or 0) >= 5
    ):
        raise HTTPException(status_code=401, detail="Original MFA challenge is invalid or expired. Sign in again.")
    credential = payload.credential
    credential_id = str(credential.get("id") or "")
    row = db.query(UserWebAuthnCredential).filter(
        UserWebAuthnCredential.user_id == passkey_challenge.user_id,
        UserWebAuthnCredential.credential_id == credential_id,
        UserWebAuthnCredential.revoked_at.is_(None),
    ).with_for_update().first()
    if row is None:
        passkey_challenge.attempts = int(passkey_challenge.attempts or 0) + 1
        db.commit()
        raise HTTPException(status_code=401, detail="Passkey was not recognized for this account")
    try:
        verification = verify_passkey_authentication(
            credential=credential,
            challenge=str(metadata.get("challenge", "")),
            rp_id=rp_id,
            origin=origin,
            credential_public_key=row.credential_public_key,
            current_sign_count=int(row.sign_count or 0),
        )
    except Exception as exc:
        passkey_challenge.attempts = int(passkey_challenge.attempts or 0) + 1
        if passkey_challenge.attempts >= 5:
            passkey_challenge.consumed_at = utc_now()
        db.commit()
        raise HTTPException(status_code=401, detail="Passkey verification failed. Retry with a fresh login challenge.") from exc
    row.sign_count = int(verification.new_sign_count or 0)
    row.last_used_at = utc_now()
    row.device_type = enum_text(getattr(verification, "credential_device_type", None)) or row.device_type
    row.backed_up = bool(getattr(verification, "credential_backed_up", row.backed_up))
    passkey_challenge.consumed_at = utc_now()
    parent.consumed_at = utc_now()
    db.commit()
    user = db.query(User).filter(User.id == row.user_id).first()
    if user is None or user.email_verified is not True:
        raise HTTPException(status_code=401, detail="Authenticated user is unavailable")
    log_security_event(db=db, event_type="mfa_passkey_login_success", user_id=user.id, ip_address=_client_ip(request))
    return _session_response(db, user, request, response, mfa_verified=True)


@router.post("/mfa/step-up/challenge")
@limiter.limit("5/minute")
def mfa_step_up_challenge(request: Request, db: Session = Depends(get_db)):
    """Issue a short-lived MFA challenge bound to the caller's current session."""
    _raw_token, browser_session = require_browser_session(request, db)
    set_rls_user_context(db, browser_session.user_id)

    authenticator = (
        db.query(UserMFAAuthenticator)
        .filter(UserMFAAuthenticator.user_id == browser_session.user_id)
        .first()
    )
    totp_available = bool(authenticator and authenticator.enabled_at is not None)
    passkey_available = (
        db.query(UserWebAuthnCredential.id)
        .filter(
            UserWebAuthnCredential.user_id == browser_session.user_id,
            UserWebAuthnCredential.revoked_at.is_(None),
        )
        .first()
        is not None
    )
    if not totp_available and not passkey_available:
        raise HTTPException(
            status_code=409,
            detail="No active MFA factor is configured. Complete MFA setup before using step-up verification.",
        )

    challenge = create_auth_challenge(
        db,
        browser_session.user_id,
        "mfa_step_up",
        lifetime_seconds=180,
        metadata={"session_id": browser_session.id},
    )
    log_security_event(
        db=db,
        event_type="mfa_step_up_challenge_issued",
        user_id=browser_session.user_id,
        ip_address=_client_ip(request),
        metadata={"session_id": browser_session.id},
    )
    return {
        "challenge_token": challenge,
        "expires_in_seconds": 180,
        "totp_available": totp_available,
        "passkey_available": passkey_available,
    }


@router.post("/mfa/step-up/verify")
@limiter.limit("5/minute")
def mfa_step_up_verify(
    payload: MFAVerifyPayload,
    request: Request,
    db: Session = Depends(get_db),
):
    """Verify TOTP/recovery code and refresh MFA freshness without replacing the session."""
    _raw_token, browser_session = require_browser_session(request, db)
    challenge = get_valid_auth_challenge(db, payload.challenge_token, "mfa_step_up")
    _step_up_challenge_matches_session(challenge, browser_session)

    authenticator = (
        db.query(UserMFAAuthenticator)
        .filter(UserMFAAuthenticator.user_id == browser_session.user_id)
        .with_for_update()
        .first()
    )
    verified = False
    method = "totp"
    if authenticator is not None and authenticator.enabled_at is not None:
        secret = decrypt_totp_secret(authenticator.secret_ciphertext)
        accepted_step = verify_totp_code(
            secret,
            payload.code,
            last_used_step=int(authenticator.last_used_step or 0),
        )
        if accepted_step is not None:
            authenticator.last_used_step = accepted_step
            verified = True
    if not verified and consume_recovery_code(db, browser_session.user_id, payload.code):
        verified = True
        method = "recovery_code"

    if not verified:
        record_challenge_failure(db, challenge)
        _record_step_up_failure(db, browser_session.user_id, request, "totp_or_recovery_code")
        raise HTTPException(status_code=401, detail="MFA code did not match or the challenge expired")

    return _complete_step_up(db, challenge, browser_session, request, method)


@router.post("/mfa/step-up/passkey/options")
@limiter.limit("5/minute")
def mfa_step_up_passkey_options(
    payload: PasskeyLoginOptionsPayload,
    request: Request,
    db: Session = Depends(get_db),
):
    """Start a WebAuthn assertion bound to an active MFA step-up challenge."""
    _require_webauthn_dependency()
    rp_id, _rp_name, _origin = _passkey_runtime_config(request)
    _raw_token, browser_session = require_browser_session(request, db)
    parent = get_valid_auth_challenge(db, payload.challenge_token, "mfa_step_up")
    _step_up_challenge_matches_session(parent, browser_session)

    credentials = db.query(UserWebAuthnCredential).filter(
        UserWebAuthnCredential.user_id == browser_session.user_id,
        UserWebAuthnCredential.revoked_at.is_(None),
    ).all()
    if not credentials:
        raise HTTPException(status_code=404, detail="No active passkey is registered for this account")
    public_key = build_passkey_authentication_options(
        rp_id=rp_id,
        credentials=[
            {"credential_id": row.credential_id, "transports": row.transports or []}
            for row in credentials
        ],
    )
    handle = _create_webauthn_challenge(
        db,
        browser_session.user_id,
        "webauthn_step_up",
        public_key["challenge"],
        parent_challenge_id=parent.id,
    )
    return {"challenge_token": handle, "public_key": public_key}


@router.post("/mfa/step-up/passkey/verify")
@limiter.limit("5/minute")
def mfa_step_up_passkey_verify(
    payload: PasskeyLoginVerifyPayload,
    request: Request,
    db: Session = Depends(get_db),
):
    """Verify a passkey for the current session without issuing a new cookie."""
    _require_webauthn_dependency()
    rp_id, _rp_name, origin = _passkey_runtime_config(request)
    _raw_token, browser_session = require_browser_session(request, db)
    passkey_challenge = _load_webauthn_challenge(db, payload.challenge_token, "webauthn_step_up")
    metadata = json.loads(passkey_challenge.metadata_json or "{}")
    parent = (
        db.query(UserAuthChallenge)
        .filter(
            UserAuthChallenge.id == metadata.get("parent_challenge_id"),
            UserAuthChallenge.user_id == browser_session.user_id,
            UserAuthChallenge.purpose == "mfa_step_up",
        )
        .with_for_update()
        .first()
    )
    now = utc_now()
    supplied_parent_hash = hashlib.sha256(payload.parent_challenge_token.encode("utf-8")).hexdigest()
    if (
        passkey_challenge.user_id != browser_session.user_id
        or parent is None
        or not secrets.compare_digest(str(parent.token_hash), supplied_parent_hash)
        or parent.consumed_at is not None
        or parent.expires_at is None
        or parent.expires_at <= now
        or int(parent.attempts or 0) >= 5
    ):
        raise HTTPException(status_code=401, detail="Step-up challenge is invalid or expired")
    _step_up_challenge_matches_session(parent, browser_session)

    credential_id = str(payload.credential.get("id") or "")
    credential_row = (
        db.query(UserWebAuthnCredential)
        .filter(
            UserWebAuthnCredential.user_id == browser_session.user_id,
            UserWebAuthnCredential.credential_id == credential_id,
            UserWebAuthnCredential.revoked_at.is_(None),
        )
        .with_for_update()
        .first()
    )
    if credential_row is None:
        passkey_challenge.attempts = int(passkey_challenge.attempts or 0) + 1
        parent.attempts = int(parent.attempts or 0) + 1
        if passkey_challenge.attempts >= 5 or parent.attempts >= 5:
            passkey_challenge.consumed_at = now
            parent.consumed_at = now
        db.commit()
        _record_step_up_failure(db, browser_session.user_id, request, "passkey")
        raise HTTPException(status_code=401, detail="Passkey was not recognized for this account")

    try:
        verification = verify_passkey_authentication(
            credential=payload.credential,
            challenge=str(metadata.get("challenge", "")),
            rp_id=rp_id,
            origin=origin,
            credential_public_key=credential_row.credential_public_key,
            current_sign_count=int(credential_row.sign_count or 0),
        )
    except Exception as exc:
        passkey_challenge.attempts = int(passkey_challenge.attempts or 0) + 1
        parent.attempts = int(parent.attempts or 0) + 1
        if passkey_challenge.attempts >= 5 or parent.attempts >= 5:
            passkey_challenge.consumed_at = now
            parent.consumed_at = now
        db.commit()
        _record_step_up_failure(db, browser_session.user_id, request, "passkey")
        raise HTTPException(status_code=401, detail="Passkey verification failed. Start a fresh step-up challenge.") from exc

    live_session = _lock_live_browser_session(db, browser_session)
    credential_row.sign_count = int(verification.new_sign_count or 0)
    credential_row.last_used_at = now
    credential_row.device_type = enum_text(getattr(verification, "credential_device_type", None)) or credential_row.device_type
    credential_row.backed_up = bool(getattr(verification, "credential_backed_up", credential_row.backed_up))
    passkey_challenge.consumed_at = now
    parent.consumed_at = now
    live_session.mfa_verified_at = now
    db.commit()
    log_security_event(
        db=db,
        event_type="mfa_step_up_success",
        user_id=browser_session.user_id,
        ip_address=_client_ip(request),
        metadata={"session_id": live_session.id, "method": "passkey"},
    )
    return {
        "status": "mfa_step_up_verified",
        "mfa_verified_at": now.isoformat(),
        "method": "passkey",
    }


@router.get("/sessions")
def list_browser_sessions(request: Request, db: Session = Depends(get_db)):
    """List only active sessions belonging to the current browser-session user."""
    _raw_token, browser_session = require_browser_session(request, db)
    now = utc_now()
    rows = (
        db.query(UserSession)
        .filter(
            UserSession.user_id == browser_session.user_id,
            UserSession.revoked_at.is_(None),
            UserSession.idle_expires_at > now,
            UserSession.absolute_expires_at > now,
        )
        .order_by(UserSession.last_seen_at.desc(), UserSession.id.desc())
        .limit(50)
        .all()
    )
    return {
        "sessions": [
            {
                "id": row.id,
                "is_current": row.id == browser_session.id,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "last_seen_at": row.last_seen_at.isoformat() if row.last_seen_at else None,
                "idle_expires_at": row.idle_expires_at.isoformat() if row.idle_expires_at else None,
                "absolute_expires_at": row.absolute_expires_at.isoformat() if row.absolute_expires_at else None,
                "mfa_verified_at": row.mfa_verified_at.isoformat() if row.mfa_verified_at else None,
                "ip_address_masked": _masked_session_ip(row.ip_address),
                "user_agent": _safe_user_agent(row.user_agent),
            }
            for row in rows
        ],
        "truncated": len(rows) == 50,
    }


@router.delete("/sessions/{session_id}")
@limiter.limit("5/minute")
def revoke_browser_session_by_id(
    session_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    """Revoke one other session; the current session must use logout instead."""
    _raw_token, browser_session = require_browser_session(request, db)
    _require_recent_mfa(browser_session)
    if session_id == browser_session.id:
        raise HTTPException(status_code=409, detail="Use logout to end the current session")
    target = (
        db.query(UserSession)
        .filter(
            UserSession.id == session_id,
            UserSession.user_id == browser_session.user_id,
            UserSession.revoked_at.is_(None),
        )
        .with_for_update()
        .first()
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Active session not found")
    now = utc_now()
    target.revoked_at = now
    target.revocation_reason = "user_revoked"
    db.commit()
    log_security_event(
        db=db,
        event_type="session_revoked",
        user_id=browser_session.user_id,
        ip_address=_client_ip(request),
        metadata={"session_id": target.id, "reason": "user_revoked"},
    )
    return {"status": "session_revoked", "session_id": target.id}


@router.post("/sessions/revoke-others")
@limiter.limit("5/minute")
def revoke_other_browser_sessions(request: Request, db: Session = Depends(get_db)):
    """Revoke every other active session while preserving this browser session."""
    _raw_token, browser_session = require_browser_session(request, db)
    _require_recent_mfa(browser_session)
    rows = (
        db.query(UserSession)
        .filter(
            UserSession.user_id == browser_session.user_id,
            UserSession.id != browser_session.id,
            UserSession.revoked_at.is_(None),
        )
        .with_for_update()
        .all()
    )
    now = utc_now()
    for row in rows:
        row.revoked_at = now
        row.revocation_reason = "user_revoked_others"
    db.commit()
    log_security_event(
        db=db,
        event_type="sessions_revoked_others",
        user_id=browser_session.user_id,
        ip_address=_client_ip(request),
        metadata={"revoked_count": len(rows)},
    )
    return {"status": "other_sessions_revoked", "revoked_count": len(rows)}


@router.get("/security-events")
def list_account_security_events(request: Request, db: Session = Depends(get_db)):
    """Read only this user's account-security audit events under RLS."""
    _raw_token, browser_session = require_browser_session(request, db)
    rows = (
        db.query(AuditEvent)
        .filter(
            AuditEvent.provenance_scope == "ACCOUNT_SECURITY",
            AuditEvent.workspace_id.is_(None),
            AuditEvent.entity_type == "security",
            AuditEvent.entity_id == str(browser_session.user_id),
        )
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(50)
        .all()
    )
    return {
        "events": [
            {"id": row.id, "event_type": row.event_type, "created_at": row.created_at.isoformat()}
            for row in rows
        ]
    }


@router.get("/csrf")
def get_csrf_token(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    # The response is bound to the current HttpOnly session cookie and must
    # never be stored by browsers, service workers, proxies or shared caches.
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    vary_values = [value.strip() for value in response.headers.get("Vary", "").split(",") if value.strip()]
    if not any(value.lower() == "cookie" for value in vary_values):
        vary_values.append("Cookie")
    response.headers["Vary"] = ", ".join(vary_values)
    raw_token, _session = require_browser_session(request, db)
    return {"csrf_token": csrf_token_for_session(raw_token)}


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    raw_token = request.cookies.get(session_cookie_name())
    revoke_browser_session(db, raw_token, response, reason="logout")
    return {"status": "logged_out"}


@router.get("/me")
def me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return {
        "user": serialize_user(current_user),
        "workspaces": get_user_workspaces(db, current_user.id),
    }
