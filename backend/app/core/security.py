from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import hashlib
import secrets

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(
    schemes=["argon2", "bcrypt"],
    deprecated=["bcrypt"],
    argon2__type="ID",
    argon2__memory_cost=65536,
    argon2__time_cost=3,
    argon2__parallelism=2,
)


def hash_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < 12:
        raise ValueError("Password must contain at least 12 characters")
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return pwd_context.verify(password, password_hash)
    except (ValueError, TypeError):
        return False


def password_hash_needs_upgrade(password_hash: str) -> bool:
    try:
        return pwd_context.needs_update(password_hash)
    except (ValueError, TypeError):
        return True


def create_access_token(
    subject: str,
    extra: Optional[Dict[str, Any]] = None,
    *,
    auth_version: int = 1,
) -> str:
    """Mint a service-client JWT. Interactive browsers use opaque sessions, never this JWT."""
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload: Dict[str, Any] = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "auth_type": "service",
        "auth_version": int(auth_version),
    }
    reserved = set(payload)
    if extra:
        for key, value in extra.items():
            if key not in reserved:
                payload[key] = value
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> Dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if "sub" not in payload:
            raise JWTError("Missing subject")
        return payload
    except JWTError as exc:
        raise JWTError("Invalid or expired token") from exc


def generate_secure_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_email_verification_token() -> tuple[str, str]:
    token = generate_secure_token()
    return token, hash_token(token)


def generate_password_reset_token() -> tuple[str, str]:
    token = generate_secure_token()
    return token, hash_token(token)
