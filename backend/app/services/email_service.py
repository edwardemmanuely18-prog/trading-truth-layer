from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from typing import Any

import resend

from app.core.config import settings

logger = logging.getLogger(__name__)

# All email configuration comes from the canonical application settings.
_RESEND_API_KEY = (settings.RESEND_API_KEY or "").strip()

if _RESEND_API_KEY:
    resend.api_key = _RESEND_API_KEY

EMAIL_FROM = settings.EMAIL_FROM.strip()
SUPPORT_EMAIL = settings.SUPPORT_EMAIL.strip()


@dataclass(frozen=True)
class EmailDeliveryResult:
    """Provider submission result; acceptance is not proof of mailbox delivery."""

    accepted: bool
    provider_message_id: str | None = None
    error_type: str | None = None
    provider_status_code: int | None = None


def _provider_message_id(response: Any) -> str | None:
    if isinstance(response, dict):
        value = response.get("id")
    else:
        value = getattr(response, "id", None)
    normalized = str(value).strip() if value is not None else ""
    safe_value = re.sub(r"[^A-Za-z0-9._:-]", "", normalized)[:128]
    return safe_value or None


def send_email(\n    to_email: str,\n    subject: str,\n    html_body: str,\n    *,\n    tags: list[dict[str, str]] | None = None,\n) -> EmailDeliveryResult:
    if not _RESEND_API_KEY:
        logger.error("Email delivery unavailable (provider=resend, reason=api_key_missing)")
        return EmailDeliveryResult(accepted=False, error_type="api_key_missing")

    try:
        message = {
            "from": EMAIL_FROM,
            "to": [to_email],
            "subject": subject,
            "html": html_body,
        }
        # Only the Notifications V2 worker supplies tags. Authentication emails
        # keep their established provider request shape and semantics.
        if tags:
            message["tags"] = tags
        response = resend.Emails.send(message)
        message_id = _provider_message_id(response)
        if message_id:
            logger.info(
                "Email provider accepted message (provider=resend, provider_message_id=%s)",
                message_id,
            )
        else:
            logger.warning("Email provider returned without a message ID (provider=resend)")
        return EmailDeliveryResult(accepted=True, provider_message_id=message_id)
    except Exception as exc:  # Never log provider payloads, tokens, or recipient addresses.
        status_code = getattr(exc, "status_code", None)
        if not isinstance(status_code, int):
            status_code = None
        error_type = type(exc).__name__[:80]
        logger.error(
            "Email delivery failed (provider=resend, exception_type=%s, status_code=%s)",
            error_type,
            status_code,
        )
        return EmailDeliveryResult(
            accepted=False,
            error_type=error_type,
            provider_status_code=status_code,
        )


def send_verification_email(email: str, name: str, verification_url: str) -> None:
    safe_name = html.escape(name or "there", quote=True)
    safe_url = html.escape(verification_url, quote=True)
    body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;padding:20px;">
      <h1 style="color:#111827;margin-bottom:20px;">Verify Your Email Address</h1>
      <p>Hello {safe_name},</p>
      <p>Welcome to Trading Truth Layer. Before continuing, please verify ownership of your email address.</p>
      <div style="text-align:center;margin:40px 0;">
        <a href="{safe_url}" style="background:#111827;color:#ffffff;padding:18px 40px;text-decoration:none;border-radius:12px;font-size:18px;font-weight:700;display:inline-block;">VERIFY EMAIL</a>
      </div>
      <p>If you did not create this account, you may safely ignore this email.</p>
      <p>If the button above does not work, copy and paste this link:</p>
      <p>{safe_url}</p>
      <hr style="margin:30px 0;">
      <p style="color:#6b7280;">Trading Truth Layer</p>
    </div>
    """
    send_email(email, "Verify your Trading Truth Layer account", body)


def send_password_reset_email(email: str, name: str, reset_url: str) -> EmailDeliveryResult:
    safe_name = html.escape(name or "there", quote=True)
    safe_url = html.escape(reset_url, quote=True)
    body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;padding:20px;">
      <h1 style="color:#111827;margin-bottom:20px;">Reset Your Password</h1>
      <p>Hello {safe_name},</p>
      <p>A request was made to reset the password for your Trading Truth Layer account.</p>
      <div style="text-align:center;margin:40px 0;">
        <a href="{safe_url}" style="background:#dc2626;color:#ffffff;padding:18px 40px;text-decoration:none;border-radius:12px;font-size:18px;font-weight:700;display:inline-block;">RESET PASSWORD</a>
      </div>
      <p>If you did not request a password reset, you may safely ignore this email.</p>
      <p>If the button above does not work, copy and paste this link:</p>
      <p>{safe_url}</p>
      <hr style="margin:30px 0;">
      <p style="color:#6b7280;">Trading Truth Layer</p>
    </div>
    """
    return send_email(email, "Reset your Trading Truth Layer password", body)


def send_password_reset_confirmation_email(email: str, name: str) -> EmailDeliveryResult:
    safe_name = html.escape(name or "there", quote=True)
    safe_support = html.escape(SUPPORT_EMAIL, quote=True)
    body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;padding:20px;">
      <h1 style="color:#111827;margin-bottom:20px;">Your password was changed</h1>
      <p>Hello {safe_name},</p>
      <p>The password for your Trading Truth Layer account was successfully changed.</p>
      <p>All existing browser sessions were revoked. Sign in again using your new password.</p>
      <p>If you did not make this change, contact TTL support immediately at {safe_support}.</p>
      <hr style="margin:30px 0;"><p style="color:#6b7280;">Trading Truth Layer</p>
    </div>
    """
    return send_email(email, "Your Trading Truth Layer password was changed", body)


def send_welcome_email(email: str, name: str) -> None:
    safe_name = html.escape(name or "there", quote=True)
    safe_support = html.escape(SUPPORT_EMAIL, quote=True)
    body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;padding:20px;">
      <h1 style="color:#111827;">Welcome to Trading Truth Layer</h1>
      <p>Hello {safe_name},</p>
      <p>Your account has been successfully verified and activated.</p>
      <p>Trading Truth Layer provides governed claim creation, canonical trade ledgers, evidence generation, verification workflows, dispute handling, and public proof surfaces.</p>
      <p>Need assistance?</p><p>{safe_support}</p>
      <hr style="margin:30px 0;"><p style="color:#6b7280;">Trading Truth Layer</p>
    </div>
    """
    send_email(email, "Welcome to Trading Truth Layer", body)
