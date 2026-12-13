# TTL Windows Agent

The TTL Windows Agent is a customer-side Windows runtime for discovering supported trading applications and, in later stages, brokering explicitly authorized provider-native operations to TTL.

**This package is additive.** It does not replace or modify the existing TTL Desktop application, Desktop Trading Engine, Gateway Engine, provider bridges, provider adapters, provider registries, UEA, or PSC.

## Current delivery: Stages 1, 2 and 3

### Discovery foundation
- Read-only Windows uninstall-registry application inventory.
- Running-process inventory with conservative provider-specific matching.
- Ten Desktop provider discovery plugins.
- Multiple installations and running terminal instances are preserved.
- Local filesystem paths and process IDs are omitted from default reports.

### Per-user Agent runtime
- Runs in the signed-in Windows user's session, not as a SYSTEM service.
- Cross-platform-tested single-instance process lock.
- Graceful shutdown and signal handling.
- Immediate and periodic discovery (90-second default interval).
- Local health heartbeat (10-second default interval).
- Optional system-tray controls: run discovery, open logs and exit.
- Opt-in current-user startup registration through HKCU Run.
- Rotating local logs and privacy-minimized diagnostic support ZIP.
- Ed25519 signed-update manifest verification, failing closed without pinned keys.

### Secure TTL pairing and outbound transport

- One-time workspace pairing code, shown once and expires after ten minutes.
- Device-generated Ed25519 key pair; private key never leaves the Windows host.
- Device token and private key stored in a Windows DPAPI current-user-protected envelope.
- Outbound HTTPS challenge retrieval and WSS session; each handshake signs a fresh 60-second challenge.
- Strict heartbeat-only protocol with bounded payloads, timestamp and sequence validation, acknowledgements and bounded reconnect.
- Workspace-scoped Agent listing/revocation API; explicit local `unpair` command.
- Additive backend API, SQL installation package, and workspace Agent control-plane page are in the feature branch.

The stream accepts **only operational heartbeat messages**. It does not execute cloud commands, start provider adapters, create Provider Connections, authenticate broker accounts, collect broker credentials, execute trades or acquire evidence. The SQL package has not been applied to a Neon database. The workspace Agent page can issue pairing codes and manage device records only after that schema package is installed.

Pair a Windows installation using a one-time code supplied by the TTL workspace control plane:

```powershell
TTLWindowsAgentCLI.exe pair --api-base-url https://api.your-ttl-domain.example
TTLWindowsAgent.exe
TTLWindowsAgentCLI.exe status
TTLWindowsAgentCLI.exe unpair
```

Pairing input is hidden in the console. The tray build is windowed; the console companion provides pairing, status and other interactive commands. The pairing code is not the Agent's device token. Startup registration always targets the windowed tray executable.

## Provider family boundary

The Desktop Agent catalogue contains exactly ten Desktop providers: MetaTrader 4, MetaTrader 5, cTrader, MotiveWave, MultiCharts, NinjaTrader, Quantower, Sierra Chart, TradeStation and Trading Technologies.

**Interactive Brokers (IBKR) belongs to the TTL Gateway Engine and is deliberately excluded from the Desktop Agent catalogue.**

## Development setup

Use Python 3.11 or later on Windows:

\`\`\`powershell
cd desktop/ttl-windows-agent
py -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev,build]"
python -m pytest
\`\`\`

Run one discovery scan:

\`\`\`powershell
ttl-windows-agent scan
\`\`\`

Run with the tray:

\`\`\`powershell
ttl-windows-agent run --tray
\`\`\`

Run headless for development:

\`\`\`powershell
ttl-windows-agent run --no-tray
\`\`\`

Inspect local health:

\`\`\`powershell
ttl-windows-agent status
\`\`\`

Enable or remove per-user sign-in startup (packaged executable only):

\`\`\`powershell
ttl-windows-agent install-startup
ttl-windows-agent remove-startup
\`\`\`

Create a privacy-minimized support ZIP:

\`\`\`powershell
ttl-windows-agent support-bundle
\`\`\`

State and logs are stored under the current user's Local AppData. Startup writes only to the current user's HKCU Run key and is never enabled automatically.

## Packaging and signing

The Windows packaging workflow creates two one-file executables for internal testing: `TTLWindowsAgent.exe` (windowed tray runtime) and `TTLWindowsAgentCLI.exe` (console pairing and diagnostics). Manual builds are unsigned. Tagged releases require GitHub Actions secrets \`TTL_WINDOWS_SIGNING_CERTIFICATE_BASE64\` and \`TTL_WINDOWS_SIGNING_CERTIFICATE_PASSWORD\`; the workflow signs with SHA-256 and a trusted timestamp, then verifies Authenticode before uploading.

Do not distribute unsigned internal artifacts as production releases. A customer installer/MSI remains a release gate.

The update verifier validates Ed25519 signatures, expiry, semantic-version syntax, artifact SHA-256 syntax and an explicit HTTPS hostname allowlist. It does not download or install updates. A production public key and release origin must be pinned into a signed release before update checks can be enabled.

## Privacy

The Agent does not inspect process command lines, environment blocks, process memory, browser profiles, cookies, password stores, broker credentials or API tokens. Support ZIPs contain an allowlisted operational-health projection and Agent logs; review logs before sharing a bundle.

## Preservation rules

- Existing provider bridges and protocol contracts remain unchanged.
- Existing provider adapters and lifecycle contracts remain unchanged.
- Existing Desktop/Gateway engine ownership remains unchanged.
- Existing registries, UEA and PSC remain unchanged.
- The Agent's discovery catalogue is local inventory, not a replacement for TTL provider registries.
- Discovery never automatically creates, verifies, activates or synchronizes Provider Connections.
- Provider-native operations remain behind explicit provider plugins and existing TTL engine/adapter boundaries.
