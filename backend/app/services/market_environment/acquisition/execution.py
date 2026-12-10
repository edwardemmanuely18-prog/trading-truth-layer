from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select, func, text
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.services.market_environment.acquisition.notifications import (
    append_terminal_source_notification,
    capture_requester_notification_snapshot,
)
from app.services.market_environment.models import (MarketEnvironmentSource, MarketEnvironmentConnector, MarketEnvironmentDataset, MarketEnvironmentSeries, MarketEnvironmentObservation, MarketEnvironmentRelease, MarketEnvironmentAcquisitionRun, MarketEnvironmentAuditEvent)
from app.services.market_environment.connectors.registry import build_connector
from app.services.market_environment.connectors.base import ConnectorError
from app.services.market_environment.governance.licensing import evaluate_licensing
from app.services.market_environment.connectors.base import ConnectorConfigurationError, ConnectorEntitlementError, MarketDataConnector
from app.services.market_environment.normalization.series_identity import observation_key, value_hash
from app.services.market_environment.normalization.timestamps import as_utc
from app.services.market_environment.normalization.release_metadata import (
    build_release_name, release_source_attributes, resolve_period_end,
)

TERMINAL={"SUCCEEDED","FAILED","CANCELLED"}

def fingerprint_request(dataset_code: str, series_codes: list[str], start_date, end_date) -> str:
    raw=json.dumps({"dataset":dataset_code.upper(),"series":sorted(series_codes),"start":str(start_date),"end":str(end_date)},sort_keys=True,separators=(",",":"))
    return hashlib.sha256(raw.encode()).hexdigest()

