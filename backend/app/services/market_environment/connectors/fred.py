from datetime import date, datetime, timezone
from typing import Any
from .base import MarketDataConnector, SourceObservation, ConnectorResponseError

class FREDConnector(MarketDataConnector):
    source_code = "FRED"
    endpoint = "https://api.stlouisfed.org/fred/series/observations"
    PAGE_SIZE = 100000

    def fetch_series(self, series: Any, *, start_date: date | None, end_date: date | None) -> list[SourceObservation]:
        api_key = self.require_env("FRED_API_KEY")
        as_of = end_date or datetime.now(timezone.utc).date()
        base = {"series_id": series.source_series_key, "api_key": api_key, "file_type": "json",
                "output_type": 1, "sort_order": "asc", "realtime_start": as_of.isoformat(), "realtime_end": as_of.isoformat()}
        if start_date: base["observation_start"] = start_date.isoformat()
        if end_date: base["observation_end"] = end_date.isoformat()
        offset = 0
        output: list[SourceObservation] = []
        while True:
            data = self.get_json(self.endpoint, params={**base, "limit": self.PAGE_SIZE, "offset": offset})
            rows = data.get("observations")
            if not isinstance(rows, list):
                raise ConnectorResponseError("FRED response omitted observations array.")
            for row in rows:
                value = self.decimal_value(row.get("value"))
                if value is None: continue
                day = date.fromisoformat(row["date"])
                # realtime_start is the start of the vintage validity interval for this value.
                vintage = None
                candidate = row.get("realtime_start")
                if candidate and candidate != "1776-07-04":
                    try: vintage = date.fromisoformat(candidate)
                    except ValueError: pass
                output.append(SourceObservation(period_start=day, value=value, source_value_text=str(row.get("value")),
                    vintage_date=vintage, temporal_availability_basis="SOURCE_VINTAGE" if vintage else "UNKNOWN",
                    unit=series.native_unit, raw_payload=row,
                    source_release_key=f"fred:{series.source_series_key}:{vintage.isoformat() if vintage else 'unknown'}"))
            offset += len(rows)
            total = int(data.get("count", offset) or offset)
            if not rows or offset >= total or len(rows) < self.PAGE_SIZE: break
            if offset > 500000: raise ConnectorResponseError("FRED pagination safety ceiling reached; narrow the requested observation period.")
        return output
