from __future__ import annotations

"""
Trading Truth Layer (TTL) — MotiveWave Provider Reporting Adapter.

This adapter owns MotiveWave reporting capability declarations and the
provider-specific mapping/preparation needed by the shared Provider Reporting
Engine. Acquisition itself is delegated to motivewave_report_source.py so the
source boundary remains explicit and testable.

Official MotiveWave documentation distinguishes:
- the Account page: account information, active/filled orders, positions and
  historical trades;
- the Trade Report: performance analysis with Metrics, Reports, Periods,
  Trades and Executions;
- Trade History / Executions export to CSV.

The adapter deliberately does not invent a broker statement format that
MotiveWave's public documentation does not expose as a generic portal/API.
"""

import re
from datetime import datetime
from typing import Any

from ..base_adapter import BaseProviderReportAdapter
from ...models import (
    AcquisitionImplementationStatus,
    AcquisitionMethod,
    AcquisitionSupport,
    ArtifactFormat,
    AuthenticationMethod,
    EvidenceClass,
    ParsedReport,
    ReportDefinition,
    ReportingCapability,
)


_RUNTIME_SUPPORT = (
    AcquisitionSupport(
        method=AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,
        status=AcquisitionImplementationStatus.CONNECTION_DEPENDENT,
        source_kind="AUTHENTICATED_MOTIVEWAVE_REPORTING_SOURCE",
        source_authority="PROVIDER_PLATFORM_ACCOUNT_DATA",
        provider_generated_artifact=False,
        required_connection_fields=("existing_provider_connection",),
        description=(
            "Acquire provider-native MotiveWave account/trade surfaces through "
            "the existing authenticated MotiveWave bridge. The reporting source "
            "does not call the Desktop adapter's acquire() method."
        ),
    ),
)

_MANUAL_SUPPORT = (
    AcquisitionSupport(
        method=AcquisitionMethod.MANUAL_UPLOAD,
        status=AcquisitionImplementationStatus.PORTAL_ONLY,
        source_kind="PROVIDER_ISSUED_ARTIFACT_UPLOAD",
        source_authority="PROVIDER_REPORT",
        provider_generated_artifact=True,
        required_connection_fields=(),
        description=(
            "Accept a MotiveWave-generated Trade History or report artifact "
            "supplied by the user. MotiveWave documents Trade History export "
            "to CSV; other report formats are accepted only when the user's "
            "MotiveWave build actually produces them."
        ),
    ),
)


