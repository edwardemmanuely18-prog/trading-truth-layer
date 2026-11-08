from datetime import date
import xml.etree.ElementTree as ET
from typing import Any
from .base import MarketDataConnector, SourceObservation, ConnectorResponseError

class TreasuryConnector(MarketDataConnector):
    source_code = "TREASURY"
    endpoint = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
    def fetch_series(self, series: Any, *, start_date: date | None, end_date: date | None) -> list[SourceObservation]:
        config = dict(series.series_metadata or {})
        data_type = config.get("treasury_data_type", "daily_treasury_yield_curve")
        field_name = config.get("treasury_xml_field")
        if not field_name: raise ConnectorResponseError(f"Series {series.series_code} lacks treasury_xml_field metadata.")
        # A historical end boundary must not silently default the start to the current year.
        effective_end = end_date or date.today()
        effective_start = start_date or date(effective_end.year, 1, 1)
        years = range(effective_start.year, effective_end.year + 1)
        output = []
        for year in years:
            response = self.session.get(self.endpoint, params={"data": data_type, "field_tdr_date_value": year}, timeout=self.timeout_seconds)
            if response.status_code >= 400: raise ConnectorResponseError(f"Treasury returned HTTP {response.status_code} for {year}.")
            try: root = ET.fromstring(response.content)
            except ET.ParseError as exc: raise ConnectorResponseError("Treasury XML could not be parsed.") from exc
            for entry in root.iter():
                if not entry.tag.endswith("entry"):
                    continue
                values = {child.tag.split("}")[-1]: (child.text or "").strip() for child in entry.iter() if child is not entry}
                date_text = values.get("NEW_DATE") or values.get("DATE")
                if not date_text: continue
                try: day = date.fromisoformat(date_text[:10]) if "-" in date_text else date.fromisoformat(f"{date_text[6:10]}-{date_text[:2]}-{date_text[3:5]}")
                except Exception: continue
                if day < effective_start or day > effective_end: continue
                value = self.decimal_value(values.get(field_name))
                if value is None: continue
                output.append(SourceObservation(period_start=day, value=value, source_value_text=str(values.get(field_name)), temporal_availability_basis="OBSERVATION_DATE_ONLY", unit=series.native_unit,
                    raw_payload=values, source_release_key=f"treasury:{data_type}:{day.isoformat()}"))
        return output
