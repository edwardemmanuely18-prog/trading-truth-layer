"""Guarded general-acquisition API E2E against a dedicated synthetic source API.

The sample mapping is created in this process and patched into only this test's
route module. GENERAL_SOURCE_MAPPING_BINDINGS remains empty; no production
mapping is created. Database writes are limited to the reviewed dedicated
iec-staging PostgreSQL target and are removed by identity-scoped cleanup.
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

import iec_staging_risk_core_claim_acquisition_e2e as risk_helpers
import iec_staging_claim_acquisition_e2e as base_helpers
from iec_general_acquisition_sample_source_api import (
    ACQUISITION_PATH,
    BASE_URL,
    CAPABILITIES_PATH,
    FIXTURE_INFO_PATH,
    FIXTURE_MARKER,
    HEALTH_PATH,
    SCHEMA_VERSION,
    SYSTEM_KEY,
    SYSTEM_NAME,
    SampleInstitutionalSourceState,
    iso,
    start_sample_api,
    stop_sample_api,
)

EXPECTED_HOST = base_helpers.EXPECTED_HOST
EXPECTED_DATABASE = base_helpers.EXPECTED_DATABASE
CHECKPOINT_TABLE = risk_helpers.CHECKPOINT_TABLE
TEST_MAPPING_ID = "wave16-test-only-risk-snapshot-var-v1"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise base_helpers.E2EFailure(message)


def _sample_api_preflight(state: SampleInstitutionalSourceState) -> None:
    def get_json(path: str) -> dict:
        request = Request(BASE_URL + path, headers={"Accept": "application/json"})
        try:
            with urlopen(request, timeout=3.0) as response:
                body = response.read(256 * 1024)
                status = int(response.status)
        except (URLError, TimeoutError, OSError) as exc:
            raise base_helpers.E2EFailure(f"Sample source API GET {path} failed ({type(exc).__name__}).") from None
        require(status == 200, f"Sample source API GET {path} returned HTTP {status}.")
        payload = json.loads(body.decode("utf-8"))
        require(isinstance(payload, dict), f"Sample source API GET {path} did not return an object.")
        return payload

    info = get_json(FIXTURE_INFO_PATH)
    health = get_json(HEALTH_PATH)
    capabilities = get_json(CAPABILITIES_PATH)
    require(info.get("fixture_marker") == FIXTURE_MARKER, "Sample API fixture marker mismatch.")
    require(info.get("system_key") == SYSTEM_KEY and info.get("schema_version") == SCHEMA_VERSION, "Sample API identity/schema mismatch.")
    require(info.get("network_scope") == "LOOPBACK_ONLY" and info.get("persistence") == "NONE", "Sample API is not identified as loopback-only and non-persistent.")
    require(health.get("status") == "ok" and health.get("fixture_marker") == FIXTURE_MARKER, "Sample API health contract failed.")
    require(capabilities.get("contract") == "TTL_INSTITUTIONAL_SOURCE_API" and capabilities.get("version") == "1.1", "Sample API capabilities contract/version mismatch.")
    require(capabilities.get("system_id") == SYSTEM_KEY and capabilities.get("schema_version") == SCHEMA_VERSION, "Sample API capability identity mismatch.")
    require(capabilities.get("evidence_families") == ["RISK_POSITION"], "Sample API must declare only RISK_POSITION.")
    families = capabilities.get("family_capabilities")
    require(isinstance(families, list) and len(families) == 1, "Sample API must declare exactly one family-scoped capability.")
    family = families[0]
    require(family.get("record_types") == ["RISK_SNAPSHOT"], "Sample API record type declaration mismatch.")
    require(set(family.get("fields") or []) >= {"portfolio_id", "observed_at", "gross_exposure"}, "Sample API is missing required raw fields.")
    metrics = family.get("source_metrics") or []
    require(len(metrics) == 1 and metrics[0].get("metric_key") == "var_99_1d" and metrics[0].get("unit") == "USD", "Sample API source metric declaration mismatch.")
    print("WAVE_16_SAMPLE_SOURCE_API_CONTRACT: PASS")
    print("WAVE_16_SAMPLE_SOURCE_API_PERSISTENCE: NONE")


def _build_process_only_test_binding():
    """Clone the canonical staging risk mapping with an unmistakable test-only identity."""
    from app.api.routes.iec_claim_acquisition import (
        _STAGING_RISK_MAPPING_ID,
        _build_staging_risk_mapping_registry,
    )
    from app.services.institutional_evidence_connectivity.services.ucs_requirement_mapping import UCSRequirementMappingRegistry

    staged = _build_staging_risk_mapping_registry()
    source = staged._mappings_by_id[_STAGING_RISK_MAPPING_ID]
    metadata = {
        **dict(source.metadata or {}),
        "deployment_tier": "TEST_ONLY",
        "fixture_marker": FIXTURE_MARKER,
        "not_for_production": True,
        "test_purpose": "wave16_general_acquisition_api_e2e_only",
    }
    cloned = replace(
        source,
        mapping_id=TEST_MAPPING_ID,
        approval_reference="IEC_WAVE16_SAMPLE_TEST_ONLY_NOT_PRODUCTION_APPROVAL",
        metadata=metadata,
    )
    registry = UCSRequirementMappingRegistry(
        registry_version=staged.registry_version,
        mappings=(cloned,),
    )
    binding = SimpleNamespace(
        system_key=SYSTEM_KEY,
        schema_version=SCHEMA_VERSION,
        source_role="RISK",
        selected_mapping_ids=(TEST_MAPPING_ID,),
        mapping_registry=registry,
        test_only=True,
    )
    require(TEST_MAPPING_ID not in getattr(staged, "_mappings_by_id", {}), "Wave 16 test mapping ID unexpectedly exists in the original mapping registry.")
    require(metadata["fixture_marker"] == FIXTURE_MARKER and metadata["deployment_tier"] == "TEST_ONLY", "Wave 16 mapping is not explicitly test-only.")
    return binding


def _print_safe_diagnostic(response: dict) -> None:
    """Print bounded status/count/code details only; suppress values and free text."""
    def code(value):
        value = str(value or "").strip().upper()
        allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
        return value if value and len(value) <= 96 and set(value) <= allowed else "REDACTED_OR_UNAVAILABLE"

    routes = []
    for route in (response.get("routes") or [])[:10]:
        if not isinstance(route, dict):
            continue
        routes.append({
            "transport_outcome": code(route.get("transport_outcome")),
            "registration_outcome": code(route.get("registration_outcome")),
            "raw_ref_count": len(route.get("registered_evidence_refs") or []),
            "metric_ref_count": len(route.get("registered_source_metric_refs") or []),
        })
    errors = []
    for error in (response.get("errors") or [])[:20]:
        if isinstance(error, dict):
            errors.append({"stage": code(error.get("stage")), "reason": code(error.get("reason"))})
    print("WAVE_16_GENERAL_ACQUISITION_DIAGNOSTIC_BEGIN")
    print(json.dumps({
        "status": code(response.get("status")),
        "transport_outcome": code(response.get("transport_outcome")),
        "registration_outcome": code(response.get("registration_outcome")),
        "raw_ref_count": len(response.get("registered_evidence_refs") or []),
        "metric_ref_count": len(response.get("registered_source_metric_refs") or []),
        "routes": routes,
        "errors": errors,
    }, sort_keys=True, separators=(",", ":")))
    print("WAVE_16_GENERAL_ACQUISITION_DIAGNOSTIC_END")


def main() -> int:
    required_env = (
        "ENVIRONMENT", "TTL_IEC_GENERAL_ACQUISITION_ENABLED",
        "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV",
        "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING",
        "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE",
    )
    if str(os.environ.get("ENVIRONMENT", "")).lower() != "test" or any(
        str(os.environ.get(name, "")).lower() != "true" for name in required_env[1:]
    ):
        print("WAVE_16_E2E_GATE: BLOCKED (required explicit test-only process gates are not set)")
        return 2
    if sys.argv[1:]:
        print("Unsupported arguments. The Wave 16 E2E runner takes no command-line arguments.")
        return 2

    now = datetime.now(timezone.utc).replace(microsecond=0)
    suffix = uuid4().hex
    account_id = f"wave16-account-{suffix[:10]}"
    fixture_state = SampleInstitutionalSourceState(run_id=suffix, account_id=account_id, now=now)
    source_server = source_thread = None
    app = auth_bundle = None
    client: TestClient | None = None
    owner_id: int | None = None
    workspace_id: int | None = None
    profile_id = source_node_id = psc_id = connection_id = grant_id = None
    authorization_scope_ref = None
    claim_id: int | None = None
    claim_version: int | None = None
    registry_before: int | None = None
    checkpoint_before: int | None = None
    original_binding_lookup = None
    general_route_module = None
    successful = False
    failure: BaseException | None = None
    try:
        source_server, source_thread = start_sample_api(fixture_state)
        _sample_api_preflight(fixture_state)

        # Require the stable cursor encryption key before DB setup.
        from app.services.institutional_evidence_connectivity.pagination_checkpoint import FernetCursorProtector
        FernetCursorProtector.from_environment()
        app, auth_bundle, registry_before = base_helpers._preflight_staging(readiness_only=False)
        SessionLocal, create_access_token, User, Workspace, WorkspaceMembership, EvidenceRegistryModel, engine = auth_bundle
        checkpoint_before = risk_helpers._staging_checkpoint_preflight(engine)
        require(registry_before == 0, "Canonical Registry baseline is not empty; stop before synthetic acquisition.")
        print("WAVE_16_STAGING_SCHEMA_AND_KEY_PREFLIGHT: PASS")

        owner_email = f"iec-wave16-{suffix}@example.invalid"
        owner_name = f"IEC Wave16 {suffix[:10]}"
        workspace_name = f"IEC Wave16 General API {suffix[:10]}"
        with SessionLocal() as db:
            owner = User(email=owner_email, name=owner_name, role="member", password_hash=None, email_verified=True)
            workspace = Workspace(name=workspace_name)
            db.add_all([owner, workspace])
            db.flush()
            db.add(WorkspaceMembership(workspace_id=workspace.id, user_id=owner.id, role="owner"))
            db.commit()
            owner_id, workspace_id = int(owner.id), int(workspace.id)
        print("WAVE_16_SYNTHETIC_TENANT_CREATED: PASS")

        token = create_access_token(str(owner_id))
        headers = {"Authorization": f"Bearer {token}"}
        client = TestClient(app)
        base = f"/api/workspaces/{workspace_id}/institutional-evidence-connectivity"

        profile_doc = base_helpers._api(
            client, "post", f"{base}/profiles", headers=headers, expected=201,
            json_body={
                "legal_name": f"Wave 16 sample risk institution {suffix[:8]}",
                "institution_type": "TEST",
                "jurisdiction": "TEST",
                "operating_model": "WAVE16_GENERAL_ACQUISITION_E2E",
                "metadata": {"fixture_marker": FIXTURE_MARKER, "purpose": "test_only_general_acquisition_api"},
            }, label="Create Wave 16 sample institutional profile",
        )
        profile_id = str(profile_doc.get("institutional_profile_id") or "")
        require(profile_id.startswith("institution:"), "Wave 16 source profile returned no canonical ID.")
        print("WAVE_16_PROFILE_CREATE: PASS")

        connection_doc = base_helpers._api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources", headers=headers, expected=201,
            json_body={
                "system_key": SYSTEM_KEY,
                "system_name": SYSTEM_NAME,
                "vendor_name": "TTL Wave 16 In-Memory Sample API",
                "source_role": "RISK",
                "environment": "TEST",
                "base_url": BASE_URL,
                "health_path": HEALTH_PATH,
                "capabilities_path": CAPABILITIES_PATH,
                "acquisition_path": ACQUISITION_PATH,
                "auth_mode": "NONE",
                "credential_reference": None,
                "expected_schema_version": SCHEMA_VERSION,
                "evidence_families": ["RISK_POSITION"],
                "record_types": ["RISK_SNAPSHOT"],
                "fields": ["portfolio_id", "observed_at", "gross_exposure", "net_exposure", "margin_used", "currency"],
                "source_metric_keys": ["var_99_1d"],
            }, label="Register Wave 16 sample source connection",
        )
        connection_id = str(connection_doc.get("system_connection_id") or "")
        source_node_id = str(connection_doc.get("source_node_id") or "")
        psc_id = str(connection_doc.get("psc_id") or "")
        require(connection_id.startswith("iec-inst-api:") and source_node_id.startswith("iec-source:") and psc_id.startswith("psc:"), "Wave 16 sample connection lacks canonical source/node/PSC IDs.")
        require(connection_doc.get("acquisition_enabled") is False, "General acquisition unexpectedly enabled before authorization/discovery.")
        print("WAVE_16_CONNECTION_AND_PSC_CREATE: PASS")

        tested = base_helpers._api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/test",
            headers=headers, expected=200,
            json_body={"reason": f"{FIXTURE_MARKER}: sample source health test"},
            label="Test Wave 16 sample connection",
        )
        require(tested.get("evidence_acquired") is False and int((tested.get("test") or {}).get("http_status", 0)) == 200, "Wave 16 sample connection test unexpectedly failed or acquired evidence.")
        print("WAVE_16_HEALTH_CHECK_NO_ACQUISITION: PASS")

        discovered = base_helpers._api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/discover",
            headers=headers, expected=200,
            json_body={"reason": f"{FIXTURE_MARKER}: sample capabilities discovery"},
            label="Discover Wave 16 sample source capabilities",
        )
        require(discovered.get("evidence_acquired") is False, "Capability discovery unexpectedly acquired evidence.")
        require(discovered.get("acquisition_enabled") is False, "Discovery unexpectedly enabled general acquisition.")
        require(int(discovered.get("psc_capability_profiles_registered", 0)) >= 1, "No family-scoped PSC capability was registered.")
        require((discovered.get("system") or {}).get("state") == "CAPABILITIES_DISCOVERED", "Connection state is not CAPABILITIES_DISCOVERED after discovery.")
        print("WAVE_16_CAPABILITY_DISCOVERY: PASS")

        start = now - timedelta(hours=2)
        end = now
        start_iso, end_iso = iso(start), iso(end)
        authorization_scope_ref = f"wave16-sample-grant:{suffix}"
        grant_doc = base_helpers._api(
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
                "expires_at": iso(now + timedelta(minutes=30)),
                "license_state": "UNKNOWN",
                "consent_reference": f"{FIXTURE_MARKER}: explicit read-only scope {suffix[:8]}",
                "metadata": {"fixture_marker": FIXTURE_MARKER, "test_only": True, "purpose": "sample_api_general_acquisition_e2e"},
            }, label="Create Wave 16 least-privilege read-only grant",
        )
        grant_id = str(grant_doc.get("grant_id") or "")
        require(grant_id and str(grant_doc.get("state", "ACTIVE")).upper() == "ACTIVE" and grant_doc.get("read_only") is True, "Wave 16 grant is not active and read-only.")
        print("WAVE_16_SCOPED_READ_ONLY_GRANT: PASS")

        claim_doc = base_helpers._api(
            client, "post", f"/api/workspaces/{workspace_id}/claims/ucs", headers=headers, expected=201,
            json_body={
                "claim_type": "RISK",
                "name": f"Wave 16 sample raw risk + VaR {suffix[:8]}",
                "institutional_question": "Can this sample institutional API return bounded raw RISK_SNAPSHOT records and its source-computed var_99_1d metric?",
                "purpose": "Controlled end-to-end validation of the general IEC acquisition API.",
                "business_context": f"Sample source API only; {FIXTURE_MARKER}.",
                "decision_supported": "None; no verification or sufficiency decision is performed.",
                "evidence_classes": "RISK_SNAPSHOT and source-computed var_99_1d",
                "source_classes": "In-memory synthetic institutional risk API",
                "temporal_scope": {
                    "mode": "PERIOD", "period_start": start_iso, "period_end": end_iso,
                    "as_of_date": None, "lookback_value": None, "lookback_unit": None,
                    "freshness_requirement": "30 days", "temporal_notes": FIXTURE_MARKER,
                },
                "account_ids": [account_id],
                "boundaries": [
                    {"boundary_type": "ACCOUNT", "values": [account_id], "mode": "INCLUDE", "source": FIXTURE_MARKER, "required": True, "notes": "Exact test account scope."},
                    {"boundary_type": "SOURCE_ENVIRONMENT", "values": ["TEST"], "mode": "INCLUDE", "source": FIXTURE_MARKER, "required": True, "notes": "Test-only source environment."},
                ],
                "verification_method": "Not run in acquisition-only E2E.",
                "sufficiency_rules": "No sufficiency evaluation is performed by IEC acquisition.",
                "methodology_notes": f"{FIXTURE_MARKER}; Wave 16 general API test only.",
            }, label="Create canonical UCS RISK draft for general API",
        )
        nav = claim_doc.get("navigation") or {}
        claim_id = int(nav.get("claim_id") or (claim_doc.get("claim") or {}).get("claim_id") or 0)
        claim_version = int(nav.get("version_number") or (claim_doc.get("claim") or {}).get("version_number") or 0)
        require(claim_id > 0 and claim_version > 0, "Canonical UCS RISK draft omitted its claim/version identity.")
        require(str((claim_doc.get("metadata") or {}).get("lifecycle", "")).upper() == "DRAFT", "Canonical claim is not a DRAFT.")
        print("WAVE_16_CANONICAL_UCS_DRAFT: PASS")

        refreshed = base_helpers._api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/test",
            headers=headers, expected=200,
            json_body={"reason": f"{FIXTURE_MARKER}: refresh proof immediately before general acquisition"},
            label="Refresh sample source proof",
        )
        require(refreshed.get("evidence_acquired") is False and int((refreshed.get("test") or {}).get("http_status", 0)) == 200, "Fresh source connection proof failed.")
        with engine.connect() as dbconn:
            persisted = dbconn.execute(text(
                "SELECT state,last_discovery_at,last_test_at,last_http_status,last_error_code "
                "FROM public.iec_institutional_system_connections "
                "WHERE workspace_id=:wid AND institutional_profile_id=:pid AND system_connection_id=:cid"
            ), {"wid": workspace_id, "pid": profile_id, "cid": connection_id}).mappings().first()
        require(persisted is not None and str(persisted.get("state") or "").upper() == "CAPABILITIES_DISCOVERED", "Persisted connection discovery proof is missing.")
        require(persisted.get("last_test_at") is not None and int(persisted.get("last_http_status") or 0) == 200 and persisted.get("last_error_code") is None, "Persisted fresh connection-test proof is missing.")
        print("WAVE_16_PERSISTED_SOURCE_READINESS: PASS")

        # Construct a TEST_ONLY binding in this process only. The production policy
        # function and GENERAL_SOURCE_MAPPING_BINDINGS tuple are not modified.
        from app.api.routes import iec_general_acquisition as general_route
        general_route_module = general_route
        from app.services.institutional_evidence_connectivity.general_acquisition_policy import GENERAL_SOURCE_MAPPING_BINDINGS
        require(GENERAL_SOURCE_MAPPING_BINDINGS == (), "Production mapping binding tuple must remain empty for this E2E.")
        binding = _build_process_only_test_binding()
        original_binding_lookup = general_route.approved_general_mapping_binding_for
        def test_process_binding(connection):
            if (
                str(getattr(connection, "system_key", "") or "").strip().casefold() == SYSTEM_KEY
                and str(getattr(connection, "expected_schema_version", "") or "").strip() == SCHEMA_VERSION
                and str(getattr(connection, "source_role", "") or "").strip().upper() == "RISK"
            ):
                return binding
            return original_binding_lookup(connection)
        general_route.approved_general_mapping_binding_for = test_process_binding
        print("WAVE_16_TEST_MAPPING_IN_PROCESS_ONLY: PASS")

        # General acquisition endpoint is intentionally distinct from staging /acquisitions.
        global_before = base_helpers._count_registry(engine)
        require(global_before == registry_before == 0, "Canonical Registry baseline changed before general acquisition.")
        acquisition_path = (
            f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}"
            f"/claims/{claim_id}/versions/{claim_version}/general-acquisitions"
        )
        body = {"idempotency_key": f"iec-wave16-general-e2e-{suffix}"}
        first = base_helpers._api(
            client, "post", acquisition_path, headers=headers, expected=200,
            json_body=body, label="First general institutional acquisition",
        )
        if first.get("status") != "COMPLETED":
            _print_safe_diagnostic(first)
        require(first.get("status") == "COMPLETED", f"General acquisition returned status {first.get('status')}.")
        require(first.get("transport_outcome") == "SUCCEEDED" and first.get("registration_outcome") == "REGISTERED", "General acquisition transport or registration did not complete.")
        raw_refs = tuple(first.get("registered_evidence_refs") or ())
        metric_refs = tuple(first.get("registered_source_metric_refs") or ())
        require(len(raw_refs) == 2 and all(raw_refs), "General API did not return two durable raw-evidence references.")
        require(len(metric_refs) == 2 and all(metric_refs), "General API did not return two durable source-metric references.")
        require(first.get("selected_mapping_ids") == [TEST_MAPPING_ID], "General API did not use the exact process-only Wave16 test mapping.")
        require(first.get("claim_sufficiency_evaluated") is False and first.get("tvs_verdict") is None and first.get("claim_lifecycle_mutated") is False, "Acquisition response claimed out-of-scope verification or lifecycle behavior.")
        require("institutional_source_records" not in first and "raw_payload" not in first, "Raw source payload leaked into general API response.")
        require(len(fixture_state.requests) == 2 and [r.get("cursor") for r in fixture_state.requests] == [None, fixture_state.second_page_cursor], "Sample API was not read as two correctly ordered pages.")
        require(len(fixture_state.page_idempotency_keys) == 2 and all(fixture_state.page_idempotency_keys) and len(set(fixture_state.page_idempotency_keys)) == 2, "Per-page idempotency keys are missing or not distinct.")
        print("WAVE_16_GENERAL_ACQUISITION_ROUTE: PASS")
        print("WAVE_16_RAW_EVIDENCE_REGISTERED: 2")
        print("WAVE_16_SOURCE_METRICS_REGISTERED: 2")
        print("WAVE_16_TWO_PAGE_CURSOR_PROGRESSION: PASS")

        with engine.connect() as dbconn:
            workspace_rows = int(dbconn.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry WHERE workspace_id=:wid"), {"wid": workspace_id}).scalar_one())
            checkpoints = dbconn.execute(text(
                f"SELECT state,pages_committed,records_committed,metrics_committed,cursor_ciphertext "
                f"FROM public.{CHECKPOINT_TABLE} WHERE workspace_id=:wid"
            ), {"wid": workspace_id}).mappings().all()
        require(workspace_rows == 4, f"Expected 4 canonical raw+metric rows, observed {workspace_rows}.")
        require(base_helpers._count_registry(engine) == registry_before + 4, "Global Registry count did not increase by exactly four.")
        require(len(checkpoints) == 1, f"Expected one checkpoint row, got {len(checkpoints)}.")
        checkpoint = checkpoints[0]
        require(str(checkpoint.get("state") or "").upper() == "COMPLETED", "General API checkpoint is not COMPLETED.")
        require(int(checkpoint.get("pages_committed") or 0) == 2 and int(checkpoint.get("records_committed") or 0) == 2 and int(checkpoint.get("metrics_committed") or 0) == 2, "Checkpoint counters do not equal two completed raw+metric pages.")
        if checkpoint.get("cursor_ciphertext") is not None:
            require(str(checkpoint.get("cursor_ciphertext")) != fixture_state.second_page_cursor, "Checkpoint cursor appears to be stored in plaintext.")
        print("WAVE_16_DURABLE_CHECKPOINT_TWO_PAGES: PASS")
        print("WAVE_16_CANONICAL_REGISTRY_RAW_PLUS_METRIC_COUNT: 4")

        from app.services.institutional_evidence_connectivity.integrations.uea_metric_registry import UEASourceMetricRegistry
        reader = UEASourceMetricRegistry()
        raw = reader.read_institutional_raw_evidence_by_canonical_refs(workspace_id=workspace_id, canonical_refs=raw_refs)
        metrics = reader.read_source_metrics_by_canonical_refs(workspace_id=workspace_id, canonical_refs=metric_refs)
        require(len(raw) == 2 and len(metrics) == 2, "General API Registry readback did not return two raw records and two metrics.")
        expected_ids = [f"wave16-risk-row-{suffix[:10]}-1", f"wave16-risk-row-{suffix[:10]}-2"]
        require([r.source_record_id for r in raw] == expected_ids, "Raw readback did not preserve native sample record IDs.")
        require(all(r.record_type == "RISK_SNAPSHOT" and r.source_system_id == SYSTEM_KEY and r.schema_version == SCHEMA_VERSION for r in raw), "Raw readback lost source/schema lineage.")
        require([r.raw_payload.get("gross_exposure") for r in raw] == [126000.0, 127000.0], "Raw payload readback changed sample source values.")
        require([m.metric_key for m in metrics] == ["var_99_1d", "var_99_1d"] and [m.value for m in metrics] == [4300.0, 4400.0], "Source metric readback changed keys or values.")
        require(all(m.producer == SYSTEM_KEY and m.source_system_id == SYSTEM_KEY for m in metrics), "Source metric readback lost producer identity.")
        require([tuple(m.input_evidence_refs) for m in metrics] == [(raw_refs[0],), (raw_refs[1],)], "Metric to raw canonical input lineage is not same-page and deterministic.")
        require([m.source_input_refs[0].source_record_id for m in metrics] == expected_ids, "Typed input reference readback changed source record IDs.")
        print("WAVE_16_CANONICAL_RAW_READBACK: PASS")
        print("WAVE_16_CANONICAL_METRIC_READBACK: PASS")
        print("WAVE_16_TYPED_INPUT_LINEAGE: PASS")

        replay = base_helpers._api(
            client, "post", acquisition_path, headers=headers, expected=200,
            json_body=body, label="Repeat completed general acquisition",
        )
        require(replay.get("status") == "COMPLETED" and replay.get("transport_outcome") == "SUCCEEDED" and replay.get("registration_outcome") == "REGISTERED", "Completed general acquisition replay was not successful.")
        require(tuple(replay.get("registered_evidence_refs") or ()) == raw_refs and tuple(replay.get("registered_source_metric_refs") or ()) == metric_refs, "Replay changed canonical raw or metric refs.")
        require(replay.get("request_id") == first.get("request_id") and replay.get("correlation_id") == first.get("correlation_id"), "Replay changed request/correlation identity.")
        require(len(fixture_state.requests) == 2, "Completed request replay called the sample API again.")
        require(base_helpers._count_registry(engine) == registry_before + 4, "Replay introduced duplicate canonical rows.")
        print("WAVE_16_GENERAL_COMPLETED_REPLAY_IDEMPOTENT: PASS")
        print("WAVE_16_SAMPLE_API_REQUESTS_AFTER_REPLAY: 2")
        successful = True

    except BaseException as exc:
        failure = exc
        tb = exc.__traceback__
        frames = []
        while tb is not None:
            co = tb.tb_frame.f_code
            frames.append((co.co_filename.rsplit("/", 1)[-1], tb.tb_lineno, co.co_name))
            tb = tb.tb_next
        for file_name, line_no, func in frames[-12:]:
            print(f"TRACEBACK_FRAME: {file_name}:{line_no} in {func}")
        if isinstance(exc, getattr(base_helpers, "E2EFailure", Exception)):
            print("IEC_GENERAL_ACQUISITION_SAMPLE_API_E2E: BLOCKED")
        else:
            print("IEC_GENERAL_ACQUISITION_SAMPLE_API_E2E: FAILED")
        # Only print coarse exception type and sanitized text; never serialize API
        # bodies, DB URLs, cursor keys, raw records, or source metrics.
        safe = str(exc)
        for secret_token in (os.environ.get("DATABASE_URL", ""), os.environ.get("TTL_IEC_CURSOR_ENCRYPTION_KEY", "")):
            if secret_token:
                safe = safe.replace(secret_token, "[REDACTED]")
        print("EXCEPTION_TYPE:", type(exc).__name__)
        print("REASON:", safe[:500])

    finally:
        if general_route_module is not None and original_binding_lookup is not None:
            general_route_module.approved_general_mapping_binding_for = original_binding_lookup
        if client is not None:
            try: client.close()
            except Exception: pass
        if auth_bundle is not None:
            SessionLocal, _token_factory, _User, _Workspace, _Membership, _RegistryModel, engine = auth_bundle
            if workspace_id is not None or owner_id is not None:
                print("WAVE_16_SAMPLE_TENANT_CLEANUP: START")
                try:
                    identities = {
                        "institutional_profile_id": profile_id,
                        "source_node_id": source_node_id,
                        "psc_id": psc_id,
                        "system_connection_id": connection_id,
                        "grant_id": grant_id,
                        "authorization_scope_ref": authorization_scope_ref,
                        "claim_id": claim_id,
                        "canonical_evidence_id": None,
                    }
                    base_helpers._cleanup_synthetic_tenant(
                        engine, workspace_id=workspace_id, owner_user_id=owner_id,
                        identities=identities,
                    )
                    remaining = base_helpers._cleanup_synthetic_tenant(
                        engine, workspace_id=workspace_id, owner_user_id=owner_id,
                        identities=identities, dry_run=True,
                    )
                    require(remaining == 0, f"Targeted cleanup left {remaining} table groups.")
                    registry_after = base_helpers._count_registry(engine)
                    with engine.connect() as dbconn:
                        workspace_rows_after = int(dbconn.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry WHERE workspace_id=:wid"), {"wid": workspace_id}).scalar_one())
                        checkpoint_after = int(dbconn.execute(text(f"SELECT COUNT(*) FROM public.{CHECKPOINT_TABLE}")).scalar_one())
                    require(workspace_rows_after == 0, "Sample workspace still has canonical registry rows after cleanup.")
                    require(registry_before is None or registry_after == registry_before, "Canonical Registry global baseline was not restored.")
                    require(checkpoint_before is None or checkpoint_after == checkpoint_before, "Checkpoint global baseline was not restored.")
                    print("WAVE_16_SAMPLE_TENANT_CLEANUP: PASS")
                    print("WAVE_16_REGISTRY_BASELINE_RESTORED: True")
                    print("WAVE_16_CHECKPOINT_BASELINE_RESTORED: True")
                except BaseException as cleanup_exc:
                    print("WAVE_16_SAMPLE_TENANT_CLEANUP: FAILED")
                    print("CLEANUP_EXCEPTION_TYPE:", type(cleanup_exc).__name__)
                    print("CLEANUP_REASON:", str(cleanup_exc)[:300])
                    if failure is None:
                        failure = cleanup_exc
            try: engine.dispose()
            except Exception: pass
        stop_sample_api(source_server, source_thread)

    if successful and failure is None:
        print("IEC_GENERAL_ACQUISITION_SAMPLE_API_E2E: PASS")
        print("SCOPE: Real general-acquisition FastAPI route + JWT/RBAC + process-only TEST mapping + loopback sample API + UEA + SQL Registry + durable checkpoint + replay + cleanup.")
        print("OUT_OF_SCOPE: TVS verdict, claim sufficiency, materialization, lifecycle transitions, production mappings, production activation.")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
