from pathlib import Path


def test_browser_harness_traces_server_route_completion_without_secrets():
    harness = Path(__file__).with_name("iec_general_acquisition_browser_e2e.py")
    source = harness.read_text(encoding="utf-8")
    assert "class _SafeRouteTraceMiddleware" in source
    assert '"status": None' in source
    assert '"outcome": "IN_PROGRESS"' in source
    assert '"duration_ms"' in source
    assert "WAVE_17F_LOCAL_BACKEND_REQUEST_TRACE:" in source
    # Middleware records the URL path only, never query strings or headers.
    assert 'scope.get("path")' in source
    assert 'scope.get("query_string")' not in source
    assert 'scope.get("headers")' not in source


def test_browser_harness_records_dom_options_for_both_selectors():
    harness = Path(__file__).with_name("iec_general_acquisition_browser_e2e.py")
    source = harness.read_text(encoding="utf-8")
    assert "WAVE_17F_SELECTOR_DOM_SNAPSHOT:" in source
    assert '"source_select": source_dom_snapshot' in source
    assert '"claim_select": claim_dom_snapshot' in source
    assert '"visible_alerts": visible_alerts' in source
    assert '"loading_indicator_count"' in source


def test_server_trace_wraps_only_isolated_e2e_app():
    harness = Path(__file__).with_name("iec_general_acquisition_browser_e2e.py")
    source = harness.read_text(encoding="utf-8")
    assert "traced_app = _SafeRouteTraceMiddleware(app, server_api_request_trace)" in source
    assert "uvicorn.Config(traced_app" in source
    assert "WAVE_17F_SERVER_API_TRACE: ENABLED" in source
    assert "GENERAL_SOURCE_MAPPING_BINDINGS" in source
