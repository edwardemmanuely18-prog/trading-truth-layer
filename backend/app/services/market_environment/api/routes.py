from __future__ import annotations
import logging
import os
from datetime import date, datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import select, func, case, or_, and_
from app.core.db import get_db
from app.core.rls_context import set_rls_market_environment_state_write_context
from app.api.deps import get_ucs_service
from app.api.authorization_v2_deps import require_v2_domain_access
from app.services.market_environment.repositories.market_environment_repository import MarketEnvironmentRepository
from app.services.market_environment.acquisition.execution import AcquisitionExecutionService
from app.services.market_environment.acquisition.intelligence import (
    coverage_status, dataset_guidance_profile, preflight_warnings, recommended_backfill_window, recommended_window, series_profile,
)
from app.services.market_environment.state.snapshot_service import EnvironmentSnapshotService
from app.services.market_environment.state.contemporaneous_materialization import ContemporaneousDimensionStateMaterializer
from app.services.market_environment.context.claim_scope_adapter import ClaimScopeAdapter
from app.services.market_environment.context.relevance_resolver import RelevanceResolver
from app.services.market_environment.analytics.service import IndicatorAnalyticsService
from app.services.market_environment.schemas.analytics import IndicatorRecomputeRequest
from app.services.market_environment.analytics.timeline_service import AnalyticsTimelineService, EXECUTION_ENGINE_VERSION
from app.services.market_environment.models import MarketEnvironmentIndicator, MarketEnvironmentConnector, MarketEnvironmentRelease, MarketEnvironmentAuditEvent, MarketEnvironmentSeries, MarketEnvironmentObservation, MarketEnvironmentAnalyticsBatch, MarketEnvironmentAnalyticsResult
from app.services.market_environment.context.context_snapshot_service import ClaimContextSnapshotService
from app.services.market_environment.schemas.acquisition import AcquisitionRunCreate
from app.services.market_environment.schemas.source import ConnectorUpdate
from app.services.market_environment.models import MarketEnvironmentSource, MarketEnvironmentDataset
from app.services.market_environment.models import MarketEnvironmentAcquisitionRun, MarketEnvironmentClaimContextSnapshot, MarketEnvironmentStateScopeProfile
from app.services.market_environment.api.dependencies import (
    require_market_environment_platform_admin,
    require_market_environment_audit_access,
    require_market_environment_operating_user,
    require_market_environment_page_access,
)
from app.services.market_environment.api.overview_projection import build_market_environment_overview
from app.services.market_environment.acquisition.scheduler import MarketEnvironmentScheduler

logger = logging.getLogger(__name__)

router=APIRouter(prefix="/workspaces/{workspace_id}/market-environment",tags=["Market Environment"])

@router.get("/overview")
def overview(workspace_id:int, access=Depends(require_market_environment_page_access('overview', operation_entitlements=('feature.market_environment.analytics.core',), requires_market_data=True, requires_advanced_mode=False)), db:Session=Depends(get_db)):
    return build_market_environment_overview(workspace_id=workspace_id, db=db)

@router.get("/sources")
def sources(workspace_id:int, access=Depends(require_market_environment_page_access('sources', operation_entitlements=(), requires_market_data=False, requires_advanced_mode=False)), db:Session=Depends(get_db)):
    return [_source(x) for x in MarketEnvironmentRepository(db).list_sources()]

@router.get("/connectors")
def connectors(workspace_id:int, access=Depends(require_market_environment_page_access('connectors', operation_entitlements=(), requires_market_data=False, requires_advanced_mode=False)), db:Session=Depends(get_db)):
    from sqlalchemy import select
    rows=db.execute(select(MarketEnvironmentConnector).order_by(MarketEnvironmentConnector.connector_code)).scalars().all()
    return [{"id":x.id,"source_id":x.source_id,"connector_code":x.connector_code,"connector_version":x.connector_version,"enabled":x.enabled,
        "credential_env_names":x.credential_env_names,"configuration":x.configuration,"licensing_status":x.licensing_status,"last_success_at":x.last_success_at,"last_failure_at":x.last_failure_at,"last_error_code":x.last_error_code,
        "credential_values_exposed":False} for x in rows]

@router.patch("/connectors/{connector_code}")
def update_connector(workspace_id:int,connector_code:str,payload:ConnectorUpdate,user=Depends(require_market_environment_platform_admin),db:Session=Depends(get_db)):
    row=db.query(MarketEnvironmentConnector).filter(MarketEnvironmentConnector.connector_code==connector_code.upper()).first()
    if row is None: raise HTTPException(404,"Market Environment connector not found.")
    if payload.enabled is not None: row.enabled=payload.enabled
    if payload.licensing_status is not None: row.licensing_status=payload.licensing_status.upper()
    if payload.configuration is not None: row.configuration=payload.configuration
    if payload.credential_env_names is not None: row.credential_env_names=payload.credential_env_names
    db.add(row)
    db.add(MarketEnvironmentAuditEvent(workspace_id=None,provenance_scope="PLATFORM",actor_user_id=user.id,event_type="CONNECTOR_CONFIGURATION_UPDATED",
        entity_type="CONNECTOR",entity_id=row.id,event_payload={"connector_code":row.connector_code,"enabled":row.enabled,
        "licensing_status":row.licensing_status,"credential_env_names":row.credential_env_names,"secret_values_stored":False}))
    db.commit(); db.refresh(row)
    return {"id":row.id,"connector_code":row.connector_code,"enabled":row.enabled,"licensing_status":row.licensing_status,"credential_env_names":row.credential_env_names,"configuration":row.configuration,"credential_values_exposed":False}

@router.get("/datasets")
def datasets(workspace_id:int, source_code:str|None=None, access=Depends(require_market_environment_page_access('datasets', operation_entitlements=(), requires_market_data=False, requires_advanced_mode=False)), db:Session=Depends(get_db)):
    return [_dataset(x) for x in MarketEnvironmentRepository(db).list_datasets(source_code)]

@router.get("/series")
def series(workspace_id:int, dimension_code:str|None=None, access=Depends(require_market_environment_page_access('series', operation_entitlements=(), requires_market_data=False, requires_advanced_mode=False)), db:Session=Depends(get_db)):
    return [_series(x) for x in MarketEnvironmentRepository(db).list_series(dimension_code)]