class AcquisitionExecutionService:
    LEASE_MINUTES=15
    def __init__(self, db: Session): self.db=db

    def create_run(self, *, workspace_id: int, user_id: int, dataset_code: str, series_codes: list[str], start_date=None, end_date=None, idempotency_key=None):
        dataset_code=dataset_code.strip().upper()
        series_codes=[str(code).strip().upper() for code in series_codes]
        if not series_codes or len(series_codes) > 50:
            raise ValueError("An acquisition request must contain between 1 and 50 series codes.")
        if any(not code for code in series_codes) or len(series_codes) != len(set(series_codes)):
            raise ValueError("Series codes must be non-empty and unique after normalization.")
        dataset=self.db.execute(select(MarketEnvironmentDataset).where(MarketEnvironmentDataset.dataset_code==dataset_code,MarketEnvironmentDataset.enabled.is_(True))).scalar_one_or_none()
        if dataset is None: raise ValueError(f"Enabled dataset {dataset_code!r} was not found.")
        source=self.db.get(MarketEnvironmentSource,dataset.source_id)
        if source is None or not source.enabled: raise ValueError("Dataset source is not enabled.")
        series=self.db.execute(select(MarketEnvironmentSeries).where(MarketEnvironmentSeries.dataset_id==dataset.id,MarketEnvironmentSeries.series_code.in_(series_codes),MarketEnvironmentSeries.enabled.is_(True))).scalars().all()
        found={row.series_code for row in series}
        missing=sorted(set(series_codes)-found)
        if missing: raise ValueError(f"Unknown or disabled series codes for dataset: {', '.join(missing)}")
        fingerprint=fingerprint_request(dataset_code,series_codes,start_date,end_date)
        existing=None
        if idempotency_key:
            existing=self.db.execute(select(MarketEnvironmentAcquisitionRun).where(MarketEnvironmentAcquisitionRun.requested_workspace_id==workspace_id,MarketEnvironmentAcquisitionRun.dataset_id==dataset.id,MarketEnvironmentAcquisitionRun.idempotency_key==idempotency_key)).scalar_one_or_none()
        if existing:
            if existing.request_fingerprint != fingerprint: raise ValueError("idempotency_key has already been used for a different acquisition request.")
            return existing
        run=MarketEnvironmentAcquisitionRun(id=str(uuid4()),requested_workspace_id=workspace_id,requested_by_user_id=user_id,source_id=source.id,dataset_id=dataset.id,
            status="PENDING",requested_start_date=start_date,requested_end_date=end_date,requested_series_codes=series_codes,request_fingerprint=fingerprint,idempotency_key=idempotency_key)
        self.db.add(run)
        self.db.add(MarketEnvironmentAuditEvent(workspace_id=workspace_id,provenance_scope="WORKSPACE",actor_user_id=user_id,event_type="ACQUISITION_REQUESTED",entity_type="ACQUISITION_RUN",entity_id=run.id,event_payload={"dataset_code":dataset_code,"series_codes":series_codes,"start_date":str(start_date),"end_date":str(end_date)}))
        try:
            self.db.commit(); self.db.refresh(run)
            return run
        except IntegrityError:
            self.db.rollback()
            if idempotency_key:
                existing=self.db.execute(select(MarketEnvironmentAcquisitionRun).where(
                    MarketEnvironmentAcquisitionRun.requested_workspace_id==workspace_id,
                    MarketEnvironmentAcquisitionRun.dataset_id==dataset.id,
                    MarketEnvironmentAcquisitionRun.idempotency_key==idempotency_key)).scalar_one_or_none()
                if existing is not None:
                    if existing.request_fingerprint != fingerprint:
                        raise ValueError("idempotency_key has already been used for a different acquisition request.")
                    return existing
            raise

    def execute_run(self, run_id: str, *, worker_id: str | None = None):
        run=self.db.execute(select(MarketEnvironmentAcquisitionRun).where(MarketEnvironmentAcquisitionRun.id==run_id).with_for_update()).scalar_one_or_none()
        if run is None: raise LookupError("Acquisition run not found.")
        if run.status in TERMINAL: return run
        today=datetime.now(timezone.utc).date()
        if ((run.requested_start_date and run.requested_start_date>today) or
                (run.requested_end_date and run.requested_end_date>today)):
            raise RuntimeError(f"Historical acquisition cannot execute a future date window; latest supported date is {today.isoformat()} UTC. Create a new run with a valid historical range.")
        if run.attempt_count >= run.max_attempts and run.status != "RUNNING":
            raise RuntimeError("Maximum acquisition attempts reached; create a new run after reviewing the failure.")
        now=datetime.now(timezone.utc)
        if run.status=="RUNNING" and run.lease_expires_at and run.lease_expires_at>now:
            raise RuntimeError("Acquisition run is currently leased by another worker.")
        run.status="RUNNING"; run.worker_id=worker_id or f"pid-{os.getpid()}"; run.lease_expires_at=now+timedelta(minutes=self.LEASE_MINUTES)
        run.attempt_count += 1; run.started_at=run.started_at or now; run.error_code=None; run.error_message=None
        run.run_metadata = {key: value for key, value in dict(run.run_metadata or {}).items() if key != "provider_diagnostics"}
        self.db.commit()
        source=self.db.get(MarketEnvironmentSource,run.source_id)
        series_rows=self.db.execute(select(MarketEnvironmentSeries).where(MarketEnvironmentSeries.dataset_id==run.dataset_id,MarketEnvironmentSeries.series_code.in_(run.requested_series_codes))).scalars().all()
        try:
            connector_config=self.db.execute(select(MarketEnvironmentConnector).where(MarketEnvironmentConnector.source_id==source.id,MarketEnvironmentConnector.connector_code==source.source_code)).scalar_one_or_none()
            if connector_config is None or not connector_config.enabled:
                raise ConnectorConfigurationError(f"No enabled connector configuration exists for {source.source_code}.")
            entitlement=evaluate_licensing(source.licensing_class,connector_config.licensing_status)
            if not entitlement.permitted:
                raise ConnectorEntitlementError(entitlement.reason)
            connector=build_connector(source.source_code)
            for candidate in series_rows:
                # Lock the canonical series row so concurrent acquisition runs cannot create two current revisions.
                # Serialize writers without granting UPDATE on the shared series catalogue.
                self.db.execute(
                    text("SELECT pg_advisory_xact_lock(42, hashtext(:lock_key))"),
                    {"lock_key": f"market_environment_series:{candidate.id}"},
                )
                series=self.db.execute(select(MarketEnvironmentSeries).where(MarketEnvironmentSeries.id==candidate.id)).scalar_one()
                rows=connector.fetch_series(series,start_date=run.requested_start_date,end_date=run.requested_end_date)
                provider_diagnostic = getattr(connector, "last_fetch_diagnostic", None)
                if isinstance(provider_diagnostic, dict) and provider_diagnostic.get("message"):
                    run_metadata = dict(run.run_metadata or {})
                    provider_diagnostics = list(run_metadata.get("provider_diagnostics") or [])
                    provider_diagnostics.append({
                        "series_code": series.series_code,
                        "code": str(provider_diagnostic.get("code") or "PROVIDER_AVAILABILITY_NOTE"),
                        "message": str(provider_diagnostic["message"]),
                    })
                    run.run_metadata = {**run_metadata, "provider_diagnostics": provider_diagnostics}
                for item in rows:
                    outcome=self._persist_observation(run,series,item)
                    run.records_received += 1
                    if outcome=="INSERTED": run.records_inserted += 1
                    elif outcome=="REVISED": run.records_revised += 1
                    else: run.records_unchanged += 1
                run.lease_expires_at=datetime.now(timezone.utc)+timedelta(minutes=self.LEASE_MINUTES)
                self.db.commit()
            run.status="SUCCEEDED"; run.completed_at=datetime.now(timezone.utc); run.lease_expires_at=None; run.worker_id=None
            connector_config.last_success_at=run.completed_at; connector_config.last_error_code=None
            run.run_metadata={**(run.run_metadata or {}),"source_code":source.source_code,"connector_class":connector.__class__.__name__}
            requester_snapshot = capture_requester_notification_snapshot(self.db, run.id)
            success_audit = MarketEnvironmentAuditEvent(
                workspace_id=run.requested_workspace_id,
                provenance_scope=("WORKSPACE" if run.requested_workspace_id is not None else "PLATFORM"),
                actor_user_id=run.requested_by_user_id,
                event_type="ACQUISITION_SUCCEEDED",
                entity_type="ACQUISITION_RUN",
                entity_id=run.id,
                event_payload={
                    "received": run.records_received,
                    "inserted": run.records_inserted,
                    "revised": run.records_revised,
                    "unchanged": run.records_unchanged,
                    "attempt_count": int(run.attempt_count),
                    "notification_recipient_snapshot": requester_snapshot,
                },
            )
            self.db.add(success_audit)
            # Flush the terminal source transition and durable audit row before opening
            # the Notification savepoint. An append failure must not reclassify a
            # successful provider acquisition as FAILED.
            self.db.flush()
            append_terminal_source_notification(self.db, int(success_audit.id))
            self.db.commit(); self.db.refresh(run); return run
        except Exception as exc:
            self.db.rollback()
            run=self.db.get(MarketEnvironmentAcquisitionRun,run_id)
            run.status="FAILED"; run.completed_at=datetime.now(timezone.utc); run.lease_expires_at=None; run.worker_id=None
            run.error_code=getattr(exc,"code","ACQUISITION_FAILED")[:64]; run.error_message=MarketDataConnector.safe_error_message(exc)
            try:
                failed_connector=self.db.execute(select(MarketEnvironmentConnector).where(MarketEnvironmentConnector.source_id==run.source_id,MarketEnvironmentConnector.connector_code==source.source_code)).scalar_one_or_none()
                if failed_connector is not None:
                    failed_connector.last_failure_at=run.completed_at; failed_connector.last_error_code=run.error_code
            except Exception:
                self.db.rollback(); run=self.db.get(MarketEnvironmentAcquisitionRun,run_id); run.status="FAILED"; run.completed_at=datetime.now(timezone.utc); run.error_code=getattr(exc,"code","ACQUISITION_FAILED")[:64]; run.error_message=MarketDataConnector.safe_error_message(exc)
            requester_snapshot = capture_requester_notification_snapshot(self.db, run.id)
            failure_audit = MarketEnvironmentAuditEvent(
                workspace_id=run.requested_workspace_id,
                provenance_scope=("WORKSPACE" if run.requested_workspace_id is not None else "PLATFORM"),
                actor_user_id=run.requested_by_user_id,
                event_type="ACQUISITION_FAILED",
                entity_type="ACQUISITION_RUN",
                entity_id=run.id,
                event_payload={
                    "error_code": run.error_code,
                    "error_message": run.error_message,
                    "attempt_count": int(run.attempt_count),
                    "notification_recipient_snapshot": requester_snapshot,
                },
            )
            self.db.add(failure_audit)
            self.db.flush()
            append_terminal_source_notification(self.db, int(failure_audit.id))
            self.db.commit(); self.db.refresh(run)
            raise

    def _persist_observation(self, run, series, item):
        release_id = None
        if item.source_release_key:
            source = self.db.get(MarketEnvironmentSource, run.source_id)
            frequency = getattr(series, "frequency", None)
            reference_end = resolve_period_end(item.period_start, item.period_end, frequency)
            release = self.db.execute(
                select(MarketEnvironmentRelease).where(
                    MarketEnvironmentRelease.source_id == run.source_id,
                    MarketEnvironmentRelease.source_release_key == item.source_release_key,
                )
            ).scalar_one_or_none()

            # A source-release key can cover one observation period (BIS/BLS/etc.)
            # or a vintage containing a range of observations (FRED). Enrich the
            # record from linked source observations, but never infer publication
            # time from observation date or ingestion time.
            if release is None:
                release = MarketEnvironmentRelease(
                    id=str(uuid4()),
                    source_id=run.source_id,
                    dataset_id=run.dataset_id,
                    source_release_key=item.source_release_key,
                )
                self.db.add(release)

            if release.reference_period_start is None or item.period_start < release.reference_period_start:
                release.reference_period_start = item.period_start
            if release.reference_period_end is None or reference_end > release.reference_period_end:
                release.reference_period_end = reference_end
            if release.published_at is None and item.released_at is not None:
                release.published_at = as_utc(item.released_at)
            if release.vintage_date is None and item.vintage_date is not None:
                release.vintage_date = item.vintage_date

            derived_name, name_basis = build_release_name(
                series_name=series.series_name,
                source_release_key=item.source_release_key,
                vintage_date=release.vintage_date or item.vintage_date,
                period_start=release.reference_period_start,
                period_end=release.reference_period_end,
                frequency=frequency,
            )
            release_metadata = dict(release.release_metadata or {})
            existing_name_basis = release_metadata.get("release_name_basis")
            if not release.release_name or str(existing_name_basis or "").startswith("DERIVED_"):
                release.release_name = derived_name
                release_metadata["release_name_basis"] = name_basis

            release_metadata.update({
                "series_code": series.series_code,
                "series_name": series.series_name,
                "source_series_key": series.source_series_key,
                "reference_period_basis": (
                    "OBSERVATION_COVERAGE_FOR_SOURCE_VINTAGE"
                    if item.source_release_key.casefold().startswith("fred:") and (release.vintage_date or item.vintage_date)
                    else "OBSERVATION_COVERAGE_FOR_SOURCE_QUERY"
                    if item.source_release_key.casefold().startswith("fred:")
                    else "SOURCE_OBSERVATION_PERIOD"
                ),
                "reference_period_frequency": frequency,
                "publication_timestamp_basis": (
                    "PROVIDER_SUPPLIED_CONNECTOR_TIMESTAMP"
                    if release.published_at is not None
                    else "NOT_SUPPLIED_BY_CONNECTOR"
                ),
                "provider_code": getattr(source, "source_code", None),
            })
            attributes = release_source_attributes(item.raw_payload)
            if attributes:
                previous_attributes = release_metadata.get("source_attributes")
                merged_attributes = dict(previous_attributes) if isinstance(previous_attributes, dict) else {}
                merged_attributes.update(attributes)
                release_metadata["source_attributes"] = merged_attributes
            release.release_metadata = release_metadata
            self.db.flush()
            release_id = release.id
        p=item.period_start.isoformat(); vintage=item.vintage_date.isoformat() if item.vintage_date else None
        ckey=observation_key(series.id,p,vintage); vhash=value_hash(item.source_value_text,item.value)
        existing=self.db.execute(select(MarketEnvironmentObservation).where(MarketEnvironmentObservation.canonical_observation_key==ckey,MarketEnvironmentObservation.source_value_hash==vhash)).scalar_one_or_none()
        if existing:
            return "UNCHANGED"
        current=self.db.execute(select(MarketEnvironmentObservation).where(MarketEnvironmentObservation.canonical_observation_key==ckey,MarketEnvironmentObservation.is_current.is_(True)).with_for_update()).scalar_one_or_none()
        revision=(current.revision_number+1) if current else 1
        if current: current.is_current=False
        obs=MarketEnvironmentObservation(series_id=series.id,release_id=release_id,acquisition_run_id=run.id,observation_period_start=item.period_start,observation_period_end=item.period_end,
            observed_at=as_utc(item.observed_at) if hasattr(item.observed_at,"tzinfo") else None,released_at=as_utc(item.released_at) if hasattr(item.released_at,"tzinfo") else None,
            vintage_date=item.vintage_date,temporal_availability_basis=item.temporal_availability_basis,revision_number=revision,raw_value=item.value,normalized_value=item.value,unit=item.unit or series.native_unit,
            source_value_text=item.source_value_text,source_value_hash=vhash,canonical_observation_key=ckey,is_current=True,raw_payload=item.raw_payload or {})
        self.db.add(obs)
        return "REVISED" if current else "INSERTED"
