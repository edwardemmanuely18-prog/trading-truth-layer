from datetime import date
from types import SimpleNamespace
import os
from app.services.market_environment.connectors.fred import FREDConnector
from app.services.market_environment.connectors.treasury import TreasuryConnector
from app.services.market_environment.connectors.bls import BLSConnector

class FakeResponse:
    def __init__(self, payload=None, content=b"", text="", status=200):
        self._payload=payload; self.content=content; self.text=text; self.status_code=status
    def json(self): return self._payload

class FakeSession:
    def __init__(self, response): self.response=response; self.headers={}; self.calls=[]
    def mount(self,*args,**kwargs): pass
    def get(self,url,**kwargs): self.calls.append(("GET",url,kwargs)); return self.response
    def post(self,url,**kwargs): self.calls.append(("POST",url,kwargs)); return self.response

def test_fred_uses_requested_period_end_as_real_time_vintage(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY","test-key")
    session=FakeSession(FakeResponse(payload={"count":1,"observations":[{"date":"2026-10-01","value":"3.5","realtime_start":"2026-09-30","realtime_end":"9999-12-31"}]}))
    connector=FREDConnector(session=session)
    series=SimpleNamespace(source_series_key="DGS10",native_unit="Percent")
    rows=connector.fetch_series(series,start_date=date(2026,10,1),end_date=date(2026,10,31))
    params=session.calls[0][2]["params"]
    assert params["realtime_start"]=="2026-10-31"
    assert params["realtime_end"]=="2026-10-31"
    assert rows[0].vintage_date==date(2026,9,30)
    assert rows[0].temporal_availability_basis=="SOURCE_VINTAGE"

def test_treasury_xml_parser_extracts_daily_yield():
    xml=(b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><content>'
         b'<m:properties xmlns:m="urn:test"><d:NEW_DATE xmlns:d="urn:test">10/01/2026</d:NEW_DATE>'
         b'<d:BC_10YEAR xmlns:d="urn:test">4.12</d:BC_10YEAR></m:properties></content></entry></feed>')
    session=FakeSession(FakeResponse(content=xml))
    connector=TreasuryConnector(session=session)
    series=SimpleNamespace(series_code="UST_10Y",series_metadata={"treasury_xml_field":"BC_10YEAR","treasury_data_type":"daily_treasury_yield_curve"},native_unit="Percent")
    rows=connector.fetch_series(series,start_date=date(2026,10,1),end_date=date(2026,10,31))
    assert len(rows)==1
    assert str(rows[0].value)=="4.12"
    assert rows[0].temporal_availability_basis=="OBSERVATION_DATE_ONLY"

def test_bls_monthly_period_normalization(monkeypatch):
    session=FakeSession(FakeResponse(payload={"status":"REQUEST_SUCCEEDED","Results":{"series":[{"data":[{"year":"2026","period":"M10","value":"3.1"}]}]}}))
    monkeypatch.setenv("BLS_API_KEY","test-key")
    connector=BLSConnector(session=session)
    series=SimpleNamespace(source_series_key="CUUR0000SA0",native_unit="Index")
    rows=connector.fetch_series(series,start_date=date(2026,1,1),end_date=date(2026,12,31))
    assert rows[0].period_start==date(2026,10,1)
    assert rows[0].temporal_availability_basis=="UNKNOWN"


def test_treasury_historical_end_date_sets_start_to_same_year():
    xml=(b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><content>'
         b'<m:properties xmlns:m="urn:test"><d:NEW_DATE xmlns:d="urn:test">10/01/2020</d:NEW_DATE>'
         b'<d:BC_10YEAR xmlns:d="urn:test">0.75</d:BC_10YEAR></m:properties></content></entry></feed>')
    session=FakeSession(FakeResponse(content=xml))
    connector=TreasuryConnector(session=session)
    series=SimpleNamespace(series_code="UST_10Y",series_metadata={"treasury_xml_field":"BC_10YEAR","treasury_data_type":"daily_treasury_yield_curve"},native_unit="Percent")
    rows=connector.fetch_series(series,start_date=None,end_date=date(2020,12,31))
    assert session.calls[0][2]["params"]["field_tdr_date_value"] == 2020
    assert rows and rows[0].period_start == date(2020,10,1)


def test_bls_splits_history_into_registered_api_20_year_windows(monkeypatch):
    class MultiResponseSession(FakeSession):
        def post(self, url, **kwargs):
            self.calls.append(("POST",url,kwargs))
            return FakeResponse(payload={"status":"REQUEST_SUCCEEDED","Results":{"series":[{"data":[]}]}})
    monkeypatch.setenv("BLS_API_KEY","test-key")
    session=MultiResponseSession(FakeResponse(payload={}))
    connector=BLSConnector(session=session)
    series=SimpleNamespace(source_series_key="CUUR0000SA0",native_unit="Index")
    connector.fetch_series(series,start_date=date(2000,1,1),end_date=date(2025,12,31))
    windows=[call[2]["json"] for call in session.calls]
    assert [(x["startyear"],x["endyear"]) for x in windows] == [("2000","2019"),("2020","2025")]


def test_provider_error_sanitizer_redacts_query_and_environment_credentials(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY","super-secret-key")
    message="https://api.example.test/?api_key=super-secret-key&registrationkey=abc123 failed"
    safe=FREDConnector.safe_error_message(message)
    assert "super-secret-key" not in safe
    assert "abc123" not in safe
    assert "<redacted>" in safe