@router.get("/acquisition/intelligence/{dataset_code}")
def acquisition_intelligence(
    workspace_id: int,
    dataset_code: str,
    start_date: date | None = None,
    end_date: date | None = None,
    claim_period_start: date | None = None,
    claim_period_end: date | None = None,
    collection_mode: str = Query("HISTORICAL_BACKFILL"),
    series_codes: list[str] | None = Query(None),
    access=Depends(require_market_environment_page_access('acquisition', operation_entitlements=(), requires_market_data=True, requires_advanced_mode=False)),
    db: Session = Depends(get_db),
):
    """Return catalog guidance and a read-only inventory of stored canonical observations.

    This endpoint does not probe providers, run acquisition, or determine Claim Context
    eligibility. Provider availability remains unconfirmed until a collection executes.
    """
    code = dataset_code.strip().upper()
    dataset = db.execute(
        select(MarketEnvironmentDataset).where(
            MarketEnvironmentDataset.dataset_code == code,
            MarketEnvironmentDataset.enabled.is_(True),
        )
    ).scalar_one_or_none()
    if dataset is None:
        raise HTTPException(404, "Enabled Market Environment dataset not found.")

    source = db.get(MarketEnvironmentSource, dataset.source_id)
    connector = None
    if source is not None:
        # Match the same connector identity used by AcquisitionExecutionService.
        connector = db.execute(
            select(MarketEnvironmentConnector).where(
                MarketEnvironmentConnector.source_id == source.id,
                MarketEnvironmentConnector.connector_code == source.source_code,
            )
        ).scalar_one_or_none()

    all_series = db.execute(
        select(MarketEnvironmentSeries)
        .where(
            MarketEnvironmentSeries.dataset_id == dataset.id,
            MarketEnvironmentSeries.enabled.is_(True),
        )
        .order_by(MarketEnvironmentSeries.series_name, MarketEnvironmentSeries.series_code)
    ).scalars().all()
    normalized_codes = [str(item).strip().upper() for item in (series_codes or []) if str(item).strip()]
    if normalized_codes:
        known_codes = {row.series_code.upper() for row in all_series}
        unknown = sorted(set(normalized_codes) - known_codes)
        if unknown:
            raise HTTPException(422, f"Requested series do not belong to this dataset: {', '.join(unknown)}")
        selected = [row for row in all_series if row.series_code.upper() in set(normalized_codes)]
    else:
        # No series filter is used for the initial dataset-level view. It describes
        # all enabled series until the operator checks a narrower selection.
        selected = all_series

    if start_date and end_date and start_date > end_date:
        raise HTTPException(422, "Acquisition start date must be on or before end date.")
    if claim_period_start and claim_period_end and claim_period_start > claim_period_end:
        raise HTTPException(422, "Claim period start must be on or before end date.")
    if bool(claim_period_start) != bool(claim_period_end):
        raise HTTPException(422, "Provide both claim-period start and end dates to calculate a recommendation.")
    normalized_mode = str(collection_mode or "HISTORICAL_BACKFILL").strip().upper()
    if normalized_mode not in {"LATEST_COLLECTION", "HISTORICAL_BACKFILL", "CLAIM_PERIOD_SUPPORT"}:
        raise HTTPException(422, "Unsupported acquisition collection mode.")

    profiles = [series_profile(row) for row in selected]
    today_utc = datetime.now(timezone.utc).date()
    recommendation = None
    if profiles and normalized_mode == "CLAIM_PERIOD_SUPPORT" and claim_period_start and claim_period_end:
        recommendation = recommended_window(profiles, claim_period_start, claim_period_end)
    elif profiles and normalized_mode == "HISTORICAL_BACKFILL":
        recommendation = recommended_backfill_window(profiles, today_utc)

    # Stored-coverage inventory follows the displayed recommendation until the
    # operator enters/applies explicit dates. Preflight validation below receives
    # only the actual form inputs, so recommendations never satisfy a required field.
    inventory_start = start_date.isoformat() if start_date else (recommendation.get("recommended_start_date") if recommendation else None)
    inventory_end = end_date.isoformat() if end_date else (recommendation.get("recommended_end_date") if recommendation else None)
    inventory_start_date = date.fromisoformat(inventory_start) if inventory_start else None
    inventory_end_date = date.fromisoformat(inventory_end) if inventory_end else None

    coverage_by_code: dict[str, dict[str, object]] = {}
    selected_ids = [row.id for row in selected]
    if selected_ids:
        window_predicates = []
        if inventory_start_date:
            window_predicates.append(MarketEnvironmentObservation.observation_period_start >= inventory_start_date)
        if inventory_end_date:
            window_predicates.append(MarketEnvironmentObservation.observation_period_start <= inventory_end_date)
        in_window_condition = and_(*window_predicates) if window_predicates else None
        linked_release_has_time = or_(
            MarketEnvironmentRelease.published_at.is_not(None),
            MarketEnvironmentRelease.vintage_date.is_not(None),
        )
        observation_has_time = or_(
            MarketEnvironmentObservation.vintage_date.is_not(None),
            MarketEnvironmentObservation.released_at.is_not(None),
        )
        # Inventory source-time evidence from either the canonical observation
        # columns or its linked source-release record. This is not an eligibility
        # decision and does not alter Claim Context's resolver.
        source_timed_condition = or_(observation_has_time, linked_release_has_time)
        unknown_timing_condition = and_(
            MarketEnvironmentObservation.vintage_date.is_(None),
            MarketEnvironmentObservation.released_at.is_(None),
            MarketEnvironmentRelease.published_at.is_(None),
            MarketEnvironmentRelease.vintage_date.is_(None),
            MarketEnvironmentObservation.temporal_availability_basis.notin_(["OBSERVATION_DATE_ONLY", "OBSERVATION_DATE_ONLY_LICENSED"]),
        )
        observation_date_only_condition = and_(
            MarketEnvironmentObservation.temporal_availability_basis.in_(["OBSERVATION_DATE_ONLY", "OBSERVATION_DATE_ONLY_LICENSED"]),
            MarketEnvironmentObservation.vintage_date.is_(None),
            MarketEnvironmentObservation.released_at.is_(None),
            MarketEnvironmentRelease.published_at.is_(None),
            MarketEnvironmentRelease.vintage_date.is_(None),
        )
        rows = db.execute(
            select(
                MarketEnvironmentObservation.series_id.label("series_id"),
                func.count(MarketEnvironmentObservation.id).label("current_observation_count"),
                func.min(MarketEnvironmentObservation.observation_period_start).label("first_observation_period"),
                func.max(MarketEnvironmentObservation.observation_period_start).label("latest_observation_period"),
                func.coalesce(func.sum(case((source_timed_condition, 1), else_=0)), 0).label("source_timed_observation_count"),
                func.coalesce(func.sum(case((MarketEnvironmentRelease.published_at.is_not(None), 1), else_=0)), 0).label("linked_release_published_at_count"),
                func.coalesce(func.sum(case((MarketEnvironmentRelease.vintage_date.is_not(None), 1), else_=0)), 0).label("linked_release_vintage_count"),
                func.coalesce(func.sum(case((observation_date_only_condition, 1), else_=0)), 0).label("observation_date_only_count"),
                func.coalesce(func.sum(case((unknown_timing_condition, 1), else_=0)), 0).label("unknown_or_unresolved_timing_count"),
                (func.coalesce(func.sum(case((in_window_condition, 1), else_=0)), 0) if in_window_condition is not None else func.count(MarketEnvironmentObservation.id)).label("collection_window_count"),
            )
            .outerjoin(MarketEnvironmentRelease, MarketEnvironmentRelease.id == MarketEnvironmentObservation.release_id)
            .where(
                MarketEnvironmentObservation.series_id.in_(selected_ids),
                MarketEnvironmentObservation.is_current.is_(True),
            )
            .group_by(MarketEnvironmentObservation.series_id)
        ).all()
        by_id = {row.series_id: row for row in rows}
        for series_row, item_profile in zip(selected, profiles):
            row = by_id.get(series_row.id)
            coverage = {
                "current_observation_count": int(row.current_observation_count or 0) if row else 0,
                "collection_window_count": int(row.collection_window_count or 0) if row else 0,
                "source_timed_observation_count": int(row.source_timed_observation_count or 0) if row else 0,
                "linked_release_published_at_count": int(row.linked_release_published_at_count or 0) if row else 0,
                "linked_release_vintage_count": int(row.linked_release_vintage_count or 0) if row else 0,
                "observation_date_only_count": int(row.observation_date_only_count or 0) if row else 0,
                "unknown_or_unresolved_timing_count": int(row.unknown_or_unresolved_timing_count or 0) if row else 0,
                "first_observation_period": row.first_observation_period.isoformat() if row and row.first_observation_period else None,
                "latest_observation_period": row.latest_observation_period.isoformat() if row and row.latest_observation_period else None,
                "inventory_basis": "CURRENT_CANONICAL_OBSERVATIONS_IN_TTL",
            }
            coverage["coverage_status"] = coverage_status(coverage, inventory_start_date, inventory_end_date)
            coverage["period_gap_assessment"] = "NOT_ASSESSED_PROVIDER_CALENDAR_REQUIRED"
            coverage_by_code[item_profile["series_code"]] = coverage
    else:
        coverage_by_code = {}

    for item_profile in profiles:
        item_profile["availability"] = coverage_by_code.get(item_profile["series_code"], {
            "current_observation_count": 0,
            "collection_window_count": 0,
            "source_timed_observation_count": 0,
            "linked_release_published_at_count": 0,
            "linked_release_vintage_count": 0,
            "observation_date_only_count": 0,
            "unknown_or_unresolved_timing_count": 0,
            "first_observation_period": None,
            "latest_observation_period": None,
            "inventory_basis": "CURRENT_CANONICAL_OBSERVATIONS_IN_TTL",
            "coverage_status": "NO_STORED_OBSERVATIONS",
            "period_gap_assessment": "NOT_ASSESSED_PROVIDER_CALENDAR_REQUIRED",
        })

    source_code = source.source_code if source else "UNKNOWN"
    dataset_guidance = dataset_guidance_profile(dataset)

    required_env_names = list(connector.credential_env_names or []) if connector else []
    if source_code == "CBOE":
        for name in ("CBOE_MARKET_DATA_API_BASE_URL", "CBOE_MARKET_DATA_API_TOKEN"):
            if name not in required_env_names:
                required_env_names.append(name)
    missing_credentials = [name for name in required_env_names if not os.getenv(name, "").strip()]
    license_flag_missing = source_code == "CBOE" and os.getenv("CBOE_MARKET_DATA_LICENSED", "").strip().lower() not in {"1", "true", "yes"}

    licensing_class = (source.licensing_class if source else None) or "UNKNOWN"
    licensing_status = (connector.licensing_status if connector else None) or "UNCONFIRMED"
    warnings = preflight_warnings(
        profiles,
        coverage_by_code,
        start_date,
        end_date,
        collection_mode=normalized_mode,
        claim_period_start=claim_period_start,
        claim_period_end=claim_period_end,
        source_enabled=bool(source.enabled) if source else False,
        connector_present=connector is not None,
        connector_enabled=bool(connector.enabled) if connector else False,
        licensing_class=licensing_class,
        licensing_status=licensing_status,
        missing_credentials=missing_credentials,
        license_evidence_missing=license_flag_missing,
        series_selected=bool(normalized_codes),
    )

    current_series_count = sum(1 for item in profiles if int(item["availability"]["current_observation_count"]) > 0)
    window_series_count = sum(1 for item in profiles if int(item["availability"]["collection_window_count"]) > 0)
    source_timed_count = sum(int(item["availability"]["source_timed_observation_count"]) for item in profiles)
    linked_release_published_count = sum(int(item["availability"]["linked_release_published_at_count"]) for item in profiles)
    linked_release_vintage_count = sum(int(item["availability"]["linked_release_vintage_count"]) for item in profiles)
    observation_date_only_count = sum(int(item["availability"]["observation_date_only_count"]) for item in profiles)
    unknown_timing_count = sum(int(item["availability"]["unknown_or_unresolved_timing_count"]) for item in profiles)

    if source is None:
        provider_readiness = "SOURCE_NOT_FOUND"
    elif not source.enabled:
        provider_readiness = "SOURCE_DISABLED"
    elif connector is None:
        provider_readiness = "CONNECTOR_NOT_CONFIGURED"
    elif not connector.enabled:
        provider_readiness = "CONNECTOR_DISABLED"
    elif missing_credentials:
        provider_readiness = "CREDENTIALS_MISSING"
    elif license_flag_missing or (licensing_class.upper() not in {"PUBLIC", "OPEN_GOVERNMENT", "PUBLIC_WITH_TERMS"} and licensing_status.upper() not in {"LICENSED_INTERNAL_USE", "LICENSED_RESEARCH"}):
        provider_readiness = "ENTITLEMENT_REQUIRED"
    elif connector.last_success_at is not None:
        provider_readiness = "PREVIOUSLY_SUCCEEDED_NOT_LIVE_CHECKED"
    else:
        provider_readiness = "CONFIGURED_NOT_TESTED"

    return {
        "dataset": {
            "id": dataset.id,
            "dataset_code": dataset.dataset_code,
            "dataset_name": dataset.dataset_name,
            "description": dataset.description,
            "default_frequency": dataset.default_frequency,
            "revision_policy": dataset.revision_policy,
            "schedule_interval_minutes": dataset.schedule_interval_minutes,
            "enabled": dataset.enabled,
        },
        "provider": {
            "source_code": source_code,
            "source_name": source.source_name if source else "Provider unavailable",
            "documentation_url": source.documentation_url if source else None,
            "terms_url": source.terms_url if source else None,
            "base_url": source.base_url if source else None,
            "authentication_type": source.authentication_type if source else "UNKNOWN",
            "authority_class": source.authority_class if source else "UNKNOWN",
            "licensing_class": licensing_class,
            "connector_code": connector.connector_code if connector else None,
            "connector_present": connector is not None,
            "connector_enabled": bool(connector.enabled) if connector else False,
            "source_enabled": bool(source.enabled) if source else False,
            "licensing_status": licensing_status,
            "readiness_status": provider_readiness,
            "missing_environment_names": missing_credentials,
            "last_success_at": connector.last_success_at if connector else None,
            "last_failure_at": connector.last_failure_at if connector else None,
            "last_error_code": connector.last_error_code if connector else None,
            "credential_values_exposed": False,
        },
        "dataset_guidance": dataset_guidance,
        "collection_modes": [
            {"code": "LATEST_COLLECTION", "label": "Latest collection", "description": "Leave date bounds blank and let the connector apply its configured default/latest behavior."},
            {"code": "HISTORICAL_BACKFILL", "label": "Historical backfill", "description": "Specify an explicit observation-period range for backfill or targeted replenishment."},
            {"code": "CLAIM_PERIOD_SUPPORT", "label": "Claim-period support", "description": "Enter the fixed claim scope. TTL recommends a frequency-aware lookback; the claim scope itself does not change."},
        ],
        "selected_series_count": len(profiles),
        "guidance_scope": "SELECTED_SERIES" if normalized_codes else "ALL_ENABLED_SERIES",
        "frequency_scope": sorted({item["frequency"] for item in profiles}),
        "recommended_window": recommendation,
        "inventory_window": {
            "start_date": inventory_start,
            "end_date": inventory_end,
            "basis": "RECOMMENDED_OBSERVATION_PERIOD_WINDOW" if recommendation and not (start_date or end_date) else ("SELECTED_OBSERVATION_PERIOD_WINDOW" if start_date or end_date else "ALL_CURRENT_STORED_PERIODS"),
        },
        "provider_availability_assessment": {
            "status": "NOT_PROBED_LIVE",
            "message": "This screen reports provider capabilities and records already stored in TTL. It does not send a live availability request to the external provider.",
            "missing_period_assessment": "NOT_ASSESSED_PROVIDER_CALENDAR_REQUIRED",
            "missing_period_note": "Exact missing periods are not inferred from date gaps because daily/weekly providers use different business-day, holiday and release calendars.",
        },
        "stored_data_inventory": {
            "series_with_current_observations": current_series_count,
            "series_with_observations_in_inventory_window": window_series_count,
            "selected_series": len(profiles),
            "current_observation_rows": sum(int(item["availability"]["current_observation_count"]) for item in profiles),
            "collection_window_observation_rows": sum(int(item["availability"]["collection_window_count"]) for item in profiles),
            "source_timed_observation_rows": source_timed_count,
            "linked_release_published_at_rows": linked_release_published_count,
            "linked_release_vintage_rows": linked_release_vintage_count,
            "observation_date_only_rows": observation_date_only_count,
            "unknown_or_unresolved_timing_rows": unknown_timing_count,
            "basis": "Current canonical observations already stored in TTL; not a live provider query and not a Claim Context eligibility result.",
        },
        "preflight": {
            "blocking_issues": [item for item in warnings if item["severity"] == "BLOCKING"],
            "warnings": [item for item in warnings if item["severity"] != "BLOCKING"],
            "can_create_run": not any(item["severity"] == "BLOCKING" for item in warnings),
        },
        "series": profiles,
    }


