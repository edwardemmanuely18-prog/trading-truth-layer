"""Read-model creation for requested/supported/accessed/returned/registered coverage."""
from __future__ import annotations

from typing import Iterable
import uuid

from ..contracts.coverage import CoverageItem, CoverageSnapshot
from ..contracts.result import EvidenceAcquisitionResult
from ..contracts.request import EvidenceAcquisitionRequest, EvidenceScope, TimeScope


class CoverageService:
    """Coverage is descriptive. It does not issue claim sufficiency or verification verdicts."""

    def __init__(self, *, id_factory=None) -> None:
        self._id_factory = id_factory or (lambda: f"coverage:{uuid.uuid4()}")

    def build_snapshot(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        items: Iterable[CoverageItem],
        run_id: str | None = None,
        version: int = 1,
    ) -> CoverageSnapshot:
        items = tuple(items)
        known_requirement_ids = {req.requirement_id for req in request.requirements}
        unknown = sorted({item.requirement_id for item in items} - known_requirement_ids)
        if unknown:
            raise ValueError(f"coverage contains unknown requirement IDs: {', '.join(unknown)}")
        time_scopes = {(
            req.time_scope.start, req.time_scope.end, req.time_scope.as_of
        ) for req in request.requirements}
        common_time_scope = request.requirements[0].time_scope if len(time_scopes) == 1 else TimeScope()
        return CoverageSnapshot(
            snapshot_id=self._id_factory(),
            workspace_id=request.workspace_id,
            institutional_profile_id=request.institutional_profile_id,
            request_id=request.request_id,
            run_id=run_id,
            scope=request.scope,
            time_scope=common_time_scope,
            items=items,
            version=version,
            metadata={
                "contract_name": request.contract_name,
                "contract_version": request.contract_version,
                "coverage_is_not_claim_sufficiency": True,
                "requirements_in_request": len(request.requirements),
                "requirement_time_scopes_differ": len(time_scopes) > 1,
            },
        )

    def items_from_result(self, *, request: EvidenceAcquisitionRequest, result: EvidenceAcquisitionResult) -> tuple[CoverageItem, ...]:
        """Project per-route outcomes into coverage without computing verification/sufficiency."""
        if (result.request_id != request.request_id
            or result.workspace_id != request.workspace_id
            or result.institutional_profile_id != request.institutional_profile_id):
            raise ValueError("result/request tenant, profile or identity mismatch")
        requirements = {req.requirement_id: req for req in request.requirements}
        items: list[CoverageItem] = []
        for route_result in result.route_results:
            for outcome in route_result.coverage:
                requirement = requirements.get(outcome.requirement_id)
                if requirement is None:
                    raise ValueError(f"result contains unknown requirement {outcome.requirement_id!r}")
                items.append(CoverageItem(
                    requirement_id=outcome.requirement_id,
                    evidence_family=requirement.evidence_family,
                    availability_state=outcome.availability_state,
                    requested=outcome.requested,
                    capability_supported=outcome.supported,
                    access_authorized=outcome.authorized,
                    returned=outcome.returned,
                    registered=outcome.registered,
                    expected_fields=requirement.required_fields,
                    observed_fields=outcome.observed_fields,
                    expected_record_types=requirement.record_types,
                    observed_record_types=outcome.observed_record_types,
                    requested_period=requirement.time_scope,
                    returned_period=outcome.returned_period or route_result.returned_time_scope or TimeScope(),
                    request_scope=request.scope,
                    requirement_scope=requirement.scope,
                    returned_scope=route_result.returned_scope,
                    registered_evidence_refs=route_result.registered_evidence_refs,
                    registered_source_metric_refs=outcome.registered_source_metric_refs or route_result.registered_source_metric_refs,
                    source_metric_keys=outcome.source_metric_keys_returned,
                    reason_codes=outcome.reason_codes,
                    limitations=outcome.limitations + route_result.limitations,
                    source_node_id=route_result.source_node_id,
                    route_id=route_result.route_id,
                    proof_alternative_group_id=requirement.proof_alternative_group_id,
                    proof_alternative_id=requirement.proof_alternative_id,
                    minimum_independent_sources=requirement.minimum_independent_sources,
                    source_metric_policy=requirement.source_metric_policy.value,
                    required_source_metric_keys=requirement.accepted_source_metric_keys,
                ))
        # Every requested requirement appears in coverage, including requirements for
        # which no authorized route/result exists. Missing acquisition is not invisible.
        represented = {item.requirement_id for item in items}
        unrouteable = set(result.metadata.get("unrouteable_requirement_ids", ()))
        rejection_map: dict[str, set[str]] = {}
        for rejection in result.metadata.get("route_plan_rejections", ()) or ():
            if not isinstance(rejection, dict):
                continue
            req_id = str(rejection.get("requirement_id", ""))
            rejection_map.setdefault(req_id, set()).update(str(code) for code in rejection.get("reason_codes", ()) or ())
        for requirement in request.requirements:
            if requirement.requirement_id in represented:
                continue
            reasons = tuple(sorted(rejection_map.get(requirement.requirement_id, set())))
            if not reasons:
                reasons = ("NO_ROUTE_PLANNED",)
            items.append(CoverageItem(
                requirement_id=requirement.requirement_id,
                evidence_family=requirement.evidence_family,
                availability_state="NOT_OBSERVED",
                requested=True,
                capability_supported=None,
                access_authorized=None,
                returned=False,
                registered=False,
                expected_fields=requirement.required_fields,
                expected_record_types=requirement.record_types,
                requested_period=requirement.time_scope,
                request_scope=request.scope,
                requirement_scope=requirement.scope,
                reason_codes=reasons,
                limitations=("NO_ACQUISITION_RESULT_AVAILABLE_FOR_REQUIREMENT",),
                proof_alternative_group_id=requirement.proof_alternative_group_id,
                proof_alternative_id=requirement.proof_alternative_id,
                minimum_independent_sources=requirement.minimum_independent_sources,
                source_metric_policy=requirement.source_metric_policy.value,
                required_source_metric_keys=requirement.accepted_source_metric_keys,
            ))
        return tuple(items)

    @staticmethod
    def item_from_outcome(
        *,
        requirement_id: str,
        evidence_family: str,
        availability_state: str,
        requested: bool = True,
        capability_supported: bool | None = None,
        access_authorized: bool | None = None,
        returned: bool = False,
        registered: bool = False,
        expected_fields: tuple[str, ...] = (),
        observed_fields: tuple[str, ...] = (),
        expected_record_types: tuple[str, ...] = (),
        observed_record_types: tuple[str, ...] = (),
        registered_evidence_refs: tuple[str, ...] = (),
        source_metric_keys: tuple[str, ...] = (),
        reason_codes: tuple[str, ...] = (),
        limitations: tuple[str, ...] = (),
        requested_period: TimeScope | None = None,
        returned_period: TimeScope | None = None,
        request_scope=None,
        requirement_scope=None,
        returned_scope: dict | None = None,
        source_node_id: str | None = None,
        route_id: str | None = None,
        registered_source_metric_refs: tuple[str, ...] = (),
        proof_alternative_group_id: str | None = None,
        proof_alternative_id: str | None = None,
        minimum_independent_sources: int = 1,
        source_metric_policy: str = "RAW_EVIDENCE_REQUIRED",
        required_source_metric_keys: tuple[str, ...] = (),
    ) -> CoverageItem:
        return CoverageItem(
            requirement_id=requirement_id,
            evidence_family=evidence_family,
            availability_state=availability_state,
            requested=requested,
            capability_supported=capability_supported,
            access_authorized=access_authorized,
            returned=returned,
            registered=registered,
            expected_fields=expected_fields,
            observed_fields=observed_fields,
            expected_record_types=expected_record_types,
            observed_record_types=observed_record_types,
            registered_evidence_refs=registered_evidence_refs,
            registered_source_metric_refs=registered_source_metric_refs,
            source_metric_keys=source_metric_keys,
            reason_codes=reason_codes,
            limitations=limitations,
            requested_period=requested_period or TimeScope(),
            returned_period=returned_period or TimeScope(),
            request_scope=request_scope or EvidenceScope(),
            requirement_scope=requirement_scope or EvidenceScope(),
            returned_scope=returned_scope or {},
            source_node_id=source_node_id,
            route_id=route_id,
            proof_alternative_group_id=proof_alternative_group_id,
            proof_alternative_id=proof_alternative_id,
            minimum_independent_sources=minimum_independent_sources,
            source_metric_policy=source_metric_policy,
            required_source_metric_keys=required_source_metric_keys,
        )
