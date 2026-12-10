from datetime import date, datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict

class ObservationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    series_id: str
    observation_period_start: date
    observation_period_end: date | None = None
    observed_at: datetime | None = None
    released_at: datetime | None = None
    vintage_date: date | None = None
    revision_number: int
    raw_value: Decimal | None = None
    normalized_value: Decimal | None = None
    unit: str | None = None
    source_value_text: str | None = None
    is_current: bool
    ingested_at: datetime
