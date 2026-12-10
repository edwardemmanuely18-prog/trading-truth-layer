from datetime import date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.services.market_environment.schemas.acquisition import AcquisitionRunCreate


def payload(start_date=None, end_date=None):
    return {
        "dataset_code": "OFR_FUNDING_LIQUIDITY",
        "series_codes": ["OFR_REPO_DVP_TERM_GT30_PRELIM"],
        "start_date": start_date,
        "end_date": end_date,
    }


def test_past_historical_window_is_accepted():
    today = datetime.now(timezone.utc).date()
    result = AcquisitionRunCreate.model_validate(payload(today - timedelta(days=20), today - timedelta(days=1)))
    assert result.start_date <= result.end_date


def test_future_end_date_is_rejected():
    future = datetime.now(timezone.utc).date() + timedelta(days=1)
    with pytest.raises(ValidationError, match="end_date cannot be in the future"):
        AcquisitionRunCreate.model_validate(payload(datetime.now(timezone.utc).date() - timedelta(days=5), future))


def test_future_start_date_is_rejected():
    future = datetime.now(timezone.utc).date() + timedelta(days=1)
    with pytest.raises(ValidationError, match="start_date cannot be in the future"):
        AcquisitionRunCreate.model_validate(payload(future, future))
