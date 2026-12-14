# Temporary request-scoped diagnostics for the Dashboard V2 overview endpoint.
from __future__ import annotations

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter
from typing import Any, Iterator
from uuid import uuid4

_REQUEST_CONTEXT: ContextVar[dict[str, Any] | None] = ContextVar(
    "ttl_dashboard_v2_diagnostics_request", default=None
)
_ACTIVE_STAGE: ContextVar[str | None] = ContextVar(
    "ttl_dashboard_v2_diagnostics_stage", default=None
)

_SAFE_FIELDS = frozenset({
    "duration_ms",
    "total_duration_ms",
    "elapsed_ms",
    "outcome",
    "error_class",
    "connection_invalidated",
    "operation",
    "attempt",
    "requested_count",
    "returned_count",
    "row_count",
    "limit",
    "dialect",
    "source_status",
    "limitation_code",
    "policy_id",
    "status_code",
    "response_bytes",
    "database_name",
    "database_role",
    "database_search_path",
    "database_application_name",
    "database_host",
    "database_url_name",
    "database_port",
    "database_backend_pid",
    "workspace_rls_context",
    "revision_relation_unqualified",
    "revision_relation_qualified",
    "neon_project_id",
    "neon_branch_id",
    "sqlstate",
    "database_message",
})
_OVERVIEW_PATH = re.compile(r"^/api/workspaces/[1-9][0-9]*/dashboard/v2/overview$")
_ASSESSMENT_PATH = re.compile(r"^/api/workspaces/[1-9][0-9]*/dashboard/v2/trust-intelligence-assessment$")
_INVESTIGATION_OVERSIGHT_PATH = re.compile(r"^/api/workspaces/[1-9][0-9]*/dashboard/v2/investigation-action-oversight$")
_MARKET_ENVIRONMENT_CONTEXT_PATH = re.compile(r"^/api/workspaces/[1-9][0-9]*/dashboard/v2/market-environment-context$")


