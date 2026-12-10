from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any


_NUMERIC_HINTS = {
    "balance", "equity", "margin", "margin_free", "free_margin", "margin_level", "margin_initial",
    "margin_maintenance", "credit", "profit", "pnl", "net_pnl", "gross_profit", "gross_loss",
    "expected_payoff", "recovery_factor", "sharpe_ratio", "drawdown", "deposit", "withdrawal",
    "amount", "volume", "quantity", "price", "open_price", "close_price", "entry_price", "exit_price",
    "current_price", "stop_loss", "take_profit", "commission", "commissions", "fee", "fees", "swap",
    "floating_profit", "buying_power", "value", "count", "deposit_count", "withdrawal_count",
    "deal_count", "trades", "trade_count", "win_trades", "loss_trades", "long", "short",
    "long_trades", "short_trades", "leverage", "assets", "liabilities",
    "balance_drawdown_absolute", "balance_drawdown_maximal", "balance_drawdown_relative",
    "largest_profit_trade", "largest_loss_trade", "average_profit_trade", "average_loss_trade",
}


class ReportNormalizer:
    """Provider-neutral normalization; it does not adjudicate semantic meaning."""

    def normalize_package(self, package):
        for index, item in enumerate(package.evidence):
            package.evidence[index] = replace(
                item,
                normalized=self._normalize_mapping(dict(item.normalized)),
            )
        return package

    def _normalize_mapping(self, value: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, item in value.items():
            result[str(key).strip()] = self._normalize_value(item, key=str(key))
        return result

    def _normalize_value(self, value: Any, *, key: str = "") -> Any:
        if isinstance(value, dict):
            return self._normalize_mapping(value)
        if isinstance(value, list):
            return [self._normalize_value(item, key=key) for item in value]
        if isinstance(value, datetime):
            # Preserve an unknown wall-clock basis. Only aware instants may be
            # normalized to UTC; attaching UTC to naive provider data invents
            # source-time provenance.
            if value.tzinfo is None or value.utcoffset() is None:
                return value.isoformat()
            return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        if isinstance(value, Decimal):
            return float(value)
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            key_norm = key.lower().replace(" ", "_").replace("-", "_")
            if _looks_numeric_key(key_norm):
                numeric = text.replace(" ", "").replace(",", "")
                numeric = numeric.rstrip("%")
                try:
                    if numeric.count(".") <= 1 and numeric not in {"", "+", "-"}:
                        return float(numeric)
                except ValueError:
                    pass
            return text
        return value


def _looks_numeric_key(key: str) -> bool:
    if key in _NUMERIC_HINTS:
        return True
    return any(
        token in key
        for token in (
            "_amount", "_price", "_profit", "_loss", "_margin", "_balance", "_equity",
            "_volume", "_quantity", "_commission", "_fee", "_swap", "_pnl", "_drawdown",
        )
    )
