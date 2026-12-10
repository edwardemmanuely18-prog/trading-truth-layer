from datetime import date
from types import SimpleNamespace

from app.services.market_environment.connectors.bis import BISConnector


class FakeResponse:
    status_code = 200

    def __init__(self, text: str):
        self.text = text


class FakeSession:
    def __init__(self, response: FakeResponse):
        self.response = response
        self.headers = {}
        self.calls = []

    def mount(self, *args, **kwargs):
        pass

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


CSV = """FREQ,BORROWERS_CTY,TC_BORROWERS,TC_LENDERS,VALUATION,UNIT_TYPE,TC_ADJUST,COLLECTION,DECIMALS,UNIT_MULT,UNIT_MEASURE,TITLE_TS,TIME_PERIOD,OBS_VALUE,OBS_STATUS,OBS_PRE_BREAK,OBS_CONF
Q,US,N,A,M,770,A,E,1,0,367,United States credit to NFCs,2020-Q1,81.8,A,,F
Q,US,N,A,M,770,A,E,1,0,367,United States credit to NFCs,2026-Q1,72.5,A,,F
"""


def build_series():
    return SimpleNamespace(
        source_series_key="Q.US.N.A.M.770.A",
        series_code="BIS_US_NFC_CORP_CREDIT_GDP",
        native_unit="Percent of GDP",
        frequency="QUARTERLY",
        series_metadata={
            "context": "dataflow",
            "agency_id": "BIS",
            "resource_id": "WS_TC",
            "version": "2.0",
            "sdmx_key": "Q.US.N.A.M.770.A",
            "frequency_code": "Q",
        },
    )


def test_bis_explicitly_requests_csv_even_when_accept_header_is_present():
    session = FakeSession(FakeResponse(CSV))
    connector = BISConnector(session=session)
    rows = connector.fetch_series(
        build_series(),
        start_date=date(2020, 1, 1),
        end_date=date(2026, 3, 31),
    )

    url, kwargs = session.calls[0]
    assert url == "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_TC/2.0/Q.US.N.A.M.770.A"
    assert kwargs["headers"]["Accept"] == "text/csv"
    assert kwargs["params"] == {
        "startPeriod": "2020-Q1",
        "endPeriod": "2026-Q1",
        "format": "csv",
    }
    assert len(rows) == 2
    assert rows[0].raw_payload["TIME_PERIOD"] == "2020-Q1"
    assert str(rows[-1].value) == "72.5"


def test_bis_rejects_xml_fallback_with_clear_error():
    xml = '<?xml version="1.0"?><message:StructureSpecificData></message:StructureSpecificData>'
    connector = BISConnector(session=FakeSession(FakeResponse(xml)))
    try:
        connector.fetch_series(
            build_series(),
            start_date=date(2020, 1, 1),
            end_date=date(2026, 3, 31),
        )
    except Exception as exc:
        assert "CSV response is missing TIME_PERIOD or OBS_VALUE" in str(exc)
    else:
        raise AssertionError("XML fallback must not be accepted as CSV")
