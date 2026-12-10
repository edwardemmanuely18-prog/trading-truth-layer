from __future__ import annotations

from urllib.parse import urlsplit


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def build_password_reset_url(app_env: str, frontend_base_url: str, raw_token: str) -> str:
    """Build a reset URL only for the frontend origin configured for this environment.

    Development links are deliberately restricted to loopback HTTP origins. Hosted
    staging/production links must use HTTPS. The request Host/Origin headers are never
    trusted to choose a recovery destination.
    """
    environment = (app_env or "production").strip().lower()
    base_url = (frontend_base_url or "").strip().rstrip("/")
    if not base_url:
        raise ValueError("frontend_base_url_missing")

    parsed = urlsplit(base_url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("frontend_base_url_invalid")

    hostname = parsed.hostname.lower().rstrip(".")
    is_local = hostname in _LOCAL_HOSTS
    if environment in {"development", "dev", "local"}:
        if parsed.scheme != "http" or not is_local:
            raise ValueError("development_frontend_must_use_loopback_http")
    else:
        if parsed.scheme != "https" or is_local:
            raise ValueError("hosted_frontend_must_use_public_https")

    path = parsed.path.rstrip("/")
    origin_and_path = f"{parsed.scheme}://{parsed.netloc}{path}"
    return f"{origin_and_path}/reset-password#token={raw_token}"
