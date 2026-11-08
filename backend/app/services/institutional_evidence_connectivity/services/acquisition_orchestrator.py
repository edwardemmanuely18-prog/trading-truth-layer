"""IEC acquisition coordinator. Engine extraction and canonical registration stay delegated."""
from __future__ import annotations

from dataclasses import replace
import re
import time
from datetime import datetime, timezone
from typing import Iterable
import uuid

from ..contracts.authorization import AuthorizationGrant
from ..contracts.common import (
    to_primitive,
    AcquisitionPurpose,
    AcquisitionDispatchFamily,
    AuthorizationDenied,
    ContractValidationError,
    MetricPolicy,
    NoEligibleRoute,
    RegistrationOutcome,
    TransportOutcome,
    utc_now,
)
from ..contracts.request import EvidenceAcquisitionRequest, TimeScope
from ..contracts.metrics import SourceMetric
from ..contracts.result import EvidenceAcquisitionResult, RequirementOutcome, RouteAcquisitionResult
from ..contracts.route import AcquisitionRoute
from ..contracts.source_environment import source_node_environment, source_node_is_institutional
from ..contracts.topology import SourceNode
from ..performance_diagnostics import get_performance_logger
from .authorization_facade import AuthorizationFacade
from .engine_dispatch import (
    EngineDispatch, EngineAcquisitionPayload, EvidenceRegistrationPort, RegistrationReceipt,
    InstitutionalAcquisitionPageContext,
)
from ..integrations.source_metric_expectations import (
    expected_source_metric_keys,
    metric_input_contract_is_dynamic,
    observed_record_types,
)
from ..pagination_checkpoint import (
    IECCheckpointIdentity, IECPageCommit, InstitutionalPaginationLimits,
    derive_iec_dataset_key,
)
from .route_planner import RoutePlan


perf_logger = get_performance_logger(__name__)


