from __future__ import annotations

from html import escape

from app.models.report_registry import ReportRegistry

import os


# ==========================================================
# Helpers
# ==========================================================
def _value(value) -> str:
    if value is None:
        return "Not Available"
    return escape(str(value))


def _status_badge(status: str) -> str:
    status = (status or "").upper()
    colors = {
        "DRAFT": "#6b7280",
        "VERIFIED": "#2563eb",
        "PUBLISHED": "#0891b2",
        "LOCKED": "#16a34a",
        "GENERATED": "#16a34a",
        "REGISTERED": "#16a34a",
        "REVOKED": "#dc2626",
        "ARCHIVED": "#7c3aed",
    }
    color = colors.get(status, "#334155")
    return (
        f'<span class="badge-small" style="background:{color};">'
        f'{escape(status.title())}</span>'
    )


def _display_tier(value) -> str:
    if value is None:
        return "Not Available"
    mapping = {
        "tier_1": "Tier I",
        "tier_2": "Tier II",
        "tier_3": "Tier III",
        "TIER_1": "Tier I",
        "TIER_2": "Tier II",
        "TIER_3": "Tier III",
    }
    return mapping.get(str(value), str(value))


def _display_score(value):
    if value is None:
        return "Not Available"
    try:
        return f"{float(value):.2f} / 100"
    except Exception:
        return escape(str(value))


# ==========================================================
# Public Builder
# ==========================================================
def build_verification_page(
    report: ReportRegistry,
    *,
    include_download: bool = True,
) -> str:
    metadata = report.metadata_json or {}

    if not include_download:
        generated = (
            report.generated_at.strftime("%Y-%m-%d %H:%M UTC")
            if report.generated_at
            else "Unknown"
        )
        # Private verification intentionally exposes only registry identity
        # and the final stored artifact fingerprint.
        return (
            "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<title>Private report registry record</title></head>"
            "<body style=\"margin:0;padding:32px 16px;background:#eef2f7;"
            "font-family:Inter,system-ui,sans-serif;color:#17243a\">"
            "<main style=\"max-width:760px;margin:0 auto;padding:32px;background:#fff;"
            "border:1px solid #d9e0e8;border-radius:12px\">"
            "<h1>Private report registry record</h1>"
            "<p>This authenticated record identifies a restricted TTL report. "
            "Report contents and downloads remain subject to workspace authorization.</p>"
            "<table style=\"width:100%;border-collapse:collapse\">"
            f"<tr><th align=\"left\">Report ID</th><td>{_value(report.report_id)}</td></tr>"
            f"<tr><th align=\"left\">Report title</th><td>{_value(report.report_title)}</td></tr>"
            f"<tr><th align=\"left\">Report type</th><td>{_value(report.report_type)}</td></tr>"
            f"<tr><th align=\"left\">Registry status</th><td>{_value(report.status)}</td></tr>"
            f"<tr><th align=\"left\">Workspace</th><td>{_value(report.workspace_id)}</td></tr>"
            f"<tr><th align=\"left\">Generated</th><td>{_value(generated)}</td></tr>"
            f"<tr><th align=\"left\">SHA-256 fingerprint</th><td style=\"font-family:monospace;overflow-wrap:anywhere\">{_value(report.sha256)}</td></tr>"
            f"<tr><th align=\"left\">File size</th><td>{report.file_size:,} bytes</td></tr>"
            "</table>"
            "<p style=\"margin-top:24px;padding:16px;background:#f4f6f9;border-left:3px solid #1d4ed8\">"
            "<strong>Integrity check:</strong> compare the stored SHA-256 value above "
            "with the PDF saved locally. A matching digest confirms that the saved "
            "bytes match the registered artifact. This record does not publish the "
            "document or grant download access.</p>"
            "</main></body></html>"
        )

    backend_url = (
        os.getenv("PUBLIC_BACKEND_URL", "http://127.0.0.1:8001")
    ).rstrip("/")
    download_url = f"{backend_url}/report/{report.report_id}/download"
    classification = metadata.get("classification", "Institutional Report")
    report_type = str(report.report_type or "").upper()
    is_investigation_report = report_type in {"INVESTIGATION", "EXECUTIVE"}
    verification_status = metadata.get("verification_status")
    certificate_version = metadata.get("certificate_version")
    tvs_version = metadata.get("tvs_version")
    registry_state = metadata.get("registry_state", "REGISTERED")
    verification_score = metadata.get("verification_score")
    investigation_confidence = metadata.get("investigation_confidence")
    overall_risk = metadata.get("overall_risk")
    critical_findings = metadata.get("critical_findings")
    provider_count = metadata.get("provider_count")
    recommendations = metadata.get("recommendations")
    total_nodes = metadata.get("total_nodes")
    investigation_summary = metadata.get("investigation_summary")

    generated = (
        report.generated_at.strftime("%Y-%m-%d %H:%M UTC")
        if report.generated_at
        else "Unknown"
    )

    metadata_rows = ""
    ignored = {
        "classification", "claim_status", "visibility", "registry_state",
        "verification_status", "verification_band", "verification_tier",
        "primary_evidence", "evidence_source", "certificate_version", "tvs_version",
        "verification_score", "allocator_score", "allocator_grade",
        "institutional_ready", "review_required", "capital_allocation",
        "verified_claims", "verified_trades", "average_verification_score",
        "highest_certificate", "lowest_certificate", "median_certificate",
        "performance", "risk", "integrity", "governance", "transparency",
        "network", "reviews", "disputes", "stability",
        "public_access", "source_snapshot_sha256", "source_snapshot_scope",
    }
    for key, value in metadata.items():
        if is_investigation_report or key in ignored:
            continue
        if key in {"verification_tier", "primary_evidence", "evidence_tier"}:
            value = _display_tier(value)
        elif key == "verification_status":
            value = str(value).title()
        elif key == "verification_score":
            value = _display_score(value)
        metadata_rows += (
            "<tr><th>"
            f"{escape(str(key).replace('_', ' ').title())}"
            "</th><td>"
            f"{escape(str(value))}"
            "</td></tr>"
        )

    investigation_section = ""
    if is_investigation_report and investigation_summary:
        investigation_section = (
            "<h3>Institutional Conclusion</h3><div class=\"panel\"><p>"
            f"{_value(investigation_summary)}</p></div>"
        )
    elif not is_investigation_report:
        investigation_section = (
            "<h3>Verification Metadata</h3><table>"
            f"{metadata_rows}</table>"
        )

    score_row = ""
    if isinstance(verification_score, (int, float)):
        score_row = (
            "<tr><th>Verification Score</th>"
            f"<td>{verification_score:.1f} / 100</td></tr>"
        )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_value(report.report_title)}</title>
