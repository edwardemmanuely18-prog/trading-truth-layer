"""Shared claim-independent IEC general acquisition application use case.

IEC acquires source records and source-reported metrics, validates the source
contract and read-only authorization, and registers admitted observations in the
canonical Evidence Registry through the existing UEA/Registry ports. This route
intentionally does not load, plan, mutate, or verify a claim. Claim Operations is
the downstream consumer and applies a claim's persisted period and scope later.

Production source-contract bindings remain empty until reviewed and approved. Local
synthetic TEST sources remain restricted by request context, exact source identity,
source-contract state, and acquisition authorization. Generic HTTP remains disabled
unless explicitly enabled and exactly allowlisted. Public HTTPS tenant endpoints use
shared DNS/IP/TLS controls and do not require per-customer deployment hostname edits.
The existing Risk contract and its account-scope rule remain unchanged; Portfolio is
not a direct canonical pillar profile.
"""
from __future__ import annotations


import hashlib
import ipaddress
import logging
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Literal, Mapping
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.core.config import get_iec_runtime_environment, settings
from app.api.acquisition_entitlement import ensure_acquisition_adapter_access
from app.services.provider_connections.service import provider_connections_service
from app.services.provider_source_context import provider_source_context_service
from app.services.institutional_evidence_connectivity.contracts.common import (
    AcquisitionDispatchFamily,
    AcquisitionPurpose,
    AuthorizationDenied,
    NoEligibleRoute,
)
from app.services.institutional_evidence_connectivity.contracts.request import (
    EvidenceAcquisitionRequest,
    EvidenceScope,
    RoutePolicy,
)
from app.services.institutional_evidence_connectivity.contracts.source_environment import normalize_source_environment
from app.services.institutional_evidence_connectivity.integrations.institutional_api import (
    InstitutionalApiContractError,
    _is_test_fixture_loopback_url,
    check_health,
    local_ui_fixture_request_scope,
    local_ui_http_api_request_scope,
    normalize_base_url,
)
from app.services.institutional_evidence_connectivity.integrations.institutional_source_acquisition import (
    ensure_connection_test_proof_fresh,
)
from app.services.institutional_evidence_connectivity.integrations.persisted_runtime import (
    build_persisted_institutional_source_iec_runtime,
)
from app.services.institutional_evidence_connectivity.pagination_checkpoint import (
    CursorProtectionError,
    FernetCursorProtector,
    SQLAlchemyIECCheckpointRepository,
)
from app.services.institutional_evidence_connectivity.institutional_system_repository import institutional_system_repository
from app.services.institutional_evidence_connectivity.persistence import (
    IECAuthorizationGrantRepository,
    SQLAlchemyTopologyRepository,
)
from app.services.institutional_evidence_connectivity.services.psc_adapter import capability_profiles_from_psc
from app.services.institutional_evidence_connectivity.general_acquisition_policy import (
    GeneralAcquisitionPolicyError,
    GeneralSourceAcquisitionBinding,
    general_source_acquisition_binding_for,
    is_exact_local_lab_source_connection,
    source_native_binding_for_grant,
    validate_source_native_grant_payload,
)
from app.services.evidence_registry_v2.persistence.database import database_evidence_registry_persistence
from app.services.temporal_trust_v2 import TemporalTrustService
from app.services.api_clients_v2.provider_dispatch_lifecycle import request_scoped_session_factory

logger = logging.getLogger(__name__)
_EXPECTED_STAGING_DB_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
_EXPECTED_STAGING_DB_NAME = "neondb"
_LOCAL_SAMPLE_SYSTEM_KEY = "ttl-iec-wave16-sample-risk-api"
_SCOPE_FIELDS = (
    "entity_ids", "account_ids", "portfolio_ids", "vehicle_ids", "strategy_ids",
    "instrument_ids", "jurisdictions", "currencies",
)


class GeneralSourceAcquisitionBody(BaseModel):
    """Only retry/correlation tokens are client-controlled; source policy is server-owned."""

    model_config = ConfigDict(extra="forbid")
    idempotency_key: str = Field(
        min_length=8, max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$",
    )
    correlation_id: str | None = Field(
        default=None, min_length=8, max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$",
    )


class GeneralAcquisitionRouteOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    route_id: str
    requirement_id: str
    source_node_id: str
    psc_id: str
    system_connection_id: str
    adapter_ref: str
    dispatch_family: str
    transport_outcome: str
    registration_outcome: str
    registered_evidence_refs: list[str] = Field(default_factory=list)
    registered_source_metric_refs: list[str] = Field(default_factory=list)


class GeneralAcquisitionRequirementOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirement_id: str
    availability_state: str
    requested: bool = True
    supported: bool | None = None
    authorized: bool | None = None
    returned: bool = False
    registered: bool = False
    records_returned: int = 0
    observed_fields: list[str] = Field(default_factory=list)
    observed_record_types: list[str] = Field(default_factory=list)
    source_metric_keys_returned: list[str] = Field(default_factory=list)
    coverage_ratio: float | None = None
    limitations: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    registered_source_metric_refs: list[str] = Field(default_factory=list)


class GeneralAcquisitionErrorOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: str
    reason: str


class GeneralSourceAcquisitionResponse(BaseModel):
    """Claim-independent acquisition response, with durable Registry references."""

    model_config = ConfigDict(extra="forbid")
    contract: Literal["TTL_IEC_GENERAL_SOURCE_ACQUISITION_RESPONSE"] = "TTL_IEC_GENERAL_SOURCE_ACQUISITION_RESPONSE"
    contract_version: Literal["1.1"] = "1.1"
    status: Literal["COMPLETED", "PARTIAL", "FAILED"]
    workspace_id: int
    institutional_profile_id: str
    system_connection_id: str
    source_node_id: str
    psc_id: str
    source_environment: str
    source_contract_id: str
    source_contract_version: str
    request_id: str
    correlation_id: str
    idempotency_key: str
    transport_outcome: str
    registration_outcome: str
    canonical_availability_state: str
    source_contract_requirement_count: int
    routes: list[GeneralAcquisitionRouteOutput] = Field(default_factory=list)
    requirements: list[GeneralAcquisitionRequirementOutput] = Field(default_factory=list)
    registered_evidence_refs: list[str] = Field(default_factory=list)
    registered_source_metric_refs: list[str] = Field(default_factory=list)
    temporal_revalidation_status: Literal["NOT_REQUIRED", "NO_CHANGE", "RECORDED", "UNCONFIRMED", "FAILED"] = "NOT_REQUIRED"
    temporal_revalidation_event_id: str | None = None
    temporal_revalidation_request_count: int = 0
    limitations: list[str] = Field(default_factory=list)
    errors: list[GeneralAcquisitionErrorOutput] = Field(default_factory=list)
    claim_operations_follow_up: Literal["CLAIM_OPERATIONS_CONSUMES_REGISTRY_EVIDENCE_LATER"] = "CLAIM_OPERATIONS_CONSUMES_REGISTRY_EVIDENCE_LATER"