@router.get("/dimensions")
def dimensions(workspace_id:int, access=Depends(require_market_environment_page_access('dimension_states', operation_entitlements=(), requires_market_data=False, requires_advanced_mode=False)), db:Session=Depends(get_db)):
    return [{"dimension_code":x.dimension_code,"display_name":x.display_name,"description":x.description,"core_dimension":x.core_dimension,"methodology_status":x.methodology_status,"display_order":x.display_order} for x in MarketEnvironmentRepository(db).list_dimensions()]

@router.get("/observations")
def observations(
    workspace_id:int,
    series_id:str|None=None,
    dimension_code:str|None=None,
    start_date:date|None=None,
    end_date:date|None=None,
    limit:int=Query(500,ge=1,le=5000),
    offset:int=Query(0,ge=0),
    paged:bool=Query(False),
    exclude_series_ids:list[str]|None=Query(None),
    access=Depends(require_market_environment_page_access('observation', operation_entitlements=(), requires_market_data=True, requires_advanced_mode=False)),
    db:Session=Depends(get_db),
):
    if start_date and end_date and start_date>end_date:
        raise HTTPException(422,"start_date must be on or before end_date")
    repository=MarketEnvironmentRepository(db)
    if paged:
        page_rows,total=repository.list_observations_page(
            series_id,dimension_code,start_date,end_date,limit,offset,exclude_series_ids
        )
        return {
            "items": [_observation(x) for x in page_rows],
            "total": total,
            "limit": min(max(limit,1),500),
            "offset": max(offset,0),
            "has_next": max(offset,0)+len(page_rows)<total,
            "has_previous": max(offset,0)>0,
        }
    # Preserve the legacy array response for existing API consumers.
    return [_observation(x) for x in repository.list_observations(series_id,dimension_code,start_date,end_date,limit)]

@router.get("/states")
def states(
    workspace_id:int,
    scope_code:str="GLOBAL",
    limit:int=Query(500,ge=1,le=2000),
    snapshot_id:str|None=None,
    access=Depends(require_market_environment_page_access('dimension_states', operation_entitlements=('feature.market_environment.analytics.core',), requires_market_data=True, requires_advanced_mode=False)),
    db:Session=Depends(get_db),
):
    return [_state(x) for x in MarketEnvironmentRepository(db).list_states(scope_code,limit,snapshot_id)]


@router.post("/states/materialize-for-claim/{claim_id}", status_code=201)
def materialize_contemporaneous_claim_scope_states(
    workspace_id: int,
    claim_id: int,
    version_number: int = Query(..., ge=1),
    user=Depends(require_market_environment_operating_user),
    db: Session = Depends(get_db),
    ucs=Depends(get_ucs_service),
    claim_operations_access=Depends(require_v2_domain_access("claim_operations", "read_only")),
    market_environment_access=Depends(require_market_environment_page_access('dimension_states', minimum_level='operating', operation_entitlements=('feature.market_environment.analytics.core', 'feature.market_environment.claim_context.read'), requires_market_data=True, requires_advanced_mode=False)),
):
    """Register the canonical claim scope and materialize states for today's UTC date.

    This endpoint never accepts a caller-supplied as-of date and cannot backdate generated_at.
    """
    loaded = ucs.load_claim_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        load_snapshot=False,
    )
    if not loaded.found or loaded.claim is None:
        raise HTTPException(404, "Canonical claim/version not found.")
    try:
        set_rls_market_environment_state_write_context(db, True)
        claim_context = ClaimScopeAdapter().from_claim(loaded.claim)
        relevance = RelevanceResolver().resolve(claim_context)
        if relevance.get("status") != "RESOLVED":
            raise ValueError("The canonical claim did not resolve market dimensions for contemporaneous state materialization.")
        outcome = ContemporaneousDimensionStateMaterializer(db).materialize_for_claim(
            claim_context,
            relevance.get("dimension_codes", []),
            created_by_user_id=user.id,
        )
        db.add(MarketEnvironmentAuditEvent(
            workspace_id=workspace_id,
            provenance_scope="WORKSPACE",
            actor_user_id=user.id,
            event_type="ENVIRONMENT_STATE_CONTEMPORANEOUS_MATERIALIZATION_REQUESTED",
            entity_type="STATE_SCOPE_PROFILE",
            entity_id=str(outcome.get("scope_code") or "UNRESOLVED")[:64],
            event_payload={
                "claim_id": claim_id,
                "version_number": version_number,
                "scope_code": outcome.get("scope_code"),
                "scope_profile_created": outcome.get("scope_profile_created"),
                "status": outcome.get("status"),
                "snapshot_id": outcome.get("snapshot_id"),
                "as_of_date": outcome.get("as_of_date"),
                "generated_at": outcome.get("generated_at"),
                "dimension_count": outcome.get("dimension_count", 0),
                "eligible_for_claim_period": outcome.get("eligible_for_claim_period"),
            },
        ))
        db.commit()
        return outcome
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(500, "Contemporaneous environment-state materialization failed. Review the server-side diagnostic.") from exc


