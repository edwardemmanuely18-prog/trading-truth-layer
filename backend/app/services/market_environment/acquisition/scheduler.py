from datetime import datetime, timezone, timedelta
from uuid import uuid4
import hashlib
from sqlalchemy import select
from app.services.market_environment.models import MarketEnvironmentDataset, MarketEnvironmentAcquisitionRun, MarketEnvironmentSource, MarketEnvironmentSeries
from app.services.market_environment.acquisition.execution import fingerprint_request

class MarketEnvironmentScheduler:
    """Durable due-run planner. Invoke from a process scheduler/worker; no in-process timer is assumed."""
    def __init__(self, db): self.db=db
    def plan_due_runs(self, *, limit: int = 25):
        now=datetime.now(timezone.utc)
        datasets=self.db.execute(select(MarketEnvironmentDataset).where(
            MarketEnvironmentDataset.enabled.is_(True),
            MarketEnvironmentDataset.schedule_interval_minutes.is_not(None),
            MarketEnvironmentDataset.next_scheduled_at.is_not(None),
            MarketEnvironmentDataset.next_scheduled_at<=now,
        ).order_by(MarketEnvironmentDataset.next_scheduled_at).limit(limit).with_for_update(skip_locked=True)).scalars().all()
        runs=[]
        for ds in datasets:
            source=self.db.get(MarketEnvironmentSource,ds.source_id)
            series=self.db.execute(select(MarketEnvironmentSeries).where(MarketEnvironmentSeries.dataset_id==ds.id,MarketEnvironmentSeries.enabled.is_(True))).scalars().all()
            codes=[s.series_code for s in series]
            slot=ds.next_scheduled_at.isoformat()
            pending=self.db.execute(select(MarketEnvironmentAcquisitionRun.id).where(
                MarketEnvironmentAcquisitionRun.dataset_id==ds.id,
                MarketEnvironmentAcquisitionRun.status.in_(["PENDING","RUNNING"]),
            ).limit(1)).first()
            if pending is None and source and source.enabled and codes:
                fp=fingerprint_request(ds.dataset_code,codes,None,None)
                run=MarketEnvironmentAcquisitionRun(id=str(uuid4()),source_id=source.id,dataset_id=ds.id,
                    status="PENDING",requested_series_codes=codes,
                    request_fingerprint=hashlib.sha256(f"{fp}|{slot}".encode()).hexdigest(),
                    run_metadata={"trigger":"SCHEDULED","scheduled_slot":slot})
                self.db.add(run); runs.append(run)
            ds.next_scheduled_at=max(now,ds.next_scheduled_at)+timedelta(minutes=ds.schedule_interval_minutes)
        self.db.commit()
        return runs
