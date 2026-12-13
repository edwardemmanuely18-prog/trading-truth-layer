# TTL Windows Agent

TTL Windows Agent is the customer-side Windows runtime for read-only discovery of supported Desktop trading applications.

**This package is additive.** It does not replace or modify the existing TTL Desktop application, Desktop Trading Engine, Gateway Engine, provider bridges, provider adapters, provider registries, UEA, or PSC.

## Current delivery

### Discovery foundation and runtime
- Ten Desktop provider discovery manifests, with multiple installations and running instances preserved locally.
- Read-only Windows uninstall-registry and process discovery.
- Local paths and PIDs excluded from cloud inventory.
- Per-user Local AppData runtime, single-instance lock, periodic discovery and health heartbeat.
- Optional system tray, opt-in startup registration, rotating logs and privacy-minimized support bundle.
- Ed25519 update manifest verification; updates remain disabled until production keys/origin are pinned.

### First-run self-service enrollment
1. Install and launch `TTLWindowsAgent.exe`.
2. On first launch the Agent opens a small activation window and displays a ten-minute, single-use code.
3. Sign in to TTL and open **Provider Connections → Desktop → choose a provider**.
4. Enter the code in **Connect a trading computer**, review the device label, Agent version and public-key fingerprint, then approve it.
5. Keep the Agent activation window open. It will receive the approval and save its device identity locally using Windows DPAPI.
6. Once the first discovery scan has completed, refresh the discovered application inventory in the TTL page.

No PowerShell, command-line arguments, or pasted bearer tokens are required for normal customer onboarding. The legacy CLI `pair` command remains available for backward-compatible internal diagnostics only.

### Security and transport
- The Agent generates its device code, bearer token and Ed25519 private key locally.
- The website sees only a short user code and public device metadata. Raw device code, bearer token and private key are never sent to the browser.
- Server-side database storage contains one-way hashes for device/user codes and the bearer token, plus the public signing key.
- Human code lookup and activation creation are rate-limited.
- The workspace user explicitly approves the device before it is registered to that workspace.
- After approval, the Agent initiates outbound HTTPS/WSS, signs a fresh server challenge and sends heartbeat plus a privacy-minimized ten-provider inventory snapshot.
- The server enforces workspace authorization, a ten-minute activation expiry, replay sequence checks, bounded inventory schema and device revocation.
- The Agent never executes remote commands, provider operations or trade actions.

The activation code is for device enrollment only. It does not authenticate a broker account or create/verify a Provider Connection. Those remain explicit operations in TTL's existing provider workflows.

## Desktop provider family boundary

Exactly ten Desktop providers are included in discovery: MetaTrader 4, MetaTrader 5, cTrader, MotiveWave, MultiCharts, NinjaTrader, Quantower, Sierra Chart, TradeStation and Trading Technologies.

**Interactive Brokers (IBKR) remains part of the TTL Gateway Engine and is deliberately excluded from the Desktop Agent catalogue.**

## Development

Use Python 3.11 or later.

```powershell
cd desktop/ttl-windows-agent
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev,build]"
python -m pytest
```

Run one local scan:

```powershell
ttl-windows-agent scan
```

Run the tray runtime:

```powershell
ttl-windows-agent run --tray
```

The Agent's default packaged launch starts the tray runtime and opens the self-service activation window only when no DPAPI-protected identity exists. A paired Agent starts its runtime without prompting again.

## Packaging and release boundary

The GitHub Actions packaging workflow produces `TTLWindowsAgent.exe` (windowed tray/first-run activation) and `TTLWindowsAgentCLI.exe` (internal diagnostics and backward compatibility). Untagged builds are unsigned internal artifacts. Tagged release builds require the configured Authenticode certificate secrets and verify signatures after signing.

A signed customer installer/MSI, supported uninstall/upgrade acceptance and production update-key pinning remain release gates. Do not distribute unsigned internal builds to customers.

## Preservation rules
- Existing provider bridges, adapters, lifecycle contracts and registries remain unchanged.
- Existing Desktop/Gateway engine ownership remains unchanged.
- UEA remains authoritative for canonical evidence handling.
- PSC remains authoritative for source context, scope, binding and provenance.
- Discovery does not create, verify, activate or synchronize Provider Connections.
- Provider-native functionality remains behind existing TTL engine and adapter boundaries.