@router.post("/states/scheduler/materialize-due")
def materialize_due_contemporaneous_state_scopes(
    workspace_id: int,
    user=Depends(require_market_environment_platform_admin),
    db: Session = Depends(get_db),
):
    """Run daily UTC materialization for all registered, due scope profiles."""
    try:
        set_rls_market_environment_state_write_context(db, True)
        outcomes = ContemporaneousDimensionStateMaterializer(db).materialize_due_profiles()
        summary = {
            "due_profiles_checked": len(outcomes),
            "materialized": sum(1 for row in outcomes if row.get("status") == "MATERIALIZED"),
            "already_materialized": sum(1 for row in outcomes if row.get("status") == "ALREADY_MATERIALIZED"),
            "blocked": sum(1 for row in outcomes if str(row.get("status", "")).startswith("BLOCKED")),
            "failed": sum(1 for row in outcomes if row.get("status") == "FAILED"),
        }
        db.add(MarketEnvironmentAuditEvent(
            workspace_id=None,
            provenance_scope="PLATFORM",
            actor_user_id=user.id,
            event_type="ENVIRONMENT_STATE_DAILY_MATERIALIZATION_SCHEDULER_EXECUTED",
            entity_type="STATE_MATERIALIZATION_SCHEDULER",
            entity_id="DAILY",
            event_payload={"summary": summary, "scope_outcomes": outcomes[:50]},
        ))
        db.commit()
        return {"summary": summary, "outcomes": outcomes}
    except Exception as exc:
        db.rollback()
        raise HTTPException(500, "Daily environment-state materialization scheduler failed. Review the server-side diagnostic.") from exc


@router.get("/states/scope-profiles")
def list_contemporaneous_state_scope_profiles(
    workspace_id: int,
    user=Depends(require_market_environment_platform_admin),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(MarketEnvironmentStateScopeProfile).order_by(MarketEnvironmentStateScopeProfile.scope_code)
    ).scalars().all()
    return [
        {
            "scope_code": row.scope_code,
            "scope_definition": row.scope_definition,
            "dimension_codes": row.dimension_codes,
            "enabled": row.enabled,
            "cadence_code": row.cadence_code,
            "scheduled_time_utc": row.scheduled_time_utc.isoformat(),
            "last_materialized_date": row.last_materialized_date,
            "last_materialized_at": row.last_materialized_at,
            "last_snapshot_id": row.last_snapshot_id,
            "last_status": row.last_status,
            "last_error": row.last_error,
        }
        for row in rows
    ]


@router.get("/states/snapshots")
def state_snapshots(
    workspace_id:int,
    scope_code:str="GLOBAL",
    limit:int=Query(50,ge=1,le=200),
    access=Depends(require_market_environment_page_access('dimension_states', operation_entitlements=('feature.market_environment.analytics.core',), requires_market_data=True, requires_advanced_mode=False)),
    db:Session=Depends(get_db),
):
    """Return one history record per materialized dimension-state snapshot."""
    return MarketEnvironmentRepository(db).list_state_snapshots(scope_code,limit)

@router.get("/analytics/methods")
def analytics_methods(workspace_id:int, access=Depends(require_market_environment_page_access('analytics', operation_entitlements=('feature.market_environment.analytics.core',), requires_market_data=False, requires_advanced_mode=False))):
    from app.services.market_environment.analytics.methodology_registry import METHODS
    return [
        {
            "code": method.code,
            "version": method.version,
            "name": method.name,
            "minimum_points": method.minimum_points,
            "description": method.description,
            "formula": method.formula,
            "unit_rule": method.unit_rule,
            "input_requirements": method.input_requirements,
        }
        for method in METHODS.values()
    ]


@router.get("/analytics/availability")
def analytics_availability(
    workspace_id:int,
    series_ids:list[str]|None=Query(None),
    access=Depends(require_market_environment_page_access('analytics', operation_entitlements=('feature.market_environment.analytics.core',), requires_market_data=True, requires_advanced_mode=False)),
    db:Session=Depends(get_db),
):
    """Current value-bearing observation coverage by enabled series.

    This is an availability diagnostic, not a point-in-time or publication-time
    eligibility assertion. Unknown temporal availability is counted separately.
    """
    from sqlalchemy import and_, case, func, or_, select
    join_condition = and_(
        MarketEnvironmentObservation.series_id == MarketEnvironmentSeries.id,
        MarketEnvironmentObservation.is_current.is_(True),
        or_(
            MarketEnvironmentObservation.normalized_value.is_not(None),
            MarketEnvironmentObservation.raw_value.is_not(None),
        ),
    )
    query = (
        select(
            MarketEnvironmentSeries.id.label("series_id"),
            func.count(MarketEnvironmentObservation.id).label("available_observations"),
            func.max(MarketEnvironmentObservation.observation_period_start).label("latest_period"),
            func.coalesce(func.sum(case((MarketEnvironmentObservation.released_at.is_not(None), 1), else_=0)), 0).label("with_provider_release_time"),
            func.coalesce(func.sum(case((MarketEnvironmentObservation.vintage_date.is_not(None), 1), else_=0)), 0).label("with_source_vintage"),
            func.coalesce(func.sum(case((MarketEnvironmentObservation.temporal_availability_basis == "UNKNOWN", 1), else_=0)), 0).label("unknown_temporal_availability"),
        )
        .select_from(MarketEnvironmentSeries)
        .outerjoin(MarketEnvironmentObservation, join_condition)
        .where(MarketEnvironmentSeries.enabled.is_(True))
        .group_by(MarketEnvironmentSeries.id)
        .order_by(MarketEnvironmentSeries.series_name)
    )
    if series_ids:
        query = query.where(MarketEnvironmentSeries.id.in_(series_ids))
    rows = db.execute(query).all()
    return [
        {
            "series_id": row.series_id,
            "available_observations": int(row.available_observations or 0),
            "latest_period": row.latest_period.isoformat() if row.latest_period else None,
            "with_provider_release_time": int(row.with_provider_release_time or 0),
            "with_source_vintage": int(row.with_source_vintage or 0),
            "unknown_temporal_availability": int(row.unknown_temporal_availability or 0),
            "availability_basis": "CURRENT_CANONICAL_RECORDS_NOT_POINT_IN_TIME_ELIGIBILITY",
        }
        for row in rows
    ]


@router.get("/indicators")
def indicators(
    workspace_id: int,
    series_id: str | None = None,
    dimension_code: str | None = None,
    indicator_code: str | None = None,
    provider_code: str | None = None,
    frequency: str | None = None,
    search: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    paged: bool = Query(False),
    exclude_series_ids: list[str] | None = Query(None),
    access=Depends(require_market_environment_page_access('analytics', operation_entitlements=('feature.market_environment.analytics.core',), requires_market_data=True, requires_advanced_mode=False)),
    db: Session = Depends(get_db),
):
    from sqlalchemy import func, or_, select, desc
    from app.services.market_environment.models import MarketEnvironmentDataset, MarketEnvironmentSource

    query = (
        select(MarketEnvironmentIndicator, MarketEnvironmentSeries, MarketEnvironmentDataset, MarketEnvironmentSource)
        .join(MarketEnvironmentSeries, MarketEnvironmentSeries.id == MarketEnvironmentIndicator.series_id)
        .outerjoin(MarketEnvironmentDataset, MarketEnvironmentDataset.id == MarketEnvironmentSeries.dataset_id)
        .outerjoin(MarketEnvironmentSource, MarketEnvironmentSource.id == MarketEnvironmentDataset.source_id)
    )
    if series_id:
        query = query.where(MarketEnvironmentIndicator.series_id == series_id)
    if dimension_code:
        query = query.where(MarketEnvironmentIndicator.dimension_code == dimension_code.upper())
    if indicator_code:
        query = query.where(MarketEnvironmentIndicator.indicator_code == indicator_code.upper())
    if provider_code:
        query = query.where(MarketEnvironmentSource.source_code == provider_code.upper())
    if frequency:
        query = query.where(MarketEnvironmentSeries.frequency == frequency.upper())
    if start_date:
        query = query.where(MarketEnvironmentIndicator.observation_period_start >= start_date)
    if end_date:
        query = query.where(MarketEnvironmentIndicator.observation_period_start <= end_date)
    if exclude_series_ids:
        query = query.where(MarketEnvironmentIndicator.series_id.notin_([str(value) for value in exclude_series_ids]))
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.where(or_(
            MarketEnvironmentSeries.series_name.ilike(pattern),
            MarketEnvironmentSeries.series_code.ilike(pattern),
            MarketEnvironmentSeries.dimension_code.ilike(pattern),
            MarketEnvironmentIndicator.indicator_code.ilike(pattern),
            MarketEnvironmentIndicator.methodology_version.ilike(pattern),
            MarketEnvironmentSource.source_name.ilike(pattern),
        ))

    total = int(db.execute(
        select(func.count()).select_from(query.order_by(None).subquery())
    ).scalar_one())
    safe_limit = min(max(limit, 1), 100) if paged else min(max(limit, 1), 5000)
    safe_offset = max(offset, 0)
    pairs = db.execute(
        query.order_by(
            desc(MarketEnvironmentIndicator.observation_period_start),
            desc(MarketEnvironmentIndicator.calculated_at),
            desc(MarketEnvironmentIndicator.id),
        ).offset(safe_offset).limit(safe_limit)
    ).all()

    items = [{
        "id": indicator.id,
        "series_id": indicator.series_id,
        "series_code": series.series_code,
        "series_name": series.series_name,
        "provider_code": source.source_code if source else None,
        "provider_name": source.source_name if source else series.producer_authority,
        "dataset_code": dataset.dataset_code if dataset else None,
        "dataset_name": dataset.dataset_name if dataset else None,
        "dimension_code": indicator.dimension_code,
        "indicator_code": indicator.indicator_code,
        "methodology_version": indicator.methodology_version,
        "observation_period_start": indicator.observation_period_start,
        "vintage_date": indicator.vintage_date,
        "indicator_value": str(indicator.indicator_value) if indicator.indicator_value is not None else None,
        "unit": indicator.unit,
        "direction": indicator.direction,
        "result_status": indicator.result_status,
        "input_observation_ids": indicator.input_observation_ids,
        "methodology_metadata": indicator.methodology_metadata,
        "calculated_at": indicator.calculated_at,
    } for indicator, series, dataset, source in pairs]

    if not paged:
        return items
    return {
        "items": items,
        "total": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "has_next": safe_offset + len(items) < total,
        "has_previous": safe_offset > 0,
    }


