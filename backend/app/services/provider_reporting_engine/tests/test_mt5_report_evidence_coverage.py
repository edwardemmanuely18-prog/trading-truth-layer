from pathlib import Path

from provider_reporting_engine.adapters.providers.mt5_adapter import MT5ReportAdapter
from provider_reporting_engine.models import AcquisitionMethod, ReportArtifact, ReportRequest
from provider_reporting_engine.normalizer import ReportNormalizer
from provider_reporting_engine.report_mapper import ReportMapper
from provider_reporting_engine.report_parser import ReportParser


FIXTURE = Path(__file__).parent / "fixtures" / "mt5_trade_history_report.html"


def _artifact(content: bytes, report_id: str = "mt5_detailed_trading_report", mime: str = "text/html"):
    request = ReportRequest(
        workspace_id=1,
        connection_id="pc-mt5-demo",
        provider_id="mt5",
        report_id=report_id,
        acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
        account_id="5053586340",
    )
    return request, ReportArtifact.new(
        request=request,
        provider_account_id="5053586340",
        content=content,
        filename="MT5-report.html",
        mime_type=mime,
        user_mediated=True,
        metadata={"source_authority": "PROVIDER_REPORT", "provider_generated_artifact": True},
    )


def test_mt5_html_exposes_account_financial_funding_and_trading_evidence():
    adapter = MT5ReportAdapter()
    request, artifact = _artifact(FIXTURE.read_bytes())
    parsed = ReportParser().parse(artifact)
    parsed = adapter.prepare_parsed_report(parsed, artifact=artifact, definition=adapter.get_report(request.report_id))

    assert parsed.metadata["account_currency"] == "USD"
    assert parsed.metadata["account_state"] == "demo"
    assert parsed.metadata["broker_server"] == "MetaQuotes-Demo"
    assert parsed.metadata["broker_account_name"] == "Jeune Eduely"
    assert parsed.metadata["broker_account_type"] == "Hedge"

    assert any(r.get("record_type") == "ACCOUNT" and r.get("balance") == 102813.95 for r in parsed.rows)
    assert any(r.get("record_type") == "EQUITY" and r.get("equity") == 102813.95 for r in parsed.rows)
    assert any(r.get("record_type") == "MARGIN" and r.get("margin") == 0.0 and r.get("free_margin") == 102813.95 for r in parsed.rows)
    assert any(r.get("record_type") == "DEPOSIT" and r.get("amount") == 100000.0 for r in parsed.rows)
    assert sum(r.get("record_type") == "POSITION" for r in parsed.rows) == 26
    assert sum(r.get("record_type") == "ORDER" for r in parsed.rows) == 52
    # MT5 includes the initial balance/funding record in the Deals table.
    # The reporting adapter must preserve it as a provider-native DEAL and
    # additionally derive DEPOSIT/WITHDRAWAL evidence when applicable.
    assert sum(r.get("record_type") == "DEAL" for r in parsed.rows) == 53
    assert sum(r.get("record_type") == "DEAL" and r.get("deal_type") == "balance" for r in parsed.rows) == 1
    assert sum(r.get("record_type") == "provider_statistic" for r in parsed.rows) >= 20

    package = ReportMapper().map(
        request=request,
        artifact=artifact,
        parsed=parsed,
        definition=adapter.get_report(request.report_id),
        adapter=adapter,
    )
    ReportNormalizer().normalize_package(package)

    def records(evidence_type):
        return [e.normalized for e in package.evidence if e.evidence_type == evidence_type]

    assert any(r.get("balance") == 102813.95 for r in records("BALANCE"))
    assert any(r.get("equity") == 102813.95 for r in records("EQUITY"))
    assert any(r.get("margin") == 0.0 and r.get("free_margin") == 102813.95 for r in records("MARGIN"))
    assert any(r.get("amount") == 100000.0 for r in records("DEPOSIT"))
    assert all(r.get("account_currency") == "USD" for r in records("ACCOUNT"))
    assert all(r.get("account_environment") == "demo" for r in records("ACCOUNT"))
    assert all(r.get("broker_server") == "MetaQuotes-Demo" for r in records("ACCOUNT"))




