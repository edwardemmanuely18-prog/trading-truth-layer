from __future__ import annotations

import csv
import io
import re
from calendar import monthrange
from datetime import date, timedelta
from typing import Any

from .base import MarketDataConnector, SourceObservation, ConnectorResponseError


_QUARTER_RE = re.compile(r"^(\d{4})-Q([1-4])$", re.IGNORECASE)
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
_WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$", re.IGNORECASE)
_SEMIANNUAL_RE = re.compile(r"^(\d{4})-S([12])$", re.IGNORECASE)


def _frequency_code(series: Any, config: dict[str, Any], row: dict[str, str]) -> str:
    """Resolve the SDMX frequency code, preferring the provider row."""
    raw = (row.get("FREQ") or config.get("frequency_code") or getattr(series, "frequency", "") or "").strip().upper()
    aliases = {
        "DAILY": "D", "BUSINESS_DAILY": "B", "WEEKLY": "W",
        "MONTHLY": "M", "QUARTERLY": "Q", "SEMIANNUAL": "S",
        "HALF_YEARLY": "S", "ANNUAL": "A", "YEARLY": "A",
    }
    return aliases.get(raw, raw)


def _period_bounds(period: str, frequency: str) -> tuple[date, date]:
    """Convert BIS SDMX period tokens to inclusive calendar bounds.

    The original TIME_PERIOD token is retained in raw_payload. For quarterly
    rows, Q1 maps to Jan 1–Mar 31, Q2 to Apr 1–Jun 30, etc.
    """
    token = str(period or "").strip()
    freq = (frequency or "").upper()

    if freq == "Q":
        match = _QUARTER_RE.fullmatch(token)
        if not match:
            raise ValueError(f"Invalid quarterly TIME_PERIOD: {token!r}")
        year, quarter = int(match.group(1)), int(match.group(2))
        first_month = (quarter - 1) * 3 + 1
        last_month = first_month + 2
        return date(year, first_month, 1), date(year, last_month, monthrange(year, last_month)[1])

    if freq == "M":
        match = _MONTH_RE.fullmatch(token)
        if not match:
            raise ValueError(f"Invalid monthly TIME_PERIOD: {token!r}")
        year, month = int(match.group(1)), int(match.group(2))
        return date(year, month, 1), date(year, month, monthrange(year, month)[1])

    if freq in {"A", "Y"}:
        if not re.fullmatch(r"\d{4}", token):
            raise ValueError(f"Invalid annual TIME_PERIOD: {token!r}")
        year = int(token)
        return date(year, 1, 1), date(year, 12, 31)

    if freq == "W":
        match = _WEEK_RE.fullmatch(token)
        if not match:
            raise ValueError(f"Invalid weekly TIME_PERIOD: {token!r}")
        year, week = int(match.group(1)), int(match.group(2))
        start = date.fromisocalendar(year, week, 1)
        return start, start + timedelta(days=6)

    if freq == "S":
        match = _SEMIANNUAL_RE.fullmatch(token)
        if not match:
            raise ValueError(f"Invalid semiannual TIME_PERIOD: {token!r}")
        year, half = int(match.group(1)), int(match.group(2))
        first_month = 1 if half == 1 else 7
        last_month = 6 if half == 1 else 12
        return date(year, first_month, 1), date(year, last_month, monthrange(year, last_month)[1])

    # Daily and business-daily observations use ISO calendar dates.
    try:
        day = date.fromisoformat(token)
    except ValueError as exc:
        raise ValueError(f"Unsupported BIS TIME_PERIOD {token!r} for frequency {freq!r}") from exc
    return day, day


