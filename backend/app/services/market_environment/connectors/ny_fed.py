from datetime import date
from typing import Any
from .base import MarketDataConnector, SourceObservation, ConnectorResponseError

class NYFedConnector(MarketDataConnector):
    source_code = "NYFED"
    base = "https://markets.newyorkfed.org/api/rates"
    ROUTES = {"SOFR": ("secured", "sofr"), "TGCR": ("secured", "tgcr"), "BGCR": ("secured", "bgcr"), "EFFR": ("unsecured", "effr"), "OBFR": ("unsecured", "obfr")}
    def fetch_series(self, series: Any, *, start_date: date | None, end_date: date | None) -> list[SourceObservation]:
        code = series.source_series_key.upper()
        if code not in self.ROUTES: raise ConnectorResponseError(f"Unsupported NY Fed reference-rate code: {code}")
        family, rate = self.ROUTES[code]
        params = {}
        if start_date: params["startDate"] = start_date.strftime("%m/%d/%Y")
        if end_date: params["endDate"] = end_date.strftime("%m/%d/%Y")
        data = self.get_json(f"{self.base}/{family}/{rate}/search.json", params=params)
        body = data.get("refRates", data.get("data", []))
        if not isinstance(body, list): raise ConnectorResponseError("NY Fed response has no rate list.")
        output=[]
        for row in body:
            raw_day = row.get("effectiveDate") or row.get("effective_date") or row.get("date")
            raw_value = row.get("percentRate") or row.get("percent_rate") or row.get("rate")
            if not raw_day: continue
            try: day = date.fromisoformat(str(raw_day)[:10])
            except ValueError: continue
            value = self.decimal_value(raw_value)
            if value is None: continue
            released_text=row.get("releaseDateTime") or row.get("publicationDateTime") or row.get("lastUpdated")
            released=self.parse_datetime(released_text)
            output.append(SourceObservation(period_start=day,value=value,source_value_text=str(raw_value),released_at=released,
                temporal_availability_basis="SOURCE_RELEASE_TIMESTAMP" if released else "OBSERVATION_DATE_ONLY",
                unit=series.native_unit,raw_payload=row,source_release_key=f"nyfed:{code}:{released_text or day.isoformat()}"))
        return output
