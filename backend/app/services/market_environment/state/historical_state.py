from sqlalchemy import select, desc
from app.services.market_environment.models import MarketEnvironmentState

class HistoricalStateService:
    def __init__(self,db): self.db=db
    def latest(self, *, scope_code="GLOBAL", as_of_date=None):
        query=select(MarketEnvironmentState).where(MarketEnvironmentState.scope_code==scope_code)
        if as_of_date: query=query.where(MarketEnvironmentState.as_of_date<=as_of_date)
        return self.db.execute(query.order_by(desc(MarketEnvironmentState.as_of_date),desc(MarketEnvironmentState.generated_at))).scalars().all()
