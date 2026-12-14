"""Read-only, source-authorized domain adapters for Dashboard V2 Batch 1."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from math import isfinite
from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.acquisition_entitlement import (
    entitlements_v2_enabled,
    is_acquisition_adapter_available,
)
from app.api.authorization_v2_deps import (
    require_v2_capability,
    require_v2_capability_and_optional_entitlement,
    require_v2_capability_and_optional_mapped_entitlement,
    require_v2_optional_mapped_entitlement,
)
from app.schemas.dashboard_v2 import DashboardOverviewSource
from app.schemas.dashboard_v2.contracts import (
    DashboardAdministrationSummary,
    DashboardAdministrationSettingsSummary,
    DashboardDataGovernanceSummary,
    DashboardTrustIntelligencePillarState,
    DashboardTrustIntelligenceState,
    DashboardTrustIntelligenceSummary,
    DashboardTrustIntelligenceAssessmentData,
    DashboardEvidenceAcquisitionSummary,
    DashboardMarketEnvironmentSummary,
    DashboardMarketEnvironmentContextData,
)
from app.services.authorization_v2.capabilities import (
    DATA_GOVERNANCE_CLASSIFICATION_MANAGE,
    DATA_GOVERNANCE_READ,
    DATA_GOVERNANCE_RETENTION_MANAGE,
    EVIDENCE_ACQUISITION_READ,
    WORKSPACE_ADMIN_READ,
    IDENTITY_MANAGE,
    IDENTITY_READ,
    WORKSPACE_SETTINGS_MANAGE,
    ADMIN_AUDIT_READ,
)
from app.services.dashboard_v2.diagnostics import timed_stage
from app.services.dashboard_v2.overview import DashboardDomainSourceResult
from app.services.data_governance_v2.service import get_data_governance_overview
from app.services.workspace_settings_v2.service import get_workspace_settings_overview
from app.services.evidence_acquisition.bootstrap import bootstrap
from app.services.market_environment.api.dependencies import require_market_environment_page_access
from app.services.market_environment.api.overview_projection import build_market_environment_acquisition_summary
from app.services.dashboard_v2.market_environment_context import build_dashboard_market_environment_context
from app.services.trust_intelligence_v2.domain_contract import PUBLIC_SUBDOMAINS
from app.services.trust_intelligence_v2.profiles import TRUST_INTELLIGENCE_PILLARS

logger = logging.getLogger(__name__)

_EVIDENCE_ACQUISITION_READ = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_READ,
    "feature.evidence.acquisition.access",
)
_MARKET_ENVIRONMENT_OVERVIEW_READ = require_market_environment_page_access(
    "overview",
    operation_entitlements=("feature.market_environment.analytics.core",),
    requires_market_data=True,
    requires_advanced_mode=False,
)
_ADMINISTRATION_DATA_GOVERNANCE_READ = require_v2_capability_and_optional_mapped_entitlement(
    DATA_GOVERNANCE_READ,
    "feature.administration.page.settings.access",
    "subdomain",
    "administration:settings",
)

_EVIDENCE_ENGINE_ALIASES = {
    "desktop": "desktop_trading",
    "desktop_trading_engine": "desktop_trading",
    "gateway": "gateway",
    "gateway_trading_engine": "gateway",
    "financial": "financial",
    "financial_engine": "financial",
}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _workspace_matches(workspace_id: int, workspace_access: Any) -> bool:
    value = getattr(workspace_access, "workspace_id", None)
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value == workspace_id
    )


def _count(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field} must be a non-negative integer.")
    return value


def _source_result(
    *,
    domain: str,
    source_reference: str,
    status: str,
    data: Any | None = None,
    limitation_code: str | None = None,
    limitation_message: str | None = None,
    retrieved_at: datetime | None = None,
) -> DashboardDomainSourceResult:
    return DashboardDomainSourceResult(
        source=DashboardOverviewSource(
            domain=domain,
            status=status,
            observed_at=None,
            source_updated_at=None,
            retrieved_at=retrieved_at,
            source_reference=source_reference,
            limitation_code=limitation_code,
            limitation_message=limitation_message,
        ),
        data=data,
    )


def _not_authorized(domain: str, reference: str, code: str, message: str):
    return _source_result(
        domain=domain,
        source_reference=reference,
        status="not_authorized",
        limitation_code=code,
        limitation_message=message,
    )


def _unavailable(domain: str, reference: str, code: str, message: str):
    return _source_result(
        domain=domain,
        source_reference=reference,
        status="unavailable",
        limitation_code=code,
        limitation_message=message,
        retrieved_at=_now_utc(),
    )


def read_evidence_acquisition_summary(
    workspace_id: int,
    *,
    db: Session,
    workspace_access: Any,
) -> DashboardDomainSourceResult:
    """Read provider definitions and workspace connection counts without hydration."""
    domain = "evidence_acquisition"
    reference = "EVIDENCE_ACQUISITION.READ_ONLY_WORKSPACE_CONNECTION_SUMMARY"
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")
    if not _workspace_matches(workspace_id, workspace_access):
        return _not_authorized(
            domain, reference, "EVIDENCE_ACQUISITION_WORKSPACE_SCOPE_MISMATCH",
            "The Dashboard authorization context did not confirm the requested workspace. No acquisition records were queried.",
        )

    try:
        with timed_stage("evidence_acquisition.authorization"):
            _EVIDENCE_ACQUISITION_READ(workspace_access, db)

        with timed_stage("evidence_acquisition.readonly_workspace_summary"):
            raw = bootstrap.service.overview_sources_readonly(workspace_id, db=db)
            if not isinstance(raw, dict) or raw.get("workspace_id") != workspace_id:
                raise ValueError("Evidence Acquisition did not confirm the requested workspace scope.")
            provider_rows = raw.get("provider_definitions")
            connection_rows = raw.get("workspace_connections")
            if not isinstance(provider_rows, list) or not isinstance(connection_rows, list):
                raise ValueError("Evidence Acquisition returned an invalid read-only summary structure.")

            provider_definitions: list[dict[str, str]] = []
            seen_provider_keys: set[tuple[str, str]] = set()
            entitlement_filter_enabled = entitlements_v2_enabled()
            eligibility_cache: dict[tuple[str, str], bool] = {}
            eligible_provider_keys: set[tuple[str, str]] = set()
            for item in provider_rows:
                if not isinstance(item, dict):
                    raise ValueError("Evidence Acquisition returned an invalid provider definition.")
                raw_engine = str(item.get("engine") or "").strip().lower()
                engine_key = _EVIDENCE_ENGINE_ALIASES.get(raw_engine, raw_engine or "unclassified")
                provider_code = str(item.get("name") or "").strip()
                if not provider_code:
                    raise ValueError("Evidence Acquisition returned a provider definition without an identity.")
                provider_key = (engine_key, provider_code.casefold())
                if provider_key in seen_provider_keys:
                    continue
                seen_provider_keys.add(provider_key)
                provider_definitions.append({"name": provider_code, "engine": engine_key})
                if entitlement_filter_enabled:
                    if provider_key not in eligibility_cache:
                        eligibility_cache[provider_key] = is_acquisition_adapter_available(
                            db,
                            workspace_id=workspace_id,
                            engine_key=engine_key,
                            provider_code=provider_code,
                        )
                    if eligibility_cache[provider_key]:
                        eligible_provider_keys.add(provider_key)

            # Catalogue definitions remain a separate, application-runtime count.
            # Entitlement validation does not remove the underlying definitions.
            by_engine: dict[str, dict[str, int | None]] = {}
            for item in provider_definitions:
                engine = item["engine"]
                bucket = by_engine.setdefault(engine, {
                    "provider_definitions": 0,
                    "eligible_validated_adapters": (0 if entitlement_filter_enabled else None),
                    "configured_connections": 0,
                    "connected_connections": 0,
                    "healthy_connections": 0,
                    "verified_connections": 0,
                })
                bucket["provider_definitions"] += 1
                if entitlement_filter_enabled and (engine, item["name"].casefold()) in eligible_provider_keys:
                    bucket["eligible_validated_adapters"] += 1

            provider_keys_for_connection_visibility = (
                eligible_provider_keys if entitlement_filter_enabled else seen_provider_keys
            )
            configured = connected = healthy = verified = 0
            latest_connection_update: datetime | None = None
            latest_connection_update_order: datetime | None = None
            for item in connection_rows:
                if not isinstance(item, dict):
                    raise ValueError("Evidence Acquisition returned an invalid connection aggregate row.")
                raw_engine = str(item.get("engine") or "").strip().lower()
                engine = _EVIDENCE_ENGINE_ALIASES.get(raw_engine, raw_engine or "unclassified")
                provider_name = str(item.get("provider") or "").strip()
                if entitlement_filter_enabled and (engine, provider_name.casefold()) not in provider_keys_for_connection_visibility:
                    continue
                bucket = by_engine.setdefault(engine, {
                    "provider_definitions": 0,
                    "eligible_validated_adapters": (0 if entitlement_filter_enabled else None),
                    "configured_connections": 0,
                    "connected_connections": 0,
                    "healthy_connections": 0,
                    "verified_connections": 0,
                })
                row_configured = _count(item.get("configured_connections"), "configured_connections")
                row_connected = _count(item.get("connected_connections"), "connected_connections")
                row_healthy = _count(item.get("healthy_connections"), "healthy_connections")
                row_verified = _count(item.get("verified_connections"), "verified_connections")
                configured += row_configured
                connected += row_connected
                healthy += row_healthy
                verified += row_verified
                bucket["configured_connections"] += row_configured
                bucket["connected_connections"] += row_connected
                bucket["healthy_connections"] += row_healthy
                bucket["verified_connections"] += row_verified
                updated_at = item.get("latest_connection_record_updated_at")
                if isinstance(updated_at, datetime):
                    updated_order = (
                        updated_at.replace(tzinfo=timezone.utc)
                        if updated_at.tzinfo is None
                        else updated_at.astimezone(timezone.utc)
                    )
                    if latest_connection_update_order is None or updated_order > latest_connection_update_order:
                        latest_connection_update = updated_order
                        latest_connection_update_order = updated_order

            summary = DashboardEvidenceAcquisitionSummary(
                provider_definitions=len(provider_definitions),
                provider_catalogue_scope="application_runtime",
                eligible_validated_adapters=(len(eligible_provider_keys) if entitlement_filter_enabled else None),
                configured_connections=configured,
                connected_connections=connected,
                healthy_connections=healthy,
                verified_connections=verified,
                latest_connection_record_updated_at=latest_connection_update,
                by_engine=by_engine,
            )
        return _source_result(
            domain=domain,
            source_reference=reference,
            status="partial",
            data=summary,
            limitation_code="EVIDENCE_ACQUISITION_ADAPTER_VALIDATION_NOT_REPORTED",
            limitation_message=(
                "Provider definitions come from the application runtime catalogue and are not, by themselves, evidence of adapter validation. "
                + (
                    "Eligible validated adapter count is a separate measure and includes only provider definitions that passed the active workspace entitlement, "
                    "engine/adapter validation and resource-mapping checks. "
                    if entitlement_filter_enabled
                    else "Eligible validated adapter count is not assessed while Entitlements V2 filtering is disabled. "
                )
                + "Connection counts are workspace-scoped and read through a bounded, read-only Provider Connections aggregate. "
                "The connection-record update timestamp is not a provider observation or successful synchronization timestamp."
            ),
            retrieved_at=_now_utc(),
        )
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            return _not_authorized(
                domain, reference, "EVIDENCE_ACQUISITION_ACCESS_DENIED",
                "The authenticated workspace principal is not authorized for Evidence Acquisition overview data. No source metrics are reported.",
            )
        logger.exception("Dashboard Evidence Acquisition source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "EVIDENCE_ACQUISITION_READ_FAILED", "The Evidence Acquisition source could not be read. No source metrics are reported.")
    except (SQLAlchemyError, ValidationError, ValueError, TypeError, KeyError):
        logger.exception("Dashboard Evidence Acquisition source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "EVIDENCE_ACQUISITION_READ_FAILED", "The Evidence Acquisition source could not satisfy the Dashboard summary contract. No source metrics are reported.")
    except Exception:
        logger.exception("Dashboard Evidence Acquisition source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "EVIDENCE_ACQUISITION_READ_FAILED", "The Evidence Acquisition source is temporarily unavailable. No source metrics are reported.")


def read_market_environment_summary(
    workspace_id: int,
    *,
    db: Session,
    workspace_access: Any,
) -> DashboardDomainSourceResult:
    """Read only the workspace acquisition-run section of the canonical ME projection."""
    domain = "market_environment"
    reference = "MARKET_ENVIRONMENT.WORKSPACE_ACQUISITION_SUMMARY"
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")
    if not _workspace_matches(workspace_id, workspace_access):
        return _not_authorized(
            domain, reference, "MARKET_ENVIRONMENT_WORKSPACE_SCOPE_MISMATCH",
            "The Dashboard authorization context did not confirm the requested workspace. No Market Environment records were queried.",
        )

    try:
        with timed_stage("market_environment.authorization"):
            _MARKET_ENVIRONMENT_OVERVIEW_READ(workspace_access, db)
        with timed_stage("market_environment.workspace_acquisition_summary"):
            raw = build_market_environment_acquisition_summary(workspace_id=workspace_id, db=db)
            if not isinstance(raw, dict) or raw.get("workspace_id") != workspace_id:
                raise ValueError("Market Environment did not confirm the requested workspace scope.")
            acquisition = raw.get("acquisition_summary")
            if not isinstance(acquisition, dict) or acquisition.get("scope") != "WORKSPACE":
                raise ValueError("Market Environment acquisition summary is not explicitly workspace-scoped.")
            summary = DashboardMarketEnvironmentSummary(
                total_runs=_count(acquisition.get("total"), "total_runs"),
                succeeded_runs=_count(acquisition.get("succeeded"), "succeeded_runs"),
                failed_runs=_count(acquisition.get("failed"), "failed_runs"),
                pending_runs=_count(acquisition.get("pending"), "pending_runs"),
                running_runs=_count(acquisition.get("running"), "running_runs"),
                cancelled_runs=_count(acquisition.get("cancelled"), "cancelled_runs"),
                last_success_at=acquisition.get("last_success_at"),
            )
        return _source_result(
            domain=domain,
            source_reference=reference,
            status="available",
            data=summary,
            retrieved_at=_now_utc(),
        )
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            return _not_authorized(
                domain, reference, "MARKET_ENVIRONMENT_ACCESS_DENIED",
                "The authenticated workspace principal does not have the required Market Environment overview access. No source metrics are reported.",
            )
        logger.exception("Dashboard Market Environment source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "MARKET_ENVIRONMENT_READ_FAILED", "The Market Environment workspace acquisition summary could not be read.")
    except (SQLAlchemyError, ValidationError, ValueError, TypeError, KeyError):
        logger.exception("Dashboard Market Environment source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "MARKET_ENVIRONMENT_READ_FAILED", "The Market Environment source did not satisfy the workspace-scoped Dashboard contract.")
    except Exception:
        logger.exception("Dashboard Market Environment source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "MARKET_ENVIRONMENT_READ_FAILED", "The Market Environment source is temporarily unavailable.")


def read_administration_data_governance_summary(
    workspace_id: int,
    *,
    db: Session,
    workspace_access: Any,
) -> DashboardDomainSourceResult:
    """Read workspace Data Governance aggregates without exposing its raw registers."""
    domain = "administration"
    reference = "ADMINISTRATION_V2.DATA_GOVERNANCE_WORKSPACE_SUMMARY"
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")
    if not _workspace_matches(workspace_id, workspace_access):
        return _not_authorized(
            domain, reference, "ADMINISTRATION_WORKSPACE_SCOPE_MISMATCH",
            "The Dashboard authorization context did not confirm the requested workspace. No Administration records were queried.",
        )

    try:
        with timed_stage("administration.data_governance.authorization"):
            access = _ADMINISTRATION_DATA_GOVERNANCE_READ(workspace_access, db)
        capabilities = getattr(getattr(access, "effective_access", None), "capabilities", None)
        if capabilities is None:
            raise ValueError("The Administration capability projection is unavailable.")
        with timed_stage("administration.data_governance.workspace_summary"):
            raw = get_data_governance_overview(
                db,
                workspace_id=workspace_id,
                can_manage_classifications=DATA_GOVERNANCE_CLASSIFICATION_MANAGE in capabilities,
                can_manage_retention=DATA_GOVERNANCE_RETENTION_MANAGE in capabilities,
            )
            if not isinstance(raw, dict) or raw.get("workspace_id") != workspace_id:
                raise ValueError("Data Governance did not confirm the requested workspace scope.")
            coverage = raw.get("classification_coverage")
            policies = raw.get("retention_policies")
            if not isinstance(coverage, dict) or not isinstance(policies, list):
                raise ValueError("Data Governance returned an invalid summary structure.")
            percentage = coverage.get("coverage_percentage")
            if isinstance(percentage, bool) or not isinstance(percentage, (int, float)) or not isfinite(float(percentage)):
                raise ValueError("Data Governance coverage percentage is invalid.")
            policy_status_counts: dict[str, int] = {}
            for policy in policies:
                if not isinstance(policy, dict):
                    raise ValueError("Data Governance returned an invalid retention policy row.")
                status = str(policy.get("status") or "UNSPECIFIED").strip().upper()
                if not status:
                    status = "UNSPECIFIED"
                policy_status_counts[status] = policy_status_counts.get(status, 0) + 1
            complete = coverage.get("is_complete")
            if not isinstance(complete, bool):
                raise ValueError("Data Governance completeness state is invalid.")
            summary = DashboardAdministrationSummary(
                data_governance=DashboardDataGovernanceSummary(
                    eligible_record_families=_count(coverage.get("eligible_families"), "eligible_record_families"),
                    classified_record_families=_count(coverage.get("classified_families"), "classified_record_families"),
                    unclassified_record_families=_count(coverage.get("unclassified_families"), "unclassified_record_families"),
                    coverage_percentage=float(percentage),
                    is_complete=complete,
                    stored_assignments=_count(coverage.get("stored_assignments"), "stored_assignments"),
                    assignments_outside_effective_window=_count(coverage.get("assignments_outside_effective_window"), "assignments_outside_effective_window"),
                    assignments_without_active_catalogue_entry=_count(coverage.get("assignments_without_active_catalogue_entry"), "assignments_without_active_catalogue_entry"),
                    retention_policy_count=len(policies),
                    retention_policy_status_counts=policy_status_counts,
                )
            )
        return _source_result(
            domain=domain,
            source_reference=reference,
            status="partial",
            data=summary,
            limitation_code="ADMINISTRATION_DATA_GOVERNANCE_ONLY",
            limitation_message=(
                "Only the authorized workspace Data Governance summary is connected. "
                "Other Administration settings, identity, membership, roles and audit coverage are not reported."
            ),
            retrieved_at=_now_utc(),
        )
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            return _not_authorized(
                domain, reference, "ADMINISTRATION_DATA_GOVERNANCE_ACCESS_DENIED",
                "The authenticated workspace principal is not authorized for the Data Governance overview. No Administration metrics are reported.",
            )
        logger.exception("Dashboard Administration Data Governance source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "ADMINISTRATION_DATA_GOVERNANCE_READ_FAILED", "The Data Governance summary could not be read.")
    except (SQLAlchemyError, ValidationError, ValueError, TypeError, KeyError):
        logger.exception("Dashboard Administration Data Governance source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "ADMINISTRATION_DATA_GOVERNANCE_READ_FAILED", "The Data Governance source did not satisfy the workspace-scoped Dashboard contract.")
    except Exception:
        logger.exception("Dashboard Administration Data Governance source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "ADMINISTRATION_DATA_GOVERNANCE_READ_FAILED", "The Data Governance source is temporarily unavailable.")


_TRUST_INTELLIGENCE_READ = require_v2_capability("intelligence.read")
_TRUST_INTELLIGENCE_CORE = require_v2_optional_mapped_entitlement(
    "feature.trust_intelligence.core",
    "subdomain",
    "trust_intelligence:overview",
)

def _assessment_mapping(raw: dict[str, Any], key: str) -> dict[str, Any]:
    """Read a mapping only when the canonical TI source supplied that field."""
    value = raw.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"Canonical Trust Intelligence field {key!r} must be an object.")
    return value



_TI_ASSESSMENT_HIGHLIGHT_FIELDS: dict[str, tuple[tuple[str, str], ...]] = {
    "TI-01": (("Pillars", "pillar_count"), ("Required pillars", "required_pillar_count"),
              ("Complete", "complete"), ("Coverage profile", "coverage_profile"),
              ("State distribution", "state_distribution")),
    "TI-02": (("Current state", "current_state"), ("Confidence", "confidence"),
              ("Readiness", "readiness"), ("Stability", "stability"), ("Trend", "trend"),
              ("State basis", "state_basis")),
    "TI-03": (("Composition mode", "composition_mode"), ("State summary", "state_summary"),
              ("Composition pressure", "composition_pressure"),
              ("Driver balance", "binding_supporting_countervailing")),
    "TI-04": (("Coverage", "coverage"), ("Confidence classification", "confidence_classification"),
              ("Readiness", "readiness"), ("Dependency health", "dependency_health")),
    "TI-05": (("Stability", "stability"), ("Trend", "trend"), ("Current state", "current_state")),
    "TI-06": (("Material events", "material_event_count"),
              ("Analytical changes", "analytical_change_count"), ("Observations", "count")),
    "TI-07": (("Revalidation state", "state"), ("Determination", "determination_state"),
              ("Required", "required")),
    "TI-08": (("Decision context", "decision_context"), ("Diligence delta", "diligence_delta"),
              ("Institutional use", "institutional_use")),
}

_TI_NESTED_SUMMARY_KEYS = (
    "state", "status", "current_state", "current", "determination_state",
    "classification", "label", "value", "band", "mode", "required",
    "selected", "current_count", "stale", "missing", "total", "count",
    "complete", "available", "unavailable", "population_count",
    "material_event_count", "analytical_change_count", "trigger_event_count",
    "affected_pillar_count", "open_request_count", "state_basis", "basis",
    "coverage_ratio", "current_ratio", "current_percent", "selected_percent",
    "coverage_state", "evaluation_status", "binding_count", "supporting_count",
    "countervailing_count", "unresolved_count", "dominant_constraint",
    "previous_state", "prior_state", "transition_state", "comparison_status", "changed",
    "direction", "dependency_health", "readiness", "confidence",
)


def _ti_summary_scalar(value: Any) -> str | None:
    'Format one scalar copied from TI without deriving a new determination.'
    if value is None:
        return None
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        normalized = " ".join(value.split())
        return normalized[:180] if normalized else None
    return None


def _ti_summary_value(value: Any) -> str | None:
    'Select a small, source-reported label from a scalar or bounded mapping.'
    scalar = _ti_summary_scalar(value)
    if scalar is not None:
        return scalar
    if not isinstance(value, dict):
        return None

    selected: list[tuple[str, str]] = []
    seen: set[str] = set()
    for key in _TI_NESTED_SUMMARY_KEYS:
        if key in value and key not in seen:
            rendered = _ti_summary_scalar(value.get(key))
            if rendered is not None:
                selected.append((key.replace("_", " ").title(), rendered))
                seen.add(key)
        if len(selected) >= 3:
            break

    if not selected:
        return None
    return " · ".join(f"{label}: {rendered}" for label, rendered in selected)[:240]


def _ti_source_status(availability: dict[str, Any]) -> str:
    raw_status = str(availability.get("status") or "").strip().upper()
    materialized = availability.get("materialized")
    if raw_status in {"UNAVAILABLE", "ERROR", "FAILED"}:
        return "unavailable"
    if raw_status in {"PARTIAL", "DEGRADED"}:
        return "partial"
    if raw_status == "NOT_ESTABLISHED":
        return "not_established"
    if raw_status == "NOT_MATERIALIZED" or materialized is False:
        return "not_materialized"
    if raw_status in {"AVAILABLE", "ESTABLISHED"} and materialized is not False:
        return "available"
    return "not_reported"


def _build_ti_subdomain_summaries(
    subdomains: dict[str, Any],
    *,
    subdomain_read_models_included: bool | None,
) -> list[dict[str, Any]]:
    'Build eight bounded subdomain cards; specialist registers never enter the Dashboard DTO.'
    summaries: list[dict[str, Any]] = []
    for definition in PUBLIC_SUBDOMAINS:
        subdomain_id = str(definition.get("internal_key") or "")
        key = str(definition.get("key") or "")
        name = str(definition.get("name") or key)
        owner = str(definition.get("owner") or "TRUST_INTELLIGENCE")
        base: dict[str, Any] = {
            "subdomain_id": subdomain_id,
            "key": key,
            "name": name,
            "owner": owner,
            "status": "not_reported",
            "materialized": None,
            "availability_reason": None,
            "availability_message": None,
            "summary": None,
            "highlights": [],
            "limitations": [],
            "generated_at": None,
        }

        if subdomain_read_models_included is False:
            base.update({
                "status": "commercially_restricted",
                "availability_reason": "CORE_COMMERCIAL_PROJECTION",
                "availability_message": (
                    "The current core commercial projection omits standalone TI subdomain read models. "
                    "Commercial restriction does not mean the subdomain is missing, unmaterialized or failed."
                ),
                "limitations": [
                    "Detailed subdomain summaries and registers remain subject to the existing advanced Trust Intelligence entitlement."
                ],
            })
            summaries.append(base)
            continue

        if subdomain_read_models_included is not True:
            base["availability_reason"] = "SUBDOMAIN_PROJECTION_STATUS_NOT_REPORTED"
            base["availability_message"] = (
                "The canonical Dashboard projection did not identify whether standalone subdomain read models were included. "
                "The subdomain is not classified as missing or failed."
            )
            summaries.append(base)
            continue

        model = subdomains.get(key)
        if not isinstance(model, dict):
            base["availability_reason"] = "CANONICAL_SUBDOMAIN_MODEL_NOT_RETURNED"
            base["availability_message"] = (
                "The advanced projection was declared, but the canonical response did not return this subdomain read model."
            )
            summaries.append(base)
            continue

        availability = model.get("availability")
        availability = availability if isinstance(availability, dict) else {}
        materialized = availability.get("materialized")
        base.update({
            "status": _ti_source_status(availability),
            "materialized": materialized if isinstance(materialized, bool) else None,
            "availability_reason": _source_text(availability, "reason"),
            "availability_message": _source_text(availability, "message"),
        })

        source_summary = model.get("summary")
        if source_summary is None:
            source_summary = model.get("executive_summary")
        if source_summary is None:
            source_summary = model.get("state_summary")
        base["summary"] = _ti_summary_value(source_summary)

        if base["status"] in {"available", "partial"}:
            highlights: list[dict[str, str]] = []
            for label, source_key in _TI_ASSESSMENT_HIGHLIGHT_FIELDS.get(subdomain_id, ()):
                if source_key not in model:
                    continue
                value = _ti_summary_value(model.get(source_key))
                if value is not None:
                    highlights.append({"label": label, "value": value})
            base["highlights"] = highlights[:5]

        raw_limitations = model.get("limitations")
        if isinstance(raw_limitations, str):
            raw_limitations = [raw_limitations]
        if isinstance(raw_limitations, (list, tuple)):
            base["limitations"] = [
                " ".join(str(item).split())[:240]
                for item in raw_limitations
                if str(item).strip()
            ][:4]

        provenance = model.get("provenance")
        provenance = provenance if isinstance(provenance, dict) else {}
        base["generated_at"] = _source_datetime(provenance.get("generated_at"))
        summaries.append(base)
    return summaries


def _compact_ti_canonical_state(value: dict[str, Any]) -> dict[str, Any]:
    """Preserve allowlisted canonical determination basis without copying registers."""
    scalar_fields = {
        "state_id", "current_state", "historical_state", "confidence",
        "readiness", "stability", "trend", "state_basis",
        "methodology_version", "basis", "generated_at",
        "snapshot_contract_version",
    }
    result = {
        key: item
        for key, item in value.items()
        if key in scalar_fields
        and isinstance(item, (str, int, float, bool))
    }

    determination = value.get("state_determination")
    if isinstance(determination, dict):
        compact_determination: dict[str, Any] = {}
        for key in ("rule_code", "selected_state", "selection_method"):
            item = determination.get(key)
            if isinstance(item, (str, int, float, bool)):
                compact_determination[key] = item

        selection_basis = determination.get("selection_basis")
        if isinstance(selection_basis, (list, tuple)):
            compact_basis = [
                " ".join(item.split())[:160]
                for item in selection_basis
                if isinstance(item, str) and item.strip()
            ][:12]
            if compact_basis:
                compact_determination["selection_basis"] = compact_basis

        if compact_determination:
            result["state_determination"] = compact_determination

    return result


def _compact_ti_pillar_intelligence(value: dict[str, Any]) -> dict[str, Any]:
    """Normalize workspace-merged and direct TI pillar profiles for Dashboard.

    The canonical resolver can return a workspace profile whose current
    snapshot/lifecycle/verification fields are at the profile root while the
    TI-owned synthesized posture remains under ``canonical_ti``. Direct TI
    profiles use nested ``state`` and ``verification`` objects. This adapter
    reconciles only those bounded scalar fields for the eleven canonical
    pillars; claims, histories, analytics, and registers remain excluded.
    """
    result: dict[str, Any] = {}
    state_keys = {
        "current", "current_state", "state", "posture", "pillar_posture",
        "snapshot_state", "freshness_state", "lifecycle", "dependency_health",
        "dependency_state", "coverage_state", "confidence", "readiness", "stability", "trend",
    }

    profiles_by_pillar = {
        key.strip().upper(): profile
        for key, profile in value.items()
        if isinstance(key, str) and isinstance(profile, dict)
    }

    def _first_scalar(*items: Any) -> Any:
        for item in items:
            if isinstance(item, (str, int, float, bool)) and item != "":
                return item
        return None

    for pillar_key in TRUST_INTELLIGENCE_PILLARS:
        profile = profiles_by_pillar.get(pillar_key)
        if not isinstance(profile, dict):
            continue

        canonical_ti = profile.get("canonical_ti")
        canonical_ti = canonical_ti if isinstance(canonical_ti, dict) else {}

        canonical_state = canonical_ti.get("state")
        canonical_state = canonical_state if isinstance(canonical_state, dict) else {}
        profile_state = profile.get("state")
        profile_state = profile_state if isinstance(profile_state, dict) else {}

        compact_state: dict[str, Any] = {}
        for source_state in (canonical_state, profile_state):
            compact_state.update({
                key: item
                for key, item in source_state.items()
                if key in state_keys and isinstance(item, (str, int, float, bool))
            })

        # Workspace-current fields take precedence over older TI snapshot
        # copies when a workspace overlay is present.
        workspace_state_fields = {
            "posture": ("pillar_posture", "posture"),
            "snapshot_state": ("snapshot_state", "freshness_state"),
            "lifecycle": ("lifecycle", "claim_status"),
            "dependency_health": ("dependency_health", "dependency_state"),
            "coverage_state": ("coverage_state",),
            "current": ("current",),
            "current_state": ("current_state",),
            "confidence": ("confidence", "claim_confidence"),
            "readiness": ("readiness",),
            "stability": ("stability",),
            "trend": ("trend",),
        }
        for target_key, source_keys in workspace_state_fields.items():
            source_value = _first_scalar(*(profile.get(key) for key in source_keys))
            if source_value is None:
                source_value = _first_scalar(*(canonical_ti.get(key) for key in source_keys))
            if source_value is not None:
                compact_state[target_key] = source_value

        workspace_verification = profile.get("verification")
        workspace_verification = (
            workspace_verification if isinstance(workspace_verification, dict) else {}
        )
        canonical_verification = canonical_ti.get("verification")
        canonical_verification = (
            canonical_verification if isinstance(canonical_verification, dict) else {}
        )

        verification_state = _first_scalar(
            profile.get("verification_state"),
            workspace_verification.get("verification_state"),
            workspace_verification.get("state"),
            canonical_verification.get("state"),
            canonical_verification.get("verification_state"),
            canonical_ti.get("verification_state"),
            canonical_ti.get("claim_verdict"),
        )
        verification_band = _first_scalar(
            profile.get("verification_band"),
            workspace_verification.get("verification_band"),
            workspace_verification.get("band"),
            canonical_verification.get("band"),
            canonical_verification.get("verification_band"),
            canonical_ti.get("verification_band"),
        )

        compact_verification: dict[str, Any] = {}
        if verification_state is not None:
            compact_verification["state"] = verification_state
        if verification_band is not None:
            compact_verification["band"] = verification_band

        label = _first_scalar(profile.get("pillar"), canonical_ti.get("pillar"))
        result[pillar_key] = {
            "pillar": label if isinstance(label, str) and label.strip() else pillar_key,
            "state": compact_state,
            "verification": compact_verification,
        }

    return result


def _compact_ti_temporal_monitoring(value: dict[str, Any]) -> dict[str, Any]:
    'Retain workspace-level Temporal Trust summary fields only.'
    allowed = {
        "workspace_id", "source", "owner", "status", "read_mode",
        "determination_state", "determination_established", "determination",
        "required", "trigger_event_count", "material_event_count",
        "affected_claim_count", "affected_scope_count", "affected_pillar_count",
        "unresolved_trigger_count", "resolution_count", "request_count",
        "open_request_count", "request_status_counts", "events_may_be_truncated",
        "requests_may_be_truncated", "unavailable_reason", "limitations",
        "latest_state_updated_at",
    }
    result = {key: item for key, item in value.items() if key in allowed}
    distribution = value.get("temporal_state_distribution")
    if isinstance(distribution, dict):
        distribution_allowed = {
            "source", "owner", "status", "population_count", "state_distribution",
            "latest_state_updated_at", "basis",
        }
        result["temporal_state_distribution"] = {
            key: item for key, item in distribution.items()
            if key in distribution_allowed and not isinstance(item, (list, tuple))
        }
    return result


def _compact_ti_assessment_graphs(value: dict[str, Any]) -> dict[str, Any]:
    """Retain only the fixed-size canonical state-determination trace.

    Dashboard needs this trace to explain the selected institutional state.
    Other TI graphs, timelines, analytical visualizations and relationship
    registers remain owned by the specialist Trust Intelligence surfaces.
    The canonical trace has a fixed eight-stage sequence plus its selection
    rule; reject unexpected or oversized shapes rather than truncating them.
    """
    graph = value.get("trust_state_determination_trace_graph")
    if not isinstance(graph, dict):
        return {}

    raw_nodes = graph.get("nodes")
    raw_edges = graph.get("edges", ())
    if not isinstance(raw_nodes, (list, tuple)) or not raw_nodes:
        return {}
    if not isinstance(raw_edges, (list, tuple)):
        return {}
    if len(raw_nodes) > 12 or len(raw_edges) > 12:
        return {}
    if not all(isinstance(item, dict) for item in raw_nodes):
        return {}
    if not all(isinstance(item, dict) for item in raw_edges):
        return {}

    scalar = (str, int, float, bool)
    graph_fields = {
        "graph_id", "graph_type", "semantic", "source_system", "owner",
        "contract_version", "methodology_version", "basis", "current_state",
        "selection_rule", "selection_rule_code", "rule_version",
    }
    result = {
        key: item[:240] if isinstance(item, str) else item
        for key, item in graph.items()
        if key in graph_fields and isinstance(item, scalar)
    }

    limitations = graph.get("limitations")
    if isinstance(limitations, (list, tuple)):
        result["limitations"] = [
            " ".join(item.split())[:240]
            for item in limitations[:4]
            if isinstance(item, str) and item.strip()
        ]

    selection_basis = graph.get("selection_basis")
    if isinstance(selection_basis, (list, tuple)):
        result["selection_basis"] = [
            " ".join(item.split())[:160]
            for item in selection_basis[:8]
            if isinstance(item, str) and item.strip()
        ]

    node_fields = {
        "id", "kind", "stage", "label", "order", "count",
        "rule_code", "rule_version",
    }
    detail_fields = {
        "stage", "count", "selection_rule", "rule_version",
        "basis", "interpretation",
    }
    compact_nodes: list[dict[str, Any]] = []
    for node in raw_nodes:
        compact = {
            key: (item[:240] if isinstance(item, str) else item)
            for key, item in node.items()
            if key in node_fields and isinstance(item, scalar)
        }
        details = node.get("details")
        if isinstance(details, dict):
            compact_details = {
                key: (item[:240] if isinstance(item, str) else item)
                for key, item in details.items()
                if key in detail_fields and isinstance(item, scalar)
            }
            details_basis = details.get("basis")
            if isinstance(details_basis, (list, tuple)):
                compact_details["basis"] = [
                    " ".join(item.split())[:160]
                    for item in details_basis[:8]
                    if isinstance(item, str) and item.strip()
                ]
            if compact_details:
                compact["details"] = compact_details
        compact_nodes.append(compact)
    result["nodes"] = compact_nodes

    edge_fields = {"source", "relation", "target", "basis"}
    compact_edges: list[dict[str, Any]] = []
    for edge in raw_edges:
        compact_edges.append({
            key: (item[:240] if isinstance(item, str) else item)
            for key, item in edge.items()
            if key in edge_fields and isinstance(item, scalar)
        })
    if raw_edges:
        result["edges"] = compact_edges

    return {"trust_state_determination_trace_graph": result}


def _compact_ti_overview_contract(value: dict[str, Any]) -> dict[str, Any]:
    """Preserve contract identifiers without copying population manifests.

    The canonical Overview contract also contains workspace population counts,
    analytical topology and temporal manifests. Those remain owned by their
    source domains and are not copied into the Dashboard assessment response.
    """
    allowed = {
        "rule_code",
        "contract_version",
        "methodology_version",
        "snapshot_contract_version",
    }
    result: dict[str, Any] = {}
    for key in allowed:
        item = value.get(key)
        if isinstance(item, str) and item.strip():
            result[key] = " ".join(item.split())[:160]
    return result


def _compact_ti_provenance(value: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "source_system", "owner", "verification_owner", "analytics_owner",
        "performance_owner", "temporal_owner", "methodology_version",
        "snapshot_contract_version", "snapshot_id", "workspace_id",
        "claim_id", "version_number", "generated_at", "basis",
    }
    return {key: item for key, item in value.items() if key in allowed}


def _compact_ti_metadata(value: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "source", "owner", "verification_owner", "analytics_owner",
        "performance_owner", "temporal_owner", "contract_family",
        "public_contract_version", "methodology_version",
        "snapshot_contract_version", "projection_version", "snapshot_id",
        "generated_at", "materialization_status", "formula_discipline",
    }
    result = {key: item for key, item in value.items() if key in allowed}
    formula = result.get("formula_discipline")
    if isinstance(formula, dict):
        result["formula_discipline"] = {
            key: item for key, item in formula.items()
            if key in {"numeric_averaging", "universal_trust_score", "frontend_calculation"}
            and isinstance(item, bool)
        }
    return result



def read_trust_intelligence_assessment(
    workspace_id: int,
    *,
    db: Session,
    workspace_access: Any,
    ucs: Any,
) -> DashboardDomainSourceResult:
    """Return a bounded, workspace-scoped TI V2 assessment for Dashboard.

    The owning TI helper remains authoritative for synthesis and commercial
    projection. This adapter copies bounded summary fields and the fixed-size
    canonical state-determination trace only. Specialist subdomain registers,
    analytical histories, other graphs and event lists remain in TI.
    """
    domain = "trust_intelligence"
    reference = "TRUST_INTELLIGENCE_V2.DASHBOARD_ASSESSMENT_READ_MODEL"
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")
    if not _workspace_matches(workspace_id, workspace_access):
        return _not_authorized(
            domain,
            reference,
            "TRUST_INTELLIGENCE_WORKSPACE_SCOPE_MISMATCH",
            "The Dashboard authorization context did not confirm the requested workspace. No Trust Intelligence records were queried.",
        )

    try:
        with timed_stage("trust_intelligence.assessment.authorization.capability"):
            _TRUST_INTELLIGENCE_READ(workspace_access)
        with timed_stage("trust_intelligence.assessment.authorization.core_entitlement"):
            _TRUST_INTELLIGENCE_CORE(workspace_access, db)
        with timed_stage("trust_intelligence.assessment.canonical_workspace_domain"):
            raw = _load_canonical_trust_intelligence_domain(
                workspace_id=workspace_id,
                workspace_access=workspace_access,
                db=db,
                ucs=ucs,
            )

        availability = _assessment_mapping(raw, "availability")
        state = _assessment_mapping(raw, "state")
        canonical_state = _assessment_mapping(raw, "canonical_state")
        temporal = _assessment_mapping(raw, "workspace_temporal_monitoring")
        metadata = _assessment_mapping(raw, "metadata")
        dashboard_projection = _assessment_mapping(raw, "dashboard_projection")
        raw_subdomains = _assessment_mapping(raw, "subdomains")
        subdomain_models_included_value = dashboard_projection.get("subdomain_read_models_included")
        subdomain_models_included = (
            subdomain_models_included_value
            if isinstance(subdomain_models_included_value, bool)
            else None
        )
        subdomain_projection_status = (
            "included" if subdomain_models_included is True
            else "commercially_restricted" if subdomain_models_included is False
            else "not_reported"
        )
        subdomain_summaries = _build_ti_subdomain_summaries(
            raw_subdomains,
            subdomain_read_models_included=subdomain_models_included,
        )
        relationships = raw.get("pillar_relationships") or []
        limitations = raw.get("limitations") or []
        if not isinstance(relationships, (list, tuple)) or not all(isinstance(item, dict) for item in relationships):
            raise ValueError("Canonical Trust Intelligence pillar relationships are invalid.")
        if not isinstance(limitations, (list, tuple)) or not all(isinstance(item, str) for item in limitations):
            raise ValueError("Canonical Trust Intelligence limitations are invalid.")

        assessment = DashboardTrustIntelligenceAssessmentData(
            domain=raw.get("domain") or "trust-intelligence",
            contract_version=raw.get("contract_version") or "2.0.0",
            workspace_id=workspace_id,
            claim_id=raw.get("claim_id"),
            version_number=raw.get("version_number"),
            availability={
                key: value for key, value in availability.items()
                if key in {"status", "materialized", "reason", "message"}
            },
            state={
                key: value for key, value in state.items()
                if key in {"current", "historical", "confidence", "readiness", "stability", "trend", "state_id"}
            },
            canonical_state=_compact_ti_canonical_state(canonical_state),
            pillar_intelligence=_compact_ti_pillar_intelligence(
                _assessment_mapping(raw, "pillar_intelligence")
            ),
            pillar_relationships=[],
            subdomains={},
            subdomain_summaries=subdomain_summaries,
            subdomain_projection_status=subdomain_projection_status,
            graphs=_compact_ti_assessment_graphs(_assessment_mapping(raw, "graphs")),
            temporal_context={},
            workspace_temporal_monitoring=_compact_ti_temporal_monitoring(temporal),
            limitations=list(limitations),
            provenance=_compact_ti_provenance(_assessment_mapping(raw, "provenance")),
            metadata=_compact_ti_metadata(metadata),
            analytical_intelligence={},
            workspace_claim_monitoring={},
            overview_contract=_compact_ti_overview_contract(
                _assessment_mapping(raw, "overview_contract")
            ),
        )

        state_id = _source_text(state, "state_id") or _source_text(canonical_state, "state_id")
        temporal_status = (_source_text(temporal, "status") or "").upper()
        temporal_determination = (_source_text(temporal, "determination_state") or "").upper()
        temporal_unavailable = temporal_status in {"UNAVAILABLE", "ERROR"} or temporal_determination == "UNAVAILABLE"
        not_materialized = availability.get("materialized") is False
        status = "available"
        limitation_code = None
        messages: list[str] = []

        # Match the Institutional Overview's existing source semantics. A missing
        # state or unavailable Temporal Trust ledger remains explicit and partial;
        # neither is replaced with a synthetic classification or numeric score.
        if not state_id:
            status = "partial"
            limitation_code = "TRUST_INTELLIGENCE_STATE_NOT_ESTABLISHED"
            messages.append(
                "Trust Intelligence returned its canonical NOT_ESTABLISHED boundary; no Dashboard trust score or substitute state was calculated."
            )
        if not_materialized:
            status = "partial"
            limitation_code = limitation_code or "TRUST_INTELLIGENCE_READ_MODEL_NOT_MATERIALIZED"
            messages.append(str(availability.get("message") or "The canonical Trust Intelligence read model is not materialized."))
        if temporal_unavailable:
            status = "partial"
            limitation_code = limitation_code or "TRUST_INTELLIGENCE_TEMPORAL_MONITORING_UNAVAILABLE"
            messages.append(str(temporal.get("unavailable_reason") or "Workspace Temporal Trust monitoring is reported as unavailable by its canonical source."))

        return _source_result(
            domain=domain,
            source_reference=reference,
            status=status,
            data=assessment,
            limitation_code=limitation_code,
            limitation_message=" ".join(messages) or None,
            retrieved_at=_now_utc(),
        )
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            return _not_authorized(
                domain,
                reference,
                "TRUST_INTELLIGENCE_ACCESS_DENIED",
                "The authenticated workspace principal does not have the required Trust Intelligence capability or core entitlement. No assessment data is reported.",
            )
        logger.exception("Dashboard Trust Intelligence assessment source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "TRUST_INTELLIGENCE_ASSESSMENT_READ_FAILED", "The canonical Trust Intelligence assessment could not be read.")
    except (SQLAlchemyError, ValidationError, ValueError, TypeError, KeyError):
        logger.exception("Dashboard Trust Intelligence assessment source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "TRUST_INTELLIGENCE_ASSESSMENT_READ_FAILED", "The canonical Trust Intelligence source did not satisfy the workspace-scoped Dashboard assessment contract.")
    except Exception:
        logger.exception("Dashboard Trust Intelligence assessment source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "TRUST_INTELLIGENCE_ASSESSMENT_READ_FAILED", "The canonical Trust Intelligence assessment is temporarily unavailable.")

_ADMINISTRATION_SETTINGS_READ = require_v2_capability_and_optional_mapped_entitlement(
    WORKSPACE_ADMIN_READ,
    "feature.administration.page.settings.access",
    "subdomain",
    "administration:settings",
)


def _source_datetime(value: Any) -> datetime | None:
    """Normalize a source-owned datetime value without inferring a timestamp."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value.strip():
        normalized = value.strip()
        try:
            return datetime.fromisoformat(normalized.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _source_text(mapping: Any, *keys: str) -> str | None:
    """Return only an explicitly source-provided text label from an object."""
    if not isinstance(mapping, dict):
        return None
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            for nested_key in ("state", "current", "value", "label"):
                nested = value.get(nested_key)
                if isinstance(nested, str) and nested.strip():
                    return nested.strip()
    return None


def _load_canonical_trust_intelligence_domain(
    *,
    workspace_id: int,
    workspace_access: Any,
    db: Session,
    ucs: Any,
) -> dict[str, Any]:
    """Invoke the owning TI V2 read handler so its resolver and tier projection remain canonical."""
    from app.api.routes.trust_intelligence_v2 import get_trust_intelligence_dashboard_overview

    value = get_trust_intelligence_dashboard_overview(
        workspace_id=workspace_id,
        access=workspace_access,
        db=db,
        ucs=ucs,
    )
    if not isinstance(value, dict):
        raise ValueError("Trust Intelligence returned an invalid institutional domain projection.")
    if value.get("workspace_id") != workspace_id:
        raise ValueError("Trust Intelligence did not confirm the requested workspace scope.")
    return value


def read_trust_intelligence_summary(
    workspace_id: int,
    *,
    db: Session,
    workspace_access: Any,
    ucs: Any,
) -> DashboardDomainSourceResult:
    """Read canonical TI state and workspace temporal status without local scoring."""
    domain = "trust_intelligence"
    reference = "TRUST_INTELLIGENCE_V2.INSTITUTIONAL_DOMAIN_AND_WORKSPACE_TEMPORAL_MONITORING"
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")
    if not _workspace_matches(workspace_id, workspace_access):
        return _not_authorized(
            domain,
            reference,
            "TRUST_INTELLIGENCE_WORKSPACE_SCOPE_MISMATCH",
            "The Dashboard authorization context did not confirm the requested workspace. No Trust Intelligence records were queried.",
        )

    try:
        with timed_stage("trust_intelligence.authorization.capability"):
            _TRUST_INTELLIGENCE_READ(workspace_access)
        with timed_stage("trust_intelligence.authorization.core_entitlement"):
            _TRUST_INTELLIGENCE_CORE(workspace_access, db)
        with timed_stage("trust_intelligence.canonical_workspace_domain"):
            raw = _load_canonical_trust_intelligence_domain(
                workspace_id=workspace_id,
                workspace_access=workspace_access,
                db=db,
                ucs=ucs,
            )

        raw_state = raw.get("state")
        if not isinstance(raw_state, dict):
            raw_state = raw.get("canonical_state")
        if not isinstance(raw_state, dict):
            raw_state = {}
        state = DashboardTrustIntelligenceState(
            current=_source_text(raw_state, "current", "current_state"),
            historical=_source_text(raw_state, "historical", "historical_state"),
            confidence=_source_text(raw_state, "confidence"),
            readiness=_source_text(raw_state, "readiness"),
            stability=_source_text(raw_state, "stability"),
            trend=_source_text(raw_state, "trend"),
            state_id=_source_text(raw_state, "state_id"),
        )

        pillars_raw = raw.get("pillar_intelligence")
        if not isinstance(pillars_raw, dict):
            pillars_raw = {}
        pillar_states: dict[str, DashboardTrustIntelligencePillarState] = {}
        for pillar_key, profile in pillars_raw.items():
            if not isinstance(pillar_key, str) or not isinstance(profile, dict):
                continue
            pillar_state = profile.get("state") if isinstance(profile.get("state"), dict) else {}
            verification = profile.get("verification") if isinstance(profile.get("verification"), dict) else {}
            label = profile.get("pillar") if isinstance(profile.get("pillar"), str) and profile.get("pillar").strip() else pillar_key
            pillar_states[pillar_key] = DashboardTrustIntelligencePillarState(
                label=label,
                current=_source_text(pillar_state, "current", "current_state", "state"),
                confidence=_source_text(pillar_state, "confidence"),
                readiness=_source_text(pillar_state, "readiness"),
                stability=_source_text(pillar_state, "stability"),
                trend=_source_text(pillar_state, "trend"),
                verification_state=_source_text(verification, "state"),
                verification_band=_source_text(verification, "band"),
            )

        temporal_raw = raw.get("workspace_temporal_monitoring")
        temporal = temporal_raw if isinstance(temporal_raw, dict) else {}
        metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
        temporal_status = _source_text(temporal, "status")
        temporal_determination = _source_text(temporal, "determination_state")
        temporal_limitation = _source_text(temporal, "unavailable_reason")
        state_established = bool(state.state_id)
        temporal_unavailable = (temporal_status or "").upper() == "UNAVAILABLE" or (temporal_determination or "").upper() == "UNAVAILABLE"
        limitation_messages: list[str] = []
        limitation_code = None
        status = "available"
        if not state_established:
            status = "partial"
            limitation_code = "TRUST_INTELLIGENCE_STATE_NOT_ESTABLISHED"
            limitation_messages.append(
                "Trust Intelligence returned its canonical NOT_ESTABLISHED boundary; no Dashboard trust score or substitute state was calculated."
            )
        if temporal_unavailable:
            status = "partial"
            limitation_code = limitation_code or "TRUST_INTELLIGENCE_TEMPORAL_MONITORING_UNAVAILABLE"
            limitation_messages.append(temporal_limitation or "Workspace Temporal Trust monitoring is reported as unavailable by its canonical source.")

        summary = DashboardTrustIntelligenceSummary(
            state=state,
            pillar_states=pillar_states,
            temporal_status=temporal_status,
            temporal_determination_state=temporal_determination,
            temporal_owner=_source_text(temporal, "owner"),
            temporal_limitation=temporal_limitation,
            canonical_generated_at=_source_datetime(metadata.get("generated_at")),
        )
        return _source_result(
            domain=domain,
            source_reference=reference,
            status=status,
            data=summary,
            limitation_code=limitation_code,
            limitation_message=" ".join(limitation_messages) or None,
            retrieved_at=_now_utc(),
        )
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            return _not_authorized(
                domain,
                reference,
                "TRUST_INTELLIGENCE_ACCESS_DENIED",
                "The authenticated workspace principal does not have the required Trust Intelligence read capability or core entitlement. No TI records are reported.",
            )
        logger.exception("Dashboard Trust Intelligence source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "TRUST_INTELLIGENCE_READ_FAILED", "The canonical Trust Intelligence domain could not be read.")
    except (SQLAlchemyError, ValidationError, ValueError, TypeError, KeyError):
        logger.exception("Dashboard Trust Intelligence source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "TRUST_INTELLIGENCE_READ_FAILED", "The Trust Intelligence source did not satisfy the workspace-scoped Dashboard contract.")
    except Exception:
        logger.exception("Dashboard Trust Intelligence source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "TRUST_INTELLIGENCE_READ_FAILED", "The Trust Intelligence source is temporarily unavailable.")


def read_administration_settings_summary(
    workspace_id: int,
    *,
    db: Session,
    workspace_access: Any,
) -> DashboardDomainSourceResult:
    """Read only the capability-filtered Settings overview and suppress raw audit/profile data."""
    domain = "administration"
    reference = "ADMINISTRATION_V2.WORKSPACE_SETTINGS_OVERVIEW"
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")
    if not _workspace_matches(workspace_id, workspace_access):
        return _not_authorized(
            domain,
            reference,
            "ADMINISTRATION_WORKSPACE_SCOPE_MISMATCH",
            "The Dashboard authorization context did not confirm the requested workspace. No Settings records were queried.",
        )

    try:
        with timed_stage("administration.settings.authorization"):
            access = _ADMINISTRATION_SETTINGS_READ(workspace_access, db)
        capabilities = getattr(getattr(access, "effective_access", None), "capabilities", None)
        if capabilities is None:
            raise ValueError("The Administration Settings capability projection is unavailable.")
        with timed_stage("administration.settings.workspace_overview"):
            raw = get_workspace_settings_overview(
                db,
                workspace_id=workspace_id,
                can_manage_identity=IDENTITY_MANAGE in capabilities,
                can_manage_regional_reporting=WORKSPACE_SETTINGS_MANAGE in capabilities,
                can_read_audit=ADMIN_AUDIT_READ in capabilities,
                can_read_institutional_profile=IDENTITY_READ in capabilities,
                can_manage_institutional_profile=IDENTITY_MANAGE in capabilities,
            )
        if not isinstance(raw, dict) or not isinstance(raw.get("workspace"), dict) or raw["workspace"].get("workspace_id") != workspace_id:
            raise ValueError("Workspace Settings did not confirm the requested workspace scope.")
        configuration = raw.get("configuration") if isinstance(raw.get("configuration"), dict) else {}
        implementation = raw.get("implementation_status") if isinstance(raw.get("implementation_status"), dict) else {}
        permissions = raw.get("permissions") if isinstance(raw.get("permissions"), dict) else {}
        activity = raw.get("activity") if isinstance(raw.get("activity"), dict) else {}
        audit_readable = permissions.get("read_settings_audit") is True
        profile_readable = permissions.get("read_institutional_profile") is True
        settings = DashboardAdministrationSettingsSummary(
            workspace_identity_configuration=_source_text(configuration, "workspace_identity"),
            regional_reporting_configuration=_source_text(configuration, "regional_reporting"),
            institutional_profile_configuration=_source_text(configuration, "institutional_profile"),
            notifications_configuration=_source_text(configuration, "notifications"),
            data_governance_implementation_status=_source_text(implementation, "data_governance"),
            workspace_lifecycle_implementation_status=_source_text(implementation, "workspace_lifecycle"),
            institutional_profile_readable=profile_readable,
            settings_audit_readable=audit_readable,
            last_settings_change_at=_source_datetime(activity.get("last_settings_change_at")) if audit_readable else None,
        )
        return _source_result(
            domain=domain,
            source_reference=reference,
            status="available",
            data=settings,
            retrieved_at=_now_utc(),
        )
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            return _not_authorized(
                domain,
                reference,
                "ADMINISTRATION_SETTINGS_ACCESS_DENIED",
                "The authenticated workspace principal does not have the required workspace Settings read capability or entitlement. No Settings metadata is reported.",
            )
        logger.exception("Dashboard Administration Settings source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "ADMINISTRATION_SETTINGS_READ_FAILED", "The workspace Settings overview could not be read.")
    except (SQLAlchemyError, ValidationError, ValueError, TypeError, KeyError):
        logger.exception("Dashboard Administration Settings source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "ADMINISTRATION_SETTINGS_READ_FAILED", "The workspace Settings source did not satisfy the workspace-scoped Dashboard contract.")
    except Exception:
        logger.exception("Dashboard Administration Settings source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "ADMINISTRATION_SETTINGS_READ_FAILED", "The workspace Settings source is temporarily unavailable.")


def read_administration_summary(
    workspace_id: int,
    *,
    db: Session,
    workspace_access: Any,
) -> DashboardDomainSourceResult:
    """Combine independent read-authorized Administration subdomains without overstating coverage."""
    governance_result = read_administration_data_governance_summary(
        workspace_id, db=db, workspace_access=workspace_access
    )
    settings_result = read_administration_settings_summary(
        workspace_id, db=db, workspace_access=workspace_access
    )
    governance = None
    if isinstance(governance_result.data, DashboardAdministrationSummary):
        governance = governance_result.data.data_governance
    settings = settings_result.data if isinstance(settings_result.data, DashboardAdministrationSettingsSummary) else None

    if governance is None and settings is None:
        if governance_result.source.status == "not_authorized" and settings_result.source.status == "not_authorized":
            return _not_authorized(
                "administration",
                "ADMINISTRATION_V2.DATA_GOVERNANCE_AND_SETTINGS_OVERVIEW",
                "ADMINISTRATION_READ_ACCESS_DENIED",
                "The authenticated workspace principal is not authorized for the connected Administration subdomains. No Administration metadata is reported.",
            )
        if governance_result.source.status == "unavailable" and settings_result.source.status == "unavailable":
            return _unavailable(
                "administration",
                "ADMINISTRATION_V2.DATA_GOVERNANCE_AND_SETTINGS_OVERVIEW",
                "ADMINISTRATION_READ_FAILED",
                "The connected Administration subdomains could not be read.",
            )
        return _source_result(
            domain="administration",
            source_reference="ADMINISTRATION_V2.DATA_GOVERNANCE_AND_SETTINGS_OVERVIEW",
            status="partial",
            limitation_code="ADMINISTRATION_SUBDOMAIN_COVERAGE_PARTIAL",
            limitation_message="No connected Administration subdomain returned a reportable summary for this principal.",
            retrieved_at=_now_utc(),
        )

    messages = []
    if governance is None:
        messages.append(governance_result.source.limitation_message or "Data Governance was not reported for this principal.")
    if settings is None:
        messages.append(settings_result.source.limitation_message or "Workspace Settings metadata was not reported for this principal.")
    messages.append(
        "Administration coverage remains partial: membership, roles, invitations, and other Administration controls are not included in this projection."
    )
    summary = DashboardAdministrationSummary(data_governance=governance, settings=settings)
    return _source_result(
        domain="administration",
        source_reference="ADMINISTRATION_V2.DATA_GOVERNANCE_AND_SETTINGS_OVERVIEW",
        status="partial",
        data=summary,
        limitation_code="ADMINISTRATION_SUBDOMAIN_COVERAGE_PARTIAL",
        limitation_message=" ".join(message for message in messages if message),
        retrieved_at=_now_utc(),
    )


def read_market_environment_context(
    workspace_id: int,
    *,
    db: Session,
    workspace_access: Any,
) -> DashboardDomainSourceResult:
    """Read the bounded Market Environment dashboard projection under the canonical domain gate."""
    domain = "market_environment"
    reference = "MARKET_ENVIRONMENT.DASHBOARD_CONTEXT"
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")
    if not _workspace_matches(workspace_id, workspace_access):
        return _not_authorized(
            domain, reference, "MARKET_ENVIRONMENT_WORKSPACE_SCOPE_MISMATCH",
            "The Dashboard authorization context did not confirm the requested workspace. No Market Environment records were queried.",
        )

    try:
        with timed_stage("market_environment_context.authorization"):
            _MARKET_ENVIRONMENT_OVERVIEW_READ(workspace_access, db)
        with timed_stage("market_environment_context.projection"):
            raw = build_dashboard_market_environment_context(workspace_id, db=db)
            if not isinstance(raw, dict) or raw.get("workspace_id") != workspace_id:
                raise ValueError("Market Environment did not confirm the requested workspace scope.")
            summary = DashboardMarketEnvironmentContextData(**raw)
        return _source_result(
            domain=domain,
            source_reference=reference,
            status="available",
            data=summary,
            retrieved_at=_now_utc(),
        )
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            return _not_authorized(
                domain, reference, "MARKET_ENVIRONMENT_ACCESS_DENIED",
                "The authenticated workspace principal does not have the required Market Environment overview access. No source metrics are reported.",
            )
        logger.exception("Dashboard Market Environment context source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "MARKET_ENVIRONMENT_READ_FAILED", "The Market Environment context projection could not be read.")
    except (SQLAlchemyError, ValidationError, ValueError, TypeError, KeyError):
        logger.exception("Dashboard Market Environment context source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "MARKET_ENVIRONMENT_READ_FAILED", "The Market Environment context source did not satisfy the Dashboard projection contract.")
    except Exception:
        logger.exception("Dashboard Market Environment context source failed", extra={"workspace_id": workspace_id})
        return _unavailable(domain, reference, "MARKET_ENVIRONMENT_READ_FAILED", "The Market Environment context source is temporarily unavailable.")
