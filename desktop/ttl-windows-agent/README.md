# TTL Windows Agent

The TTL Windows Agent is a customer-side Windows runtime for discovering supported trading applications and, in later stages, brokering explicitly authorized provider-native operations to TTL.

**This package is additive.** It does not replace or modify the existing TTL Desktop application, Desktop Trading Engine, Gateway Engine, provider bridges, provider adapters, provider registries, Universal Evidence Adapter (UEA), or Provider Source Context (PSC).

## Current delivery: discovery foundation

Version 0.1 establishes a read-only local discovery slice:

- inventories Windows uninstall-registry application records;
- inventories running process names and executable paths;
- matches inventory against ten Desktop provider discovery plugins;
- reports multiple installations and multiple running instances independently;
- keeps local filesystem paths and process IDs out of the default machine-readable output;
- provides a common plugin contract for provider-specific discovery enhancements.

It does **not** pair with TTL Cloud, create Provider Connections, authenticate to brokers, collect account credentials, execute trades, or acquire evidence. Those are separate, gated implementation stages.

## Provider family boundary

The initial Desktop Agent catalogue contains these ten Desktop providers:

1. MetaTrader 4
2. MetaTrader 5
3. cTrader
4. MotiveWave
5. MultiCharts
6. NinjaTrader
7. Quantower
8. Sierra Chart
9. TradeStation
10. Trading Technologies

**Interactive Brokers (IBKR) is not a Desktop provider. It belongs to the TTL Gateway Engine and is deliberately excluded from the Desktop Agent catalogue.** The existing Gateway Engine remains the owner of IBKR connectivity. This package does not move, duplicate, or re-register IBKR.

## Install for development

Use Python 3.11 or later on Windows:

\`\`\`powershell
cd desktop/ttl-windows-agent
py -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
\`\`\`

Run the tests:

\`\`\`powershell
python -m pytest
\`\`\`

Run a read-only discovery scan:

\`\`\`powershell
ttl-windows-agent scan
\`\`\`

The JSON output is privacy-minimized by default. To include local executable/install paths for local diagnostics only:

\`\`\`powershell
ttl-windows-agent scan --include-local-paths
\`\`\`

On non-Windows platforms, the scanner returns an explicit unsupported-platform report; it does not pretend to have scanned Windows installations.

## Architecture

- \`src/ttl_windows_agent/models.py\`: normalized discovery records and privacy-safe projections.
- \`src/ttl_windows_agent/catalogue.py\`: ten-provider Desktop catalogue and matching rules.
- \`src/ttl_windows_agent/inventory.py\`: read-only Windows registry/process inventory.
- \`src/ttl_windows_agent/discovery.py\`: provider plugin contract, registry and discovery orchestration.
- \`src/ttl_windows_agent/cli.py\`: local diagnostic command.

See [Architecture](docs/ARCHITECTURE.md), [Provider Matrix](docs/PROVIDER_MATRIX.md), [Security Model](docs/SECURITY_MODEL.md), and [Implementation Stages](docs/IMPLEMENTATION_STAGES.md).

## Non-negotiable preservation rules

- Existing provider bridges and their protocol contracts remain unchanged.
- Existing provider adapters and their constructors/lifecycle remain unchanged.
- Existing Desktop/Gateway engine ownership remains unchanged.
- Existing registry and UEA mechanisms remain unchanged.
- The agent's discovery catalogue is a local inventory catalogue, not a replacement for TTL's provider registry.
- Discovery never automatically creates, verifies, activates, or synchronizes a Provider Connection.
- Provider-native operations must be implemented through explicit provider plugins and the existing engine/adapter boundaries, not generic command execution.
