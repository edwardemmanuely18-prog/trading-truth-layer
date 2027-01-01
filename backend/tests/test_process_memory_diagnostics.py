from __future__ import annotations

from io import StringIO

from app import process_memory_diagnostics


def test_process_memory_snapshot_reads_resident_and_peak_rss(monkeypatch):
    monkeypatch.setattr(
        "builtins.open",
        lambda *args, **kwargs: StringIO(
            "Name:\tpython\nVmRSS:\t409600 kB\nVmHWM:\t512000 kB\n"
        ),
    )

    assert process_memory_diagnostics.process_memory_snapshot() == {
        "rss_mib": 400.0,
        "peak_rss_mib": 500.0,
    }


def test_process_memory_snapshot_degrades_without_procfs(monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError("procfs unavailable")

    monkeypatch.setattr("builtins.open", unavailable)
    assert process_memory_diagnostics.process_memory_snapshot() is None


def test_loaded_module_counts_do_not_import_modules(monkeypatch):
    monkeypatch.setattr(
        process_memory_diagnostics.sys,
        "modules",
        {
            "app.api.routes.dashboard": object(),
            "app.api.routes.public_trust_layer_v2": object(),
            "app.services.pdf.guidebooks.volume_1": object(),
            "app.services.claim_operations_v2.claim_service": object(),
            "app.services.trust_intelligence_v2.service": object(),
            "app.services.analytics_v2.analytics_service": object(),
            "app.services.performance_v2.performance_service": object(),
            "app.services.public_trust_layer_v2.services.profile": object(),
            "app.services.artifact_integrity_v2.provider": object(),
            "json": object(),
        },
    )

    assert process_memory_diagnostics.loaded_module_counts() == {
        "total": 10,
        "routes": 2,
        "pdf": 1,
        "claim_ops": 1,
        "trust_intelligence": 1,
        "analytics_v2": 1,
        "performance_v2": 1,
        "ptl": 2,
        "artifact_integrity": 1,
        "numpy": 0,
        "pandas": 0,
        "pillow": 0,
        "playwright": 0,
        "reportlab": 0,
        "boto": 0,
        "grpc": 0,
        "twisted": 0,
        "lxml": 0,
        "yfinance": 0,
        "ib_insync": 0,
    }


def test_emit_process_memory_snapshot_reports_stage_rss_and_module_counts(
    monkeypatch,
    capsys,
):
    monkeypatch.setattr(
        process_memory_diagnostics,
        "process_memory_snapshot",
        lambda: {"rss_mib": 123.45, "peak_rss_mib": 130.0},
    )
    monkeypatch.setattr(
        process_memory_diagnostics,
        "loaded_module_counts",
        lambda: {"total": 100, "routes": 12, "pdf": 3},
    )

    report = process_memory_diagnostics.emit_process_memory_snapshot(
        "route imports loaded"
    )

    output = capsys.readouterr().out
    assert report["stage"] == "routeimportsloaded"
    assert report["memory"]["rss_mib"] == 123.45
    assert "stage=routeimportsloaded" in output
    assert "rss_mib=123.45" in output
    assert "pdf_modules=3" in output


def test_request_memory_middleware_logs_only_significant_growth_or_high_rss(monkeypatch, capsys):
    samples = iter([
        {"rss_mib": 350.0, "peak_rss_mib": 355.0},
        {"rss_mib": 358.0, "peak_rss_mib": 360.0},
    ])
    monkeypatch.setattr(
        process_memory_diagnostics,
        "process_memory_snapshot",
        lambda: next(samples),
    )

    class Route:
        path = "/api/workspaces/{workspace_id}/claims/{claim_id}/ucs"

    async def app(scope, receive, send):
        scope["route"] = Route()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    sent = []

    async def send(message):
        sent.append(message)

    middleware = process_memory_diagnostics.ProcessMemoryRequestTelemetryMiddleware(
        app,
        min_delta_mib=4.0,
        high_rss_mib=380.0,
    )
    import asyncio

    asyncio.run(
        middleware(
            {"type": "http", "method": "GET", "path": "/api/workspaces/1/claims/23/ucs"},
            None,
            send,
        )
    )

    output = capsys.readouterr().out
    assert "rss_before_mib=350.0" in output
    assert "rss_after_mib=358.0" in output
    assert "rss_delta_mib=8.0" in output
    assert "peak_rss_delta_mib=5.0" in output
    assert "route=/api/workspaces/{workspace_id}/claims/{claim_id}/ucs" in output
    assert "/api/workspaces/1/claims/23/ucs" not in output
    assert sent[-1]["body"] == b"ok"


def test_request_memory_middleware_logs_when_rss_is_high_even_without_growth(monkeypatch, capsys):
    samples = iter([
        {"rss_mib": 405.0, "peak_rss_mib": 420.0},
        {"rss_mib": 405.5, "peak_rss_mib": 420.0},
    ])
    monkeypatch.setattr(
        process_memory_diagnostics,
        "process_memory_snapshot",
        lambda: next(samples),
    )

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def send(message):
        return None

    import asyncio
    middleware = process_memory_diagnostics.ProcessMemoryRequestTelemetryMiddleware(
        app,
        min_delta_mib=4.0,
        high_rss_mib=380.0,
    )
    asyncio.run(
        middleware({"type": "http", "method": "GET", "path": "/health"}, None, send)
    )

    output = capsys.readouterr().out
    assert "rss_after_mib=405.5" in output
    assert "rss_delta_mib=0.5" in output


def test_request_memory_middleware_does_not_suppress_application_exception_when_procfs_unavailable(monkeypatch):
    monkeypatch.setattr(
        process_memory_diagnostics,
        "process_memory_snapshot",
        lambda: None,
    )

    async def app(scope, receive, send):
        raise RuntimeError("application failure")

    async def send(message):
        return None

    import asyncio
    middleware = process_memory_diagnostics.ProcessMemoryRequestTelemetryMiddleware(app)

    try:
        asyncio.run(
            middleware({"type": "http", "method": "GET", "path": "/broken"}, None, send)
        )
    except RuntimeError as exc:
        assert str(exc) == "application failure"
    else:
        raise AssertionError("request telemetry must not suppress application exceptions")


def test_request_memory_middleware_detects_transient_peak_even_when_rss_returns_to_baseline(monkeypatch, capsys):
    samples = iter([
        {"rss_mib": 400.0, "peak_rss_mib": 410.0},
        {"rss_mib": 400.5, "peak_rss_mib": 416.0},
    ])
    monkeypatch.setattr(
        process_memory_diagnostics,
        "process_memory_snapshot",
        lambda: next(samples),
    )

    class Route:
        path = "/api/workspaces/{workspace_id}/claims/{claim_id}/ucs/materialize"

    async def app(scope, receive, send):
        scope["route"] = Route()
        await send({"type": "http.response.start", "status": 202, "headers": []})
        await send({"type": "http.response.body", "body": b"accepted", "more_body": False})

    async def send(message):
        return None

    import asyncio
    middleware = process_memory_diagnostics.ProcessMemoryRequestTelemetryMiddleware(
        app,
        min_delta_mib=4.0,
        high_rss_mib=480.0,
    )
    asyncio.run(
        middleware(
            {"type": "http", "method": "POST", "path": "/api/workspaces/1/claims/23/ucs/materialize"},
            None,
            send,
        )
    )

    output = capsys.readouterr().out
    assert "rss_delta_mib=0.5" in output
    assert "peak_rss_delta_mib=6.0" in output


def test_safe_route_signature_redacts_identifier_segments_when_router_does_not_attach_route():
    assert process_memory_diagnostics._safe_route_signature(
        {
            "path": "/api/workspaces/123/claims/456/ucs/revisions/91",
        }
    ) == "/api/workspaces/{param}/claims/{param}/ucs/revisions/{param}"

    assert process_memory_diagnostics._safe_route_signature(
        {
            "path": "/api/ptl/subjects/9dc7b6e0-1c11-4cf5-8e2d-3e6e5a839567/reports/private@example.com",
        }
    ) == "/api/ptl/subjects/{param}/reports/{param}"

