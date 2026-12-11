from datetime import date
from decimal import Decimal
import pytest
from app.services.market_environment.normalization.series_identity import observation_key,value_hash
from app.services.market_environment.normalization.units import convert_unit,UnitNormalizationError
from app.services.market_environment.normalization.currencies import normalize_currency
from app.services.market_environment.normalization.calendars import parse_period

def test_vintage_observation_identity_is_distinct():
    assert observation_key("s","2026-01-01","2026-02-01") != observation_key("s","2026-01-01","2026-03-01")

def test_value_hash_changes_on_revision():
    assert value_hash("1.0",Decimal("1")) != value_hash("1.1",Decimal("1.1"))

def test_units_are_not_silently_converted():
    with pytest.raises(UnitNormalizationError): convert_unit(Decimal("1"),"USD","EUR")

def test_currency_validation():
    assert normalize_currency("usd")=="USD"
    with pytest.raises(ValueError): normalize_currency("US")

def test_monthly_period_parse():
    assert parse_period("2026-10")==date(2026,10,1)