def _analytics_batch_visible_summary(db: Session, batch_id: str, exclude_series_ids: list[str] | None = None):
    from sqlalchemy import func, case, select

    query = select(
        func.count(MarketEnvironmentAnalyticsResult.id).label("result_count"),
        func.count(func.distinct(MarketEnvironmentAnalyticsResult.series_id)).label("series_count"),
        func.sum(case((MarketEnvironmentAnalyticsResult.result_status == "COMPUTED", 1), else_=0)).label("computed"),
        func.sum(case((MarketEnvironmentAnalyticsResult.persisted_new.is_(True), 1), else_=0)).label("persisted"),
        func.sum(case((
            (MarketEnvironmentAnalyticsResult.indicator_id.is_not(None)) &
            (MarketEnvironmentAnalyticsResult.persisted_new.is_(False)), 1
        ), else_=0)).label("reused"),
        func.sum(case((MarketEnvironmentAnalyticsResult.result_status != "COMPUTED", 1), else_=0)).label("skipped"),
        func.count(MarketEnvironmentAnalyticsResult.observation_period_start).label("periods"),
    ).where(MarketEnvironmentAnalyticsResult.batch_id == batch_id)
    if exclude_series_ids:
        query = query.where(MarketEnvironmentAnalyticsResult.series_id.notin_([str(value) for value in exclude_series_ids]))
    row = db.execute(query).one()
    return {
        "result_count": int(row.result_count or 0),
        "selected_series_count": int(row.series_count or 0),
        "periods_evaluated": int(row.periods or 0),
        "outputs_computed": int(row.computed or 0),
        "outputs_persisted": int(row.persisted or 0),
        "outputs_reused": int(row.reused or 0),
        "outputs_skipped": int(row.skipped or 0),
    }


@router.get("/analytics/batches")
def analytics_batches(
    workspace_id: int,
    limit: int = Query(10, ge=1, le=50),
    offset: int = Query(0, ge=0),
    indicator_code: str | None = None,
    scope_code: str | None = None,
    status: str | None = None,
    search: str | None = None,
    exclude_series_ids: list[str] | None = Query(None),
    access=Depends(require_market_environment_page_access('analytics', operation_entitlements=('feature.market_environment.analytics.core', 'feature.market_environment.analytics.advanced'), requires_market_data=True, requires_advanced_mode=True)),
    db: Session = Depends(get_db),
):
    from sqlalchemy import func, or_, select, desc

    query = select(MarketEnvironmentAnalyticsBatch).where(
        MarketEnvironmentAnalyticsBatch.workspace_id == workspace_id
    )
    if indicator_code:
        query = query.where(MarketEnvironmentAnalyticsBatch.indicator_code == indicator_code.upper())
    if scope_code:
        query = query.where(MarketEnvironmentAnalyticsBatch.scope_code == scope_code.upper())
    if status:
        query = query.where(MarketEnvironmentAnalyticsBatch.status == status.upper())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.where(or_(
            MarketEnvironmentAnalyticsBatch.id.ilike(pattern),
            MarketEnvironmentAnalyticsBatch.indicator_code.ilike(pattern),
            MarketEnvironmentAnalyticsBatch.scope_code.ilike(pattern),
            MarketEnvironmentAnalyticsBatch.methodology_version.ilike(pattern),
            MarketEnvironmentAnalyticsBatch.status.ilike(pattern),
        ))
    if exclude_series_ids:
        visible_batch_ids = select(MarketEnvironmentAnalyticsResult.batch_id).where(
            MarketEnvironmentAnalyticsResult.series_id.notin_([str(value) for value in exclude_series_ids])
        ).distinct()
        query = query.where(MarketEnvironmentAnalyticsBatch.id.in_(visible_batch_ids))

    total = int(db.execute(select(func.count()).select_from(query.order_by(None).subquery())).scalar_one())
    safe_limit, safe_offset = min(max(limit, 1), 50), max(offset, 0)
    batches = db.execute(
        query.order_by(desc(MarketEnvironmentAnalyticsBatch.created_at), desc(MarketEnvironmentAnalyticsBatch.id))
        .offset(safe_offset).limit(safe_limit)
    ).scalars().all()

    items = []
    for batch in batches:
        visible = _analytics_batch_visible_summary(db, batch.id, exclude_series_ids)
        items.append({
            "id": batch.id,
            "scope_code": batch.scope_code,
            "indicator_code": batch.indicator_code,
            "methodology_version": batch.methodology_version,
            "execution_engine_version": batch.execution_engine_version,
            "start_date": batch.start_date,
            "end_date": batch.end_date,
            "target_period": batch.target_period,
            "comparison_basis": batch.comparison_basis,
            "status": batch.status,
            "selected_series_count": visible["selected_series_count"],
            "periods_evaluated": visible["periods_evaluated"],
            "outputs_computed": visible["outputs_computed"],
            "outputs_persisted": visible["outputs_persisted"],
            "outputs_reused": visible["outputs_reused"],
            "outputs_skipped": visible["outputs_skipped"],
            "result_count": visible["result_count"],
            "input_observation_count": batch.input_observation_count,
            "started_at": batch.started_at,
            "completed_at": batch.completed_at,
            "created_at": batch.created_at,
            "request_hash": batch.request_hash,
        })
    return {
        "items": items,
        "total": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "has_next": safe_offset + len(items) < total,
        "has_previous": safe_offset > 0,
    }


@router.get("/analytics/batches/{batch_id}/results")
def analytics_batch_results(
    workspace_id: int,
    batch_id: str,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    exclude_series_ids: list[str] | None = Query(None),
    access=Depends(require_market_environment_page_access('analytics', operation_entitlements=('feature.market_environment.analytics.core', 'feature.market_environment.analytics.advanced'), requires_market_data=True, requires_advanced_mode=True)),
    db: Session = Depends(get_db),
):
    from sqlalchemy import func, select

    batch = db.execute(select(MarketEnvironmentAnalyticsBatch).where(
        MarketEnvironmentAnalyticsBatch.id == batch_id,
        MarketEnvironmentAnalyticsBatch.workspace_id == workspace_id,
    )).scalar_one_or_none()
    if batch is None:
        raise HTTPException(404, "Analytics computation batch was not found.")

    from app.services.market_environment.models import MarketEnvironmentDataset, MarketEnvironmentSource
    query = (
        select(MarketEnvironmentAnalyticsResult, MarketEnvironmentSeries, MarketEnvironmentDataset, MarketEnvironmentSource)
        .join(MarketEnvironmentSeries, MarketEnvironmentSeries.id == MarketEnvironmentAnalyticsResult.series_id)
        .outerjoin(MarketEnvironmentDataset, MarketEnvironmentDataset.id == MarketEnvironmentSeries.dataset_id)
        .outerjoin(MarketEnvironmentSource, MarketEnvironmentSource.id == MarketEnvironmentDataset.source_id)
        .where(MarketEnvironmentAnalyticsResult.batch_id == batch_id)
    )
    if exclude_series_ids:
        query = query.where(MarketEnvironmentAnalyticsResult.series_id.notin_([str(value) for value in exclude_series_ids]))
    total = int(db.execute(select(func.count()).select_from(query.order_by(None).subquery())).scalar_one())
    safe_limit, safe_offset = min(max(limit, 1), 100), max(offset, 0)
    pairs = db.execute(
        query.order_by(
            MarketEnvironmentAnalyticsResult.observation_period_start.asc().nullsfirst(),
            MarketEnvironmentAnalyticsResult.batch_sequence.asc(),
        ).offset(safe_offset).limit(safe_limit)
    ).all()

    items = []
    for row, series_row, dataset, source in pairs:
        items.append({
            "id": row.id,
            "batch_id": row.batch_id,
            "batch_sequence": row.batch_sequence,
            "indicator_id": row.indicator_id,
            "series_id": row.series_id,
            "series_code": series_row.series_code,
            "series_name": series_row.series_name,
            "provider_code": source.source_code if source else None,
            "provider_name": source.source_name if source else series_row.producer_authority,
            "dataset_code": dataset.dataset_code if dataset else None,
            "dataset_name": dataset.dataset_name if dataset else None,
            "dimension_code": series_row.dimension_code,
            "indicator_code": batch.indicator_code,
            "methodology_version": batch.methodology_version,
            "observation_period_start": row.observation_period_start,
            "comparison_period_start": row.comparison_period_start,
            "indicator_value": str(row.indicator_value) if row.indicator_value is not None else None,
            "unit": row.unit,
            "result_status": row.result_status,
            "reason_code": row.reason_code,
            "explanation": row.explanation,
            "direction": row.direction,
            "change_sign": row.change_sign,
            "input_observation_ids": row.input_observation_ids,
            "input_snapshot": row.input_snapshot,
            "methodology_metadata": row.methodology_metadata,
            "persisted_new": bool(row.persisted_new),
            "calculated_at": row.calculated_at,
        })
    return {
        "batch": {
            "id": batch.id,
            "scope_code": batch.scope_code,
            "indicator_code": batch.indicator_code,
            "methodology_version": batch.methodology_version,
            "execution_engine_version": batch.execution_engine_version,
            "status": batch.status,
            "start_date": batch.start_date,
            "end_date": batch.end_date,
            "target_period": batch.target_period,
            "comparison_basis": batch.comparison_basis,
            "request_hash": batch.request_hash,
            "created_at": batch.created_at,
            "completed_at": batch.completed_at,
            "summary": _analytics_batch_visible_summary(db, batch.id, exclude_series_ids),
        },
        "items": items,
        "total": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "has_next": safe_offset + len(items) < total,
        "has_previous": safe_offset > 0,
    }


