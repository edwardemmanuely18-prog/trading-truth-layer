from datetime import date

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
    assert rates["USD"] == __import__("decimal").Decimal("1.1500")
    assert rates["GBP"] == __import__("decimal").Decimal("0.8750")
    assert CurrencyRateSyncService._extract_rates(xml) == rates


def test_ecb_snapshot_requires_one_publication_date():
    with pytest.raises(ValueError, match="exactly one publication date"):
        CurrencyRateSyncService._extract_snapshot("<root><Cube currency='USD' rate='1.1'/></root>")
