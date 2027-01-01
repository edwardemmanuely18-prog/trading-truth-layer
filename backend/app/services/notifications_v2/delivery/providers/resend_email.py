from __future__ import annotations

from dataclasses import dataclass

from app.services.email_service import EmailDeliveryResult, send_email
from app.services.notifications_v2.delivery.templates import render_notification_email


@dataclass(frozen=True, slots=True)
class ProviderSubmission:
    outcome: str
    provider_message_id: str | None = None
    provider_status_code: int | None = None
    error_type: str | None = None


def submit_notification_email(
    *,
    recipient_email: str,
    template_key: str,
    title_text: str,
    summary_text: str,
    delivery_id: str,
) -> ProviderSubmission:
    """Use the existing Resend transport without changing Authentication semantics."""
    try:
        rendered = render_notification_email(
            template_key=template_key,
            title_text=title_text,
            summary_text=summary_text,
        )
    except ValueError:
        return ProviderSubmission(
            outcome="PERMANENT_FAILURE",
            error_type="notification_content_invalid",
        )
    result: EmailDeliveryResult = send_email(
        recipient_email,
        rendered.subject,
        rendered.html_body,
        tags=[{
            "name": "ttl_notification_delivery_id",
            "value": str(delivery_id),
        }],
    )
    status_code = result.provider_status_code
    if not isinstance(status_code, int) or isinstance(status_code, bool) or not 100 <= status_code <= 599:
        status_code = None
    if result.accepted:
        return ProviderSubmission(
            outcome="ACCEPTED_BY_PROVIDER",
            provider_message_id=result.provider_message_id,
            provider_status_code=status_code,
        )
    if result.error_type == "api_key_missing":
        return ProviderSubmission(
            outcome="PERMANENT_FAILURE",
            provider_status_code=status_code,
            error_type="provider_configuration_missing",
        )
    if status_code in {408, 425, 429} or (
        status_code is not None and status_code >= 500
    ):
        return ProviderSubmission(
            outcome="RETRYABLE_FAILURE",
            provider_status_code=status_code,
            error_type="provider_transient_response",
        )
    if status_code is not None and 400 <= status_code < 500:
        return ProviderSubmission(
            outcome="PERMANENT_FAILURE",
            provider_status_code=status_code,
            error_type="provider_permanent_response",
        )
    # Transport exceptions without a response are treated as transient. Delivery is
    # at-least-once; a timeout after provider acceptance can result in a duplicate.
    return ProviderSubmission(
        outcome="RETRYABLE_FAILURE",
        provider_status_code=None,
        error_type="provider_transport_error",
    )
