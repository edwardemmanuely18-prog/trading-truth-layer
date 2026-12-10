"""Source contract for pending-request diagnostics in IEC browser E2E; no app imports/DB."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BROWSER_E2E = ROOT / "tests" / "iec_general_acquisition_browser_e2e.py"


def test_pending_local_api_requests_are_logged_without_query_or_headers():
    source = BROWSER_E2E.read_text(encoding="utf-8")
    assert 'page.on("request", observe_local_api_request)' in source
    assert 'page.on("requestfailed", observe_local_api_request_failure)' in source
    assert '"path": parsed.path[:240]' in source
    assert '"query"' not in source
    assert 'WAVE_17F_LOCAL_API_REQUEST_DIAGNOSTICS:' in source
    assert 'WAVE_17F_LOCAL_API_REQUEST_FAILURES:' in source


def test_all_local_api_statuses_and_production_attempts_are_visible_on_failure():
    source = BROWSER_E2E.read_text(encoding="utf-8")
    assert 'WAVE_17F_LOCAL_API_RESPONSE_STATUSES:' in source
    assert 'WAVE_17F_BLOCKED_PRODUCTION_API_REQUESTS:' in source
    assert 'WAVE_17F_BROWSER_CONSOLE_ERRORS:' in source
    assert 'page.on("console", observe_browser_console)' in source


def test_diagnostics_do_not_capture_authorization_headers_or_request_bodies():
    source = BROWSER_E2E.read_text(encoding="utf-8")
    assert 'def _safe_browser_request_metadata(request)' in source
    assert 'Record request identity without query strings, headers or bodies.' in source
    helper_start = source.index('def _safe_browser_request_metadata(request)')
    helper_end = source.index('def observe_local_api_response(response)', helper_start)
    diagnostic_helpers = source[helper_start:helper_end]
    assert 'request.headers' not in diagnostic_helpers
    assert 'request.post_data' not in diagnostic_helpers
