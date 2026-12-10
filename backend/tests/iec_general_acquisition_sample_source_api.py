"""Wave 16 sample institutional source API for guarded IEC general-acquisition E2E.

This fixture is an in-memory HTTP API bound exclusively to 127.0.0.1:8877.
It is not a broker, production service, or persistent source of record. It emits
one raw risk snapshot and one source-computed VaR metric per page, uses a cursor
for a two-page acquisition, and records request metadata only in process memory.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

BASE_URL = "http://127.0.0.1:8877"
SYSTEM_KEY = "ttl-iec-wave16-sample-risk-api"
SYSTEM_NAME = "TTL Wave 16 Sample Institutional Risk API"
SCHEMA_VERSION = "sample-risk-v1"
FIXTURE_MARKER = "IEC_WAVE16_SAMPLE_API_FIXTURE"
HEALTH_PATH = "/health"
CAPABILITIES_PATH = "/.well-known/ttl-capabilities"
ACQUISITION_PATH = "/api/v1/ttl/acquire"
FIXTURE_INFO_PATH = "/fixture-info"
EXPECTED_PORT = 8877


def iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass
class SampleInstitutionalSourceState:
    """Per-run synthetic records; source data never leaves process memory."""
    run_id: str
    account_id: str
    now: datetime
    second_page_cursor: str = field(init=False)
    source_snapshot_id: str = field(init=False)
    requests: list[dict[str, Any]] = field(default_factory=list)
    page_idempotency_keys: list[str] = field(default_factory=list)
    # Optional only for a separately launched local browser test server. Normal
    # Wave 16 E2E uses the default False and its explicitly seeded test account.
    bind_single_account_from_authorized_scope: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        self.second_page_cursor = f"wave16-risk-page-2-{self.run_id}"
        self.source_snapshot_id = f"wave16-source-snapshot-{self.run_id}"

    def accept_account_scope(self, account_ids: Any) -> bool:
        """Check or, in local UI-test mode only, bind exactly one server-authorized account.

        This fixture still never chooses the account or widens scope. The IEC
        server supplies the resolved account scope after UCS/grant validation.
        In binding mode the first request fixes the account for the fixture's
        lifetime; subsequent pages must use that same single account.
        """
        if not isinstance(account_ids, list) or len(account_ids) != 1:
            return False
        candidate = str(account_ids[0] or "").strip()
        if not candidate or len(candidate) > 128:
            return False
        with self._lock:
            if self.bind_single_account_from_authorized_scope:
                if not self.account_id:
                    self.account_id = candidate
                return self.account_id == candidate
            return self.account_id in account_ids

    def fixture_info(self) -> dict[str, Any]:
        return {
            "fixture_marker": FIXTURE_MARKER,
            "system_key": SYSTEM_KEY,
            "system_name": SYSTEM_NAME,
            "schema_version": SCHEMA_VERSION,
            "network_scope": "LOOPBACK_ONLY",
            "persistence": "NONE",
            "api_scope": "GENERAL_ACQUISITION_E2E_ONLY",
        }

    def capabilities(self) -> dict[str, Any]:
        start = iso(self.now - timedelta(hours=2))
        end = iso(self.now)
        fields = ["portfolio_id", "observed_at", "gross_exposure", "net_exposure", "margin_used", "currency"]
        return {
            "contract": "TTL_INSTITUTIONAL_SOURCE_API",
            "version": "1.1",
            "system_id": SYSTEM_KEY,
            "system_name": SYSTEM_NAME,
            "schema_version": SCHEMA_VERSION,
            "evidence_families": ["RISK_POSITION"],
            "record_types": [],
            "fields": [],
            "source_metrics": [],
            "family_capabilities": [{
                "evidence_family": "RISK_POSITION",
                "record_types": ["RISK_SNAPSHOT"],
                "fields": fields,
                "granularities": ["1d"],
                "source_metrics": [{
                    "metric_key": "var_99_1d",
                    "unit": "USD",
                    "input_basis": "SOURCE_RECORDS",
                    "granularity": "1d",
                    "methodology_name": "Historical simulation",
                    "methodology_version": "2",
                    "history_start": start,
                    "history_end": end,
                    "history_coverage_state": "BOUNDED",
                }],
                "history": {
                    "coverage_state": "BOUNDED",
                    "start": start,
                    "end": end,
                    "notes": FIXTURE_MARKER,
                },
            }],
        }

    def acquisition_page(self, request_doc: dict[str, Any], page_number: int, idempotency_key: str) -> dict[str, Any]:
        if page_number not in {1, 2}:
            raise ValueError("page_number must be 1 or 2")
        observed = self.now - timedelta(minutes=45 if page_number == 1 else 30)
        observed_at = iso(observed)
        native_id = f"wave16-risk-row-{self.run_id[:10]}-{page_number}"
        portfolio_id = f"wave16-portfolio-{self.run_id[:10]}"
        scope = {"account_id": self.account_id}
        fields = {
            "portfolio_id": portfolio_id,
            "observed_at": observed_at,
            "gross_exposure": 125000.0 + page_number * 1000.0,
            "net_exposure": 87500.0 + page_number * 500.0,
            "margin_used": 18000.0 + page_number * 250.0,
            "currency": "USD",
        }
        metric = {
            "metric_key": "var_99_1d",
            "source_metric_id": f"wave16-var-native-{self.run_id[:10]}-{page_number}",
            "value": 4200.0 + page_number * 100.0,
            "unit": "USD",
            "currency": "USD",
            "period_start": iso(self.now - timedelta(hours=2)),
            "period_end": observed_at,
            "granularity": "1d",
            "producer": SYSTEM_KEY,
            "producer_version": "wave16-sample-1.0",
            "methodology_name": "Historical simulation",
            "methodology_version": "2",
            "input_basis": "SOURCE_RECORDS",
            "source_input_refs": [{
                "source_system_id": SYSTEM_KEY,
                "record_type": "RISK_SNAPSHOT",
                "schema_version": SCHEMA_VERSION,
                "source_record_id": native_id,
                "scope": dict(scope),
            }],
            "reported_at": iso(self.now),
            "scope": dict(scope),
            "limitations": [FIXTURE_MARKER],
        }
        complete = page_number == 2
        with self._lock:
            self.requests.append({
                "request_id": request_doc.get("request_id"),
                "cursor": request_doc.get("cursor"),
                "record_types": list((request_doc.get("requirement") or {}).get("record_types") or []),
                "source_metric_keys": list((request_doc.get("requirement") or {}).get("source_metric_keys") or []),
            })
            self.page_idempotency_keys.append(str(idempotency_key or ""))
        return {
            "contract": "TTL_INSTITUTIONAL_ACQUISITION_RESULT",
            "version": "1.0",
            "system_id": SYSTEM_KEY,
            "schema_version": SCHEMA_VERSION,
            "request_id": request_doc.get("request_id"),
            "records": [{
                "record_type": "RISK_SNAPSHOT",
                "source_record_id": native_id,
                "observed_at": observed_at,
                "effective_at": observed_at,
                "scope": scope,
                "fields": fields,
                "raw_payload": dict(fields),
            }],
            "source_metrics": [metric],
            "coverage": {
                "complete": complete,
                "pagination_complete": complete,
                "expected_record_count": 1,
                "returned_record_count": 1,
                "returned_period_start": iso(self.now - timedelta(hours=2)),
                "returned_period_end": observed_at,
                "limitations": [],
                "reason_codes": [],
                "source_snapshot_id": self.source_snapshot_id,
            },
            "next_cursor": None if complete else self.second_page_cursor,
        }


def start_sample_api(state: SampleInstitutionalSourceState) -> tuple[ThreadingHTTPServer, threading.Thread]:
    """Start a bounded loopback-only source API on the exact authorized test port."""
    class Handler(BaseHTTPRequestHandler):
        server_version = "TTLWave16SampleAPI/1.0"
        sys_version = ""

        def log_message(self, *_args: Any) -> None:
            return

        def send_json(self, status: int, body: dict[str, Any]) -> None:
            payload = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            if self.path == FIXTURE_INFO_PATH:
                self.send_json(200, state.fixture_info())
            elif self.path == HEALTH_PATH:
                self.send_json(200, {"status": "ok", "fixture_marker": FIXTURE_MARKER, "persistence": "NONE"})
            elif self.path == CAPABILITIES_PATH:
                self.send_json(200, state.capabilities())
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            if self.path != ACQUISITION_PATH:
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 512 * 1024:
                    self.send_error(413)
                    return
                document = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                self.send_error(400)
                return
            if not isinstance(document, dict):
                self.send_error(400)
                return
            requirement = document.get("requirement") or {}
            if requirement.get("record_types") != ["RISK_SNAPSHOT"] or requirement.get("source_metric_keys") != ["var_99_1d"]:
                self.send_json(403, {"code": "SAMPLE_API_SCOPE_REJECTED"})
                return
            if not {"portfolio_id", "observed_at", "gross_exposure"}.issubset(set(requirement.get("fields") or [])):
                self.send_json(403, {"code": "SAMPLE_API_FIELDS_REJECTED"})
                return
            request_scope = ((document.get("scope") or {}).get("request") or {})
            if not state.accept_account_scope(request_scope.get("account_ids") or []):
                self.send_json(403, {"code": "SAMPLE_API_ACCOUNT_SCOPE_REJECTED"})
                return
            cursor = document.get("cursor")
            if cursor is None:
                page_number = 1
            elif cursor == state.second_page_cursor:
                page_number = 2
            else:
                self.send_json(400, {"code": "SAMPLE_API_CURSOR_REJECTED"})
                return
            self.send_json(200, state.acquisition_page(
                document, page_number, str(self.headers.get("Idempotency-Key", "")),
            ))

    try:
        server = ThreadingHTTPServer(("127.0.0.1", EXPECTED_PORT), Handler)
    except OSError:
        raise RuntimeError("Wave 16 sample API fixture port is unavailable; inspect any prior fixture before retrying.") from None
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, name="ttl-iec-wave16-sample-api", daemon=True)
    thread.start()
    return server, thread


def stop_sample_api(server: ThreadingHTTPServer | None, thread: threading.Thread | None) -> None:
    if server is not None:
        try:
            server.shutdown()
            server.server_close()
        except Exception:
            pass
    if thread is not None and thread.is_alive():
        thread.join(timeout=2.0)
