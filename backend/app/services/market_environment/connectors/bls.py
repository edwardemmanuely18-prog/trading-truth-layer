from datetime import date
from typing import Any
from .base import MarketDataConnector, SourceObservation, ConnectorResponseError


class BLSConnector(MarketDataConnector):
    source_code = "BLS"
    endpoint = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
    MAX_YEARS_PER_REQUEST = 20

    def fetch_series(self, series: Any, *, start_date: date | None, end_date: date | None) -> list[SourceObservation]:
        key = self.require_env("BLS_API_KEY")
        effective_end = end_date or date.today()
        effective_start = start_date or date(effective_end.year - 9, 1, 1)
        if effective_start > effective_end:
            return []

        output: list[SourceObservation] = []
        window_start = effective_start.year
        last_year = effective_end.year
        while window_start <= last_year:
            # BLS registered API v2 permits at most 20 years per request.
            window_end = min(last_year, window_start + self.MAX_YEARS_PER_REQUEST - 1)
            payload = {
                "seriesid": [series.source_series_key],
                "startyear": str(window_start),
                "endyear": str(window_end),
                "registrationkey": key,
            }
            data = self.post_json(self.endpoint, payload=payload, headers={"Content-Type": "application/json"})
            if data.get("status") != "REQUEST_SUCCEEDED":
                messages = data.get("message") or ["No provider error detail supplied."]
                raise ConnectorResponseError(f"BLS request failed: {'; '.join(map(str, messages))[:800]}")
            series_rows = data.get("Results", {}).get("series", [])
            if not series_rows:
                window_start = window_end + 1
                continue

            for row in series_rows[0].get("data", []):
                period = row.get("period", "")
                try:
                    year = int(row.get("year"))
                except (TypeError, ValueError):
                    continue
                if period.startswith("M") and period[1:].isdigit() and 1 <= int(period[1:]) <= 12:
                    day = date(year, int(period[1:]), 1)
                elif period.startswith("Q") and period[1:].isdigit() and 1 <= int(period[1:]) <= 4:
                    day = date(year, (int(period[1:]) - 1) * 3 + 1, 1)
                elif period == "A01":
                    day = date(year, 1, 1)
                else:
                    # M13 is an annual-average summary, not a thirteenth monthly point.
                    continue
                if (start_date and day < start_date) or (end_date and day > end_date):
                    continue
                value = self.decimal_value(row.get("value"))
                if value is None:
                    continue
                output.append(SourceObservation(
                    period_start=day,
                    value=value,
                    source_value_text=str(row.get("value")),
                    temporal_availability_basis="UNKNOWN",
                    unit=series.native_unit,
                    raw_payload=row,
                    source_release_key=f"bls:{series.source_series_key}:{year}:{period}",
                ))
            window_start = window_end + 1
        return output
