from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services.market_environment.connectors.bea import BEAConnector


class FakeResponse:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.last_url = None
        self.last_params = None
        self.headers = {}
        self.mount_calls = []

    def mount(self, *args, **kwargs):
        self.mount_calls.append((args, kwargs))

    def get(self, url, *, params=None, headers=None, timeout=None):
        self.last_url = url
        self.last_params = dict(params or {})
        return FakeResponse(self.payload)


def _series():
    return SimpleNamespace(
        series_metadata={
            "datasetname": "NIPA",
            "table_name": "T10101",
            "line_code": "1",
            "parameters": {"Frequency": "Q"},
        },
        native_unit="Percent change at annual rate",
    )


def _payload():
    return {
        "BEAAPI": {
            "Results": {
                "UTCProductionTime": "2026-10-29T12:00:00",
                "Data": [
                    {
                        "LineNumber": "1",
                        "SeriesCode": "A191RL1Q225SBEA",
                        "TimePeriod": "2026Q3",
                        "DataValue": "3.4",
                    },
                    {
                        "LineNumber": "2",
                        "SeriesCode": "A191RL1Q225SBEA_SIBLING",
                        "TimePeriod": "2026Q3",
                        "DataValue": "2.1",
                    },
                    {
                        "LineNumber": "1",
                        "SeriesCode": "A191RL1Q225SBEA",
                        "TimePeriod": "2026Q2",
                        "DataValue": "2.2",
                    },
                ],
            }
        }
    }


def test_nipa_request_uses_supported_parameters_and_filters_line(monkeypatch):
    monkeypatch.setenv("BEA_API_KEY", "test-user-id")
    session = FakeSession(_payload())
    connector = BEAConnector(session=session)

    observations = connector.fetch_series(
        _series(),
        start_date=date(2026, 7, 1),
        end_date=date(2026, 9, 30),
    )

    assert session.last_params["DataSetName"] == "NIPA"
    assert session.last_params["TableName"] == "T10101"
    assert session.last_params["Frequency"] == "Q"
    assert session.last_params["Year"] == "2026"
    assert "LineCode" not in session.last_params

    assert len(observations) == 1
    assert observations[0].period_start == date(2026, 7, 1)
    assert observations[0].period_end == date(2026, 9, 30)
    assert observations[0].value == Decimal("3.4")
    assert observations[0].temporal_availability_basis == "UNKNOWN"
    assert observations[0].source_release_key == "bea:NIPA:T10101:1:2026Q3"


def test_nipa_observation_is_excluded_when_period_does_not_overlap_requested_window(monkeypatch):
    monkeypatch.setenv("BEA_API_KEY", "test-user-id")
    connector = BEAConnector(session=FakeSession(_payload()))

    observations = connector.fetch_series(
        _series(),
        start_date=date(2026, 10, 25),
        end_date=date(2026, 10, 31),
    )

    assert observations == []


def test_nipa_quarter_period_parser_returns_full_quarter():
    assert BEAConnector._parse_period("2026Q3") == (
        date(2026, 7, 1),
        date(2026, 9, 30),
    )


def test_nipa_month_period_parser_handles_two_digit_months():
    assert BEAConnector._parse_period("2026M10") == (
        date(2026, 10, 1),
        date(2026, 10, 31),
    )
