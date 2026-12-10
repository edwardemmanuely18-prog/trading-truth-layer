"""Opt-in local-only FastAPI entrypoint for browser testing the IEC general route.

This module is intentionally under backend/tests and must never be used as a
production application entrypoint. It injects one process-local RISK sample
binding for the exact Wave 16 / Wave 17B loopback contract. It does not mutate
GENERAL_SOURCE_MAPPING_BINDINGS or any persisted mapping policy.
"""
from __future__ import annotations

import os
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

EXPECTED_DB_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
EXPECTED_DB_NAME = "neondb"
EXPECTED_BIND_HOST = "127.0.0.1"
EXPECTED_BIND_PORT = "8011"
EXPECTED_UI_ORIGINS = {"http://localhost:3002", "http://127.0.0.1:3002"}
SAMPLE_SYSTEM_KEY = "ttl-iec-wave16-sample-risk-api"
SAMPLE_SCHEMA_VERSION = "sample-risk-v1"
SAMPLE_SOURCE_ROLE = "RISK"
SAMPLE_MAPPING_ID = "wave16-test-only-risk-snapshot-var-v1"


def _true(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() == "true"


def _validate_runtime_before_application_import() -> None:
    """Fail before app initialization unless all local test boundaries match."""
    if os.environ.get("TTL_IEC_LOCAL_UI_E2E_MODE") != "true":
        raise RuntimeError("Local UI E2E mode is not explicitly enabled.")
    if os.environ.get("ENVIRONMENT", "").strip().lower() != "test":
        raise RuntimeError("Local UI E2E backend requires ENVIRONMENT=test.")
    required_flags = (
        "TTL_IEC_GENERAL_ACQUISITION_ENABLED",
        "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV",
        "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING",
        "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE",
    )
    if any(not _true(name) for name in required_flags):
        raise RuntimeError("One or more explicit test-only IEC activation gates are missing.")
    if not os.environ.get("TTL_IEC_CURSOR_ENCRYPTION_KEY", "").strip():
        raise RuntimeError("The stable IEC cursor encryption key is missing; do not create a replacement key.")
    if os.environ.get("TTL_IEC_LOCAL_UI_E2E_BIND_HOST") != EXPECTED_BIND_HOST:
        raise RuntimeError("The local UI E2E backend must bind to 127.0.0.1 only.")
    if os.environ.get("TTL_IEC_LOCAL_UI_E2E_BIND_PORT") != EXPECTED_BIND_PORT:
        raise RuntimeError("The local UI E2E backend must use the reviewed port 8011.")

    try:
        from sqlalchemy.engine import make_url

        raw_url = os.environ.get("DATABASE_URL", "")
        parsed = make_url(raw_url)
    except Exception as exc:  # do not echo a credential-bearing URL in an error
        raise RuntimeError("DATABASE_URL is absent or invalid; use the dedicated iec-staging URL at the hidden prompt.") from None

    if (
        not str(getattr(parsed, "drivername", "")).lower().startswith("postgresql")
        or str(getattr(parsed, "host", "")).strip().lower() != EXPECTED_DB_HOST
        or str(getattr(parsed, "database", "")).strip().lower() != EXPECTED_DB_NAME
    ):
        raise RuntimeError("Refusing local UI E2E unless DATABASE_URL targets the approved iec-staging/neondb database.")



_validate_runtime_before_application_import()

# Import only after the test/database/bind guards above have passed.
from app.main import app  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from starlette.middleware import Middleware  # noqa: E402


def _install_exact_local_test_cors(application: Any) -> None:
    """Replace app CORS only in this process; allow the two reviewed localhost UI origins."""
    reviewed = Middleware(
        CORSMiddleware,
        allow_origins=sorted(EXPECTED_UI_ORIGINS),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    replacement = []
    replaced = False
    for item in list(getattr(application, "user_middleware", [])):
        if getattr(item, "cls", None) is CORSMiddleware:
            if not replaced:
                replacement.append(reviewed)
                replaced = True
        else:
            replacement.append(item)
    if not replaced:
        replacement.insert(0, reviewed)
    application.user_middleware = replacement
    application.middleware_stack = None


_install_exact_local_test_cors(app)

from app.api.routes import iec_general_acquisition as _general_route  # noqa: E402
from app.api.routes.iec_claim_acquisition import (  # noqa: E402
    _STAGING_RISK_MAPPING_ID,
    _build_staging_risk_mapping_registry,
)
from app.services.institutional_evidence_connectivity.general_acquisition_policy import (  # noqa: E402
    GENERAL_SOURCE_MAPPING_BINDINGS,
)
from app.services.institutional_evidence_connectivity.services.ucs_requirement_mapping import (  # noqa: E402
    UCSRequirementMappingRegistry,
)


def _build_process_only_test_binding() -> Any:
    """Clone the reviewed RISK snapshot contract into one unmistakable test binding."""
    if GENERAL_SOURCE_MAPPING_BINDINGS != ():
        raise RuntimeError("The ordinary general acquisition binding catalog must remain empty for local UI testing.")

    staged_registry = _build_staging_risk_mapping_registry()
    source_mapping = getattr(staged_registry, "_mappings_by_id", {}).get(_STAGING_RISK_MAPPING_ID)
    if source_mapping is None:
        raise RuntimeError("The canonical staging RISK source mapping is unavailable.")

    metadata = {
        **dict(getattr(source_mapping, "metadata", {}) or {}),
        "deployment_tier": "TEST_ONLY",
        "fixture_marker": "IEC_WAVE16_SAMPLE_API_FIXTURE",
        "not_for_production": True,
        "test_purpose": "wave17c_local_browser_ui_e2e_only",
    }
    cloned = replace(
        source_mapping,
        mapping_id=SAMPLE_MAPPING_ID,
        approval_reference="IEC_WAVE16_SAMPLE_TEST_ONLY_NOT_PRODUCTION_APPROVAL",
        metadata=metadata,
    )
    registry = UCSRequirementMappingRegistry(
        registry_version=staged_registry.registry_version,
        mappings=(cloned,),
    )
    binding = SimpleNamespace(
        system_key=SAMPLE_SYSTEM_KEY,
        schema_version=SAMPLE_SCHEMA_VERSION,
        source_role=SAMPLE_SOURCE_ROLE,
        selected_mapping_ids=(SAMPLE_MAPPING_ID,),
        mapping_registry=registry,
        test_only=True,
    )
    # Verify the route's own narrow allow predicate accepts this one binding.
    candidate_connection = SimpleNamespace(
        system_key=SAMPLE_SYSTEM_KEY,
        expected_schema_version=SAMPLE_SCHEMA_VERSION,
        source_role=SAMPLE_SOURCE_ROLE,
        base_url="http://127.0.0.1:8877",
    )
    if not _general_route._test_sample_mapping_binding_allowed(
        binding,
        candidate_connection,
        runtime_environment="test",
        source_environment="TEST",
        environ=dict(os.environ),
    ):
        raise RuntimeError("The process-local sample binding did not pass the route's exact test-only allow predicate.")
    return binding


_test_binding = _build_process_only_test_binding()
_original_lookup = _general_route.approved_general_mapping_binding_for


def _approved_mapping_lookup_for_local_ui_e2e(connection: Any) -> Any:
    """Resolve only the exact sample risk profile; all other contracts use policy normally."""
    exact_sample = bool(
        str(getattr(connection, "system_key", "") or "").strip().casefold() == SAMPLE_SYSTEM_KEY
        and str(getattr(connection, "expected_schema_version", "") or "").strip() == SAMPLE_SCHEMA_VERSION
        and str(getattr(connection, "source_role", "") or "").strip().upper() == SAMPLE_SOURCE_ROLE
    )
    return _test_binding if exact_sample else _original_lookup(connection)


_general_route.approved_general_mapping_binding_for = _approved_mapping_lookup_for_local_ui_e2e

print("IEC_LOCAL_UI_E2E_TEST_BACKEND: READY")
print("BIND_ADDRESS: 127.0.0.1:8011")
print("DATABASE_TARGET: APPROVED_IEC_STAGING_NEONDB")
print("TEST_BINDING_SCOPE: EXACT_RISK_SAMPLE_KEY_SCHEMA_ROLE_ONLY")
print("GENERAL_SOURCE_MAPPING_BINDINGS: UNCHANGED_EMPTY")
print("PRODUCTION_ACTIVATION: NOT_ENABLED")
