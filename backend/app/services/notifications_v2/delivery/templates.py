from __future__ import annotations

import html
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RenderedEmail:
    subject: str
    html_body: str


def render_notification_email(*, template_key: str, title_text: str, summary_text: str) -> RenderedEmail:
    """Render a fixed, allowlisted text-only template. Source text is always escaped."""
    if template_key != "workspace_notice_v1":
        raise ValueError("NOTIFICATIONS_TEMPLATE_NOT_ALLOWLISTED")
    title = str(title_text or "").strip()
    summary = str(summary_text or "").strip()
    if not title or len(title) > 160 or any(ord(ch) < 32 or ord(ch) == 127 for ch in title):
        raise ValueError("NOTIFICATIONS_TITLE_INVALID")
    if not summary or len(summary) > 1000:
        raise ValueError("NOTIFICATIONS_SUMMARY_INVALID")
    safe_title = html.escape(title, quote=True)
    safe_summary = html.escape(summary, quote=True).replace("\n", "<br>")
    body = (
        '<div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;padding:24px;">'
        f'<h1 style="font-size:20px;color:#111827;">{safe_title}</h1>'
        f'<p style="color:#374151;line-height:1.6;">{safe_summary}</p>'
        '<hr style="border:0;border-top:1px solid #e5e7eb;margin:24px 0;">'
        '<p style="font-size:12px;color:#6b7280;">Trading Truth Layer workspace notification</p>'
        '</div>'
    )
    return RenderedEmail(subject=title, html_body=body)