@router.post("/analytics/recompute")
def recompute_indicators(
    workspace_id: int,
    payload: IndicatorRecomputeRequest,
    user=Depends(require_market_environment_operating_user),
    db: Session = Depends(get_db),

    market_environment_access=Depends(require_market_environment_page_access('analytics', minimum_level='operating', operation_entitlements=('feature.market_environment.analytics.core', 'feature.market_environment.analytics.advanced'), requires_market_data=True, requires_advanced_mode=True)),
):
    try:
        batch = AnalyticsTimelineService(db).recompute(
            workspace_id=workspace_id,
            requested_by_user_id=getattr(user, "id", None),
            series_ids=payload.series_ids,
            indicator_code=payload.indicator_code,
            calculation_scope=payload.calculation_scope,
            start_date=payload.start_date,
            end_date=payload.end_date,
            target_period=payload.target_period,
            comparison_basis=payload.comparison_basis,
            idempotency_key=payload.idempotency_key,
        )
        db.add(MarketEnvironmentAuditEvent(
            workspace_id=workspace_id,
            provenance_scope="WORKSPACE",
            actor_user_id=user.id,
            event_type="ANALYTICS_TIMELINE_RECOMPUTED",
            entity_type="ANALYTICS_BATCH",
            entity_id=batch.id,
            event_payload={
                "series_ids": payload.series_ids,
                "indicator_code": payload.indicator_code,
                "calculation_scope": payload.calculation_scope,
                "start_date": str(payload.start_date) if payload.start_date else None,
                "end_date": str(payload.end_date) if payload.end_date else None,
                "target_period": str(payload.target_period) if payload.target_period else None,
                "methodology_version": batch.methodology_version,
                "execution_engine_version": batch.execution_engine_version,
                "request_hash": batch.request_hash,
                "result_count": batch.periods_evaluated,
                "outputs_computed": batch.outputs_computed,
                "outputs_persisted": batch.outputs_persisted,
                "outputs_skipped": batch.outputs_skipped,
            },
        ))
        db.commit()
        db.refresh(batch)
        visible_summary = _analytics_batch_visible_summary(db, batch.id)
        return {
            "batch": {
                "id": batch.id,
                "scope_code": batch.scope_code,
                "indicator_code": batch.indicator_code,
                "methodology_version": batch.methodology_version,
                "execution_engine_version": batch.execution_engine_version,
                "status": batch.status,
                "start_date": batch.start_date,
                "end_date": batch.end_date,
                "target_period": batch.target_period,
                "comparison_basis": batch.comparison_basis,
                "request_hash": batch.request_hash,
                "created_at": batch.created_at,
                "completed_at": batch.completed_at,
                "summary": visible_summary,
            },
            "message": "Analytics computation batch completed.",
        }
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.post("/states/snapshot")
def create_state_snapshot(workspace_id:int, scope_code:str="GLOBAL", as_of_date:date|None=None, user=Depends(require_market_environment_platform_admin), db:Session=Depends(get_db)):
    try:
        set_rls_market_environment_state_write_context(db, True)
        result=EnvironmentSnapshotService(db).create_snapshot(scope_code=scope_code,as_of_date=as_of_date)
        db.add(MarketEnvironmentAuditEvent(workspace_id=None,provenance_scope="PLATFORM",actor_user_id=user.id,event_type="ENVIRONMENT_STATE_SNAPSHOT_CREATED",entity_type="STATE_SNAPSHOT",entity_id=str(result.get("snapshot_id")),event_payload={"scope_code":scope_code,"as_of_date":str(result.get("as_of_date") or as_of_date),"methodology_version":result.get("methodology_version")}))
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422,str(exc)) from exc
    except Exception as exc: db.rollback(); raise HTTPException(400,str(exc)) from exc

@router.post("/acquisition/runs",status_code=201)
def create_acquisition_run(workspace_id:int, payload:AcquisitionRunCreate, user=Depends(require_market_environment_operating_user), db:Session=Depends(get_db),
    market_environment_access=Depends(require_market_environment_page_access('acquisition', minimum_level='operating', operation_entitlements=(), requires_market_data=True, requires_advanced_mode=False)),
):
    try:
        run=AcquisitionExecutionService(db).create_run(workspace_id=workspace_id,user_id=user.id,dataset_code=payload.dataset_code,series_codes=payload.series_codes,start_date=payload.start_date,end_date=payload.end_date,idempotency_key=payload.idempotency_key)
        return _run(run)
    except ValueError as exc: db.rollback(); raise HTTPException(422,str(exc)) from exc

@router.get("/acquisition/runs")
def list_acquisition_runs(
    workspace_id: int,
    limit: int = Query(50, ge=1, le=250),
    offset: int = Query(0, ge=0),
    paged: bool = Query(False),
    exclude_source_ids: list[str] | None = Query(None),
    exclude_dataset_ids: list[str] | None = Query(None),
    access=Depends(require_market_environment_page_access('acquisition', operation_entitlements=(), requires_market_data=False, requires_advanced_mode=False)),
    db: Session = Depends(get_db),
):
    repository = MarketEnvironmentRepository(db)
    if paged:
        safe_limit = min(max(limit, 1), 50)
        safe_offset = max(offset, 0)
        rows, total = repository.list_runs_page(
            workspace_id,
            safe_limit,
            safe_offset,
            exclude_source_ids,
            exclude_dataset_ids,
        )
        return {
            "items": [_run(row) for row in rows],
            "total": total,
            "limit": safe_limit,
            "offset": safe_offset,
            "has_next": safe_offset + len(rows) < total,
            "has_previous": safe_offset > 0,
        }

    # Preserve the legacy array response for the overview and audit consumers.
    rows = repository.list_runs(workspace_id, min(max(limit, 1), 250))
    return [_run(row) for row in rows]

@router.post("/acquisition/runs/{run_id}/execute", status_code=202)
def execute_acquisition_run(workspace_id:int,run_id:str,user=Depends(require_market_environment_operating_user),db:Session=Depends(get_db),
    market_environment_access=Depends(require_market_environment_page_access('acquisition', minimum_level='operating', operation_entitlements=(), requires_market_data=True, requires_advanced_mode=False)),
):
    """Queue execution; provider writes are owned by the dedicated worker process."""
    run=db.execute(select(MarketEnvironmentAcquisitionRun).where(
        MarketEnvironmentAcquisitionRun.id==run_id,
        MarketEnvironmentAcquisitionRun.requested_workspace_id==workspace_id,
    ).with_for_update()).scalar_one_or_none()
    if run is None: raise HTTPException(404,"Acquisition run not found.")
    if run.status in {"SUCCEEDED", "CANCELLED"}: raise HTTPException(409,"This acquisition run is already terminal.")
    if run.status == "RUNNING" and run.lease_expires_at and run.lease_expires_at > datetime.now(timezone.utc):
        raise HTTPException(409,"Acquisition run is currently leased by a worker.")
    run.status="PENDING"; run.completed_at=None; run.error_code=None; run.error_message=None
    run.next_attempt_at=None; run.worker_id=None; run.lease_expires_at=None
    db.commit(); db.refresh(run)
    result=_run(run); result.update({"queued": True, "execution_mode": "DEDICATED_WORKER"})
    return result

