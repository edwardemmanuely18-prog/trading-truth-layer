"""Registered Report Center PDFs rendered through the shared TTL framework.

This adapter deliberately consumes the existing report payload builders. It
does not recalculate scores, alter claim status, or create new evidence
relationships; it only lays out the values already returned by those services.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from typing import Any, Callable

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate

from app.services.pdf.common.institutional_cover import build_institutional_cover
from app.services.pdf.common.institutional_header_footer import draw_footer, draw_header
from app.services.pdf.common.institutional_sections import build_section_title
from app.services.pdf.common.institutional_tables import build_empty_table, build_key_value_table, build_table
from app.services.pdf.common.institutional_theme import (
    BODY_STYLE,
    BOTTOM_MARGIN,
    CONTENT_WIDTH,
    FOOTER_HEIGHT,
    PAGE_MARGIN,
    TOP_MARGIN,
)
from app.services.pdf.common.institutional_verification import append_verification_page
from app.services.pdf.common.institutional_watermark import draw_watermark
from app.services.report_registry.models import ReportType
from app.services.report_registry.report_registry_service import ReportRegistryService


def _label(value: Any) -> str:
    return " ".join(part.capitalize() for part in str(value).replace("-", "_").split("_") if part)


def _cell_value(value: Any) -> str:
    if value is None:
        return "Not supplied"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.isoformat() + " (timezone not supplied)"
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", " UTC")
    if isinstance(value, (Mapping, list, tuple)):
        return json.dumps(value, default=str, ensure_ascii=False, sort_keys=True)
    return str(value)


def _flatten_mapping(value: Mapping[str, Any], prefix: str = "", depth: int = 0) -> list[tuple[str, str]]:
    flattened: list[tuple[str, str]] = []
    for key, item in value.items():
        path = f"{prefix} / {_label(key)}" if prefix else _label(key)
        if isinstance(item, Mapping) and item and depth < 2:
            flattened.extend(_flatten_mapping(item, path, depth + 1))
        else:
            flattened.append((path, _cell_value(item)))
    return flattened


def _append_record_list(story: list, title: str, records: list[Any]) -> None:
    story.extend(build_section_title(title))
    if not records:
        story.append(build_empty_table("No records were returned by the canonical report payload."))
        return

    if all(isinstance(item, Mapping) for item in records):
        rows: list[list[str]] = [["Record", "Field", "Value"]]
        for index, record in enumerate(records, start=1):
            flattened = _flatten_mapping(record)
            if not flattened:
                rows.append([str(index), "Record", "No fields supplied"])
            for field, value in flattened:
                rows.append([str(index), field, value])
        story.append(build_table(
            rows,
            col_widths=[0.55 * inch, 1.55 * inch, CONTENT_WIDTH - 2.10 * inch],
        ))
        return

    rows = [["Item", "Value"]]
    rows.extend([[str(index), _cell_value(item)] for index, item in enumerate(records, start=1)])
    story.append(build_table(rows, col_widths=[0.7 * inch, CONTENT_WIDTH - 0.7 * inch]))


def _append_value(story: list, title: str, value: Any) -> None:
    if isinstance(value, list):
        _append_record_list(story, title, value)
        return

    story.extend(build_section_title(title))
    if isinstance(value, Mapping):
        if not value:
            story.append(build_empty_table("No values were supplied for this section."))
            return
        story.append(build_key_value_table(dict(_flatten_mapping(value))))
        return
    story.append(build_key_value_table({"Result": _cell_value(value)}))


def build_payload_report_pdf(
    *,
    workspace_id: int,
    db,
    payload_builder: Callable[[int, Any], dict[str, Any]],
    report_type: ReportType,
    report_title: str,
    report_subtitle: str,
    classification: str,
    file_prefix: str,
) -> tuple[Any, str]:
    """Render, register and return a Report Center PDF from its canonical payload."""
    payload = payload_builder(workspace_id, db)
    if not isinstance(payload, Mapping):
        raise TypeError("The canonical report payload must be a mapping.")

    payload_bytes = json.dumps(
        payload,
        default=str,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    source_snapshot_sha256 = sha256(payload_bytes).hexdigest()

    registry = ReportRegistryService(db)
    reserved = registry.reserve_report(report_type=report_type, workspace_id=workspace_id)
    generated_at = datetime.now(timezone.utc)

    cover_metadata = {
        "Report ID": reserved.report_id,
        "Version": "1.0",
        "Workspace": f"Workspace {workspace_id}",
        "Generated": generated_at.strftime("%Y-%m-%d %H:%M UTC"),
        "Classification": classification,
        "Source Snapshot SHA-256": source_snapshot_sha256,
        "Verification URL": reserved.verification_url,
    }
    story = build_institutional_cover(
        title=report_title,
        subtitle=report_subtitle,
        score=None,
        band=None,
        metadata=cover_metadata,
        classification=classification,
        notice=(
            "This report presents the canonical Report Center payload for the "
            "requested workspace. Metrics and states are reproduced as returned "
            "by their owning TTL services; this presentation layer does not "
            "recalculate or independently approve them."
        ),
    )
    story.append(PageBreak())
    story.extend(build_section_title("Report scope and generation"))
    story.append(Paragraph(
        "This document is generated from the existing authorized Report Center "
        "payload builder. The source snapshot fingerprint below identifies the "
        "exact serialized payload used for this PDF; it is distinct from the "
        "final PDF SHA-256 registered after rendering.",
        BODY_STYLE,
    ))
    story.append(build_key_value_table({
        "Workspace ID": workspace_id,
        "Report type": report_type.value,
        "Generated at (UTC)": generated_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
        "Source snapshot SHA-256": source_snapshot_sha256,
    }))

    if payload.get("report_metadata"):
        _append_value(story, "Canonical report metadata", payload["report_metadata"])

    ordered_keys = [
        "summary", "lifecycle", "trust", "performance", "risk", "evidence",
        "integrity", "governance", "audit_events", "integrity_findings",
        "verification_chain", "verification_risks",
    ]
    rendered_keys: set[str] = set()
    for key in ordered_keys:
        if key in payload:
            _append_value(story, _label(key), payload[key])
            rendered_keys.add(key)

    for key, value in payload.items():
        if key in rendered_keys or key in {"report_metadata", "verification_links"}:
            continue
        _append_value(story, _label(key), value)

    if payload.get("verification_links"):
        _append_value(story, "Related Report Center references", payload["verification_links"])

    append_verification_page(
        story,
        verification_url=reserved.verification_url,
        report_id=reserved.report_id,
        report_title=report_title,
        report_version="1.0",
    )

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=PAGE_MARGIN,
        rightMargin=PAGE_MARGIN,
        topMargin=TOP_MARGIN + 12,
        bottomMargin=BOTTOM_MARGIN + FOOTER_HEIGHT,
        title=report_title,
        author="Trading Truth Layer",
        subject=f"{classification} — {report_subtitle}",
    )

    def draw_running_matter(canvas, doc) -> None:
        draw_watermark(canvas)
        draw_header(
            canvas,
            title=report_title,
            subtitle=report_subtitle,
            tvs_version="TTL Reporting Framework 1.0",
        )
        draw_footer(canvas, doc)

    document.build(
        story,
        onFirstPage=lambda canvas, doc: draw_watermark(canvas),
        onLaterPages=draw_running_matter,
    )
    pdf_bytes = buffer.getvalue()
    if not pdf_bytes.startswith(b"%PDF-"):
        raise RuntimeError("The shared Report Center renderer did not produce a valid PDF.")

    filename = f"{file_prefix}_{workspace_id}.pdf"
    registry.finalize_report(
        reserved_report=reserved,
        report_title=report_title,
        file_name=filename,
        pdf_bytes=pdf_bytes,
        report_version="1.0",
        metadata={
            "classification": classification,
            "registry_state": "GENERATED",
            "report_version": "1.0",
            "source_snapshot_sha256": source_snapshot_sha256,
            "source_snapshot_scope": "Canonical Report Center payload",
        },
    )
    buffer.seek(0)
    return buffer, filename


__all__ = ["build_payload_report_pdf"]
