# Provider Reporting Engine — Direct Account Acquisition Research

## Purpose

The Provider Reporting Engine must acquire provider-originated reporting evidence directly from an authenticated provider/account surface whenever that provider exposes a legitimate machine-accessible mechanism. A user-supplied export remains a fallback, not the normal trust path.

## Provider mechanisms

### MetaTrader 5
The official MT5 terminal generates its Trading Report from the current account's trading history and can save the report as HTML or PDF. Official documentation does not expose a remote/headless API for asking the terminal to generate that HTML/PDF artifact. Therefore the TTL direct path uses the existing authenticated MT5 terminal adapter and captures the provider account/runtime evidence directly. The exported HTML/PDF remains a provider-generated document fallback and is never represented as if TTL generated it.

### MetaTrader 4
The existing TTL MT4 adapter acquires native account/trading/history data through the existing MT4 bridge. MT4 does not expose the same official Python API surface as MT5, so direct reporting acquisition uses the already-authenticated MT4 bridge. Provider-generated report export remains a fallback.

### cTrader
cTrader Open API supports authenticated access to past, current and pending operations, including deals, orders and positions. TTL uses the existing cTrader Open API adapter as the direct authenticated account source. The cTrader statement export remains a provider-generated document fallback.

### Interactive Brokers
IBKR Flex Web Service is a true remote reporting path. TTL uses server-side Flex tokens and saved query IDs. A Flex query can define fields, time period and TEXT/XML output. TTL retrieves the broker-generated Flex report artifact directly and preserves the exact bytes.

### Kraken
Kraken's API explicitly supports account-history exports. TTL requests an official export with AddExport, polls ExportStatus, then retrieves the processed artifact with RetrieveExport. The original provider artifact is preserved and hashed.

### Binance
Binance provides authenticated USER_DATA APIs such as Daily Account Snapshot and account/trading-history endpoints. TTL uses these authenticated APIs for direct machine acquisition. Binance's website Data Download Center / Account Statement remains a separate provider-generated report path and can be added as an authenticated portal/report-delivery connector when an official machine endpoint is available.

### NinjaTrader
TTL reuses the existing authenticated NinjaTrader bridge and captures the provider/platform account, order, execution and trade surface directly. Official Trade Performance / CSV export remains a fallback provider-generated export surface.

### Sierra Chart
TTL reuses the existing authenticated Sierra Chart/DTC bridge and captures Trade Activity, fills, orders and positions directly. Sierra's Trade Activity Log and official export remain fallback document/data surfaces.

### MotiveWave
TTL reuses the existing MotiveWave bridge and captures the authenticated platform/account/order/execution/trade surface directly. MotiveWave's Trade Report remains a provider-generated report fallback.

## Anti-forgery rule

Direct machine acquisition is marked:

- `direct_from_authenticated_account = true`
- `user_mediated = false`
- exact bytes/payload hashed immediately
- source engine and provider identity retained

For runtime snapshots, TTL MUST NOT label the artifact as an official provider-generated document. It is provider-originated authenticated account data.

For Flex/Kraken export artifacts, TTL marks the artifact as provider-generated because the remote provider itself generated the report/export artifact.

## Downstream boundary

All direct reporting outputs converge on the existing UEA RawEvidence transport and therefore the existing canonical Evidence Registry path. Provider Reporting Engine does not create a second registry, second verifier, or trust pipeline.
