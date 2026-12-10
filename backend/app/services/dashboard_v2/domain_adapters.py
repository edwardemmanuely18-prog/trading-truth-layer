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
    require_v2_optional_entitlement,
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
    DashboardEvidenceAcquisitionSummary,
    DashboardMarketEnvironmentSummary,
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
from app.services.market_environment.api.overview_projection import build_market_environment_overview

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
            raw = build_market_environment_overview(workspace_id=workspace_id, db=db)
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
