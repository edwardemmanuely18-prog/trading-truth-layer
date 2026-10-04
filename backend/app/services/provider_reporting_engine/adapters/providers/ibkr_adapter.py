from __future__ import annotations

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
    ParsedReport,
)

def _ibkr_environment_from_connection(connection: Any) -> str:
    """Return the canonical ProviderConnection environment as live/demo."""
    value = getattr(connection, "environment", None)
    value = getattr(value, "value", value)
    value = str(value or "").strip().lower()
    if value in {"paper", "sandbox", "development", "demo"}:
        return "demo"
    if value == "live":
        return "live"
    raise ValueError(
        f"IBKR Provider Reporting requires a canonical ProviderConnection environment; got {value!r}."
    )


class IBKRReportAdapter(BaseProviderReportAdapter):
    provider_id = 'interactive_brokers'
    provider_name = 'Interactive Brokers'
    provider_aliases = ('Interactive Brokers', 'IBKR', 'interactive_brokers', 'interactive brokers')
    platform_kind = 'BROKER_CUSTODIAN'

    reports = (
        ReportDefinition(
            report_id='ibkr_activity_statement',
            display_name='IBKR Activity Statement Core',
            status='CORE',
            formats=(ArtifactFormat.PDF, ArtifactFormat.HTML, ArtifactFormat.CSV, ArtifactFormat.XML, ArtifactFormat.XLSX),
            acquisition_methods=(AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD, AcquisitionMethod.SFTP),
            evidence_types=('ACCOUNT', 'BALANCE', 'EQUITY', 'MARGIN', 'POSITION', 'ORDER', 'EXECUTION', 'TRADE', 'DEAL', 'DEPOSIT', 'WITHDRAWAL', 'INSTRUMENT', 'ACTIVITY', 'CASH_FUNDING_TRANSACTION', 'FEE_COMMISSION', 'DIVIDEND_INCOME', 'ADJUSTMENT', 'CUSTOM'),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority='PROVIDER_REPORT',
            description='Primary IBKR Activity Statement.',
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.PORTAL_EXPORT,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind='PROVIDER_PORTAL_EXPORT',
                    source_authority='PROVIDER_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description='Acquire the provider-generated report through the provider portal; user authentication remains with the provider.',
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.MANUAL_UPLOAD,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind='PROVIDER_ISSUED_ARTIFACT_UPLOAD',
                    source_authority='PROVIDER_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description='Accept a provider-issued report artifact supplied by the user.',
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.SFTP,
                    status=AcquisitionImplementationStatus.NOT_IMPLEMENTED,
                    source_kind='IBKR_STATEMENT_DELIVERY',
                    source_authority='PROVIDER_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=('sftp_host', 'remote_directory'),
                    description='SFTP is a declared architecture surface but no transport client is bundled in this adapter yet.',
                ),
            ),
        ),
        ReportDefinition(
            report_id='ibkr_activity_flex_query',
            display_name='IBKR Activity Flex Query Core',
            status='CORE',
            formats=(ArtifactFormat.XML, ArtifactFormat.CSV, ArtifactFormat.TEXT),
            acquisition_methods=(AcquisitionMethod.API_REPORTING, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=('ACCOUNT', 'BALANCE', 'EQUITY', 'MARGIN', 'POSITION', 'ORDER', 'EXECUTION', 'TRADE', 'DEAL', 'DEPOSIT', 'WITHDRAWAL', 'INSTRUMENT', 'ACTIVITY', 'CASH_FUNDING_TRANSACTION', 'FEE_COMMISSION', 'DIVIDEND_INCOME', 'ADJUSTMENT', 'CUSTOM'),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority='PROVIDER_REPORT',
            description='Machine-readable IBKR Activity Flex Query.',
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.API_REPORTING,
                    status=AcquisitionImplementationStatus.OPERATIONAL,
                    source_kind='PROVIDER_FLEX_REPORT',
                    source_authority='BROKER_GENERATED_FLEX_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=('flex_token', 'flex_query_id'),
                    description='Acquire the configured IBKR Flex Query directly from the existing secure provider connection.',
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.MANUAL_UPLOAD,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind='PROVIDER_ISSUED_ARTIFACT_UPLOAD',
                    source_authority='PROVIDER_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description='Accept a provider-issued report artifact supplied by the user.',
                ),
            ),
        ),
        ReportDefinition(
            report_id='ibkr_trade_confirmation',
            display_name='IBKR Trade Confirmation Report Core',
            status='CORE',
            formats=(ArtifactFormat.PDF, ArtifactFormat.CSV, ArtifactFormat.XML),
            acquisition_methods=(AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=('TRADE', 'EXECUTION', 'CUSTOM'),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority='PROVIDER_REPORT',
            description='IBKR Trade Confirmation report.',
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.PORTAL_EXPORT,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind='PROVIDER_PORTAL_EXPORT',
                    source_authority='PROVIDER_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description='Acquire the provider-generated report through the provider portal; user authentication remains with the provider.',
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.MANUAL_UPLOAD,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind='PROVIDER_ISSUED_ARTIFACT_UPLOAD',
                    source_authority='PROVIDER_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description='Accept a provider-issued report artifact supplied by the user.',
                ),
            ),
        ),
        ReportDefinition(
            report_id='ibkr_trade_confirmation_flex',
            display_name='IBKR Trade Confirmation Flex Query',
            status='CORE',
            formats=(ArtifactFormat.XML, ArtifactFormat.CSV, ArtifactFormat.TEXT),
            acquisition_methods=(AcquisitionMethod.API_REPORTING, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=('TRADE', 'EXECUTION', 'ORDER'),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority='PROVIDER_REPORT',
            description='Machine-readable trade confirmation Flex Query.',
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.API_REPORTING,
                    status=AcquisitionImplementationStatus.OPERATIONAL,
                    source_kind='PROVIDER_FLEX_REPORT',
                    source_authority='BROKER_GENERATED_FLEX_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=('flex_token', 'flex_query_id'),
                    description='Acquire the configured IBKR Trade Confirmation Flex Query directly.',
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.MANUAL_UPLOAD,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind='PROVIDER_ISSUED_ARTIFACT_UPLOAD',
                    source_authority='PROVIDER_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description='Accept a provider-issued report artifact supplied by the user.',
                ),
            ),
        ),
        ReportDefinition(
            report_id='ibkr_margin_report',
            display_name='IBKR Margin Report',
            status='CORE',
            formats=(ArtifactFormat.PDF, ArtifactFormat.HTML, ArtifactFormat.CSV, ArtifactFormat.XML),
            acquisition_methods=(AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=('MARGIN', 'POSITION', 'EQUITY'),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority='PROVIDER_REPORT',
            description='IBKR Margin Report for applicable accounts.',
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.PORTAL_EXPORT,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind='PROVIDER_PORTAL_EXPORT',
                    source_authority='PROVIDER_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description='Acquire the provider-generated report through the provider portal; user authentication remains with the provider.',
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.MANUAL_UPLOAD,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind='PROVIDER_ISSUED_ARTIFACT_UPLOAD',
                    source_authority='PROVIDER_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description='Accept a provider-issued report artifact supplied by the user.',
                ),
            ),
        ),
        ReportDefinition(
            report_id='ibkr_portfolioanalyst',
            display_name='IBKR PortfolioAnalyst Supplementary',
            status='SUPPLEMENTARY',
            formats=(ArtifactFormat.PDF, ArtifactFormat.HTML, ArtifactFormat.CSV),
            acquisition_methods=(AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=('CUSTOM',),
            evidence_classes=(EvidenceClass.PROVIDER_DERIVED,),
            source_authority='PROVIDER_REPORT',
            description='Supplementary provider-derived portfolio analytics; claim-specific use only.',
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.PORTAL_EXPORT,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind='PROVIDER_PORTAL_EXPORT',
                    source_authority='PROVIDER_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description='Acquire the provider-generated report through the provider portal; user authentication remains with the provider.',
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.MANUAL_UPLOAD,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind='PROVIDER_ISSUED_ARTIFACT_UPLOAD',
                    source_authority='PROVIDER_REPORT',
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description='Accept a provider-issued report artifact supplied by the user.',
                ),
            ),
        ),
    )

    capability = ReportingCapability(
        provider_id='interactive_brokers',
        provider_name='Interactive Brokers',
        platform_kind='BROKER_CUSTODIAN',
        acquisition_methods=(AcquisitionMethod.API_REPORTING, AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD, AcquisitionMethod.SFTP),
        authentication_methods=(AuthenticationMethod.API_KEY, AuthenticationMethod.API_SECRET, AuthenticationMethod.SFTP_KEY, AuthenticationMethod.NONE),
        report_ids=tuple(report.report_id for report in reports),
        provider_aliases=('Interactive Brokers', 'IBKR', 'interactive_brokers', 'interactive brokers'),
        read_only=True,
        requires_existing_provider_connection=True,
        description='IBKR Activity Statement, Flex Queries, Trade Confirmations and Margin reporting.',
    )

    def report_evidence_map(self, report_id: str) -> dict[str, tuple[str, ...]]:
        """
        Map IBKR provider section/record hints to TTL evidence vocabulary.

        The mapper consumes explicit ``evidence_type`` first. These aliases are
        the fallback for rows whose provider structure exposes only a section,
        record type, or category.
        """
        return {
            report.report_id: {
                "account": ("ACCOUNT",),
                "account_information": ("ACCOUNT",),
                "balance": ("BALANCE",),
                "cash_report": ("BALANCE",),
                "statement_of_funds": ("ACTIVITY",),
                "statement_of_funds_line": ("ACTIVITY",),
                "stmt_funds": ("ACTIVITY",),
                "activity": ("ACTIVITY",),
                "cash_transaction": ("CASH_FUNDING_TRANSACTION", "DIVIDEND_INCOME", "CUSTOM"),
                "equity": ("EQUITY",),
                "net_asset_value": ("EQUITY",),
                "nav": ("EQUITY",),
                "performance": ("EQUITY",),
                "securities_info": ("INSTRUMENT",),
                "securitiesinfo": ("INSTRUMENT",),
                "instrument": ("INSTRUMENT",),
                "margin": ("MARGIN",),
                "margin_report": ("MARGIN",),
                "position": ("POSITION",),
                "open_positions": ("POSITION",),
                "forex_balances": ("POSITION",),
                "order": ("ORDER",),
                "execution": ("EXECUTION",),
                "deal": ("DEAL",),
                "trade": ("TRADE",),
                "trades": ("TRADE",),
                "deposit": ("DEPOSIT",),
                "withdrawal": ("WITHDRAWAL",),
                "fee": ("FEE_COMMISSION",),
                "commission": ("FEE_COMMISSION",),
                "dividend": ("DIVIDEND_INCOME",),
                "interest": ("CUSTOM",),
                "transaction": ("ACTIVITY",),
                "ledger": ("CUSTOM",),
                "funding": ("CUSTOM",),
                "statement": ("ACCOUNT", "BALANCE"),
                "performance": ("EQUITY",),
                "analysis": ("CUSTOM",),
                "instrument": ("CUSTOM",),
            }
            for report in self.reports
        }.get(report_id, {})


    def prepare_parsed_report(
        self,
        parsed: ParsedReport,
        *,
        artifact,
        definition,
    ) -> ParsedReport:
        """
        Apply IBKR-specific semantic preparation after the shared parser.

        IBKR Flex XML is hierarchical and the shared XML parser is deliberately
        provider-neutral, so IBKR reparses the preserved immutable artifact here.
        CSV/text rows are likewise enriched with stable evidence typing and
        canonical aliases without fabricating values.
        """
        from .ibkr_report_source import prepare_ibkr_parsed_report

        return prepare_ibkr_parsed_report(
            parsed,
            artifact=artifact,
            definition=definition,
        )


    def acquire_direct(self, *, request, connection, report):
        """Acquire only the IBKR Flex-query report surfaces this adapter actually implements."""
        if report.report_id not in {"ibkr_activity_flex_query", "ibkr_trade_confirmation_flex"}:
            from ...exceptions import ReportingAcquisitionError
            raise ReportingAcquisitionError(
                f"IBKR {report.report_id} is currently provider-portal based; "
                "use PORTAL_EXPORT or MANUAL_UPLOAD."
            )
        import re
        import time
        import requests

        from ...direct_account_sources import (
            extract_account_id,
            report_artifact_from_bytes,
        )
        from ...exceptions import ReportingAcquisitionError

        configuration = getattr(connection, "configuration", {}) or {}
        credentials = (
            configuration.get("credentials", {})
            if isinstance(configuration, dict)
            else {}
        )
        flex = credentials.get("flex") if isinstance(credentials.get("flex"), dict) else {}
        token = (
            flex.get("token")
            or credentials.get("flex_token")
            or credentials.get("reporting_token")
        )
        query_ids = flex.get("query_ids") if isinstance(flex.get("query_ids"), dict) else (
            credentials.get("flex_query_ids")
            if isinstance(credentials.get("flex_query_ids"), dict)
            else {}
        )
        query_id = (
            query_ids.get(report.report_id)
            or flex.get("query_id")
            or credentials.get("flex_query_id")
            or credentials.get("activity_flex_query_id")
        )
        if report.report_id == "ibkr_trade_confirmation_flex":
            query_id = (
                query_ids.get(report.report_id)
                or flex.get("trade_confirmation_query_id")
                or credentials.get("trade_confirmation_flex_query_id")
                or query_id
            )

        if not token or not query_id:
            raise ReportingAcquisitionError(
                "IBKR direct reporting requires a server-side Flex token and "
                f"query ID for '{report.report_id}'."
            )

        base_url = credentials.get(
            "flex_base_url",
            "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService",
        ).rstrip("/")

        session = requests.Session()
        session.headers.update({"User-Agent": "Java"})
        try:
            # Flex Query time scope is controlled by the saved query itself.
            # TTL preserves the requested period in its lineage, but does not
            # fabricate unsupported SendRequest parameters.
            params = {
                "t": str(token),
                "q": str(query_id),
                "v": "3",
            }
            # IBKR Flex Web Service v3 supports explicit date overrides
            # (yyyymmdd) in addition to the saved-query date configuration.
            # Use them only when the reporting request supplies a bounded
            # period; otherwise preserve the saved Flex Query's own scope.
            if request.period_start is not None and request.period_end is not None:
                params["fd"] = request.period_start.strftime("%Y%m%d")
                params["td"] = request.period_end.strftime("%Y%m%d")
            send = session.get(
                f"{base_url}/SendRequest",
                params=params,
                timeout=30,
            )
            send.raise_for_status()
            body = send.text
            if "<Status>Success</Status>" not in body:
                raise ReportingAcquisitionError(
                    f"IBKR Flex SendRequest failed: {body[:1000]}"
                )

            reference = re.search(
                r"<ReferenceCode>([^<]+)</ReferenceCode>",
                body,
            )
            if not reference:
                raise ReportingAcquisitionError(
                    "IBKR Flex response did not contain ReferenceCode."
                )
            reference_code = reference.group(1)

            content: bytes | None = None
            mime = "text/csv"
            last_text = ""
            for attempt in range(12):
                if attempt:
                    time.sleep(min(5, 1.5 * attempt))

                result = session.get(
                    f"{base_url}/GetStatement",
                    params={
                        "q": reference_code,
                        "t": str(token),
                        "v": "3",
                    },
                    timeout=60,
                )
                result.raise_for_status()
                last_text = result.text

                raw = result.content
                stripped = raw.lstrip()
                if not stripped.startswith(b"<"):
                    content = raw
                    # Flex v3 can return CSV or delimiter-based TEXT. Preserve
                    # the provider artifact bytes unchanged and record the true
                    # representation so the IBKR source can parse delimiters
                    # provider-specifically.
                    preview = raw.decode("utf-8-sig", errors="replace").lstrip()
                    first_line = preview.splitlines()[0] if preview.splitlines() else ""
                    if "\t" in first_line or "|" in first_line:
                        mime = "text/plain"
                    else:
                        mime = "text/csv"
                    break

                if b"Generating" in raw or b"in progress" in raw.lower():
                    continue

                if b"<FlexStatementResponse" in raw and b"<Status>" in raw:
                    if b"<Status>Success</Status>" not in raw:
                        raise ReportingAcquisitionError(
                            f"IBKR Flex GetStatement failed: {last_text[:1000]}"
                        )
                    continue

                # XML is a valid configured Flex format.
                content = raw
                mime = "application/xml"
                break

            if content is None:
                raise ReportingAcquisitionError(
                    f"IBKR Flex report was not ready after retries: {last_text[:1000]}"
                )

            extension = (
                "xml"
                if mime == "application/xml"
                else ("txt" if mime == "text/plain" else "csv")
            )
            return report_artifact_from_bytes(
                request=request,
                content=content,
                filename=f"ibkr_{request.report_id}_{reference_code}.{extension}",
                mime_type=mime,
                provider_account_id=extract_account_id(connection, request),
                source_kind="IBKR_FLEX_REPORTING_API",
                source_authority="BROKER_GENERATED_FLEX_REPORT",
                endpoint="/AccountManagement/FlexWebService/GetStatement",
                metadata={
                    "flex_query_id": str(query_id),
                    "reference_code": reference_code,
                    # The canonical Provider Connection environment is the authoritative
                    # TTL environment for Provider Reporting. Persist it into the
                    # immutable artifact envelope so it survives parsing/mapping even
                    # when IBKR itself does not repeat a paper/live flag in every row.
                    "environment": _ibkr_environment_from_connection(connection),
                    "account_environment": _ibkr_environment_from_connection(connection),
                    "account_state": _ibkr_environment_from_connection(connection),
                    "report_is_provider_generated_document": True,
                    "report_representation": (
                        "IBKR_FLEX_XML"
                        if mime == "application/xml"
                        else (
                            "IBKR_FLEX_TEXT"
                            if mime == "text/plain"
                            else "IBKR_FLEX_CSV"
                        )
                    ),
                    "flex_web_service_version": "3",
                },
            )
        finally:
            session.close()
