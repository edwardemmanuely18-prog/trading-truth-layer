from __future__ import annotations

"""cTrader Provider Reporting adapter.

Provider-specific semantics live here; parsing, mapping, normalization,
validation, UEA transport and registry persistence remain shared.
"""

from typing import Any

from ..base_adapter import BaseProviderReportAdapter
from ...models import (
    AcquisitionImplementationStatus,
    AcquisitionMethod,
    AcquisitionSupport,
    ArtifactFormat,
    AuthenticationMethod,
    EvidenceClass,
    ReportDefinition,
    ReportingCapability,
)
from .ctrader_report_source import CTraderReportSource


class CTraderReportAdapter(BaseProviderReportAdapter):
    provider_id = "ctrader"
    provider_name = "cTrader"
    provider_aliases = ("cTrader", "ctrader", "c trader")
    platform_kind = "PLATFORM"

    reports = (
        ReportDefinition(
            report_id="ctrader_account_statement",
            display_name="cTrader Account Statement Core",
            status="CORE",
            formats=(ArtifactFormat.JSON, ArtifactFormat.HTML, ArtifactFormat.CSV, ArtifactFormat.XLSX, ArtifactFormat.PDF),
            acquisition_methods=(AcquisitionMethod.OAUTH_REPORTING_API, AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("ACCOUNT", "BALANCE", "EQUITY", "MARGIN", "DEPOSIT", "WITHDRAWAL", "DEAL", "ORDER", "POSITION"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Authenticated cTrader Open API account source data plus the official cTrader statement export surface. "
                "The API path is provider-controlled source data, not a reconstructed document."
            ),
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.OAUTH_REPORTING_API,
                    status=AcquisitionImplementationStatus.OPERATIONAL,
                    source_kind="AUTHENTICATED_PROVIDER_REPORTING_API",
                    source_authority="PROVIDER_API_SOURCE",
                    provider_generated_artifact=False,
                    required_connection_fields=("client_id", "client_secret", "access_token", "account_id"),
                    description="Acquire authenticated account, financial, deal, order, position and cash-flow data directly from cTrader Open API.",
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.PORTAL_EXPORT,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind="PROVIDER_PORTAL_EXPORT",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description="Acquire the provider-generated cTrader statement through the cTrader client and save it as CSV/XLSX/HTML/PDF.",
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.MANUAL_UPLOAD,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind="PROVIDER_ISSUED_ARTIFACT_UPLOAD",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description="Accept a provider-issued cTrader statement artifact supplied by the user.",
                ),
            ),
        ),
        ReportDefinition(
            report_id="ctrader_deal_history",
            display_name="cTrader Deal / Execution History Core",
            status="CORE",
            formats=(ArtifactFormat.JSON, ArtifactFormat.CSV, ArtifactFormat.XLSX, ArtifactFormat.HTML),
            acquisition_methods=(AcquisitionMethod.OAUTH_REPORTING_API, AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("DEAL", "TRADE", "EXECUTION"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description="Authenticated cTrader historical deal/execution source data.",
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.OAUTH_REPORTING_API,
                    status=AcquisitionImplementationStatus.OPERATIONAL,
                    source_kind="AUTHENTICATED_PROVIDER_REPORTING_API",
                    source_authority="PROVIDER_API_SOURCE",
                    provider_generated_artifact=False,
                    required_connection_fields=("client_id", "client_secret", "access_token", "account_id"),
                    description="Retrieve historical deals directly with ProtoOADealListReq through authenticated Open API.",
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.PORTAL_EXPORT,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind="PROVIDER_PORTAL_EXPORT",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.MANUAL_UPLOAD,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind="PROVIDER_ISSUED_ARTIFACT_UPLOAD",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                ),
            ),
        ),
        ReportDefinition(
            report_id="ctrader_order_history",
            display_name="cTrader Order History Core",
            status="CORE",
            formats=(ArtifactFormat.JSON, ArtifactFormat.CSV, ArtifactFormat.XLSX, ArtifactFormat.HTML),
            acquisition_methods=(AcquisitionMethod.OAUTH_REPORTING_API, AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("ORDER",),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description="Authenticated cTrader historical order source data.",
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.OAUTH_REPORTING_API,
                    status=AcquisitionImplementationStatus.OPERATIONAL,
                    source_kind="AUTHENTICATED_PROVIDER_REPORTING_API",
                    source_authority="PROVIDER_API_SOURCE",
                    provider_generated_artifact=False,
                    required_connection_fields=("client_id", "client_secret", "access_token", "account_id"),
                ),
            ),
        ),
        ReportDefinition(
            report_id="ctrader_transactions",
            display_name="cTrader Deposits and Withdrawals Core",
            status="CORE",
            formats=(ArtifactFormat.JSON, ArtifactFormat.CSV, ArtifactFormat.XLSX, ArtifactFormat.HTML),
            acquisition_methods=(AcquisitionMethod.OAUTH_REPORTING_API, AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("DEPOSIT", "WITHDRAWAL"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description="Authenticated cTrader cash-flow history; withdrawals are never synthesized when absent.",
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.OAUTH_REPORTING_API,
                    status=AcquisitionImplementationStatus.OPERATIONAL,
                    source_kind="AUTHENTICATED_PROVIDER_REPORTING_API",
                    source_authority="PROVIDER_API_SOURCE",
                    provider_generated_artifact=False,
                    required_connection_fields=("client_id", "client_secret", "access_token", "account_id"),
                ),
            ),
        ),
        ReportDefinition(
            report_id="ctrader_account_balance",
            display_name="cTrader Account / Balance Snapshot",
            status="CORE",
            formats=(ArtifactFormat.JSON, ArtifactFormat.CSV, ArtifactFormat.XLSX, ArtifactFormat.HTML),
            acquisition_methods=(AcquisitionMethod.OAUTH_REPORTING_API, AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("ACCOUNT", "BALANCE", "EQUITY", "MARGIN"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description="Authenticated cTrader account and financial snapshot.",
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.OAUTH_REPORTING_API,
                    status=AcquisitionImplementationStatus.OPERATIONAL,
                    source_kind="AUTHENTICATED_PROVIDER_REPORTING_API",
                    source_authority="PROVIDER_API_SOURCE",
                    provider_generated_artifact=False,
                    required_connection_fields=("client_id", "client_secret", "access_token", "account_id"),
                ),
            ),
        ),
        ReportDefinition(
            report_id="ctrader_open_positions",
            display_name="cTrader Open Positions Snapshot",
            status="CORE",
            formats=(ArtifactFormat.JSON, ArtifactFormat.CSV, ArtifactFormat.XLSX, ArtifactFormat.HTML),
            acquisition_methods=(AcquisitionMethod.OAUTH_REPORTING_API, AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("POSITION",),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description="Authenticated current cTrader open-position source data.",
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.OAUTH_REPORTING_API,
                    status=AcquisitionImplementationStatus.OPERATIONAL,
                    source_kind="AUTHENTICATED_PROVIDER_REPORTING_API",
                    source_authority="PROVIDER_API_SOURCE",
                    provider_generated_artifact=False,
                    required_connection_fields=("client_id", "client_secret", "access_token", "account_id"),
                ),
            ),
        ),
        ReportDefinition(
            report_id="ctrader_analyze_performance",
            display_name="cTrader Analyze Performance Supplementary",
            status="SUPPLEMENTARY",
            formats=(ArtifactFormat.HTML, ArtifactFormat.CSV, ArtifactFormat.XLSX),
            acquisition_methods=(AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("CUSTOM",),
            evidence_classes=(EvidenceClass.PROVIDER_DERIVED,),
            source_authority="PROVIDER_REPORT",
            description="Provider-calculated Analyze/performance metrics; not raw source records.",
            acquisition_support=(),
        ),
    )

    capability = ReportingCapability(
        provider_id="ctrader",
        provider_name="cTrader",
        platform_kind="PLATFORM",
        acquisition_methods=(AcquisitionMethod.OAUTH_REPORTING_API, AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
        authentication_methods=(AuthenticationMethod.OAUTH,),
        report_ids=tuple(report.report_id for report in reports),
        provider_aliases=("cTrader", "ctrader", "c trader"),
        read_only=True,
        requires_existing_provider_connection=True,
        description="cTrader authenticated reporting source plus provider-generated statement exports.",
    )

    def report_evidence_map(self, report_id: str) -> dict[str, tuple[str, ...]]:
        return {
            "account": ("ACCOUNT",),
            "balance": ("BALANCE",),
            "equity": ("EQUITY",),
            "margin": ("MARGIN",),
            "deal": ("DEAL",),
            "execution": ("EXECUTION",),
            "trade": ("TRADE",),
            "order": ("ORDER",),
            "position": ("POSITION",),
            "deposit": ("DEPOSIT",),
            "withdrawal": ("WITHDRAWAL",),
            "cash_flow": ("CUSTOM",),
            "statement": ("ACCOUNT", "BALANCE"),
            "performance": ("CUSTOM",),
            "analysis": ("CUSTOM",),
        }

    def prepare_parsed_report(self, parsed, *, artifact, definition):
        """Preserve typed cTrader rows and promote account context to package metadata."""
        rows = [dict(row or {}) for row in parsed.rows]
        typed = [row for row in rows if row.get("evidence_type")]
        if typed:
            parsed.rows = typed
            parsed.columns = tuple(sorted({key for row in typed for key in row.keys()}))

            account_row = next(
                (
                    row
                    for row in typed
                    if str(row.get("evidence_type", "")).upper() == "ACCOUNT"
                ),
                None,
            )
            if account_row:
                # Provider metadata is consumed by the shared RawMetadata builder.
                # The cTrader rows are already the authoritative authenticated source,
                # so promote only values that are actually present on the source row.
                promotions = {
                    "provider_account_id": account_row.get("account_id"),
                    "account_id": account_row.get("account_id"),
                    "account_number": account_row.get("account_number") or account_row.get("trader_login"),
                    "broker_account_name": account_row.get("account_name"),
                    "broker_account_type": account_row.get("account_type"),
                    "account_currency": account_row.get("account_currency") or account_row.get("currency"),
                    "currency": account_row.get("currency") or account_row.get("account_currency"),
                    "environment": account_row.get("environment"),
                    "account_state": account_row.get("account_state") or account_row.get("environment"),
                    "broker_company": account_row.get("broker_company") or account_row.get("broker"),
                    "broker_server": account_row.get("broker_server") or account_row.get("server_name"),
                    "server_name": account_row.get("server_name") or account_row.get("broker_server"),
                    "leverage": account_row.get("leverage"),
                    "max_leverage": account_row.get("max_leverage"),
                    "account_type": account_row.get("account_type"),
                    "access_rights": account_row.get("access_rights"),
                    "deposit_asset_id": account_row.get("deposit_asset_id"),
                    "margin_calculation_type": account_row.get("margin_calculation_type"),
                    "margin_calculation_type_code": account_row.get("margin_calculation_type_code"),
                    "source": account_row.get("source"),
                    "provenance_level": account_row.get("provenance_level", "PROVIDER_SOURCE"),
                }
                for key, value in promotions.items():
                    if value not in (None, ""):
                        parsed.metadata[key] = value

        return parsed

    def acquire_direct(self, *, request, connection, report):
        source = CTraderReportSource.from_connection(connection)
        payload = source.acquire(
            report_id=request.report_id,
            period_start=request.period_start,
            period_end=request.period_end,
        )

        from ...direct_account_sources import extract_account_id, report_artifact_from_payload

        configured_account = extract_account_id(connection, request)
        if not isinstance(payload, list):
            raise ValueError("cTrader reporting source returned an invalid typed-row payload.")
        account_rows = [
            row for row in payload
            if isinstance(row, dict) and str(row.get("evidence_type", "")).upper() == "ACCOUNT"
        ]
        if not account_rows:
            raise ValueError("cTrader reporting source returned no ACCOUNT evidence row.")
        actual_account = str(account_rows[0].get("account_id") or "")
        if not actual_account:
            raise ValueError("cTrader reporting ACCOUNT evidence has no authenticated account_id.")
        if configured_account and str(configured_account) != actual_account:
            raise ValueError(
                f"cTrader authenticated account mismatch: requested account={configured_account}, "
                f"authenticated API account={actual_account}"
            )

        return report_artifact_from_payload(
            request=request,
            payload=payload,
            provider_account_id=actual_account,
            source_kind="AUTHENTICATED_PROVIDER_REPORTING_API",
            source_authority="PROVIDER_API_SOURCE",
            endpoint=(
                "demo.ctraderapi.com:5035"
                if source._environment() == "demo"
                else "live.ctraderapi.com:5035"
            ),
            metadata={
                "adapter_provider": self.provider_id,
                "report_is_provider_generated_document": False,
                "report_representation": "authenticated_provider_open_api_source_data",
                "provider_environment": source._environment(),
                "account_id_verified": True,
            },
        )
