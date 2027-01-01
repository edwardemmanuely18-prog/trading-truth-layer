"""Request-scoped institutional-source acquisition adapter family.

This module is deliberately not an acquisition engine. It is a source-specific
adapter dispatched by the shared IEC orchestration, authorization, result and
registration lifecycle. Raw institutional records must be converted to the
existing TTL RawEvidence shape by an explicitly injected adapter; source metrics
are kept as typed SourceMetric values and require a durable Registry binding.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Sequence

from ..performance_diagnostics import get_performance_logger
from ..contracts.authorization import AuthorizationGrant
from ..contracts.common import (
    AcquisitionDispatchFamily,
    AcquisitionPurpose,
    AuthorizationDenied,
    ContractValidationError,
    MetricInputBasis,
    MetricPolicy,
    TransportOutcome,
    utc_now,
)
from ..contracts.metrics import SourceMetric, serialize_source_input_reference
from ..contracts.scope import SCOPE_DIMENSIONS_VERSION, validate_source_scope
from ..contracts.source_environment import normalize_source_environment
from ..contracts.provenance import EvidenceProvenance
from ..contracts.request import EvidenceAcquisitionRequest, EvidenceRequirement, TimeScope
from ..contracts.route import AcquisitionRoute
from ..services.engine_dispatch import EngineAcquisitionPayload, InstitutionalAcquisitionPageContext, InstitutionalAcquisitionPageResult
from .institutional_api import (
    InstitutionalApiContractError,
    ValidatedInstitutionalAcquisition,
    acquire_institutional_evidence,
    acquisition_request_sha256,
)
from app.services.api_clients_v2.provider_dispatch_lifecycle import ProviderDispatchLifecycle


perf_logger = get_performance_logger(__name__)

INSTITUTIONAL_SOURCE_ADAPTER_REF = "institutional-https-json-v1"
# This is the canonical UCS wire-contract version sent to source APIs. It is
# intentionally distinct from IEC's internal dataclass/adapter contract version
# ("1.0") carried by EvidenceAcquisitionRequest.contract_version.
SOURCE_UCS_CONTRACT_VERSION = "UCS-V2-EVIDENCE-4"
_ALLOWED_PURPOSES = {
    AcquisitionPurpose.CLAIM_EVIDENCE,
    AcquisitionPurpose.SOURCE_EVIDENCE_INGESTION,
    AcquisitionPurpose.REVALIDATION,
    AcquisitionPurpose.APPROVED_BACKFILL,
    AcquisitionPurpose.SCHEDULED_REFRESH,
}


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.astimezone(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    value = _utc(value)
    return value.isoformat().replace("+00:00", "Z") if value else None


def _connection_value(connection: Any, name: str, default: Any = None) -> Any:
    if isinstance(connection, Mapping):
        return connection.get(name, default)
    return getattr(connection, name, default)


def _derive_source_page_idempotency_key(
    *,
    request_idempotency_key: str,
    requirement_id: str,
    page_number: int,
    cursor: str | None,
) -> str:
    """Derive a stable idempotency key scoped to one source contract and page.

    One General Acquisition request can dispatch several requirements through the
    same institutional source endpoint. The parent request key therefore is not
    sufficient by itself: page 1 of two different requirements has different
    request bodies but otherwise identical cursor/page coordinates. Including the
    stable requirement ID prevents those independent subrequests colliding while
    preserving idempotent retries of the same requirement/page. The requirement
    ID is included in the hash material, not exposed in the resulting key.
    """
    parent_key = str(request_idempotency_key or "").strip()
    stable_requirement_id = str(requirement_id or "").strip()
    if not parent_key:
        raise ValueError("request_idempotency_key must be non-empty")
    if not stable_requirement_id:
        raise ValueError("requirement_id must be non-empty")
    if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
        raise ValueError("page_number must be a positive integer")
    cursor_fingerprint = hashlib.sha256((cursor or "<FIRST_PAGE>").encode("utf-8")).hexdigest()
    material = f"{parent_key}|{stable_requirement_id}|{page_number}|{cursor_fingerprint}"
    return "iec-page:" + hashlib.sha256(material.encode("utf-8")).hexdigest()


def _aware_utc_timestamp(value: Any) -> datetime | None:
    """Normalize persisted timestamps; naive SQL timestamps are stored as UTC.

    SQLite drops timezone metadata even when the application originally wrote an
    aware UTC value. Treat that database representation as UTC rather than the
    host machine's local timezone.
    """
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def ensure_connection_test_proof_fresh(
    connection: Any,
    *,
    now: datetime,
    max_age_seconds: int,
) -> datetime:
    """Require a successful persisted connection test within an explicit age bound.

    This check is run by the institutional source handler immediately before the
    source read. API-level preflight checks are useful for error reporting, but do
    not replace this final persisted recheck.
    """
    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds < 1:
        raise ValueError("max_age_seconds must be a positive integer")
    tested_at = _aware_utc_timestamp(_connection_value(connection, "last_test_at"))
    try:
        status_code = int(_connection_value(connection, "last_http_status"))
    except (TypeError, ValueError):
        status_code = None
    error_code = _connection_value(connection, "last_error_code")
    if tested_at is None or status_code is None or not 200 <= status_code < 300 or error_code:
        raise AuthorizationDenied("Institutional source has no successful persisted connection-test proof")
    now_utc = _aware_utc_timestamp(now)
    if now_utc is None:
        raise ValueError("now must be a valid timestamp")
    age_seconds = (now_utc - tested_at).total_seconds()
    if age_seconds < -5:
        raise AuthorizationDenied("Institutional source connection-test proof timestamp is in the future")
    if age_seconds > max_age_seconds:
        raise AuthorizationDenied("Institutional source connection-test proof has expired; retest before acquisition")
    return tested_at


def _ids(scope: Any, attr: str) -> set[str]:
    return {str(value).strip() for value in (getattr(scope, attr, ()) or ()) if str(value).strip()}


def _scope_values(record_scope: Mapping[str, Any], dimension: str) -> set[str]:
    singular = {
        "entity_ids": ("entity_id", "entity_ids"),
        "account_ids": ("account_id", "account_ids"),
        "portfolio_ids": ("portfolio_id", "portfolio_ids"),
        "vehicle_ids": ("vehicle_id", "vehicle_ids", "fund_id", "fund_ids"),
        "strategy_ids": ("strategy_id", "strategy_ids"),
        "instrument_ids": ("instrument_id", "instrument_ids", "symbol"),
        "jurisdictions": ("jurisdiction", "jurisdictions"),
        "currencies": ("currency", "currencies"),
    }.get(dimension, (dimension,))
    output: set[str] = set()
    for key in singular:
        value = record_scope.get(key)
        if isinstance(value, (list, tuple, set)):
            output.update(str(item).strip() for item in value if str(item).strip())
        elif value is not None and str(value).strip():
            output.add(str(value).strip())
    return output


def _check_scope(
    *,
    request: EvidenceAcquisitionRequest,
    requirement: EvidenceRequirement,
    scope: Mapping[str, Any],
    observed_at: datetime | None,
) -> None:
    # This check remains defensive even when the regular HTTPS contract parser
    # has already validated the response: injected adapters must not bypass the
    # versioned scope vocabulary.
    scope = validate_source_scope(scope, field_name="institutional_source_record.scope")
    for dimension in (
        "entity_ids", "account_ids", "portfolio_ids", "vehicle_ids", "strategy_ids",
        "instrument_ids", "jurisdictions", "currencies",
    ):
        # Request scope and canonical requirement scope are independent constraints.
        # A record must satisfy each non-empty set; unioning them would widen a
        # narrower claim requirement when the two scopes disagree.
        constraints = [
            values for values in (_ids(request.scope, dimension), _ids(requirement.scope, dimension))
            if values
        ]
        if not constraints:
            continue
        returned = _scope_values(scope, dimension)
        if not returned or any(not returned.issubset(allowed) for allowed in constraints):
            raise AuthorizationDenied(
                f"Institutional source record does not prove membership in every requested {dimension} scope"
            )
    time_scope = requirement.time_scope
    if any((time_scope.start, time_scope.end, time_scope.as_of)):
        if observed_at is None:
            raise AuthorizationDenied("Institutional source record has no observed_at timestamp for the requested time scope")
        observed_at = _utc(observed_at)
        if time_scope.start and observed_at < _utc(time_scope.start):
            raise AuthorizationDenied("Institutional source record predates the authorized request time scope")
        if time_scope.end and observed_at > _utc(time_scope.end):
            raise AuthorizationDenied("Institutional source record is later than the authorized request time scope")
        if time_scope.as_of and observed_at > _utc(time_scope.as_of):
            raise AuthorizationDenied("Institutional source record is later than the authorized as-of timestamp")


def _invoke_adapter(adapter: Any, kwargs: dict[str, Any]) -> Any:
    """Call an injected raw-evidence adapter without breaking older test/plugin signatures."""
    import inspect

    target = adapter.adapt_records if callable(getattr(adapter, "adapt_records", None)) else adapter
    try:
        parameters = inspect.signature(target).parameters
    except (TypeError, ValueError):
        return target(**kwargs)
    if any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in parameters.values()):
        return target(**kwargs)
    accepted = {name: value for name, value in kwargs.items() if name in parameters}
    return target(**accepted)


def _check_grant(
    *,
    request: EvidenceAcquisitionRequest,
    route: AcquisitionRoute,
    requirement: EvidenceRequirement,
    grant: AuthorizationGrant,
    now: datetime,
) -> None:
    """Defense-in-depth; orchestration also rechecks grants immediately pre-read."""
    if grant.workspace_id != request.workspace_id or grant.institutional_profile_id != request.institutional_profile_id:
        raise AuthorizationDenied("Institutional acquisition grant belongs to a different workspace/profile")
    if route.authorization_grant_ref != grant.grant_id:
        raise AuthorizationDenied("Institutional acquisition grant differs from the selected route")
    if route.psc_id not in grant.psc_ids and route.source_node_id not in grant.source_node_ids:
        raise AuthorizationDenied("Institutional acquisition grant is not bound to the selected source")
    if request.metadata.get("source_native_only") is True:
        expected_snapshot_hash = str(request.metadata.get("source_capability_snapshot_sha256") or "").strip().lower()
        grant_snapshot_hash = str((grant.metadata or {}).get("iec_source_capability_snapshot_sha256") or "").strip().lower()
        if not expected_snapshot_hash or grant_snapshot_hash != expected_snapshot_hash:
            raise AuthorizationDenied("Institutional source grant does not match the current validated capability snapshot; review and recreate the grant")
    if grant.state.upper() != "ACTIVE" or not grant.read_only:
        raise AuthorizationDenied("Institutional acquisition requires an active read-only grant")
    if grant.revoked_at is not None and now >= _utc(grant.revoked_at):
        raise AuthorizationDenied("Institutional acquisition grant has been revoked")
    if now < _utc(grant.effective_from):
        raise AuthorizationDenied("Institutional acquisition grant is not yet effective")
    if grant.expires_at is not None and now >= _utc(grant.expires_at):
        raise AuthorizationDenied("Institutional acquisition grant has expired")
    if not ({"READ_EVIDENCE", "ACQUIRE_EVIDENCE"} & set(grant.operations)):
        raise AuthorizationDenied("Institutional acquisition grant does not permit evidence reads")
    if requirement.evidence_family not in grant.evidence_families:
        raise AuthorizationDenied("Institutional acquisition evidence family is outside the grant")
    raw_evidence_required = requirement.source_metric_policy != MetricPolicy.SOURCE_METRIC_ACCEPTABLE
    if raw_evidence_required and requirement.record_types and not set(requirement.record_types).issubset(set(grant.record_types)):
        if requirement.metadata.get("source_native_only") is True or not grant.metadata.get("allow_all_record_types", False):
            raise AuthorizationDenied("Institutional acquisition record types exceed the explicit grant")
    allowed_fields = set(grant.fields)
    required_fields = set(requirement.required_fields)
    if requirement.metadata.get("source_native_only") is True:
        required_fields.update(str(value) for value in requirement.metadata.get("authorization_required_fields", ()) if str(value).strip())
    if raw_evidence_required and not required_fields.issubset(allowed_fields):
        raise AuthorizationDenied("Institutional acquisition fields exceed the explicit source-native grant")
    if raw_evidence_required and not requirement.metadata.get("source_native_only") and not set(requirement.required_fields).issubset(allowed_fields) and not grant.metadata.get("allow_all_fields", False):
        raise AuthorizationDenied("Institutional acquisition required fields exceed the grant")
    metric_policy_allows_source_metrics = requirement.source_metric_policy in {
        MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
        MetricPolicy.RAW_AND_SOURCE_METRIC,
    }
    if (
        metric_policy_allows_source_metrics
        and requirement.accepted_source_metric_keys
        and not set(requirement.accepted_source_metric_keys).issubset(set(grant.source_metric_keys))
        and (requirement.metadata.get("source_native_only") is True or not grant.metadata.get("allow_all_source_metrics", False))
    ):
        raise AuthorizationDenied("Institutional source metric keys exceed the explicit grant")
    if grant.license_reference and grant.license_state.upper() not in {"ACTIVE", "VALID"}:
        raise AuthorizationDenied("Institutional source license is not active")


def _parse_source_metric(
    item: Mapping[str, Any], *, workspace_id: int, institutional_profile_id: str,
    psc_id: str, system_key: str, system_name: str,
    route: AcquisitionRoute, requirement: EvidenceRequirement,
    source_environment: str = "UNKNOWN", source_environment_label: str | None = None,
) -> SourceMetric:
    metric_key = str(item["metric_key"]).strip()
    source_metric_id = item.get("source_metric_id")
    metric_basis_value = str(item.get("input_basis") or "UNKNOWN").strip().upper()
    unknown_input_basis = False
    try:
        basis = MetricInputBasis(metric_basis_value)
    except ValueError:
        # Preserve an unfamiliar source-declared basis in source_native_payload.
        # Register the metric with UNKNOWN semantic basis plus a visible limitation
        # rather than discarding a valid source-reported value or guessing its meaning.
        basis = MetricInputBasis.UNKNOWN
        unknown_input_basis = True
    reported_at = item.get("reported_at")
    period_start = item.get("period_start")
    period_end = item.get("period_end")
    for name, value in (("reported_at", reported_at), ("period_start", period_start), ("period_end", period_end)):
        if value is not None and not isinstance(value, datetime):
            raise ContractValidationError(f"Validated source metric {name} was not normalized to datetime")
    producer = item.get("producer")
    limitations = list(item.get("limitations") or ())
    if unknown_input_basis:
        limitations.append("SOURCE_INPUT_BASIS_UNRECOGNIZED; ORIGINAL_RETAINED_IN_SOURCE_NATIVE_PAYLOAD")
    if not producer:
        producer = system_name
        limitations.append("SOURCE_PRODUCER_NOT_EXPLICITLY_REPORTED")
    if item.get("value") is None:
        limitations.append("SOURCE_REPORTED_VALUE_EXPLICIT_NULL")
    source_input_refs = tuple(item.get("source_input_refs") or ())
    proof_profile_id = requirement.source_profile_id
    proof_profile_version = requirement.source_evidence_profile_version
    proof_schema_version = requirement.source_schema_version
    proof_adapter_ref = requirement.source_adapter_ref
    proof_group_id = requirement.proof_alternative_group_id
    proof_alternative_id = requirement.proof_alternative_id
    proof_alternative_contract = requirement.metadata.get("proof_alternative_contract")
    proof_alternative_registry_contracts = tuple(
        requirement.metadata.get("proof_alternative_registry_contracts") or ()
    )
    proof_contract_payload = None
    if proof_alternative_id is not None:
        from app.services.claim_operations_v2.proof_alternative_registry import ProofAlternative
        try:
            proof_contract = ProofAlternative.from_payload(proof_alternative_contract or {})
        except Exception as exc:
            raise ContractValidationError("Institutional source metric proof contract is missing or invalid") from exc
        if (
            proof_contract.alternative_id != proof_alternative_id
            or proof_contract.group_id != proof_group_id
            or proof_contract.source_profile_id != proof_profile_id
            or proof_contract.source_evidence_profile_version != proof_profile_version
            or proof_contract.source_schema_version != proof_schema_version
            or proof_contract.source_adapter_ref != proof_adapter_ref
        ):
            raise ContractValidationError("Institutional source metric proof contract does not match its selected mapping")
        proof_contract_payload = proof_contract.to_payload()
        if str(item.get("source_schema_version") or "") != str(proof_schema_version):
            raise ContractValidationError(
                "Institutional source metric schema version does not match the approved proof alternative"
            )
        if route.adapter_ref != proof_adapter_ref:
            raise ContractValidationError(
                "Institutional source metric route adapter does not match the approved proof alternative"
            )
    if source_input_refs:
        limitations.append("SOURCE_INPUT_REFERENCES_RETAINED_AS_SOURCE_NATIVE_UNTIL_CANONICAL_RESOLUTION")
    metric_material = {
        "workspace_id": workspace_id,
        "institutional_profile_id": institutional_profile_id,
        "psc_id": psc_id,
        # Connection ID is provenance, not the identity of the source observation.
        # Keep it on the route/registered metadata, not in the stable metric ID.
        "system_key": system_key,
        # Canonical environment belongs to source-observation identity. The raw
        # label is display/provenance metadata and may change without creating a
        # duplicate metric observation.
        "source_environment": source_environment,
        "metric_key": metric_key,
        "source_metric_id": source_metric_id,
        "source_profile_id": proof_profile_id,
        "source_evidence_profile_version": proof_profile_version,
        "source_schema_version": proof_schema_version,
        "source_adapter_ref": proof_adapter_ref,
        "proof_alternative_group_id": proof_group_id,
        "proof_alternative_id": proof_alternative_id,
        "value": item.get("value"),
        "unit": item.get("unit"),
        "currency": item.get("currency"),
        "period_start": _iso(period_start),
        "period_end": _iso(period_end),
        "granularity": item.get("granularity"),
        "producer": producer,
        "producer_version": item.get("producer_version"),
        "methodology_name": item.get("methodology_name"),
        "methodology_version": item.get("methodology_version"),
        "methodology_reference": item.get("methodology_reference"),
        "metric_definition_id": item.get("metric_definition_id"),
        "period_semantics": item.get("period_semantics"),
        "quantity_dimension": item.get("quantity_dimension"),
        "input_basis": basis.value,
        "source_input_refs": [serialize_source_input_reference(ref) for ref in source_input_refs],
        "reported_at": _iso(reported_at),
        "scope": dict(item.get("scope") or {}),
        "precision": item.get("precision"),
        "limitations": limitations,
    }
    metric_payload_hash = hashlib.sha256(
        json.dumps(metric_material, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    digest = metric_payload_hash
    return SourceMetric(
        metric_id=f"source-metric:{psc_id}:{digest}",
        metric_key=metric_key,
        value=item.get("value"),
        unit=item.get("unit"),
        currency=item.get("currency"),
        period_start=period_start,
        period_end=period_end,
        granularity=item.get("granularity"),
        producer=str(producer),
        producer_version=item.get("producer_version"),
        source_metric_id=str(source_metric_id).strip() if source_metric_id else None,
        methodology_name=item.get("methodology_name"),
        methodology_version=item.get("methodology_version"),
        methodology_reference=item.get("methodology_reference"),
        metric_definition_id=item.get("metric_definition_id"),
        period_semantics=item.get("period_semantics"),
        quantity_dimension=item.get("quantity_dimension"),
        input_basis=basis,
        # The source's input_evidence_refs are native source references, not TTL
        # canonical IDs. The registration bridge receives a source-ID -> canonical
        # Registry lineage map and can resolve these without mislabelling origins.
        input_evidence_refs=(),
        reported_at=reported_at,
        scope=dict(item.get("scope") or {}),
        precision=item.get("precision"),
        limitations=tuple(limitations),
        provenance_ref=f"iec-route:{route.route_id}",
        source_input_refs=source_input_refs,
        source_schema_version=str(item.get("source_schema_version") or "") or None,
        source_system_id=system_key,
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_profile_id=proof_profile_id,
        source_evidence_profile_version=proof_profile_version,
        source_adapter_ref=proof_adapter_ref,
        proof_alternative_group_id=proof_group_id,
        proof_alternative_id=proof_alternative_id,
        source_native_payload_hash=metric_payload_hash,
        proof_integrity_valid=True,
        proof_alternative_contract=proof_contract_payload,
        proof_alternative_registry_contracts=proof_alternative_registry_contracts,
        source_native_payload=dict(item.get("source_native_payload") or {}),
        source_environment=source_environment,
        source_environment_label=source_environment_label,
    )


class InstitutionalSourceAcquisitionHandler:
    """Callable handler for one institution-owned HTTP(S) JSON API connection.

    ``connection_resolver`` must return the persisted connection belonging to
    the exact workspace/profile/connection. ``raw_evidence_adapter`` must map
    source-native records to existing TTL RawEvidence objects (with source payload,
    workspace and PSC preserved). ``source_metric_registry`` is intentionally not
    accepted here; metric registration belongs to the shared registration port.
    """

    ADAPTER_REF = INSTITUTIONAL_SOURCE_ADAPTER_REF

    def __init__(
        self,
        *,
        connection_resolver: Callable[[int, str, str], Any],
        raw_evidence_adapter: Any,
        acquire_fn: Callable[..., ValidatedInstitutionalAcquisition] = acquire_institutional_evidence,
        clock: Callable[[], datetime] = utc_now,
        max_connection_test_age_seconds: int | None = None,
        provider_dispatch_session_factory: Callable[[], Any] | None = None,
        provider_dispatch_metering_exempt: bool = False,
    ) -> None:
        if not callable(connection_resolver):
            raise TypeError("connection_resolver must be callable")
        if raw_evidence_adapter is not None and not (
            callable(getattr(raw_evidence_adapter, "adapt_records", None)) or callable(raw_evidence_adapter)
        ):
            raise TypeError("raw_evidence_adapter must expose adapt_records(...) or be callable")
        if max_connection_test_age_seconds is not None and (
            isinstance(max_connection_test_age_seconds, bool)
            or not isinstance(max_connection_test_age_seconds, int)
            or max_connection_test_age_seconds < 1
        ):
            raise ValueError("max_connection_test_age_seconds must be a positive integer when supplied")
        self.connection_resolver = connection_resolver
        self.raw_evidence_adapter = raw_evidence_adapter
        self.acquire_fn = acquire_fn
        self.clock = clock if clock is not None else utc_now
        self.max_connection_test_age_seconds = max_connection_test_age_seconds
        if provider_dispatch_session_factory is not None and not callable(provider_dispatch_session_factory):
            raise TypeError("provider_dispatch_session_factory must be callable")
        self.provider_dispatch_session_factory = provider_dispatch_session_factory
        if not isinstance(provider_dispatch_metering_exempt, bool):
            raise TypeError("provider_dispatch_metering_exempt must be a boolean")
        self.provider_dispatch_metering_exempt = provider_dispatch_metering_exempt

    def __call__(
        self,
        request: EvidenceAcquisitionRequest,
        route: AcquisitionRoute,
        grant: AuthorizationGrant,
        *,
        page_context: InstitutionalAcquisitionPageContext | None = None,
    ) -> EngineAcquisitionPayload:
        started_at = self.clock()
        if request.purpose not in _ALLOWED_PURPOSES:
            raise ContractValidationError("Institutional source acquisition is not valid for this request purpose")
        if route.dispatch_family != AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER:
            raise ContractValidationError("Institutional source handler received a non-institutional dispatch route")
        if route.adapter_ref != self.ADAPTER_REF:
            raise ContractValidationError("Institutional source handler received an unsupported adapter_ref")
        if route.workspace_id != request.workspace_id or route.request_id != request.request_id:
            raise AuthorizationDenied("Institutional source route does not match the request scope")
        if route.institutional_profile_id != request.institutional_profile_id:
            raise AuthorizationDenied("Institutional source route does not match the requested profile")
        requirement_matches = [item for item in request.requirements if item.requirement_id == route.requirement_id]
        if len(requirement_matches) != 1:
            raise ContractValidationError("Institutional source route must resolve to one request requirement")
        requirement = requirement_matches[0]
        now = self.clock()
        _check_grant(request=request, route=route, requirement=requirement, grant=grant, now=now)

        connection_id = route.connection_id
        if not connection_id:
            raise AuthorizationDenied("Institutional source route is missing its exact connection id")
        connection = self.connection_resolver(request.workspace_id, request.institutional_profile_id, connection_id)
        if connection is None:
            raise AuthorizationDenied("Institutional source connection is not present in the requested workspace/profile")
        def get(name: str, default=None):
            return connection.get(name, default) if isinstance(connection, Mapping) else getattr(connection, name, default)
        if int(get("workspace_id", 0) or 0) != request.workspace_id:
            raise AuthorizationDenied("Institutional source connection belongs to another workspace")
        if str(get("institutional_profile_id", "")) != request.institutional_profile_id:
            raise AuthorizationDenied("Institutional source connection belongs to another profile")
        if str(get("system_connection_id", "")) != connection_id:
            raise AuthorizationDenied("Resolved institutional connection differs from the selected route")
        if str(get("source_node_id", "")) != route.source_node_id or str(get("psc_id", "")) != route.psc_id:
            raise AuthorizationDenied("Institutional connection PSC/topology binding differs from the selected route")
        connection_state = str(get("state", "")).upper()
        test_at = get("last_test_at")
        test_error = get("last_error_code")
        try:
            test_status = int(get("last_http_status"))
        except (TypeError, ValueError):
            test_status = None
        has_successful_test_proof = (
            test_at is not None
            and test_status is not None
            and 200 <= test_status < 300
            and not test_error
        )
        if self.max_connection_test_age_seconds is not None:
            ensure_connection_test_proof_fresh(
                connection,
                now=now,
                max_age_seconds=self.max_connection_test_age_seconds,
            )
        # Discovery changes the persisted state to CAPABILITIES_DISCOVERED. This
        # state is acquisition-eligible only while the successful connection-test
        # proof is still present; discovery alone must never imply health.
        healthy_state = connection_state in {"HEALTHY", "ACTIVE", "READY"}
        discovered_with_health = (
            connection_state == "CAPABILITIES_DISCOVERED" and has_successful_test_proof
        )
        if connection_state == "CAPABILITIES_DISCOVERED" and not has_successful_test_proof:
            raise AuthorizationDenied("Institutional source capability discovery lacks a successful persisted connection-test result")
        if not healthy_state and not discovered_with_health:
            raise AuthorizationDenied("Institutional source connection is not in an acquisition-eligible health state")
        if str(get("auth_mode", "NONE")).upper() not in {"NONE", "BEARER_ENV_REF"}:
            raise ContractValidationError("Institutional source connection uses an unsupported authentication mode")
        source_environment, source_environment_label = normalize_source_environment(get("environment"))
        # The connection row is the freshest persisted source deployment context.
        # Recheck here after resolving it and before any evidence HTTP read, so a
        # stale planned route cannot bypass the canonical claim environment scope.
        planned_environment = route.metadata.get("institutional_source_environment")
        if planned_environment is not None and planned_environment != source_environment:
            raise AuthorizationDenied(
                "Persisted institutional connection environment changed after route planning; replan before acquisition"
            )
        if request.source_environment_scope is not None and not request.source_environment_scope.allows(source_environment):
            raise AuthorizationDenied(
                "Institutional source deployment environment is outside the canonical claim scope"
            )

        requested_types = tuple(route.requested_record_types)
        record_types = {str(value).strip().upper() for value in requested_types}
        requested_fields = tuple(route.requested_fields)
        requested_metric_keys = tuple(route.requested_metric_keys)
        raw_evidence_requested = requirement.source_metric_policy != MetricPolicy.SOURCE_METRIC_ACCEPTABLE
        expected_record_types = tuple(requirement.record_types) if raw_evidence_requested else ()
        if set(requested_types) != set(expected_record_types):
            raise ContractValidationError("Institutional route record types differ from the canonical requirement")
        if raw_evidence_requested and not set(requirement.required_fields).issubset(set(requested_fields)):
            raise ContractValidationError("Institutional route omits required fields")
        if not set(requested_fields).issubset(set(requirement.required_fields) | set(requirement.optional_fields)):
            raise ContractValidationError("Institutional route requests fields outside the canonical requirement")
        expected_metric_keys = (
            tuple(requirement.accepted_source_metric_keys)
            if requirement.source_metric_policy in {
                MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
                MetricPolicy.RAW_AND_SOURCE_METRIC,
            }
            else ()
        )
        if set(requested_metric_keys) != set(expected_metric_keys):
            raise ContractValidationError("Institutional route metric keys differ from the canonical requirement")
        if route.requested_time_scope != requirement.time_scope:
            raise ContractValidationError("Institutional route time scope differs from the canonical requirement")

        request_payload = {
            "contract": "TTL_UNIVERSAL_EVIDENCE_CONTRACT",
            "contract_version": SOURCE_UCS_CONTRACT_VERSION,
            "request_id": request.request_id,
            "correlation_id": request.correlation_id,
            "idempotency_key": request.idempotency_key,
            "purpose": request.purpose.value,
            "workspace_ref": str(request.workspace_id),
            "institutional_profile_ref": request.institutional_profile_id,
            "claim_ref": request.claim_ref,
            "requirement_profile_ref": request.requirement_profile_ref,
            "requirement_profile_version": request.requirement_profile_version,
            "authorization_grant_ref": grant.grant_id,
            "route_ref": route.route_id,
            "source_node_ref": route.source_node_id,
            "psc_ref": route.psc_id,
            "requirement": {
                "requirement_id": requirement.requirement_id,
                "pillar_refs": [str(getattr(item, "value", item)) for item in requirement.pillar_refs],
                "claim_family": requirement.claim_family,
                "evidence_family": requirement.evidence_family,
                "record_types": list(requested_types),
                "fields": list(requested_fields),
                "source_metric_keys": list(requested_metric_keys),
                "evidence_role": requirement.evidence_role,
            },
            "scope": {
                "request": {
                    "entity_ids": list(request.scope.entity_ids), "account_ids": list(request.scope.account_ids),
                    "portfolio_ids": list(request.scope.portfolio_ids), "vehicle_ids": list(request.scope.vehicle_ids),
                    "strategy_ids": list(request.scope.strategy_ids), "instrument_ids": list(request.scope.instrument_ids),
                    "jurisdictions": list(request.scope.jurisdictions), "currencies": list(request.scope.currencies),
                },
                "requirement": {
                    "entity_ids": list(requirement.scope.entity_ids), "account_ids": list(requirement.scope.account_ids),
                    "portfolio_ids": list(requirement.scope.portfolio_ids), "vehicle_ids": list(requirement.scope.vehicle_ids),
                    "strategy_ids": list(requirement.scope.strategy_ids), "instrument_ids": list(requirement.scope.instrument_ids),
                    "jurisdictions": list(requirement.scope.jurisdictions), "currencies": list(requirement.scope.currencies),
                },
            },
            "time_scope": {
                "start": _iso(requirement.time_scope.start), "end": _iso(requirement.time_scope.end),
                "as_of": _iso(requirement.time_scope.as_of),
            },
            "allow_partial_results": request.allow_partial_results,
            "cursor": page_context.cursor if page_context is not None else None,
        }
        page_idempotency_key = request.idempotency_key
        if page_context is not None:
            page_idempotency_key = _derive_source_page_idempotency_key(
                request_idempotency_key=request.idempotency_key,
                requirement_id=requirement.requirement_id,
                page_number=page_context.page_number,
                cursor=page_context.cursor,
            )
            request_payload["idempotency_key"] = page_idempotency_key
        dispatch_lifecycle = None
        try:
            source_call_perf_started = time.perf_counter()
            saved_capabilities = get("discovered_capabilities_json")
            if not isinstance(saved_capabilities, Mapping) or not saved_capabilities:
                saved_capabilities = get("discovered_capabilities")
            remote_system_id = (
                saved_capabilities.get("system_id")
                if isinstance(saved_capabilities, Mapping) else None
            )
            if not isinstance(remote_system_id, str) or not remote_system_id.strip():
                raise InstitutionalApiContractError(
                    "A successful discovery with a pinned API-declared system_id is required before acquisition."
                )
            dispatch_callbacks = {}
            if self.provider_dispatch_session_factory is not None and not self.provider_dispatch_metering_exempt:
                dispatch_lifecycle = ProviderDispatchLifecycle(self.provider_dispatch_session_factory)
                page_number = page_context.page_number if page_context is not None else 1
                system_key = str(get("system_key") or connection_id).strip()
                provider_key = "institutional_source_" + hashlib.sha256(
                    f"{request.workspace_id}:{system_key}".encode("utf-8")
                ).hexdigest()[:24]
                operation_key = (
                    "iec.claim_acquisition.create" if request.claim_ref
                    else "iec.general_acquisition.create"
                )
                dispatch_lifecycle.prepare(
                    workspace_id=request.workspace_id,
                    provider_key=provider_key,
                    idempotency_key=page_idempotency_key,
                    payload_sha256=acquisition_request_sha256(request_payload),
                    source_reference=connection_id,
                    operation_key=operation_key,
                    dispatch_metadata={
                        "adapter_ref": self.ADAPTER_REF,
                        "request_id": request.request_id,
                        "route_id": route.route_id,
                        "profile_id": request.institutional_profile_id,
                        "source_node_id": route.source_node_id,
                        "psc_id": route.psc_id,
                        "page_number": page_number,
                    },
                    attempt_metadata={
                        "adapter_ref": self.ADAPTER_REF,
                        "transport": "https_json",
                        "method": "POST",
                        "page_number": page_number,
                    },
                )
                dispatch_callbacks = {
                    "on_dispatch_started": dispatch_lifecycle.mark_dispatch_started,
                    "on_response_received": dispatch_lifecycle.mark_provider_response,
                }
            source_result = self.acquire_fn(
                str(get("base_url")), str(get("acquisition_path")),
                system_id=remote_system_id.strip(),
                expected_schema_version=get("expected_schema_version"),
                auth_mode=str(get("auth_mode", "NONE")),
                credential_reference=get("credential_reference"),
                request_payload=request_payload,
                requested_record_types=requested_types,
                requested_fields=requested_fields,
                requested_metric_keys=requested_metric_keys,
                idempotency_key=page_idempotency_key,
                required_fields=tuple(requirement.required_fields) if raw_evidence_requested else (),
                **dispatch_callbacks,
            )
            perf_logger.info(
                "TTL_PERF event=source_fetch_complete request_id=%s route_id=%s page_number=%s elapsed_ms=%.3f source_record_count=%d source_metric_count=%d response_bytes=%s",
                request.request_id, route.route_id,
                page_context.page_number if page_context is not None else 1,
                (time.perf_counter() - source_call_perf_started) * 1000.0,
                len(source_result.records or ()), len(source_result.source_metrics or ()),
                getattr(source_result, "response_bytes", 0),
            )
        except AuthorizationDenied as exc:
            if dispatch_lifecycle is not None:
                try:
                    dispatch_lifecycle.handle_transport_exception(exc)
                except Exception as lifecycle_exc:
                    perf_logger.warning(
                        "IEC_PROVIDER_DISPATCH_SETTLEMENT_FAILED request_id=%s route_id=%s error_type=%s",
                        request.request_id, route.route_id, type(lifecycle_exc).__name__,
                    )
            perf_logger.warning(
                "TTL_PERF event=source_fetch_rejected request_id=%s route_id=%s page_number=%s elapsed_ms=%.3f error_type=%s",
                request.request_id, route.route_id,
                page_context.page_number if page_context is not None else 1,
                (time.perf_counter() - source_call_perf_started) * 1000.0, type(exc).__name__,
            )
            raise
        except InstitutionalApiContractError as exc:
            if dispatch_lifecycle is not None:
                try:
                    dispatch_lifecycle.handle_transport_exception(exc)
                except Exception as lifecycle_exc:
                    perf_logger.warning(
                        "IEC_PROVIDER_DISPATCH_SETTLEMENT_FAILED request_id=%s route_id=%s error_type=%s",
                        request.request_id, route.route_id, type(lifecycle_exc).__name__,
                    )
            perf_logger.warning(
                "TTL_PERF event=source_fetch_failed request_id=%s route_id=%s page_number=%s elapsed_ms=%.3f error_type=%s http_status=%s",
                request.request_id, route.route_id,
                page_context.page_number if page_context is not None else 1,
                (time.perf_counter() - source_call_perf_started) * 1000.0, type(exc).__name__, exc.http_status,
            )
            return EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.TIMED_OUT if "timed out" in str(exc).lower() else TransportOutcome.FAILED,
                availability_state="EXTRACTION_FAILED",
                requested_scope={"scope": request_payload["scope"], "time_scope": request_payload["time_scope"]},
                returned_scope={},
                registration_payload=None,
                errors=({
                    "stage": "INSTITUTIONAL_SOURCE_ACQUISITION",
                    "reason": exc.source_error_code or "SOURCE_CONTRACT_OR_TRANSPORT_FAILED",
                    "source_error_code": exc.source_error_code,
                    "error_type": type(exc).__name__,
                    "http_status": exc.http_status,
                },),
                limitations=("INSTITUTIONAL_SOURCE_ACQUISITION_FAILED",),
                started_at=started_at,
                completed_at=self.clock(),
                metadata={"adapter_ref": self.ADAPTER_REF, "source_record_count": 0, "source_metric_count": 0},
            )
        except Exception as exc:
            if dispatch_lifecycle is not None:
                try:
                    dispatch_lifecycle.handle_transport_exception(exc)
                except Exception as lifecycle_exc:
                    perf_logger.warning(
                        "IEC_PROVIDER_DISPATCH_SETTLEMENT_FAILED request_id=%s route_id=%s error_type=%s",
                        request.request_id, route.route_id, type(lifecycle_exc).__name__,
                    )
            # Avoid source exception text in public results or durable events.
            perf_logger.warning(
                "TTL_PERF event=source_fetch_failed request_id=%s route_id=%s page_number=%s elapsed_ms=%.3f error_type=%s",
                request.request_id, route.route_id,
                page_context.page_number if page_context is not None else 1,
                (time.perf_counter() - source_call_perf_started) * 1000.0, type(exc).__name__,
            )
            return EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.FAILED,
                availability_state="EXTRACTION_FAILED",
                requested_scope={"scope": request_payload["scope"], "time_scope": request_payload["time_scope"]},
                returned_scope={},
                registration_payload=None,
                errors=({"stage": "INSTITUTIONAL_SOURCE_ACQUISITION", "reason": "ADAPTER_FAILED", "error_type": type(exc).__name__},),
                limitations=("INSTITUTIONAL_SOURCE_ACQUISITION_FAILED",),
                started_at=started_at,
                completed_at=self.clock(),
                metadata={"adapter_ref": self.ADAPTER_REF, "source_record_count": 0, "source_metric_count": 0},
            )

        handler_transform_perf_started = time.perf_counter()
        records = tuple(source_result.records)
        metric_parse_perf_started = time.perf_counter()
        source_metrics = tuple(
            _parse_source_metric(
                {**item, "source_schema_version": source_result.schema_version},
                workspace_id=request.workspace_id,
                institutional_profile_id=request.institutional_profile_id,
                psc_id=route.psc_id,
                system_key=str(get("system_key")),
                system_name=str(get("system_name")),
                route=route,
                requirement=requirement,
                source_environment=source_environment,
                source_environment_label=source_environment_label,
            )
            for item in source_result.source_metrics
        )
        perf_logger.info(
            "TTL_PERF event=source_metric_parse_complete request_id=%s route_id=%s elapsed_ms=%.3f source_metric_count=%d",
            request.request_id, route.route_id,
            (time.perf_counter() - metric_parse_perf_started) * 1000.0, len(source_metrics),
        )
        if records and self.raw_evidence_adapter is None:
            return EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.FAILED,
                availability_state="EXTRACTION_FAILED",
                requested_scope={"scope": request_payload["scope"], "time_scope": request_payload["time_scope"]},
                returned_scope={},
                registration_payload=None,
                source_metrics=(),
                errors=({"stage": "INSTITUTIONAL_RAW_EVIDENCE_ADAPTER", "reason": "RAW_EVIDENCE_TRANSLATOR_NOT_CONFIGURED"},),
                limitations=("RAW_SOURCE_RECORDS_NOT_PRESERVED_OR_REGISTERED",),
                started_at=started_at,
                completed_at=self.clock(),
                metadata={"adapter_ref": self.ADAPTER_REF, "source_record_count": len(records), "source_metric_count": len(source_metrics)},
            )

        for record in records:
            _check_scope(request=request, requirement=requirement, scope=record["scope"], observed_at=record["observed_at"])
        # Source metric scope and temporal basis receive the same claim-scope checks.
        for metric in source_metrics:
            _check_scope(
                request=request, requirement=requirement, scope=metric.scope,
                observed_at=metric.period_end or metric.reported_at or metric.period_start,
            )
            if requirement.time_scope.start and metric.period_start and metric.period_start < _utc(requirement.time_scope.start):
                raise AuthorizationDenied("Institutional source metric period begins before the requested time scope")
            if requirement.time_scope.end and metric.period_end and metric.period_end > _utc(requirement.time_scope.end):
                raise AuthorizationDenied("Institutional source metric period ends after the requested time scope")

        raw_evidence: tuple[Any, ...] = ()
        if records:
            adapter = self.raw_evidence_adapter
            raw_adapter_perf_started = time.perf_counter()
            adapted = _invoke_adapter(adapter, {
                "records": records,
                "workspace_id": request.workspace_id,
                "institutional_profile_id": request.institutional_profile_id,
                "source_node_id": route.source_node_id,
                "psc_id": route.psc_id,
                "connection_id": connection_id,
                "source_system_id": source_result.system_id,
                "source_schema_version": source_result.schema_version,
                "acquired_at": self.clock(),
                "source_environment": source_environment,
                "source_environment_label": source_environment_label,
                "source_native_family": requirement.evidence_family if requirement.metadata.get("source_native_only") is True else None,
                "semantic_mapping_status": requirement.metadata.get("semantic_mapping_status"),
                "capability_snapshot_sha256": requirement.metadata.get("capability_snapshot_sha256"),
                "source_profile_id": requirement.source_profile_id,
                "source_evidence_profile_version": requirement.source_evidence_profile_version,
                "source_adapter_ref": requirement.source_adapter_ref,
                "proof_alternative_group_id": requirement.proof_alternative_group_id,
                "proof_alternative_id": requirement.proof_alternative_id,
                "proof_alternative_contract": requirement.metadata.get("proof_alternative_contract"),
                "proof_alternative_registry_contracts": requirement.metadata.get("proof_alternative_registry_contracts", ()),
            })
            perf_logger.info(
                "TTL_PERF event=raw_evidence_adapter_complete request_id=%s route_id=%s elapsed_ms=%.3f source_record_count=%d adapted_evidence_count=%s",
                request.request_id, route.route_id,
                (time.perf_counter() - raw_adapter_perf_started) * 1000.0, len(records),
                len(adapted) if isinstance(adapted, (tuple, list)) else -1,
            )
            if not isinstance(adapted, (tuple, list)) or len(adapted) != len(records):
                raise ContractValidationError("Institutional RawEvidence adapter must return one RawEvidence object per source record")
            raw_evidence = tuple(adapted)
            # Index the validated native records once. The former implementation
            # rebuilt native_record_ids and searched the entire records tuple for
            # every adapted object, making this validation O(records^2).
            records_by_native_pair: dict[tuple[str, str], Mapping[str, Any]] = {}
            native_record_ids_by_type: dict[str, set[str]] = {}
            for source_record in records:
                source_type_value = source_record.get("record_type")
                source_id_value = source_record.get("source_record_id")
                source_type = str(source_record.get("record_type", "")).upper()
                source_id = str(source_record.get("source_record_id"))
                native_record_ids_by_type.setdefault(source_type, set()).add(source_id)
                # Preserve the previous exact-match contract for the final native
                # record lookup: record_type must equal the adapter's normalized
                # type exactly, and source_record_id must already be a string
                # equal to the adapter's native ID. Do not make malformed or
                # differently-cased source records eligible as a side effect of
                # this performance index.
                if isinstance(source_type_value, str) and isinstance(source_id_value, str):
                    records_by_native_pair.setdefault(
                        (source_type_value, source_id_value), source_record,
                    )

            seen_native_pairs: set[tuple[str, str]] = set()
            for evidence in raw_evidence:
                actual_workspace = getattr(getattr(getattr(evidence, "metadata", None), "workspace", None), "workspace_id", None)
                custom_fields = getattr(evidence, "custom_fields", None) or {}
                actual_psc = custom_fields.get("provider_source_context_id")
                evidence_type = str(getattr(getattr(evidence, "evidence_type", None), "value", getattr(evidence, "evidence_type", ""))).upper()
                evidence_hash = getattr(evidence, "evidence_hash", None)
                if actual_workspace != request.workspace_id or actual_psc != route.psc_id:
                    raise AuthorizationDenied("Institutional RawEvidence adapter returned evidence outside the selected workspace/PSC")
                # Native source record types are not UEA EvidenceType enum values.
                # UEA uses a stable canonical transport class; the native type is
                # independently checked against the selected route below.
                if evidence_type != "INSTITUTIONAL_SOURCE_RECORD":
                    raise ContractValidationError("Institutional RawEvidence adapter must use the canonical INSTITUTIONAL_SOURCE_RECORD transport type")
                if not isinstance(evidence_hash, str) or len(evidence_hash) != 64 or any(ch not in "0123456789abcdefABCDEF" for ch in evidence_hash):
                    raise ContractValidationError("Institutional RawEvidence adapter returned a record without a SHA-256 evidence hash")
                native_record_id = custom_fields.get("institutional_source_record_id")
                native_record_type = str(custom_fields.get("institutional_source_record_type", "")).upper()
                if native_record_type not in record_types:
                    raise ContractValidationError("Institutional RawEvidence adapter changed the native source record type")
                native_record_ids = native_record_ids_by_type.get(native_record_type, set())
                native_payload = custom_fields.get("institutional_source_raw_payload")
                native_schema = custom_fields.get("institutional_source_schema_version")
                if not native_record_id or str(native_record_id) not in native_record_ids:
                    raise ContractValidationError("Institutional RawEvidence adapter must preserve the source-native record ID")
                matching_record = records_by_native_pair.get((native_record_type, str(native_record_id)))
                native_pair = (native_record_type, str(native_record_id))
                if matching_record is None:
                    raise ContractValidationError("Institutional RawEvidence adapter must preserve the source-native record type")
                if native_pair in seen_native_pairs:
                    raise ContractValidationError("Institutional RawEvidence adapter returned a duplicate source-native record")
                seen_native_pairs.add(native_pair)
                if native_payload != matching_record["raw_payload"]:
                    raise ContractValidationError("Institutional RawEvidence adapter must preserve the recoverable source-native payload")
                if str(native_schema or "") != source_result.schema_version:
                    raise ContractValidationError("Institutional RawEvidence adapter must preserve the source schema version")
                if requirement.proof_alternative_id is not None:
                    expected_lineage = {
                        "source_profile_id": requirement.source_profile_id,
                        "source_evidence_profile_version": requirement.source_evidence_profile_version,
                        "source_adapter_ref": requirement.source_adapter_ref,
                        "proof_alternative_group_id": requirement.proof_alternative_group_id,
                        "proof_alternative_id": requirement.proof_alternative_id,
                    }
                    if source_result.schema_version != requirement.source_schema_version:
                        raise ContractValidationError(
                            "Institutional source response schema does not match the approved proof alternative"
                        )
                    if route.adapter_ref != requirement.source_adapter_ref:
                        raise ContractValidationError(
                            "Institutional acquisition route does not match the approved proof adapter"
                        )
                    for key, expected_value in expected_lineage.items():
                        if custom_fields.get(key) != expected_value:
                            raise ContractValidationError(
                                f"Institutional RawEvidence adapter did not preserve approved proof lineage field: {key}"
                            )
                if str(custom_fields.get("institutional_source_connection_id", "")) != connection_id:
                    raise ContractValidationError("Institutional RawEvidence adapter must preserve the institutional connection reference")
            if seen_native_pairs != {(item["record_type"], item["source_record_id"]) for item in records}:
                raise ContractValidationError("Institutional RawEvidence adapter did not preserve every source-native record exactly once")

        complete = source_result.coverage.get("complete", False) and source_result.coverage.get("pagination_complete", source_result.next_cursor is None)
        transport_outcome = TransportOutcome.SUCCEEDED if complete else TransportOutcome.PARTIAL
        availability_state = "AVAILABLE" if records or source_metrics else "NOT_OBSERVED"
        limitations = list(source_result.coverage.get("limitations") or ())
        if not complete:
            limitations.append("INSTITUTIONAL_SOURCE_RESULT_PARTIAL_OR_PAGINATION_INCOMPLETE")
        if source_result.next_cursor and "SOURCE_CURSOR_REMAINS_FOR_SUBSEQUENT_BOUNDED_PAGE" not in limitations:
            limitations.append("SOURCE_CURSOR_REMAINS_FOR_SUBSEQUENT_BOUNDED_PAGE")
        missing_required_field_names = sorted({
            field_name
            for record in records
            for field_name in (record.get("missing_required_fields") or ())
        })
        if missing_required_field_names:
            limitations.append("SOURCE_RECORDS_MISSING_REQUIRED_FIELDS")
        reported_start = source_result.coverage.get("returned_period_start")
        reported_end = source_result.coverage.get("returned_period_end")
        returned_time_scope = TimeScope(start=reported_start, end=reported_end)
        returned_scope = {
            "source_system_id": source_result.system_id,
            "schema_version": source_result.schema_version,
            "scope": request_payload["scope"],
            "coverage": {
                key: value for key, value in source_result.coverage.items()
                if key not in {"returned_period_start", "returned_period_end"}
            },
        }
        provenance = tuple(
            EvidenceProvenance(
                provenance_id="iec-provenance:" + hashlib.sha256(f"{route.route_id}|{record['record_type']}|{record['source_record_id']}".encode()).hexdigest(),
                workspace_id=request.workspace_id,
                institutional_profile_id=request.institutional_profile_id,
                source_node_id=route.source_node_id,
                psc_id=route.psc_id,
                connection_id=connection_id,
                request_id=request.request_id,
                run_id=f"iec-run:{request.request_id}",
                route_id=route.route_id,
                engine_name=None,
                adapter_ref=route.adapter_ref,
                authorization_grant_ref=grant.grant_id,
                source_observed_at=record["observed_at"],
                acquired_at=self.clock(),
                source_authority_basis=None,
                source_independence_anchor=route.psc_id,
                dependency_anchor=str(get("system_key")),
                source_native_metadata={
                    "system_id": source_result.system_id,
                    "schema_version": source_result.schema_version,
                    "source_record_id": record["source_record_id"],
                    "record_type": record["record_type"],
                    "dispatch_family": AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER.value,
                },
                limitations=tuple(limitations),
                dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
            )
            for record in records
        ) + tuple(
            EvidenceProvenance(
                provenance_id="iec-provenance:" + hashlib.sha256(f"{route.route_id}|METRIC|{metric.metric_id}".encode()).hexdigest(),
                workspace_id=request.workspace_id,
                institutional_profile_id=request.institutional_profile_id,
                source_node_id=route.source_node_id,
                psc_id=route.psc_id,
                connection_id=connection_id,
                request_id=request.request_id,
                run_id=f"iec-run:{request.request_id}",
                route_id=route.route_id,
                engine_name=None,
                adapter_ref=route.adapter_ref,
                authorization_grant_ref=grant.grant_id,
                source_observed_at=metric.period_end or metric.reported_at or metric.period_start,
                acquired_at=self.clock(),
                source_authority_basis=None,
                source_independence_anchor=route.psc_id,
                dependency_anchor=str(get("system_key")),
                source_native_metadata={
                    "system_id": source_result.system_id,
                    "schema_version": source_result.schema_version,
                    "source_metric_id": metric.source_metric_id,
                    "metric_key": metric.metric_key,
                    "dispatch_family": AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER.value,
                },
                limitations=metric.limitations,
                dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
            )
            for metric in source_metrics
        )
        perf_logger.info(
            "TTL_PERF event=source_handler_transform_complete request_id=%s route_id=%s elapsed_ms=%.3f source_record_count=%d raw_evidence_count=%d source_metric_count=%d provenance_count=%d",
            request.request_id, route.route_id,
            (time.perf_counter() - handler_transform_perf_started) * 1000.0,
            len(records), len(raw_evidence), len(source_metrics), len(provenance),
        )
        return EngineAcquisitionPayload(
            transport_outcome=transport_outcome,
            availability_state=availability_state,
            requested_scope={"scope": request_payload["scope"], "time_scope": request_payload["time_scope"]},
            returned_scope=returned_scope,
            registration_payload=raw_evidence or None,
            source_metrics=source_metrics,
            provenance=provenance,
            returned_time_scope=returned_time_scope,
            limitations=tuple(sorted(set(limitations))),
            errors=(),
            started_at=started_at,
            completed_at=self.clock(),
            metadata={
                "adapter_ref": self.ADAPTER_REF,
                "dispatch_family": AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER.value,
                "source_record_count": len(records),
                "source_metric_count": len(source_metrics),
                "observed_record_types": sorted({record["record_type"] for record in records}),
                "observed_fields": sorted({field_name for record in records for field_name in record["fields"]}),
                "source_metric_keys_returned": sorted({metric.metric_key for metric in source_metrics}),
                "source_missing_required_fields": missing_required_field_names,
                "source_schema_version": source_result.schema_version,
                "scope_vocabulary_version": SCOPE_DIMENSIONS_VERSION,
                "source_cursor_next": bool(source_result.next_cursor),
                "source_cursor_persisted": False,
                "institutional_pagination_checkpoint_enabled": page_context is not None,
                "institutional_page_number": page_context.page_number if page_context is not None else 1,
            },
            institutional_page=(InstitutionalAcquisitionPageResult(
                page_number=page_context.page_number if page_context is not None else 1,
                consumed_cursor=page_context.cursor if page_context is not None else None,
                next_cursor=source_result.next_cursor,
                pagination_complete=(
                    source_result.coverage.get("pagination_complete") is True
                    and source_result.coverage.get("complete") is True
                ),
                source_snapshot_id=source_result.source_snapshot_id,
                response_bytes=int(getattr(source_result, "response_bytes", 0) or 0),
            ) if page_context is not None else None),
        )
