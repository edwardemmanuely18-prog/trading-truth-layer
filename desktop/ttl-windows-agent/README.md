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
1. Download and open `TTLWindowsAgent-Setup-x64.exe` from the TTL Windows Agent page.
2. Complete the per-user Windows installer. The Finish page offers **Launch TTL Windows Agent when setup finishes**, enabled by default.
3. The Agent opens its first-run activation window and displays a ten-minute, single-use code.
4. The installer also offers **Start TTL Windows Agent automatically when I sign in to Windows**, unchecked by default. This is an explicit per-user opt-in.
5. Sign in to TTL and open **Provider Connections → Desktop → choose a provider**.
6. Enter the code in **Connect a trading computer**, review the device label, Agent version and public-key fingerprint, then approve it.
7. Keep the Agent activation window open. It will receive the approval and save its device identity locally using Windows DPAPI.
8. Once the first discovery scan has completed, refresh the discovered application inventory in the TTL page.


### Agent desktop window and MT5 consent
- Opening the Start-menu or desktop shortcut opens the TTL Windows Agent dashboard. If the Agent is already running in the tray, a second shortcut launch signals the existing process to reveal its window instead of silently exiting.
- Closing the dashboard hides it to the tray; **Exit Agent** stops runtime and cloud synchronization. The tray menu includes **Open TTL Windows Agent** and **Run discovery now**.
- MT5 session/account discovery remains disabled by default. The dashboard presents an explicit, revocable local consent control with a plain-language disclosure before enabling read-only attachment.
- After consent is granted, the Agent immediately scans MT5 and displays only masked account previews, broker/server names, environment and connection state. No raw login, password, terminal path or process identifier is displayed in the dashboard.
- Consent is stored in the existing per-user Agent state file; no database backfill or server-side migration is required to enable it.

### Background startup and identity reuse
- The optional sign-in setting writes a per-user `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` entry; no administrator privileges or Windows service are required.
- On Windows sign-in, the Agent starts in the tray with a background flag. A paired Agent reuses the existing DPAPI-protected device identity, reconnects to TTL, and resumes heartbeat and inventory synchronization without generating a new activation code.
- If sign-in startup runs before the first interactive pairing is completed, it exits quietly without showing an activation window. The customer can complete activation by opening TTL Windows Agent from the Start menu.
- The installer preserves the customer's startup-task selection during upgrades and removes the per-user startup entry during uninstall.
- A customer can change the setting by rerunning the installer and selecting or clearing the optional startup task.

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


### NinjaTrader 8 local AddOn (read-only acceptance stage)

The source AddOn is in `desktop/ninjatrader-addon/TTLNinjaTraderReadOnlyBridge.cs`. Compile it inside the target NinjaTrader 8 installation using **New → NinjaScript Editor** and NinjaTrader's own compiler. The GitHub CI runner does not have the vendor assemblies, so CI does not replace this workstation compilation check.

The AddOn binds only to `127.0.0.1` using a raw loopback TCP listener (no administrator HTTP URL reservation). Each installation gets a deterministic port derived from its normalized install directory. Its random local bearer token is stored only as a DPAPI-current-user ciphertext envelope at `%LOCALAPPDATA%\Trading Truth Layer\NinjaTrader\bridge-token.dpapi.json`; the Windows Agent reads the same envelope and routes to the exact installation endpoint.

Assign Demo or Live explicitly per account in `account-environments-{port}.json` next to the token. Unmapped accounts remain `unknown`; the Agent must not infer the environment from a display name or broker label.

**History limitation:** the AddOn exposes account and current-session collection snapshots only. It reports `historical_complete=false`, `incremental_complete=false`, and `checkpoint_eligible=false`. The Agent checks those capabilities before requesting event collections and rejects any event response without an explicit complete-history envelope. Current-session snapshots are diagnostics only and must never advance an ingestion checkpoint.

This AddOn is source code for controlled validation, not a signed installer or a customer-ready distribution. It has not yet been compiled against the customer's NinjaTrader version or exercised against an actual terminal/broker session.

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

The Agent's default packaged launch starts the tray runtime and opens the self-service activation window only when no DPAPI-protected identity exists. A paired Agent starts its runtime without prompting again. Sign-in startup uses the same windowed executable with `run --tray --background`; it never opens first-run activation in a background session.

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
