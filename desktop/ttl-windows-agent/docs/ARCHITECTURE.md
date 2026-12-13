# TTL Windows Agent — Architecture

## Purpose

Provide one customer-side Windows runtime for discovering supported trading applications and, in later stages, carrying out explicitly authorized provider-native operations. Provider-specific plugins share an agent lifecycle and a normalized discovery/reporting contract.

## Boundaries

The Agent is an additive runtime. It does not replace or become the owner of:

- TTL Desktop application or its Tauri runtime;
- Desktop Trading Engine or Gateway Engine;
- existing provider adapters and their lifecycle contracts;
- existing MT4, MotiveWave, NinjaTrader, Quantower, Sierra Chart, or MultiCharts bridges;
- existing provider registries;
- Universal Evidence Adapter (UEA);
- Provider Source Context (PSC), connection binding, provenance, or evidence lifecycle;
- existing API routes or database schemas.

The Agent discovery registry is local to this package. It is not imported into, or used to mutate, TTL's engine registries.

## Provider family ownership

The Desktop discovery catalogue contains exactly ten Desktop providers. IBKR is excluded because it belongs to the Gateway Engine. A future Gateway-side agent capability must use a separate Gateway plugin namespace and the Gateway Engine's existing contracts. It must not register IBKR as a Desktop provider.

## Runtime layers

1. **Host inventory** — read-only Windows uninstall registry and process metadata.
2. **Provider discovery plugins** — one declarative plugin per Desktop provider. Plugins match installation metadata and running process metadata.
3. **Discovery registry** — local, family-scoped plugin collection with duplicate/family checks.
4. **Discovery service** — runs each plugin against one immutable host inventory snapshot.
5. **Privacy projection** — default output excludes install paths, executable paths and process IDs. Local diagnostic output may include them only when explicitly requested.

## Discovery semantics

- \`not_detected\`: no matching uninstall record or running process found.
- \`installed\`: one or more matching installation records found, with no matching process.
- \`running\`: one or more matching processes found. Installation records may also be present.
- Multiple installation records and multiple runtime instances are preserved; they are not collapsed to a single provider boolean.
- A process match means only that a process resembles the provider manifest. It does not prove account authentication, broker connectivity, bridge health, or acquisition capability.
- Provider readiness is established only by later provider-native probes and the existing TTL engine verification mechanisms.

## Extension contract

A provider plugin receives a normalized, read-only \`HostInventory\` and returns a \`ProviderDiscoveryResult\`. Native probes may be added later behind this contract. The plugin must not access arbitrary process memory, read passwords/tokens, execute shell commands supplied by cloud payloads, create Provider Connections, or bypass the existing provider adapter/bridge boundaries.

## Future communication architecture

Pairing, agent identity, outbound TLS transport, command/job authorization, heartbeats, revocation and update verification are intentionally not implemented in this first discovery foundation. They must be designed as a distinct authenticated transport layer. The agent should initiate outbound communication; no inbound customer-PC listener or publicly exposed port is required.

## Deployment direction

The eventual Windows distribution should run in the signed-in user's session so it can see that user's installed applications and authorized terminal instances. A privileged Windows service is not the default architecture. The first distribution milestone must include code signing, controlled updates, health reporting and explicit user consent for provider access.
