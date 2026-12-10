"""Environment and multi-account contracts for TTL password recovery V2.1."""
from pathlib import Path

import pytest

from app.core.password_recovery_urls import build_password_reset_url

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent


def test_development_recovery_link_is_loopback_only() -> None:
    url = build_password_reset_url(
        "development", "http://localhost:3001", "opaque-test-token"
    )
    assert url == "http://localhost:3001/reset-password#token=opaque-test-token"


@pytest.mark.parametrize(
    "base_url",
    [
        "https://tradingtruthlayer.com",
        "https://www.tradingtruthlayer.com",
        "http://tradingtruthlayer.com",
        "http://192.168.1.10:3001",
    ],
)
def test_development_rejects_non_loopback_frontend_origins(base_url: str) -> None:
    with pytest.raises(ValueError):
        build_password_reset_url("development", base_url, "opaque-test-token")


def test_hosted_environment_requires_https() -> None:
    url = build_password_reset_url(
        "production", "https://www.tradingtruthlayer.com", "opaque-test-token"
    )
    assert url == "https://www.tradingtruthlayer.com/reset-password#token=opaque-test-token"


@pytest.mark.parametrize(
    "base_url",
    [
        "http://tradingtruthlayer.com",
        "http://localhost:3001",
        "https://user:password@example.com",
        "https://example.com/?redirect=evil",
        "https://example.com/#fragment",
    ],
)
def test_hosted_environment_rejects_unsafe_frontend_origins(base_url: str) -> None:
    with pytest.raises(ValueError):
        build_password_reset_url("production", base_url, "opaque-test-token")


def test_recovery_is_dynamic_and_scoped_independently_for_each_user() -> None:
    auth = (BACKEND_ROOT / "app" / "api" / "routes" / "auth.py").read_text(
        encoding="utf-8"
    )
    model = (BACKEND_ROOT / "app" / "models" / "user_password_reset_token.py").read_text(
        encoding="utf-8"
    )
    route = auth.split('@router.post("/forgot-password")', 1)[1].split(
        '@router.post("/reset-password")', 1
    )[0]

    # Each request resolves its own account and operates on that user's token row.
    assert "normalized_email = str(payload.email).strip().lower()" in route
    assert "User.email == normalized_email" in route
    assert "UserPasswordResetToken.user_id == user.id" in route
    assert "send_password_reset_email(user.email, user.name, reset_url)" in route
    assert "send_password_reset_email(payload.email" not in route
    assert "user_id = Column(Integer, ForeignKey(\"users.id\", ondelete=\"CASCADE\"), primary_key=True)" in model


def test_recovery_url_does_not_trust_request_origin_or_host_headers() -> None:
    auth = (BACKEND_ROOT / "app" / "api" / "routes" / "auth.py").read_text(
        encoding="utf-8"
    )
    route = auth.split('@router.post("/forgot-password")', 1)[1].split(
        '@router.post("/reset-password")', 1
    )[0]
    assert "build_password_reset_url(" in route
    assert "request.headers" not in route
    assert "request.base_url" not in route


def test_environment_default_is_hosted_and_not_user_specific() -> None:
    config = (BACKEND_ROOT / "app" / "core" / "config.py").read_text(
        encoding="utf-8"
    )
    assert 'APP_ENV: str = "production"' in config
    assert "PASSWORD_RESET_REQUEST_COOLDOWN_SECONDS" in config
    assert "owner@company.com" not in config
