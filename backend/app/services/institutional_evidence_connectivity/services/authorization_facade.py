"""Fail-closed authorization evaluation; no credential material enters IEC requests."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from ..contracts.authorization import AuthorizationGrant
from ..contracts.common import AuthorizationDenied
from ..contracts.request import EvidenceAcquisitionRequest, EvidenceRequirement
from ..contracts.common import MetricPolicy
from ..contracts.topology import SourceNode


@dataclass(frozen=True, slots=True)
class AuthorizationDecision:
    allowed: bool
    grant_ref: str | None
    reason_codes: tuple[str, ...]
    evaluated_at: datetime


class AuthorizationFacade:
    """Checks workspace, profile, source, purpose, family, fields, time, expiry and revocation."""

    def __init__(self, clock=None) -> None:
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def evaluate(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        requirement: EvidenceRequirement,
        source: SourceNode,
        grants: Iterable[AuthorizationGrant],
        operation: str = "READ_EVIDENCE",
        allow_partial_scope: bool = False,
    ) -> AuthorizationDecision:
        now = self._clock()
        applicable = [
            grant for grant in grants
            if grant.workspace_id == request.workspace_id
            and grant.institutional_profile_id == request.institutional_profile_id
            and (source.source_node_id in grant.source_node_ids or source.psc_id in grant.psc_ids)
        ]
        reasons: list[str] = []
        if source.workspace_id != request.workspace_id or source.institutional_profile_id != request.institutional_profile_id:
            return AuthorizationDecision(False, None, ("TENANT_OR_PROFILE_MISMATCH",), now)
        if not applicable:
            return AuthorizationDecision(False, None, ("NO_GRANT_FOR_SOURCE",), now)

        request_start = requirement.time_scope.start
        request_end = requirement.time_scope.end
        for grant in sorted(applicable, key=lambda item: item.grant_id):
            grant_reasons: list[str] = []
            if grant.state.upper() != "ACTIVE":
                grant_reasons.append("GRANT_NOT_ACTIVE")
            if grant.revoked_at is not None and now >= grant.revoked_at:
                grant_reasons.append("GRANT_REVOKED")
            if now < grant.effective_from:
                grant_reasons.append("GRANT_NOT_YET_EFFECTIVE")
            if grant.expires_at is not None and now >= grant.expires_at:
                grant_reasons.append("GRANT_EXPIRED")
            if not grant.read_only:
                grant_reasons.append("READ_ONLY_GRANT_REQUIRED")
            if operation not in grant.operations:
                grant_reasons.append("OPERATION_NOT_AUTHORIZED")
            if request.authorization_scope_ref and request.authorization_scope_ref != grant.authorization_scope_ref:
                grant_reasons.append("AUTHORIZATION_SCOPE_REFERENCE_MISMATCH")
            if requirement.evidence_family not in grant.evidence_families:
                grant_reasons.append("EVIDENCE_FAMILY_NOT_AUTHORIZED")
            raw_records_required = requirement.source_metric_policy != MetricPolicy.SOURCE_METRIC_ACCEPTABLE
            if raw_records_required and requirement.record_types and not set(requirement.record_types).issubset(set(grant.record_types)):
                if not bool(grant.metadata.get("allow_all_record_types", False)):
                    grant_reasons.append("RECORD_TYPE_SCOPE_MISMATCH")
            raw_fields_required = requirement.source_metric_policy != MetricPolicy.SOURCE_METRIC_ACCEPTABLE
            if raw_fields_required and requirement.required_fields and not set(requirement.required_fields).issubset(set(grant.fields)):
                if not bool(grant.metadata.get("allow_all_fields", False)):
                    grant_reasons.append("FIELD_SCOPE_MISMATCH")
            if requirement.source_metric_policy in {MetricPolicy.SOURCE_METRIC_ACCEPTABLE, MetricPolicy.RAW_AND_SOURCE_METRIC}:
                metric_keys = set(requirement.accepted_source_metric_keys)
                if metric_keys and not metric_keys.issubset(set(grant.source_metric_keys)):
                    if not bool(grant.metadata.get("allow_all_source_metrics", False)):
                        grant_reasons.append("SOURCE_METRIC_SCOPE_MISMATCH")
            requested_scope = {}
            for scope_obj in (request.scope, requirement.scope):
                for key in ("entity_ids", "account_ids", "portfolio_ids", "vehicle_ids", "strategy_ids", "instrument_ids", "jurisdictions", "currencies"):
                    requested_values = set(getattr(scope_obj, key, ()) or ())
                    if requested_values:
                        requested_scope.setdefault(key, set()).update(requested_values)
            for key, requested_values in requested_scope.items():
                allowed_values = set(grant.authorized_scope.get(key, ()) or ())
                # A source-native adapter is not an authorization bypass. If the
                # request identifies a population, the grant must authorize it. An
                # explicit wildcard is allowed for a deliberately broad read grant.
                if "*" not in allowed_values and not requested_values.issubset(allowed_values):
                    grant_reasons.append(f"SCOPE_{key.upper()}_MISMATCH")
            if request_start and grant.authorized_time_scope.start and request_start < grant.authorized_time_scope.start:
                grant_reasons.append("TIME_SCOPE_START_EXCEEDS_GRANT")
            if request_end and grant.authorized_time_scope.end and request_end > grant.authorized_time_scope.end:
                grant_reasons.append("TIME_SCOPE_END_EXCEEDS_GRANT")
            # Partial data policy can tolerate a source-history gap; it can never
            # enlarge the institution's authorization grant. Time-bound violations
            # therefore remain hard denials regardless of allow_partial_scope.
            # Licenses are enforced when the grant says a license is required by the source.
            if grant.license_reference and grant.license_state.upper() not in {"ACTIVE", "VALID"}:
                grant_reasons.append("LICENSE_NOT_ACTIVE")
            if not grant_reasons:
                return AuthorizationDecision(True, grant.grant_id, (), now)
            reasons.extend(f"{grant.grant_id}:{reason}" for reason in grant_reasons)

        return AuthorizationDecision(False, None, tuple(sorted(set(reasons))), now)

    def require_allowed(self, **kwargs) -> AuthorizationDecision:
        decision = self.evaluate(**kwargs)
        if not decision.allowed:
            raise AuthorizationDenied("Evidence acquisition blocked: " + ", ".join(decision.reason_codes))
        return decision
