from datetime import date
from typing import Any
from .base import MarketDataConnector, SourceObservation, ConnectorResponseError

class OFRConnector(MarketDataConnector):
    source_code = "OFR"
    base = "https://data.financialresearch.gov/v1"
    def fetch_series(self, series: Any, *, start_date: date | None, end_date: date | None) -> list[SourceObservation]:
        params = {"mnemonic": series.source_series_key}
        if start_date: params["start_date"] = start_date.isoformat()
        if end_date: params["end_date"] = end_date.isoformat()
        label = (series.series_metadata or {}).get("label")
        if label: params["label"] = label
        rows = self.get_json(f"{self.base}/series/timeseries", params=params)
        if not isinstance(rows, list): raise ConnectorResponseError("OFR returned an unexpected time-series structure.")
        output=[]
        for row in rows:
            if not isinstance(row, list) or len(row) < 2: continue
            try: day = date.fromisoformat(str(row[0])[:10])
            except ValueError: continue
            value = self.decimal_value(row[1])
            if value is None: continue
            output.append(SourceObservation(period_start=day, value=value, source_value_text=str(row[1]), temporal_availability_basis="UNKNOWN", unit=series.native_unit,
                raw_payload={"date": row[0], "value": row[1]}, source_release_key=f"ofr:{series.source_series_key}:{day.isoformat()}"))
        return output
