# TTL Windows Agent — Desktop Provider Matrix

The initial Desktop Agent catalogue is intentionally limited to ten Desktop Engine providers.

| Provider | Discovery in v0.1 | Future provider-specific operation boundary |
|---|---|---|
| MetaTrader 4 | Uninstall metadata and MT4-marked terminal.exe process paths | Existing TTLBridge.mq4 and its current pairing/bridge contract |
| MetaTrader 5 | Uninstall metadata and terminal64.exe/terminal.exe process paths marked as MT5 | Native MetaTrader5 API running on the customer's Windows host |
| cTrader | cTrader/Spotware install metadata and cTrader.exe process | Existing Spotware OAuth authorization and existing cTrader adapter |
| MotiveWave | Install metadata and MotiveWave.exe process | Existing TTL MotiveWave pairing/bridge contract |
| MultiCharts | Install metadata and MultiCharts process names | Existing TTL MultiCharts bridge |
| NinjaTrader | Install metadata and NinjaTrader.exe process | Existing TTL NinjaTrader AddOn/bridge |
| Quantower | Install metadata and Quantower.exe process | Existing TTL Quantower bridge/native API boundary |
| Sierra Chart | Install metadata and SierraChart process names | Existing Sierra Chart DTC integration |
| TradeStation | Install metadata and TradeStation.exe process | Existing TradeStation provider OAuth/API integration |
| Trading Technologies | Trading Technologies/TT Desktop install metadata and TT process names | Existing Trading Technologies SDK integration |

## IBKR / Gateway boundary

Interactive Brokers is **not** included in this Desktop provider matrix or the Desktop Agent plugin catalogue. TWS and IB Gateway belong to the TTL Gateway Engine. The Agent must not scan, register, or instantiate IBKR through a Desktop plugin. Any future local Gateway discovery integration must be owned by a separate Gateway capability and preserve existing Gateway Engine contracts.

## Interpretation rules

- Registry/process detection is application discovery only.
- \`running\` does not mean logged in, authenticated, healthy, paired, verified, or connected to TTL.
- A bridge-required provider remains unavailable for evidence operations until its existing bridge/add-on pairing is healthy.
- cTrader/TradeStation OAuth and TT SDK credentials are not inferred from local installation metadata.
- Account discovery is deferred to provider-native authorized plugins; no account or credential data is extracted by the generic scanner.
- Process-name and registry hints are conservative initial match rules. They require Windows-machine validation for actual vendor installer variations before being treated as release-certified detection coverage.
