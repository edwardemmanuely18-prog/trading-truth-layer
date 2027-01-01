from __future__ import annotations

from io import BytesIO
from uuid import uuid4

import pytest
from fastapi import HTTPException
from PIL import Image

from app.api.routes import public_report_verification_v2 as routes
from app.services.public_report_verification_v2 import qr_codes


def _report_id() -> str:
    return f"RPT2-{uuid4().hex}"


def test_qr_png_contains_canonical_v2_report_page(monkeypatch):
    captured: dict[str, object] = {}

    class _QRSpy:
        def __init__(self, **kwargs):
            captured["kwargs"] = kwargs

        def add_data(self, value):
            captured["value"] = value

        def make(self, *, fit):
            captured["fit"] = fit

        def make_image(self, *, fill_color, back_color):
            captured["colors"] = (fill_color, back_color)
            return Image.new("RGB", (128, 128), "white")

    monkeypatch.setattr(qr_codes.qrcode, "QRCode", _QRSpy)
    rid = _report_id()
    png = qr_codes.build_public_report_verification_qr_png(
        "https://reports.example", rid,
    )

    assert captured["value"] == f"https://reports.example/verify/report/{rid}"
    assert captured["fit"] is True
    assert captured["kwargs"] == {
        "version": None,
        "error_correction": qr_codes.ERROR_CORRECT_H,
        "box_size": 10,
        "border": 4,
    }
    assert captured["colors"] == ("black", "white")
    with Image.open(BytesIO(png)) as image:
        assert image.format == "PNG"
        assert image.size == (128, 128)


def test_qr_builder_rejects_non_loopback_http_and_invalid_report_id():
    with pytest.raises(qr_codes.PublicReportVerificationQRError):
        qr_codes.build_public_report_verification_qr_png(
            "http://reports.example", _report_id(),
        )
    with pytest.raises(qr_codes.PublicReportVerificationQRError):
        qr_codes.build_public_report_verification_qr_png(
            "https://reports.example", "RPT2-not-a-valid-id",
        )


def test_public_qr_route_returns_non_cacheable_locator_only_for_published_report(monkeypatch):
    rid = _report_id()
    fake_db = object()
    closed: list[object] = []
    calls: list[tuple[str, str]] = []

    monkeypatch.setattr(routes, "public_report_verification_enabled", lambda: True)
    monkeypatch.setattr(routes, "get_artifact_integrity_session", lambda: fake_db)
    monkeypatch.setattr(
        routes, "resolve_public_report_verification",
        lambda db, *, report_id, include_workspace_id=False: {"report": {"report_id": report_id}, "_workspace_id": 101} if db is fake_db else None,
    )
    monkeypatch.setattr(routes, "close_artifact_integrity_session", lambda db: closed.append(db))
    monkeypatch.setattr(routes, "workspace_public_trust_preference_enabled", lambda db, *, workspace_id, preference: workspace_id == 101 and preference == "public_reports_and_certificates")
    monkeypatch.setenv("TTL_PUBLIC_REPORT_VERIFICATION_ORIGIN", "https://reports.example")

    def _build(origin, report_id):
        calls.append((origin, report_id))
        return b"\x89PNG\r\n\x1a\nQR-IMAGE"

    monkeypatch.setattr(routes, "build_public_report_verification_qr_png", _build)

    response = routes.get_public_report_verification_qr_v2(rid, db=object())

    assert response.media_type == "image/png"
    assert response.body.startswith(b"\x89PNG")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-ttl-qr-role"] == "PUBLIC_REPORT_VERIFICATION_LOCATOR_V2"
    assert response.headers["x-ttl-qr-proof"] == "NOT_CRYPTOGRAPHIC_PROOF"
    assert calls == [("https://reports.example", rid)]
    assert closed == [fake_db]


def test_public_qr_route_fails_closed_for_unpublished_or_revoked_report(monkeypatch):
    fake_db = object()
    closed: list[object] = []
    generated: list[str] = []
    monkeypatch.setattr(routes, "public_report_verification_enabled", lambda: True)
    monkeypatch.setattr(routes, "get_artifact_integrity_session", lambda: fake_db)
    monkeypatch.setattr(routes, "resolve_public_report_verification", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(routes, "close_artifact_integrity_session", lambda db: closed.append(db))
    monkeypatch.setattr(
        routes, "build_public_report_verification_qr_png",
        lambda *_args: generated.append("called") or b"png",
    )

    with pytest.raises(HTTPException) as exc:
        routes.get_public_report_verification_qr_v2(_report_id())

    assert exc.value.status_code == 404
    assert generated == []
    assert closed == [fake_db]


def test_public_qr_route_is_hidden_when_v2_feature_gate_is_disabled(monkeypatch):
    database_calls: list[str] = []
    monkeypatch.setattr(routes, "public_report_verification_enabled", lambda: False)
    monkeypatch.setattr(
        routes, "get_artifact_integrity_session",
        lambda: database_calls.append("opened") or object(),
    )

    with pytest.raises(HTTPException) as exc:
        routes.get_public_report_verification_qr_v2(_report_id())

    assert exc.value.status_code == 404
    assert database_calls == []


def test_report_page_uses_only_the_v2_report_qr_endpoint():
    from pathlib import Path

    page = Path(__file__).parents[2] / "frontend" / "src" / "app" / "verify" / "report" / "[reportId]" / "page.tsx"
    content = page.resolve().read_text(encoding="utf-8")

    assert 'src={`/api/public/verify/report/${encodeURIComponent(report.report_id)}/qr`}' in content
    assert "/public/verify/report/" in content
    assert "/qr" in content
    assert "Document access is not authorized" not in content
    assert "not permission to download" not in content
    assert "/verify/claim/" not in content
    assert "Scan to open this exact report identity" in content
    assert "Scan to open this exact report identity" in content


def test_qr_route_is_registered_under_v2_public_report_namespace():
    paths = {route.path for route in routes.router.routes}
    assert "/public/verify/report/{report_id}/qr" in paths
