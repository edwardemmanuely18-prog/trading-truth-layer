from datetime import date
from typing import Any
from .base import MarketDataConnector, SourceObservation, ConnectorResponseError

class EIAConnector(MarketDataConnector):
    source_code="EIA"
    base="https://api.eia.gov/v2"
    def fetch_series(self, series: Any, *, start_date: date | None, end_date: date | None) -> list[SourceObservation]:
        api_key=self.require_env("EIA_API_KEY")
        config=dict(series.series_metadata or {})
        route=config.get("api_route")
        if not route: raise ConnectorResponseError("EIA series metadata requires api_route for the dataset-specific API v2 route.")
        route=route.strip("/")
        offset=0; length=min(int(config.get("page_length", 5000)),5000); output=[]
        while True:
            params={"api_key":api_key,"frequency":config.get("frequency",series.frequency or "daily"),"data[0]":config.get("data_field","value"),
                "sort[0][column]":config.get("sort_column","period"),"sort[0][direction]":config.get("sort_direction","asc"),"offset":offset,"length":length}
            if start_date: params["start"]=start_date.isoformat()
            if end_date: params["end"]=end_date.isoformat()
            for facet, values in config.get("facets",{}).items():
                params[f"facets[{facet}][]"] = list(values)
            data=self.get_json(f"{self.base}/{route}/data/",params=params)
            response=data.get("response",{})
            rows=response.get("data",[])
            if not isinstance(rows,list): raise ConnectorResponseError("EIA response omitted response.data list.")
            for row in rows:
                period=str(row.get("period",""))
                try: day=date.fromisoformat(period[:10]) if len(period)>=10 else date(int(period[:4]),int(period[5:7]) if len(period)>=7 else 1,1)
                except Exception: continue
                value=self.decimal_value(row.get(config.get("data_field","value")))
                if value is None: continue
                output.append(SourceObservation(period_start=day,value=value,source_value_text=str(row.get(config.get("data_field","value"))),temporal_availability_basis="UNKNOWN",unit=series.native_unit,
                    raw_payload=row,source_release_key=f"eia:{route}:{series.source_series_key}:{period}"))
            total=int(response.get("total",len(rows)) or len(rows))
            offset += len(rows)
            if not rows or offset>=total or len(rows)<length: break
            if offset>250000: raise ConnectorResponseError("EIA pagination safety ceiling exceeded; narrow the requested date window or dataset facets.")
        return output
