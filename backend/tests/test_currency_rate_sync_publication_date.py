from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.services.currency.rate_sync_service import CurrencyRateSyncService


def test_ecb_snapshot_uses_publication_date_not_machine_date():
    xml = """<?xml version='1.0' encoding='UTF-8'?>
    <gesmes:Envelope xmlns:gesmes='http://www.gesmes.org/xml/2002-08-01'
      xmlns='http://www.ecb.int/vocabulary/2002-08-01/eurofxref'>
      <Cube><Cube time='2026-11-16'>
        <Cube currency='USD' rate='1.1500'/>
        <Cube currency='GBP' rate='0.8750'/>
      </Cube></Cube>
    </gesmes:Envelope>"""

    publication_date, rates = CurrencyRateSyncService._extract_snapshot(xml)

    assert publication_date == date(2026, 11, 16)
    assert rates["EUR"] == 1
    assert rates["USD"] == Decimal("1.1500")
    assert rates["GBP"] == Decimal("0.8750")
    assert CurrencyRateSyncService._extract_rates(xml) == rates


def test_ecb_snapshot_requires_one_publication_date():
    with pytest.raises(ValueError, match="exactly one publication date"):
        CurrencyRateSyncService._extract_snapshot("<root><Cube currency='USD' rate='1.1'/></root>")


def test_ecb_history_parses_independent_publication_snapshots():
    xml = """<gesmes:Envelope xmlns:gesmes='http://www.gesmes.org/xml/2002-08-01'
      xmlns='http://www.ecb.int/vocabulary/2002-08-01/eurofxref'>
      <Cube>
        <Cube time='2026-12-28'>
          <Cube currency='USD' rate='1.1700'/>
          <Cube currency='GBP' rate='0.8700'/>
        </Cube>
        <Cube time='2026-12-24'>
          <Cube currency='USD' rate='1.1650'/>
          <Cube currency='GBP' rate='0.8750'/>
        </Cube>
      </Cube>
    </gesmes:Envelope>"""

    snapshots = CurrencyRateSyncService._extract_history(xml)

    assert list(snapshots) == [date(2026, 12, 24), date(2026, 12, 28)]
    assert snapshots[date(2026, 12, 24)]["USD"] == Decimal("1.1650")
    assert snapshots[date(2026, 12, 28)]["GBP"] == Decimal("0.8700")


def test_ecb_history_rejects_duplicate_publication_dates():
    xml = """<root>
      <Cube time='2026-12-28'><Cube currency='USD' rate='1.17'/></Cube>
      <Cube time='2026-12-28'><Cube currency='GBP' rate='0.87'/></Cube>
    </root>"""
    with pytest.raises(ValueError, match="duplicate publication date"):
        CurrencyRateSyncService._extract_history(xml)


def test_ecb_history_rejects_invalid_and_non_positive_rates():
    xml = """<root><Cube time='2026-12-28'>
      <Cube currency='USD' rate='0'/>
    </Cube></root>"""
    with pytest.raises(ValueError, match="Non-positive"):
        CurrencyRateSyncService._extract_history(xml)


def test_expected_publication_date_is_required_before_history_persistence(monkeypatch):
    from app.services.currency import rate_sync_service

    class Response:
        content = b"<root><Cube time='2026-12-24'><Cube currency='USD' rate='1.1'/></Cube></root>"

        def raise_for_status(self):
            return None

    monkeypatch.setattr(rate_sync_service.requests, "get", lambda *args, **kwargs: Response())
    with pytest.raises(rate_sync_service.ECBPublicationMissingError):
        CurrencyRateSyncService.sync_history(
            db=object(),
            now=datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc),
            commit=False,
        )