@router.post("/claim-context/{claim_id}/materialize",status_code=201)
def materialize_claim_context(workspace_id:int,claim_id:int,version_number:int=Query(...,ge=1),user=Depends(require_market_environment_operating_user),db:Session=Depends(get_db),ucs=Depends(get_ucs_service),
    claim_operations_access=Depends(require_v2_domain_access("claim_operations", "read_only")),
    market_environment_access=Depends(require_market_environment_page_access('claim_context', minimum_level='operating', operation_entitlements=('feature.market_environment.claim_context.read',), requires_market_data=True, requires_advanced_mode=False)),
):
    result=ucs.load_claim_state(workspace_id=workspace_id,claim_id=claim_id,version_number=version_number,load_snapshot=False)
    if not result.found or result.claim is None:
        raise HTTPException(404,"Canonical claim/version not found.")
    try:
        row=ClaimContextSnapshotService(db).materialize(result.claim)
        db.add(MarketEnvironmentAuditEvent(
            workspace_id=workspace_id,
            provenance_scope="WORKSPACE",
            actor_user_id=user.id,
            event_type="CLAIM_MARKET_CONTEXT_SNAPSHOT_MATERIALIZED",
            entity_type="CLAIM_MARKET_CONTEXT_SNAPSHOT",
            entity_id=row.id,
            event_payload={
                "claim_id":claim_id,
                "version_number":version_number,
                "snapshot_version":row.snapshot_version,
                "context_status":row.context_status,
                "snapshot_hash":row.snapshot_hash,
                "scope_period_start":str(row.scope_period_start) if row.scope_period_start else None,
                "scope_period_end":str(row.scope_period_end) if row.scope_period_end else None,
                "dimension_count":len(row.dimension_codes or []),
                "observation_reference_count":len(row.observation_references or []),
                "environment_state_reference_count":len(row.environment_state_references or []),
            },
        ))
        db.commit()
        db.refresh(row)
        return _context(row)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422,str(exc)) from exc
    except Exception:
        db.rollback()
        logger.exception(
            "Market Environment claim-context snapshot materialization failed",
            extra={"workspace_id":workspace_id,"claim_id":claim_id,"version_number":version_number},
        )
        raise HTTPException(
            500,
            "Claim market context could not be materialized. The failure details were recorded in the backend log; verify snapshot history before retrying.",
        ) from None

@router.get("/claim-context/{claim_id}")
def get_claim_context(workspace_id:int,claim_id:int,version_number:int=Query(...,ge=1),claim_operations_access=Depends(require_v2_domain_access("claim_operations", "read_only")),access=Depends(require_market_environment_page_access('claim_context', operation_entitlements=('feature.market_environment.claim_context.read',), requires_market_data=True, requires_advanced_mode=False)),db:Session=Depends(get_db)):
    row=MarketEnvironmentRepository(db).get_context(workspace_id,claim_id,version_number)
    if row is None: raise HTTPException(404,"No Market Environment context snapshot exists for this claim version.")
    return _context(row)

