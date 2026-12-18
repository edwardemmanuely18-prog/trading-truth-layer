"""Governed source-metric applicability, alternative resolution and findings.

Claim-level metric applicability is not itself permission to replace a mandatory
class. The versioned requirement-alternative catalog controls exact target
substitution; native mapping, eligibility, scope, period, and verification remain
separately governed.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping
from datetime import date, datetime, timezone
from typing import Any

from .evidence_taxonomy import canonical_evidence_type
from .requirement_metric_alternative_policy import (
    METRIC_ALTERNATIVE_CATALOG_VERSION,
    resolve_requirement_metric_keys,
)


# Explicit, source-native key applicability candidates for known institutional
# metric families. Claim Operations consumes these only as supporting evidence.
# Exact source adapter/schema/native-key approval remains governed by
# source_native_contract_v2.MappingRule.
REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION = "TTL-REQUIREMENT-ALTERNATIVES-V3"


SOURCE_METRIC_CLAIM_APPLICABILITY: dict[str, tuple[str, ...]] = {
    "account_count": ("IDENTITY",),
    "ownership_percentage": ("IDENTITY",),
    "beneficial_owner_count": ("IDENTITY",),
    "ownership_concentration_pct": ("IDENTITY",),
    "active_authorized_person_count": ("IDENTITY",),
    "kyc_refresh_completion_pct": ("IDENTITY",),
    "sanctions_unresolved_match_count": ("IDENTITY", "COMPLIANCE"),
    "onboarding_cycle_hours": ("IDENTITY", "DUE_DILIGENCE"),

    "uptime_ratio": ("INFRASTRUCTURE",),
    # These canonical metric definitions are intentionally more specific than
    # a generic uptime ratio. Only their exact target-specific catalog rules may
    # substitute for the corresponding Infrastructure requirement.
    "authentication_success_rate": ("INFRASTRUCTURE",),
    "connection_availability_ratio": ("INFRASTRUCTURE",),
    "gateway_availability_ratio": ("INFRASTRUCTURE",),
    "session_continuity_ratio": ("INFRASTRUCTURE",),
    "incident_count": ("INFRASTRUCTURE",),
    "recovery_time": ("INFRASTRUCTURE",),
    "vendor_critical_service_count": ("INFRASTRUCTURE",),
    "recovery_time_objective_minutes": ("INFRASTRUCTURE",),
    "continuity_open_issue_count": ("INFRASTRUCTURE",),
    "privileged_access_review_pct": ("INFRASTRUCTURE",),
    "patch_compliance_pct": ("INFRASTRUCTURE",),
    "security_incident_containment_minutes": ("INFRASTRUCTURE",),

    "nav": ("FINANCIAL",),
    "cash_balance": ("FINANCIAL",),
    "leverage_ratio": ("FINANCIAL", "RISK"),
    "nav_reconciliation_break_usd": ("FINANCIAL", "INTEGRITY"),
    "monthly_net_flow_usd": ("FINANCIAL",),
    "valuation_observation_count": ("FINANCIAL",),
    "fee_accrual_usd": ("FINANCIAL",),
    "outstanding_payables_usd": ("FINANCIAL",),
    "financial_audit_open_findings": ("FINANCIAL", "GOVERNANCE"),

    "source_reported_return": ("TRADING",),
    "source_reported_drawdown": ("TRADING", "RISK"),
    "source_reported_win_rate": ("TRADING",),
    "strategy_gross_return_ratio": ("TRADING",),
    "strategy_net_return_ratio": ("TRADING",),
    "benchmark_return_ratio": ("TRADING",),
    "execution_benchmark_hit_pct": ("TRADING",),
    "average_slippage_bps": ("TRADING",),
    "borrow_fee_usd": ("TRADING", "FINANCIAL"),
    "portfolio_active_holding_count": ("TRADING", "RISK"),
    "asset_class_allocation_ratio": ("TRADING", "RISK"),
    "strategy_allocation_ratio": ("TRADING", "RISK"),

    "source_var": ("RISK",),
    "var_99_1d": ("RISK",),
    "source_stress_loss": ("RISK",),
    "stress_loss": ("RISK",),
    "gross_exposure": ("RISK", "TRADING"),
    "net_exposure": ("RISK", "TRADING"),
    "liquidity_stress_loss_usd": ("RISK",),
    "liquidity_liquidation_days": ("RISK",),
    "counterparty_net_exposure_usd": ("RISK",),
    "collateral_haircut_ratio": ("RISK",),
    "factor_exposure_usd": ("RISK",),
    "risk_model_open_findings": ("RISK", "GOVERNANCE"),
    "top_five_concentration_pct": ("RISK",),
    "risk_limit_utilization_ratio": ("RISK",),
    "portfolio_liquidation_days_95pct": ("RISK",),
    "benchmark_tracking_error_ratio": ("RISK", "TRADING"),
    "portfolio_gross_exposure_usd": ("RISK", "TRADING"),
    "portfolio_net_exposure_usd": ("RISK", "TRADING"),

    "approval_cycle_time": ("GOVERNANCE",),
    "open_exception_count": ("GOVERNANCE",),
    "open_conflict_register_count": ("GOVERNANCE", "INTEGRITY"),
    "committee_decision_latency_days": ("GOVERNANCE",),
    "delegated_authority_exception_count": ("GOVERNANCE", "IDENTITY"),
    "policy_attestation_pct": ("GOVERNANCE", "COMPLIANCE"),
    "key_person_change_notification_lag_days": ("GOVERNANCE", "IDENTITY"),
    "control_owner_actions_open": ("GOVERNANCE",),

    "review_completion_ratio": ("DUE_DILIGENCE",),
    "open_item_count": ("DUE_DILIGENCE",),
    "operational_dd_completion_pct": ("DUE_DILIGENCE",),
    "operational_dd_critical_finding_count": ("DUE_DILIGENCE",),
    "investment_dd_completion_pct": ("DUE_DILIGENCE",),
    "vendor_dd_open_issue_count": ("DUE_DILIGENCE", "INFRASTRUCTURE"),
    "dd_remediation_overdue_count": ("DUE_DILIGENCE", "GOVERNANCE"),
    "questionnaire_completion_ratio": ("DUE_DILIGENCE",),

    "disclosure_completeness_ratio": ("TRANSPARENCY",),
    "publication_latency": ("TRANSPARENCY",),
    "investor_reporting_timeliness_pct": ("TRANSPARENCY",),
    "holdings_disclosure_coverage_pct": ("TRANSPARENCY",),
    "valuation_exception_disclosure_count": ("TRANSPARENCY", "FINANCIAL"),
    "report_correction_latency_hours": ("TRANSPARENCY", "INTEGRITY"),
    "report_schedule_completion_pct": ("TRANSPARENCY",),
    "methodology_version_age_days": ("TRANSPARENCY",),

    "validation_failure_count": ("INTEGRITY",),
    "reconciliation_break_count": ("INTEGRITY", "FINANCIAL"),
    "unresolved_reconciliation_break_count": ("INTEGRITY", "FINANCIAL"),
    "reconciliation_break_value_usd": ("INTEGRITY", "FINANCIAL"),
    "data_quality_pass_pct": ("INTEGRITY",),
    "audit_event_exception_count": ("INTEGRITY", "GOVERNANCE"),
    "signature_validation_failure_count": ("INTEGRITY",),
    "access_revocation_required_count": ("INTEGRITY", "COMPLIANCE"),

    "filing_completion_ratio": ("COMPLIANCE",),
    "screening_count": ("COMPLIANCE",),
    "training_completion_ratio": ("COMPLIANCE",),
    "aml_escalated_case_count": ("COMPLIANCE",),
    "sanctions_unresolved_alert_count": ("COMPLIANCE", "IDENTITY"),
    "compliance_breach_open_count": ("COMPLIANCE",),
    "regulatory_filing_on_time_pct": ("COMPLIANCE",),
    "training_completion_pct": ("COMPLIANCE",),
    "surveillance_alert_open_count": ("COMPLIANCE",),

    "open_case_count": ("REPUTATION",),
    "resolved_case_count": ("REPUTATION",),
    "adverse_media_open_review_count": ("REPUTATION",),
    "investor_complaint_unresolved_count": ("REPUTATION",),
    "reference_check_score": ("REPUTATION",),
    "active_regulatory_action_count": ("REPUTATION", "COMPLIANCE"),
    "litigation_update_lag_days": ("REPUTATION",),
    "public_disclosure_correction_count": ("REPUTATION", "TRANSPARENCY"),
}


def claim_types_for_metric(native_key: Any) -> tuple[str, ...]:
    key = str(native_key or "").strip().lower()
    return SOURCE_METRIC_CLAIM_APPLICABILITY.get(key, ())


def source_metric_keys_for_claim(claim_type: Any) -> tuple[str, ...]:
    """Return the explicitly curated supporting metric candidates for a claim.

    This is a semantic candidate catalog, not approval of a source-native mapping.
    TVS/analytics/findings consumers still require the exact source/schema/key
    MappingRule to be approved and explicitly applicable to the current claim.
    """
    claim = _token(claim_type)
    if not claim or claim == "TRUST_INTELLIGENCE":
        return ()
    return tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if claim in claims))


def _read(obj: Any, *names: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj and obj[name] is not None:
                return obj[name]
        return default
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
    return default


def _token(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper()


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "value") and not isinstance(value, Mapping):
        try:
            return value.value
        except Exception:
            pass
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass
    return str(value)


def _finite_numeric_value(value: Any) -> bool:
    """True only for finite, non-boolean numeric source values."""
    import math
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _has_parseable_observation_time(*values: Any) -> bool:
    """Return True when at least one source-reported time can be parsed safely."""
    from datetime import date, datetime

    for value in values:
        if isinstance(value, (date, datetime)):
            return True
        if not isinstance(value, str) or not value.strip():
            continue
        candidate = value.strip()
        try:
            datetime.fromisoformat(candidate.replace("Z", "+00:00"))
            return True
        except ValueError:
            try:
                date.fromisoformat(candidate[:10])
                return True
            except ValueError:
                continue
    return False


def _source_metric_visualization_time_basis(descriptor: Mapping[str, Any]) -> str:
    """Return the exact timestamp field used by the diagnostic plotting axis."""
    from datetime import date, datetime

    for key, basis in (
        ("period_end", "PERIOD_END"),
        ("reported_at", "SOURCE_REPORTED_AT"),
        ("period_start", "PERIOD_START"),
    ):
        value = descriptor.get(key)
        if isinstance(value, (date, datetime)):
            return basis
        if isinstance(value, str) and value.strip():
            candidate = value.strip()
            try:
                datetime.fromisoformat(candidate.replace("Z", "+00:00"))
                return basis
            except ValueError:
                try:
                    date.fromisoformat(candidate[:10])
                    return basis
                except ValueError:
                    continue
    return "NOT_AVAILABLE"


def _source_metric_visualization_assessment(
    descriptor: Mapping[str, Any],
    *,
    claim_disposition: str,
    eligible_for_claim: bool,
    scope_eligible: bool,
    value_disclosed: bool,
    numeric_value: bool,
    claim: str,
) -> dict[str, Any]:
    """Describe whether a source metric may appear in diagnostic visualization.

    This is deliberately separate from claim/TVS/analytics eligibility. The
    diagnostic lane may plot individually attributed source-reported observations
    only; it never approves a mapping, joins unlike series, computes aggregates,
    or grants claim requirement credit. Authoritative graphs continue to consume
    only ELIGIBLE_SUPPORTING records through the existing analytics path.
    """
    if not scope_eligible or not value_disclosed:
        return {
            "state": "WITHHELD_SCOPE_OR_VALUE",
            "mode": "NONE",
            "graphable": False,
            "reasons": ["SOURCE_VALUE_NOT_DISCLOSED_FOR_CLAIM_SCOPE"],
        }
    if not numeric_value:
        return {
            "state": "NOT_GRAPHABLE",
            "mode": "NONE",
            "graphable": False,
            "reasons": ["SOURCE_VALUE_NOT_FINITE_NUMERIC"],
        }

    time_available = _has_parseable_observation_time(
        descriptor.get("period_end"), descriptor.get("reported_at"), descriptor.get("period_start")
    )
    identity_fields = {
        "native_key": descriptor.get("native_key"),
        "source_system_id": descriptor.get("source_system_id"),
        "source_adapter_family": descriptor.get("source_adapter_family"),
        "source_schema_version": descriptor.get("source_schema_version"),
        "source_reported_unit": descriptor.get("source_reported_unit"),
    }
    missing_identity = [name for name, value in identity_fields.items() if not str(value or "").strip()]
    if not time_available:
        missing_identity.append("source_observation_time")
    if missing_identity:
        return {
            "state": "NOT_GRAPHABLE",
            "mode": "NONE",
            "graphable": False,
            "reasons": [f"MISSING_OR_INVALID_{name.upper()}" for name in missing_identity],
        }

    # A mapping-approved metric belongs to the existing authoritative analytics
    # lane. This preview exists only to inspect source-reported observations that
    # are not eligible for that lane.
    if eligible_for_claim and claim_disposition == "ELIGIBLE_SUPPORTING":
        return {
            "state": "AUTHORITATIVE_ANALYTICS_LANE",
            "mode": "EXISTING_APPROVED_ANALYTICS",
            "graphable": False,
            "reasons": ["APPROVED_METRIC_IS_RENDERED_BY_EXISTING_ANALYTICS_PATH"],
        }

    reasons: list[str] = []
    mapping_status = str(descriptor.get("mapping_status") or "UNMAPPED").strip().upper()
    if mapping_status != "APPROVED":
        reasons.append("EXACT_SOURCE_NATIVE_MAPPING_NOT_APPROVED")
    approved_claims = tuple(
        str(value).strip().upper()
        for value in (descriptor.get("claim_types") or ())
        if str(value).strip()
    )
    if claim and claim not in approved_claims:
        reasons.append("CLAIM_APPLICABILITY_NOT_APPROVED")
    if not str(descriptor.get("source_environment") or "").strip() or str(descriptor.get("source_environment") or "").strip().upper() == "UNKNOWN":
        reasons.append("SOURCE_ENVIRONMENT_NOT_RESOLVED")
    scope = descriptor.get("scope")
    if not isinstance(scope, Mapping) or not scope:
        reasons.append("MEASUREMENT_SCOPE_NOT_RESOLVED")
    dimension = str(descriptor.get("quantity_dimension") or "").strip().upper()
    if not dimension or dimension == "UNKNOWN":
        reasons.append("QUANTITY_DIMENSION_NOT_RESOLVED")
    if not str(descriptor.get("methodology_name") or "").strip():
        reasons.append("METHODOLOGY_NOT_SUPPLIED")
    if not str(descriptor.get("methodology_version") or "").strip():
        reasons.append("METHODOLOGY_VERSION_NOT_SUPPLIED")
    if not str(descriptor.get("period_semantics") or "").strip():
        reasons.append("PERIOD_SEMANTICS_NOT_SUPPLIED")
    if not str(descriptor.get("granularity") or "").strip():
        reasons.append("GRANULARITY_NOT_SUPPLIED")
    if bool(descriptor.get("quantity_dimension_conflict")):
        reasons.append("QUANTITY_DIMENSION_CONFLICT")

    return {
        "state": "SOURCE_REPORTED_DIAGNOSTIC_ONLY",
        "mode": "INDEPENDENT_OBSERVATION_DOTS",
        "graphable": True,
        "reasons": list(dict.fromkeys(reasons or ["NOT_ELIGIBLE_FOR_CLAIM_ANALYTICS"])),
    }



def _display_only_source_attributes(
    descriptor: Mapping[str, Any],
    *,
    scope_eligible: bool,
) -> tuple[dict[str, Any], ...]:
    """Project bounded provider details only when the observation is in scope.

    The source-native descriptor has already removed raw payloads and sensitive
    field names. This second boundary preserves only the explicit display-only
    contract and prevents attributes from bypassing claim-scope disclosure.
    """
    if not scope_eligible:
        return ()

    raw_attributes = descriptor.get("source_attributes")
    if not isinstance(raw_attributes, (list, tuple)):
        return ()

    projected: list[dict[str, Any]] = []
    for raw in raw_attributes[:100]:
        if not isinstance(raw, Mapping):
            continue
        field_name = str(raw.get("field") or "").strip()
        if (
            not field_name
            or len(field_name) > 128
            or not all(character.isalnum() or character in "_.-" for character in field_name)
            or not field_name[0].isalpha()
            or raw.get("display_only") is not True
            or raw.get("requirement_eligible") is not False
        ):
            continue
        value = _jsonable(raw.get("source_reported_value"))
        if value is None:
            continue
        container = str(raw.get("source_container") or "").strip()
        if container not in {
            "source_metric",
            "institutional_source_fields",
            "institutional_source_scope",
        }:
            container = "source_metric"
        projected.append({
            "field": field_name,
            "display_label": str(raw.get("display_label") or field_name.replace("_", " ").title())[:160],
            "source_container": container,
            "source_reported_value": value,
            "value_type": str(raw.get("value_type") or "UNKNOWN")[:24].upper(),
            "presentation_role": "SOURCE_REPORTED_DETAIL",
            "semantic_status": "NOT_INFERRED_FROM_FIELD_NAME",
            "display_only": True,
            "requirement_eligible": False,
        })
    return tuple(projected)



def build_source_metric_inventory(
    eligibility: Any,
    *,
    claim_type: Any,
) -> dict[str, Any]:
    """Build a bounded inventory without conflating scope and mapping approval.

    ``scope_eligible`` means an object crossed the source/evidence scope and
    temporal eligibility boundary. ``eligible_for_claim`` means the exact
    source-native mapping is approved for this claim, the source value is
    numerically usable for metric consumers, and no quantity-dimension conflict
    exists. In-scope unmapped observations remain visible as source-reported
    facts with an explicit warning, but cannot contribute to TVS, authoritative
    analytics outputs or rule-backed findings. A separate diagnostic-visualization
    disposition may display individually attributed observations for data QA only;
    it never creates a trusted series or changes eligibility.
    """
    claim = _token(claim_type)
    records = tuple(_read(eligibility, "records", default=()) or ())
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    eligibility_meta = _read(eligibility, "metadata", default={}) or {}
    generated_at = eligibility_meta.get("generated_at") if isinstance(eligibility_meta, Mapping) else None

    for record in records:
        metadata = _read(record, "metadata", default={}) or {}
        if not isinstance(metadata, Mapping):
            continue
        descriptor = metadata.get("source_native_metric_descriptor") or metadata.get("source_native_descriptor")
        if not isinstance(descriptor, Mapping) or _token(descriptor.get("object_kind")) != "SOURCE_METRIC":
            continue

        evidence_id = str(descriptor.get("evidence_id") or _read(record, "evidence_id", default="") or "").strip()
        native_key = str(descriptor.get("native_key") or metadata.get("source_metric_key") or "").strip().lower()
        source_system = str(descriptor.get("source_system_id") or "").strip()
        schema = str(descriptor.get("source_schema_version") or "").strip()
        period_start = descriptor.get("period_start")
        period_end = descriptor.get("period_end")
        reported_at = descriptor.get("reported_at")
        raw_value = descriptor.get("source_reported_value")
        # Do not collapse distinct observations merely because key/period match.
        # Canonical evidence identity is preferred; otherwise fingerprint the
        # source identity, measurement context and exact reported value.
        stable = evidence_id
        if not stable:
            identity_doc = {
                "source_system": source_system, "schema": schema, "native_key": native_key,
                "period_start": period_start, "period_end": period_end,
                "reported_at": reported_at, "value": _jsonable(raw_value),
                "unit": descriptor.get("source_reported_unit"),
                "currency": descriptor.get("source_reported_currency"),
                "methodology_version": descriptor.get("methodology_version"),
                "scope": _jsonable(descriptor.get("scope")),
            }
            stable = hashlib.sha256(json.dumps(identity_doc, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()
        if stable in seen:
            continue
        seen.add(stable)

        candidate_claims = claim_types_for_metric(native_key)
        approved_claims = tuple(sorted({str(item).strip().upper() for item in (descriptor.get("claim_types") or ()) if str(item).strip()}))
        matches = tuple(str(item) for item in (_read(record, "matched_requirements", default=()) or ()))
        excluded_reasons = tuple(str(item) for item in (_read(record, "excluded_reasons", default=()) or ()))
        # A record's general `eligible` flag combines scope and claim-requirement
        # matching. Prefer the separate scope decision emitted by UCS. For legacy
        # test/compatibility records, infer scope only from explicit scope-exclusion
        # codes; requirement mismatch alone is not an out-of-scope reason.
        explicit_scope_eligibility_raw = metadata.get("source_metric_scope_eligible")
        scope_eligibility_explicit = isinstance(explicit_scope_eligibility_raw, bool)
        explicit_scope_reason = metadata.get("source_metric_scope_exclusion_reason")
        scope_exclusion_codes = {
            "INSTITUTIONAL_SOURCE_CONNECTION_UNRESOLVED",
            "OUTSIDE_INSTITUTIONAL_SOURCE_CONNECTION_SCOPE",
            "EXCLUDED_INSTITUTIONAL_SOURCE_CONNECTION_SCOPE",
            "SOURCE_ENVIRONMENT_UNRESOLVED",
            "OUTSIDE_SOURCE_ENVIRONMENT_SCOPE",
            "EXCLUDED_SOURCE_ENVIRONMENT",
            "SOURCE_METRIC_PERIOD_UNRESOLVED",
            "SOURCE_METRIC_PERIOD_START_OUTSIDE_SCOPE",
            "SOURCE_METRIC_PERIOD_END_OUTSIDE_SCOPE",
            "EVIDENCE_PERIOD_UNRESOLVED",
            "OUTSIDE_TEMPORAL_SCOPE",
            "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE",
            "OUTSIDE_MEMBER_SCOPE",
            "OUTSIDE_ACCOUNT_SCOPE",
            "OUTSIDE_SYMBOL_SCOPE",
            "OUTSIDE_STRATEGY_SCOPE",
            "OUTSIDE_CURRENCY_SCOPE",
            "OUTSIDE_JURISDICTION_SCOPE",
            "SCOPE_BOUNDARY_UNRESOLVED",
        }
        normalized_scope_reasons = {str(reason).strip().upper() for reason in excluded_reasons}
        if scope_eligibility_explicit:
            scope_eligible = explicit_scope_eligibility_raw
        elif explicit_scope_reason or normalized_scope_reasons.intersection(scope_exclusion_codes):
            scope_eligible = False
        else:
            scope_eligible = True
        unresolved_scope_codes = {
            "INSTITUTIONAL_SOURCE_CONNECTION_UNRESOLVED",
            "SOURCE_ENVIRONMENT_UNRESOLVED",
            "SOURCE_METRIC_PERIOD_UNRESOLVED",
            "EVIDENCE_PERIOD_UNRESOLVED",
            "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE",
            "SCOPE_BOUNDARY_UNRESOLVED",
        }
        scope_status = (
            "IN_SCOPE" if scope_eligible else
            "SCOPE_UNRESOLVED" if (
                str(explicit_scope_reason or "").strip().upper() in unresolved_scope_codes
                or bool(normalized_scope_reasons.intersection(unresolved_scope_codes))
            ) else "OUT_OF_SCOPE"
        )
        mapping_status = str(descriptor.get("mapping_status") or "UNMAPPED").strip().upper()
        mapping_reason = descriptor.get("mapping_reason")
        mapping_version = descriptor.get("mapping_version")
        mapping_fingerprint = descriptor.get("mapping_fingerprint")
        target_semantic_type = str(descriptor.get("target_semantic_type") or "").strip().upper()
        dimension_conflict = bool(descriptor.get("quantity_dimension_conflict"))
        numeric_value = _finite_numeric_value(raw_value)

        has_governed_mapping = (
            mapping_status == "APPROVED"
            and bool(mapping_version)
            and bool(mapping_fingerprint)
            and target_semantic_type in {"SOURCE_METRIC", "METRIC"}
        )
        approved_for_claim = has_governed_mapping and claim in approved_claims
        approved_mapping_conflict = (
            has_governed_mapping and bool(approved_claims)
            and claim in candidate_claims and claim not in approved_claims
        )

        if claim == "TRUST_INTELLIGENCE":
            disposition = "NOT_APPLICABLE_TO_THIS_CLAIM"
        elif scope_eligible and approved_for_claim and dimension_conflict:
            disposition = "APPROVED_MAPPING_DIMENSION_CONFLICT"
        elif scope_eligible and approved_for_claim and not numeric_value:
            disposition = "APPROVED_MAPPING_VALUE_NOT_NUMERIC"
        elif scope_eligible and approved_for_claim:
            disposition = "ELIGIBLE_SUPPORTING"
        elif scope_eligible and approved_mapping_conflict:
            disposition = "APPROVED_MAPPING_CLAIM_APPLICABILITY_CONFLICT"
        elif scope_eligible and mapping_status == "APPROVED" and not has_governed_mapping:
            disposition = "APPROVED_MAPPING_METADATA_INCOMPLETE"
        elif scope_eligible and has_governed_mapping and not approved_claims:
            disposition = "APPROVED_MAPPING_CLAIM_APPLICABILITY_MISSING"
        elif scope_eligible and claim in candidate_claims:
            disposition = "IN_SCOPE_UNMAPPED_SOURCE_METRIC"
        elif scope_eligible:
            disposition = "IN_SCOPE_UNCLASSIFIED_SOURCE_METRIC"
        elif matches:
            disposition = "MAPPED_BUT_EXCLUDED"
        elif has_governed_mapping and claim in approved_claims:
            disposition = "APPROVED_MAPPING_NOT_ELIGIBLE"
        elif claim in candidate_claims:
            disposition = "CLAIM_CANDIDATE_NOT_MAPPED_OR_ELIGIBLE"
        elif candidate_claims or approved_claims:
            disposition = "NOT_APPLICABLE_TO_THIS_CLAIM"
        elif mapping_status in {"UNMAPPED", "MAPPING_AMBIGUOUS", "MAPPING_CONTRACT_MISMATCH"}:
            disposition = "UNMAPPED_CANDIDATE"
        else:
            disposition = "NO_CLAIM_APPLICABILITY"

        # An in-scope value is viewable as an explicitly attributed source report
        # even while its mapping awaits approval. Out-of-scope values are withheld.
        source_value = raw_value if scope_eligible else None
        value_disclosed = scope_eligible and source_value is not None
        eligible_for_claim = disposition == "ELIGIBLE_SUPPORTING"
        reason_parts = [str(mapping_reason).strip()] if mapping_reason else []
        if not scope_eligible and explicit_scope_reason:
            reason_parts.append(str(explicit_scope_reason))
        if not scope_eligible and excluded_reasons:
            reason_parts.extend(reason for reason in excluded_reasons if str(reason).strip().upper() in scope_exclusion_codes)
        if scope_eligible and not bool(_read(record, "eligible", default=False)) and not matches:
            reason_parts.append("Within declared source scope, but no exact canonical claim requirement matched. Mapping and source-metric approval are evaluated separately.")
        if scope_eligible and mapping_status != "APPROVED":
            reason_parts.append("In scope, but excluded from TVS/analytics/findings until an exact server-approved source-native mapping applies to this claim.")
        if scope_eligible and dimension_conflict:
            reason_parts.append("Source quantity dimension conflicts; metric cannot contribute to TVS, analytics or findings.")
        if scope_eligible and has_governed_mapping and claim not in approved_claims:
            reason_parts.append("The approved source-native mapping does not authorize this claim type.")
        if scope_eligible and not numeric_value:
            reason_parts.append("Source-reported value is absent or non-numeric; it is not eligible for numeric scoring or graphs.")

        visualization = _source_metric_visualization_assessment(
            descriptor,
            claim_disposition=disposition,
            eligible_for_claim=eligible_for_claim,
            scope_eligible=scope_eligible,
            value_disclosed=value_disclosed,
            numeric_value=numeric_value,
            claim=claim,
        )

        # Canonical identity is granted only by the exact server-owned source
        # mapping contract. A provider/Registry metadata field or a generic
        # APPROVED SOURCE_METRIC class is not sufficient to assign a semantic
        # target key. This is the central bridge used by the requirement-alternative
        # catalog, so keep this rule deliberately fail-closed.
        mapping_identity_is_approved = (
            _token(descriptor.get("mapping_status")) == "APPROVED"
            and bool(str(descriptor.get("mapping_version") or "").strip())
            and bool(str(descriptor.get("mapping_fingerprint") or "").strip())
        )
        mapped_canonical_metric_key = descriptor.get("canonical_metric_key")
        explicit_canonical_metric_key = (
            mapped_canonical_metric_key
            if mapping_identity_is_approved and str(mapped_canonical_metric_key or "").strip()
            else None
        )
        canonical_metric_key = str(explicit_canonical_metric_key or native_key or "").strip().lower()
        canonical_metric_key_basis = (
            "SOURCE_NATIVE_MAPPING_CANONICAL_KEY"
            if explicit_canonical_metric_key is not None
            else "NATIVE_KEY_FALLBACK_REQUIRES_EXPLICIT_TARGET_ALLOWLIST"
        )
        mapping_current = bool(
            has_governed_mapping
            and mapping_version
            and mapping_fingerprint
        )
        result.append({
            "evidence_id": evidence_id or None,
            "native_key": native_key or None,
            "source_metric_key": canonical_metric_key or None,
            "canonical_metric_key_basis": canonical_metric_key_basis,
            "label": native_key.replace("_", " ").strip().title() if native_key else "Source metric",
            "source_system_id": descriptor.get("source_system_id"),
            "source_adapter_family": descriptor.get("source_adapter_family"),
            "source_schema_version": descriptor.get("source_schema_version"),
            "producer": descriptor.get("producer"),
            "producer_version": descriptor.get("producer_version"),
            "source_environment": descriptor.get("source_environment"),
            "source_reported_value": _jsonable(source_value),
            "value_disclosed": value_disclosed,
            "scope_eligible": scope_eligible,
            "scope_eligibility_explicit": scope_eligibility_explicit,
            "scope_status": scope_status,
            "mapping_current": mapping_current,
            "mapping_current_basis": (
                "ACTIVE_SERVER_SIDE_MAPPING_RESOLUTION"
                if mapping_current else "CURRENT_MAPPING_NOT_ESTABLISHED"
            ),
            "freshness_status": str(
                descriptor.get("freshness_status")
                or metadata.get("source_metric_freshness_status")
                or metadata.get("freshness_status")
                or "UNASSESSED"
            ).strip().upper(),
            "source_authority_status": str(
                descriptor.get("source_authority_status")
                or metadata.get("source_authority_status")
                or metadata.get("authority_status")
                or "UNASSESSED"
            ).strip().upper(),
            "source_authority_basis_id": (
                descriptor.get("source_authority_basis_id")
                or metadata.get("source_authority_basis_id")
                or metadata.get("authority_basis_id")
            ),
            "reconciliation_status": str(
                descriptor.get("reconciliation_status")
                or metadata.get("reconciliation_status")
                or "UNASSESSED"
            ).strip().upper(),
            "conflict_status": str(
                descriptor.get("conflict_status")
                or metadata.get("conflict_state")
                or ("CONFLICT" if str(metadata.get("conflict_state") or "").strip().upper() == "CONFLICT" else "NO_CONFLICT_REPORTED")
            ).strip().upper(),
            "independent_source_count": metadata.get("independent_source_count"),
            "source_reported_unit": descriptor.get("source_reported_unit"),
            "source_reported_currency": descriptor.get("source_reported_currency"),
            "quantity_dimension": descriptor.get("quantity_dimension"),
            "quantity_dimension_conflict": dimension_conflict,
            "metric_definition_id": descriptor.get("metric_definition_id"),
            # Keep the provider declaration distinct from any approved mapping
            # interpretation. The legacy period_semantics field remains for
            # backward compatibility and continues to mean mapping semantics.
            "source_reported_period_semantics": descriptor.get("source_reported_period_semantics"),
            "approved_mapping_period_semantics": (
                descriptor.get("period_semantics")
                if mapping_status == "APPROVED" and mapping_version and mapping_fingerprint
                else None
            ),
            "period_semantics": descriptor.get("period_semantics"),
            "source_attributes": _display_only_source_attributes(
                descriptor,
                scope_eligible=scope_eligible,
            ),
            "period_start": period_start,
            "period_end": period_end,
            "reported_at": reported_at,
            "granularity": descriptor.get("granularity"),
            "scope": _jsonable(descriptor.get("scope")) if scope_eligible else None,
            "methodology_name": descriptor.get("methodology_name"),
            "methodology_version": descriptor.get("methodology_version"),
            "input_basis": descriptor.get("input_basis"),
            "input_references": list(descriptor.get("input_references") or ()) if scope_eligible else [],
            "limitations": list(descriptor.get("limitations") or ()),
            "mapping_status": mapping_status,
            "mapping_reason": mapping_reason,
            "mapping_version": mapping_version,
            "mapping_fingerprint": mapping_fingerprint,
            "target_semantic_type": target_semantic_type or None,
            # Preserve exact server-governed cross-class target bindings through
            # inventory materialization; otherwise the lifecycle producer cannot
            # authorize a provider-native name without a global name catalog.
            "approved_requirement_targets": list(descriptor.get("approved_requirement_targets") or ()),
            "evidence_role": str(descriptor.get("evidence_role") or "SUPPORTING_ONLY_DEFAULT").strip().upper(),
            "approved_claim_types": list(approved_claims),
            "supporting_claim_candidates": list(candidate_claims),
            "claim_applicability_basis": (
                "EXACT_APPROVED_SOURCE_MAPPING_AND_CLAIM_TYPE" if eligible_for_claim
                else "EXACT_NATIVE_KEY_CLAIM_CANDIDATE_ONLY" if claim in candidate_claims
                else "NO_APPROVED_OR_EXACT_CLAIM_MAPPING"
            ),
            "claim_disposition": disposition,
            "eligible_for_claim": eligible_for_claim,
            "matched_requirements": list(matches),
            "exclusion_reasons": list(dict.fromkeys(reason_parts)),
            "source_reported_not_independently_verified": True,
            # Diagnostic graphability is not analytics eligibility.
            "diagnostic_visualization_state": visualization["state"],
            "diagnostic_visualization_mode": visualization["mode"],
            "diagnostic_visualization_graphable": visualization["graphable"],
            "diagnostic_visualization_time_basis": _source_metric_visualization_time_basis(descriptor),
            "diagnostic_visualization_reasons": visualization["reasons"],
            "generated_at": generated_at,
        })

    result.sort(key=lambda item: (str(item.get("native_key") or ""), str(item.get("source_system_id") or ""), str(item.get("period_start") or ""), str(item.get("period_end") or ""), str(item.get("evidence_id") or "")))
    counts: dict[str, int] = defaultdict(int)
    for item in result:
        counts[str(item["claim_disposition"])] += 1

    in_scope_unmapped = counts["IN_SCOPE_UNMAPPED_SOURCE_METRIC"] + counts["IN_SCOPE_UNCLASSIFIED_SOURCE_METRIC"]
    return {
        "contract_version": "TTL_SOURCE_METRIC_INVENTORY_V3",
        "claim_type": claim or None,
        "policy": "PRESERVE_SOURCE_VALUE; EXACT_CLAIM_APPLICABILITY; SCOPE_ELIGIBILITY_SEPARATE_FROM_MAPPING_APPROVAL; SOURCE_REPORT_IS_NOT_PROOF_OF_TRUTH; SOURCE_ADAPTIVE_ATTRIBUTES_ARE_DISPLAY_ONLY_AND_NEVER_GRANT_REQUIREMENT_CREDIT; DIAGNOSTIC_DOTS_DO_NOT_GRANT_ANALYTICS_OR_REQUIREMENT_CREDIT",
        "summary": {
            "source_metric_records": len(result),
            "eligible_supporting": counts["ELIGIBLE_SUPPORTING"],
            "eligible_source_reported_unmapped": in_scope_unmapped,
            "mapped_but_excluded": counts["MAPPED_BUT_EXCLUDED"] + counts["APPROVED_MAPPING_NOT_ELIGIBLE"],
            "unmapped_candidates": (
                counts["UNMAPPED_CANDIDATE"] + counts["CLAIM_CANDIDATE_NOT_MAPPED_OR_ELIGIBLE"] + in_scope_unmapped
            ),
            "mapping_metadata_incomplete": counts["APPROVED_MAPPING_METADATA_INCOMPLETE"],
            "mapping_applicability_conflicts": counts["APPROVED_MAPPING_CLAIM_APPLICABILITY_CONFLICT"],
            "mapping_applicability_missing": counts["APPROVED_MAPPING_CLAIM_APPLICABILITY_MISSING"],
            "dimension_conflicts": counts["APPROVED_MAPPING_DIMENSION_CONFLICT"],
            "non_numeric_values": counts["APPROVED_MAPPING_VALUE_NOT_NUMERIC"],
            "not_applicable_to_claim": counts["NOT_APPLICABLE_TO_THIS_CLAIM"] + counts["NO_CLAIM_APPLICABILITY"],
            "mapping_contract_approved": sum(1 for item in result if item["mapping_status"] == "APPROVED"),
            "scope_eligible_values_disclosed": sum(1 for item in result if item["scope_eligible"] and item["value_disclosed"]),
            "eligible_values_disclosed": sum(1 for item in result if item["eligible_for_claim"] and item["value_disclosed"]),
            "diagnostic_graphable_source_reported_observations": sum(1 for item in result if item["diagnostic_visualization_graphable"] and item["diagnostic_visualization_state"] == "SOURCE_REPORTED_DIAGNOSTIC_ONLY"),
            "diagnostic_graph_withheld_or_not_graphable": sum(1 for item in result if item["diagnostic_visualization_state"] in {"WITHHELD_SCOPE_OR_VALUE", "NOT_GRAPHABLE"}),
            "source_adaptive_attributes_disclosed": sum(len(item.get("source_attributes") or ()) for item in result),
        },
        "items": result,
    }


def _canonical_requirement_key(value: Any) -> str:
    return str(canonical_evidence_type(value) or "").strip().upper()


def _period_value(value: Any) -> tuple[str, Any] | None:
    """Parse only explicit date-only values or timezone-aware instants."""
    if value is None:
        return None
    raw = str(_jsonable(value) or "").strip()
    if not raw:
        return None
    try:
        if len(raw) == 10 and raw[4:5] == "-" and raw[7:8] == "-":
            return ("DATE", date.fromisoformat(raw))
        normalized = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
        instant = datetime.fromisoformat(normalized)
        if instant.tzinfo is None or instant.utcoffset() is None:
            return None
        return ("INSTANT", instant.astimezone(timezone.utc))
    except (TypeError, ValueError, OverflowError):
        return None


def _metric_period_covered(
    item: Mapping[str, Any],
    claim_scope: Any,
    *,
    allow_point_measurement: bool = False,
) -> tuple[bool, str]:
    requested_start = _read(claim_scope, "period_start", default=None)
    requested_end = _read(claim_scope, "period_end", default=None)
    if not requested_start and not requested_end:
        return False, "CLAIM_PERIOD_BOUNDARY_NOT_SUPPLIED"

    source_start = item.get("period_start")
    source_end = item.get("period_end")
    if requested_start and not source_start:
        return False, "SOURCE_PERIOD_START_NOT_SUPPLIED"
    if requested_end and not source_end:
        return False, "SOURCE_PERIOD_END_NOT_SUPPLIED"

    start_required = _period_value(requested_start) if requested_start else None
    end_required = _period_value(requested_end) if requested_end else None
    start_source = _period_value(source_start) if source_start else None
    end_source = _period_value(source_end) if source_end else None
    if (requested_start and (start_required is None or start_source is None)) or (
        requested_end and (end_required is None or end_source is None)
    ):
        return False, "DATE_OR_TIMEZONE_PRECISION_UNRESOLVED"

    # Point-measurement alternatives (for example, a cash-balance reading) may
    # be valid at a point inside the claim window when the exact catalog rule
    # expressly defines point semantics. Do not generalize this exception to
    # interval metrics, where full-period coverage remains mandatory.
    if allow_point_measurement:
        # A source may supply either a period aggregate covering the complete
        # claim window or a true point observation inside that window when the
        # catalog rule specifically describes a point measurement.
        same_precision = (
            (start_required is None or start_source is None or start_required[0] == start_source[0])
            and (end_required is None or end_source is None or end_required[0] == end_source[0])
        )
        covers_claim_window = (
            same_precision
            and (start_required is None or start_source is not None and start_source[1] <= start_required[1])
            and (end_required is None or end_source is not None and end_source[1] >= end_required[1])
        )
        if covers_claim_window:
            return True, "SOURCE_PERIOD_COVERS_DECLARED_CLAIM_PERIOD"
        if start_source is None or end_source is None or start_source != end_source:
            return False, "POINT_MEASUREMENT_INTERVAL_NOT_EXPLICIT"
        point = start_source
        if start_required and point[0] != start_required[0]:
            return False, "POINT_START_BOUNDARY_PRECISION_MISMATCH"
        if end_required and point[0] != end_required[0]:
            return False, "POINT_END_BOUNDARY_PRECISION_MISMATCH"
        if start_required and point[1] < start_required[1]:
            return False, "POINT_BEFORE_CLAIM_PERIOD"
        if end_required and point[1] > end_required[1]:
            return False, "POINT_AFTER_CLAIM_PERIOD"
        return True, "CATALOG_AUTHORIZED_POINT_MEASUREMENT_WITHIN_CLAIM_PERIOD"

    # Do not silently compare date-only periods to instants; their granularity
    # differs and a date-only endpoint does not identify a precise instant.
    if start_required and start_source and start_required[0] != start_source[0]:
        return False, "START_BOUNDARY_PRECISION_MISMATCH"
    if end_required and end_source and end_required[0] != end_source[0]:
        return False, "END_BOUNDARY_PRECISION_MISMATCH"
    if start_required and start_source and start_source[1] > start_required[1]:
        return False, "SOURCE_PERIOD_START_AFTER_CLAIM_PERIOD_START"
    if end_required and end_source and end_source[1] < end_required[1]:
        return False, "SOURCE_PERIOD_END_BEFORE_CLAIM_PERIOD_END"
    return True, "SOURCE_PERIOD_COVERS_DECLARED_CLAIM_PERIOD"


def _is_lifecycle_required_declaration(requirement: Any) -> bool:
    """Mirror the lifecycle requirement policy without importing models.

    models.py imports this module for the shared metric applicability catalog, so
    importing the model helper here would create a cycle. Missing mode metadata
    keeps legacy behavior for detached test/compatibility objects; real normalized
    acquisition rows explicitly declare ELIGIBILITY_ONLY.
    """
    level = _token(_read(requirement, "level", default=""))
    if level != "REQUIRED":
        return False
    raw_mode = _read(requirement, "lifecycle_enforcement", default=None)
    if raw_mode is None:
        # Compatibility for detached pre-policy profile objects. Persisted/current
        # EvidenceRequirement instances carry an explicit enforcement marker.
        return True
    mode = _token(raw_mode) or "AUTO"
    origin = _token(_read(requirement, "origin", default=""))
    if mode == "REQUIRED":
        return True
    if mode in {"ELIGIBILITY_ONLY", "NON_BLOCKING", "NOT_REQUIRED", "DISABLED"}:
        return False
    if mode == "AUTO":
        return origin != "ACQUISITION"
    return False


def build_requirement_metric_alternatives(
    *,
    claim_type: Any,
    requirement_profile: Any,
    requirement_status: Mapping[str, Any] | None,
    source_metric_inventory: Mapping[str, Any] | None,
    claim_scope: Any = None,
    missing_required: tuple[Any, ...] = (),
) -> dict[str, Any]:
    """Materialize claim-scoped source-metric alternatives for lifecycle use.

    This is the shared producer for every direct claim type. It accepts either an
    exact server-approved source-native MappingRule that binds the metric to the
    required target, or the legacy versioned exact-pair catalog. Provider-native
    names need not be globally enumerated: target binding, claim applicability,
    mapping fingerprint, scope, period and evidence-quality checks remain required.
    A separate supporting SOURCE_METRIC class never authorizes substitution by itself.
    TRUST_INTELLIGENCE consumes lower-pillar claim states and cannot use direct
    source metrics to satisfy its cross-pillar requirements.

    The consumer lifecycle gate independently revalidates each candidate. This
    producer never mutates the underlying required-evidence status or snapshot.
    """
    claim = _token(claim_type)
    raw_status = requirement_status if isinstance(requirement_status, Mapping) else {}
    raw_inventory = source_metric_inventory if isinstance(source_metric_inventory, Mapping) else {}
    raw_items = raw_inventory.get("items", ())
    metric_items = tuple(item for item in (raw_items or ()) if isinstance(item, Mapping))
    original_rows: dict[str, dict[str, Any]] = {}
    row_key_by_type: dict[str, str] = {}
    for raw_key, raw_row in raw_status.items():
        if not isinstance(raw_row, Mapping):
            continue
        canonical = _canonical_requirement_key(raw_key)
        original_rows[str(raw_key)] = dict(raw_row)
        if canonical and canonical not in row_key_by_type:
            row_key_by_type[canonical] = str(raw_key)

    missing_target_keys = {
        _canonical_requirement_key(item)
        for item in (missing_required or ())
        if str(item or "").strip()
    }

    summary = {
        "policy_version": REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION,
        "claim_type": claim or None,
        "requirement_count": 0,
        "required_missing_count": 0,
        "target_allowlist_count": 0,
        "candidate_count": 0,
        "rejected_candidate_count": 0,
        "state": "READY",
        "direct_metric_alternatives_permitted": claim != "TRUST_INTELLIGENCE",
    }

    if claim == "TRUST_INTELLIGENCE":
        summary["state"] = "DIRECT_METRIC_ALTERNATIVES_NOT_APPLICABLE"
        return {"requirement_status": original_rows, "summary": summary}

    profile_claim = _token(_read(requirement_profile, "claim_type", default=claim))
    if not requirement_profile or profile_claim != claim:
        summary["state"] = "REQUIREMENT_PROFILE_MISSING_OR_CLAIM_TYPE_MISMATCH"
        return {"requirement_status": original_rows, "summary": summary}

    requirements = tuple(_read(requirement_profile, "requirements", default=()) or ())
    requirements_by_type: dict[str, list[Any]] = defaultdict(list)
    for requirement in requirements:
        target = _canonical_requirement_key(_read(requirement, "evidence_type", default=""))
        if target and _is_lifecycle_required_declaration(requirement):
            requirements_by_type[target].append(requirement)

    for target, declarations in sorted(requirements_by_type.items()):
        status_key = row_key_by_type.get(target)
        if not status_key:
            # Aggregate lifecycle state can report an active missing requirement
            # even when an older Registry projection omitted its per-requirement
            # status row. Synthesize only a diagnostic target row when the exact
            # REQUIRED requirement appears in the missing list; never synthesize
            # evidence or infer that a metric satisfies it.
            if target not in missing_target_keys:
                continue
            has_unconditional_required = any(
                not bool(_read(item, "conditional_required", default=False))
                for item in declarations
            )
            status_key = target
            row_key_by_type[target] = status_key
            original_rows[status_key] = {
                "active_required": True if has_unconditional_required else None,
                "required_missing": True,
                "availability_state": "NO_ELIGIBLE_EVIDENCE",
                "status_row_synthesized_for_diagnostics": True,
            }
        row = original_rows[status_key]
        summary["requirement_count"] += 1
        active_required = row.get("active_required") is True or (
            row.get("active_required") is None
            and not any(bool(_read(item, "conditional_required", default=False)) for item in declarations)
        )
        is_missing = row.get("required_missing") is True
        row["approved_alternative_evidence"] = []
        active_declarations = tuple(
            item for item in declarations
            if not bool(_read(item, "conditional_required", default=False)) or row.get("active_required") is True
        )
        allowed_key_tuple, catalog_rule, permission_source = resolve_requirement_metric_keys(
            claim,
            target,
            active_declarations,
            claim_metric_keys=source_metric_keys_for_claim(claim),
        )
        allowed_keys = set(allowed_key_tuple)
        catalog_allowed_keys = set(catalog_rule.get("permitted_metric_keys", ())) if isinstance(catalog_rule, Mapping) else set()
        explicit_profile_sets: list[set[str]] = []
        profile_modes: set[str] = set()
        for declaration in active_declarations:
            mode = _token(_read(declaration, "source_metric_alternatives_mode", default=""))
            if mode:
                profile_modes.add(mode)
            raw_profile_keys = _read(declaration, "source_metric_keys", default=()) or ()
            if isinstance(raw_profile_keys, str):
                raw_profile_keys = (raw_profile_keys,)
            keys = {str(value).strip().lower() for value in raw_profile_keys if str(value).strip()}
            if keys:
                explicit_profile_sets.append(keys)
        explicit_profile_keys = set.intersection(*explicit_profile_sets) if explicit_profile_sets else set()
        disabled_modes = {"DISABLED", "DENY", "NONE", "NO_ALTERNATIVES", "METRIC_ALTERNATIVES_DISABLED"}
        inherited_modes = {"CATALOG_DEFAULTS", "INHERIT_CATALOG", "CATALOG_POLICY", "GOVERNED_MAPPING", "MAPPING_BOUND"}
        strict_modes = {"REQUIRE_EXPLICIT_ALLOWLIST", "STRICT_EXPLICIT"}
        allowed_modes = inherited_modes | strict_modes
        invalid_modes = {mode for mode in profile_modes if mode not in disabled_modes | allowed_modes}
        profile_disabled = bool(profile_modes & disabled_modes) or bool(invalid_modes)
        profile_strict_without_keys = bool(profile_modes & strict_modes) and not explicit_profile_sets
        # Catalog-seeded source_metric_keys are compatibility defaults, not an
        # explicit ban on new provider-native names. Only STRICT_EXPLICIT modes
        # narrow governed mapping-target candidates by native key.
        profile_keys_narrow = bool(profile_modes & strict_modes) and bool(explicit_profile_sets)
        diagnostics: list[str] = []
        candidates: list[dict[str, Any]] = []
        if not isinstance(catalog_rule, Mapping):
            diagnostics.append(f"NO_LEGACY_CATALOG_RULE_FOR_CLAIM_REQUIREMENT:{claim}:{target}; governed target-bound mappings remain eligible")
        if profile_modes & disabled_modes:
            diagnostics.append("TARGET_REQUIREMENT_METRIC_ALTERNATIVES_EXPLICITLY_DISABLED")
        if invalid_modes:
            diagnostics.append("TARGET_REQUIREMENT_METRIC_ALTERNATIVES_UNKNOWN_MODE:" + ",".join(sorted(invalid_modes)))
        if profile_strict_without_keys:
            diagnostics.append("EXPLICIT_PROFILE_ALLOWLIST_REQUIRED_BUT_EMPTY")

        def _candidate_metric_key(item: Mapping[str, Any]) -> str:
            return str(item.get("canonical_metric_key") or item.get("source_metric_key") or item.get("native_key") or "").strip().lower()

        def _candidate_targets(item: Mapping[str, Any]) -> set[str]:
            values = item.get("approved_requirement_targets") or ()
            if isinstance(values, str):
                values = (values,)
            return {_token(value) for value in values if _token(value)}

        def _profile_allows_key(metric_key: str) -> bool:
            if profile_disabled or profile_strict_without_keys:
                return False
            return not profile_keys_narrow or metric_key in explicit_profile_keys

        def _has_governed_target_mapping(item: Mapping[str, Any], metric_key: str) -> bool:
            role = _token(item.get("evidence_role"))
            return (
                target in _candidate_targets(item)
                and _token(item.get("mapping_status")) == "APPROVED"
                and bool(item.get("mapping_version"))
                and bool(item.get("mapping_fingerprint"))
                and item.get("mapping_current") is True
                and role in {"REQUIRED", "REQUIREMENT_ALTERNATIVE"}
                and _profile_allows_key(metric_key)
            )

        def _has_legacy_catalog_permission(metric_key: str) -> bool:
            return bool(metric_key and metric_key in allowed_keys and not profile_disabled and not profile_strict_without_keys)

        if not active_required or not is_missing:
            row["source_metric_alternative_resolution"] = {
                "policy_version": REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION,
                "state": "NOT_ACTIVE_OR_REQUIREMENT_NOT_MISSING",
                "target_requirement": target,
                "catalog_version": catalog_rule.get("catalog_version") if isinstance(catalog_rule, Mapping) else METRIC_ALTERNATIVE_CATALOG_VERSION,
                "catalog_rule_id": catalog_rule.get("rule_id") if isinstance(catalog_rule, Mapping) else None,
                "catalog_rule_fingerprint": catalog_rule.get("catalog_fingerprint") if isinstance(catalog_rule, Mapping) else None,
                "allowed_metric_keys": sorted(allowed_keys),
                "candidate_count": 0,
                "rejected_candidates": list(dict.fromkeys(diagnostics))[:100],
            }
            continue

        summary["required_missing_count"] += 1
        if allowed_keys or any(target in _candidate_targets(item) for item in metric_items):
            summary["target_allowlist_count"] += 1
        else:
            diagnostics.append(f"NO_CATALOG_PERMISSION_OR_APPROVED_MAPPING_TARGET_FOR:{claim}:{target}")

        for item in metric_items:
            metric_key = _candidate_metric_key(item)
            if not metric_key:
                continue
            mapping_target_authorized = _has_governed_target_mapping(item, metric_key)
            catalog_authorized = _has_legacy_catalog_permission(metric_key)
            if not (mapping_target_authorized or catalog_authorized):
                if isinstance(catalog_rule, Mapping) and metric_key in explicit_profile_keys and metric_key not in catalog_allowed_keys:
                    diagnostics.append(f"{metric_key}:PROFILE_METRIC_KEYS_NOT_APPROVED_BY_CATALOG")
                candidate_targets = _candidate_targets(item)
                key_basis = _token(item.get("canonical_metric_key_basis"))
                if (
                    key_basis == "NATIVE_KEY_FALLBACK_REQUIRES_EXPLICIT_TARGET_ALLOWLIST"
                    and target not in candidate_targets
                ):
                    # Preserve an explicit diagnostic for a source metric whose
                    # canonical key came only from its native name. It may remain
                    # visible for investigation, but never becomes an approved
                    # target-bound alternative by name similarity alone.
                    diagnostics.append(
                        f"{metric_key}:NO_EXPLICIT_SERVER_CANONICAL_METRIC_MAPPING_FOR_TARGET:{target}"
                    )
                if target in candidate_targets:
                    diagnostics.append(f"{metric_key}:TARGET_MAPPING_PRESENT_BUT_MAPPING_OR_PROFILE_POLICY_NOT_ELIGIBLE")
                elif claim in {
                    str(value or "").strip().upper()
                    for value in (item.get("approved_claim_types") or ())
                    if str(value or "").strip()
                } and _token(item.get("mapping_status")) == "APPROVED":
                    diagnostics.append(f"{metric_key}:NO_EXACT_APPROVED_TARGET_BINDING_OR_LEGACY_CATALOG_PERMISSION:{target}")
                continue
            if claim not in {
                str(value or "").strip().upper()
                for value in (item.get("approved_claim_types") or ())
                if str(value or "").strip()
            }:
                diagnostics.append(f"{metric_key}:CLAIM_APPLICABILITY_NOT_APPROVED")
                continue
            if _token(item.get("mapping_status")) != "APPROVED" or not item.get("mapping_version") or not item.get("mapping_fingerprint"):
                diagnostics.append(f"{metric_key}:SOURCE_NATIVE_MAPPING_NOT_APPROVED_OR_INCOMPLETE")
                continue
            if item.get("eligible_for_claim") is not True or item.get("quantity_dimension_conflict") is True:
                diagnostics.append(f"{metric_key}:METRIC_NOT_ELIGIBLE_FOR_CLAIM_OR_DIMENSION_CONFLICT")
                continue
            explicit_scope = item.get("scope_eligibility_explicit") is True
            if not explicit_scope or item.get("scope_eligible") is not True:
                diagnostics.append(f"{metric_key}:EXPLICIT_CLAIM_SCOPE_ELIGIBILITY_NOT_ESTABLISHED")
                continue

            period_covered, period_basis = _metric_period_covered(
                item,
                claim_scope,
                allow_point_measurement=(
                    "POINT" in _token(item.get("period_semantics"))
                    or "POINT_IN_TIME" in _token(item.get("period_semantics"))
                    or (
                        isinstance(catalog_rule, Mapping)
                        and "POINT_MEASUREMENT" in _token(catalog_rule.get("semantic_relation"))
                    )
                ),
            )
            candidate = {
                "resolution_policy_version": REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION,
                "alternative_type": "SOURCE_METRIC",
                "claim_type": claim,
                "target_requirement": target,
                "target_semantic_type": "SOURCE_METRIC",
                "catalog_version": catalog_rule.get("catalog_version") if isinstance(catalog_rule, Mapping) else None,
                "catalog_rule_id": catalog_rule.get("rule_id") if isinstance(catalog_rule, Mapping) else None,
                "catalog_rule_fingerprint": catalog_rule.get("catalog_fingerprint") if isinstance(catalog_rule, Mapping) else None,
                "catalog_target_requirement": catalog_rule.get("target_requirement") if isinstance(catalog_rule, Mapping) else None,
                "catalog_semantic_relation": catalog_rule.get("semantic_relation") if isinstance(catalog_rule, Mapping) else None,
                "catalog_acceptance_criteria": list(catalog_rule.get("acceptance_criteria", ())) if isinstance(catalog_rule, Mapping) else [],
                "authorization_basis": (
                    "APPROVED_SOURCE_NATIVE_REQUIREMENT_TARGET" if mapping_target_authorized
                    else "VERSIONED_CATALOG_REQUIREMENT_PAIR"
                ),
                "approved_requirement_targets": sorted(_candidate_targets(item)),
                "source_metric_key": metric_key,
                "canonical_metric_key_basis": item.get("canonical_metric_key_basis"),
                "native_key": item.get("native_key"),
                "evidence_role": item.get("evidence_role"),
                "mapping_status": item.get("mapping_status"),
                "mapping_version": item.get("mapping_version"),
                "mapping_fingerprint": item.get("mapping_fingerprint"),
                "mapping_current": item.get("mapping_current") is True,
                "mapping_current_basis": item.get("mapping_current_basis"),
                "evidence_id": item.get("evidence_id"),
                "registry_object_id": item.get("evidence_id"),
                "source_system_id": item.get("source_system_id"),
                "source_schema_version": item.get("source_schema_version"),
                "metric_definition_id": item.get("metric_definition_id"),
                "quantity_dimension": item.get("quantity_dimension"),
                "source_reported_value": item.get("source_reported_value") if item.get("value_disclosed") is True else None,
                "scope_eligible": True,
                "scope_eligibility_explicit": True,
                "scope_status": item.get("scope_status"),
                "period_start": _jsonable(item.get("period_start")),
                "period_end": _jsonable(item.get("period_end")),
                "reported_at": _jsonable(item.get("reported_at")),
                "period_covered": period_covered,
                "period_coverage_basis": period_basis,
                "freshness_status": item.get("freshness_status") or "UNASSESSED",
                "source_authority_status": item.get("source_authority_status") or "UNASSESSED",
                "source_authority_basis_id": item.get("source_authority_basis_id"),
                "reconciliation_status": item.get("reconciliation_status") or "UNASSESSED",
                "conflict_status": item.get("conflict_status") or "UNASSESSED",
                "independent_source_count": item.get("independent_source_count"),
                "quantity_dimension_conflict": bool(item.get("quantity_dimension_conflict")),
                "source_reported_not_independently_verified": True,
            }

            # The serialized field name is intentionally strict: only fully
            # qualified alternatives enter approved_alternative_evidence. The
            # lifecycle gate validates them again independently. Diagnostics for
            # candidates that fail any applicable requirement stay visible but
            # cannot be mistaken for approved evidence.
            invalid: list[str] = []
            if mapping_target_authorized:
                if target not in {_token(value) for value in candidate.get("approved_requirement_targets", ())}:
                    invalid.append("APPROVED_REQUIREMENT_TARGET_BINDING_MISSING")
                if _token(candidate.get("evidence_role")) not in {"REQUIRED", "REQUIREMENT_ALTERNATIVE"}:
                    invalid.append("TARGET_BOUND_MAPPING_ROLE_NOT_AUTHORIZED")
                if not _profile_allows_key(metric_key):
                    invalid.append("PROFILE_POLICY_DOES_NOT_AUTHORIZE_TARGET_BOUND_METRIC")
            else:
                if not isinstance(catalog_rule, Mapping):
                    invalid.append("NO_APPROVED_CATALOG_RULE_FOR_TARGET_REQUIREMENT")
                elif metric_key not in catalog_allowed_keys:
                    invalid.append("METRIC_KEY_NOT_PERMITTED_BY_REQUIREMENT_ALTERNATIVE_CATALOG")
                elif metric_key not in allowed_keys:
                    invalid.append("METRIC_KEY_NOT_ALLOWED_BY_EFFECTIVE_CATALOG_AND_PROFILE_POLICY")
                allowed_dimensions = set(catalog_rule.get("required_quantity_dimensions", ())) if isinstance(catalog_rule, Mapping) else set()
                if allowed_dimensions and _token(candidate.get("quantity_dimension")) not in allowed_dimensions:
                    invalid.append("CATALOG_QUANTITY_DIMENSION_NOT_SATISFIED")
            if candidate["mapping_current"] is not True:
                invalid.append("MAPPING_CURRENTNESS_NOT_ESTABLISHED")
            if not str(candidate.get("evidence_id") or "").strip():
                invalid.append("REGISTRY_EVIDENCE_ID_MISSING")
            if not str(candidate.get("source_system_id") or "").strip():
                invalid.append("SOURCE_SYSTEM_ID_MISSING")
            if not str(candidate.get("source_schema_version") or "").strip():
                invalid.append("SOURCE_SCHEMA_VERSION_MISSING")
            if not str(candidate.get("metric_definition_id") or candidate.get("quantity_dimension") or "").strip():
                invalid.append("METRIC_DEFINITION_OR_DIMENSION_MISSING")
            if candidate.get("source_reported_value") is None:
                invalid.append("SOURCE_REPORTED_VALUE_MISSING")
            if not period_covered:
                invalid.append(period_basis)

            freshness = _token(candidate.get("freshness_status"))
            if freshness in {"STALE", "EXPIRED", "INVALID", "OUT_OF_PERIOD"}:
                invalid.append(f"FRESHNESS_{freshness}")
            if any(bool(_read(item, "freshness_required", default=False)) for item in declarations) and freshness not in {
                "FRESH", "CURRENT", "VALID", "IN_PERIOD", "NOT_STALE"
            }:
                invalid.append("REQUIRED_FRESHNESS_NOT_ESTABLISHED")
            if any(_token(_read(item, "authority", default="NOT_REQUIRED")) == "REQUIRED" for item in declarations):
                authority_status = _token(candidate.get("source_authority_status"))
                authority_basis = candidate.get("source_authority_basis_id")
                if authority_status not in {"ESTABLISHED", "VERIFIED", "AUTHORIZED", "QUALIFIED", "CANONICAL_SUPPLIED"} or not str(authority_basis or "").strip():
                    invalid.append("REQUIRED_SOURCE_AUTHORITY_NOT_ESTABLISHED")
            if any(bool(_read(item, "reconciliation_required", default=False)) for item in declarations):
                if _token(candidate.get("reconciliation_status")) not in {"RECONCILED", "MATCHED", "RESOLVED", "PASSED", "NOT_REQUIRED", "CANONICAL_SUPPLIED"}:
                    invalid.append("REQUIRED_RECONCILIATION_NOT_SATISFIED")
            if _token(candidate.get("conflict_status")) in {"CONFLICT", "CONFLICTED", "UNRESOLVED", "AMBIGUOUS"}:
                invalid.append("UNRESOLVED_METRIC_CONFLICT")
            minimum_sources = max((int(_read(item, "min_independent_sources", default=0) or 0) for item in declarations), default=0)
            if minimum_sources:
                try:
                    independent_sources = int(candidate.get("independent_source_count") or 0)
                except (TypeError, ValueError):
                    independent_sources = 0
                if independent_sources < minimum_sources:
                    invalid.append(f"INDEPENDENT_SOURCE_COUNT_{independent_sources}_BELOW_{minimum_sources}")

            if invalid:
                diagnostics.extend(f"{metric_key}:{reason}" for reason in dict.fromkeys(invalid))
                continue
            candidates.append(candidate)

        # Only fully qualified candidates are exposed in the approved list.
        # Deterministic ordering is for stable materialization, not a source of proof.
        candidates.sort(key=lambda item: (
            item.get("period_covered") is True,
            str(item.get("freshness_status") or "").upper() in {"CURRENT", "FRESH", "VALID", "IN_PERIOD", "NOT_STALE"},
            str(item.get("period_end") or ""),
            str(item.get("reported_at") or ""),
            str(item.get("evidence_id") or ""),
        ), reverse=True)
        candidates = candidates[:50]
        row["approved_alternative_evidence"] = candidates
        row["source_metric_alternative_resolution"] = {
            "policy_version": REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION,
            "catalog_version": catalog_rule.get("catalog_version") if isinstance(catalog_rule, Mapping) else METRIC_ALTERNATIVE_CATALOG_VERSION,
            "catalog_rule_id": catalog_rule.get("rule_id") if isinstance(catalog_rule, Mapping) else None,
            "catalog_rule_fingerprint": catalog_rule.get("catalog_fingerprint") if isinstance(catalog_rule, Mapping) else None,
            "state": "APPROVED_ALTERNATIVES_MATERIALIZED" if candidates else (
                "NO_APPROVED_CATALOG_RULE" if not isinstance(catalog_rule, Mapping) else
                "CATALOG_OR_PROFILE_KEYS_HAVE_NO_QUALIFYING_MATCH" if allowed_keys else f"NO_EFFECTIVE_METRIC_ALTERNATIVE_PERMISSION:{permission_source}"
            ),
            "target_requirement": target,
            "catalog_allowed_metric_keys": sorted(catalog_allowed_keys),
            "profile_allowed_metric_keys": sorted(explicit_profile_keys),
            "permission_source": permission_source,
            "authorization_model": "EXACT_APPROVED_MAPPING_TARGET_OR_LEGACY_CATALOG",
            "approved_mapping_target_candidate_count": sum(1 for item in metric_items if target in _candidate_targets(item)),
            "allowed_metric_keys": sorted(allowed_keys),
            "candidate_count": len(candidates),
            "rejected_candidates": list(dict.fromkeys(diagnostics))[:100],
        }
        summary["candidate_count"] += len(candidates)
        summary["rejected_candidate_count"] += len(diagnostics)

    # This map is persisted in the evidence snapshot as claim-scoped requirement
    # status. No metrics are copied into the raw Registry or used to rewrite the
    # authoritative required-evidence/missing counters.
    return {
        "requirement_status": original_rows,
        "summary": summary,
    }


# Rules are intentionally explicit. A source-reported result becomes a finding
# candidate only after claim eligibility and exact native-key applicability.
# Rules do not infer misconduct, causation or verification.
_SOURCE_METRIC_FINDING_RULES: dict[str, tuple[dict[str, Any], ...]] = {
    "IDENTITY": (
        {"key": "sanctions_unresolved_match_count", "operator": "GT", "threshold": 0, "expected_quantity_dimension": "COUNT", "finding_category": "RISK", "rule_id": "IDENTITY_SANCTIONS_MATCH_REVIEW", "title": "Unresolved screening matches reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports one or more unresolved sanctions-screening matches. This is a screening-review signal, not a determination that the participant is sanctioned.", "recommendation": "Inspect the source cases, match disposition and authoritative identity evidence; record resolution or continued uncertainty."},
        {"key": "sanctions_unresolved_match_count", "operator": "EQ", "threshold": 0, "expected_quantity_dimension": "COUNT", "finding_category": "OBSERVED_CONTROL", "rule_id": "IDENTITY_NO_UNRESOLVED_SCREENING_MATCHES_REPORTED", "title": "No unresolved screening matches reported", "materiality": "MODERATE", "impact": "CONTEXTUAL", "interpretation": "The source reports zero unresolved screening matches for its declared population and period. This is a source-reported control indicator, not proof that screening coverage was complete or that the participant is free of sanctions risk.", "recommendation": "Confirm the screening population, screening date, match-resolution policy and source case records; corroborate with authoritative screening evidence before treating this as an established control."},
        {"key": "kyc_refresh_completion_pct", "operator": "GTE", "threshold": 100, "expected_quantity_dimension": "PERCENT", "finding_category": "OBSERVED_CONTROL", "rule_id": "IDENTITY_KYC_REFRESH_REPORTED_COMPLETE", "title": "KYC refresh completion reported at 100%", "materiality": "MODERATE", "impact": "CONTEXTUAL", "interpretation": "The source reports 100% KYC refresh completion for its declared scope and period. This is a source-reported control indicator, not proof that each underlying identity record is accurate, current or independently validated.", "recommendation": "Verify the denominator, due population, period and completion definition; reconcile representative KYC records and exceptions before treating this as established control effectiveness."},
        {"key": "active_authorized_person_count", "operator": "EQ", "threshold": 0, "expected_quantity_dimension": "COUNT", "finding_category": "RISK", "rule_id": "IDENTITY_AUTHORIZED_PERSON_ABSENT", "title": "No active authorized persons reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports zero active authorized persons for its declared scope and period. Reconcile this result against authorization and account evidence before concluding that no authority exists.", "recommendation": "Verify the metric's scope, period and source definition; inspect authoritative authority/permission records and any exceptions."},
    ),
    "INFRASTRUCTURE": (
        {"key": "continuity_open_issue_count", "operator": "GT", "threshold": 0, "rule_id": "INFRA_CONTINUITY_ISSUES_OPEN", "title": "Continuity issues reported open", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports open continuity issues. The count alone does not establish severity, production impact or whether an approved remediation plan exists.", "recommendation": "Inspect issue-level evidence, ownership, severity, target remediation dates and the associated recovery/continuity tests.", "expected_quantity_dimension": "COUNT"},
    ),
    "FINANCIAL": (
        {"key": "financial_audit_open_findings", "operator": "GT", "threshold": 0, "rule_id": "FINANCIAL_AUDIT_FINDINGS_OPEN", "title": "Financial audit findings reported open", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports open financial-audit findings. This does not by itself establish a misstatement or quantify financial impact.", "recommendation": "Inspect the source audit findings, materiality, owner, remediation status and relevant financial statements.", "expected_quantity_dimension": "COUNT"},
        {"key": "nav_reconciliation_break_usd", "operator": "ABS_GT", "threshold": 0, "rule_id": "FINANCIAL_NAV_RECON_BREAK", "title": "NAV reconciliation break reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports a non-zero NAV reconciliation break. Confirm currency, sign convention, reporting period and reconciliation status before quantifying impact.", "recommendation": "Trace the break to source ledger/custody records and inspect the final reconciliation disposition.", "expected_quantity_dimension": "MONETARY"},
    ),
    "RISK": (
        {"key": "risk_model_open_findings", "operator": "GT", "threshold": 0, "rule_id": "RISK_MODEL_FINDINGS_OPEN", "title": "Risk-model validation findings reported open", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports open findings against a risk model. The count does not indicate severity, acceptance status or whether the model is fit for a particular use.", "recommendation": "Inspect model-validation evidence, severity, conditional approvals, owner and closure criteria.", "expected_quantity_dimension": "COUNT"},
        {"key": "risk_limit_utilization_ratio", "operator": "GT", "threshold": 1.0, "rule_id": "RISK_LIMIT_UTILIZATION_OVER_100PCT", "title": "Reported risk-limit utilization exceeds 100%", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source-reported utilization ratio exceeds 1.0 (100% of its declared limit). Verify the limit definition, denominator, applicable portfolio and measurement time before interpreting this as a breach.", "recommendation": "Reconcile the reported utilization with the source limit, exposure basis, effective time and any approved exception/override.", "expected_quantity_dimension": "RATIO"},
    ),
    "GOVERNANCE": (
        {"key": "open_conflict_register_count", "operator": "GT", "threshold": 0, "rule_id": "GOVERNANCE_CONFLICTS_OPEN", "title": "Open conflicts reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports open conflict-register items. The count does not establish an unmanaged conflict or a policy breach without case-level context.", "recommendation": "Inspect each conflict, owner, mitigation, review status and evidence of approval or resolution.", "expected_quantity_dimension": "COUNT"},
        {"key": "delegated_authority_exception_count", "operator": "GT", "threshold": 0, "rule_id": "GOVERNANCE_AUTHORITY_EXCEPTIONS", "title": "Delegated-authority exceptions reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports delegated-authority exceptions. Determine whether they were approved, remain open or affect the claim's declared authority boundary.", "recommendation": "Reconcile exceptions against the authority matrix, approvals, affected accounts and remediation evidence.", "expected_quantity_dimension": "COUNT"},
        {"key": "control_owner_actions_open", "operator": "GT", "threshold": 0, "rule_id": "GOVERNANCE_CONTROL_ACTIONS_OPEN", "title": "Control-owner actions reported open", "materiality": "MODERATE", "impact": "CONTEXTUAL", "interpretation": "The source reports open control-owner actions. The count alone does not indicate overdue or ineffective control operation.", "recommendation": "Review action owners, due dates, materiality and evidence of closure.", "expected_quantity_dimension": "COUNT"},
    ),
    "DUE_DILIGENCE": (
        {"key": "operational_dd_critical_finding_count", "operator": "GT", "threshold": 0, "rule_id": "DD_CRITICAL_OPERATIONAL_FINDINGS", "title": "Critical operational due-diligence findings reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports critical operational due-diligence findings. Their current status, scope and remediation must be reviewed before concluding that a control deficiency persists.", "recommendation": "Inspect each critical finding, evidence basis, response owner, remediation status and acceptance authority.", "expected_quantity_dimension": "COUNT"},
        {"key": "vendor_dd_open_issue_count", "operator": "GT", "threshold": 0, "rule_id": "DD_VENDOR_ISSUES_OPEN", "title": "Vendor due-diligence issues reported open", "materiality": "MODERATE", "impact": "CONTEXTUAL", "interpretation": "The source reports open vendor due-diligence issues. The count does not establish service failure or material exposure without issue-level evidence.", "recommendation": "Review vendor, service criticality, issue severity, mitigating controls and closure status.", "expected_quantity_dimension": "COUNT"},
        {"key": "dd_remediation_overdue_count", "operator": "GT", "threshold": 0, "rule_id": "DD_REMEDIATION_OVERDUE", "title": "Overdue due-diligence remediation reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports overdue due-diligence remediation. Confirm due-date policy, reporting period and current remediation state.", "recommendation": "Reconcile reported overdue items against approved timelines, escalation records and current remediation evidence.", "expected_quantity_dimension": "COUNT"},
    ),
    "TRANSPARENCY": (
        {"key": "valuation_exception_disclosure_count", "operator": "GT", "threshold": 0, "rule_id": "TRANSPARENCY_VALUATION_EXCEPTIONS", "title": "Valuation exceptions reported for disclosure", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports valuation exceptions associated with disclosure. This does not prove that disclosure was incomplete or late; compare the exceptions to published reporting evidence.", "recommendation": "Trace exceptions to approved valuations, disclosure outputs, publication dates and any required correction.", "expected_quantity_dimension": "COUNT"},
    ),
    "INTEGRITY": (
        {"key": "unresolved_reconciliation_break_count", "operator": "GT", "threshold": 0, "rule_id": "INTEGRITY_RECONCILIATION_BREAKS", "title": "Unresolved reconciliation breaks reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports unresolved reconciliation breaks. Confirm the affected records, amount, age, reconciliation method and final disposition.", "recommendation": "Trace each break to the source records, investigate cause and age, and retain resolution evidence or an explicit open status.", "expected_quantity_dimension": "COUNT"},
        {"key": "signature_validation_failure_count", "operator": "GT", "threshold": 0, "rule_id": "INTEGRITY_SIGNATURE_FAILURES", "title": "Signature-validation failures reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports signature-validation failures. The metric does not establish tampering or intent; inspect the validation records and failure classification.", "recommendation": "Review affected signed objects, verification method, certificate/key context and subsequent successful or failed validation results.", "expected_quantity_dimension": "COUNT"},
        {"key": "audit_event_exception_count", "operator": "GT", "threshold": 0, "rule_id": "INTEGRITY_AUDIT_EXCEPTIONS", "title": "Audit-event exceptions reported", "materiality": "MODERATE", "impact": "CONTEXTUAL", "interpretation": "The source reports audit-event exceptions. Determine whether they represent missing records, rejected events, schema issues or control exceptions.", "recommendation": "Inspect source event records, exception classifications and the resolution/audit trail.", "expected_quantity_dimension": "COUNT"},
    ),
    "COMPLIANCE": (
        {"key": "sanctions_unresolved_alert_count", "operator": "GT", "threshold": 0, "rule_id": "COMPLIANCE_SANCTIONS_ALERTS", "title": "Unresolved sanctions alerts reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports unresolved sanctions alerts. An alert is not a confirmed match or legal determination; review disposition and authoritative case evidence.", "recommendation": "Inspect screening cases, match rationale, human review, escalation, and source case closure state.", "expected_quantity_dimension": "COUNT"},
        {"key": "compliance_breach_open_count", "operator": "GT", "threshold": 0, "rule_id": "COMPLIANCE_BREACHES_OPEN", "title": "Open compliance breaches reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports open compliance-breach records. Validate the governing definition, review outcome and whether a breach has been formally established.", "recommendation": "Inspect the underlying compliance records, authority, severity, remediation and closure evidence.", "expected_quantity_dimension": "COUNT"},
        {"key": "aml_escalated_case_count", "operator": "GT", "threshold": 0, "rule_id": "COMPLIANCE_AML_CASES_ESCALATED", "title": "Escalated AML cases reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports AML cases escalated for review. Escalation does not establish misconduct or a confirmed violation.", "recommendation": "Review case status, authorized disposition, required follow-up and evidence of resolution.", "expected_quantity_dimension": "COUNT"},
        {"key": "surveillance_alert_open_count", "operator": "GT", "threshold": 0, "rule_id": "COMPLIANCE_SURVEILLANCE_ALERTS", "title": "Open surveillance alerts reported", "materiality": "MODERATE", "impact": "CONTEXTUAL", "interpretation": "The source reports open surveillance alerts. The count alone does not identify a confirmed event or breach.", "recommendation": "Inspect alerts, review outcomes, escalation paths and closure evidence.", "expected_quantity_dimension": "COUNT"},
    ),
    "REPUTATION": (
        {"key": "adverse_media_open_review_count", "operator": "GT", "threshold": 0, "rule_id": "REPUTATION_ADVERSE_MEDIA_REVIEW", "title": "Adverse-media reviews reported open", "materiality": "MODERATE", "impact": "CONTEXTUAL", "interpretation": "The source reports open adverse-media reviews. An open review is not a finding that an allegation is true or attributable to the participant.", "recommendation": "Inspect source attribution, identity matching, publication date, reviewer disposition and resolution state.", "expected_quantity_dimension": "COUNT"},
        {"key": "investor_complaint_unresolved_count", "operator": "GT", "threshold": 0, "rule_id": "REPUTATION_COMPLAINTS_UNRESOLVED", "title": "Unresolved investor complaints reported", "materiality": "MODERATE", "impact": "CONTEXTUAL", "interpretation": "The source reports unresolved investor complaints. Count alone does not establish complaint validity or severity.", "recommendation": "Inspect complaint subject, chronology, resolution status, materiality and response evidence.", "expected_quantity_dimension": "COUNT"},
        {"key": "active_regulatory_action_count", "operator": "GT", "threshold": 0, "rule_id": "REPUTATION_REGULATORY_ACTIONS", "title": "Active regulatory actions reported", "materiality": "MATERIAL", "impact": "MATERIAL", "interpretation": "The source reports active regulatory-action records. Verify jurisdiction, subject identity, legal status and source date before drawing a conclusion.", "recommendation": "Inspect authoritative notices, applicability to the participant, current legal status and disclosures.", "expected_quantity_dimension": "COUNT"},
    ),
}


def _numeric(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and result not in (float("inf"), float("-inf")) else None


def _rule_matches(rule: Mapping[str, Any], value: float, item: Mapping[str, Any] | None = None) -> bool:
    # A numeric coincidence is not enough: validate an explicitly declared
    # quantity dimension before applying a threshold rule.
    expected_dimension = str(rule.get("expected_quantity_dimension") or "").strip().upper()
    if expected_dimension:
        actual_dimension = str((item or {}).get("quantity_dimension") or "").strip().upper()
        aliases = {"PERCENTAGE": "PERCENT", "PCT": "PERCENT", "%": "PERCENT", "MONEY": "MONETARY", "CURRENCY": "MONETARY", "INTEGER_COUNT": "COUNT"}
        actual_dimension = aliases.get(actual_dimension, actual_dimension)
        expected_dimension = aliases.get(expected_dimension, expected_dimension)
        if not actual_dimension or actual_dimension != expected_dimension:
            return False
    operator = str(rule.get("operator") or "").upper()
    threshold = float(rule.get("threshold", 0) or 0)
    if operator == "GT":
        return value > threshold
    if operator == "GTE":
        return value >= threshold
    if operator == "EQ":
        return value == threshold
    if operator == "ABS_GT":
        return abs(value) > threshold
    return False


def build_source_metric_finding_candidates(
    inventory: Mapping[str, Any] | None,
    *,
    claim_type: Any,
) -> tuple[dict[str, Any], ...]:
    """Produce explicitly rule-backed finding candidates from eligible metrics only."""
    if not isinstance(inventory, Mapping):
        return ()
    claim = _token(claim_type)
    rules = _SOURCE_METRIC_FINDING_RULES.get(claim, ())
    if not rules:
        return ()
    raw_items = inventory.get("items") or ()
    items = [
        item for item in raw_items
        if isinstance(item, Mapping)
        and item.get("claim_disposition") == "ELIGIBLE_SUPPORTING"
        and item.get("eligible_for_claim") is True
        and str(item.get("mapping_status") or "").strip().upper() == "APPROVED"
        and claim in {
            str(value or "").strip().upper()
            for value in (item.get("approved_claim_types") or ())
            if str(value or "").strip()
        }
    ]
    by_key: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for item in items:
        key = str(item.get("native_key") or "").strip().lower()
        if key:
            by_key[key].append(item)

    findings: list[dict[str, Any]] = []
    for rule in rules:
        key = str(rule.get("key") or "").lower()
        matches: list[Mapping[str, Any]] = []
        for item in by_key.get(key, ()):
            # Conflicting source dimensions are not accepted by a threshold rule.
            if item.get("quantity_dimension_conflict"):
                continue
            number = _numeric(item.get("source_reported_value"))
            if number is not None and _rule_matches(rule, number, item):
                matches.append(item)
        if not matches:
            continue

        values = []
        evidence_refs = []
        source_names = []
        periods = []
        for item in matches:
            evidence_id = str(item.get("evidence_id") or "").strip()
            if evidence_id:
                evidence_refs.append(evidence_id)
            source = str(item.get("source_system_id") or item.get("producer") or "source system")
            source_names.append(source)
            value = item.get("source_reported_value")
            unit = str(item.get("source_reported_unit") or "").strip()
            period = ""
            start = item.get("period_start")
            end = item.get("period_end")
            if start or end:
                period = f" ({start or 'period start not supplied'} to {end or 'period end not supplied'})"
                periods.append(period)
            values.append(f"{source} reported {value}{(' ' + unit) if unit else ''}{period}")

        values_text = "; ".join(values[:3])
        if len(values) > 3:
            values_text += f"; and {len(values) - 3} additional eligible observation(s)"
        findings.append({
            **dict(rule),
            "claim_type": claim,
            "native_key": key,
            "evidence_refs": tuple(dict.fromkeys(evidence_refs)),
            "source_names": tuple(dict.fromkeys(source_names)),
            "observation_detail": values_text,
            "observed_count": len(matches),
            "source_reported_only": True,
            "mapping_statuses": tuple(sorted({str(item.get("mapping_status") or "UNMAPPED") for item in matches})),
            "methodology_versions": tuple(sorted({str(item.get("methodology_version")) for item in matches if item.get("methodology_version")})),
        })
    return tuple(findings)
