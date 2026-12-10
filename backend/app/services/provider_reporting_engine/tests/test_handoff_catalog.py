from provider_reporting_engine.models import AcquisitionImplementationStatus, AcquisitionMethod, EvidenceClass
from provider_reporting_engine.registry import reporting_provider_registry

EXPECTED = {
    "mt5": {"mt5_trading_report", "mt5_detailed_trading_report", "mt5_trading_report_statistics"},
    "mt4": {"mt4_account_history", "mt4_detailed_account_history"},
    "ctrader": {"ctrader_account_statement", "ctrader_deal_history", "ctrader_order_history", "ctrader_transactions", "ctrader_account_balance", "ctrader_analyze_performance"},
    "motivewave": {"motivewave_trade_report", "motivewave_account_data"},
    "ninjatrader": {"ninjatrader_account_summary", "ninjatrader_executions", "ninjatrader_trades", "ninjatrader_orders", "ninjatrader_analysis", "ninjatrader_graph"},
    "sierra_chart": {"sierra_trade_activity_log", "sierra_order_fills", "sierra_trade_statistics", "sierra_trade_statistics_charts"},
    "interactive_brokers": {"ibkr_activity_statement", "ibkr_activity_flex_query", "ibkr_trade_confirmation", "ibkr_trade_confirmation_flex", "ibkr_margin_report", "ibkr_portfolioanalyst"},
    "binance": {"binance_account_statement", "binance_transaction_history", "binance_spot_order_trade_history", "binance_product_specific"},
    "kraken": {"kraken_account_statement", "kraken_trades", "kraken_ledgers", "kraken_balances"},
}

def test_handoff_catalog_is_registered_and_truthful():
    assert set(reporting_provider_registry.providers()) == set(EXPECTED)
    for provider_id, report_ids in EXPECTED.items():
        adapter = reporting_provider_registry.get(provider_id)
        assert {r.report_id for r in adapter.reports} == report_ids
        assert adapter.capability.provider_id == provider_id
        assert adapter.capability.read_only is True
        for report in adapter.reports:
            assert report.acquisition_support
            for support in report.acquisition_support:
                assert support.method in report.acquisition_methods
                if support.status is AcquisitionImplementationStatus.OPERATIONAL:
                    assert support.source_kind
                if report.report_id.endswith("statistics") or "analysis" in report.report_id or "graph" in report.report_id or report.report_id in {"motivewave_trade_report", "ctrader_analyze_performance", "ninjatrader_account_summary"}:
                    assert EvidenceClass.PROVIDER_DERIVED in report.evidence_classes

def test_no_report_declares_ttl_reconciled():
    for adapter in reporting_provider_registry.descriptors():
        for report in adapter.reports:
            assert EvidenceClass.TTL_RECONCILED not in report.evidence_classes