class MotiveWaveReportAdapter(BaseProviderReportAdapter):
    provider_id = "motivewave"
    provider_name = "MotiveWave"
    provider_aliases = ("MotiveWave", "motivewave")
    platform_kind = "PLATFORM"

    reports = (
        ReportDefinition(
            report_id="motivewave_trade_report",
            display_name="MotiveWave Trade Report Core",
            status="CORE",
            formats=(
                ArtifactFormat.JSON,
                ArtifactFormat.PDF,
                ArtifactFormat.HTML,
                ArtifactFormat.CSV,
                ArtifactFormat.XLSX,
            ),
            acquisition_methods=(
                AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,
                AcquisitionMethod.MANUAL_UPLOAD,
            ),
            evidence_types=("TRADE", "EXECUTION", "CUSTOM"),
            evidence_classes=(EvidenceClass.PROVIDER_DERIVED,),
            source_authority="PLATFORM_TRADE_REPORT",
            description=(
                "MotiveWave Trade Report is a platform-derived performance "
                "surface. Official documentation exposes Metrics, Reports, "
                "Periods, Trades and Executions. Runtime acquisition exposes "
                "native trade/execution data; TTL does not reconstruct "
                "undocumented performance metrics."
            ),
            historical=True,
            machine_readable=True,
            acquisition_support=_RUNTIME_SUPPORT + _MANUAL_SUPPORT,
        ),
        ReportDefinition(
            report_id="motivewave_account_data",
            display_name="MotiveWave Account / Orders / Positions / Executions",
            status="CORE",
            formats=(
                ArtifactFormat.JSON,
                ArtifactFormat.CSV,
                ArtifactFormat.XLSX,
                ArtifactFormat.PDF,
                ArtifactFormat.HTML,
            ),
            acquisition_methods=(
                AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,
                AcquisitionMethod.MANUAL_UPLOAD,
            ),
            evidence_types=(
                "ACCOUNT",
                "BALANCE",
                "EQUITY",
                "MARGIN",
                "ORDER",
                "POSITION",
                "EXECUTION",
                "TRADE",
            ),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_PLATFORM_ACCOUNT_DATA",
            description=(
                "MotiveWave account surface covering account information, "
                "financial state, active/filled orders, positions and "
                "historical trade/execution surfaces exposed by the "
                "authenticated provider bridge."
            ),
            historical=True,
            machine_readable=True,
            acquisition_support=_RUNTIME_SUPPORT + _MANUAL_SUPPORT,
        ),
    )

    capability = ReportingCapability(
        provider_id="motivewave",
        provider_name="MotiveWave",
        platform_kind="PLATFORM",
        acquisition_methods=(
            AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,
            AcquisitionMethod.MANUAL_UPLOAD,
        ),
        authentication_methods=(AuthenticationMethod.NONE,),
        report_ids=tuple(report.report_id for report in reports),
        provider_aliases=("MotiveWave", "motivewave"),
        read_only=True,
        requires_existing_provider_connection=True,
        description=(
            "MotiveWave Provider Reporting uses the existing authenticated "
            "bridge for native account/trade surfaces and preserves explicit "
            "provider-issued artifacts supplied by the user."
        ),
    )

    def report_evidence_map(
        self,
        report_id: str,
    ) -> dict[str, tuple[str, ...]]:
        maps = {
            "motivewave_trade_report": {
                "account": ("ACCOUNT",),
                "trade": ("TRADE",),
                "trades": ("TRADE",),
                "execution": ("EXECUTION",),
                "executions": ("EXECUTION",),
                "report_metric": ("CUSTOM",),
                "metric": ("CUSTOM",),
                "performance": ("CUSTOM",),
                "statistics": ("CUSTOM",),
                "period": ("CUSTOM",),
                "report": ("CUSTOM",),
            },
            "motivewave_account_data": {
                "account": ("ACCOUNT",),
                "balance": ("BALANCE",),
                "equity": ("EQUITY",),
                "margin": ("MARGIN",),
                "order": ("ORDER",),
                "orders": ("ORDER",),
                "position": ("POSITION",),
                "positions": ("POSITION",),
                "execution": ("EXECUTION",),
                "executions": ("EXECUTION",),
                "trade": ("TRADE",),
                "trades": ("TRADE",),
            },
        }
        return maps.get(report_id, {})

    def prepare_parsed_report(
        self,
        parsed: ParsedReport,
        *,
        artifact=None,
        definition=None,
    ) -> ParsedReport:
        """
        Normalize MotiveWave structured/report rows without changing the
        provider-native values.

        The common JSON parser already expands runtime payload collections.
        The MotiveWave-specific preparation here mainly:
          * canonicalizes common camelCase/label aliases;
          * splits a financial snapshot into dedicated BALANCE/EQUITY/MARGIN
            rows when those provider-native values are explicitly present;
          * preserves the original row payload in provider_snapshot fields;
          * recognizes common Trade Report metric labels when a structured
            export presents them as label/value rows.

        No metric is calculated here.
        """
        rows: list[dict[str, Any]] = []

        for original in parsed.rows:
            row = dict(original or {})
            self._canonicalize_row(row)

            record_type = str(
                row.get("record_type")
                or row.get("evidence_type")
                or ""
            ).strip().upper()

            if record_type == "FINANCIAL_SNAPSHOT":
                split_rows = self._split_financial_snapshot(row)
                if split_rows:
                    rows.extend(split_rows)
                    continue

            metric_row = self._normalize_trade_report_metric_row(row)
            if metric_row is not None:
                rows.append(metric_row)
                continue

            rows.append(row)

        columns = tuple(
            sorted(
                {
                    key
                    for row in rows
                    for key in row.keys()
                }
            )
        )

        return ParsedReport(
            artifact_id=parsed.artifact_id,
            provider_id=parsed.provider_id,
            report_id=parsed.report_id,
            mime_type=parsed.mime_type,
            columns=columns,
            rows=rows,
            metadata=dict(parsed.metadata or {}),
        )

    @staticmethod
    def _canonicalize_row(row: dict[str, Any]) -> None:
        aliases = {
            "accountid": "account_id",
            "account_id": "account_id",
            "accountname": "account_name",
            "account_name": "account_name",
            "symbol": "symbol",
            "instrument": "instrument",
            "orderid": "order_id",
            "order_id": "order_id",
            "executionid": "execution_id",
            "execution_id": "execution_id",
            "tradeid": "trade_id",
            "trade_id": "trade_id",
            "avgprice": "average_price",
            "averageprice": "average_price",
            "average_price": "average_price",
            "entryprice": "entry_price",
            "entry_price": "entry_price",
            "exitprice": "exit_price",
            "exit_price": "exit_price",
            "quantity": "quantity",
            "qty": "quantity",
            "filled": "filled_quantity",
            "filledquantity": "filled_quantity",
            "filled_quantity": "filled_quantity",
            "action": "side",
            "side": "side",
            "orderaction": "side",
            "order_action": "side",
            "time": "timestamp",
            "timestamp": "timestamp",
            "datetime": "timestamp",
            "date_time": "timestamp",
            "entrytime": "entry_time",
            "entry_time": "entry_time",
            "exittime": "exit_time",
            "exit_time": "exit_time",
            "profit": "profit",
            "pnl": "profit",
            "netpnl": "net_pnl",
            "net_pnl": "net_pnl",
            "commission": "commission",
        }

        for key in tuple(row.keys()):
            normalized = re.sub(
                r"[^a-z0-9]+",
                "_",
                str(key).strip().lower(),
            ).strip("_")
            canonical = aliases.get(normalized)
            if canonical and canonical not in row:
                row[canonical] = row[key]

        row.setdefault(
            "provider_native_row",
            True,
        )

    @staticmethod
    def _split_financial_snapshot(
        row: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """
        Split an explicit provider financial snapshot into at most one
        BALANCE, one EQUITY and one MARGIN row.

        No missing value is converted to zero and no metric is derived from a
        different financial field.
        """
        result: list[dict[str, Any]] = []

        if row.get("balance") not in (None, "") or row.get("cash") not in (None, ""):
            balance_row = dict(row)
            balance_row["record_type"] = "BALANCE"
            balance_row["evidence_type"] = "BALANCE"
            balance_row["provider_snapshot"] = dict(row)
            result.append(balance_row)

        if row.get("equity") not in (None, ""):
            equity_row = dict(row)
            equity_row["record_type"] = "EQUITY"
            equity_row["evidence_type"] = "EQUITY"
            equity_row["provider_snapshot"] = dict(row)
            result.append(equity_row)

        margin_fields = (
            "margin",
            "used_margin",
            "free_margin",
            "margin_level",
            "initial_margin",
            "maintenance_margin",
            "position_margin",
            "intraday_margin",
            "buying_power",
            "excess_initial_margin",
            "excess_maintenance_margin",
        )
        if any(row.get(name) not in (None, "") for name in margin_fields):
            margin_row = dict(row)
            margin_row["record_type"] = "MARGIN"
            margin_row["evidence_type"] = "MARGIN"
            margin_row["provider_snapshot"] = dict(row)
            result.append(margin_row)

        return result

    @staticmethod
    def _normalize_trade_report_metric_row(
        row: dict[str, Any],
    ) -> dict[str, Any] | None:
        record_type = str(
            row.get("record_type")
            or row.get("evidence_type")
            or ""
        ).strip().lower()

        if record_type not in {
            "table_row",
            "html_key_value",
            "metric",
            "report_metric",
            "period",
        }:
            return None

        label = (
            row.get("metric_name")
            or row.get("metric")
            or row.get("field")
            or row.get("label")
        )
        value = row.get("value")

        if label in (None, "") or value in (None, ""):
            return None

        key = _normalize_metric_name(str(label))
        if not key:
            return None

        normalized = dict(row)
        normalized["record_type"] = "CUSTOM"
        normalized["evidence_type"] = "CUSTOM"
        normalized["metric_name"] = key
        normalized["metric_value"] = _coerce_metric_value(value)
        normalized["provider_metric_label"] = str(label)

        return normalized

    def acquire_direct(self, *, request, connection, report):
        from .motivewave_report_source import MotiveWaveReportSource

        source = MotiveWaveReportSource.from_connection(connection)
        return source.acquire(
            request=request,
            report=report,
        )


def _normalize_metric_name(value: str) -> str:
    return re.sub(
        r"[^a-z0-9]+",
        "_",
        value.strip().lower(),
    ).strip("_")


def _coerce_metric_value(value: Any) -> Any:
    if isinstance(value, (int, float)):
        return value

    text = str(value).strip()
    if not text:
        return value

    cleaned = (
        text.replace(",", "")
        .replace("$", "")
        .replace("%", "")
    )

    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]

    try:
        return float(cleaned)
    except ValueError:
        return value


def _dedupe_split_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    result: list[dict[str, Any]] = []

    for row in rows:
        key = (
            str(row.get("record_type") or ""),
            str(
                row.get(
                    "balance",
                    row.get(
                        "cash",
                        row.get(
                            "equity",
                            row.get(
                                "margin",
                                row.get(
                                    "used_margin",
                                    row.get(
                                        "free_margin",
                                        row.get("margin_level"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(row)

    return result
