from datetime import date
import csv, io
from typing import Any
from .base import MarketDataConnector, SourceObservation, ConnectorResponseError

class ECBConnector(MarketDataConnector):
    source_code = "ECB"
    base = "https://data-api.ecb.europa.eu/service/data"
    def fetch_series(self, series: Any, *, start_date: date | None, end_date: date | None) -> list[SourceObservation]:
        config = dict(series.series_metadata or {})
        flow = config.get("dataflow")
        key = config.get("series_key", series.source_series_key)
        if not flow or not key: raise ConnectorResponseError("ECB dataset metadata must define dataflow and SDMX series_key.")
        params = {"format": "csvdata", "detail": "dataonly", "includeHistory": "true"}
        if start_date: params["startPeriod"] = start_date.isoformat()
        if end_date: params["endPeriod"] = end_date.isoformat()
        response = self.session.get(f"{self.base}/{flow}/{key}", params=params, headers={"Accept": "text/csv"}, timeout=self.timeout_seconds)
        if response.status_code >= 400: raise ConnectorResponseError(f"ECB returned HTTP {response.status_code}.")
        output=[]
        for row in csv.DictReader(io.StringIO(response.text)):
            period = row.get("TIME_PERIOD")
            if not period: continue
            try:
                day = date.fromisoformat(period) if len(period) == 10 else date(int(period[:4]), int(period[5:7]) if len(period)>4 else 1, 1)
            except Exception: continue
            value=self.decimal_value(row.get("OBS_VALUE"))
            if value is None: continue
            released_text=row.get("LAST_UPDATE") or row.get("LAST_UPDATED") or row.get("UPDATED_AT")
            released=self.parse_datetime(released_text)
            output.append(SourceObservation(period_start=day,value=value,source_value_text=row.get("OBS_VALUE"),
                released_at=released,temporal_availability_basis="SOURCE_RELEASE_TIMESTAMP" if released else "UNKNOWN",
                unit=series.native_unit,raw_payload=row,source_release_key=f"ecb:{flow}:{key}:{released_text or day.isoformat()}"))
        return output
