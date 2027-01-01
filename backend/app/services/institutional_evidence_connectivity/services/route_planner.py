"""Deterministic, requirement-driven route planning without a universal source ranking."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable
import uuid

from ..contracts.authorization import AuthorizationGrant
from ..contracts.capability import CapabilityProfile
from ..contracts.common import AcquisitionDispatchFamily, MetricPolicy, RouteSelectionMode, EXISTING_ACQUISITION_ENGINES, to_primitive
from ..contracts.request import EvidenceAcquisitionRequest, EvidenceRequirement
from ..contracts.route import AcquisitionRoute
from ..contracts.source_environment import source_node_environment, source_node_is_institutional
from ..contracts.topology import SourceNode
from .authorization_facade import AuthorizationFacade
from .capability_resolver import CapabilityEvaluation, CapabilityResolver


@dataclass(frozen=True, slots=True)
class RouteRejection:
    requirement_id: str
    source_node_id: str
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RoutePlan:
    request_id: str
    routes: tuple[AcquisitionRoute, ...]
    rejections: tuple[RouteRejection, ...]
    requirement_evaluations: tuple[CapabilityEvaluation, ...]
    unrouteable_requirement_ids: tuple[str, ...]


class RoutePlanner:
    def __init__(
        self,
        authorization: AuthorizationFacade,
        capabilities: CapabilityResolver | None = None,
        *,
        id_factory=None,
    ) -> None:
        self.authorization = authorization
        self.capabilities = capabilities or CapabilityResolver()
        self._id_factory = id_factory or (lambda: f"route:{uuid.uuid4()}")

    def plan(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        sources: Iterable[SourceNode],
        capabilities: Iterable[CapabilityProfile],
        grants: Iterable[AuthorizationGrant],
        operation: str = "READ_EVIDENCE",
    ) -> RoutePlan:
        source_list = tuple(source for source in sources
                            if source.workspace_id == request.workspace_id
                            and source.institutional_profile_id == request.institutional_profile_id
                            and source.state.upper() not in {"REVOKED", "ARCHIVED", "SUSPENDED"})
        if request.eligible_source_ids:
            allowed_source_ids = set(request.eligible_source_ids)
            source_list = tuple(source for source in source_list if source.source_node_id in allowed_source_ids)
        capability_by_source: dict[str, list[CapabilityProfile]] = {}
        for capability in capabilities:
            if capability.workspace_id == request.workspace_id and capability.institutional_profile_id == request.institutional_profile_id:
                capability_by_source.setdefault(capability.source_node_id, []).append(capability)
        grant_list = tuple(grants)
        routes: list[AcquisitionRoute] = []
        rejections: list[RouteRejection] = []
        evaluations: list[CapabilityEvaluation] = []
        unrouteable: list[str] = []
        policy = request.route_policy

        for requirement in request.requirements:
            routes_before_requirement = len(routes)
            eligible_candidates: list[tuple[SourceNode, CapabilityProfile, CapabilityEvaluation, str]] = []
            for source in sorted(source_list, key=lambda item: item.source_node_id):
                # Apply the canonical claim's deployment-environment boundary before
                # capability evaluation, grant selection and route creation. It applies
                # only to institutional source systems; broker account environments are
                # not reinterpreted as institutional deployment environments.
                resolved_source_environment = None
                if request.source_environment_scope is not None and source_node_is_institutional(source):
                    resolved_source_environment, _environment_label = source_node_environment(source)
                    if not request.source_environment_scope.allows(resolved_source_environment):
                        if resolved_source_environment == "UNKNOWN":
                            reason = "SOURCE_ENVIRONMENT_UNRESOLVED"
                        elif request.source_environment_scope.mode.value == "INCLUDE":
                            reason = "SOURCE_ENVIRONMENT_OUTSIDE_INCLUDE_SCOPE"
                        else:
                            reason = "SOURCE_ENVIRONMENT_EXCLUDED_BY_CLAIM_SCOPE"
                        rejections.append(RouteRejection(
                            requirement.requirement_id,
                            source.source_node_id,
                            (reason,),
                        ))
                        continue
                matching = [cap for cap in capability_by_source.get(source.source_node_id, ())
                            if cap.psc_id == source.psc_id
                            and requirement.evidence_family in cap.evidence_families]
                if requirement.proof_alternative_id:
                    # A source-qualified proof alternative may use only the exact
                    # approved adapter binding declared by its mapping. A different
                    # compatible capability is not an acceptable substitute.
                    from ..contracts.common import AcquisitionDispatchFamily
                    expected_adapter_ref = str(requirement.source_adapter_ref or "").strip()
                    matching = [
                        cap for cap in matching
                        if expected_adapter_ref
                        and str(cap.metadata.get("adapter_ref") or "").strip() == expected_adapter_ref
                        and cap.dispatch_family == AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER
                    ]
                    if not matching:
                        rejections.append(RouteRejection(
                            requirement.requirement_id,
                            source.source_node_id,
                            ("PROOF_ALTERNATIVE_ADAPTER_BINDING_MISMATCH",),
                        ))
                        continue
                if not matching:
                    rejections.append(RouteRejection(requirement.requirement_id, source.source_node_id, ("NO_MATCHING_CAPABILITY_PROFILE",)))
                    continue
                # If multiple profiles cover a family, evaluate each and choose the best
                # explicit capability match; lexical capability id is only a tie-break.
                evaluated = [
                    (cap, self.capabilities.evaluate(
                        requirement, cap,
                        allow_declared=policy.allow_declared_capabilities,
                        allow_partial_history=policy.allow_partial_history,
                    )) for cap in matching
                ]
                preferred_engine_rank = {name: index for index, name in enumerate(policy.preferred_engine_order)}
                evaluated.sort(key=lambda pair: (
                    not pair[1].eligible,
                    min((preferred_engine_rank.get(name, len(preferred_engine_rank)) for name in pair[0].acquisition_engines), default=len(preferred_engine_rank)),
                    len(pair[1].reason_codes),
                    len(pair[1].missing_fields) + len(pair[1].missing_record_types) + len(pair[1].missing_metric_keys),
                    pair[0].capability_id,
                ))
                cap, cap_eval = evaluated[0]
                evaluations.append(cap_eval)
                if not cap_eval.eligible:
                    rejections.append(RouteRejection(requirement.requirement_id, source.source_node_id, cap_eval.reason_codes))
                    continue
                if cap.requires_license and cap.license_state.upper() not in {"ACTIVE", "VALID"}:
                    rejections.append(RouteRejection(requirement.requirement_id, source.source_node_id, ("SOURCE_LICENSE_NOT_ACTIVE",)))
                    continue
                decision = self.authorization.evaluate(
                    request=request,
                    requirement=requirement,
                    source=source,
                    grants=grant_list,
                    operation=operation,
                    allow_partial_scope=policy.allow_partial_history,
                )
                if not decision.allowed or not decision.grant_ref:
                    rejections.append(RouteRejection(requirement.requirement_id, source.source_node_id, decision.reason_codes or ("AUTHORIZATION_DENIED",)))
                    continue
                eligible_candidates.append((source, cap, cap_eval, decision.grant_ref))

            eligible_candidates = self._ordered_candidates(eligible_candidates, policy)
            if policy.max_routes_per_requirement is not None:
                eligible_candidates = eligible_candidates[:policy.max_routes_per_requirement]
            if policy.selection_mode == RouteSelectionMode.PREFER_ORDER and policy.preferred_source_ids:
                # Preferred IDs are a declared routing policy, not a source-authority score.
                preferred_rank = {source_id: idx for idx, source_id in enumerate(policy.preferred_source_ids)}
                eligible_candidates.sort(key=lambda item: (preferred_rank.get(item[0].source_node_id, len(preferred_rank)), item[0].source_node_id))
                if policy.max_routes_per_requirement is None:
                    eligible_candidates = eligible_candidates[:1]
            if len(eligible_candidates) < requirement.minimum_independent_sources and not request.allow_partial_results:
                rejections.append(RouteRejection(
                    requirement.requirement_id,
                    "__ROUTE_PLAN__",
                    ("MINIMUM_REQUIRED_ROUTE_COUNT_NOT_MET",),
                ))
                unrouteable.append(requirement.requirement_id)
                continue
            if len(eligible_candidates) < requirement.minimum_independent_sources:
                rejections.append(RouteRejection(
                    requirement.requirement_id,
                    "__ROUTE_PLAN__",
                    ("MINIMUM_REQUIRED_ROUTE_COUNT_NOT_MET_PARTIAL_ALLOWED",),
                ))
            if not eligible_candidates:
                unrouteable.append(requirement.requirement_id)
                continue

            for source, cap, cap_eval, grant_ref in eligible_candidates:
                selected_grant = next((item for item in grant_list if item.grant_id == grant_ref), None)
                if selected_grant is None:
                    # Defensive fail-closed guard: route selection must never
                    # outlive the concrete grant that authorized it.
                    rejections.append(RouteRejection(requirement.requirement_id, source.source_node_id, ("SELECTED_GRANT_DISAPPEARED",)))
                    continue
                raw_evidence_requested = requirement.source_metric_policy != MetricPolicy.SOURCE_METRIC_ACCEPTABLE
                if raw_evidence_requested:
                    optional_supported = set(requirement.optional_fields) & set(cap.fields)
                    grant_fields = set(selected_grant.fields)
                    grant_allows_all_fields = "*" in grant_fields or bool(selected_grant.metadata.get("allow_all_fields", False))
                    optional_authorized = optional_supported if grant_allows_all_fields else optional_supported & grant_fields
                    route_fields = tuple(sorted(set(requirement.required_fields) | optional_authorized))
                else:
                    route_fields = ()
                explanation = [
                    f"source_node={source.source_node_id} is in the request workspace and institution topology",
                    f"capability={cap.capability_id} supports evidence_family={requirement.evidence_family}",
                    f"capability_basis={cap.evidence_basis.value}",
                    f"authorization_grant={grant_ref} passed a current read-scope check",
                    "source selection used explicit route policy and deterministic IDs; no universal authority ranking was applied",
                    "IEC route count does not establish source independence; downstream reasoning must assess lineage/dependencies",
                ]
                if cap_eval.limitations:
                    explanation.extend(f"capability_limitation={lim}" for lim in cap_eval.limitations)
                # The transport method (API/SFTP/desktop bridge) is not an engine.
                # Engine binding must explicitly point to an existing acquisition path.
                adapter_ref = str(cap.metadata.get("adapter_ref") or "")
                dispatch_family = cap.dispatch_family
                route_metric_keys = (
                    requirement.accepted_source_metric_keys
                    if requirement.source_metric_policy in {MetricPolicy.SOURCE_METRIC_ACCEPTABLE, MetricPolicy.RAW_AND_SOURCE_METRIC}
                    else ()
                )
                engine_name: str | None
                if dispatch_family == AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER:
                    # This is a source-adapter dispatch path inside the shared
                    # acquisition orchestration, not a fifth acquisition engine.
                    engine_name = None
                    if not adapter_ref or not source.connection_id:
                        rejections.append(RouteRejection(
                            requirement.requirement_id,
                            source.source_node_id,
                            ("INSTITUTIONAL_SOURCE_ADAPTER_BINDING_INCOMPLETE",),
                        ))
                        continue
                else:
                    supported_engines = tuple(name for name in cap.acquisition_engines if name in EXISTING_ACQUISITION_ENGINES)
                    preferred_engines = {name: index for index, name in enumerate(policy.preferred_engine_order)}
                    engine_name = sorted(supported_engines, key=lambda name: (preferred_engines.get(name, len(preferred_engines)), name))[0] if supported_engines else None
                    if not engine_name or not adapter_ref:
                        rejections.append(RouteRejection(requirement.requirement_id, source.source_node_id, ("CAPABILITY_HAS_NO_EXISTING_ENGINE_OR_ADAPTER_BINDING",)))
                        continue
                routes.append(AcquisitionRoute(
                    route_id=self._id_factory(),
                    workspace_id=request.workspace_id,
                    institutional_profile_id=request.institutional_profile_id,
                    request_id=request.request_id,
                    requirement_id=requirement.requirement_id,
                    source_node_id=source.source_node_id,
                    psc_id=source.psc_id,
                    connection_id=source.connection_id,
                    engine_name=engine_name,
                    adapter_ref=adapter_ref,
                    authorization_grant_ref=grant_ref,
                    capability_ref=cap.capability_id,
                    capability_evidence_basis=cap.evidence_basis.value,
                    selected_by_policy=policy.selection_mode.value,
                    selection_explanation=tuple(explanation),
                    requested_scope={
                        "request_scope": to_primitive(request.scope),
                        "requirement_scope": to_primitive(requirement.scope),
                        "source_environment_scope": (
                            request.source_environment_scope.to_dict()
                            if request.source_environment_scope is not None
                            else None
                        ),
                        "selected_institutional_source_environment": resolved_source_environment,
                    },
                    requested_time_scope=requirement.time_scope,
                    requested_fields=route_fields,
                    requested_record_types=requirement.record_types if raw_evidence_requested else (),
                    requested_metric_keys=route_metric_keys,
                    dispatch_family=dispatch_family,
                    metadata={
                        "proof_alternative_group_id": requirement.proof_alternative_group_id,
                        "proof_alternative_id": requirement.proof_alternative_id,
                        "source_profile_id": requirement.source_profile_id,
                        "source_evidence_profile_version": requirement.source_evidence_profile_version,
                        "source_schema_version": requirement.source_schema_version,
                        "source_adapter_ref": requirement.source_adapter_ref,
                        **(
                            {
                                "institutional_source_environment": resolved_source_environment,
                                "source_environment_scope": (
                                    request.source_environment_scope.to_dict()
                                    if request.source_environment_scope is not None else None
                                ),
                                "source_environment_classification_version": (
                                    request.source_environment_scope.classification_version
                                    if request.source_environment_scope is not None else None
                                ),
                            }
                            if source_node_is_institutional(source)
                            else {}
                        ),
                    },
                ))

            if len(routes) == routes_before_requirement:
                unrouteable.append(requirement.requirement_id)

        # Proof alternatives are OR branches of one semantic obligation.
        # A branch is routeable only when it meets its own minimum independent
        # route count. allow_partial_results may return partial acquisitions for
        # diagnostics, but a partial branch must never satisfy the OR group.
        requirements_by_id = {item.requirement_id: item for item in request.requirements}
        source_ids_by_requirement: dict[str, set[str]] = {}
        for route in routes:
            source_ids_by_requirement.setdefault(route.requirement_id, set()).add(route.source_node_id)

        alternative_groups: dict[str, set[str]] = {}
        for requirement in request.requirements:
            if requirement.proof_alternative_group_id:
                alternative_groups.setdefault(requirement.proof_alternative_group_id, set()).add(requirement.requirement_id)

        routeable_groups: set[str] = set()
        for group_id, requirement_ids in alternative_groups.items():
            group_has_complete_branch = any(
                len(source_ids_by_requirement.get(requirement_id, set()))
                >= requirements_by_id[requirement_id].minimum_independent_sources
                for requirement_id in requirement_ids
            )
            if group_has_complete_branch:
                routeable_groups.add(group_id)
            else:
                # The semantic requirement is still unrouteable even when
                # partial-result mode emitted one or more diagnostic routes.
                unrouteable.extend(requirement_ids)

        if routeable_groups:
            routeable_alternative_ids = set().union(
                *(alternative_groups[group_id] for group_id in routeable_groups)
            )
            unrouteable = [
                requirement_id for requirement_id in unrouteable
                if requirement_id not in routeable_alternative_ids
            ]

        return RoutePlan(
            request_id=request.request_id,
            routes=tuple(routes),
            rejections=tuple(rejections),
            requirement_evaluations=tuple(evaluations),
            unrouteable_requirement_ids=tuple(sorted(set(unrouteable))),
        )

    @staticmethod
    def _ordered_candidates(candidates, policy):
        preferred_source_rank = {source_id: index for index, source_id in enumerate(policy.preferred_source_ids)}
        preferred_engine_rank = {engine: index for index, engine in enumerate(policy.preferred_engine_order)}
        # Explicit preferences first, then stable source/capability IDs. No authority score.
        return sorted(candidates, key=lambda item: (
            preferred_source_rank.get(item[0].source_node_id, len(preferred_source_rank)),
            min((preferred_engine_rank.get(name, len(preferred_engine_rank)) for name in item[1].acquisition_engines), default=len(preferred_engine_rank)),
            item[0].source_node_id,
            item[1].capability_id,
        ))
