"""Controlled authenticated IEC risk-core acquisition E2E against dedicated staging.

This risk-specific sibling of ``iec_staging_claim_acquisition_e2e.py`` starts its
own non-persistent loopback fixture and reuses the reviewed database guards,
JWT/RBAC setup, identity-scoped cleanup planner, and API helper from the DEAL
runner. It validates the real FastAPI route + canonical UCS, PSC, UEA, SQL
Registry, source-metric lineage, and durable checkpoint path. It never performs
claim materialization, TVS verification, or lifecycle transitions.

The parent PowerShell runner must supply the exact dedicated iec-staging URL,
TEST-only process gates, and deployment-managed cursor encryption key. This
module refuses to create a tenant until database identity, the direct-SQL
checkpoint schema contract, and cursor encryption configuration are proven.
This project provisions the checkpoint schema through reviewed SQL in Neon;
no migration revision state is required or consulted.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import traceback
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from sqlalchemy import text
from fastapi.testclient import TestClient

from iec_staging_claim_acquisition_e2e import (
    E2EFailure,
    EXPECTED_DATABASE,
    EXPECTED_HOST,
    FIXTURE_MARKER,
    _api,
    _cleanup_synthetic_tenant,
    _count_registry,
    _preflight_staging,
    _safe_text,
    require,
)

FIXTURE_BASE_URL = "http://127.0.0.1:8877"
FIXTURE_PATHS = {
    "health": "/health",
    "capabilities": "/.well-known/ttl-capabilities",
    "acquisition": "/api/v1/ttl/acquire",
}
SYSTEM_ID = "risk-core"
SYSTEM_NAME = "TTL Synthetic Risk Core Fixture"
SCHEMA_VERSION = "risk-v1"
CHECKPOINT_TABLE = "iec_institutional_acquisition_checkpoints"
EXPECTED_ROUTE = (
    "/api/workspaces/{workspace_id}/institutional-evidence-connectivity/"
    "profiles/{profile_id}/institutional-sources/{system_connection_id}/"
    "claims/{claim_id}/versions/{claim_version_number}/acquisitions"
)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


_DIAGNOSTIC_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")
_DIAGNOSTIC_SENSITIVE_CODE_SEGMENTS = {
    "APIKEY", "BEARER", "CREDENTIAL", "CREDENTIALS", "DATABASE", "KEY",
    "MYSQL", "PASSWORD", "PASSWD", "PAYLOAD", "POSTGRES", "SECRET", "TOKEN",
    "URL", "URI",
}


def _diagnostic_code(value: Any) -> str:
    """Return a stable code token, redacting free text and secret-like tokens."""
    if not isinstance(value, str):
        return "UNAVAILABLE_OR_REDACTED"
    candidate = value.strip().upper()
    if not _DIAGNOSTIC_CODE_PATTERN.fullmatch(candidate):
        return "UNAVAILABLE_OR_REDACTED"
    if _DIAGNOSTIC_SENSITIVE_CODE_SEGMENTS.intersection(candidate.split("_")):
        return "UNAVAILABLE_OR_REDACTED"
    return candidate


def _diagnostic_code_list(value: Any, *, limit: int = 20) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    result: list[str] = []
    for item in value[:limit]:
        code = _diagnostic_code(item)
        if code != "UNAVAILABLE_OR_REDACTED" and code not in result:
            result.append(code)
    return result


def _diagnostic_count(value: Any) -> int:
    if not isinstance(value, (list, tuple)):
        return 0
    return len(value)


def _diagnostic_nonnegative_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def _diagnostic_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _risk_acquisition_diagnostic_summary(response: Any) -> dict[str, Any]:
    """Build a credential-free, payload-free diagnostic view of a failed acquisition."""
    if not isinstance(response, dict):
        response = {}

    routes = []
    raw_routes = response.get("routes")
    if isinstance(raw_routes, list):
        for route in raw_routes[:20]:
            if not isinstance(route, dict):
                continue
            routes.append({
                "dispatch_family": _diagnostic_code(route.get("dispatch_family")),
                "transport_outcome": _diagnostic_code(route.get("transport_outcome")),
                "registration_outcome": _diagnostic_code(route.get("registration_outcome")),
                "registered_evidence_ref_count": _diagnostic_count(route.get("registered_evidence_refs")),
                "registered_source_metric_ref_count": _diagnostic_count(route.get("registered_source_metric_refs")),
            })

    requirements = []
    raw_requirements = response.get("requirements")
    if isinstance(raw_requirements, list):
        for index, item in enumerate(raw_requirements[:20], start=1):
            if not isinstance(item, dict):
                continue
            coverage = item.get("coverage_ratio")
            if isinstance(coverage, bool) or not isinstance(coverage, (int, float)):
                coverage = None
            elif not (-1_000_000 <= float(coverage) <= 1_000_000):
                coverage = None
            else:
                coverage = round(float(coverage), 6)
            requirements.append({
                "requirement_index": index,
                "availability_state": _diagnostic_code(item.get("availability_state")),
                "requested": _diagnostic_bool(item.get("requested")),
                "supported": _diagnostic_bool(item.get("supported")),
                "authorized": _diagnostic_bool(item.get("authorized")),
                "returned": _diagnostic_bool(item.get("returned")),
                "registered": _diagnostic_bool(item.get("registered")),
                "records_returned": _diagnostic_nonnegative_int(item.get("records_returned")),
                "coverage_ratio": coverage,
                "observed_record_types": _diagnostic_code_list(item.get("observed_record_types")),
                "observed_fields": _diagnostic_code_list(item.get("observed_fields")),
                "limitations": _diagnostic_code_list(item.get("limitations")),
                "reason_codes": _diagnostic_code_list(item.get("reason_codes")),
                "evidence_ref_count": _diagnostic_count(item.get("evidence_refs")),
                "source_metric_ref_count": _diagnostic_count(item.get("registered_source_metric_refs")),
            })

    errors = []
    raw_errors = response.get("errors")
    if isinstance(raw_errors, list):
        for item in raw_errors[:20]:
            if not isinstance(item, dict):
                continue
            errors.append({
                "stage": _diagnostic_code(item.get("stage")),
                "reason": _diagnostic_code(item.get("reason")),
            })

    return {
        "status": _diagnostic_code(response.get("status")),
        "transport_outcome": _diagnostic_code(response.get("transport_outcome")),
        "registration_outcome": _diagnostic_code(response.get("registration_outcome")),
        "canonical_availability_state": _diagnostic_code(response.get("canonical_availability_state")),
        "registered_evidence_ref_count": _diagnostic_count(response.get("registered_evidence_refs")),
        "registered_source_metric_ref_count": _diagnostic_count(response.get("registered_source_metric_refs")),
        "route_count": len(routes),
        "requirement_count": len(requirements),
        "routes": routes,
        "requirements": requirements,
        "errors": errors,
    }


def _print_risk_acquisition_diagnostics(response: Any) -> None:
    """Emit only allowlisted status/counter/code fields from a failed API response."""
    print("RISK_ACQUISITION_DIAGNOSTIC_BEGIN")
    print(json.dumps(_risk_acquisition_diagnostic_summary(response), sort_keys=True, separators=(",", ":")))
    print("RISK_ACQUISITION_DIAGNOSTIC_END")


class RiskFixtureState:
    def __init__(self, *, suffix: str, account_id: str, now: datetime) -> None:
        self.suffix = suffix
        self.account_id = account_id
        self.now = now
        self.cursor_page_2 = f"risk-page-2-{suffix}"
        self.source_snapshot_id = f"risk-snapshot-{suffix}"
        self.requests: list[dict[str, Any]] = []
        self.request_idempotency_keys: list[str] = []

    def capabilities(self) -> dict[str, Any]:
        start = _iso(self.now - timedelta(hours=2))
        end = _iso(self.now)
        fields = ["portfolio_id", "observed_at", "gross_exposure", "net_exposure", "margin_used", "currency"]
        return {
            "contract": "TTL_INSTITUTIONAL_SOURCE_API",
            "version": "1.1",
            "system_id": SYSTEM_ID,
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

    def page(self, request_doc: dict[str, Any], page_number: int) -> dict[str, Any]:
        observed = self.now - timedelta(minutes=45 if page_number == 1 else 30)
        observed_iso = _iso(observed)
        native_id = f"risk-row-{self.suffix[:10]}-{page_number}"
        portfolio_id = f"fixture-portfolio-{self.suffix[:10]}"
        scope = {"account_id": self.account_id}
        fields = {
            "portfolio_id": portfolio_id,
            "observed_at": observed_iso,
            "gross_exposure": 125000.0 + page_number * 1000.0,
            "net_exposure": 87500.0 + page_number * 500.0,
            "margin_used": 18000.0 + page_number * 250.0,
            "currency": "USD",
        }
        source_metric = {
            "metric_key": "var_99_1d",
            "source_metric_id": f"var-native-{self.suffix[:10]}-{page_number}",
            "value": 4200.0 + page_number * 100.0,
            "unit": "USD",
            "currency": "USD",
            "period_start": _iso(self.now - timedelta(hours=2)),
            "period_end": observed_iso,
            "granularity": "1d",
            "producer": SYSTEM_ID,
            "producer_version": "4.2-synthetic",
            "methodology_name": "Historical simulation",
            "methodology_version": "2",
            "input_basis": "SOURCE_RECORDS",
            "source_input_refs": [{
                "source_system_id": SYSTEM_ID,
                "record_type": "RISK_SNAPSHOT",
                "schema_version": SCHEMA_VERSION,
                "source_record_id": native_id,
                "scope": dict(scope),
            }],
            "reported_at": _iso(self.now),
            "scope": dict(scope),
            "limitations": [FIXTURE_MARKER],
        }
        complete = page_number == 2
        return {
            "contract": "TTL_INSTITUTIONAL_ACQUISITION_RESULT",
            "version": "1.0",
            "system_id": SYSTEM_ID,
            "schema_version": SCHEMA_VERSION,
            "request_id": request_doc.get("request_id"),
            "records": [{
                "record_type": "RISK_SNAPSHOT",
                "source_record_id": native_id,
                "observed_at": observed_iso,
                "effective_at": observed_iso,
                "scope": scope,
                "fields": fields,
                "raw_payload": dict(fields),
            }],
            "source_metrics": [source_metric],
            "coverage": {
                "complete": complete,
                "pagination_complete": complete,
                "expected_record_count": 1,
                "returned_record_count": 1,
                "returned_period_start": _iso(self.now - timedelta(hours=2)),
                "returned_period_end": observed_iso,
                "limitations": [],
                "reason_codes": [],
                "source_snapshot_id": self.source_snapshot_id,
            },
            "next_cursor": None if complete else self.cursor_page_2,
        }


def _start_fixture(state: RiskFixtureState) -> tuple[ThreadingHTTPServer, threading.Thread]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def _send_json(self, status: int, body: dict[str, Any]) -> None:
            payload = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if self.path == "/fixture-info":
                self._send_json(200, {
                    "fixture": FIXTURE_MARKER,
                    "system_id": SYSTEM_ID,
                    "schema_version": SCHEMA_VERSION,
                    "network_scope": "LOOPBACK_ONLY",
                    "persistence": "NONE",
                })
            elif self.path == FIXTURE_PATHS["health"]:
                self._send_json(200, {"status": "ok", "fixture": FIXTURE_MARKER})
            elif self.path == FIXTURE_PATHS["capabilities"]:
                self._send_json(200, state.capabilities())
            else:
                self.send_error(404)

        def do_POST(self):
            if self.path != FIXTURE_PATHS["acquisition"]:
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 1_048_576:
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
                self.send_error(403)
                return
            if not {"portfolio_id", "observed_at", "gross_exposure"}.issubset(set(requirement.get("fields") or [])):
                self.send_error(403)
                return
            request_scope = ((document.get("scope") or {}).get("request") or {})
            if state.account_id not in (request_scope.get("account_ids") or []):
                self.send_error(403)
                return
            cursor = document.get("cursor")
            if cursor is None:
                page_number = 1
            elif cursor == state.cursor_page_2:
                page_number = 2
            else:
                self.send_error(400)
                return
            state.requests.append({
                "request_id": document.get("request_id"),
                "cursor": cursor,
                "record_types": list(requirement.get("record_types") or []),
                "source_metric_keys": list(requirement.get("source_metric_keys") or []),
            })
            state.request_idempotency_keys.append(str(self.headers.get("Idempotency-Key", "")))
            self._send_json(200, state.page(document, page_number))

    try:
        server = ThreadingHTTPServer(("127.0.0.1", 8877), Handler)
    except OSError as exc:
        raise E2EFailure(
            "RISK_CORE_LOOPBACK_FIXTURE_PORT_UNAVAILABLE: 127.0.0.1:8877 is already in use; stop any prior fixture and inspect cleanup state."
        ) from None
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, name="ttl-risk-core-staging-fixture", daemon=True)
    thread.start()
    return server, thread


def _fixture_preflight_risk() -> None:
    def get_json(path: str) -> dict[str, Any]:
        request = Request(FIXTURE_BASE_URL + path, headers={"Accept": "application/json"})
        try:
            with urlopen(request, timeout=3.0) as response:
                body = response.read(256 * 1024)
                status = int(response.status)
        except (URLError, TimeoutError, OSError) as exc:
            raise E2EFailure(f"Risk-core fixture GET {path} failed ({type(exc).__name__}).") from None
        require(status == 200, f"Risk-core fixture GET {path} returned HTTP {status}.")
        parsed = json.loads(body.decode("utf-8"))
        require(isinstance(parsed, dict), f"Risk-core fixture GET {path} must return an object.")
        return parsed

    info = get_json("/fixture-info")
    health = get_json(FIXTURE_PATHS["health"])
    caps = get_json(FIXTURE_PATHS["capabilities"])
    require(info == {
        "fixture": FIXTURE_MARKER,
        "system_id": SYSTEM_ID,
        "schema_version": SCHEMA_VERSION,
        "network_scope": "LOOPBACK_ONLY",
        "persistence": "NONE",
    }, "Risk-core fixture identity/persistence contract mismatched.")
    require(health.get("status") == "ok" and health.get("fixture") == FIXTURE_MARKER, "Risk-core fixture health contract failed.")
    require(caps.get("contract") == "TTL_INSTITUTIONAL_SOURCE_API" and caps.get("version") == "1.1", "Risk-core capability contract version mismatch.")
    require(caps.get("system_id") == SYSTEM_ID and caps.get("schema_version") == SCHEMA_VERSION, "Risk-core capability identity mismatch.")
    require(caps.get("evidence_families") == ["RISK_POSITION"], "Risk-core capability family is not exactly RISK_POSITION.")
    require(caps.get("record_types") == [] and caps.get("fields") == [] and caps.get("source_metrics") == [], "Risk-core v1.1 capability document must keep aggregate declarations empty.")
    families = caps.get("family_capabilities")
    require(isinstance(families, list) and len(families) == 1, "Risk-core must declare exactly one family-scoped capability.")
    family = families[0]
    require(family.get("evidence_family") == "RISK_POSITION", "Risk-core family capability identity mismatch.")
    require(family.get("record_types") == ["RISK_SNAPSHOT"], "Risk-core must declare only RISK_SNAPSHOT.")
    require(set(family.get("fields") or []) >= {"portfolio_id", "observed_at", "gross_exposure"}, "Risk-core required fields are not declared.")
    require("1d" in family.get("granularities", []), "Risk-core is missing 1d granularity.")
    metrics = family.get("source_metrics") or []
    require(len(metrics) == 1 and metrics[0].get("metric_key") == "var_99_1d" and metrics[0].get("unit") == "USD", "Risk-core must declare only the typed USD var_99_1d source metric.")
    print("RISK_CORE_LOOPBACK_HEALTH_AND_CAPABILITY: PASS")
    print("RISK_CORE_FIXTURE_IDENTITY: SYNTHETIC_FIXTURE_ONLY")
    print("RISK_CORE_FIXTURE_PERSISTENCE: NONE")


CHECKPOINT_REQUIRED_COLUMNS = {
    "checkpoint_key": ("character varying", 64, "NO"),
    "workspace_id": ("integer", None, "NO"),
    "institutional_profile_id": ("character varying", 128, "NO"),
    "source_node_id": ("character varying", 128, "NO"),
    "psc_id": ("character varying", 128, "NO"),
    "connection_id": ("character varying", 128, "NO"),
    "authorization_grant_ref": ("character varying", 128, "NO"),
    "request_id": ("character varying", 128, "NO"),
    "requirement_id": ("character varying", 128, "NO"),
    "dataset_key": ("character varying", 64, "NO"),
    "cursor_ciphertext": ("text", None, "YES"),
    "cursor_fingerprint": ("character varying", 64, "YES"),
    "seen_cursor_fingerprints_json": ("json", None, "NO"),
    "registered_evidence_refs_json": ("json", None, "NO"),
    "registered_source_metric_refs_json": ("json", None, "NO"),
    "pages_committed": ("integer", None, "NO"),
    "records_committed": ("integer", None, "NO"),
    "metrics_committed": ("integer", None, "NO"),
    "bytes_committed": ("integer", None, "NO"),
    "source_snapshot_id": ("character varying", 256, "YES"),
    "state": ("character varying", 32, "NO"),
    "lease_owner": ("character varying", 128, "YES"),
    "lease_expires_at": ("timestamp with time zone", None, "YES"),
    "page_retry_count": ("integer", None, "NO"),
    "started_at": ("timestamp with time zone", None, "NO"),
    "updated_at": ("timestamp with time zone", None, "NO"),
    "expires_at": ("timestamp with time zone", None, "NO"),
    "completed_at": ("timestamp with time zone", None, "YES"),
    "last_error_code": ("character varying", 128, "YES"),
    "version": ("integer", None, "NO"),
}
CHECKPOINT_REQUIRED_INDEXES = {
    "ix_iec_checkpoint_scope_state": ("workspace_id", "institutional_profile_id", "state"),
    "ix_iec_checkpoint_lease": ("state", "lease_expires_at"),
    "ix_iec_checkpoint_expiry": ("expires_at",),
}
CHECKPOINT_REQUIRED_CONSTRAINTS = {
    "iec_institutional_acquisition_checkpoints_pkey",
    "ck_iec_checkpoint_state",
    "ck_iec_checkpoint_counters_nonnegative",
    "ck_iec_checkpoint_version_positive",
}
REGISTRY_UNIQUE_INDEX = "uq_v2_evidence_registry_workspace_hash"


def _staging_checkpoint_preflight(engine: Any) -> int:
    from app.services.institutional_evidence_connectivity.pagination_checkpoint import FernetCursorProtector

    # Validate the deployment-managed encryption key and exact direct-SQL schema
    # before creating any synthetic rows. This project provisions Neon schema
    # through reviewed direct SQL and does not consult migration revision metadata.
    FernetCursorProtector.from_environment()
    with engine.connect() as connection:
        current_db = str(connection.execute(text("SELECT current_database()")).scalar_one()).lower()
        require(current_db == EXPECTED_DATABASE.lower(), "Connected PostgreSQL database differs from the reviewed staging database; no synthetic tenant was created.")
        tables = set(connection.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'"
        )).scalars().all())
        require(CHECKPOINT_TABLE in tables, "IEC checkpoint table is missing; run the reviewed direct SQL checkpoint DDL in the dedicated Neon database before staging E2E. No synthetic tenant was created.")
        require("v2_evidence_registry" in tables, "Canonical Evidence Registry table is missing; no synthetic tenant was created.")

        column_rows = connection.execute(text("""
            SELECT column_name, data_type, character_maximum_length, is_nullable
            FROM information_schema.columns
            WHERE table_schema='public' AND table_name=:table_name
        """), {"table_name": CHECKPOINT_TABLE}).all()
        actual_columns = {
            str(row[0]): (str(row[1]), row[2], str(row[3]))
            for row in column_rows
        }
        missing_columns = sorted(set(CHECKPOINT_REQUIRED_COLUMNS) - set(actual_columns))
        require(not missing_columns, "IEC checkpoint table is missing required columns: " + ", ".join(missing_columns) + ". No synthetic tenant was created.")
        mismatched_columns = sorted(
            name for name, expected in CHECKPOINT_REQUIRED_COLUMNS.items()
            if actual_columns.get(name) != expected
        )
        require(not mismatched_columns, "IEC checkpoint column types/nullability differ from the direct-SQL contract: " + ", ".join(mismatched_columns) + ". No synthetic tenant was created.")

        index_rows = connection.execute(text("""
            SELECT i.relname, ix.indisunique, ix.indisvalid, ix.indislive, pg_get_indexdef(i.oid)
            FROM pg_class t
            JOIN pg_namespace n ON n.oid=t.relnamespace
            JOIN pg_index ix ON ix.indrelid=t.oid
            JOIN pg_class i ON i.oid=ix.indexrelid
            WHERE n.nspname='public' AND t.relname=:table_name
        """), {"table_name": CHECKPOINT_TABLE}).all()
        actual_indexes = {
            str(row[0]): (bool(row[1]), bool(row[2]), bool(row[3]), str(row[4]).lower().replace('"', ''))
            for row in index_rows
        }
        missing_indexes = sorted(set(CHECKPOINT_REQUIRED_INDEXES) - set(actual_indexes))
        require(not missing_indexes, "IEC checkpoint indexes are missing: " + ", ".join(missing_indexes) + ". No synthetic tenant was created.")
        invalid_indexes = []
        for name, expected_columns in CHECKPOINT_REQUIRED_INDEXES.items():
            unique, valid, live, definition = actual_indexes[name]
            expected_fragment = "(" + ", ".join(expected_columns) + ")"
            if not valid or not live or unique or expected_fragment not in definition:
                invalid_indexes.append(name)
        require(not invalid_indexes, "IEC checkpoint indexes are invalid or do not match the approved column order: " + ", ".join(invalid_indexes) + ". No synthetic tenant was created.")

        constraint_rows = connection.execute(text("""
            SELECT conname, contype, convalidated, pg_get_constraintdef(oid)
            FROM pg_constraint
            WHERE conrelid=to_regclass(:qualified_table)
        """), {"qualified_table": "public." + CHECKPOINT_TABLE}).all()
        actual_constraints = {str(row[0]): (str(row[1]), bool(row[2]), str(row[3]).lower()) for row in constraint_rows}
        missing_constraints = sorted(CHECKPOINT_REQUIRED_CONSTRAINTS - set(actual_constraints))
        require(not missing_constraints, "IEC checkpoint constraints are missing: " + ", ".join(missing_constraints) + ". No synthetic tenant was created.")
        require(actual_constraints["iec_institutional_acquisition_checkpoints_pkey"][0] == "p" and actual_constraints["iec_institutional_acquisition_checkpoints_pkey"][1], "IEC checkpoint primary key is not validated.")
        require(all(actual_constraints[name][0] == "c" and actual_constraints[name][1] for name in ("ck_iec_checkpoint_state", "ck_iec_checkpoint_counters_nonnegative", "ck_iec_checkpoint_version_positive")), "IEC checkpoint check constraints are not validated.")

        registry_index = connection.execute(text("""
            SELECT ix.indisunique, ix.indisvalid, ix.indislive
            FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
            JOIN pg_index ix ON ix.indrelid=t.oid JOIN pg_class i ON i.oid=ix.indexrelid
            WHERE n.nspname='public' AND t.relname='v2_evidence_registry'
              AND i.relname=:index_name
        """), {"index_name": REGISTRY_UNIQUE_INDEX}).first()
        require(bool(registry_index and registry_index[0] and registry_index[1] and registry_index[2]), "Canonical Registry workspace/hash unique index is not valid, unique and live; no synthetic tenant was created.")
        checkpoint_count = int(connection.execute(text(f"SELECT COUNT(*) FROM public.{CHECKPOINT_TABLE}")).scalar_one())
    print("DIRECT_SQL_CHECKPOINT_SCHEMA_CONTRACT: PASS")
    print("IEC_CURSOR_ENCRYPTION_CONFIGURATION: PASS")
    print("IEC_CHECKPOINT_TABLE_PREFLIGHT: PASS")
    return checkpoint_count


def main() -> int:
    if sys.argv[1:]:
        print("Unsupported arguments. This risk-core E2E runner takes no command-line arguments.")
        return 2

    now = datetime.now(timezone.utc).replace(microsecond=0)
    suffix = uuid4().hex
    account_id = f"fixture-account-{suffix[:10]}"
    state = RiskFixtureState(suffix=suffix, account_id=account_id, now=now)
    fixture_server = fixture_thread = None
    app = auth_bundle = None
    client: TestClient | None = None
    owner_id: int | None = None
    workspace_id: int | None = None
    profile_id: str | None = None
    source_node_id: str | None = None
    psc_id: str | None = None
    connection_id: str | None = None
    grant_id: str | None = None
    claim_id: int | None = None
    claim_version: int | None = None
    authorization_scope_ref: str | None = None
    canonical_evidence_id: str | None = None
    registry_before: int | None = None
    checkpoint_before: int | None = None
    test_succeeded = False
    failure: BaseException | None = None

    try:
        fixture_server, fixture_thread = _start_fixture(state)
        _fixture_preflight_risk()

        # Verify key shape even before application/database import.
        from app.services.institutional_evidence_connectivity.pagination_checkpoint import FernetCursorProtector
        FernetCursorProtector.from_environment()

        app, auth_bundle, registry_before = _preflight_staging(readiness_only=False)
        SessionLocal, create_access_token, User, Workspace, WorkspaceMembership, EvidenceRegistryModel, engine = auth_bundle
        checkpoint_before = _staging_checkpoint_preflight(engine)

        owner_email = f"iec-risk-e2e-{suffix}@example.invalid"
        owner_name = f"IEC Risk E2E {suffix[:10]}"
        workspace_name = f"IEC Risk E2E Workspace {suffix[:10]}"
        portfolio_id = f"fixture-portfolio-{suffix[:10]}"

        with SessionLocal() as db:
            owner = User(email=owner_email, name=owner_name, role="member", password_hash=None, email_verified=True)
            workspace = Workspace(name=workspace_name)
            db.add_all([owner, workspace])
            db.flush()
            db.add(WorkspaceMembership(workspace_id=workspace.id, user_id=owner.id, role="owner"))
            db.commit()
            owner_id, workspace_id = int(owner.id), int(workspace.id)
        print("SYNTHETIC_RISK_OWNER_AND_WORKSPACE_CREATED: PASS")
        print(f"SYNTHETIC_WORKSPACE_ID: {workspace_id}")

        token = create_access_token(str(owner_id))
        headers = {"Authorization": f"Bearer {token}"}
        client = TestClient(app)
        base = f"/api/workspaces/{workspace_id}/institutional-evidence-connectivity"

        profile = _api(
            client, "post", f"{base}/profiles", headers=headers, expected=201,
            json_body={
                "legal_name": f"Synthetic Risk staging profile {suffix[:8]}",
                "institution_type": "TEST",
                "jurisdiction": "TEST",
                "operating_model": "RISK_CORE_ACQUISITION_E2E",
                "metadata": {"synthetic": True, "fixture_marker": FIXTURE_MARKER, "purpose": "staging_risk_core_acquisition_e2e"},
            }, label="Create synthetic risk profile",
        )
        profile_id = str(profile.get("institutional_profile_id") or "")
        require(profile_id.startswith("institution:"), "Risk profile API returned no canonical profile ID.")
        print("API_SYNTHETIC_RISK_PROFILE_CREATE: PASS")

        connection_payload = _api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources", headers=headers, expected=201,
            json_body={
                "system_key": SYSTEM_ID,
                "system_name": SYSTEM_NAME,
                "vendor_name": "TTL Synthetic Fixture",
                "source_role": "RISK",
                "environment": "TEST",
                "base_url": FIXTURE_BASE_URL,
                "health_path": FIXTURE_PATHS["health"],
                "capabilities_path": FIXTURE_PATHS["capabilities"],
                "acquisition_path": FIXTURE_PATHS["acquisition"],
                "auth_mode": "NONE",
                "credential_reference": None,
                "expected_schema_version": SCHEMA_VERSION,
                "evidence_families": ["RISK_POSITION"],
                "record_types": ["RISK_SNAPSHOT"],
                "fields": ["portfolio_id", "observed_at", "gross_exposure", "net_exposure", "margin_used", "currency"],
                "source_metric_keys": ["var_99_1d"],
            }, label="Register synthetic risk-core connection",
        )
        connection_id = str(connection_payload.get("system_connection_id") or "")
        source_node_id = str(connection_payload.get("source_node_id") or "")
        psc_id = str(connection_payload.get("psc_id") or "")
        require(connection_id.startswith("iec-inst-api:") and source_node_id.startswith("iec-source:") and psc_id.startswith("psc:"), "Risk connection API did not return canonical connection/node/PSC IDs.")
        require(connection_payload.get("acquisition_enabled") is False, "Risk connection unexpectedly advertises acquisition enabled before dispatch.")
        print("API_SYNTHETIC_RISK_CONNECTION_AND_PSC_CREATE: PASS")

        tested = _api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/test",
            headers=headers, expected=200,
            json_body={"reason": f"{FIXTURE_MARKER}: risk-core E2E health check"},
            label="Test risk-core fixture connection",
        )
        require(tested.get("evidence_acquired") is False, "Risk connection test unexpectedly acquired evidence.")
        require(int((tested.get("test") or {}).get("http_status", 0)) == 200, "Risk fixture connection test was not HTTP 200.")
        print("API_RISK_CONNECTION_TEST_WITHOUT_EVIDENCE: PASS")

        discovered = _api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/discover",
            headers=headers, expected=200,
            json_body={"reason": f"{FIXTURE_MARKER}: risk-core E2E capability discovery"},
            label="Discover risk-core capabilities",
        )
        require(discovered.get("evidence_acquired") is False, "Risk capability discovery unexpectedly acquired evidence.")
        require(discovered.get("acquisition_enabled") is False, "Risk capability discovery enabled general acquisition.")
        require(int(discovered.get("psc_capability_profiles_registered", 0)) >= 1, "Risk discovery did not register family-scoped PSC capabilities.")
        require((discovered.get("system") or {}).get("state") == "CAPABILITIES_DISCOVERED", "Risk connection did not persist CAPABILITIES_DISCOVERED.")
        print("API_RISK_FAMILY_SCOPED_CAPABILITY_DISCOVERY: PASS")

        start = now - timedelta(hours=2)
        # The synthetic source declares bounded capability history through self.now.
        # Keep the claim period within that advertised bound; a future end time
        # correctly makes the institutional route ineligible during planning.
        end = now
        start_iso, end_iso = _iso(start), _iso(end)
        expires = _iso(now + timedelta(minutes=30))
        authorization_scope_ref = f"synthetic-risk-grant:{suffix}"
        grant_payload = _api(
            client, "post", f"{base}/profiles/{profile_id}/authorization-grants", headers=headers, expected=201,
            json_body={
                "source_node_ids": [source_node_id],
                "psc_ids": [psc_id],
                "operations": ["ACQUIRE_EVIDENCE"],
                "evidence_families": ["RISK_POSITION"],
                "record_types": ["RISK_SNAPSHOT"],
                "fields": ["portfolio_id", "observed_at", "gross_exposure", "net_exposure", "margin_used", "currency"],
                "source_metric_keys": ["var_99_1d"],
                "authorized_scope": {"account_ids": [account_id]},
                "authorized_time_scope": {"start": start_iso, "end": end_iso, "as_of": None},
                "authorization_scope_ref": authorization_scope_ref,
                "expires_at": expires,
                "license_state": "UNKNOWN",
                "consent_reference": f"{FIXTURE_MARKER}: read-only risk-core grant {suffix[:8]}",
                "metadata": {"synthetic": True, "fixture_marker": FIXTURE_MARKER, "purpose": "two-page RISK_SNAPSHOT plus var_99_1d acquisition"},
            }, label="Create risk-core least-privilege grant",
        )
        grant_id = str(grant_payload.get("grant_id") or "")
        require(bool(grant_id), "Risk authorization grant API returned no grant ID.")
        require(str(grant_payload.get("state", "ACTIVE")).upper() == "ACTIVE", "Risk authorization grant is not ACTIVE.")
        require(grant_payload.get("read_only") is True, "Risk authorization grant did not confirm read-only status.")
        print("API_RISK_SCOPED_READ_ONLY_GRANT: PASS")

        engine.dispose()
        cleanup_identities = {
            "institutional_profile_id": profile_id,
            "source_node_id": source_node_id,
            "psc_id": psc_id,
            "system_connection_id": connection_id,
            "grant_id": grant_id,
            "authorization_scope_ref": authorization_scope_ref,
        }
        cleanup_targets = _cleanup_synthetic_tenant(
            engine, workspace_id=workspace_id, owner_user_id=owner_id,
            identities=cleanup_identities, dry_run=True,
        )
        require(cleanup_targets >= 1, "Risk E2E cleanup preflight found no workspace-owned setup rows.")
        print("RISK_SYNTHETIC_CLEANUP_PLAN: PASS")

        claim_payload = _api(
            client, "post", f"/api/workspaces/{workspace_id}/claims/ucs", headers=headers, expected=201,
            json_body={
                "claim_type": "RISK",
                "name": f"Synthetic staging risk snapshot plus VaR {suffix[:8]}",
                "institutional_question": "Can the synthetic risk-core source return bounded raw risk snapshots and its source-computed one-day 99% VaR?",
                "purpose": "Validate the authenticated staging IEC raw-plus-source-metric acquisition contract.",
                "business_context": f"Synthetic staging acceptance only; {FIXTURE_MARKER}.",
                "decision_supported": "None; this acquisition-only E2E performs no risk verification or claim-sufficiency decision.",
                "evidence_classes": "RISK_SNAPSHOT and source-computed var_99_1d",
                "source_classes": "Synthetic institutional risk JSON API fixture",
                "temporal_scope": {
                    "mode": "PERIOD", "period_start": start_iso, "period_end": end_iso,
                    "as_of_date": None, "lookback_value": None, "lookback_unit": None,
                    "freshness_requirement": "30 days", "temporal_notes": FIXTURE_MARKER,
                },
                "account_ids": [account_id],
                "boundaries": [
                    {"boundary_type": "ACCOUNT", "values": [account_id], "mode": "INCLUDE", "source": FIXTURE_MARKER, "required": True, "notes": "Exact synthetic account boundary."},
                    {"boundary_type": "SOURCE_ENVIRONMENT", "values": ["TEST"], "mode": "INCLUDE", "source": FIXTURE_MARKER, "required": True, "notes": "Explicit TEST-only environment boundary."},
                ],
                "verification_method": "Not run by this acquisition-only E2E test.",
                "sufficiency_rules": "No claim-sufficiency decision is performed by this staging test.",
                "methodology_notes": f"{FIXTURE_MARKER}; synthetic risk-core route acceptance only.",
            }, label="Create canonical UCS RISK DRAFT claim",
        )
        navigation = claim_payload.get("navigation") or {}
        claim_id = int(navigation.get("claim_id") or (claim_payload.get("claim") or {}).get("claim_id") or 0)
        claim_version = int(navigation.get("version_number") or (claim_payload.get("claim") or {}).get("version_number") or 0)
        require(claim_id > 0 and claim_version > 0, "Canonical UCS RISK claim response lacks claim/version identifiers.")
        require(str((claim_payload.get("metadata") or {}).get("lifecycle", "")).upper() == "DRAFT", "Created RISK claim is not explicitly DRAFT.")
        print("API_CANONICAL_UCS_RISK_DRAFT_CREATE: PASS")

        final_test = _api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/test",
            headers=headers, expected=200,
            json_body={"reason": f"{FIXTURE_MARKER}: final risk-source freshness proof"},
            label="Refresh risk-core connection proof before acquisition",
        )
        require(final_test.get("evidence_acquired") is False, "Final risk connection test unexpectedly acquired evidence.")
        require(int((final_test.get("test") or {}).get("http_status", 0)) == 200, "Final risk connection test was not HTTP 200.")
        with engine.connect() as connection:
            persisted = connection.execute(text(
                "SELECT state,last_discovery_at,last_test_at,last_http_status,last_error_code "
                "FROM public.iec_institutional_system_connections "
                "WHERE workspace_id=:wid AND institutional_profile_id=:pid AND system_connection_id=:cid"
            ), {"wid": workspace_id, "pid": profile_id, "cid": connection_id}).mappings().first()
        require(persisted is not None, "Persisted risk connection row is missing; acquisition not sent.")
        require(str(persisted.get("state") or "").upper() == "CAPABILITIES_DISCOVERED" and persisted.get("last_discovery_at") is not None, "Persisted risk discovery proof is missing; acquisition not sent.")
        require(persisted.get("last_test_at") is not None and int(persisted.get("last_http_status") or 0) == 200 and persisted.get("last_error_code") is None, "Persisted risk connection-test proof is missing; acquisition not sent.")
        print("PERSISTED_RISK_READINESS: PASS")

        global_registry_before = _count_registry(engine)
        require(global_registry_before == registry_before == 0, "Registry baseline changed before risk acquisition; stop before POST.")
        acquisition_path = (
            f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}"
            f"/claims/{claim_id}/versions/{claim_version}/acquisitions"
        )
        body = {"idempotency_key": f"iec-risk-stage-e2e-{suffix}"}
        first = _api(client, "post", acquisition_path, headers=headers, expected=200, json_body=body, label="First authenticated risk-core acquisition")
        if first.get("status") != "COMPLETED":
            # The route intentionally exposes stable reason codes and per-requirement
            # outcomes. Emit only an allowlisted summary before the assertion so a
            # PARTIAL result is diagnosable without printing request/response bodies,
            # database URLs, credential material, raw evidence, or metric values.
            _print_risk_acquisition_diagnostics(first)
        require(first.get("status") == "COMPLETED", f"Risk acquisition status is not COMPLETED (status={first.get('status')}).")
        require(first.get("transport_outcome") == "SUCCEEDED", "Risk acquisition transport did not succeed.")
        require(first.get("registration_outcome") == "REGISTERED", "Risk raw-plus-metric registration was not REGISTERED.")
        raw_refs = tuple(first.get("registered_evidence_refs") or ())
        metric_refs = tuple(first.get("registered_source_metric_refs") or ())
        require(len(raw_refs) == 2 and all(raw_refs), "Two-page risk acquisition must return two canonical raw-evidence references.")
        require(len(metric_refs) == 2 and all(metric_refs), "Two-page risk acquisition must return two canonical source-metric references.")
        require(first.get("fixture_marker") == FIXTURE_MARKER, "Risk acquisition response is not marked synthetic.")
        require(first.get("selected_requirement_count") == 1 and first.get("selected_mapping_ids") == ["staging-risk-snapshot-var-fixture-v1"], "Risk acquisition did not select the exact staging-only RISK mapping.")
        require(first.get("claim_sufficiency_evaluated") is False and first.get("tvs_verdict") is None and first.get("claim_lifecycle_mutated") is False, "IEC reported a verification/lifecycle action that is out of scope.")
        require("institutional_source_records" not in first and "raw_payload" not in first, "Internal raw record payload leaked into the public acquisition response.")
        require(len(state.requests) == 2 and [item.get("cursor") for item in state.requests] == [None, state.cursor_page_2], "Source was not called exactly twice with correct page cursor progression.")
        require(len(state.request_idempotency_keys) == 2 and all(state.request_idempotency_keys) and len(set(state.request_idempotency_keys)) == 2, "Page-level idempotency keys were not distinct and non-empty.")
        print("AUTHENTICATED_RISK_CORE_ACQUISITION: PASS")
        print("RISK_RAW_EVIDENCE_REGISTERED: 2")
        print("RISK_SOURCE_METRICS_REGISTERED: 2")
        print("RISK_CURSOR_RESUME_PAGE_2: PASS")
        print("TVS_OR_LIFECYCLE_MUTATION: NONE")

        with engine.connect() as connection:
            workspace_registry_count = int(connection.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry WHERE workspace_id=:wid"), {"wid": workspace_id}).scalar_one())
            checkpoints = connection.execute(text(
                f"SELECT state,pages_committed,records_committed,metrics_committed,source_snapshot_id,cursor_ciphertext "
                f"FROM public.{CHECKPOINT_TABLE} WHERE workspace_id=:wid"
            ), {"wid": workspace_id}).mappings().all()
        require(workspace_registry_count == 4, f"Expected four canonical rows (two raw + two metrics), got {workspace_registry_count}.")
        require(_count_registry(engine) == registry_before + 4, "Global canonical Registry count did not increase by exactly four records.")
        require(len(checkpoints) == 1, f"Expected one durable risk checkpoint, got {len(checkpoints)}.")
        checkpoint = checkpoints[0]
        require(str(checkpoint.get("state") or "").upper() == "COMPLETED", "Risk checkpoint is not COMPLETED.")
        require(int(checkpoint.get("pages_committed") or 0) == 2 and int(checkpoint.get("records_committed") or 0) == 2 and int(checkpoint.get("metrics_committed") or 0) == 2, "Durable checkpoint counters do not reflect two committed raw+metric pages.")
        if checkpoint.get("cursor_ciphertext") is not None:
            require(str(checkpoint.get("cursor_ciphertext")) != state.cursor_page_2, "Checkpoint cursor was stored in plaintext.")
        print("DURABLE_RISK_CHECKPOINT_TWO_PAGES: PASS")
        print("CANONICAL_SQL_REGISTRY_RAW_PLUS_METRIC_COUNT: 4")

        # Rehydrate persisted raw evidence and typed metrics through the canonical
        # Registry detail API; do not rely on the original source response objects.
        from app.services.institutional_evidence_connectivity.integrations.uea_metric_registry import UEASourceMetricRegistry
        reader = UEASourceMetricRegistry()
        raw_records = reader.read_institutional_raw_evidence_by_canonical_refs(
            workspace_id=workspace_id, canonical_refs=raw_refs,
        )
        metrics = reader.read_source_metrics_by_canonical_refs(
            workspace_id=workspace_id, canonical_refs=metric_refs,
        )
        require(len(raw_records) == 2 and len(metrics) == 2, "Canonical readback did not return both raw records and both metrics.")
        expected_raw_ids = [f"risk-row-{suffix[:10]}-1", f"risk-row-{suffix[:10]}-2"]
        require([record.source_record_id for record in raw_records] == expected_raw_ids, "Canonical raw readback changed or reordered native risk record IDs.")
        require(all(record.record_type == "RISK_SNAPSHOT" and record.source_system_id == SYSTEM_ID and record.schema_version == SCHEMA_VERSION for record in raw_records), "Canonical raw readback lost institutional source lineage.")
        require([record.raw_payload.get("gross_exposure") for record in raw_records] == [126000.0, 127000.0], "Canonical raw payload readback lost source gross exposure values.")
        require([metric.metric_key for metric in metrics] == ["var_99_1d", "var_99_1d"], "Canonical metric readback changed source metric keys.")
        require([metric.value for metric in metrics] == [4300.0, 4400.0], "Canonical metric readback changed source-computed VaR values.")
        require(all(metric.producer == SYSTEM_ID and metric.source_system_id == SYSTEM_ID for metric in metrics), "Canonical metric readback lost source producer identity.")
        require([tuple(metric.input_evidence_refs) for metric in metrics] == [(raw_refs[0],), (raw_refs[1],)], "Canonical metric input lineage does not resolve to same-page raw canonical references.")
        require([metric.source_input_refs[0].source_record_id for metric in metrics] == expected_raw_ids, "Canonical metric typed input lineage lost native source record identity.")
        print("CANONICAL_RAW_PAYLOAD_READBACK: PASS")
        print("CANONICAL_SOURCE_METRIC_READBACK: PASS")
        print("TYPED_INPUT_LINEAGE_TO_SAME_PAGE_RAW_EVIDENCE: PASS")

        # Repeat the identical API request. A completed checkpoint must replay
        # canonical refs/readbacks without calling the institutional source again.
        second = _api(client, "post", acquisition_path, headers=headers, expected=200, json_body=body, label="Completed risk acquisition replay")
        require(second.get("status") == "COMPLETED" and second.get("transport_outcome") == "SUCCEEDED" and second.get("registration_outcome") == "REGISTERED", "Completed risk replay did not return a successful status.")
        require(tuple(second.get("registered_evidence_refs") or ()) == raw_refs and tuple(second.get("registered_source_metric_refs") or ()) == metric_refs, "Completed risk replay changed canonical references.")
        require(second.get("request_id") == first.get("request_id") and second.get("correlation_id") == first.get("correlation_id"), "Completed replay changed stable request/correlation identity.")
        require([item.get("route_id") for item in second.get("routes", [])] == [item.get("route_id") for item in first.get("routes", [])], "Completed replay changed route IDs.")
        require(len(state.requests) == 2, "Completed replay contacted risk-core again instead of canonical Registry replay.")
        require(_count_registry(engine) == registry_before + 4, "Completed replay created duplicate canonical evidence or metric rows.")
        with engine.connect() as connection:
            workspace_registry_after_replay = int(connection.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry WHERE workspace_id=:wid"), {"wid": workspace_id}).scalar_one())
        require(workspace_registry_after_replay == 4, "Completed replay changed workspace Registry row count.")
        print("COMPLETED_RISK_REQUEST_IDEMPOTENT_REPLAY: PASS")
        print("RISK_FIXTURE_REQUESTS_AFTER_REPLAY: 2")
        test_succeeded = True

    except BaseException as exc:
        failure = exc
        tb = exc.__traceback__
        frames = []
        while tb is not None:
            code = tb.tb_frame.f_code
            frames.append((os.path.basename(code.co_filename), tb.tb_lineno, code.co_name))
            tb = tb.tb_next
        for filename, line_no, function_name in frames[-12:]:
            print(f"TRACEBACK_FRAME: {filename}:{line_no} in {function_name}")
        if isinstance(exc, E2EFailure):
            print("IEC_STAGING_RISK_CORE_E2E: BLOCKED")
            print("REASON:", _safe_text(exc))
        else:
            print("IEC_STAGING_RISK_CORE_E2E: FAILED")
            print("EXCEPTION_TYPE:", type(exc).__name__)
            print("REASON:", _safe_text(exc))

    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        if auth_bundle is not None:
            SessionLocal, _create_access_token, _User, _Workspace, _Membership, _EvidenceRegistryModel, engine = auth_bundle
            if workspace_id is not None or owner_id is not None:
                try:
                    print("SYNTHETIC_RISK_TENANT_CLEANUP: START")
                    identities = {
                        "institutional_profile_id": profile_id,
                        "source_node_id": source_node_id,
                        "psc_id": psc_id,
                        "system_connection_id": connection_id,
                        "grant_id": grant_id,
                        "authorization_scope_ref": authorization_scope_ref,
                        "claim_id": claim_id,
                        "canonical_evidence_id": canonical_evidence_id,
                    }
                    _cleanup_synthetic_tenant(
                        engine, workspace_id=workspace_id, owner_user_id=owner_id,
                        identities=identities,
                    )
                    remaining = _cleanup_synthetic_tenant(
                        engine, workspace_id=workspace_id, owner_user_id=owner_id,
                        identities=identities, dry_run=True,
                    )
                    require(remaining == 0, f"Risk synthetic cleanup left {remaining} targeted tables; inspect before retry.")
                    with engine.connect() as connection:
                        registry_after = int(connection.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry")).scalar_one())
                        workspace_registry_after = int(connection.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry WHERE workspace_id=:wid"), {"wid": workspace_id}).scalar_one()) if workspace_id is not None else 0
                        workspace_left = int(connection.execute(text("SELECT COUNT(*) FROM public.workspaces WHERE id=:wid"), {"wid": workspace_id}).scalar_one()) if workspace_id is not None else 0
                        owner_left = int(connection.execute(text("SELECT COUNT(*) FROM public.users WHERE id=:uid"), {"uid": owner_id}).scalar_one()) if owner_id is not None else 0
                        checkpoint_after = int(connection.execute(text(f"SELECT COUNT(*) FROM public.{CHECKPOINT_TABLE}")).scalar_one())
                    require(registry_before is not None and registry_after == registry_before, f"Risk cleanup did not restore Registry baseline (before={registry_before}, after={registry_after}).")
                    require(workspace_registry_after == 0 and workspace_left == 0 and owner_left == 0, "Risk cleanup left synthetic Registry/workspace/user rows.")
                    require(checkpoint_before is not None and checkpoint_after == checkpoint_before, f"Risk cleanup did not restore checkpoint baseline (before={checkpoint_before}, after={checkpoint_after}).")
                    print("SYNTHETIC_RISK_TENANT_CLEANUP: PASS")
                    print("RISK_REGISTRY_BASELINE_RESTORED: True")
                    print("RISK_CHECKPOINT_BASELINE_RESTORED: True")
                except BaseException as cleanup_exc:
                    print("SYNTHETIC_RISK_TENANT_CLEANUP: FAILED")
                    print("CLEANUP_EXCEPTION_TYPE:", type(cleanup_exc).__name__)
                    print("CLEANUP_REASON:", _safe_text(cleanup_exc))
                    print(f"RECOVERY_WORKSPACE_ID: {workspace_id}")
                    print(f"RECOVERY_OWNER_USER_ID: {owner_id}")
                    print("DO_NOT_RERUN_UNTIL_REVIEWED: True")
                    test_succeeded = False
        if fixture_server is not None:
            try:
                fixture_server.shutdown()
                fixture_server.server_close()
                if fixture_thread is not None:
                    fixture_thread.join(timeout=3)
            except Exception:
                test_succeeded = False

    if failure is not None or not test_succeeded:
        return 2
    print("IEC_STAGING_RISK_CORE_E2E: PASS")
    print("SCOPE: Real FastAPI route + JWT/RBAC + synthetic risk-core loopback + UEA + SQL Registry + durable checkpoint; no frontend, TVS, claim sufficiency, materialization, or lifecycle transition.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