<style>
* {{ box-sizing:border-box; }}
body {{ margin:0; background:#eef2f7; font-family:Inter,system-ui,sans-serif; color:#172033; }}
.container {{ width:min(980px,calc(100% - 32px)); margin:40px auto; background:#fff; border-radius:14px; overflow:hidden; box-shadow:0 20px 45px rgba(15,23,42,.08); }}
.header {{ background:#17243a; color:#fff; padding:36px; }}
.header h1 {{ margin:0; font-size:30px; }}
.header p {{ color:#cbd5e1; }}
.badge {{ display:inline-block; margin-top:12px; padding:8px 16px; background:#1d4ed8; border-radius:999px; color:#fff; font-size:12px; font-weight:700; }}
.section {{ padding:32px; }}
.panel {{ border:1px solid #d9e0e8; background:#f4f6f9; border-radius:10px; padding:20px; margin-bottom:24px; }}
table {{ width:100%; border-collapse:collapse; }}
th,td {{ text-align:left; padding:12px; border-bottom:1px solid #edf2f7; vertical-align:top; }}
th {{ width:260px; color:#5c6878; }}
.hash {{ overflow-wrap:anywhere; font-family:monospace; }}
.download {{ display:inline-block; margin-top:28px; background:#17243a; color:#fff; text-decoration:none; padding:14px 24px; border-radius:8px; font-weight:700; }}
.footer {{ padding:24px; text-align:center; background:#f8fafc; color:#64748b; border-top:1px solid #e2e8f0; font-size:12px; }}
</style>
</head>
<body>
<div class="container">
<div class="header">
<h1>Trading Truth Layer</h1>
<p>Institutional Report Registry</p>
<div class="badge">REPORT REGISTRY RECORD</div>
</div>
<div class="section">
<div class="panel">
<h3>Registry and Integrity Record</h3>
<ul>
<li>Registered in the Trading Truth Layer Institutional Report Registry</li>
<li>Registered SHA-256 fingerprint recorded</li>
<li>Canonical report identifier assigned</li>
<li>Registry status: {_status_badge(registry_state)}</li>
<li>Verification status: {_status_badge(verification_status) if verification_status else "Not Available"}</li>
</ul>
</div>
<h2>{_value(report.report_title)}</h2>
<p>Classification: <strong>{_value(classification)}</strong></p>
<table>
<tr><th>Report ID</th><td>{_value(report.report_id)}</td></tr>
<tr><th>Report Type</th><td>{_value(report.report_type)}</td></tr>
<tr><th>Registry Status</th><td>{_status_badge(report.status)}</td></tr>
<tr><th>Verification Status</th><td>{_status_badge(verification_status) if verification_status else "Not Available"}</td></tr>
<tr><th>Certificate Version</th><td>{_value(certificate_version)}</td></tr>
<tr><th>TVS Version</th><td>{_value(tvs_version)}</td></tr>
<tr><th>Workspace</th><td>{report.workspace_id}</td></tr>
<tr><th>Generated</th><td>{generated}</td></tr>
<tr><th>SHA-256 Fingerprint</th><td class="hash">{_value(report.sha256)}</td></tr>
<tr><th>File Size</th><td>{report.file_size:,} bytes</td></tr>
{score_row}
</table>
{investigation_section}
<a class="download" href="{escape(download_url, quote=True)}">Download Registered PDF</a>
</div>
<div class="footer">
Trading Truth Layer — Institutional Report Registry<br><br>
Any byte-level change produces a different SHA-256 digest. Compare the saved PDF against the registered fingerprint to confirm the exact bytes.<br><br>
Report ID: {_value(report.report_id)}
</div>
</div>
</body>
</html>"""


__all__ = ["build_verification_page"]
