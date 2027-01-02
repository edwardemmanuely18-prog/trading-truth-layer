# TTL Windows Agent — Desktop Provider Matrix

The initial Desktop Agent catalogue is intentionally limited to ten Desktop Engine providers.

| Provider | Stage 4 discovery/readiness implemented in this increment | Remaining provider-native integration |
|---|---|---|
| MetaTrader 4 | Install/process detection; running terminal is reported as requiring the existing connection-scoped TTL bridge pairing | Confirm existing bridge pairing health against the selected terminal and verify through the current MT4 bridge flow |
| MetaTrader 5 | Multi-installation/process detection; native read-only attachment uses the pinned MetaTrader5 Python API only after per-user consent, rechecks process identity, and projects masked account metadata with installation-scoped opaque references | Live Windows validation with multiple installed terminals and verification that MetaTrader5 initialize/shutdown attaches only to the intended existing terminal |
| cTrader | cTrader/Spotware install/process detection; OAuth authorization requirement shown | Complete and validate existing Spotware OAuth lifecycle and permitted account selection |
| MotiveWave | Install/process detection; fixed loopback listener check on `127.0.0.1:17841` | Complete provider bridge handshake and connection-scoped pairing validation; TCP reachability alone is not bridge health |
| MultiCharts | Install/process detection; existing local TTL bridge `/v1/health` endpoint checked | Validate the authenticated bridge handshake and provider-native account scope |
| NinjaTrader | Install/process detection; Agent provisions a DPAPI CurrentUser local bridge key and probes authenticated loopback AddOn `/health` and `/accounts`; AddOn source exposes read-only account/snapshot/position/order/current-session execution routes | Compile/import the AddOn in NinjaTrader 8, validate broker-specific fields, explicit account isolation, key revocation, restart and package lifecycle on a real Windows terminal |
| Quantower | Install/process detection; existing local TTL bridge `/ttl/v1/health` endpoint checked | Validate authenticated native session and provider-native account scope |
| Sierra Chart | Install/process detection; TCP listener check on `127.0.0.1:11099` | Discover configured DTC endpoint and complete the DTC protocol logon/handshake |
| TradeStation | Install/process detection; Desktop Engine client reuses TTL-managed OAuth/API, discovers OAuth-permitted accounts and refuses evidence acquisition until an exact account is selected | Live acceptance of OAuth refresh/rotation, account discovery, explicit account selection and account-isolation behavior |
| Trading Technologies | Install/process detection; SDK authorization requirement shown | Complete and validate existing backend-managed SDK session and account scope |

MT5 native session/account discovery is disabled by default and requires the Windows user to run `TTLWindowsAgentCLI.exe allow-mt5-session-discovery`; it can be disabled with `TTLWindowsAgentCLI.exe disable-mt5-session-discovery`. The Agent does not pass login/password/server values to MetaTrader5. Readiness checks use bounded local probes and return only an allowlisted status, reason code and timestamp. They do not extract account identities, passwords, API keys, access tokens, local filesystem paths or process IDs. A local listener response is not an authenticated provider session.


### NinjaTrader AddOn delivery status

The AddOn source is in `desktop/ninjatrader-addon/TTLProviderAddOn.cs`. It binds only to loopback port `17843` and accepts authenticated GET requests using a separate Agent-generated DPAPI CurrentUser key stored in the Agent's per-user Local AppData directory. The key is not the Agent cloud bearer token and is not synchronized to TTL inventory. The current bridge exposes read-only account, financial, position, order and current-session execution views. Historical history and derived analytics are explicitly unsupported. No order entry, cancellation, account connection, transfer or withdrawal methods are present.

The source has not yet been compiled in NinjaTrader's NinjaScript Editor or accepted against a live broker session. Treat it as internal integration work until the remaining platform build, account-isolation, restart and packaging gates in `IMPLEMENTATION_STAGES.md` pass.

## IBKR / Gateway boundary

Interactive Brokers is **not** included in this Desktop provider matrix or the Desktop Agent plugin catalogue. TWS and IB Gateway belong to the TTL Gateway Engine. The Agent must not scan, register, or instantiate IBKR through a Desktop plugin. Any future local Gateway discovery integration must be owned by a separate Gateway capability and preserve existing Gateway Engine contracts.

## Interpretation rules

- Registry/process detection is application discovery only.
- \`running\` does not mean logged in, authenticated, healthy, paired, verified, or connected to TTL.
- A bridge-required provider remains unavailable for evidence operations until its existing bridge/add-on pairing is healthy.
- cTrader/TradeStation OAuth and TT SDK credentials are not inferred from local installation metadata.
- Account discovery is deferred to provider-native authorized plugins; no account or credential data is extracted by the generic scanner.
- Process-name and registry hints are conservative initial match rules. They require Windows-machine validation for actual vendor installer variations before being treated as release-certified detection coverage.
