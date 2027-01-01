"""Resolves claim-specific evidence requirements against PSC-backed capabilities."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from ..contracts.capability import CapabilityProfile
from ..contracts.common import AcquisitionDispatchFamily, CapabilityEvidenceBasis, HistoryCoverageState, MetricPolicy
from ..contracts.request import EvidenceRequirement


@dataclass(frozen=True, slots=True)
class CapabilityEvaluation:
    eligible: bool
    capability_ref: str
    requirement_id: str
    status: str
    available_fields: tuple[str, ...]
    missing_fields: tuple[str, ...]
    missing_record_types: tuple[str, ...]
    missing_metric_keys: tuple[str, ...]
    match_state: str
    reason_codes: tuple[str, ...]
    limitations: tuple[str, ...] = ()


class CapabilityResolver:
    def __init__(self, clock=None) -> None:
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def evaluate(
        self,
        requirement: EvidenceRequirement,
        capability: CapabilityProfile,
        *,
        allow_declared: bool = False,
        allow_partial_history: bool = False,
    ) -> CapabilityEvaluation:
        now = self._clock()
        reasons: list[str] = []
        limitations: list[str] = list(capability.limitations)
        state = capability.state.upper()
        declared_state_permitted = (
            state == "NOT_REQUESTED"
            and allow_declared
            and capability.evidence_basis == CapabilityEvidenceBasis.DECLARED
        )
        if state not in {"AVAILABLE", "SUPPORTED", "ACTIVE"} and not declared_state_permitted:
            reasons.append("CAPABILITY_NOT_AVAILABLE")
        if requirement.evidence_family not in capability.evidence_families:
            reasons.append("EVIDENCE_FAMILY_NOT_SUPPORTED")
        # Source-qualified proof alternatives must match the discovered PSC
        # capability's explicit identity/schema/adapter facts. Absence is not a
        # wildcard once a selector has been approved on the requirement.
        source_selectors = (
            ("SOURCE_PROFILE", requirement.source_profile_id, capability.metadata.get("source_profile_id")),
            (
                "SOURCE_EVIDENCE_PROFILE_VERSION",
                requirement.source_evidence_profile_version,
                capability.metadata.get("source_evidence_profile_version"),
            ),
            (
                "SOURCE_SCHEMA_VERSION",
                requirement.source_schema_version,
                capability.metadata.get("source_schema_version") or capability.metadata.get("schema_version"),
            ),
            ("SOURCE_ADAPTER_REF", requirement.source_adapter_ref, capability.metadata.get("adapter_ref")),
        )
        for reason_code, expected, observed in source_selectors:
            if expected is None:
                continue
            if reason_code == "SOURCE_EVIDENCE_PROFILE_VERSION":
                # Profile revisions are numeric contract identity, not text.
                # Never stringify one side and compare it with an integer.
                matched = (
                    isinstance(expected, int)
                    and not isinstance(expected, bool)
                    and isinstance(observed, int)
                    and not isinstance(observed, bool)
                    and observed == expected
                )
            else:
                matched = (
                    isinstance(expected, str)
                    and isinstance(observed, str)
                    and observed.strip() == expected
                )
            if not matched:
                reasons.append(f"{reason_code}_MISMATCH")
        if capability.evidence_basis == CapabilityEvidenceBasis.UNKNOWN:
            reasons.append("CAPABILITY_BASIS_UNKNOWN")
        elif capability.evidence_basis == CapabilityEvidenceBasis.DECLARED and not allow_declared:
            reasons.append("DECLARED_CAPABILITY_REQUIRES_CONFIRMATION")
        if capability.effective_from and now < capability.effective_from:
            reasons.append("CAPABILITY_NOT_YET_EFFECTIVE")
        if capability.effective_to and now >= capability.effective_to:
            reasons.append("CAPABILITY_EXPIRED")
        if capability.requires_license and capability.license_state.upper() not in {"ACTIVE", "VALID"}:
            reasons.append("SOURCE_LICENSE_NOT_ACTIVE")

        missing_types = tuple(sorted(set(requirement.record_types) - set(capability.record_types)))
        missing_fields = tuple(sorted(set(requirement.required_fields) - set(capability.fields)))
        supported_metric_keys = capability.metric_keys()
        metric_keys_required = set(requirement.accepted_source_metric_keys)
        if requirement.source_metric_policy == MetricPolicy.SOURCE_METRIC_ACCEPTABLE and not metric_keys_required:
            reasons.append("SOURCE_METRIC_KEYS_REQUIRED_BY_CONTRACT")
        missing_metrics = tuple(sorted(metric_keys_required - set(supported_metric_keys)))

        if missing_types:
            reasons.append("RECORD_TYPES_NOT_SUPPORTED")
        if missing_fields:
            reasons.append("REQUIRED_FIELDS_NOT_SUPPORTED")
        raw_support_ok = not missing_types and not missing_fields
        metric_policy = requirement.source_metric_policy
        source_metrics_ok = bool(metric_keys_required) and not missing_metrics
        if metric_policy == MetricPolicy.SOURCE_METRIC_ACCEPTABLE and not source_metrics_ok:
            reasons.append("REQUIRED_SOURCE_METRIC_NOT_SUPPORTED")
        elif metric_policy == MetricPolicy.RAW_AND_SOURCE_METRIC and (not raw_support_ok or not source_metrics_ok):
            reasons.append("RAW_AND_METRIC_SUPPORT_INCOMPLETE")

        requested_start = requirement.time_scope.start or requirement.time_scope.as_of
        requested_end = requirement.time_scope.end or requirement.time_scope.as_of

        def assess_history(label: str, state: HistoryCoverageState, available_start, available_end) -> None:
            if not (requested_start or requested_end):
                return
            if state == HistoryCoverageState.UNKNOWN:
                if allow_partial_history:
                    limitations.append(f"{label}_HISTORICAL_COVERAGE_UNKNOWN")
                else:
                    reasons.append(f"{label}_HISTORICAL_COVERAGE_UNKNOWN")
                return
            if state == HistoryCoverageState.CURRENT_ONLY:
                historical_requested = (requested_start is not None and requested_start < now) or (requested_end is not None and requested_end < now)
                if historical_requested:
                    if allow_partial_history:
                        limitations.append(f"{label}_HISTORICAL_RECORDS_NOT_DECLARED")
                    else:
                        reasons.append(f"{label}_HISTORICAL_RECORDS_NOT_SUPPORTED")
                return
            if state == HistoryCoverageState.FULL_HISTORY:
                return
            if requested_start and available_start and requested_start < available_start:
                if allow_partial_history:
                    limitations.append(f"{label}_HISTORY_STARTS_AFTER_REQUESTED_PERIOD")
                else:
                    reasons.append(f"{label}_REQUESTED_HISTORY_START_NOT_AVAILABLE")
            if requested_end and available_end and requested_end > available_end:
                if allow_partial_history:
                    limitations.append(f"{label}_HISTORY_ENDS_BEFORE_REQUESTED_PERIOD")
                else:
                    reasons.append(f"{label}_REQUESTED_PERIOD_EXCEEDS_AVAILABLE_HISTORY")

        if requirement.source_metric_policy == MetricPolicy.SOURCE_METRIC_ACCEPTABLE and metric_keys_required:
            metric_by_key = {metric.metric_key: metric for metric in capability.source_metrics}
            if source_metrics_ok:
                for metric_key in sorted(metric_keys_required):
                    metric_capability = metric_by_key[metric_key]
                    assess_history(
                        f"SOURCE_METRIC_{metric_key.upper()}", metric_capability.history_coverage_state,
                        metric_capability.history_start, metric_capability.history_end,
                    )
            else:
                assess_history("SOURCE", capability.history_coverage_state, capability.historical_start, capability.historical_end)
        else:
            assess_history("SOURCE", capability.history_coverage_state, capability.historical_start, capability.historical_end)
            if requirement.source_metric_policy == MetricPolicy.RAW_AND_SOURCE_METRIC and source_metrics_ok and metric_keys_required:
                metric_by_key = {metric.metric_key: metric for metric in capability.source_metrics}
                for metric_key in sorted(metric_keys_required):
                    metric_capability = metric_by_key[metric_key]
                    assess_history(
                        f"SOURCE_METRIC_{metric_key.upper()}", metric_capability.history_coverage_state,
                        metric_capability.history_start, metric_capability.history_end,
                    )
        if requirement.granularity:
            if capability.granularities:
                # Canonical UCS requirements commonly use enum-style uppercase
                # tokens (e.g. TRANSACTION), while source contracts use lowercase
                # labels (e.g. transaction). Compare normalized tokens without
                # rewriting the source-declared value stored in PSC.
                requested_granularity = str(requirement.granularity).strip().casefold()
                available_granularities = {
                    str(value).strip().casefold() for value in capability.granularities
                }
                if requested_granularity not in available_granularities:
                    reasons.append("REQUIRED_GRANULARITY_NOT_SUPPORTED")
            elif capability.dispatch_family == AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER:
                # A family-scoped institutional declaration that omits granularity
                # cannot prove it supports a claim's requested temporal resolution.
                # Keep legacy behavior for existing engine capability profiles.
                reasons.append("REQUIRED_GRANULARITY_NOT_DECLARED")

        # A missing raw field may be satisfied by an accepted source metric only when
        # the requirement explicitly allows that alternative. This does not verify it.
        unresolved = list(reasons)
        if metric_policy == MetricPolicy.SOURCE_METRIC_ACCEPTABLE and source_metrics_ok:
            unresolved = [r for r in unresolved if r not in {"REQUIRED_SOURCE_METRIC_NOT_SUPPORTED", "RECORD_TYPES_NOT_SUPPORTED", "REQUIRED_FIELDS_NOT_SUPPORTED"}]
        eligible = not unresolved
        status = "ELIGIBLE" if eligible else "INELIGIBLE"
        return CapabilityEvaluation(
            eligible=eligible,
            capability_ref=capability.capability_id,
            requirement_id=requirement.requirement_id,
            status=status,
            available_fields=tuple(sorted(set(requirement.required_fields) & set(capability.fields))),
            missing_fields=missing_fields,
            missing_record_types=missing_types,
            missing_metric_keys=missing_metrics,
            match_state=("MATCH" if eligible else "NO_MATCH"),
            reason_codes=tuple(sorted(set(reasons))),
            limitations=tuple(sorted(set(limitations))),
        )