def _format_query_period(value: date, frequency: str) -> str:
    """Format requested date bounds as SDMX periods expected by the dataflow."""
    freq = (frequency or "").upper()
    if freq == "Q":
        quarter = ((value.month - 1) // 3) + 1
        return f"{value.year}-Q{quarter}"
    if freq == "M":
        return value.strftime("%Y-%m")
    if freq in {"A", "Y"}:
        return str(value.year)
    if freq == "W":
        iso = value.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if freq == "S":
        return f"{value.year}-S{1 if value.month <= 6 else 2}"
    return value.isoformat()


class BISConnector(MarketDataConnector):
    source_code = "BIS"
    base = "https://stats.bis.org/api/v2"

    def fetch_series(self, series: Any, *, start_date: date | None, end_date: date | None) -> list[SourceObservation]:
        # Per-call diagnostic; the acquisition service persists this separately from failures.
        self.last_fetch_diagnostic = None
        config = dict(series.series_metadata or {})
        agency = config.get("agency_id")
        flow = config.get("resource_id")
        version = config.get("version", "*")
        key = config.get("sdmx_key", series.source_series_key)
        context = str(config.get("context", "dataflow")).strip("/") or "dataflow"
        if not agency or not flow or not key:
            raise ConnectorResponseError("BIS series metadata requires agency_id, resource_id and sdmx_key.")

        configured_frequency = _frequency_code(series, config, {})
        params: dict[str, str] = {}
        if start_date:
            params["startPeriod"] = _format_query_period(start_date, configured_frequency)
        if end_date:
            params["endPeriod"] = _format_query_period(end_date, configured_frequency)
        # BIS API v2 defaults to SDMX-XML even when Accept: text/csv is sent.
        # Request CSV explicitly because this connector parses the CSV columnar
        # representation (TIME_PERIOD, OBS_VALUE, and source attributes).
        params["format"] = "csv"

        # BIS API v2 dataflow query shape: /data/dataflow/{agency}/{flow}/{version}/{key}
        url = f"{self.base}/data/{context}/{agency}/{flow}/{version}/{key}"
        response = self.session.get(
            url,
            params=params,
            headers={"Accept": "text/csv"},
            timeout=self.timeout_seconds,
        )
        used_unfiltered_fallback = False
        if response.status_code == 404 and (start_date is not None or end_date is not None):
            # BIS can answer a valid but empty time-filtered SDMX query with HTTP 404.
            # Confirm the series/dataflow without time bounds before interpreting this as
            # an empty window. If that request also fails, preserve a genuine connector error.
            fallback_response = self.session.get(
                url,
                params={"format": "csv"},
                headers={"Accept": "text/csv"},
                timeout=self.timeout_seconds,
            )
            if fallback_response.status_code >= 400:
                raise ConnectorResponseError(
                    f"BIS returned HTTP 404 for the requested period, and the unfiltered series verification "
                    f"returned HTTP {fallback_response.status_code}. Verify the configured dataflow and series key."
                )
            response = fallback_response
            used_unfiltered_fallback = True
        elif response.status_code >= 400:
            raise ConnectorResponseError(f"BIS returned HTTP {response.status_code}.")

        if response.text.lstrip().startswith("{"):
            raise ConnectorResponseError("BIS returned structured SDMX JSON; this connector requires the configured CSV response format.")

        output: list[SourceObservation] = []
        provider_periods: list[str] = []
        reader = csv.DictReader(io.StringIO(response.text.lstrip("\ufeff")))
        required_columns = {"TIME_PERIOD", "OBS_VALUE"}
        if not reader.fieldnames or not required_columns.issubset(set(reader.fieldnames)):
            raise ConnectorResponseError("BIS CSV response is missing TIME_PERIOD or OBS_VALUE columns.")

        for row in reader:
            period = (row.get("TIME_PERIOD") or "").strip()
            if not period:
                continue
            provider_periods.append(period)
            value_text = row.get("OBS_VALUE")
            value = self.decimal_value(value_text)
            if value is None:
                # BIS may publish blank/suppressed values; preserve no fabricated numeric observation.
                continue

            frequency = _frequency_code(series, config, row)
            try:
                period_start, period_end = _period_bounds(period, frequency)
            except ValueError as exc:
                raise ConnectorResponseError(str(exc)) from exc

            # Retain only periods overlapping the requested inclusive date window.
            if start_date and period_end < start_date:
                continue
            if end_date and period_start > end_date:
                continue

            # BIS SDMX CSV response for this series contains observation/status attributes,
            # but no verified publication timestamp. Do not treat retrieval or last-update
            # metadata as the release time of each observation.
            output.append(
                SourceObservation(
                    period_start=period_start,
                    period_end=period_end,
                    value=value,
                    source_value_text=str(value_text),
                    temporal_availability_basis="UNKNOWN",
                    unit=series.native_unit,
                    raw_payload=row,
                    source_release_key=f"bis:{flow}:{key}:{period}",
                )
            )

        if used_unfiltered_fallback:
            requested_from = _format_query_period(start_date, configured_frequency) if start_date else "series start"
            requested_to = _format_query_period(end_date, configured_frequency) if end_date else "latest available"
            latest_period = max(provider_periods) if provider_periods else None
            if output:
                self.last_fetch_diagnostic = {
                    "code": "BIS_FILTERED_QUERY_RECOVERED",
                    "message": (
                        "The BIS date-filtered request returned HTTP 404, but the unfiltered series check "
                        f"succeeded and {len(output)} matching observation(s) were recovered for "
                        f"{requested_from} through {requested_to}."
                    ),
                }
            else:
                latest_note = f" Latest period returned by BIS: {latest_period}." if latest_period else " BIS returned no observation periods for this series."
                self.last_fetch_diagnostic = {
                    "code": "BIS_NO_OBSERVATIONS_IN_REQUESTED_WINDOW",
                    "message": (
                        "BIS confirmed that the configured series is available, but no observations fall within "
                        f"the requested window ({requested_from} through {requested_to})."
                        f"{latest_note} No observations were inserted for this run."
                    ),
                }
        return output