def test_mt5_html_populates_uea_required_semantic_time_and_native_identifiers():
    adapter = MT5ReportAdapter()
    request, artifact = _artifact(FIXTURE.read_bytes())
    parsed = adapter.prepare_parsed_report(
        ReportParser().parse(artifact),
        artifact=artifact,
        definition=adapter.get_report(request.report_id),
    )
    package = ReportMapper().map(
        request=request,
        artifact=artifact,
        parsed=parsed,
        definition=adapter.get_report(request.report_id),
        adapter=adapter,
    )
    ReportNormalizer().normalize_package(package)

    orders = [e for e in package.evidence if e.evidence_type == "ORDER"]
    deals = [e for e in package.evidence if e.evidence_type == "DEAL"]
    positions = [e for e in package.evidence if e.evidence_type == "POSITION"]

    assert orders and all(e.source_timestamp is not None for e in orders)
    assert all(e.normalized.get("order_id") for e in orders)
    assert deals and all(e.source_timestamp is not None for e in deals)
    assert all(e.normalized.get("deal_id") for e in deals)
    assert positions and all(e.source_timestamp is not None for e in positions)
    assert all(e.normalized.get("position_id") for e in positions)

    first_order = orders[0].normalized
    assert first_order["created_at"] == "2026-07-28T07:46:24+00:00"
    assert first_order["ticket_id"] == first_order["order_id"]



def test_mt5_modern_report_helpers_preserve_structured_symbol_and_summary_metrics():
    adapter = MT5ReportAdapter()
    assert adapter._find_pdf_value(
        "Gross Profit\n+8 796.58\nGross Loss\n-5 982.63",
        "gross profit",
    ) == "+8 796.58"

    symbols = adapter._prepare_pdf(
        type("Parsed", (), {
            "rows": [{
                "text": "Jeune Eduely 5053586340DEMO\nMetaQuotes Ltd.\nUSD\n1. Summary",
            }, {
                "text": "4. Symbols\n2 813.95\nXAUUSD\n26\nXAUUSD\nProfit Factor by Symbols\nXAUUSD 1.47\nNetto Profit by Symbols\nXAUUSD\nFees by Symbols\nXAUUSD 0.00",
            }],
            "metadata": {},
        })()
    )
    assert any(
        row.get("record_type") == "INSTRUMENT" and row.get("symbol") == "XAUUSD"
        for row in symbols.rows
    )

def test_mt5_json_runtime_wrapper_is_expanded_without_provider_specific_shared_parser_logic():
    adapter = MT5ReportAdapter()
    request, artifact = _artifact(
        b'''{"schema":"ttl.desktop.v1","provider_id":"mt5","report_id":"mt5_detailed_trading_report","connection_id":"pc-mt5-demo","source_kind":"AUTHENTICATED_PROVIDER_ACCOUNT_RUNTIME","source_authority":"PROVIDER_PLATFORM_ACCOUNT_DATA","payload":{"account":{"login":5053586340,"trade_mode":0,"margin_mode":2,"balance":102813.95,"equity":102813.95,"margin":0.0,"margin_free":102813.95,"margin_level":0.0,"currency":"USD","server":"MetaQuotes-Demo","company":"MetaQuotes Ltd.","name":"Jeune Eduely"},"financial":{"balance":102813.95,"equity":102813.95,"margin":0.0,"buying_power":102813.95},"positions":[],"orders":[],"deals":[{"time":"2026-07-28T07:36:02+00:00","ticket":57348150072,"type":"balance","profit":100000.0,"balance":100000.0}],"symbols":[]}}''',
        report_id="mt5_detailed_trading_report",
        mime="application/json",
    )
    parsed = ReportParser().parse(artifact)
    parsed = adapter.prepare_parsed_report(parsed, artifact=artifact, definition=adapter.get_report(request.report_id))
    assert any(r.get("record_type") == "ACCOUNT" for r in parsed.rows)
    assert any(r.get("record_type") == "FINANCIAL_SNAPSHOT" for r in parsed.rows)
    assert any(r.get("evidence_type") == "DEPOSIT" for r in parsed.rows)
    assert parsed.metadata["account_currency"] == "USD"
    assert parsed.metadata["account_state"] == "demo"


def test_mt5_runtime_account_object_is_normalized_to_mapping():
    from types import SimpleNamespace
    from provider_reporting_engine.adapters.providers.mt5_adapter import _as_dict

    account = SimpleNamespace(
        login=5053586340,
        trade_mode=0,
        margin_mode=2,
        currency="USD",
        server="MetaQuotes-Demo",
    )

    normalized = _as_dict(account)

    assert normalized["login"] == 5053586340
    assert normalized["trade_mode"] == 0
    assert normalized["margin_mode"] == 2
    assert normalized["currency"] == "USD"
    assert normalized["server"] == "MetaQuotes-Demo"
