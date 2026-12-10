from datetime import date
from types import SimpleNamespace

import pytest

from app.services.market_environment.connectors.bis import BISConnector
from app.services.market_environment.connectors.base import ConnectorResponseError


class FakeResponse:
    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text


class SequenceSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.headers = {}

    def mount(self, *args, **kwargs):
        pass

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.responses:
            raise AssertionError("Unexpected extra HTTP request")
        return self.responses.pop(0)


CSV = """FREQ,BORROWERS_CTY,TC_BORROWERS,TC_LENDERS,VALUATION,UNIT_TYPE,TC_ADJUST,COLLECTION,DECIMALS,UNIT_MULT,UNIT_MEASURE,TITLE_TS,TIME_PERIOD,OBS_VALUE,OBS_STATUS,OBS_PRE_BREAK,OBS_CONF
Q,US,N,A,M,770,A,E,1,0,367,United States credit to NFCs,2025-Q4,74.0,A,,F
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


def test_filtered_404_is_confirmed_as_empty_window_using_unfiltered_series():
    session = SequenceSession([FakeResponse(404, ""), FakeResponse(200, CSV)])
    connector = BISConnector(session=session)

    rows = connector.fetch_series(
        build_series(),
        start_date=date(2026, 4, 1),
        end_date=date(2026, 10, 31),
    )

    assert rows == []
    assert len(session.calls) == 2
    assert session.calls[0][1]["params"] == {
        "startPeriod": "2026-Q2",
        "endPeriod": "2026-Q4",
        "format": "csv",
    }
    assert session.calls[1][1]["params"] == {"format": "csv"}
    assert connector.last_fetch_diagnostic["code"] == "BIS_NO_OBSERVATIONS_IN_REQUESTED_WINDOW"
    assert "2026-Q1" in connector.last_fetch_diagnostic["message"]
    assert "No observations were inserted" in connector.last_fetch_diagnostic["message"]


def test_filtered_404_fallback_recovers_matching_observations_when_present():
    session = SequenceSession([FakeResponse(404, ""), FakeResponse(200, CSV)])
    connector = BISConnector(session=session)

    rows = connector.fetch_series(
        build_series(),
        start_date=date(2026, 1, 1),
        end_date=date(2026, 3, 31),
    )

    assert len(rows) == 1
    assert rows[0].period_start == date(2026, 1, 1)
    assert str(rows[0].value) == "72.5"
    assert connector.last_fetch_diagnostic["code"] == "BIS_FILTERED_QUERY_RECOVERED"


def test_unfiltered_404_is_preserved_as_a_real_connector_failure():
    session = SequenceSession([FakeResponse(404, ""), FakeResponse(404, "")])
    connector = BISConnector(session=session)

    with pytest.raises(ConnectorResponseError, match="unfiltered series verification returned HTTP 404"):
        connector.fetch_series(
            build_series(),
            start_date=date(2026, 4, 1),
            end_date=date(2026, 10, 31),
        )
