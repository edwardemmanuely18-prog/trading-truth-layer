from datetime import date
import csv, io, os
from typing import Any
from .base import MarketDataConnector, SourceObservation, ConnectorEntitlementError, ConnectorConfigurationError, ConnectorResponseError

class CBOEConnector(MarketDataConnector):
    source_code="CBOE"
    def fetch_series(self, series: Any, *, start_date: date | None, end_date: date | None) -> list[SourceObservation]:
        if os.getenv("CBOE_MARKET_DATA_LICENSED", "").strip().lower() not in {"1","true","yes"}:
            raise ConnectorEntitlementError("Cboe acquisition is disabled until an applicable data subscription and internal-use rights are confirmed.")
        base=os.getenv("CBOE_MARKET_DATA_API_BASE_URL", "").strip()
        token=self.require_env("CBOE_MARKET_DATA_API_TOKEN")
        if not base: raise ConnectorConfigurationError("CBOE_MARKET_DATA_API_BASE_URL must point to the contracted delivery endpoint.")
        path=(series.series_metadata or {}).get("licensed_path")
        if not path: raise ConnectorConfigurationError("Cboe series requires licensed_path from the contracted delivery specification.")
        response=self.session.get(f"{base.rstrip('/')}/{path.lstrip('/')}",params={"symbol":series.source_series_key,
            "start_date":start_date.isoformat() if start_date else None,"end_date":end_date.isoformat() if end_date else None},
            headers={"Authorization":f"Bearer {token}"},timeout=self.timeout_seconds)
        if response.status_code>=400: raise ConnectorResponseError(f"Cboe contracted endpoint returned HTTP {response.status_code}.")
        output=[]
        for row in csv.DictReader(io.StringIO(response.text)):
            day=date.fromisoformat(row["date"][:10]); value=self.decimal_value(row.get("value") or row.get("close"))
            if value is not None: output.append(SourceObservation(period_start=day,value=value,source_value_text=str(row.get("value") or row.get("close")),temporal_availability_basis="OBSERVATION_DATE_ONLY",unit=series.native_unit,raw_payload=row))
        return output
