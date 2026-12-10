# MetaTrader 5 Reporting Evidence Coverage

## Purpose

This upgrade keeps the Provider Reporting Engine shared and provider-neutral outside the MT5 adapter. The shared parser extracts structural rows; the MT5 adapter interprets MT5's native report vocabulary; the shared mapper, normalizer, UEA transport and Evidence Registry remain common to every provider.

## MT5 report surfaces covered

### 1. Visual Trading Report (HTML/PDF)

MetaTrader 5's official Trading Report provides Summary, Profit/Loss, Long/Short, Symbols and Risks tabs. It includes deposit/withdrawal amounts, balance, growth/dividend information, P/L and risk metrics, and can be saved as HTML or PDF.

The adapter preserves these as:

- `ACCOUNT` — account identity, account number, owner/name, currency, environment where exposed, broker/server when exposed, account type where exposed, credit and account snapshot values.
- `BALANCE` — reported balance.
- `EQUITY` — reported equity/floating-profit context.
- `MARGIN` — margin, free margin and margin level when the source contains them.
- `DEPOSIT` / `WITHDRAWAL` — provider-reported aggregate funding values and, when present in detailed account history, individual funding events.
- `PROVIDER_SOURCE_RECORD` / provider-derived statistics — provider-calculated growth, drawdown, profit factor, Sharpe/recovery factors, best/worst trades, consecutive wins/losses, symbol performance and other report analytics.

### 2. Advanced HTML Trading Report

The advanced MT5 report contains Header, Orders, Deals, Positions, Working Orders, Summary and Details blocks. The parser maps these sections into structured source records instead of treating the entire HTML file as plain text.

`Positions` become `POSITION` evidence.

`Orders` and `Working Orders` become `ORDER` evidence with working-order context retained.

`Deals` become `DEAL` evidence. A `balance` deal is additionally represented as `DEPOSIT` or `WITHDRAWAL` activity without deleting the original deal record. This preserves both the provider-native event and the funding interpretation.

`Summary` becomes explicit `BALANCE`, `EQUITY`, and `MARGIN` evidence.

`Details`/performance calculations remain provider-derived; TTL must not present those calculations as raw source events.

## Demo versus live

The adapter does not assume that a report is demo or live globally. It derives account state from the provider report/runtime:

- Classic HTML account context such as `(USD, MetaQuotes-Demo, demo, Hedge)` yields `account_currency=USD`, `broker_server=MetaQuotes-Demo`, `account_environment=demo`, and `broker_account_type=Hedge`.
- The new visual PDF marks demo accounts with `DEMO` in the header; a live visual report without the `DEMO` marker is treated as live only when an account header is present.
- The authenticated runtime path uses the existing Desktop MT5 adapter's account information. The official MT5 Python `account_info()` surface provides account identity, trading mode, leverage, balance, credit, profit, equity, margin, free margin, margin level, initial/maintenance margin, server, currency and company fields.

No demo-only evidence model is used. The same evidence types and shared downstream pipeline apply to demo and live accounts.

## Missing-event rule

A report with no withdrawal or no deposit transaction does **not** cause the engine to fabricate a zero-value transaction. Zero-count/zero-amount aggregates are preserved only when the provider explicitly reports them (for example, the visual report shows `Withdrawals 0.00 (0)`). Otherwise absence means no observed provider transaction in that report.

## Provenance boundary

Provider-generated report calculations are not converted into TTL-derived calculations. Provider source observations and provider-derived report analytics retain their respective evidence classes. TTL reconciliation remains a separate downstream operation.
