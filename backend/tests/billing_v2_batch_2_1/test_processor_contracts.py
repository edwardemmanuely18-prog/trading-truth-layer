from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.services.billing_v2.processor.contracts import (
    PermanentProcessorError,
    parse_minor_units,
    parse_provider_datetime,
    validate_entitlement_value,
)


@pytest.mark.parametrize(("value", "expected"), [("100", 100), (100, 100), ("0", 0)])
def test_parse_minor_units_accepts_integer_minor_units(value, expected):
    assert parse_minor_units(value, field="total") == expected


@pytest.mark.parametrize("value", [None, True, -1, "-1", "1.25", 1.25, "NaN"])
def test_parse_minor_units_rejects_invalid_or_fractional_values(value):
    with pytest.raises(PermanentProcessorError):
        parse_minor_units(value, field="total")


def test_parse_provider_datetime_requires_timezone_and_returns_utc():
    parsed = parse_provider_datetime("2026-11-18T13:00:00+03:00", field="created_at")
    assert parsed == datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)
    with pytest.raises(PermanentProcessorError):
        parse_provider_datetime("2026-11-18T10:00:00", field="created_at")


def test_entitlement_type_validation_is_strict():
    assert validate_entitlement_value(True, "boolean")
    assert not validate_entitlement_value(1, "boolean")
    assert validate_entitlement_value(3, "integer")
    assert not validate_entitlement_value(True, "integer")
    assert validate_entitlement_value(Decimal("1.25"), "numeric")
    assert not validate_entitlement_value("NaN", "numeric")
    assert validate_entitlement_value("audit", "text")
    assert validate_entitlement_value({"limit": 4}, "json")