def _env_bool(environ: dict[str, str], name: str) -> bool:
    return str(environ.get(name, "")).strip().lower() == "true"


def _safe_text(value: Any, default: str = "UNKNOWN") -> str:
    raw = getattr(value, "value", value)
    return str(raw if raw is not None else default)


def _is_new_source_metric_registry_receipt(receipt: Mapping[str, Any], acquisition_started_at: datetime) -> bool:
    """Return True only when Registry confirms the metric was inserted during this acquisition.

    Replaying an old canonical metric ID must not be emitted as a new temporal change.
    """
    registered_at = receipt.get("registered_at") if isinstance(receipt, Mapping) else None
    if not isinstance(registered_at, datetime):
        return False
    if registered_at.tzinfo is None:
        registered_at = registered_at.replace(tzinfo=timezone.utc)
    started = acquisition_started_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return registered_at.astimezone(timezone.utc) >= started.astimezone(timezone.utc)


def _utc_iso_for_temporal_event(value: Any) -> str | None:
    """Normalize a durable Registry timestamp without inventing event time."""
    if isinstance(value, datetime):
        parsed = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    if isinstance(value, str) and value.strip():
        raw = value.strip()
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            parsed = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            return None
    return None


def _stable_ids(
    workspace_id: int,
    profile_id: str,
    connection_id: str,
    client_key: str,
    *,
    api_client_id: str | None = None,
) -> tuple[str, str, str]:
    # Preserve legacy human request identities; isolate API-client keys by exact
    # principal so two clients cannot collide on the same caller-supplied key.
    identity_key = client_key if api_client_id is None else f"api-client:{str(api_client_id).strip()}:{client_key}"
    if api_client_id is not None and not str(api_client_id).strip():
        raise ValueError("api_client_id must be non-empty when supplied")
    material = "\0".join((str(workspace_id), profile_id, connection_id, identity_key))
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    scoped_key = "iec-source-" + digest
    request_id = "iec-source-request:" + hashlib.sha256(("request\0" + scoped_key).encode()).hexdigest()[:32]
    correlation_id = "iec-source-correlation:" + hashlib.sha256(("correlation\0" + scoped_key).encode()).hexdigest()[:32]
    return scoped_key, request_id, correlation_id


def validate_general_acquisition_activation(
    *, environ: dict[str, str] | None = None, database_url: URL | None = None,
) -> tuple[str, int]:
    """Require explicit deployment activation, except for the exact local UI route.

    Local access is not a global flag: its marker is set by the route only after
    validating a loopback client and loopback request host. It grants access only
to the exact TEST RISK fixture identity later in this module.
    """
    env = dict(get_iec_runtime_environment() if environ is None else environ)
    disabled = HTTPException(status_code=503, detail={
        "code": "IEC_GENERAL_ACQUISITION_DISABLED",
        "message": "General institutional acquisition is disabled or its safety configuration is incomplete.",
    })
    environment = str(env.get("ENVIRONMENT", "")).strip().lower()
    local_request = bool(environment in {"development", "local"} and _env_bool(env, "TTL_IEC_LOCAL_UI_LOOPBACK_REQUEST"))
    if not local_request and not _env_bool(env, "TTL_IEC_GENERAL_ACQUISITION_ENABLED"):
        raise disabled
    if environment not in {"staging", "production", "test", "development", "local"}:
        raise disabled
    if environment == "test" and not _env_bool(env, "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV"):
        raise disabled
    raw_age = str(env.get("TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS", "")).strip()
    if not raw_age and local_request:
        max_age = 900
    else:
        try:
            max_age = int(raw_age)
        except (TypeError, ValueError):
            raise disabled
    if not 1 <= max_age <= 3600:
        raise disabled
    if database_url is None:
        from app.core.db import database_url as application_database_url
        database_url = application_database_url
    driver = str(getattr(database_url, "drivername", "") or "").lower()
    host = str(getattr(database_url, "host", "") or "").strip().lower()
    database = str(getattr(database_url, "database", "") or "").strip().lower()
    if environment in {"staging", "production"} and not driver.startswith("postgresql"):
        raise disabled
    if environment == "production" and host == _EXPECTED_STAGING_DB_HOST and database == _EXPECTED_STAGING_DB_NAME:
        raise disabled
    return environment, max_age


def _is_local_loopback_operator_request(request: Request, *, environ: dict[str, str] | None = None) -> bool:
    env = dict(get_iec_runtime_environment() if environ is None else environ)
    if str(env.get("ENVIRONMENT", "")).strip().lower() not in {"development", "local"}:
        return False
    client = getattr(request, "client", None)
    client_host = str(getattr(client, "host", "") or "").strip()
    try:
        client_loopback = bool(client_host and ipaddress.ip_address(client_host).is_loopback)
    except ValueError:
        client_loopback = False
    host = str(getattr(getattr(request, "url", None), "hostname", "") or "").strip().lower()
    if host == "localhost":
        host_loopback = True
    else:
        try:
            host_loopback = bool(host and ipaddress.ip_address(host).is_loopback)
        except ValueError:
            host_loopback = False
    return client_loopback and host_loopback


def _source_environment_allowed(source_environment: str, runtime_environment: str) -> bool:
    if runtime_environment == "production":
        return source_environment == "PRODUCTION"
    if runtime_environment == "staging":
        return source_environment in {"STAGING", "TEST"}
    return source_environment == "TEST"


def _is_exact_local_sample_source(row: Any, *, source_environment: str, local_ui_request: bool) -> bool:
    """Recognize an exact synthetic LAB profile only for a local TEST UI request."""
    return is_exact_local_lab_source_connection(
        row,
        source_environment=source_environment,
        local_ui_request=local_ui_request,
    )


def _is_local_test_http_source(row: Any, *, source_environment: str, local_ui_request: bool) -> bool:
    """Recognize a loopback HTTP TEST endpoint only for a local UI acquisition request.

    This controls one request-local transport exception, not acquisition approval.
    The route independently checks exact server-owned fixture identity, local caller
    and API host, TEST environment, NONE authentication and absent credentials.
    Connection test/discovery, source grant, evidence scope and source-native contract
    checks remain independently mandatory. Ordinary customer HTTP remains disabled
    unless explicitly enabled and exactly allowlisted; customer HTTPS uses the shared
    public-DNS, SSRF and TLS policy.
    """
    if not local_ui_request or str(source_environment or "").strip().upper() != "TEST":
        return False
    if str(getattr(row, "auth_mode", "NONE") or "NONE").strip().upper() != "NONE":
        return False
    if str(getattr(row, "credential_reference", "") or "").strip():
        return False
    # Do not grant request-scoped HTTP merely because a tenant entered a loopback
    # URL. Only server-recognized synthetic IEC fixtures can receive this narrow
    # local transport exception. All ordinary customer endpoints must use HTTPS.
    return is_exact_local_lab_source_connection(
        row, source_environment=source_environment, local_ui_request=local_ui_request,
    )


