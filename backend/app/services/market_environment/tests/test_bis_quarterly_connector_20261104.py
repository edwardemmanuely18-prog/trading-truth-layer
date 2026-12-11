from datetime import date
from types import SimpleNamespace

from app.services.market_environment.connectors.bis import BISConnector


class FakeResponse:
    status_code = 200
    def __init__(self, text):
        self.text = text


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.headers = {}
        self.calls = []
    def mount(self, *args, **kwargs):
        pass
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


CSV = """FREQ,BORROWERS_CTY,TC_BORROWERS,TC_LENDERS,VALUATION,UNIT_TYPE,TC_ADJUST,COLLECTION,DECIMALS,UNIT_MULT,UNIT_MEASURE,TITLE_TS,TIME_PERIOD,OBS_VALUE,OBS_STATUS,OBS_PRE_BREAK,OBS_CONF
Q,US,N,A,M,770,A,E,1,0,367,United States - Credit to Non-financial corporations from All sectors at Market value - Percentage of GDP - Adjusted for breaks,2020-Q1,81.8,A,,F
Q,US,N,A,M,770,A,E,1,0,367,United States - Credit to Non-financial corporations from All sectors at Market value - Percentage of GDP - Adjusted for breaks,2020-Q2,86.3,A,,F
Q,US,N,A,M,770,A,E,1,0,367,United States - Credit to Non-financial corporations from All sectors at Market value - Percentage of GDP - Adjusted for breaks,2026-Q1,72.5,A,,F
"""


def build_series():
    return SimpleNamespace(
        source_series_key="Q.US.N.A.M.770.A",
        series_code="BIS_US_NFC_CORP_CREDIT_GDP",
        series_name="U.S. Non-Financial Corporate Credit — Percent of GDP",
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


def test_bis_uses_documented_dataflow_endpoint_and_quarter_bounds():
    session = FakeSession(FakeResponse(CSV))
    connector = BISConnector(session=session)
    series = build_series()
    rows = connector.fetch_series(
        series,
        start_date=date(2020, 1, 1),
        end_date=date(2026, 3, 31),
    )

    url, kwargs = session.calls[0]
    assert url == "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_TC/2.0/Q.US.N.A.M.770.A"
    assert kwargs["params"] == {"startPeriod": "2020-Q1", "endPeriod": "2026-Q1", "format": "csv"}
    assert len(rows) == 3


def test_bis_quarterly_periods_map_to_inclusive_calendar_bounds_and_keep_source_period():
    connector = BISConnector(session=FakeSession(FakeResponse(CSV)))
    rows = connector.fetch_series(
        build_series(),
        start_date=date(2020, 1, 1),
        end_date=date(2026, 3, 31),
    )

    assert rows[0].period_start == date(2020, 1, 1)
    assert rows[0].period_end == date(2020, 3, 31)
    assert rows[0].raw_payload["TIME_PERIOD"] == "2020-Q1"
    assert str(rows[0].value) == "81.8"
    assert rows[-1].period_start == date(2026, 1, 1)
    assert rows[-1].period_end == date(2026, 3, 31)
    assert str(rows[-1].value) == "72.5"
    assert rows[-1].temporal_availability_basis == "UNKNOWN"
    assert rows[-1].released_at is None
    assert rows[-1].unit == "Percent of GDP"


def test_bis_monthly_and_daily_periods_are_supported():
    assert __import__("app.services.market_environment.connectors.bis", fromlist=["_period_bounds"])._period_bounds("2026-10", "M") == (
        date(2026, 10, 1), date(2026, 10, 31)
    )
    assert __import__("app.services.market_environment.connectors.bis", fromlist=["_period_bounds"])._period_bounds("2026-10-15", "D") == (
        date(2026, 10, 15), date(2026, 10, 15)
    )


def test_bis_rejects_unrecognized_period_instead_of_succeeding_with_zero_rows():
    bad_csv = CSV.replace("2020-Q1", "2020-QX", 1)
    connector = BISConnector(session=FakeSession(FakeResponse(bad_csv)))
    try:
        connector.fetch_series(
            build_series(),
            start_date=date(2020, 1, 1),
            end_date=date(2026, 3, 31),
        )
    except Exception as exc:
        assert "Invalid quarterly TIME_PERIOD" in str(exc)
    else:
        raise AssertionError("Invalid quarterly period must not be silently ignored")