@router.get("/releases")
def releases(
    workspace_id: int,
    source_code: str | None = None,
    search: str | None = None,
    published_from: date | None = None,
    published_to: date | None = None,
    metadata_status: str | None = None,
    limit: int = Query(250, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    paged: bool = Query(False),
    exclude_source_ids: list[str] | None = Query(None),
    access=Depends(require_market_environment_page_access('releases', operation_entitlements=(), requires_market_data=True, requires_advanced_mode=False)),
    db: Session = Depends(get_db),
):
    """Return release registry rows with explicit provenance and optional pagination.

    The legacy array response remains available unless paged=true is requested.
    Provider publication timestamps are never derived from ingestion timestamps.
    """
    from datetime import datetime, time, timedelta, timezone
    from sqlalchemy import String, and_, case, cast, desc, func, or_, select
    from app.services.market_environment.models import (
        MarketEnvironmentDataset,
        MarketEnvironmentObservation,
        MarketEnvironmentSeries,
        MarketEnvironmentSource,
    )

    if published_from and published_to and published_from > published_to:
        raise HTTPException(422, "published_from must be on or before published_to")

    series_code_subquery = (
        select(MarketEnvironmentSeries.series_code)
        .join(MarketEnvironmentObservation, MarketEnvironmentObservation.series_id == MarketEnvironmentSeries.id)
        .where(MarketEnvironmentObservation.release_id == MarketEnvironmentRelease.id)
        .order_by(MarketEnvironmentObservation.id.asc())
        .limit(1)
        .scalar_subquery()
    )
    series_name_subquery = (
        select(MarketEnvironmentSeries.series_name)
        .join(MarketEnvironmentObservation, MarketEnvironmentObservation.series_id == MarketEnvironmentSeries.id)
        .where(MarketEnvironmentObservation.release_id == MarketEnvironmentRelease.id)
        .order_by(MarketEnvironmentObservation.id.asc())
        .limit(1)
        .scalar_subquery()
    )

    conditions = []
    if source_code:
        conditions.append(MarketEnvironmentSource.source_code == source_code.strip().upper())
    if exclude_source_ids:
        conditions.append(MarketEnvironmentRelease.source_id.notin_(exclude_source_ids))
    if published_from:
        conditions.append(MarketEnvironmentRelease.published_at >= datetime.combine(published_from, time.min, tzinfo=timezone.utc))
    if published_to:
        conditions.append(MarketEnvironmentRelease.published_at < datetime.combine(published_to + timedelta(days=1), time.min, tzinfo=timezone.utc))

    status = (metadata_status or "").strip().lower()
    if status == "publication_missing":
        conditions.append(MarketEnvironmentRelease.published_at.is_(None))
    elif status == "reference_period_missing":
        conditions.append(or_(MarketEnvironmentRelease.reference_period_start.is_(None), MarketEnvironmentRelease.reference_period_end.is_(None)))
    elif status == "vintage_missing":
        conditions.append(MarketEnvironmentRelease.vintage_date.is_(None))
    elif status not in {"", "all"}:
        raise HTTPException(422, "Unsupported release metadata_status filter")

    if search and search.strip():
        term = f"%{search.strip()}%"
        conditions.append(or_(
            MarketEnvironmentRelease.release_name.ilike(term),
            MarketEnvironmentRelease.source_release_key.ilike(term),
            MarketEnvironmentSource.source_code.ilike(term),
            MarketEnvironmentSource.source_name.ilike(term),
            MarketEnvironmentDataset.dataset_code.ilike(term),
            MarketEnvironmentDataset.dataset_name.ilike(term),
            cast(series_code_subquery, String).ilike(term),
            cast(series_name_subquery, String).ilike(term),
        ))

    base = (
        select(MarketEnvironmentRelease, MarketEnvironmentSource, MarketEnvironmentDataset, series_code_subquery, series_name_subquery)
        .join(MarketEnvironmentSource, MarketEnvironmentSource.id == MarketEnvironmentRelease.source_id)
        .outerjoin(MarketEnvironmentDataset, MarketEnvironmentDataset.id == MarketEnvironmentRelease.dataset_id)
        .where(*conditions)
    )
    count_query = (
        select(func.count(MarketEnvironmentRelease.id))
        .select_from(MarketEnvironmentRelease)
        .join(MarketEnvironmentSource, MarketEnvironmentSource.id == MarketEnvironmentRelease.source_id)
        .outerjoin(MarketEnvironmentDataset, MarketEnvironmentDataset.id == MarketEnvironmentRelease.dataset_id)
        .where(*conditions)
    )
    total = int(db.execute(count_query).scalar_one() or 0)

    order = (
        desc(func.coalesce(MarketEnvironmentRelease.published_at, MarketEnvironmentRelease.created_at)),
        desc(MarketEnvironmentRelease.created_at),
        desc(MarketEnvironmentRelease.id),
    )
    effective_limit = min(limit, 200) if paged else limit
    rows = db.execute(base.order_by(*order).offset(offset if paged else 0).limit(effective_limit)).all()

    def serialize(row):
        release, source, dataset, linked_series_code, linked_series_name = row
        metadata = release.release_metadata if isinstance(release.release_metadata, dict) else {}
        return {
            "id": release.id,
            "source_id": release.source_id,
            "source_code": source.source_code,
            "source_name": source.source_name,
            "dataset_id": release.dataset_id,
            "dataset_code": dataset.dataset_code if dataset else None,
            "dataset_name": dataset.dataset_name if dataset else metadata.get("dataset_name"),
            "series_code": metadata.get("series_code") or linked_series_code,
            "series_name": metadata.get("series_name") or linked_series_name,
            "source_release_key": release.source_release_key,
            "release_name": release.release_name,
            "published_at": release.published_at,
            "reference_period_start": release.reference_period_start,
            "reference_period_end": release.reference_period_end,
            "vintage_date": release.vintage_date,
            "created_at": release.created_at,
            "release_metadata": metadata,
        }

    items = [serialize(row) for row in rows]
    if not paged:
        return items

    summary_query = select(
        func.count(MarketEnvironmentRelease.id),
        func.sum(case((MarketEnvironmentRelease.published_at.is_not(None), 1), else_=0)),
        func.sum(case((and_(MarketEnvironmentRelease.reference_period_start.is_not(None), MarketEnvironmentRelease.reference_period_end.is_not(None)), 1), else_=0)),
        func.sum(case((MarketEnvironmentRelease.vintage_date.is_not(None), 1), else_=0)),
        func.count(func.distinct(MarketEnvironmentRelease.source_id)),
    ).select_from(MarketEnvironmentRelease).join(
        MarketEnvironmentSource, MarketEnvironmentSource.id == MarketEnvironmentRelease.source_id
    ).outerjoin(
        MarketEnvironmentDataset, MarketEnvironmentDataset.id == MarketEnvironmentRelease.dataset_id
    ).where(*conditions)
    summary = db.execute(summary_query).one()
    normalized_limit = min(max(effective_limit, 1), 200)
    normalized_offset = max(offset, 0)
    return {
        "items": items,
        "total": total,
        "limit": normalized_limit,
        "offset": normalized_offset,
        "has_next": normalized_offset + len(items) < total,
        "has_previous": normalized_offset > 0,
        "summary": {
            "total": int(summary[0] or 0),
            "with_publication_timestamp": int(summary[1] or 0),
            "with_reference_period": int(summary[2] or 0),
            "with_vintage": int(summary[3] or 0),
            "providers_represented": int(summary[4] or 0),
        },
    }

@router.get("/audit-events")
def audit_events(workspace_id:int, entity_type:str|None=None, entity_id:str|None=None, limit:int=Query(250,ge=1,le=2000), access=Depends(require_market_environment_audit_access), db:Session=Depends(get_db)):
    from sqlalchemy import select, desc
    query=select(MarketEnvironmentAuditEvent).where(MarketEnvironmentAuditEvent.provenance_scope=="WORKSPACE", MarketEnvironmentAuditEvent.workspace_id==workspace_id)
    if entity_type: query=query.where(MarketEnvironmentAuditEvent.entity_type==entity_type.upper())
    if entity_id: query=query.where(MarketEnvironmentAuditEvent.entity_id==entity_id)
    rows=db.execute(query.order_by(desc(MarketEnvironmentAuditEvent.created_at)).limit(limit)).scalars().all()
    return [{"id":r.id,"event_type":r.event_type,"entity_type":r.entity_type,"entity_id":r.entity_id,
        "provenance_scope":r.provenance_scope,"event_payload":r.event_payload,
        "actor_user_id":r.actor_user_id,"created_at":r.created_at} for r in rows]

@router.get("/platform/audit-events")
def platform_audit_events(workspace_id:int, entity_type:str|None=None, entity_id:str|None=None,
                          limit:int=Query(250,ge=1,le=2000),
                          user=Depends(require_market_environment_platform_admin), db:Session=Depends(get_db)):
    query=select(MarketEnvironmentAuditEvent).where(MarketEnvironmentAuditEvent.provenance_scope=="PLATFORM", MarketEnvironmentAuditEvent.workspace_id.is_(None))
    if entity_type: query=query.where(MarketEnvironmentAuditEvent.entity_type==entity_type.upper())
    if entity_id: query=query.where(MarketEnvironmentAuditEvent.entity_id==entity_id)
    rows=db.execute(query.order_by(MarketEnvironmentAuditEvent.created_at.desc()).limit(limit)).scalars().all()
    return [{"id":r.id,"event_type":r.event_type,"entity_type":r.entity_type,"entity_id":r.entity_id,
        "provenance_scope":r.provenance_scope,"event_payload":r.event_payload,
        "actor_user_id":r.actor_user_id,"created_at":r.created_at} for r in rows]

@router.post("/acquisition/runs/{run_id}/retry")
def retry_acquisition_run(workspace_id:int,run_id:str,user=Depends(require_market_environment_operating_user),db:Session=Depends(get_db),
    market_environment_access=Depends(require_market_environment_page_access('acquisition', minimum_level='operating', operation_entitlements=(), requires_market_data=True, requires_advanced_mode=False)),
):
    run=db.execute(select(MarketEnvironmentAcquisitionRun).where(MarketEnvironmentAcquisitionRun.id==run_id,
        MarketEnvironmentAcquisitionRun.requested_workspace_id==workspace_id).with_for_update()).scalar_one_or_none()
    if run is None: raise HTTPException(404,"Acquisition run not found.")
    if run.status!="FAILED": raise HTTPException(409,"Only failed acquisition runs can be retried.")
    today=datetime.now(timezone.utc).date()
    if ((run.requested_start_date and run.requested_start_date>today) or
            (run.requested_end_date and run.requested_end_date>today)):
        raise HTTPException(422,f"This historical acquisition run contains a future date. Latest supported date is {today.isoformat()} UTC; create a new run with a valid historical range.")
    if run.attempt_count>=run.max_attempts: raise HTTPException(409,"Maximum acquisition attempts reached; create a new run after reviewing the failure.")

    # Persist the retry request before execution so the audit trail survives provider failures.
    run.status="PENDING"; run.completed_at=None; run.error_code=None; run.error_message=None; run.next_attempt_at=None
    run.worker_id=None; run.lease_expires_at=None
    db.add(MarketEnvironmentAuditEvent(workspace_id=workspace_id,provenance_scope="WORKSPACE",actor_user_id=user.id,event_type="ACQUISITION_RETRY_REQUESTED",entity_type="ACQUISITION_RUN",entity_id=run.id,event_payload={"attempt_count":run.attempt_count,"max_attempts":run.max_attempts}))
    db.commit()

    db.refresh(run)
    result = _run(run)
    result.update({"queued": True, "execution_mode": "DEDICATED_WORKER"})
    return result

@router.post("/scheduler/plan-due")
def plan_due_runs(workspace_id:int,user=Depends(require_market_environment_platform_admin),db:Session=Depends(get_db)):
    try:
        from app.core.rls_context import set_rls_context
        set_rls_context(db, workspace_id=workspace_id, user_id=int(user.id))
        rows=MarketEnvironmentScheduler(db).plan_due_runs(workspace_id=workspace_id, requested_by_user_id=int(user.id))
        return {"created_runs":[_run(x) for x in rows],"count":len(rows)}
    except Exception as exc:
        db.rollback(); raise HTTPException(400,f"Scheduler planning failed: {exc}") from exc

@router.post("/scheduler/execute-next", status_code=202)
def execute_next_scheduled_run(workspace_id:int,user=Depends(require_market_environment_platform_admin),db:Session=Depends(get_db)):
    """Expose the next workspace queue item; the dedicated worker owns execution."""
    from app.core.rls_context import set_rls_context
    set_rls_context(db, workspace_id=workspace_id)
    row=db.execute(select(MarketEnvironmentAcquisitionRun).where(
        MarketEnvironmentAcquisitionRun.requested_workspace_id==workspace_id,
        MarketEnvironmentAcquisitionRun.status=="PENDING",
    ).order_by(MarketEnvironmentAcquisitionRun.created_at.asc()).limit(1)).scalar_one_or_none()
    return {"run":_run(row) if row else None, "execution_mode":"DEDICATED_WORKER", "worker_owns_provider_writes":True}

def _source(x): return {"id":x.id,"source_code":x.source_code,"source_name":x.source_name,"authority_class":x.authority_class,"producer_authority":x.producer_authority,"base_url":x.base_url,"documentation_url":x.documentation_url,"authentication_type":x.authentication_type,"licensing_class":x.licensing_class,"terms_url":x.terms_url,"enabled":x.enabled,"source_metadata":x.source_metadata}
def _dataset(x): return {"id":x.id,"source_id":x.source_id,"dataset_code":x.dataset_code,"dataset_name":x.dataset_name,"description":x.description,"default_frequency":x.default_frequency,"enabled":x.enabled,"schedule_interval_minutes":x.schedule_interval_minutes}
def _series(x): return {"id":x.id,"dataset_id":x.dataset_id,"series_code":x.series_code,"source_series_key":x.source_series_key,"series_name":x.series_name,"dimension_code":x.dimension_code,"producer_authority":x.producer_authority,"native_unit":x.native_unit,"currency_code":x.currency_code,"frequency":x.frequency,"directional_role":x.directional_role,"series_metadata":x.series_metadata}
def _run(x):
    return {
        "id": x.id,
        "source_id": x.source_id,
        "dataset_id": x.dataset_id,
        "status": x.status,
        "requested_start_date": x.requested_start_date,
        "requested_end_date": x.requested_end_date,
        "requested_series_codes": x.requested_series_codes,
        "attempt_count": x.attempt_count,
        "records_received": x.records_received,
        "records_inserted": x.records_inserted,
        "records_revised": x.records_revised,
        "records_unchanged": x.records_unchanged,
        "started_at": x.started_at,
        "completed_at": x.completed_at,
        "error_code": x.error_code,
        "error_message": x.error_message,
        "max_attempts": x.max_attempts,
        "provider_diagnostics": (x.run_metadata or {}).get("provider_diagnostics", []),
        "created_at": x.created_at,
    }
def _observation(x): return {"id":x.id,"series_id":x.series_id,"observation_period_start":x.observation_period_start,"observation_period_end":x.observation_period_end,"observed_at":x.observed_at,"released_at":x.released_at,"vintage_date":x.vintage_date,"temporal_availability_basis":x.temporal_availability_basis,"revision_number":x.revision_number,"raw_value":str(x.raw_value) if x.raw_value is not None else None,"normalized_value":str(x.normalized_value) if x.normalized_value is not None else None,"unit":x.unit,"source_value_text":x.source_value_text,"is_current":x.is_current,"ingested_at":x.ingested_at}
def _state(x):
    return {
        "id": x.id,
        "snapshot_id": x.snapshot_id,
        "scope_code": x.scope_code,
        "as_of_date": x.as_of_date,
        "dimension_code": x.dimension_code,
        "state_label": x.state_label,
        "directional_state": x.directional_state,
        "confidence_band": x.confidence_band,
        "series_observed": x.series_observed,
        "series_expected": x.series_expected,
        "freshness_status": x.freshness_status,
        "coherence_status": x.coherence_status,
        "methodology_version": x.methodology_version,
        "lineage": x.lineage,
        "generated_at": x.generated_at,
    }
def _context(x): return {"id":x.id,"workspace_id":x.workspace_id,"claim_id":x.claim_id,"version_number":x.version_number,"snapshot_version":x.snapshot_version,"scope_period_start":x.scope_period_start,"scope_period_end":x.scope_period_end,"market_scope_code":x.market_scope_code,"context_status":x.context_status,"relevance_basis":x.relevance_basis,"dimension_codes":x.dimension_codes,"context_payload":x.context_payload,"snapshot_hash":x.snapshot_hash,"created_at":x.created_at}
