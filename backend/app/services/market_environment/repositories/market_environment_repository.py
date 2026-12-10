from sqlalchemy import select, desc, func
from app.services.market_environment.models import MarketEnvironmentSource, MarketEnvironmentDataset, MarketEnvironmentSeries, MarketEnvironmentObservation, MarketEnvironmentDimension, MarketEnvironmentAcquisitionRun, MarketEnvironmentState, MarketEnvironmentClaimContextSnapshot

class MarketEnvironmentRepository:
    def __init__(self,db): self.db=db
    def list_sources(self): return self.db.execute(select(MarketEnvironmentSource).order_by(MarketEnvironmentSource.source_name)).scalars().all()
    def list_dimensions(self): return self.db.execute(select(MarketEnvironmentDimension).where(MarketEnvironmentDimension.enabled.is_(True)).order_by(MarketEnvironmentDimension.display_order)).scalars().all()
    def list_datasets(self, source_code=None):
        q=select(MarketEnvironmentDataset).order_by(MarketEnvironmentDataset.dataset_name)
        if source_code:
            src=self.db.execute(select(MarketEnvironmentSource).where(MarketEnvironmentSource.source_code==source_code.upper())).scalar_one_or_none()
            if src is None: return []
            q=q.where(MarketEnvironmentDataset.source_id==src.id)
        return self.db.execute(q).scalars().all()
    def list_series(self, dimension_code=None):
        q=select(MarketEnvironmentSeries).where(MarketEnvironmentSeries.enabled.is_(True)).order_by(MarketEnvironmentSeries.series_name)
        if dimension_code: q=q.where(MarketEnvironmentSeries.dimension_code==dimension_code.upper())
        return self.db.execute(q).scalars().all()
    def list_runs(self, workspace_id: int, limit=50):
        return self.db.execute(
            select(MarketEnvironmentAcquisitionRun)
            .where(MarketEnvironmentAcquisitionRun.requested_workspace_id == workspace_id)
            .order_by(desc(MarketEnvironmentAcquisitionRun.created_at), desc(MarketEnvironmentAcquisitionRun.id))
            .limit(min(max(int(limit), 1), 250))
        ).scalars().all()

    def list_runs_page(
        self,
        workspace_id: int,
        limit: int = 50,
        offset: int = 0,
        exclude_source_ids=None,
        exclude_dataset_ids=None,
    ):
        query = select(MarketEnvironmentAcquisitionRun).where(
            MarketEnvironmentAcquisitionRun.requested_workspace_id == workspace_id
        )
        if exclude_source_ids:
            source_ids = [str(value) for value in exclude_source_ids if value]
            if source_ids:
                query = query.where(MarketEnvironmentAcquisitionRun.source_id.notin_(source_ids))
        if exclude_dataset_ids:
            dataset_ids = [str(value) for value in exclude_dataset_ids if value]
            if dataset_ids:
                query = query.where(MarketEnvironmentAcquisitionRun.dataset_id.notin_(dataset_ids))

        total = self.db.execute(
            select(func.count()).select_from(query.order_by(None).subquery())
        ).scalar_one()
        safe_limit = min(max(int(limit), 1), 50)
        safe_offset = max(int(offset), 0)
        rows = self.db.execute(
            query.order_by(
                desc(MarketEnvironmentAcquisitionRun.created_at),
                desc(MarketEnvironmentAcquisitionRun.id),
            ).offset(safe_offset).limit(safe_limit)
        ).scalars().all()
        return rows, int(total)
    def _observation_query(self, series_id=None, dimension_code=None, start_date=None, end_date=None, exclude_series_ids=None):
        q=select(MarketEnvironmentObservation).where(MarketEnvironmentObservation.is_current.is_(True))
        if series_id: q=q.where(MarketEnvironmentObservation.series_id==series_id)
        if dimension_code:
            ids=select(MarketEnvironmentSeries.id).where(MarketEnvironmentSeries.dimension_code==dimension_code.upper())
            q=q.where(MarketEnvironmentObservation.series_id.in_(ids))
        if start_date: q=q.where(MarketEnvironmentObservation.observation_period_start>=start_date)
        if end_date: q=q.where(MarketEnvironmentObservation.observation_period_start<=end_date)
        if exclude_series_ids:
            excluded=[str(value) for value in exclude_series_ids if value]
            if excluded: q=q.where(MarketEnvironmentObservation.series_id.notin_(excluded))
        return q

    def list_observations(self, series_id=None, dimension_code=None, start_date=None, end_date=None, limit=500):
        q=self._observation_query(series_id,dimension_code,start_date,end_date)
        return self.db.execute(
            q.order_by(desc(MarketEnvironmentObservation.observation_period_start),
                       desc(MarketEnvironmentObservation.ingested_at),
                       desc(MarketEnvironmentObservation.id))
             .limit(min(max(limit,1),5000))
        ).scalars().all()

    def list_observations_page(self, series_id=None, dimension_code=None, start_date=None, end_date=None,
                               limit=25, offset=0, exclude_series_ids=None):
        q=self._observation_query(series_id,dimension_code,start_date,end_date,exclude_series_ids)
        total=self.db.execute(select(func.count()).select_from(q.order_by(None).subquery())).scalar_one()
        safe_limit=min(max(int(limit),1),500)
        safe_offset=max(int(offset),0)
        rows=self.db.execute(
            q.order_by(desc(MarketEnvironmentObservation.observation_period_start),
                       desc(MarketEnvironmentObservation.ingested_at),
                       desc(MarketEnvironmentObservation.id))
             .offset(safe_offset).limit(safe_limit)
        ).scalars().all()
        return rows,int(total)
    def list_states(self, scope_code="GLOBAL", limit=100, snapshot_id=None):
        query = select(MarketEnvironmentState).where(MarketEnvironmentState.scope_code == scope_code)
        if snapshot_id:
            query = query.where(MarketEnvironmentState.snapshot_id == snapshot_id)
        return self.db.execute(
            query.order_by(
                desc(MarketEnvironmentState.generated_at),
                desc(MarketEnvironmentState.as_of_date),
                desc(MarketEnvironmentState.snapshot_id),
                MarketEnvironmentState.dimension_code,
            ).limit(min(max(int(limit), 1), 2000))
        ).scalars().all()

    def list_state_snapshots(self, scope_code="GLOBAL", limit=50):
        grouped = (
            select(MarketEnvironmentState.snapshot_id)
            .where(MarketEnvironmentState.scope_code == scope_code)
            .group_by(MarketEnvironmentState.snapshot_id)
            .subquery()
        )
        total = self.db.execute(select(func.count()).select_from(grouped)).scalar_one()
        generated_at = func.max(MarketEnvironmentState.generated_at)
        query = (
            select(
                MarketEnvironmentState.snapshot_id.label("snapshot_id"),
                MarketEnvironmentState.scope_code.label("scope_code"),
                MarketEnvironmentState.as_of_date.label("as_of_date"),
                generated_at.label("generated_at"),
                func.count(MarketEnvironmentState.id).label("state_record_count"),
                func.count(func.distinct(MarketEnvironmentState.dimension_code)).label("dimension_count"),
                func.max(MarketEnvironmentState.methodology_version).label("methodology_version"),
                func.max(MarketEnvironmentState.coherence_status).label("coherence_status"),
            )
            .where(MarketEnvironmentState.scope_code == scope_code)
            .group_by(
                MarketEnvironmentState.snapshot_id,
                MarketEnvironmentState.scope_code,
                MarketEnvironmentState.as_of_date,
            )
            .order_by(
                desc(generated_at),
                desc(MarketEnvironmentState.as_of_date),
                desc(MarketEnvironmentState.snapshot_id),
            )
            .limit(min(max(int(limit), 1), 200))
        )
        rows = self.db.execute(query).all()
        return {
            "items": [
                {
                    "snapshot_id": row.snapshot_id,
                    "scope_code": row.scope_code,
                    "as_of_date": row.as_of_date,
                    "generated_at": row.generated_at,
                    "state_record_count": int(row.state_record_count or 0),
                    "dimension_count": int(row.dimension_count or 0),
                    "methodology_version": row.methodology_version,
                    "coherence_status": row.coherence_status,
                }
                for row in rows
            ],
            "total": int(total or 0),
        }
    def get_context(self, workspace_id, claim_id, version_number):
        return self.db.execute(select(MarketEnvironmentClaimContextSnapshot).where(MarketEnvironmentClaimContextSnapshot.workspace_id==workspace_id,MarketEnvironmentClaimContextSnapshot.claim_id==claim_id,MarketEnvironmentClaimContextSnapshot.version_number==version_number).order_by(desc(MarketEnvironmentClaimContextSnapshot.snapshot_version))).scalars().first()
