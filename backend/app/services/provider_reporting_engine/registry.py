from __future__ import annotations

from typing import Iterable

from .exceptions import UnsupportedProviderError
from .provider import ProviderReportingAdapter


class ReportingProviderRegistry:
    def __init__(self, adapters: Iterable[ProviderReportingAdapter] = ()):
        self._adapters: dict[str, ProviderReportingAdapter] = {}
        for adapter in adapters:
            self.register(adapter)

    def register(self, adapter: ProviderReportingAdapter) -> None:
        canonical = adapter.provider_id.strip().lower()
        if not canonical:
            raise ValueError("Reporting adapter provider_id is required")
        if canonical in self._adapters:
            raise ValueError(f"Reporting provider already registered: {canonical}")
        aliases = {canonical, adapter.provider_name.strip().lower(), *(a.strip().lower() for a in adapter.provider_aliases)}
        for alias in aliases:
            if alias and alias in self._adapters and self._adapters[alias] is not adapter:
                raise ValueError(f"Reporting provider alias already registered: {alias}")
            if alias:
                self._adapters[alias] = adapter

    def get(self, provider: str) -> ProviderReportingAdapter:
        key = provider.strip().lower()
        adapter = self._adapters.get(key)
        if adapter is None:
            raise UnsupportedProviderError(f"Reporting provider is not registered: {provider}")
        return adapter

    def canonical_id(self, provider: str) -> str:
        return self.get(provider).provider_id

    def exists(self, provider: str) -> bool:
        return provider.strip().lower() in self._adapters

    def providers(self) -> list[str]:
        unique = {id(adapter): adapter for adapter in self._adapters.values()}
        return sorted(adapter.provider_id for adapter in unique.values())

    def descriptors(self) -> list[ProviderReportingAdapter]:
        unique = {id(adapter): adapter for adapter in self._adapters.values()}
        return sorted(unique.values(), key=lambda adapter: adapter.provider_id)

    def capabilities(self) -> list[dict]:
        return [adapter.describe() for adapter in self.descriptors()]


def _build_default_registry() -> ReportingProviderRegistry:
    from .adapters.providers.binance_adapter import BinanceReportAdapter
    from .adapters.providers.ctrader_adapter import CTraderReportAdapter
    from .adapters.providers.ibkr_adapter import IBKRReportAdapter
    from .adapters.providers.kraken_adapter import KrakenReportAdapter
    from .adapters.providers.motivewave_adapter import MotiveWaveReportAdapter
    from .adapters.providers.mt4_adapter import MT4ReportAdapter
    from .adapters.providers.mt5_adapter import MT5ReportAdapter
    from .adapters.providers.ninjatrader_adapter import NinjaTraderReportAdapter
    from .adapters.providers.sierra_chart_adapter import SierraChartReportAdapter
    return ReportingProviderRegistry((
        MT5ReportAdapter(), MT4ReportAdapter(), MotiveWaveReportAdapter(),
        CTraderReportAdapter(), NinjaTraderReportAdapter(), SierraChartReportAdapter(),
        IBKRReportAdapter(), BinanceReportAdapter(), KrakenReportAdapter(),
    ))


reporting_provider_registry = _build_default_registry()