def _scope_from_grant(
    grant: Any,
    *,
    local_sample: bool,
    local_risk_sample: bool = False,
) -> EvidenceScope:
    """Project canonical dimensions from a grant and keep local fixture scope bounded."""
    authorized_scope = getattr(grant, "authorized_scope", {}) or {}
    if not isinstance(authorized_scope, dict):
        raise HTTPException(status_code=403, detail={
            "code": "IEC_SOURCE_GRANT_SCOPE_INVALID",
            "message": "The persisted source grant has an invalid authorized-scope contract.",
        })
    values: dict[str, tuple[str, ...]] = {}
    for name in _SCOPE_FIELDS:
        raw = authorized_scope.get(name, ())
        if raw is None:
            continue
        if not isinstance(raw, (list, tuple, set, frozenset)):
            raise HTTPException(status_code=403, detail={
                "code": "IEC_SOURCE_GRANT_SCOPE_INVALID",
                "message": "A persisted source grant contains a scope dimension with an invalid representation.",
            })
        cleaned = tuple(dict.fromkeys(str(item).strip() for item in raw if isinstance(item, str) and str(item).strip() and str(item).strip() != "*"))
        if cleaned:
            values[name] = cleaned
    if local_sample and local_risk_sample and len(values.get("account_ids", ())) != 1:
        # Preserve the original Risk fixture's exact account-scope requirement.
        raise HTTPException(status_code=403, detail={
            "code": "IEC_LOCAL_SOURCE_REQUIRES_EXPLICIT_ACCOUNT_SCOPE",
            "message": "The local Risk source requires a read-only grant scoped to exactly one explicit account ID.",
        })
    if local_sample and not local_risk_sample:
        scoped_dimensions = tuple((name, items) for name, items in values.items() if items)
        if len(scoped_dimensions) != 1 or len(scoped_dimensions[0][1]) != 1:
            raise HTTPException(status_code=403, detail={
                "code": "IEC_LOCAL_SOURCE_REQUIRES_EXPLICIT_SINGLE_VALUE_SCOPE",
                "message": "A local synthetic source requires a read-only grant restricted to exactly one explicit scope value.",
            })
    return EvidenceScope(**values)


def _select_source_grant(grants: tuple[Any, ...], *, workspace_id: int, profile_id: str, row: Any,
                         binding: GeneralSourceAcquisitionBinding, now: datetime) -> Any:
    required_types = {item for requirement in binding.requirements for item in requirement.record_types}
    required_fields = {item for requirement in binding.requirements for item in requirement.required_fields}
    required_fields.update({
        str(field).strip()
        for requirement in binding.requirements
        for field in (requirement.metadata or {}).get("authorization_required_fields", ())
        if str(field).strip()
    })
    required_metrics = {item for requirement in binding.requirements for item in requirement.accepted_source_metric_keys}
    required_families = {str(requirement.evidence_family).upper() for requirement in binding.requirements}
    source_native_binding = bool((binding.metadata or {}).get("source_native_only") and (binding.metadata or {}).get("capability_snapshot_sha256"))
    candidates = []
    for grant in grants:
        if grant.workspace_id != workspace_id or grant.institutional_profile_id != profile_id:
            continue
        if not (row.source_node_id in grant.source_node_ids or row.psc_id in grant.psc_ids):
            continue
        if str(grant.state).upper() != "ACTIVE" or not grant.read_only:
            continue
        revoked_at = getattr(grant, "revoked_at", None)
        if revoked_at is not None and revoked_at <= now:
            continue
        effective_from = getattr(grant, "effective_from", None)
        expires_at = getattr(grant, "expires_at", None)
        if effective_from is not None and effective_from > now:
            continue
        if expires_at is not None and expires_at <= now:
            continue
        if "ACQUIRE_EVIDENCE" not in set(grant.operations):
            continue
        if source_native_binding:
            if str((grant.metadata or {}).get("iec_source_capability_snapshot_sha256") or "").strip().lower() != str((binding.metadata or {}).get("capability_snapshot_sha256") or "").strip().lower():
                continue
            # A source-native grant may be a least-privilege subset of the
            # validated v1.1 snapshot. Validate all tokens against that snapshot
            # instead of requiring the grant to authorize every discovered item.
            try:
                validate_source_native_grant_payload(row, {
                    "evidence_families": grant.evidence_families,
                    "record_types": grant.record_types,
                    "fields": grant.fields,
                    "source_metric_keys": grant.source_metric_keys,
                })
            except GeneralAcquisitionPolicyError:
                continue
        else:
            if not required_families.issubset({str(value).upper() for value in grant.evidence_families}):
                continue
            if not required_types.issubset(set(grant.record_types)) and not bool(grant.metadata.get("allow_all_record_types")):
                continue
            if not required_fields.issubset(set(grant.fields)) and not bool(grant.metadata.get("allow_all_fields")):
                continue
            if not required_metrics.issubset(set(grant.source_metric_keys)) and not bool(grant.metadata.get("allow_all_source_metrics")):
                continue
        if grant.license_reference and str(grant.license_state).upper() not in {"ACTIVE", "VALID"}:
            continue
        try:
            _scope_from_grant(
                grant,
                local_sample=binding.test_only,
                local_risk_sample=binding.test_only and binding.system_key == _LOCAL_SAMPLE_SYSTEM_KEY,
            )
        except HTTPException:
            continue
        candidates.append(grant)
    if not candidates:
        raise HTTPException(status_code=403, detail={
            "code": "IEC_SOURCE_ACQUISITION_GRANT_NOT_FOUND",
            "message": "No active read-only source grant authorizes this evidence family, record type, fields, source metrics, and scope.",
        })
    if len(candidates) > 1:
        # Do not guess which authorization scope the operator intended.
        candidates.sort(key=lambda item: (str(item.authorization_scope_ref or ""), item.grant_id))
        if source_native_binding:
            # Two grants with the same scope can still authorize different source-native
            # capability subsets. Never choose one arbitrarily by grant ID.
            distinct_authorizations = {
                (
                    str(item.authorization_scope_ref or ""),
                    repr(item.authorized_scope),
                    repr(item.authorized_time_scope),
                    tuple(sorted(str(value).upper() for value in item.evidence_families)),
                    tuple(sorted(str(value).upper() for value in item.record_types)),
                    tuple(sorted(str(value) for value in item.fields)),
                    tuple(sorted(str(value) for value in item.source_metric_keys)),
                    str((item.metadata or {}).get("iec_source_capability_snapshot_sha256") or "").lower(),
                )
                for item in candidates
            }
        else:
            distinct_authorizations = {
                (str(item.authorization_scope_ref or ""), repr(item.authorized_scope), repr(item.authorized_time_scope))
                for item in candidates
            }
        if len(distinct_authorizations) > 1:
            raise HTTPException(status_code=409, detail={
                "code": "IEC_SOURCE_ACQUISITION_GRANT_AMBIGUOUS",
                "message": "Multiple active source grants authorize different scopes or capability sets. Resolve the grant ambiguity before starting acquisition.",
            })
    return candidates[0]


