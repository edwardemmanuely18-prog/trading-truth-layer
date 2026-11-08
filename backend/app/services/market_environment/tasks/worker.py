from app.core.db import SessionLocal
from app.services.market_environment.acquisition.execution import AcquisitionExecutionService
from app.services.market_environment.models import MarketEnvironmentAcquisitionRun
from sqlalchemy import select
from datetime import datetime, timezone

def execute_run(run_id: str, worker_id: str | None = None):
    db=SessionLocal()
    try: return AcquisitionExecutionService(db).execute_run(run_id,worker_id=worker_id)
    finally: db.close()

def execute_next(worker_id: str | None = None):
    db=SessionLocal()
    try:
        now=datetime.now(timezone.utc)
        run=db.execute(select(MarketEnvironmentAcquisitionRun).where(MarketEnvironmentAcquisitionRun.status=="PENDING").order_by(MarketEnvironmentAcquisitionRun.created_at).with_for_update(skip_locked=True).limit(1)).scalar_one_or_none()
        if run is None: return None
        run_id=run.id; db.commit()
        return AcquisitionExecutionService(db).execute_run(run_id,worker_id=worker_id)
    finally: db.close()
