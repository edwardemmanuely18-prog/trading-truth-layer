from datetime import date, datetime, timezone
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator
from typing import Any

class AcquisitionRunCreate(BaseModel):
    dataset_code: str = Field(min_length=2, max_length=96)
    series_codes: list[str] = Field(min_length=1, max_length=50)
    start_date: date | None = None
    end_date: date | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)

    @field_validator("dataset_code")
    @classmethod
    def normalize_dataset_code(cls, value):
        token=value.strip().upper()
        if not token: raise ValueError("dataset_code must not be blank")
        return token

    @field_validator("series_codes")
    @classmethod
    def normalize_series_codes(cls, values):
        normalized=[value.strip().upper() for value in values]
        if any(not value or len(value)>128 for value in normalized):
            raise ValueError("series_codes must be non-empty and at most 128 characters")
        if len(normalized)!=len(set(normalized)):
            raise ValueError("series_codes must be unique after normalization")
        return normalized

    @field_validator("idempotency_key")
    @classmethod
    def normalize_idempotency_key(cls, value):
        if value is None: return value
        token=value.strip()
        if not token: raise ValueError("idempotency_key must not be blank")
        return token

    @model_validator(mode="after")
    def validate_window(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date")
        today = datetime.now(timezone.utc).date()
        if self.start_date and self.start_date > today:
            raise ValueError(f"start_date cannot be in the future; latest supported date is {today.isoformat()} UTC")
        if self.end_date and self.end_date > today:
            raise ValueError(f"end_date cannot be in the future; latest supported date is {today.isoformat()} UTC")
        if len(set(self.series_codes)) != len(self.series_codes):
            raise ValueError("series_codes must be unique")
        return self

class AcquisitionRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    status: str
    requested_start_date: date | None = None
    requested_end_date: date | None = None
    requested_series_codes: list[str]
    attempt_count: int
    records_received: int
    records_inserted: int
    records_revised: int
    records_unchanged: int
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error_code: str | None = None
    error_message: str | None = None