def _safe_error_items(values: Any) -> list[GeneralAcquisitionErrorOutput]:
    output: list[GeneralAcquisitionErrorOutput] = []
    for item in values or ():
        if not isinstance(item, dict):
            continue
        stage = str(item.get("stage", "ACQUISITION") or "ACQUISITION")[:80]
        reason = str(item.get("reason", item.get("code", "ACQUISITION_LIMITATION")) or "ACQUISITION_LIMITATION")[:240]
        output.append(GeneralAcquisitionErrorOutput(stage=stage, reason=reason))
    return output


def _result_status(result: Any) -> tuple[str, str]:
    transport = _safe_text(getattr(result, "transport_outcome", "FAILED"))
    registration = _safe_text(getattr(result, "registration_outcome", "FAILED"))
    if transport == "SUCCEEDED" and registration == "REGISTERED":
        return transport, "COMPLETED"
    if registration in {"PARTIAL", "REGISTERED"} or transport == "PARTIAL":
        return transport, "PARTIAL"
    return transport, "FAILED"


def _require_runtime_scope(workspace_id: int, profile_id: str, row: Any, topology_repository: SQLAlchemyTopologyRepository,
                           source_environment: str) -> tuple[Any, Any]:
    profile = topology_repository.get_profile(workspace_id, profile_id)
    if profile is None or profile.workspace_id != workspace_id or profile.institutional_profile_id != profile_id:
        raise HTTPException(status_code=404, detail="Institutional profile not found in this workspace.")
    if str(getattr(profile, "lifecycle_status", "ACTIVE") or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(status_code=409, detail="Institutional profile is retired; source acquisition is disabled.")
    if str(getattr(row, "lifecycle_status", "ACTIVE") or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(status_code=409, detail="Institutional source system is decommissioned; source acquisition is disabled.")
    node = topology_repository.get_node(workspace_id, profile_id, row.source_node_id)
    if node is None or (
        node.workspace_id != workspace_id
        or node.institutional_profile_id != profile_id
        or node.source_node_id != row.source_node_id
        or node.psc_id != row.psc_id
        or node.connection_id != row.system_connection_id
        or str((node.metadata or {}).get("source_kind", "")).upper() != "INSTITUTIONAL_SYSTEM"
        or str((node.metadata or {}).get("institutional_source_environment", "")).upper() != source_environment
    ):
        raise HTTPException(status_code=403, detail="Persisted profile, connection, PSC, topology, and source-environment bindings do not match.")
    return profile, node


def _transport_policy_reason_code(exc: BaseException) -> str:
    message = str(exc).lower()
    if "http api transport is disabled" in message:
        return "HTTP_TRANSPORT_DISABLED"
    if "not on the exact deployment allowlist" in message:
        return "HTTP_ENDPOINT_NOT_ALLOWLISTED"
    if "loopback http apis" in message:
        return "LOOPBACK_SCOPE_REQUIRED"
    if "private" in message or "reserved" in message:
        return "PROHIBITED_ADDRESS_RANGE"
    if "did not resolve" in message or "dns" in message:
        return "DNS_RESOLUTION_FAILED"
    if "not on the deployment allowlist" in message or "outside the optional deployment host restriction" in message:
        return "HTTPS_HOST_RESTRICTION_REJECTED"
    return "ENDPOINT_TRANSPORT_POLICY_REJECTED"


def _log_transport_policy_rejection(
    exc: BaseException, *, workspace_id: int, profile_id: str, connection_id: str,
    base_url: str, runtime_environment: str,
) -> None:
    """Log bounded diagnostic fields; never log URL path, query, credentials or tokens."""
    try:
        parsed = urlsplit(str(base_url or ""))
        scheme = parsed.scheme.lower() or "unknown"
        hostname = (parsed.hostname or "unknown").lower()[:253]
        port = parsed.port
    except (TypeError, ValueError):
        scheme, hostname, port = "invalid", "invalid", None
    logger.warning(
        "IEC_TRANSPORT_POLICY_REJECTED reason_code=%s exception_type=%s workspace_id=%s "
        "institutional_profile_id=%s system_connection_id=%s runtime_environment=%s "
        "scheme=%s hostname=%s port=%s",
        _transport_policy_reason_code(exc), type(exc).__name__, workspace_id,
        profile_id, connection_id, runtime_environment, scheme, hostname, port,
    )


def execute_general_institutional_source_evidence(
    workspace_id: int,
    profile_id: str,
    system_connection_id: str,
    body: GeneralSourceAcquisitionBody,
    request: Request,
    db: Session,
    *,
    api_client_id: str | None = None,
) -> GeneralSourceAcquisitionResponse:
    """Acquire and register source evidence without calling Claim Operations."""
    if workspace_id < 1 or not profile_id.strip() or not system_connection_id.strip():
        raise HTTPException(status_code=422, detail="Workspace, profile, and source connection identifiers are required.")

    activation_environ = get_iec_runtime_environment()
    local_ui_request = (api_client_id is None) and _is_local_loopback_operator_request(request, environ=activation_environ)
    if local_ui_request:
        if not str(activation_environ.get("ENVIRONMENT", "")).strip():
            activation_environ["ENVIRONMENT"] = "local"
        activation_environ["TTL_IEC_LOCAL_UI_LOOPBACK_REQUEST"] = "true"

    runtime_environment, max_age_seconds = validate_general_acquisition_activation(environ=activation_environ)
    row = institutional_system_repository.get_model(workspace_id, profile_id, system_connection_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Institutional source connection was not found in this workspace/profile.")
    if (row.workspace_id, row.institutional_profile_id, row.system_connection_id) != (workspace_id, profile_id, system_connection_id):
        raise HTTPException(status_code=403, detail="Institutional source connection identity does not match the requested workspace scope.")
    if str(getattr(row, "lifecycle_status", "ACTIVE") or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(status_code=409, detail="Institutional source system is decommissioned; source acquisition is disabled.")
    topology_repository = SQLAlchemyTopologyRepository()
    profile_lifecycle = topology_repository.get_profile(workspace_id, profile_id)
    if profile_lifecycle is None:
        raise HTTPException(status_code=404, detail="Institutional profile not found in this workspace.")
    if str(getattr(profile_lifecycle, "lifecycle_status", "ACTIVE") or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(status_code=409, detail="Institutional profile is retired; source acquisition is disabled.")
    ensure_acquisition_adapter_access(
        db, workspace_id=workspace_id, engine_key="iec", adapter_key="institutional-https-json-v1"
    )
    if str(row.state or "").upper() != "CAPABILITIES_DISCOVERED" or row.last_discovery_at is None:
        raise HTTPException(status_code=409, detail="Complete connection testing and capability discovery before requesting acquisition.")

    source_environment, _label = normalize_source_environment(row.environment)
    if not _source_environment_allowed(source_environment, runtime_environment):
        raise HTTPException(status_code=403, detail="Institutional source environment is not permitted by this deployment tier.")

    local_sample = _is_exact_local_sample_source(row, source_environment=source_environment, local_ui_request=local_ui_request)
    local_test_http = _is_local_test_http_source(
        row, source_environment=source_environment, local_ui_request=local_ui_request,
    )
    local_activation_bypass = local_ui_request and not _env_bool(
        activation_environ, "TTL_IEC_GENERAL_ACQUISITION_ENABLED"
    )
    if local_activation_bypass and not local_sample:
        # Do not let the loopback-only activation bypass select any other source
        # from the production catalog, even if its source environment is TEST.
        raise HTTPException(status_code=503, detail={
            "code": "IEC_LOCAL_ACTIVATION_RESTRICTED_TO_APPROVED_FIXTURE",
            "message": "The local activation bypass is restricted to explicitly configured synthetic TEST source profiles. Other source acquisitions require explicit operator activation.",
        })
    if local_sample:
        # This request-local permission is added only after the connection's exact
        # persisted identity and loopback base URL have been verified above.
        activation_environ["TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE"] = "true"
    try:
        with local_ui_http_api_request_scope(enabled=local_test_http):
            normalized_base_url = normalize_base_url(str(row.base_url or ""), environ=activation_environ)
        parsed = urlsplit(normalized_base_url)
        loopback_host = False
        if parsed.hostname:
            try:
                loopback_host = ipaddress.ip_address(parsed.hostname).is_loopback
            except ValueError:
                loopback_host = parsed.hostname.strip().lower() == "localhost"
        if loopback_host and not (local_sample or local_test_http):
            raise InstitutionalApiContractError("loopback transport requires an explicitly allowlisted local TEST HTTP source and local UI request")
    except (InstitutionalApiContractError, ValueError) as exc:
        _log_transport_policy_rejection(
            exc, workspace_id=workspace_id, profile_id=profile_id,
            connection_id=system_connection_id, base_url=str(row.base_url or ""),
            runtime_environment=runtime_environment,
        )
        raise HTTPException(status_code=403, detail={
            "code": "IEC_SOURCE_URL_POLICY_REJECTED",
            "message": "The institutional source connection does not satisfy the active transport security policy.",
        }) from exc

    test_max_age_seconds = max_age_seconds
    if local_sample:
        health_result = None
        health_error: InstitutionalApiContractError | None = None
        with local_ui_fixture_request_scope(enabled=True), local_ui_http_api_request_scope(enabled=local_test_http):
            for path in ("/health", "/healthz"):
                try:
                    health_result = check_health(
                        normalized_base_url, path,
                        auth_mode=row.auth_mode,
                        credential_reference=row.credential_reference,
                        environ=activation_environ,
                    )
                    break
                except InstitutionalApiContractError as exc:
                    health_error = exc
                    if exc.http_status not in {404, 405}:
                        break
        if health_result is None:
            raise HTTPException(status_code=409, detail={
                "code": "IEC_LOCAL_SOURCE_HEALTH_CHECK_FAILED",
                "message": "The configured local source is unreachable or exposes no supported health endpoint. No acquisition was attempted.",
            }) from health_error
        health_status = int(health_result.get("http_status", 0))
        if not 200 <= health_status < 300:
            raise HTTPException(status_code=409, detail={
                "code": "IEC_LOCAL_SOURCE_HEALTH_CHECK_FAILED",
                "message": "The local source health endpoint returned an unsuccessful status. No acquisition was attempted.",
            })
        tested_at = datetime.now(timezone.utc)
        updated = institutional_system_repository.update_health(
            workspace_id, profile_id, system_connection_id,
            state="CAPABILITIES_DISCOVERED", tested_at=tested_at,
            http_status=health_status, error_code=None,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="The institutional source connection changed during health verification.")
        row.last_test_at = tested_at
        row.last_http_status = health_status
        row.last_error_code = None

    try:
        ensure_connection_test_proof_fresh(
            row, now=datetime.now(timezone.utc), max_age_seconds=test_max_age_seconds,
        )
    except (AuthorizationDenied, ValueError) as exc:
        raise HTTPException(status_code=409, detail={
            "code": "CONNECTION_TEST_PROOF_STALE_OR_INVALID",
            "message": "A fresh successful connection test is required before source acquisition.",
        }) from exc

    grant_repository = IECAuthorizationGrantRepository()
    _profile, node = _require_runtime_scope(
        workspace_id, profile_id, row, topology_repository, source_environment,
    )

    try:
        binding = general_source_acquisition_binding_for(
            row,
            runtime_environment=runtime_environment,
            source_environment=source_environment,
            normalized_base_url=normalized_base_url,
            allow_local_fixture=local_sample,
            allow_test_http_loopback=local_test_http,
        )
    except GeneralAcquisitionPolicyError as exc:
        raise HTTPException(status_code=503, detail={
            "code": "IEC_SOURCE_CONTRACT_POLICY_INVALID",
            "message": "The server-side source acquisition contract is ambiguous or invalid.",
        }) from exc
    if binding is None:
        raise HTTPException(status_code=503, detail={
            "code": "IEC_SOURCE_CONTRACT_NOT_APPROVED",
            "message": "No server-approved acquisition contract exists for this exact source identity, schema version, and role.",
        })
    if binding.test_only and not (local_sample or local_test_http):
        raise HTTPException(status_code=503, detail={
            "code": "IEC_LOCAL_SOURCE_CONTRACT_NOT_AVAILABLE",
            "message": "This source contract is restricted to the exact local TEST source.",
        })

    grants = grant_repository.list(workspace_id, profile_id)
    selected_grant = _select_source_grant(
        grants, workspace_id=workspace_id, profile_id=profile_id,
        row=row, binding=binding, now=datetime.now(timezone.utc),
    )
    if (binding.metadata or {}).get("source_native_only") and (binding.metadata or {}).get("capability_snapshot_sha256"):
        try:
            binding = source_native_binding_for_grant(row, binding, {
                "evidence_families": selected_grant.evidence_families,
                "record_types": selected_grant.record_types,
                "fields": selected_grant.fields,
                "source_metric_keys": selected_grant.source_metric_keys,
            })
        except GeneralAcquisitionPolicyError as exc:
            raise HTTPException(status_code=403, detail={
                "code": "IEC_SOURCE_ACQUISITION_GRANT_CAPABILITIES_INVALID",
                "message": "The selected source grant does not form a valid subset of the current source capability snapshot.",
            }) from exc
    request_scope = _scope_from_grant(
        selected_grant,
        local_sample=binding.test_only,
        local_risk_sample=binding.test_only and binding.system_key == _LOCAL_SAMPLE_SYSTEM_KEY,
    )
    scoped_key, request_id, default_correlation_id = _stable_ids(
        workspace_id, profile_id, system_connection_id, body.idempotency_key.strip(),
        api_client_id=api_client_id,
    )
    correlation_id = body.correlation_id.strip() if body.correlation_id else default_correlation_id

    requirements = tuple(
        replace(
            requirement,
            scope=EvidenceScope(),
            time_scope=selected_grant.authorized_time_scope,
        )
        for requirement in binding.requirements
    )
    acquisition_request = EvidenceAcquisitionRequest(
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        purpose=AcquisitionPurpose.SOURCE_EVIDENCE_INGESTION,
        requirements=requirements,
        request_id=request_id,
        idempotency_key=scoped_key,
        correlation_id=correlation_id,
        scope=request_scope,
        eligible_source_ids=(row.source_node_id,),
        authorization_scope_ref=selected_grant.authorization_scope_ref,
        route_policy=RoutePolicy(
            max_routes_per_requirement=1,
            allow_declared_capabilities=True,
            # Source-history gaps are reported as coverage limitations during
            # ingestion. The selected grant's time range remains a hard boundary.
            allow_partial_history=True,
        ),
        allow_partial_results=False,
        metadata={
            "source_contract_id": binding.contract_id,
            "source_contract_version": binding.contract_version,
            "source_system_key": binding.system_key,
            "source_schema_version": binding.schema_version,
            "source_role": binding.source_role,
            "source_environment": source_environment,
            "ingestion_boundary": "IEC_TO_CANONICAL_EVIDENCE_REGISTRY",
            "claim_operations_consumes_registry_evidence_later": True,
            "source_contract_test_only": bool(binding.test_only),
            "source_native_only": bool((binding.metadata or {}).get("source_native_only")),
            "source_semantic_mapping_status": (binding.metadata or {}).get("semantic_mapping_status"),
            "source_capability_snapshot_sha256": (binding.metadata or {}).get("capability_snapshot_sha256"),
            "source_selected_evidence_families": list((binding.metadata or {}).get("selected_evidence_families", ())),
        },
    )

    try:
        psc_capabilities = provider_source_context_service.capabilities(
            workspace_id=workspace_id, psc_id=row.psc_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=409, detail="The canonical source capability context is unavailable. Rediscover source capabilities.") from exc

    allowed_families = {str(requirement.evidence_family).upper() for requirement in requirements}
    expected_prefix = f"iec-institutional-api:{system_connection_id}:"
    capabilities = []
    for source_capability in psc_capabilities:
        history = getattr(source_capability, "historical_coverage", None) or {}
        if not isinstance(history, dict):
            continue
        dispatch = _safe_text(history.get("dispatch_family", "")).upper()
        adapter = str(history.get("adapter_ref", "")).strip()
        cap_key = str(getattr(source_capability, "capability_key", "") or "")
        family = str(getattr(source_capability, "evidence_domain", "") or "").upper()
        if dispatch != AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER.value:
            continue
        if adapter != "institutional-https-json-v1" or not cap_key.startswith(expected_prefix):
            continue
        if family not in allowed_families:
            continue
        capabilities.extend(capability_profiles_from_psc(
            source_capability, source_node=node, adapter_ref_resolver=lambda _engine: None,
        ))
    if not capabilities:
        raise HTTPException(status_code=409, detail={
            "code": "IEC_SOURCE_CAPABILITY_NOT_REGISTERED",
            "message": "No discovered source capability matches the server-approved acquisition contract. Refresh capability discovery before acquiring evidence.",
        })

    # Enable durable bounded pagination on the normal application route. Without
    # this repository the orchestrator intentionally falls back to a single page,
    # leaving valid multi-page source results permanently PARTIAL.
    try:
        checkpoint_repository = SQLAlchemyIECCheckpointRepository(
            cursor_protector=FernetCursorProtector.from_environment(),
        )
    except (CursorProtectionError, RuntimeError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail={
            "code": "IEC_PAGINATION_CHECKPOINT_UNAVAILABLE",
            "message": "Durable source pagination is not configured, so acquisition cannot safely proceed.",
        }) from exc

    runtime = build_persisted_institutional_source_iec_runtime(
        provider_connections_service=provider_connections_service,
        institutional_connection_repository=institutional_system_repository,
        topology_repository=topology_repository,
        grant_repository=grant_repository,
        institutional_connection_test_max_age_seconds=max_age_seconds,
        institutional_checkpoint_repository=checkpoint_repository,
        institutional_provider_dispatch_session_factory=request_scoped_session_factory(db),
        institutional_provider_dispatch_metering_exempt=(local_sample or local_test_http),
    )
    try:
        route_plan = runtime.plan_acquisition(
            request=acquisition_request,
            capabilities=tuple(capabilities),
            operation="ACQUIRE_EVIDENCE",
        )
    except AuthorizationDenied as exc:
        raise HTTPException(status_code=403, detail={
            "code": "IEC_SOURCE_ACQUISITION_AUTHORIZATION_DENIED",
            "message": "The persisted source grant does not authorize this source acquisition contract.",
        }) from exc
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=409, detail={
            "code": "IEC_SOURCE_ACQUISITION_PLAN_REJECTED",
            "message": "The source contract could not be routed against the registered capability and authorization context.",
        }) from exc

    if route_plan.unrouteable_requirement_ids or len(route_plan.routes) != len(requirements):
        # Return safe policy codes to the operator/API client. Never include source
        # payloads, authorization scope values, credentials, or internal source IDs.
        reason_codes = sorted({
            str(code)
            for rejection in route_plan.rejections
            for code in rejection.reason_codes
            if str(code).strip()
        })
        for code in sorted({
            str(code)
            for evaluation in route_plan.requirement_evaluations
            for code in evaluation.reason_codes
            if str(code).strip()
        }):
            if code not in reason_codes:
                reason_codes.append(code)
        raise HTTPException(status_code=409, detail={
            "code": "IEC_SOURCE_ACQUISITION_ROUTE_INCOMPLETE",
            "message": "The source contract and current authorization could not be resolved to an eligible route. No source data was read.",
            "reason_codes": reason_codes[:24],
        })
    for planned_route in route_plan.routes:
        if (
            planned_route.dispatch_family != AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER
            or planned_route.adapter_ref != "institutional-https-json-v1"
            or planned_route.source_node_id != row.source_node_id
            or planned_route.psc_id != row.psc_id
            or planned_route.connection_id != system_connection_id
            or planned_route.workspace_id != workspace_id
            or planned_route.institutional_profile_id != profile_id
        ):
            raise HTTPException(status_code=409, detail={
                "code": "IEC_SOURCE_ROUTE_BINDING_MISMATCH",
                "message": "The proposed source route does not match the exact persisted and authorized source connection.",
            })

    # Commercial external-request access is checked at the provider boundary,
    # after exact source and authorization routing, and before the first remote
    # request. Approved local synthetic fixtures remain isolated and unmetered.
    if not (local_sample or local_test_http) and bool(
        getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)
    ):
        from app.api.authorization_v2_deps import _require_mapped_feature_entitlement

        _require_mapped_feature_entitlement(
            db,
            workspace_id=int(workspace_id),
            entitlement_key="feature.iec.external_requests",
            resource_type="operation",
            resource_key="iec.external_provider.request.dispatch",
        )

    acquisition_started_at = datetime.now(timezone.utc)
    try:
        with local_ui_fixture_request_scope(enabled=local_sample), local_ui_http_api_request_scope(enabled=local_test_http):
            result = runtime.acquire(request=acquisition_request, plan=route_plan)
    except AuthorizationDenied as exc:
        raise HTTPException(status_code=403, detail={
            "code": "IEC_SOURCE_ACQUISITION_AUTHORIZATION_DENIED",
            "message": "Authorization was denied immediately before source data access.",
        }) from exc
    except InstitutionalApiContractError as exc:
        raise HTTPException(status_code=409, detail={
            "code": "IEC_SOURCE_ACQUISITION_REJECTED",
            "message": "The source response did not satisfy the active acquisition contract. No unvalidated source data was registered.",
        }) from exc
    except NoEligibleRoute as exc:
        raise HTTPException(status_code=409, detail={
            "code": "IEC_SOURCE_ACQUISITION_NO_ELIGIBLE_ROUTE",
            "message": "No authorized source route remained at execution time. No evidence was registered.",
        }) from exc
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=409, detail={
            "code": "IEC_SOURCE_ACQUISITION_EXECUTION_REJECTED",
            "message": "The IEC source acquisition could not be completed under the active contract.",
        }) from exc

    transport_outcome, status = _result_status(result)
    route_outputs: list[GeneralAcquisitionRouteOutput] = []
    for item in getattr(result, "route_results", ()) or ():
        route_outputs.append(GeneralAcquisitionRouteOutput(
            route_id=str(getattr(item, "route_id", "")),
            requirement_id=str(getattr(item, "requirement_id", "")),
            source_node_id=str(getattr(item, "source_node_id", row.source_node_id)),
            psc_id=str(getattr(item, "psc_id", row.psc_id)),
            system_connection_id=system_connection_id,
            adapter_ref=str(getattr(item, "adapter_ref", "institutional-https-json-v1")),
            dispatch_family=_safe_text(getattr(item, "dispatch_family", AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER)),
            transport_outcome=_safe_text(getattr(item, "transport_outcome", getattr(result, "transport_outcome", "FAILED"))),
            registration_outcome=_safe_text(getattr(item, "registration_outcome", getattr(result, "registration_outcome", "FAILED"))),
            registered_evidence_refs=list(getattr(item, "registered_evidence_refs", ()) or ()),
            registered_source_metric_refs=list(getattr(item, "registered_source_metric_refs", ()) or ()),
        ))

    requirement_outputs: list[GeneralAcquisitionRequirementOutput] = []
    for item in getattr(result, "requirement_outcomes", ()) or ():
        requirement_outputs.append(GeneralAcquisitionRequirementOutput(
            requirement_id=str(getattr(item, "requirement_id", "")),
            availability_state=_safe_text(getattr(item, "availability_state", "UNKNOWN")),
            requested=bool(getattr(item, "requested", True)),
            supported=getattr(item, "supported", None),
            authorized=getattr(item, "authorized", None),
            returned=bool(getattr(item, "returned", False)),
            registered=bool(getattr(item, "registered", False)),
            records_returned=int(getattr(item, "records_returned", 0) or 0),
            observed_fields=list(getattr(item, "observed_fields", ()) or ()),
            observed_record_types=list(getattr(item, "observed_record_types", ()) or ()),
            source_metric_keys_returned=list(getattr(item, "source_metric_keys_returned", ()) or ()),
            coverage_ratio=getattr(item, "coverage_ratio", None),
            limitations=list(getattr(item, "limitations", ()) or ()),
            reason_codes=list(getattr(item, "reason_codes", ()) or ()),
            evidence_refs=list(getattr(item, "evidence_refs", ()) or ()),
            registered_source_metric_refs=list(getattr(item, "registered_source_metric_refs", ()) or ()),
        ))

    registration_outcome = _safe_text(getattr(result, "registration_outcome", "FAILED"))
    temporal_status = "NOT_REQUIRED"
    temporal_event_id: str | None = None
    temporal_request_count = 0
    temporal_errors: list[GeneralAcquisitionErrorOutput] = []
    temporal_limitations: list[str] = []
    metric_refs = sorted({
        str(value).strip()
        for value in (getattr(result, "registered_source_metric_refs", ()) or ())
        if str(value).strip()
    })

    # Temporal Trust consumes only a deterministic change event anchored to
    # durable, workspace-scoped Registry metric IDs. This works for the first
    # run after this hook is deployed as well as for subsequent changed snapshots.
    # Raw metric values and credentials never enter the event payload.
    if metric_refs and registration_outcome.upper() in {"REGISTERED", "PARTIAL"}:
        temporal_status = "UNCONFIRMED"
        try:
            receipts = database_evidence_registry_persistence.get_receipts_by_canonical_evidence_ids(
                metric_refs,
                workspace_id=workspace_id,
            )
            confirmed = [
                receipts[ref]
                for ref in metric_refs
                if ref in receipts
                and int(receipts[ref].get("workspace_id") or -1) == int(workspace_id)
                and str(receipts[ref].get("evidence_type") or "").strip().upper() == "SOURCE_METRIC"
            ]
            newly_registered = [
                item for item in confirmed
                if _is_new_source_metric_registry_receipt(item, acquisition_started_at)
            ]
            event_times = [
                timestamp
                for timestamp in (
                    _utc_iso_for_temporal_event(item.get("registered_at"))
                    for item in newly_registered
                )
                if timestamp
            ]
            if newly_registered and event_times:
                confirmed_refs = sorted({str(item["canonical_evidence_id"]) for item in newly_registered})
                fingerprint = hashlib.sha256("\0".join(confirmed_refs).encode("utf-8")).hexdigest()
                event_identity = hashlib.sha256(
                    "\0".join((str(workspace_id), profile_id, system_connection_id, fingerprint)).encode("utf-8")
                ).hexdigest()
                latest_registered_at = max(
                    (datetime.fromisoformat(value.replace("Z", "+00:00")) for value in event_times),
                    key=lambda value: value.astimezone(timezone.utc),
                ).astimezone(timezone.utc).isoformat()
                event_result = TemporalTrustService(db).record_event(
                    workspace_id=workspace_id,
                    event_type="SOURCE_METRIC_OBSERVATIONS_REGISTERED",
                    source_type="IEC",
                    dependency_key=f"psc:{str(row.psc_id).removeprefix('psc:')}",
                    materiality="UNKNOWN",
                    effective_at=latest_registered_at,
                    source_reference=f"iec-source-connection:{system_connection_id}",
                    actor_id="SYSTEM:IEC_GENERAL_ACQUISITION",
                    before_state={"source_metric_observation_set": "NOT_RECORDED"},
                    after_state={
                        "source_metric_observation_set": "PRESENT",
                        "registered_metric_count": len(confirmed_refs),
                    },
                    metadata={
                        "change_kind": "SOURCE_METRIC_OBSERVATION_SET_REGISTERED_OR_RECONCILED",
                        "institutional_profile_id": profile_id,
                        "system_connection_id": system_connection_id,
                        "source_node_id": str(row.source_node_id),
                        "psc_id": str(row.psc_id),
                        "source_schema_version": binding.schema_version,
                        "source_contract_id": binding.contract_id,
                        "source_contract_version": binding.contract_version,
                        "source_environment": source_environment,
                        "metric_reference_fingerprint": fingerprint,
                        "registered_metric_count": len(confirmed_refs),
                        "unconfirmed_metric_reference_count": max(0, len(metric_refs) - len(confirmed)),
                        "newly_registered_metric_reference_count": len(confirmed_refs),
                        "revalidation_scope": "ANALYTICS_REBUILD",
                        "historical_claim_snapshot_mutated": False,
                    },
                    idempotency_key=f"iec-source-metric-set:{event_identity}",
                )
                temporal_event_id = str(getattr(getattr(event_result, "event", None), "event_id", "") or "") or None
                temporal_request_count = len(tuple(getattr(event_result, "affected_claims", ()) or ()))
                temporal_status = "RECORDED" if len(confirmed) == len(metric_refs) else "UNCONFIRMED"
                if temporal_status == "UNCONFIRMED":
                    temporal_limitations.append(
                        "Temporal Trust recorded a change event for confirmed source metrics, but one or more returned metric references were not confirmed in the workspace Registry."
                    )
                    temporal_errors.append(GeneralAcquisitionErrorOutput(
                        stage="TEMPORAL_TRUST_METRIC_CHANGE",
                        reason="SOME_SOURCE_METRIC_REGISTRY_RECEIPTS_UNCONFIRMED",
                    ))
            elif len(confirmed) == len(metric_refs) and confirmed:
                # All IDs already existed before this acquisition attempt. A replay
                # is not a new source change and must not fabricate a revalidation event.
                temporal_status = "NO_CHANGE"
            else:
                temporal_status = "UNCONFIRMED"
                temporal_limitations.append(
                    "Source metrics were returned, but newly registered metric receipts could not be confirmed; no Temporal Trust change event was fabricated."
                )
                temporal_errors.append(GeneralAcquisitionErrorOutput(
                    stage="TEMPORAL_TRUST_METRIC_CHANGE",
                    reason="SOURCE_METRIC_REGISTRY_RECEIPTS_UNCONFIRMED",
                ))
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            temporal_status = "FAILED"
            temporal_limitations.append(
                "Source metrics were registered, but Temporal Trust change-event recording failed. Historical claim snapshots were not modified; inspect Temporal Trust before relying on current-state status."
            )
            temporal_errors.append(GeneralAcquisitionErrorOutput(
                stage="TEMPORAL_TRUST_METRIC_CHANGE",
                reason="TEMPORAL_TRUST_EVENT_RECORDING_FAILED",
            ))

    response_errors = _safe_error_items(getattr(result, "errors", ()) or ()) + temporal_errors
    response_limitations = [str(item)[:240] for item in (getattr(result, "limitations", ()) or ())] + temporal_limitations
    return GeneralSourceAcquisitionResponse(
        status=status,
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        system_connection_id=system_connection_id,
        source_node_id=row.source_node_id,
        psc_id=row.psc_id,
        source_environment=source_environment,
        source_contract_id=binding.contract_id,
        source_contract_version=binding.contract_version,
        request_id=str(getattr(result, "request_id", request_id)),
        correlation_id=str(getattr(result, "correlation_id", correlation_id)),
        idempotency_key=acquisition_request.idempotency_key,
        transport_outcome=transport_outcome,
        registration_outcome=registration_outcome,
        canonical_availability_state=_safe_text(getattr(result, "canonical_availability_state", "UNKNOWN")),
        source_contract_requirement_count=len(requirements),
        routes=route_outputs,
        requirements=requirement_outputs,
        registered_evidence_refs=list(getattr(result, "registered_evidence_refs", ()) or ()),
        registered_source_metric_refs=list(getattr(result, "registered_source_metric_refs", ()) or ()),
        temporal_revalidation_status=temporal_status,
        temporal_revalidation_event_id=temporal_event_id,
        temporal_revalidation_request_count=temporal_request_count,
        limitations=response_limitations,
        errors=response_errors,
    )


__all__ = [
    "GeneralSourceAcquisitionBody",
    "GeneralSourceAcquisitionResponse",
    "execute_general_institutional_source_evidence",
    "validate_general_acquisition_activation",
    "_is_local_loopback_operator_request",
    "_is_exact_local_sample_source",
    "_is_local_test_http_source",
    "_log_transport_policy_rejection",
    "_require_runtime_scope",
    "_scope_from_grant",
    "_select_source_grant",
    "_stable_ids",
]
