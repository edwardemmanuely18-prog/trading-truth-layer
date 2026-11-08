from __future__ import annotations

import re
from calendar import monthrange
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from .base import MarketDataConnector, SourceObservation, ConnectorResponseError


class BEAConnector(MarketDataConnector):
    source_code = "BEA"
    endpoint = "https://apps.bea.gov/api/data/"

    @staticmethod
    def _parse_period(time_period: str) -> tuple[date, date] | None:
        """Convert BEA NIPA time labels into inclusive observation-period bounds."""
        value = str(time_period or "").strip().upper()

        annual = re.fullmatch(r"(\d{4})", value)
        if annual:
            year = int(annual.group(1))
            return date(year, 1, 1), date(year, 12, 31)

        quarterly = re.fullmatch(r"(\d{4})Q([1-4])", value)
        if quarterly:
            year = int(quarterly.group(1))
            quarter = int(quarterly.group(2))
            month = (quarter - 1) * 3 + 1
            end_month = month + 2
            return date(year, month, 1), date(year, end_month, monthrange(year, end_month)[1])

        monthly = re.fullmatch(r"(\d{4})M(1[0-2]|[1-9])", value)
        if monthly:
            year = int(monthly.group(1))
            month = int(monthly.group(2))
            return date(year, month, 1), date(year, month, monthrange(year, month)[1])

        return None

    @staticmethod
    def _line_matches(actual: Any, expected: Any) -> bool:
        """Compare BEA LineNumber values without assuming string formatting."""
        actual_text = str(actual or "").strip()
        expected_text = str(expected or "").strip()
        if not actual_text or not expected_text:
            return False
        if actual_text == expected_text:
            return True
        try:
            return Decimal(actual_text) == Decimal(expected_text)
        except (InvalidOperation, ValueError):
            return False

    def fetch_series(
        self,
        series: Any,
        *,
        start_date: date | None,
        end_date: date | None,
    ) -> list[SourceObservation]:
        config = dict(series.series_metadata or {})
        dataset_name = str(config.get("datasetname") or "").strip()
        table_name = str(config.get("table_name") or "").strip()
        line_code = str(config.get("line_code") or "").strip()

        required = {
            "datasetname": dataset_name,
            "table_name": table_name,
            "line_code": line_code,
        }
        missing = [key for key, value in required.items() if not value]
        if missing:
            raise ConnectorResponseError(
                f"BEA series metadata is missing: {', '.join(missing)}"
            )

        params: dict[str, Any] = {
            "UserID": self.require_env("BEA_API_KEY"),
            "method": "GetData",
            "ResultFormat": "JSON",
            "DataSetName": dataset_name,
            "TableName": table_name,
        }

        if start_date or end_date:
            first_year = start_date.year if start_date else end_date.year
            last_year = end_date.year if end_date else date.today().year
            params["Year"] = ",".join(str(year) for year in range(first_year, last_year + 1))
        else:
            params["Year"] = "ALL"

        configured_parameters = dict(config.get("parameters") or {})
        params.update(configured_parameters)

        is_nipa = dataset_name.casefold() == "nipa"
        if is_nipa:
            # BEA's NIPA GetData contract accepts TableName, Frequency and Year.
            # It returns all table rows with LineNumber/SeriesCode; LineCode is
            # not a NIPA request parameter and must be applied to the response.
            params.pop("LineCode", None)
        else:
            # Other BEA datasets can expose LineCode as a request parameter.
            params["LineCode"] = line_code

        data = self.get_json(self.endpoint, params=params)
        bea = data.get("BEAAPI", {}) if isinstance(data, dict) else {}
        results = bea.get("Results", {}) if isinstance(bea, dict) else {}
        if not isinstance(results, dict):
            raise ConnectorResponseError("BEA returned an invalid Results structure.")
        if results.get("Error"):
            error = results["Error"]
            if isinstance(error, dict):
                description = error.get("APIErrorDescription") or error.get("APIErrorCode") or "Unknown BEA API error"
            else:
                description = str(error)
            raise ConnectorResponseError(f"BEA API error: {description}")

        rows = results.get("Data", [])
        if not isinstance(rows, list):
            raise ConnectorResponseError("BEA returned an invalid Data collection.")

        output: list[SourceObservation] = []
        for row in rows:
            if not isinstance(row, dict):
                continue

            # NIPA returns every line in the selected table. Keep only the
            # requested canonical series; never store sibling lines under it.
            if is_nipa and not self._line_matches(row.get("LineNumber"), line_code):
                continue

            time_period = str(row.get("TimePeriod", row.get("Time", ""))).strip()
            period = self._parse_period(time_period)
            if period is None:
                continue
            period_start, period_end = period

            # Acquisition bounds refer to the observation period, not the date
            # BEA released the estimate. Use interval overlap for quarter/month
            # observations rather than comparing only the period start.
            if start_date and period_end < start_date:
                continue
            if end_date and period_start > end_date:
                continue

            value = self.decimal_value(row.get("DataValue"))
            if value is None:
                continue

            output.append(
                SourceObservation(
                    period_start=period_start,
                    period_end=period_end,
                    value=value,
                    source_value_text=str(row.get("DataValue")),
                    # The NIPA payload does not establish the original public
                    # release timestamp for each observation. Do not substitute
                    # the API's UTCProductionTime or retrieval time.
                    temporal_availability_basis="UNKNOWN",
                    unit=series.native_unit,
                    raw_payload=row,
                    source_release_key=(
                        f"bea:{dataset_name}:{table_name}:{line_code}:{time_period}"
                    ),
                )
            )

        return output