class AcquisitionOrchestrator:
    def __init__(
        self,
        *,
        authorization: AuthorizationFacade,
        engine_dispatch: EngineDispatch,
        registration_port: EvidenceRegistrationPort,
        id_factory=None,
        clock=None,
        checkpoint_repository=None,
        checkpoint_limits: InstitutionalPaginationLimits | None = None,
        source_metric_reader=None,
    ) -> None:
        self.authorization = authorization
        self.engine_dispatch = engine_dispatch
        self.registration_port = registration_port
        self._id_factory = id_factory or (lambda prefix: f"{prefix}:{uuid.uuid4()}")
        self._clock = clock or utc_now
        self.checkpoint_repository = checkpoint_repository
        self.checkpoint_limits = checkpoint_limits or InstitutionalPaginationLimits()
        self.source_metric_reader = source_metric_reader

    def execute(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        plan: RoutePlan,
        sources: Iterable[SourceNode],
        grants: Iterable[AuthorizationGrant],
    ) -> EvidenceAcquisitionResult:
        if plan.request_id != request.request_id:
            raise ValueError("route plan request_id does not match acquisition request")
        if request.claim_ref and not request.canonical_claim_scope_resolved:
            raise AuthorizationDenied(
                "Claim-scoped IEC acquisition requires the persisted canonical UCS scope before dispatch"
            )
        if plan.unrouteable_requirement_ids and not request.allow_partial_results:
            raise NoEligibleRoute(
                "Required evidence requirements have no authorized route: "
                + ", ".join(plan.unrouteable_requirement_ids)
            )
        if request.purpose in {AcquisitionPurpose.CONNECTION_TEST, AcquisitionPurpose.CAPABILITY_DISCOVERY}:
            # These workflows are not permitted to silently become evidence acquisition.
            raise ValueError("connection testing and capability discovery must not execute the evidence-acquisition path")

        source_by_id = {source.source_node_id: source for source in sources}
        grants_by_id = {grant.grant_id: grant for grant in grants}
        started = self._clock()
        execution_perf_started = time.perf_counter()
        perf_logger.info(
            "TTL_PERF event=acquisition_start request_id=%s purpose=%s route_count=%d requirement_count=%d",
            request.request_id, getattr(request.purpose, "value", request.purpose),
            len(plan.routes), len(request.requirements),
        )
        route_results: list[RouteAcquisitionResult] = []
        for route in plan.routes:
            route_perf_started = time.perf_counter()
            perf_logger.info(
                "TTL_PERF event=route_start request_id=%s route_id=%s dispatch_family=%s",
                request.request_id, route.route_id, getattr(route.dispatch_family, "value", route.dispatch_family),
            )
            source = source_by_id.get(route.source_node_id)
            grant = grants_by_id.get(route.authorization_grant_ref)
            if source is None or grant is None:
                raise AuthorizationDenied("route source/grant disappeared between planning and acquisition")
            if (route.workspace_id != request.workspace_id
                    or route.institutional_profile_id != request.institutional_profile_id
                    or route.request_id != request.request_id
                    or source.psc_id != route.psc_id):
                raise AuthorizationDenied("route scope changed between planning and acquisition")
            requirement = next(item for item in request.requirements if item.requirement_id == route.requirement_id)
            if request.source_environment_scope is not None and source_node_is_institutional(source):
                current_environment, _label = source_node_environment(source)
                planned_environment = route.metadata.get("institutional_source_environment")
                if planned_environment is not None and planned_environment != current_environment:
                    raise AuthorizationDenied(
                        "Institutional source environment changed after route planning; acquisition must be replanned"
                    )
                if not request.source_environment_scope.allows(current_environment):
                    raise AuthorizationDenied(
                        "Institutional source deployment environment is outside the canonical claim scope"
                    )
            # The exact grant selected by the planner is rechecked immediately before execution.
            self.authorization.require_allowed(
                request=request,
                requirement=requirement,
                source=source,
                grants=(grant,),
                operation=(
                    "ACQUIRE_EVIDENCE"
                    if request.claim_ref or request.purpose == AcquisitionPurpose.SOURCE_EVIDENCE_INGESTION
                    else "READ_EVIDENCE"
                ),
                allow_partial_scope=request.allow_partial_results or request.route_policy.allow_partial_history,
            )

            if (
                route.dispatch_family == AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER
                and self.checkpoint_repository is not None
            ):
                payload, receipt = self._acquire_institutional_pages(
                    request=request, route=route, grant=grant, requirement=requirement,
                )
            else:
                dispatch_perf_started = time.perf_counter()
                try:
                    payload = self.engine_dispatch.acquire(request, route, grant)
                except Exception as exc:
                    perf_logger.warning(
                        "TTL_PERF event=engine_dispatch_failed request_id=%s route_id=%s elapsed_ms=%.3f error_type=%s",
                        request.request_id, route.route_id,
                        (time.perf_counter() - dispatch_perf_started) * 1000.0, type(exc).__name__,
                    )
                    raise
                perf_logger.info(
                    "TTL_PERF event=engine_dispatch_complete request_id=%s route_id=%s elapsed_ms=%.3f source_record_count=%s source_metric_count=%d transport_outcome=%s",
                    request.request_id, route.route_id,
                    (time.perf_counter() - dispatch_perf_started) * 1000.0,
                    payload.metadata.get("source_record_count", len(payload.raw_artifacts)),
                    len(payload.source_metrics or ()),
                    getattr(payload.transport_outcome, "value", payload.transport_outcome),
                )
                receipt = self._register_payload(
                    request=request, route=route, requirement=requirement, payload=payload,
                )
            receipt = self._enforce_registration_policy(requirement=requirement, receipt=receipt)

            requirement_outcomes = payload.requirement_outcomes or (RequirementOutcome(
                requirement_id=route.requirement_id,
                availability_state=payload.availability_state,
                requested=True,
                supported=True,
                authorized=True,
                returned=bool(
                    payload.raw_artifacts
                    or payload.source_metrics
                    or payload.registration_payload is not None
                    or receipt.registered_evidence_refs
                    or receipt.registered_source_metric_refs
                ),
                registered=bool(receipt.registered_evidence_refs or receipt.registered_source_metric_refs),
                records_returned=int(payload.metadata.get("source_record_count", len(payload.raw_artifacts)) or 0),
                observed_fields=tuple(payload.metadata.get("observed_fields", ()) or ()),
                observed_record_types=tuple(payload.metadata.get("observed_record_types", ()) or ()),
                source_metric_keys_returned=tuple(sorted({metric.metric_key for metric in payload.source_metrics})),
                registered_source_metric_refs=receipt.registered_source_metric_refs,
                returned_period=payload.returned_time_scope,
                evidence_refs=tuple(receipt.registered_evidence_refs) + tuple(receipt.registered_source_metric_refs),
                limitations=payload.limitations,
                reason_codes=tuple(str(item.get("reason", item.get("stage", "ACQUISITION_LIMITATION"))) for item in payload.errors),
            ),)
            route_results.append(RouteAcquisitionResult(
                route_id=route.route_id,
                source_node_id=route.source_node_id,
                psc_id=route.psc_id,
                engine_name=route.engine_name,
                adapter_ref=route.adapter_ref,
                dispatch_family=route.dispatch_family,
                transport_outcome=payload.transport_outcome,
                registration_outcome=receipt.outcome,
                canonical_availability_state=payload.availability_state,
                requested_scope={
                    "request_scope": to_primitive(request.scope),
                    "requirement_scope": to_primitive(requirement.scope),
                    "source_environment_scope": (
                        request.source_environment_scope.to_dict()
                        if request.source_environment_scope is not None
                        else None
                    ),
                    "selected_institutional_source_environment": route.metadata.get(
                        "institutional_source_environment"
                    ),
                    "engine_requested_scope": payload.requested_scope,
                },
                returned_scope=payload.returned_scope,
                requested_time_scope=requirement.time_scope,
                returned_time_scope=payload.returned_time_scope,
                coverage=tuple(requirement_outcomes),
                raw_artifacts=payload.raw_artifacts,
                source_metrics=payload.source_metrics,
                institutional_source_records=payload.rehydrated_institutional_source_records,
                provenance=payload.provenance,
                transformations=payload.transformations,
                registered_evidence_refs=receipt.registered_evidence_refs,
                registered_source_metric_refs=receipt.registered_source_metric_refs,
                limitations=tuple(payload.limitations) + tuple(payload.errors and ("SOURCE_OR_ADAPTER_ERRORS_PRESENT",) or ()),
                errors=tuple(payload.errors) + tuple(receipt.errors),
                started_at=payload.started_at or started,
                completed_at=payload.completed_at,
                metadata={
                    **payload.metadata,
                    "uea_synchronization_id": receipt.uea_synchronization_id,
                    "source_metric_registration_outcome": receipt.source_metric_registration_outcome.value,
                    "registered_source_metric_count": len(receipt.registered_source_metric_refs),
                },
            ))
            perf_logger.info(
                "TTL_PERF event=route_complete request_id=%s route_id=%s elapsed_ms=%.3f source_record_count=%s source_metric_count=%d registered_evidence_count=%d registered_metric_count=%d transport_outcome=%s registration_outcome=%s",
                request.request_id, route.route_id,
                (time.perf_counter() - route_perf_started) * 1000.0,
                payload.metadata.get("source_record_count", len(payload.raw_artifacts)),
                len(payload.source_metrics or ()),
                len(receipt.registered_evidence_refs), len(receipt.registered_source_metric_refs),
                getattr(payload.transport_outcome, "value", payload.transport_outcome),
                getattr(receipt.outcome, "value", receipt.outcome),
            )

        all_evidence_refs = tuple(sorted({ref for result in route_results for ref in result.registered_evidence_refs}))
        all_metric_refs = tuple(sorted({ref for result in route_results for ref in result.registered_source_metric_refs}))
        all_registration_refs = tuple(sorted(set(all_evidence_refs) | set(all_metric_refs)))
        transport_values = [item.transport_outcome for item in route_results]
        registration_values = [item.registration_outcome for item in route_results]
        transport = self._aggregate_transport(transport_values)
        registration = self._aggregate_registration(registration_values, all_registration_refs)
        requirement_outcomes = tuple(outcome for result in route_results for outcome in result.coverage)
        observed_availability_states = sorted({item.canonical_availability_state for item in route_results})
        if all_registration_refs:
            canonical_availability = "AVAILABLE"
        elif len(observed_availability_states) == 1:
            canonical_availability = observed_availability_states[0]
        else:
            # A single top-level state must not arbitrarily hide differing source outcomes.
            canonical_availability = "NOT_OBSERVED"
        result = EvidenceAcquisitionResult(
            request_id=request.request_id,
            result_id=self._id_factory("result"),
            run_id=self._id_factory("run"),
            correlation_id=request.correlation_id,
            workspace_id=request.workspace_id,
            institutional_profile_id=request.institutional_profile_id,
            transport_outcome=transport,
            registration_outcome=registration,
            requested_scope=to_primitive(request.scope),
            returned_scope=self._combine_returned_scope(route_results),
            canonical_availability_state=canonical_availability,
            route_results=tuple(route_results),
            raw_artifacts=tuple(artifact for result in route_results for artifact in result.raw_artifacts),
            source_metrics=tuple(metric for result in route_results for metric in result.source_metrics),
            provenance=tuple(item for result in route_results for item in result.provenance),
            transformations=tuple(item for result in route_results for item in result.transformations),
            registered_evidence_refs=all_evidence_refs,
            registered_source_metric_refs=all_metric_refs,
            institutional_source_records=tuple(
                record for result in route_results for record in result.institutional_source_records
            ),
            requirement_outcomes=requirement_outcomes,
            limitations=tuple(sorted({lim for result in route_results for lim in result.limitations})),
            errors=tuple(error for result in route_results for error in result.errors),
            started_at=started,
            completed_at=self._clock(),
            metadata={
                "planned_route_count": len(plan.routes),
                "executed_route_count": len(route_results),
                "unrouteable_requirement_ids": list(plan.unrouteable_requirement_ids),
                "route_plan_rejections": [
                    {"requirement_id": item.requirement_id, "source_node_id": item.source_node_id, "reason_codes": list(item.reason_codes)}
                    for item in plan.rejections
                ],
                "observed_availability_states": observed_availability_states,
                "requested_requirement_time_scopes": {
                    item.requirement_id: to_primitive(item.time_scope) for item in request.requirements
                },
                "claim_sufficiency_evaluated": False,
            },
        )
        perf_logger.info(
            "TTL_PERF event=acquisition_complete request_id=%s elapsed_ms=%.3f route_count=%d registered_evidence_count=%d registered_metric_count=%d transport_outcome=%s registration_outcome=%s",
            request.request_id, (time.perf_counter() - execution_perf_started) * 1000.0,
            len(route_results), len(all_evidence_refs), len(all_metric_refs),
            getattr(result.transport_outcome, "value", result.transport_outcome),
            getattr(result.registration_outcome, "value", result.registration_outcome),
        )
        return result

    def _register_payload(self, *, request, route, requirement, payload) -> RegistrationReceipt:
        returned_metric_keys = {metric.metric_key for metric in payload.source_metrics}
        if returned_metric_keys - set(route.requested_metric_keys):
            raise AuthorizationDenied("acquisition adapter returned source metrics outside the selected route")
        raw_payload_present = payload.registration_payload is not None and not (
            isinstance(payload.registration_payload, (tuple, list)) and len(payload.registration_payload) == 0
        )
        raw_records_required = requirement.source_metric_policy != MetricPolicy.SOURCE_METRIC_ACCEPTABLE
        if raw_payload_present and not raw_records_required:
            raise AuthorizationDenied("acquisition adapter returned raw evidence outside a source-metric-only requirement")
        if payload.transport_outcome in {TransportOutcome.SUCCEEDED, TransportOutcome.PARTIAL}:
            if payload.registration_payload is None and not payload.raw_artifacts and not payload.source_metrics:
                return RegistrationReceipt(
                    outcome=RegistrationOutcome.NOT_ATTEMPTED,
                    errors=({"stage": "registration", "reason": "NO_REGISTERABLE_EVIDENCE_PAYLOAD"},),
                )
            # Only this injected adapter may bridge into UEA/Registry. IEC does not
            # canonicalize, deduplicate, publish or write a parallel evidence store.
            raw_count = len(payload.registration_payload) if isinstance(payload.registration_payload, (tuple, list)) else 0
            metric_count = len(payload.source_metrics or ())
            registration_perf_started = time.perf_counter()
            try:
                receipt = self.registration_port.register(request=request, route=route, payload=payload)
            except Exception as exc:
                perf_logger.warning(
                    "TTL_PERF event=registration_port_failed request_id=%s route_id=%s elapsed_ms=%.3f raw_count=%d metric_count=%d error_type=%s",
                    request.request_id, route.route_id,
                    (time.perf_counter() - registration_perf_started) * 1000.0,
                    raw_count, metric_count, type(exc).__name__,
                )
                raise
            perf_logger.info(
                "TTL_PERF event=registration_port_complete request_id=%s route_id=%s elapsed_ms=%.3f raw_count=%d metric_count=%d registered_evidence_count=%d registered_metric_count=%d outcome=%s",
                request.request_id, route.route_id,
                (time.perf_counter() - registration_perf_started) * 1000.0,
                raw_count, metric_count, len(receipt.registered_evidence_refs),
                len(receipt.registered_source_metric_refs), getattr(receipt.outcome, "value", receipt.outcome),
            )
            return receipt
        return RegistrationReceipt(
            outcome=RegistrationOutcome.NOT_ATTEMPTED,
            errors=({"stage": "registration", "reason": "ACQUISITION_DID_NOT_SUCCEED"},),
        )

    @staticmethod
    def _enforce_registration_policy(*, requirement, receipt: RegistrationReceipt) -> RegistrationReceipt:
        raw_required = requirement.source_metric_policy != MetricPolicy.SOURCE_METRIC_ACCEPTABLE
        metrics_required = requirement.source_metric_policy in {
            MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
            MetricPolicy.RAW_AND_SOURCE_METRIC,
        }
        errors: list[dict] = []
        if raw_required and not receipt.registered_evidence_refs:
            errors.append({"stage": "REQUIREMENT_REGISTRATION", "reason": "REQUIRED_RAW_EVIDENCE_NOT_DURABLY_REGISTERED"})
        if metrics_required and not receipt.registered_source_metric_refs:
            errors.append({"stage": "REQUIREMENT_REGISTRATION", "reason": "REQUIRED_SOURCE_METRICS_NOT_DURABLY_REGISTERED"})
        if metrics_required and receipt.registered_source_metric_refs and not receipt.source_metric_registration_durable_verified:
            errors.append({"stage": "REQUIREMENT_REGISTRATION", "reason": "SOURCE_METRIC_DURABLE_READBACK_NOT_CONFIRMED"})
        if errors:
            refs = receipt.registered_evidence_refs + receipt.registered_source_metric_refs
            return replace(
                receipt,
                outcome=RegistrationOutcome.PARTIAL if refs else RegistrationOutcome.FAILED,
                errors=receipt.errors + tuple(errors),
            )
        return receipt

    @staticmethod
    def _page_registration_complete(requirement, payload, receipt: RegistrationReceipt) -> bool:
        """Check durable registration for the objects returned on this page.

        Source-native metric definitions may depend on record types returned on a
        later page. In that mode, a page without metric observations only requires
        durable raw registration; metric-key completeness is evaluated across the
        full bounded acquisition before the terminal cursor is committed.
        """
        if receipt.outcome != RegistrationOutcome.REGISTERED:
            return False
        raw_payload_value = payload.registration_payload
        raw_present = raw_payload_value is not None and not (
            isinstance(raw_payload_value, (tuple, list)) and len(raw_payload_value) == 0
        )
        raw_required = requirement.source_metric_policy != MetricPolicy.SOURCE_METRIC_ACCEPTABLE
        if raw_required and raw_present and not receipt.registered_evidence_refs:
            return False
        if raw_required and not raw_present and not payload.raw_artifacts and not payload.source_metrics:
            return False

        metrics_required = requirement.source_metric_policy in {
            MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
            MetricPolicy.RAW_AND_SOURCE_METRIC,
        }
        if not metrics_required:
            return True
        if payload.source_metrics:
            return bool(
                receipt.registered_source_metric_refs
                and receipt.source_metric_registration_durable_verified
                and receipt.source_metric_registration_outcome == RegistrationOutcome.REGISTERED
            )
        if metric_input_contract_is_dynamic(requirement):
            # Empty metric page is allowed; the terminal-page metric coverage
            # gate below checks every selected metric applicable to observed inputs.
            return True
        # Legacy requirements retain their original per-page source-metric invariant.
        return bool(
            receipt.registered_source_metric_refs
            and receipt.source_metric_registration_durable_verified
            and receipt.source_metric_registration_outcome == RegistrationOutcome.REGISTERED
        )

    @staticmethod
    def _missing_source_metric_keys_for_completed_acquisition(
        requirement,
        *,
        page_payloads,
        prior_institutional_source_records=(),
        prior_source_metrics=(),
    ) -> tuple[str, ...]:
        """Find applicable selected metrics not returned by a completed source read."""
        if not metric_input_contract_is_dynamic(requirement):
            return ()
        all_observed_types: set[str] = set()
        for page_payload in page_payloads:
            all_observed_types.update(observed_record_types(page_payload))
        for record in prior_institutional_source_records:
            custom_fields = getattr(record, "custom_fields", None)
            if isinstance(custom_fields, dict):
                record_type = custom_fields.get("institutional_source_record_type")
                if isinstance(record_type, str) and record_type.strip():
                    all_observed_types.add(record_type.strip().upper())
        expected = expected_source_metric_keys(requirement, observed_types=all_observed_types)
        if expected is None:
            return ()
        returned = {
            str(getattr(metric, "metric_key", "")).strip()
            for metric in tuple(prior_source_metrics) + tuple(
                item for page in page_payloads for item in (page.source_metrics or ())
            )
            if isinstance(getattr(metric, "metric_key", None), str) and getattr(metric, "metric_key", "").strip()
        }
        if not expected and not returned and requirement.source_metric_policy in {
            MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
            MetricPolicy.RAW_AND_SOURCE_METRIC,
        } and requirement.accepted_source_metric_keys:
            # Do not complete a metric-bearing requirement with no source metric
            # observations at all, even if this period contained none of its inputs.
            expected = set(requirement.accepted_source_metric_keys)
        return tuple(sorted(expected - returned))

    def _acquire_institutional_pages(self, *, request, route, grant, requirement):
        """Acquire/register one page at a time; commit each cursor only after Registry readback."""
        pagination_perf_started = time.perf_counter()
        perf_logger.info(
            "TTL_PERF event=pagination_start request_id=%s route_id=%s",
            request.request_id, route.route_id,
        )
        repository = self.checkpoint_repository
        limits = self.checkpoint_limits
        descriptor = {
            "source_node_id": route.source_node_id,
            "psc_id": route.psc_id,
            "connection_id": route.connection_id,
            "capability_ref": route.capability_ref,
            "adapter_ref": route.adapter_ref,
            "evidence_family": requirement.evidence_family,
            "claim_family": requirement.claim_family,
            "record_types": list(route.requested_record_types),
            "fields": list(route.requested_fields),
            "metric_keys": list(route.requested_metric_keys),
            "request_scope": to_primitive(request.scope),
            "requirement_scope": to_primitive(requirement.scope),
            "time_scope": to_primitive(requirement.time_scope),
            "source_environment": route.metadata.get("institutional_source_environment"),
            "source_environment_scope": request.source_environment_scope.to_dict() if request.source_environment_scope else None,
        }
        identity = IECCheckpointIdentity(
            workspace_id=request.workspace_id,
            institutional_profile_id=request.institutional_profile_id,
            source_node_id=route.source_node_id,
            psc_id=route.psc_id,
            connection_id=route.connection_id or "",
            authorization_grant_ref=grant.grant_id,
            request_id=request.request_id,
            requirement_id=requirement.requirement_id,
            dataset_key=derive_iec_dataset_key(descriptor),
        )
        lease_owner = "iec-worker:" + uuid.uuid4().hex
        checkpoint_open_perf_started = time.perf_counter()
        snapshot = repository.start_or_resume(
            identity, lease_owner=lease_owner, limits=limits, now=self._clock(),
        )
        perf_logger.info(
            "TTL_PERF event=checkpoint_start_resume_complete request_id=%s route_id=%s elapsed_ms=%.3f state=%s next_page=%s pages_committed=%s records_committed=%s metrics_committed=%s",
            request.request_id, route.route_id,
            (time.perf_counter() - checkpoint_open_perf_started) * 1000.0,
            snapshot.state, snapshot.page_number_next, snapshot.pages_committed,
            snapshot.records_committed, snapshot.metrics_committed,
        )
        if snapshot.state == "COMPLETED":
            # Reuse the completed canonical result for an identical request ID.
            # This is an idempotent readback only: never call the source or register
            # duplicate rows during a completed-checkpoint retry.
            replay_perf_started = time.perf_counter()
            replay_payload, replay_receipt = self._replay_completed_checkpoint(
                request=request, requirement=requirement, snapshot=snapshot,
            )
            perf_logger.info(
                "TTL_PERF event=checkpoint_replay_complete request_id=%s route_id=%s elapsed_ms=%.3f evidence_refs=%d metric_refs=%d",
                request.request_id, route.route_id,
                (time.perf_counter() - replay_perf_started) * 1000.0,
                len(replay_receipt.registered_evidence_refs), len(replay_receipt.registered_source_metric_refs),
            )
            return replay_payload, replay_receipt

        page_payloads: list[EngineAcquisitionPayload] = []
        page_receipts: list[RegistrationReceipt] = []
        prior_pages_committed = int(snapshot.pages_committed)
        prior_records_committed_at_start = int(snapshot.records_committed)
        prior_metrics_committed_at_start = int(snapshot.metrics_committed)
        prior_source_metrics = ()
        prior_metric_rehydration_error: str | None = None
        prior_institutional_source_records = ()
        prior_raw_rehydration_error: str | None = None
        checkpoint_rehydration_perf_started = time.perf_counter()
        if snapshot.registered_evidence_refs:
            try:
                prior_institutional_source_records = self._read_checkpoint_raw_evidence(
                    workspace_id=request.workspace_id,
                    canonical_refs=tuple(snapshot.registered_evidence_refs),
                )
            except ContractValidationError:
                # Continue only with an explicit limitation; never claim the prior
                # source-native values are available when canonical readback failed.
                prior_raw_rehydration_error = (
                    "PRIOR_PAGE_RAW_EVIDENCE_PAYLOADS_NOT_REHYDRATED_FROM_CANONICAL_REGISTRY"
                )
        if snapshot.registered_source_metric_refs:
            try:
                prior_source_metrics = self._read_checkpoint_source_metrics(
                    workspace_id=request.workspace_id,
                    canonical_refs=tuple(snapshot.registered_source_metric_refs),
                )
            except ContractValidationError:
                # The new page may still be acquired safely, but the response must
                # not imply that prior source-produced values were rehydrated.
                prior_metric_rehydration_error = (
                    "PRIOR_PAGE_SOURCE_METRIC_VALUES_NOT_REHYDRATED_FROM_CANONICAL_REGISTRY"
                )
        if snapshot.registered_evidence_refs or snapshot.registered_source_metric_refs:
            perf_logger.info(
                "TTL_PERF event=checkpoint_rehydration_complete request_id=%s route_id=%s elapsed_ms=%.3f requested_evidence_refs=%d rehydrated_evidence_count=%d requested_metric_refs=%d rehydrated_metric_count=%d",
                request.request_id, route.route_id,
                (time.perf_counter() - checkpoint_rehydration_perf_started) * 1000.0,
                len(snapshot.registered_evidence_refs), len(prior_institutional_source_records),
                len(snapshot.registered_source_metric_refs), len(prior_source_metrics),
            )
        if prior_pages_committed and (snapshot.registered_evidence_refs or snapshot.registered_source_metric_refs):
            prior_metric_refs = tuple(snapshot.registered_source_metric_refs)
            page_receipts.append(RegistrationReceipt(
                outcome=RegistrationOutcome.REGISTERED,
                registered_evidence_refs=tuple(snapshot.registered_evidence_refs),
                registered_source_metric_refs=prior_metric_refs,
                source_metric_registration_outcome=(
                    RegistrationOutcome.REGISTERED if prior_metric_refs else RegistrationOutcome.NOT_ATTEMPTED
                ),
                source_metric_registration_durable_verified=bool(prior_metric_refs),
                metadata={"source": "persisted_committed_checkpoint_receipts", "prior_pages_committed": prior_pages_committed},
            ))
        committed_pages = 0
        final_state = snapshot.state
        final_error: str | None = None
        current_cursor = snapshot.current_cursor
        page_number = snapshot.page_number_next

        while page_number <= limits.max_pages:
            checkpoint_preflight_perf_started = time.perf_counter()
            try:
                repository.assert_page_allowed(
                    identity, lease_owner=lease_owner, page_number=page_number,
                    limits=limits, now=self._clock(),
                )
                perf_logger.info(
                    "TTL_PERF event=checkpoint_page_preflight_complete request_id=%s route_id=%s page_number=%d elapsed_ms=%.3f outcome=ALLOWED",
                    request.request_id, route.route_id, page_number,
                    (time.perf_counter() - checkpoint_preflight_perf_started) * 1000.0,
                )
            except Exception as exc:
                perf_logger.warning(
                    "TTL_PERF event=checkpoint_page_preflight_failed request_id=%s route_id=%s page_number=%d elapsed_ms=%.3f error_type=%s",
                    request.request_id, route.route_id, page_number,
                    (time.perf_counter() - checkpoint_preflight_perf_started) * 1000.0,
                    type(exc).__name__,
                )
                final_error = "INSTITUTIONAL_PAGINATION_LIMIT_REACHED"
                final_state = "PARTIAL"
                self._release_checkpoint_for_retry(repository, identity, lease_owner, limits, error_code="PAGINATION_LIMIT_REACHED")
                page_payloads.append(EngineAcquisitionPayload(
                    transport_outcome=TransportOutcome.PARTIAL,
                    availability_state="EXTRACTION_FAILED",
                    requested_scope={}, returned_scope={},
                    errors=({"stage": "INSTITUTIONAL_PAGINATION", "reason": final_error, "error_type": type(exc).__name__},),
                    limitations=(final_error,), started_at=self._clock(), completed_at=self._clock(),
                    metadata={"institutional_pagination_checkpoint_enabled": True},
                ))
                break
            page_dispatch_perf_started = time.perf_counter()
            try:
                page_payload = self.engine_dispatch.acquire(
                    request, route, grant,
                    page_context=InstitutionalAcquisitionPageContext(
                        page_number=page_number, cursor=current_cursor,
                    ),
                )
            except Exception as exc:
                perf_logger.warning(
                    "TTL_PERF event=source_page_dispatch_failed request_id=%s route_id=%s page_number=%d elapsed_ms=%.3f error_type=%s",
                    request.request_id, route.route_id, page_number,
                    (time.perf_counter() - page_dispatch_perf_started) * 1000.0, type(exc).__name__,
                )
                final_error = "INSTITUTIONAL_PAGE_ACQUISITION_FAILED"
                final_state = "PARTIAL"
                self._release_checkpoint_for_retry(
                    repository, identity, lease_owner, limits,
                    error_code=("PAGE_DISPATCH_FAILED" if not isinstance(exc, ContractValidationError) else "PAGE_CONTRACT_REJECTED"),
                )
                page_payloads.append(EngineAcquisitionPayload(
                    transport_outcome=TransportOutcome.FAILED,
                    availability_state="EXTRACTION_FAILED",
                    requested_scope={}, returned_scope={},
                    errors=({"stage": "INSTITUTIONAL_PAGINATION", "reason": final_error, "error_type": type(exc).__name__},),
                    limitations=(final_error,), started_at=self._clock(), completed_at=self._clock(),
                    metadata={"institutional_pagination_checkpoint_enabled": True},
                ))
                break

            perf_logger.info(
                "TTL_PERF event=source_page_dispatch_complete request_id=%s route_id=%s page_number=%d elapsed_ms=%.3f source_record_count=%s source_metric_count=%d transport_outcome=%s",
                request.request_id, route.route_id, page_number,
                (time.perf_counter() - page_dispatch_perf_started) * 1000.0,
                page_payload.metadata.get("source_record_count", len(page_payload.raw_artifacts)),
                len(page_payload.source_metrics or ()),
                getattr(page_payload.transport_outcome, "value", page_payload.transport_outcome),
            )
            page_payloads.append(page_payload)
            # Source transport failures intentionally carry no successful page
            # receipt. Preserve their safe source error code before checking the
            # receipt so an upstream 4xx is not misreported as PAGE_RECEIPT_INVALID.
            if page_payload.transport_outcome not in {TransportOutcome.SUCCEEDED, TransportOutcome.PARTIAL}:
                safe_reason = None
                for item in page_payload.errors or ():
                    if not isinstance(item, dict):
                        continue
                    candidate = item.get("reason")
                    if isinstance(candidate, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", candidate.strip()):
                        safe_reason = candidate.strip()
                        break
                final_error = safe_reason or "INSTITUTIONAL_PAGE_TRANSPORT_FAILED"
                final_state = "PARTIAL"
                page_receipts.append(RegistrationReceipt(
                    outcome=RegistrationOutcome.NOT_ATTEMPTED,
                    errors=tuple(page_payload.errors or ()) or (
                        {"stage": "INSTITUTIONAL_SOURCE_ACQUISITION", "reason": final_error},
                    ),
                ))
                checkpoint_error = final_error if re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", final_error) else "SOURCE_ACQUISITION_FAILED"
                self._release_checkpoint_for_retry(
                    repository, identity, lease_owner, limits, error_code=checkpoint_error,
                )
                break
            page = page_payload.institutional_page
            if page is None or page.page_number != page_number or page.consumed_cursor != current_cursor:
                final_error = "INSTITUTIONAL_PAGE_RECEIPT_MISSING_OR_MISMATCHED"
                final_state = "PARTIAL"
                page_receipts.append(RegistrationReceipt(
                    outcome=RegistrationOutcome.NOT_ATTEMPTED,
                    errors=({"stage": "INSTITUTIONAL_PAGINATION", "reason": final_error},),
                ))
                self._release_checkpoint_for_retry(repository, identity, lease_owner, limits, error_code="PAGE_RECEIPT_INVALID")
                break

            records_count = int(page_payload.metadata.get("source_record_count", 0) or 0)
            metrics_count = len(page_payload.source_metrics)
            try:
                repository.assert_page_allowed(
                    identity, lease_owner=lease_owner, page_number=page_number,
                    records_count=records_count, metrics_count=metrics_count,
                    bytes_count=page.response_bytes, limits=limits, now=self._clock(),
                )
            except Exception:
                final_error = "INSTITUTIONAL_PAGINATION_LIMIT_REACHED"
                final_state = "PARTIAL"
                page_receipts.append(RegistrationReceipt(
                    outcome=RegistrationOutcome.NOT_ATTEMPTED,
                    errors=({"stage": "INSTITUTIONAL_PAGINATION", "reason": final_error},),
                ))
                self._release_checkpoint_for_retry(repository, identity, lease_owner, limits, error_code="PAGINATION_LIMIT_REACHED")
                page_payloads[-1] = replace(
                    page_payload,
                    limitations=tuple(dict.fromkeys(page_payload.limitations + (final_error,))),
                )
                break

            source_expected_count = page_payload.metadata.get("source_expected_record_count")
            if page.pagination_complete and page.next_cursor is None and source_expected_count is not None:
                if (
                    isinstance(source_expected_count, bool)
                    or not isinstance(source_expected_count, int)
                    or source_expected_count < 0
                ):
                    final_error = "SOURCE_EXPECTED_RECORD_COUNT_INVALID"
                    final_state = "PARTIAL"
                    page_payloads[-1] = replace(
                        page_payload,
                        limitations=tuple(dict.fromkeys(page_payload.limitations + (final_error,))),
                        errors=page_payload.errors + ({"stage": "INSTITUTIONAL_PAGINATION", "reason": final_error},),
                    )
                    page_receipts.append(RegistrationReceipt(
                        outcome=RegistrationOutcome.NOT_ATTEMPTED,
                        errors=({"stage": "INSTITUTIONAL_PAGINATION", "reason": final_error},),
                    ))
                    self._release_checkpoint_for_retry(
                        repository, identity, lease_owner, limits, error_code=final_error,
                    )
                    break
                cumulative_record_count = int(snapshot.records_committed) + records_count
                if cumulative_record_count != source_expected_count:
                    final_error = "SOURCE_COMPLETENESS_COUNT_MISMATCH"
                    final_state = "PARTIAL"
                    page_payloads[-1] = replace(
                        page_payload,
                        limitations=tuple(dict.fromkeys(page_payload.limitations + (final_error,))),
                        errors=page_payload.errors + ({"stage": "INSTITUTIONAL_PAGINATION", "reason": final_error},),
                    )
                    page_receipts.append(RegistrationReceipt(
                        outcome=RegistrationOutcome.NOT_ATTEMPTED,
                        errors=({"stage": "INSTITUTIONAL_PAGINATION", "reason": final_error},),
                    ))
                    self._release_checkpoint_for_retry(
                        repository, identity, lease_owner, limits, error_code=final_error,
                    )
                    break

            page_receipt = self._register_payload(
                request=request, route=route, requirement=requirement, payload=page_payload,
            )
            page_receipts.append(page_receipt)
            if not self._page_registration_complete(requirement, page_payload, page_receipt):
                final_error = "INSTITUTIONAL_PAGE_REGISTRATION_NOT_DURABLE_OR_INCOMPLETE"
                final_state = "PARTIAL"
                page_payloads[-1] = replace(
                    page_payload,
                    limitations=tuple(dict.fromkeys(page_payload.limitations + (final_error,))),
                )
                self._release_checkpoint_for_retry(repository, identity, lease_owner, limits, error_code="PAGE_REGISTRATION_INCOMPLETE")
                break

            if page.pagination_complete and page.next_cursor is None:
                missing_metric_keys = self._missing_source_metric_keys_for_completed_acquisition(
                    requirement,
                    page_payloads=page_payloads,
                    prior_institutional_source_records=prior_institutional_source_records,
                    prior_source_metrics=prior_source_metrics,
                )
                if missing_metric_keys:
                    final_error = "REQUIRED_SOURCE_METRIC_KEYS_NOT_RETURNED"
                    final_state = "PARTIAL"
                    diagnostic = {
                        "stage": "SOURCE_METRIC_REGISTRATION",
                        "reason": final_error,
                        "metric_keys": list(missing_metric_keys),
                    }
                    page_payloads[-1] = replace(
                        page_payload,
                        limitations=tuple(dict.fromkeys(page_payload.limitations + (final_error,))),
                        errors=page_payload.errors + (diagnostic,),
                    )
                    page_receipts[-1] = replace(
                        page_receipt,
                        outcome=RegistrationOutcome.PARTIAL if (
                            page_receipt.registered_evidence_refs or page_receipt.registered_source_metric_refs
                        ) else RegistrationOutcome.FAILED,
                        errors=page_receipt.errors + (diagnostic,),
                    )
                    self._release_checkpoint_for_retry(
                        repository, identity, lease_owner, limits,
                        error_code=final_error,
                    )
                    break

            checkpoint_commit_perf_started = time.perf_counter()
            try:
                snapshot = repository.commit_page(
                    identity,
                    IECPageCommit(
                        page_number=page_number,
                        consumed_cursor=page.consumed_cursor,
                        next_cursor=page.next_cursor,
                        records_count=records_count,
                        metrics_count=metrics_count,
                        bytes_count=page.response_bytes,
                        pagination_complete=page.pagination_complete,
                        source_snapshot_id=page.source_snapshot_id,
                        registered_evidence_refs=tuple(page_receipt.registered_evidence_refs),
                        registered_source_metric_refs=tuple(page_receipt.registered_source_metric_refs),
                    ),
                    lease_owner=lease_owner, limits=limits, now=self._clock(),
                )
                perf_logger.info(
                    "TTL_PERF event=checkpoint_commit_complete request_id=%s route_id=%s page_number=%d elapsed_ms=%.3f state=%s total_pages_committed=%s total_records_committed=%s total_metrics_committed=%s",
                    request.request_id, route.route_id, page_number,
                    (time.perf_counter() - checkpoint_commit_perf_started) * 1000.0,
                    snapshot.state, snapshot.pages_committed, snapshot.records_committed, snapshot.metrics_committed,
                )
                committed_pages += 1
                final_state = snapshot.state
                current_cursor = snapshot.current_cursor
                page_number = snapshot.page_number_next
                if final_state == "COMPLETED":
                    break
                if final_state != "IN_PROGRESS" or current_cursor is None:
                    final_error = snapshot.last_error_code or "SOURCE_TERMINAL_STATE_NOT_CONFIRMED"
                    break
            except Exception as exc:
                perf_logger.warning(
                    "TTL_PERF event=checkpoint_commit_failed request_id=%s route_id=%s page_number=%d elapsed_ms=%.3f error_type=%s",
                    request.request_id, route.route_id, page_number,
                    (time.perf_counter() - checkpoint_commit_perf_started) * 1000.0, type(exc).__name__,
                )
                final_error = "INSTITUTIONAL_CHECKPOINT_COMMIT_FAILED_AFTER_REGISTRATION"
                final_state = "PARTIAL"
                # Registration succeeded but cursor did not advance. The next run
                # replays the exact cursor and relies on canonical Registry idempotency.
                self._release_checkpoint_for_retry(repository, identity, lease_owner, limits, error_code="CHECKPOINT_COMMIT_FAILED")
                break

        if page_number > limits.max_pages and final_state != "COMPLETED":
            final_state = "PARTIAL"
            final_error = "INSTITUTIONAL_PAGINATION_LIMIT_REACHED"
            self._release_checkpoint_for_retry(repository, identity, lease_owner, limits, error_code="MAX_PAGES_REACHED")

        # A normal terminal commit already returned the authoritative, committed
        # snapshot. Avoid rereading it in that success case. Keep the refresh on all
        # non-success paths because a repository operation can persist a failure
        # before raising (for example, a cursor-cycle detection).
        terminal_commit_confirmed = (
            final_state == "COMPLETED"
            and snapshot.state == "COMPLETED"
            and final_error is None
        )
        if not terminal_commit_confirmed:
            try:
                refreshed_snapshot = repository.get(identity)
            except Exception:
                refreshed_snapshot = None
            if refreshed_snapshot is None:
                if final_state != "COMPLETED":
                    final_state = "PARTIAL"
                    current_cursor = None
                    final_error = final_error or "INSTITUTIONAL_CHECKPOINT_REFRESH_FAILED"
            else:
                snapshot = refreshed_snapshot
                final_state = refreshed_snapshot.state
                current_cursor = refreshed_snapshot.current_cursor
                if refreshed_snapshot.state == "FAILED":
                    final_error = refreshed_snapshot.last_error_code or final_error or "INSTITUTIONAL_CHECKPOINT_FAILED"
                elif refreshed_snapshot.state == "PARTIAL":
                    final_error = refreshed_snapshot.last_error_code or final_error
                elif refreshed_snapshot.state == "COMPLETED":
                    final_error = None

        payload = self._combine_institutional_pages(
            page_payloads, state=final_state, committed_pages=committed_pages,
            prior_pages_committed=prior_pages_committed,
            prior_records_committed_at_start=prior_records_committed_at_start,
            prior_metrics_committed_at_start=prior_metrics_committed_at_start,
            prior_institutional_source_records=tuple(prior_institutional_source_records),
            prior_raw_rehydration_error=prior_raw_rehydration_error,
            prior_source_metrics=tuple(prior_source_metrics),
            prior_metric_rehydration_error=prior_metric_rehydration_error,
            total_pages_committed=int(snapshot.pages_committed),
            total_records_committed=int(snapshot.records_committed),
            total_metrics_committed=int(snapshot.metrics_committed),
            total_bytes_committed=int(snapshot.bytes_committed),
            current_cursor=current_cursor, final_error=final_error,
        )
        receipt = self._combine_registration_receipts(page_receipts, completed=(final_state == "COMPLETED"))
        perf_logger.info(
            "TTL_PERF event=pagination_complete request_id=%s route_id=%s elapsed_ms=%.3f newly_committed_pages=%d total_pages_committed=%d total_records_committed=%d total_metrics_committed=%d state=%s registration_outcome=%s",
            request.request_id, route.route_id,
            (time.perf_counter() - pagination_perf_started) * 1000.0, committed_pages,
            int(snapshot.pages_committed), int(snapshot.records_committed), int(snapshot.metrics_committed),
            final_state, getattr(receipt.outcome, "value", receipt.outcome),
        )
        return payload, receipt

    def _read_checkpoint_source_metrics(self, *, workspace_id: int, canonical_refs: tuple[str, ...]):
        if not canonical_refs:
            return ()
        reader = self.source_metric_reader
        read = getattr(reader, "read_source_metrics_by_canonical_refs", None)
        if not callable(read):
            raise ContractValidationError("canonical source metric Registry readback is not configured")
        try:
            metrics = tuple(read(workspace_id=workspace_id, canonical_refs=canonical_refs))
        except ContractValidationError:
            raise
        except Exception as exc:
            raise ContractValidationError("canonical source metric Registry readback failed") from exc
        if len(metrics) != len(canonical_refs):
            raise ContractValidationError("canonical source metric Registry readback returned an incomplete result")
        if any(not isinstance(metric, SourceMetric) for metric in metrics):
            raise ContractValidationError("canonical source metric Registry readback returned an invalid metric contract")
        return metrics

    def _read_checkpoint_raw_evidence(self, *, workspace_id: int, canonical_refs: tuple[str, ...]):
        if not canonical_refs:
            return ()
        reader = self.source_metric_reader
        read = getattr(reader, "read_institutional_raw_evidence_by_canonical_refs", None)
        if not callable(read):
            raise ContractValidationError("canonical institutional raw-evidence payload readback is not configured")
        try:
            records = tuple(read(workspace_id=workspace_id, canonical_refs=canonical_refs))
        except ContractValidationError:
            raise
        except Exception as exc:
            raise ContractValidationError("canonical institutional raw-evidence payload readback failed") from exc
        if len(records) != len(canonical_refs):
            raise ContractValidationError("canonical institutional raw-evidence readback returned an incomplete result")
        for requested_ref, record in zip(canonical_refs, records):
            if getattr(record, "canonical_evidence_id", None) != requested_ref:
                raise ContractValidationError("canonical institutional raw-evidence readback returned an unexpected reference")
            if getattr(record, "workspace_id", None) != workspace_id:
                raise ContractValidationError("canonical institutional raw-evidence readback crossed workspace scope")
        return records

    def _replay_completed_checkpoint(self, *, request, requirement, snapshot):
        evidence_refs = tuple(snapshot.registered_evidence_refs)
        metric_refs = tuple(snapshot.registered_source_metric_refs)
        all_refs = evidence_refs + metric_refs
        if not all_refs:
            raise ContractValidationError(
                "Completed IEC checkpoint has no canonical Registry references and cannot be replayed safely."
            )
        if int(snapshot.metrics_committed) > 0 and not metric_refs:
            raise ContractValidationError(
                "Completed IEC checkpoint reports source metrics but has no canonical metric references."
            )
        if evidence_refs:
            raw_records = self._read_checkpoint_raw_evidence(
                workspace_id=request.workspace_id,
                canonical_refs=evidence_refs,
            )
        else:
            raw_records = ()
        metrics = self._read_checkpoint_source_metrics(
            workspace_id=request.workspace_id,
            canonical_refs=metric_refs,
        ) if metric_refs else ()
        now = self._clock()
        payload = EngineAcquisitionPayload(
            transport_outcome=TransportOutcome.SUCCEEDED,
            availability_state="AVAILABLE",
            requested_scope=to_primitive(request.scope),
            returned_scope=to_primitive(requirement.scope),
            source_metrics=tuple(metrics),
            returned_time_scope=requirement.time_scope,
            rehydrated_institutional_source_records=tuple(raw_records),
            started_at=now,
            completed_at=now,
            metadata={
                "institutional_pagination_checkpoint_enabled": True,
                "checkpoint_state": "COMPLETED",
                "checkpoint_replay_of_completed_request": True,
                "checkpoint_pages_committed_this_run": 0,
                "checkpoint_pages_committed_total": int(snapshot.pages_committed),
                "checkpoint_records_committed_total": int(snapshot.records_committed),
                "checkpoint_metrics_committed_total": int(snapshot.metrics_committed),
                "checkpoint_bytes_committed_total": int(snapshot.bytes_committed),
                "checkpoint_prior_pages_committed": int(snapshot.pages_committed),
                "source_record_count": int(snapshot.records_committed),
                "source_metric_count": len(metrics),
                "source_metric_keys_returned": sorted({metric.metric_key for metric in metrics}),
                "source_metric_values_rehydrated_from_registry": len(metrics),
                "raw_evidence_payloads_rehydrated_from_registry": len(raw_records),
                "source_cursor_next": False,
                "source_cursor_persisted": True,
                "canonical_registry_references_replayed": len(all_refs),
            },
        )
        receipt = RegistrationReceipt(
            outcome=RegistrationOutcome.REGISTERED,
            registered_evidence_refs=evidence_refs,
            registered_source_metric_refs=metric_refs,
            source_metric_registration_outcome=(
                RegistrationOutcome.REGISTERED if metric_refs else RegistrationOutcome.NOT_ATTEMPTED
            ),
            source_metric_registration_durable_verified=bool(metric_refs),
            metadata={
                "source": "completed_checkpoint_canonical_registry_replay",
                "no_source_dispatch": True,
                "no_registration_attempt": True,
            },
        )
        return payload, receipt

    def _release_checkpoint_for_retry(self, repository, identity, lease_owner, limits, *, error_code: str) -> None:
        try:
            repository.increment_page_retry(
                identity, lease_owner=lease_owner, limits=limits, now=self._clock(),
            )
        except Exception:
            # The retry counter may already be at its limit or the lease may have
            # expired; preserving the last committed cursor is more important.
            pass
        try:
            repository.release_for_retry(
                identity, lease_owner=lease_owner, error_code=error_code, now=self._clock(),
            )
        except Exception:
            # A lease expiry, cycle detection or successful terminal commit may
            # already have released/failed the row. Do not mask the primary result.
            pass

    @staticmethod
    def _combine_registration_receipts(receipts: list[RegistrationReceipt], *, completed: bool) -> RegistrationReceipt:
        evidence_refs = tuple(dict.fromkeys(ref for receipt in receipts for ref in receipt.registered_evidence_refs))
        metric_refs = tuple(dict.fromkeys(ref for receipt in receipts for ref in receipt.registered_source_metric_refs))
        lineage = tuple(item for receipt in receipts for item in receipt.registered_evidence_lineage)
        errors = tuple(item for receipt in receipts for item in receipt.errors)
        metric_receipts = [receipt for receipt in receipts if receipt.source_metric_registration_outcome != RegistrationOutcome.NOT_ATTEMPTED]
        if metric_refs:
            metrics_durable = all(receipt.source_metric_registration_durable_verified for receipt in metric_receipts if receipt.registered_source_metric_refs)
            if completed and all(receipt.source_metric_registration_outcome == RegistrationOutcome.REGISTERED for receipt in metric_receipts):
                metric_outcome = RegistrationOutcome.REGISTERED
            else:
                metric_outcome = RegistrationOutcome.PARTIAL
        else:
            metrics_durable = False
            metric_outcome = (
                RegistrationOutcome.FAILED if any(receipt.source_metric_registration_outcome == RegistrationOutcome.FAILED for receipt in receipts)
                else RegistrationOutcome.NOT_ATTEMPTED
            )
        refs = evidence_refs + metric_refs
        if completed and receipts and all(receipt.outcome == RegistrationOutcome.REGISTERED for receipt in receipts):
            outcome = RegistrationOutcome.REGISTERED
        elif refs:
            outcome = RegistrationOutcome.PARTIAL
        elif receipts and any(receipt.outcome == RegistrationOutcome.FAILED for receipt in receipts):
            outcome = RegistrationOutcome.FAILED
        else:
            outcome = RegistrationOutcome.NOT_ATTEMPTED
        sync_ids = tuple(dict.fromkeys(receipt.uea_synchronization_id for receipt in receipts if receipt.uea_synchronization_id))
        return RegistrationReceipt(
            outcome=outcome,
            registered_evidence_refs=evidence_refs,
            errors=errors,
            uea_synchronization_id=sync_ids[-1] if sync_ids else None,
            metadata={"institutional_pages_registered": len(receipts), "pagination_complete": completed},
            registered_source_metric_refs=metric_refs,
            source_metric_registration_outcome=metric_outcome,
            registered_evidence_lineage=lineage,
            source_metric_registration_durable_verified=bool(metric_refs) and metrics_durable,
        )

    @staticmethod
    def _combine_institutional_pages(
        pages, *, state: str, committed_pages: int, prior_pages_committed: int,
        prior_records_committed_at_start: int = 0,
        prior_metrics_committed_at_start: int = 0,
        prior_institutional_source_records=(), prior_raw_rehydration_error: str | None = None,
        prior_source_metrics=(), prior_metric_rehydration_error: str | None = None,
        total_pages_committed: int, total_records_committed: int,
        total_metrics_committed: int, total_bytes_committed: int,
        current_cursor: str | None, final_error: str | None,
    ):
        if not pages:
            now = utc_now()
            return EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.PARTIAL,
                availability_state="EXTRACTION_FAILED",
                requested_scope={}, returned_scope={},
                limitations=(final_error or "INSTITUTIONAL_PAGINATION_NO_PAGE_RESULT",),
                errors=({"stage": "INSTITUTIONAL_PAGINATION", "reason": final_error or "NO_PAGE_RESULT"},),
                started_at=now, completed_at=now,
                metadata={"institutional_pagination_checkpoint_enabled": True, "source_cursor_persisted": False, "checkpoint_state": state},
            )
        def flatten_payload(value):
            if value is None:
                return ()
            if isinstance(value, (tuple, list)):
                return tuple(value)
            return (value,)
        raw_values = tuple(item for page in pages for item in flatten_payload(page.registration_payload))
        raw_artifacts = tuple(item for page in pages for item in page.raw_artifacts)
        metrics = tuple(prior_source_metrics) + tuple(item for page in pages for item in page.source_metrics)
        provenance = tuple(item for page in pages for item in page.provenance)
        transformations = tuple(item for page in pages for item in page.transformations)
        errors = tuple(item for page in pages for item in page.errors)
        limitations = list(lim for page in pages for lim in page.limitations)
        if final_error:
            limitations.append(final_error)
            errors += ({"stage": "INSTITUTIONAL_PAGINATION", "reason": final_error},)
        completed = state == "COMPLETED"
        if not completed:
            limitations.append("INSTITUTIONAL_PAGINATION_NOT_COMPLETE")
        if prior_metric_rehydration_error:
            limitations.append(prior_metric_rehydration_error)
        if prior_raw_rehydration_error:
            limitations.append(prior_raw_rehydration_error)
        elif prior_pages_committed and not prior_source_metrics and any(
            page.metadata.get("checkpoint_prior_metric_refs_present") for page in pages
        ):
            limitations.append("PRIOR_PAGE_SOURCE_METRIC_VALUES_NOT_REHYDRATED_FROM_CANONICAL_REGISTRY")
        unique_limitations = tuple(sorted(set(limitations)))
        # Separate source observations from checkpoint-committed totals. A partial
        # page can have a durable Registry write while cursor advancement is blocked;
        # presenting only committed totals as "records returned" would hide that.
        observed_record_count = prior_records_committed_at_start + sum(
            max(0, int(page.metadata.get("source_record_count", 0) or 0))
            for page in pages
            if isinstance(page.metadata, dict)
        )
        observed_metric_count = prior_metrics_committed_at_start + sum(len(page.source_metrics or ()) for page in pages)
        total_records = observed_record_count
        observed_types_set = {value for page in pages for value in (page.metadata.get("observed_record_types") or ())}
        for record in prior_institutional_source_records:
            custom_fields = getattr(record, "custom_fields", None)
            if isinstance(custom_fields, dict):
                record_type = custom_fields.get("institutional_source_record_type")
                if isinstance(record_type, str) and record_type.strip():
                    observed_types_set.add(record_type.strip().upper())
        observed_types = sorted(observed_types_set)
        observed_fields = sorted({value for page in pages for value in (page.metadata.get("observed_fields") or ())})
        metric_keys = sorted({metric.metric_key for metric in metrics})
        has_data = bool(raw_values or raw_artifacts or metrics or prior_pages_committed)
        availability = "AVAILABLE" if has_data else pages[-1].availability_state
        starts = [page.returned_time_scope.start for page in pages if page.returned_time_scope and page.returned_time_scope.start]
        ends = [page.returned_time_scope.end for page in pages if page.returned_time_scope and page.returned_time_scope.end]
        asofs = [page.returned_time_scope.as_of for page in pages if page.returned_time_scope and page.returned_time_scope.as_of]
        returned_time_scope = TimeScope(
            start=min(starts) if starts else None,
            end=max(ends) if ends else None,
            as_of=max(asofs) if asofs else None,
        )
        metadata = dict(pages[0].metadata)
        metadata.update({
            "source_record_count": total_records,
            "source_record_count_returned": observed_record_count,
            "source_record_count_committed": total_records_committed,
            "source_metric_count": observed_metric_count,
            "source_metric_count_returned": observed_metric_count,
            "source_metric_count_committed": total_metrics_committed,
            "observed_record_types": observed_types,
            "observed_fields": observed_fields,
            "source_metric_keys_returned": metric_keys,
            "source_cursor_next": bool(current_cursor),
            "source_cursor_persisted": bool(current_cursor) or completed,
            "institutional_pagination_checkpoint_enabled": True,
            "checkpoint_state": state,
            "checkpoint_pages_committed_this_run": committed_pages,
            "checkpoint_pages_committed_total": total_pages_committed,
            "checkpoint_records_committed_total": total_records_committed,
            "checkpoint_metrics_committed_total": total_metrics_committed,
            "checkpoint_bytes_committed_total": total_bytes_committed,
            "checkpoint_prior_pages_committed": prior_pages_committed,
            "checkpoint_prior_metric_values_rehydrated_count": len(prior_source_metrics),
            "checkpoint_current_cursor_present": bool(current_cursor),
        })
        response_fully_rehydrated = not prior_raw_rehydration_error and not prior_metric_rehydration_error
        return EngineAcquisitionPayload(
            # Registry writes may be complete while a prior page cannot be
            # rehydrated. Do not report a fully successful result if its canonical
            # payload view is incomplete; keep the durable checkpoint state intact.
            transport_outcome=(
                TransportOutcome.SUCCEEDED if completed and response_fully_rehydrated
                else TransportOutcome.PARTIAL
            ),
            availability_state=availability,
            requested_scope=pages[0].requested_scope,
            returned_scope=pages[-1].returned_scope,
            registration_payload=raw_values or None,
            rehydrated_institutional_source_records=tuple(prior_institutional_source_records),
            raw_artifacts=raw_artifacts,
            source_metrics=metrics,
            provenance=provenance,
            transformations=transformations,
            requirement_outcomes=(),
            returned_time_scope=returned_time_scope,
            limitations=unique_limitations,
            errors=errors,
            started_at=min((page.started_at for page in pages if page.started_at), default=pages[0].started_at),
            completed_at=pages[-1].completed_at,
            metadata=metadata,
        )

    @staticmethod
    def _aggregate_transport(values: list[TransportOutcome]) -> TransportOutcome:
        if not values:
            return TransportOutcome.NOT_ATTEMPTED
        if all(value == TransportOutcome.SUCCEEDED for value in values):
            return TransportOutcome.SUCCEEDED
        if all(value in {TransportOutcome.FAILED, TransportOutcome.REJECTED, TransportOutcome.TIMED_OUT} for value in values):
            return TransportOutcome.FAILED
        return TransportOutcome.PARTIAL

    @staticmethod
    def _aggregate_registration(values: list[RegistrationOutcome], refs: tuple[str, ...]) -> RegistrationOutcome:
        if not values:
            return RegistrationOutcome.NOT_ATTEMPTED
        if refs and all(value in {RegistrationOutcome.REGISTERED} for value in values):
            return RegistrationOutcome.REGISTERED
        if refs:
            return RegistrationOutcome.PARTIAL
        if all(value == RegistrationOutcome.NOT_ATTEMPTED for value in values):
            return RegistrationOutcome.NOT_ATTEMPTED
        return RegistrationOutcome.FAILED

    @staticmethod
    def _combine_returned_scope(results: list[RouteAcquisitionResult]) -> dict:
        # Scope values are preserved as received and unioned only for a summary view.
        out: dict[str, object] = {}
        for result in results:
            for key, value in result.returned_scope.items():
                if isinstance(value, (list, tuple, set)):
                    current = out.setdefault(key, [])
                    if isinstance(current, list):
                        for item in value:
                            if item not in current:
                                current.append(item)
                elif key not in out:
                    out[key] = value
                elif out[key] != value:
                    out.setdefault("conflicting_scope_values", []).append({key: value})
        return out
