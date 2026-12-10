from __future__ import annotations

import base64
import hashlib
import json
import io
import secrets
import os
from datetime import timedelta
from urllib.parse import quote

import qrcode
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.user_auth_challenge import UserAuthChallenge
from app.models.user_mfa_authenticator import UserMFAAuthenticator
from app.models.user_mfa_recovery_code import UserMFARecoveryCode
from app.models.workspace_membership import WorkspaceMembership
from app.models.authorization_v2_grant import AuthorizationV2Grant
from app.models.user import User
from app.core.rls_context import set_rls_auth_challenge_context, set_rls_user_context
from app.services.authentication_v2.sessions import utc_now
from app.services.authentication_v2.totp import totp_for_step, verify_totp_code


def _encryption_key() -> bytes:
    encoded = os.getenv("TTL_MFA_ENCRYPTION_KEY")
    if not encoded:
        raise RuntimeError("TTL_MFA_ENCRYPTION_KEY is not configured")
    try:
        key = base64.b64decode(str(encoded), validate=True)
    except Exception as exc:
        raise RuntimeError("TTL_MFA_ENCRYPTION_KEY must be valid Base64") from exc
    if len(key) != 32:
        raise RuntimeError("TTL_MFA_ENCRYPTION_KEY must decode to exactly 32 bytes")
    return key


def encrypt_totp_secret(secret: str) -> str:
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(_encryption_key()).encrypt(nonce, secret.encode("ascii"), None)
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_totp_secret(ciphertext: str) -> str:
    raw = base64.urlsafe_b64decode(ciphertext.encode("ascii"))
    if len(raw) < 29:
        raise RuntimeError("Stored MFA secret ciphertext is invalid")
    nonce, encrypted = raw[:12], raw[12:]
    return AESGCM(_encryption_key()).decrypt(nonce, encrypted, None).decode("ascii")


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def build_otpauth_uri(email: str, secret: str) -> str:
    issuer = str(os.getenv("MFA_TOTP_ISSUER", "Trading Truth Layer"))
    label = f"{issuer}:{email}"
    return (
        f"otpauth://totp/{quote(label, safe='')}?secret={secret}"
        f"&issuer={quote(issuer, safe='')}&algorithm=SHA1&digits=6&period=30"
    )


def build_qr_data_url(otpauth_uri: str) -> str:
    image = qrcode.make(otpauth_uri)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def is_sensitive_capability(capability: str) -> bool:
    value = str(capability or "").strip().lower()
    if not value:
        return False
    explicit = {
        "workspace.admin.manage",
        "membership.manage",
        "role.manage",
        "authorization.grant.manage",
        "evidence.acquisition.manage",
        "provider.reporting.manage",
        "investigation.report.approve",
        "investigation.report.manage",
        "investigation.case.manage",
        "claim.publish",
        "claim.lock",
    }
    return (
        value in explicit
        or value.endswith((".manage", ".approve", ".publish", ".lock", ".revoke", ".delete"))
    )


def user_requires_mfa(db: Session, user_id: int) -> bool:
    """Require MFA for privileged global/workspace roles or active sensitive grants."""
    from app.services.dashboard_v2.diagnostics import timed_stage

    privileged_roles = {
        "owner",
        "operator",
        "auditor",
        "institutional_governor",
        "evidence_officer",
        "claim_operations_officer",
        "verification_officer",
        "intelligence_analyst",
        "independent_reviewer",
    }
    with timed_stage("authentication.mfa.global_role_query"):
        global_role = (
            db.query(User.role)
            .filter(User.id == user_id)
            .scalar()
        )
    if str(global_role or "").strip().lower() in privileged_roles:
        return True

    with timed_stage("authentication.mfa.privileged_membership_query"):
        membership = (
            db.query(WorkspaceMembership.id)
            .filter(
                WorkspaceMembership.user_id == user_id,
                WorkspaceMembership.role.in_(privileged_roles),
            )
            .first()
        )
    if membership:
        return True

    now = utc_now()
    with timed_stage("authentication.mfa.active_sensitive_grants_query"):
        grants = (
            db.query(AuthorizationV2Grant.capability)
            .filter(
                AuthorizationV2Grant.principal_kind == "internal_user",
                AuthorizationV2Grant.principal_id == str(user_id),
                AuthorizationV2Grant.status == "active",
                AuthorizationV2Grant.revoked_at.is_(None),
                or_(AuthorizationV2Grant.effective_at.is_(None), AuthorizationV2Grant.effective_at <= now),
                or_(AuthorizationV2Grant.expires_at.is_(None), AuthorizationV2Grant.expires_at > now),
            )
            .all()
        )
    return any(is_sensitive_capability(row[0]) for row in grants)


def create_auth_challenge(
    db: Session,
    user_id: int,
    purpose: str,
    *,
    lifetime_seconds: int = 300,
    metadata: dict | None = None,
) -> str:
    raw = secrets.token_urlsafe(40)
    row = UserAuthChallenge(
        user_id=user_id,
        token_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        purpose=purpose,
        created_at=utc_now(),
        expires_at=utc_now() + timedelta(seconds=lifetime_seconds),
        attempts=0,
        metadata_json=(
            json.dumps(metadata, separators=(",", ":"), ensure_ascii=True)
            if metadata is not None else None
        ),
    )
    db.add(row)
    db.commit()
    return raw


def get_valid_auth_challenge(db: Session, raw_token: str, purpose: str | None = None) -> UserAuthChallenge:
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
        row is None
        or row.consumed_at is not None
        or row.expires_at is None
        or row.expires_at <= now
        or row.attempts >= 5
        or (purpose is not None and row.purpose != purpose)
    ):
        raise HTTPException(status_code=401, detail="Authentication challenge is invalid or expired")
    set_rls_user_context(db, row.user_id)
    return row


def record_challenge_failure(db: Session, challenge: UserAuthChallenge) -> None:
    challenge.attempts = int(challenge.attempts or 0) + 1
    if challenge.attempts >= 5:
        challenge.consumed_at = utc_now()
    db.commit()


def issue_recovery_codes(db: Session, user_id: int, *, count: int = 10) -> list[str]:
    # Invalidate prior unused codes without physically deleting security history.
    db.query(UserMFARecoveryCode).filter(
        UserMFARecoveryCode.user_id == user_id,
        UserMFARecoveryCode.used_at.is_(None),
    ).update(
        {UserMFARecoveryCode.used_at: utc_now()},
        synchronize_session=False,
    )
    codes: list[str] = []
    for _ in range(count):
        raw = secrets.token_hex(8).upper()
        display = "-".join((raw[0:4], raw[4:8], raw[8:12], raw[12:16]))
        digest = hashlib.sha256(raw.encode("ascii")).hexdigest()
        db.add(UserMFARecoveryCode(user_id=user_id, code_hash=digest, created_at=utc_now()))
        codes.append(display)
    return codes


def consume_recovery_code(db: Session, user_id: int, supplied_code: str) -> bool:
    normalized = "".join(ch for ch in str(supplied_code).upper() if ch.isalnum())
    if len(normalized) != 16:
        return False
    digest = hashlib.sha256(normalized.encode("ascii")).hexdigest()
    row = (
        db.query(UserMFARecoveryCode)
        .filter(
            UserMFARecoveryCode.user_id == user_id,
            UserMFARecoveryCode.code_hash == digest,
            UserMFARecoveryCode.used_at.is_(None),
        )
        .with_for_update()
        .first()
    )
    if row is None:
        return False
    row.used_at = utc_now()
    return True
