from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services.currency_v2.sqlalchemy_rate_provider import SQLAlchemyHistoricalECBRateProvider


class FakeQuery:
    def __init__(self, rows):
        self.rows = list(rows)

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def all(self):
        return list(self.rows)


class FakeSession:
    def __init__(self, rows):
        self.rows = rows
        self.closed = False

    def query(self, model):
        return FakeQuery(self.rows)

    def close(self):
        self.closed = True


def row(currency: str, value: str, rate_date: date, provider: str = "ECB"):
    return SimpleNamespace(
        from_currency="EUR",
        to_currency=currency,
        exchange_rate=float(value),
        rate_date=rate_date,
        provider=provider,
    )


def test_ecb_cross_rate_uses_common_published_date_and_inverse_eur_pivots():
    session = FakeSession([
        row("USD", "1.10", date(2026, 11, 16)),
        row("GBP", "0.86", date(2026, 11, 16)),
        row("USD", "1.12", date(2026, 11, 13)),
        row("GBP", "0.87", date(2026, 11, 13)),
    ])
    provider = SQLAlchemyHistoricalECBRateProvider(lambda: session)

    rate = provider.get_rate(
        from_currency="USD",
        to_currency="GBP",
        rate_date=date(2026, 11, 17),
        rate_timestamp=None,
    )

    assert rate is not None
    assert rate.rate == Decimal("0.86") / Decimal("1.10")
    assert rate.rate_date == date(2026, 11, 16)
    assert rate.provider == "ECB"
    assert rate.source == "ECB_DAILY_REFERENCE_EUR_CROSS_RATE"
    assert rate.rate_timestamp is None
    assert rate.metadata["temporal_semantics"] == "DAILY_HISTORICAL_REFERENCE_NOT_LIVE"
    assert session.closed is True


def test_ecb_rate_does_not_look_forward_or_exceed_lookback_window():
    session = FakeSession([
        row("USD", "1.10", date(2026, 11, 16)),
    ])
    provider = SQLAlchemyHistoricalECBRateProvider(lambda: session, max_lookback_days=3)

    rate = provider.get_rate(
        from_currency="EUR",
        to_currency="USD",
        rate_date=date(2026, 11, 10),
        rate_timestamp=None,
    )

    assert rate is None