def _safe_payload(fields: dict[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in fields.items():
        if key not in _SAFE_FIELDS or value is None:
            continue
        if key in {"duration_ms", "total_duration_ms", "elapsed_ms"}:
            try:
                safe[key] = round(float(value), 3)
            except (TypeError, ValueError):
                continue
        elif key in {"attempt", "requested_count", "returned_count", "row_count", "limit", "status_code", "response_bytes", "database_port", "database_backend_pid"}:
            if type(value) is int and value >= 0:
                safe[key] = value
        elif key == "connection_invalidated":
            if isinstance(value, bool):
                safe[key] = value
        elif key == "sqlstate":
            if isinstance(value, str) and re.fullmatch(r"[0-9A-Z]{5}", value):
                safe[key] = value
        elif key == "database_message":
            if isinstance(value, str):
                # Only PostgreSQL message_primary is passed here; never log SQL,
                # bound parameters, exception reprs, or row contents.
                safe[key] = re.sub(r"\s+", " ", value).strip()[:240]
        else:
            # These fields are code-owned tokens, never exception messages or user data.
            if isinstance(value, str):
                safe[key] = value[:80]
    return safe


def emit_event(stage: str, event: str, **fields: Any) -> None:
    context = _REQUEST_CONTEXT.get()
    if context is None:
        return
    payload = {
        "request_id": context["request_id"],
        "stage": str(stage)[:80],
        "event": str(event)[:40],
    }
    operation = context.get("operation")
    if isinstance(operation, str):
        payload["operation"] = operation[:80]
    started_at = context.get("started_at")
    if isinstance(started_at, (int, float)):
        payload["elapsed_ms"] = (perf_counter() - float(started_at)) * 1000.0
    active_stage = _ACTIVE_STAGE.get()
    if active_stage:
        payload["active_stage"] = active_stage[:80]
    payload.update(_safe_payload(fields))
    prefix = (
        "[PTL_PROFILE_DIAG]"
        if str(operation or "").startswith("ptl.profile.")
        else "[DASHBOARD_V2_DIAG]"
    )
    print(prefix + " " + json.dumps(payload, sort_keys=True, separators=(",", ":")), flush=True)


def emit_database_identity(db: Any, *, stage: str) -> None:
    """Emit safe identity metadata from the exact application Session connection.

    This diagnostic deliberately omits credentials, full connection URLs, SQL text,
    parameters, and claim/evidence data. The nested transaction keeps the probe
    isolated from the caller's authenticated workspace transaction.
    """
    if _REQUEST_CONTEXT.get() is None:
        return

    bind_getter = getattr(db, "get_bind", None)
    try:
        bind = bind_getter() if callable(bind_getter) else getattr(db, "bind", None)
    except Exception:
        bind = getattr(db, "bind", None)
    dialect_name = getattr(getattr(bind, "dialect", None), "name", None)
    if dialect_name != "postgresql":
        return

    url = getattr(bind, "url", None)
    host = getattr(url, "host", None)
    url_database = getattr(url, "database", None)
    savepoint = None
    try:
        from sqlalchemy import text

        connection = db.connection()
        savepoint = connection.begin_nested()
        row = connection.execute(
            text(
                "SELECT "
                "current_database() AS database_name, "
                "current_user AS database_role, "
                "current_setting('search_path') AS database_search_path, "
                "current_setting('application_name', true) AS database_application_name, "
                "NULLIF(current_setting('ttl.workspace_id', true), '') AS workspace_rls_context, "
                "inet_server_port() AS database_port, "
                "pg_backend_pid() AS database_backend_pid, "
                "to_regclass('ucs_claim_snapshot_revisions')::text AS revision_relation_unqualified, "
                "to_regclass('public.ucs_claim_snapshot_revisions')::text AS revision_relation_qualified, "
                "current_setting('neon.project_id', true) AS neon_project_id, "
                "current_setting('neon.branch_id', true) AS neon_branch_id"
            )
        ).mappings().first()
        savepoint.commit()
    except Exception as exc:
        try:
            if savepoint is not None and savepoint.is_active:
                savepoint.rollback()
        except Exception:
            pass
        emit_event(
            stage,
            "database_identity_unavailable",
            outcome="diagnostic_error",
            error_class=type(exc).__name__,
            database_host=(str(host)[:80] if host else None),
            database_url_name=(str(url_database)[:80] if url_database else None),
        )
        return

    if row is None:
        emit_event(
            stage,
            "database_identity_unavailable",
            outcome="empty_identity_result",
            database_host=(str(host)[:80] if host else None),
            database_url_name=(str(url_database)[:80] if url_database else None),
        )
        return

    emit_event(
        stage,
        "database_identity",
        dialect=dialect_name,
        database_name=row.get("database_name"),
        database_role=row.get("database_role"),
        database_search_path=row.get("database_search_path"),
        database_application_name=row.get("database_application_name"),
        database_host=(str(host)[:80] if host else None),
        database_url_name=(str(url_database)[:80] if url_database else None),
        database_port=row.get("database_port"),
        database_backend_pid=row.get("database_backend_pid"),
        workspace_rls_context=row.get("workspace_rls_context"),
        revision_relation_unqualified=row.get("revision_relation_unqualified"),
        revision_relation_qualified=row.get("revision_relation_qualified"),
        neon_project_id=row.get("neon_project_id"),
        neon_branch_id=row.get("neon_branch_id"),
    )

@contextmanager
def timed_stage(stage: str, **fields: Any) -> Iterator[None]:
    if _REQUEST_CONTEXT.get() is None:
        yield
        return
    started = perf_counter()
    token = _ACTIVE_STAGE.set(str(stage)[:80])
    emit_event(stage, "started", **fields)
    try:
        yield
    except BaseException as exc:
        emit_event(
            stage,
            "completed",
            outcome="error",
            duration_ms=(perf_counter() - started) * 1000.0,
            error_class=type(exc).__name__,
            **fields,
        )
        raise
    else:
        emit_event(
            stage,
            "completed",
            outcome="success",
            duration_ms=(perf_counter() - started) * 1000.0,
            **fields,
        )
    finally:
        _ACTIVE_STAGE.reset(token)


_PROFILE_SUBJECT_ID = r"[0-9a-fA-F-]{36}"
_PTL_PROFILE_PATHS = (
    (re.compile(rf"^/api/workspaces/[1-9][0-9]*/public-trust-layer/subjects/{_PROFILE_SUBJECT_ID}$"), "ptl.profile.subject"),
    (re.compile(rf"^/api/workspaces/[1-9][0-9]*/public-trust-layer/subjects/{_PROFILE_SUBJECT_ID}/relationships$"), "ptl.profile.relationships"),
    (re.compile(rf"^/api/workspaces/[1-9][0-9]*/public-trust-layer/subjects/{_PROFILE_SUBJECT_ID}/institutional-intelligence/evidence$"), "ptl.profile.evidence"),
    (re.compile(rf"^/api/workspaces/[1-9][0-9]*/public-trust-layer/subjects/{_PROFILE_SUBJECT_ID}/institutional-intelligence/claims$"), "ptl.profile.claims"),
    (re.compile(rf"^/api/workspaces/[1-9][0-9]*/public-trust-layer/subjects/{_PROFILE_SUBJECT_ID}/institutional-intelligence/investigations$"), "ptl.profile.investigations"),
)
_PTL_PUBLICATION_DRAFTS_PATH = re.compile(
    r"^/api/workspaces/[1-9][0-9]*/public-trust-layer/publication-drafts$"
)
_UUID_QUERY_VALUE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def diagnostic_operation(
    method: str,
    path: str,
    query_string: bytes | str = b"",
) -> str | None:
    """Return a code-owned operation label for approved diagnostics routes only.

    The URL, workspace/subject identifiers and query values are never emitted.
    """
    if str(method).upper() != "GET":
        return None
    normalized_path = str(path or "")
    if _OVERVIEW_PATH.fullmatch(normalized_path):
        return "dashboard.overview"
    if _ASSESSMENT_PATH.fullmatch(normalized_path):
        return "dashboard.trust_intelligence_assessment"
    if _INVESTIGATION_OVERSIGHT_PATH.fullmatch(normalized_path):
        return "dashboard.investigation_action_oversight"
    if _MARKET_ENVIRONMENT_CONTEXT_PATH.fullmatch(normalized_path):
        return "dashboard.market_environment_context"
    for pattern, operation in _PTL_PROFILE_PATHS:
        if pattern.fullmatch(normalized_path):
            return operation
    if _PTL_PUBLICATION_DRAFTS_PATH.fullmatch(normalized_path):
        from urllib.parse import parse_qs

        raw_query = query_string.decode("ascii", errors="ignore") if isinstance(query_string, bytes) else str(query_string or "")
        subject_values = parse_qs(raw_query, keep_blank_values=False).get("subject_id", [])
        if len(subject_values) == 1 and _UUID_QUERY_VALUE.fullmatch(subject_values[0]):
            return "ptl.profile.publication_drafts"
    return None


class DashboardDiagnosticsMiddleware:
    # Request-scoped diagnostics for Dashboard projections and allowlisted PTL profile GETs.
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        operation = diagnostic_operation(
            str(scope.get("method", "")),
            str(scope.get("path", "")),
            scope.get("query_string", b""),
        )
        if operation is None:
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        started = perf_counter()
        context_token = _REQUEST_CONTEXT.set({
            "request_id": request_id,
            "operation": operation,
            "started_at": started,
        })
        status_code: int | None = None
        response_bytes = 0
        emit_event("request", "started", outcome="started", operation=operation)

        async def send_with_diagnostics(message):
            nonlocal status_code, response_bytes
            if message.get("type") == "http.response.start":
                status_code = int(message.get("status", 0))
                headers = list(message.get("headers", []))
                request_header = (
                    b"x-ttl-dashboard-request-id"
                    if operation in {
                        "dashboard.overview",
                        "dashboard.trust_intelligence_assessment",
                        "dashboard.investigation_action_oversight",
                        "dashboard.market_environment_context",
                    }
                    else b"x-ttl-ptl-profile-request-id"
                )
                headers = [
                    (key, value)
                    for key, value in headers
                    if key.lower() not in {
                        b"x-ttl-dashboard-request-id",
                        b"x-ttl-ptl-profile-request-id",
                    }
                ]
                headers.append((request_header, request_id.encode("ascii")))
                message = dict(message)
                message["headers"] = headers
            elif message.get("type") == "http.response.body":
                response_bytes += len(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, receive, send_with_diagnostics)
        except BaseException as exc:
            emit_event(
                "request",
                "completed",
                outcome="exception",
                duration_ms=(perf_counter() - started) * 1000.0,
                status_code=status_code,
                response_bytes=response_bytes,
                error_class=type(exc).__name__,
                operation=operation,
            )
            raise
        else:
            emit_event(
                "request",
                "completed",
                outcome="success" if status_code is not None and 200 <= status_code < 300 else "http_error",
                duration_ms=(perf_counter() - started) * 1000.0,
                status_code=status_code,
                response_bytes=response_bytes,
                operation=operation,
            )
        finally:
            _REQUEST_CONTEXT.reset(context_token)
