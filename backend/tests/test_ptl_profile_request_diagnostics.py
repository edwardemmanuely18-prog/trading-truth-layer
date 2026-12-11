from __future__ import annotations

import asyncio
import json

from app.services.dashboard_v2.diagnostics import (
    DashboardDiagnosticsMiddleware,
    diagnostic_operation,
)


SUBJECT_ID = "5eba6ede-5b50-49f9-8b56-612d84e8e70a"


def test_dashboard_overview_diagnostics_remain_enabled():
    assert diagnostic_operation(
        "GET", "/api/workspaces/1/dashboard/v2/overview"
    ) == "dashboard.overview"


def test_dashboard_middleware_keeps_legacy_event_prefix(capsys):
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/workspaces/1/dashboard/v2/overview",
        "query_string": b"",
        "headers": [],
    }
    sent = []

    async def send(message):
        sent.append(message)

    asyncio.run(DashboardDiagnosticsMiddleware(app)(scope, None, send))
    headers = dict(next(m for m in sent if m["type"] == "http.response.start")["headers"])
    assert b"x-ttl-dashboard-request-id" in headers
    output = capsys.readouterr().out.splitlines()
    events = [line for line in output if line.startswith("[DASHBOARD_V2_DIAG] ")]
    assert len(events) == 2
    assert not any(line.startswith("[PTL_PROFILE_DIAG] ") for line in output)


def test_ptl_profile_read_routes_are_allowlisted():
    base = f"/api/workspaces/1/public-trust-layer/subjects/{SUBJECT_ID}"
    assert diagnostic_operation("GET", base) == "ptl.profile.subject"
    assert diagnostic_operation("GET", base + "/relationships") == "ptl.profile.relationships"
    assert diagnostic_operation(
        "GET", base + "/institutional-intelligence/evidence"
    ) == "ptl.profile.evidence"
    assert diagnostic_operation(
        "GET", base + "/institutional-intelligence/claims"
    ) == "ptl.profile.claims"
    assert diagnostic_operation(
        "GET", base + "/institutional-intelligence/investigations"
    ) == "ptl.profile.investigations"


def test_publication_drafts_are_instrumented_only_when_subject_scoped():
    path = "/api/workspaces/1/public-trust-layer/publication-drafts"
    assert diagnostic_operation(
        "GET", path, f"subject_id={SUBJECT_ID}".encode()
    ) == "ptl.profile.publication_drafts"
    assert diagnostic_operation("GET", path, b"") is None
    assert diagnostic_operation("GET", path, b"subject_id=invalid") is None
    assert diagnostic_operation(
        "GET", path, f"subject_id={SUBJECT_ID}&subject_id={SUBJECT_ID}".encode()
    ) is None


def test_diagnostics_do_not_activate_for_mutations_or_unrelated_routes():
    base = f"/api/workspaces/1/public-trust-layer/subjects/{SUBJECT_ID}"
    assert diagnostic_operation("POST", base) is None
    assert diagnostic_operation("GET", "/api/workspaces/1/public-trust-layer/public-claims") is None
    assert diagnostic_operation("GET", "/api/workspaces/1/investigation-center/cases") is None
    assert diagnostic_operation("GET", "/health") is None


def test_middleware_adds_profile_request_id_and_emits_safe_correlated_events(capsys):
    async def app(scope, receive, send):
        await send({
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"application/json")],
        })
        await send({
            "type": "http.response.body",
            "body": b'{"items":[]}',
            "more_body": False,
        })

    scope = {
        "type": "http",
        "method": "GET",
        "path": f"/api/workspaces/1/public-trust-layer/subjects/{SUBJECT_ID}/institutional-intelligence/claims",
        "query_string": b"",
        "headers": [],
    }
    sent = []

    async def send(message):
        sent.append(message)

    middleware = DashboardDiagnosticsMiddleware(app)
    asyncio.run(middleware(scope, None, send))

    response_start = next(m for m in sent if m["type"] == "http.response.start")
    headers = dict(response_start["headers"])
    assert b"x-ttl-ptl-profile-request-id" in headers
    request_id = headers[b"x-ttl-ptl-profile-request-id"].decode()
    assert len(request_id) == 32

    lines = [
        line for line in capsys.readouterr().out.splitlines()
        if line.startswith("[PTL_PROFILE_DIAG] ")
    ]
    events = [json.loads(line.split(" ", 1)[1]) for line in lines]
    assert len(events) == 2
    assert {event["operation"] for event in events} == {"ptl.profile.claims"}
    assert {event["request_id"] for event in events} == {request_id}
    assert all("elapsed_ms" in event for event in events)
    assert events[-1]["response_bytes"] == len(b'{"items":[]}')
    assert all("subject_id" not in event for event in events)
    assert all("path" not in event for event in events)


def test_non_allowlisted_requests_receive_no_diagnostics_header_or_events(capsys):
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/workspaces/1/public-trust-layer/public-claims",
        "query_string": b"",
        "headers": [],
    }
    sent = []

    async def send(message):
        sent.append(message)

    asyncio.run(DashboardDiagnosticsMiddleware(app)(scope, None, send))
    response_start = next(m for m in sent if m["type"] == "http.response.start")
    assert not any(k.lower().startswith(b"x-ttl-") for k, _ in response_start["headers"])
    assert capsys.readouterr().out == ""
