# Domain 01 — Evidence Acquisition

**Document status:** Draft for product-owner review  
**Source audit snapshot:** `main` at `5bea1053e99c24d5c742a77bfb0ab9043a4276c6`  
**Post-audit source review:** compared through `main` at `a57acdd7f61f5a08aab7c45ce6a64be6624c61cd`; the intervening changes affect Guidebook Centre/reader publication and Billing UI, with no additional Domain 01 acquisition implementation changes identified.  
**Prepared:** 21 December 2026  
**Publication state:** Draft; not approved for customer publication  
**Scope:** Implemented product surfaces, lifecycle ownership, access boundaries and operational procedures.  
**Review structure:** Sections 1–9 are the customer-facing guidebook candidate. Sections 10–12 are internal review appendices and must be excluded from the public publication build.

> **Audit qualification.** This is a source-code and repository-documentation audit. It describes what the reviewed `main` source implements or declares. It is not a production workspace acceptance report: no live tenant data, provider credentials, external provider session, Windows machine, production database or signed customer installer was exercised during this audit. Behaviours that require live provider or tenant confirmation are identified as such.

---

## 1. Domain purpose

Evidence Acquisition is TTL's domain for establishing governed paths from supported external and institution-owned information sources into the TTL evidence lifecycle.

It brings together:

- source and provider identity;
- workspace Provider Connections;
- provider-specific connection setup, testing and verification;
- acquisition engine and adapter composition;
- customer-side Windows discovery and supported provider plugins;
- Institutional Evidence Connectivity (IEC) for institution-owned sources, source topology and scoped authorization;
- synchronization orchestration and handoff to the canonical evidence pipeline;
- read-only workspace coverage and operational projections.

The domain is not a single page and does not own every component used during acquisition. It coordinates distinct components while preserving the owner of each record and operation.

**Core principle:** source discovery, provider authentication, connection verification, evidence acquisition, canonical registration and subsequent claim verification are different stages. A completed earlier stage does not prove a later one.

## 2. What the domain owns — and what it does not

| Concern | Primary owner | Evidence Acquisition's relationship |
|---|---|---|
| Workspace Provider Connection record and lifecycle | Provider Connections | Owns the operational record and its connection/test/verify/synchronize actions. |
| Provider catalogue / process-local provider registration | Acquisition engines and Evidence Acquisition Runtime | Supplies engine and provider metadata for runtime reporting. It is not the saved workspace connection register. |
| Customer Windows computer identity, heartbeat and inventory | TTL Windows Agent | Supplies approved, privacy-minimized device and discovery information. It does not become a Provider Connection. |
| Institution profile, source topology, relationships and grants | Institutional Evidence Connectivity | Governs institution-owned source relationships and authorized source access. |
| Provider Source Context identity, binding and provenance | Provider Source Context (PSC) | Supplies canonical source context associated with configured provider/source connections. |
| Raw evidence translation, canonicalization, deduplication and registry handoff | Engine adapters and Universal Evidence Adapter (UEA) pipeline | Evidence Acquisition orchestration hands acquired material into the owning pipeline; the overview page does not perform this work. |
| Canonical evidence records and lifecycle | Evidence Registry | Owns registered evidence and its recorded lifecycle state. |
| Claim-specific verification and downstream institutional assessment | Claim Operations / TVS and other downstream domains | Consume eligible evidence; they are not performed by provider connectivity tests. |

### Explicit non-ownership boundaries

Evidence Acquisition does not itself establish the truth of a claim, issue a blanket endorsement, calculate Trust Intelligence, investigate a matter, authorize public disclosure, or perform brokerage/trading execution.

The Evidence Acquisition overview and Sources pages are read-only projections. They display runtime facts and persisted workspace facts; they do not test a provider, start a synchronization or acquire evidence.

A Windows Agent discovery result is not proof that a trading application is logged in, that a broker session is authenticated, that an account is connected to TTL, or that evidence has been verified. The Agent security and provider-matrix documents expressly preserve these distinctions.

## 3. Product surface inventory

The routes below are workspace routes. Access is subject to workspace membership, capabilities, entitlements and, for operational changes, the appropriate operator/owner permission.

| Surface | Route | Observed responsibility | Mode |
|---|---|---|---|
| Evidence Acquisition overview | `/workspace/{workspaceId}/evidence-acquisition` | Workspace acquisition coverage, engine summaries, persisted provider groups, Evidence Registry aggregates, synchronization outcomes and runtime/bridge state. | Read-only projection |
| Sources | `/workspace/{workspaceId}/sources` | Searchable provider identity directory, engine filter, connection aggregates and reporting-boundary explanations. | Read-only projection |
| Provider Connections | `/workspace/{workspaceId}/provider-connections` | Workspace connection inventory and access to engine-specific connection workflows. | Read and operate, by permission |
| Desktop Provider Connections | `/workspace/{workspaceId}/provider-connections/desktop` | Desktop provider catalogue, saved desktop connections and connection actions. | Read and operate, by permission |
| Gateway Provider Connections | `/workspace/{workspaceId}/provider-connections/gateway` | Gateway provider catalogue and saved gateway connections. | Read and operate, by permission |
| Financial Provider Connections | `/workspace/{workspaceId}/provider-connections/financial` | Financial provider catalogue and saved financial connections. | Read and operate, by permission |
| Provider setup | `/workspace/{workspaceId}/provider-connections/{engine}/new` | Engine/provider-specific configuration, credentials or credential references, evidence scope and connection actions. | Operator workflow |
| Provider detail | `/workspace/{workspaceId}/provider-connections/{connectionId}` | Saved connection state, verification/synchronization actions, persisted details and, for Desktop, Agent binding. | Read and operate, by permission |
| Windows Agent | `/workspace/{workspaceId}/provider-connections/windows-agent` | Installer/release availability, device enrolment and device lifecycle/inventory visibility. | Workspace-authorized control plane |
| Institutional Connectivity | `/workspace/{workspaceId}/institutional-evidence-connectivity` | Institution profiles, source topology, institution-owned system connections, capability declarations, authorization grants and events. | Workspace-authorized control plane |
| Adapter Registry | `/workspace/{workspaceId}/adapter-registry` | Existing page still reads the legacy broker-adapters model. | **Legacy page; not the authoritative adapter register** |
| Diagnostics | `/workspace/{workspaceId}/diagnostics` | Existing UI page is a reserved placeholder, although a backend diagnostics read route exists. | **Placeholder UI; not an operational diagnostics console** |

The Guidebook Centre classifies this area as Domain 01 — Evidence Acquisition. Earlier PDF guidebook material called a related surface “Domain II — Institutional Evidence Infrastructure (Evidence Intake)”. That earlier numbering and terminology belongs to a retired documentation structure and should not be used as the current domain taxonomy.

## 4. Core subsystems and their responsibilities

### 4.1 Evidence Acquisition overview and Sources

The overview service merges two different classes of information:

1. process-local runtime metadata (registered engines/providers, runtime health and bridge observations); and
2. persisted workspace Provider Connection aggregates and workspace-scoped Evidence Registry counts.

The read-only projection deliberately avoids provider runtime hydration, stale-sync recovery, PSC repair and provider network I/O. Runtime metadata is best-effort: failure to read it must not suppress saved workspace connections or the canonical Registry summary.

The overview exposes, among other fields:

- configured, connected, healthy and verified connection counts;
- active/synchronizing and failed connection counts;
- configured provider types;
- synchronization attempts, successful attempts and failed attempts;
- evidence package counts;
- engine registration/health/entitlement summaries;
- provider definition/runtime metadata;
- Evidence Registry registered-record, batch, session and lifecycle aggregates.

The Sources page provides a more detailed, searchable provider directory. It keeps provider identity counts separate from connection-instance counts, and runtime registration/health separate from persisted connection states. The page states that it does not test connections, start synchronizations, acquire evidence or perform a live health probe.

**Interpretation rule:** never present runtime active-connection counters as the number of persisted workspace connections. They are distinct measures with distinct owners.

### 4.2 Provider Connections

Provider Connections is the operational control plane for saved workspace connections. Its API exposes overview, engine summary, connection listing, activity and connection detail, plus provider-specific test/create operations and lifecycle actions.

Observed lifecycle operations include:

- test provider connectivity/authentication;
- create a workspace Provider Connection;
- verify a saved connection;
- synchronize a saved connection;
- delete a saved connection;
- bind an approved Windows Agent installation/account to an eligible Desktop Provider Connection;
- complete cTrader OAuth and select an account granted to that OAuth identity;
- obtain a personalized MT4 bridge artifact for a connection where supported.

A provider test is not an evidence synchronization. The Desktop test implementation uses a temporary provider session and explicitly states that it does not synchronize evidence. Gateway test likewise returns a connectivity result with no evidence count or synchronization identifier. Financial test connects/authenticates without persisting a Provider Connection.

Creation has provider-specific exceptions. For example, some paired Desktop bridges require a persisted connection and generated pairing credential before they can authenticate; cTrader uses its OAuth lifecycle; Agent-native MT5 creation is deliberately inert on the hosted API and requires the approved local Agent path.

Verification is separate from synchronization. The API has an explicit Verify action. Synchronization requires the appropriate authenticated workspace operator, entitlement and strict acquisition/adapter/source gates. The Provider Connections UI disables Sync until the connection is recorded as verified.

Connection status, health, verification, adapter certification and Registry completion must remain separate facts. A connected or authenticated provider session is not proof that acquired records have been registered successfully.

### 4.3 Acquisition engines

The repository contains Desktop Trading, Gateway and Financial engine implementations and separate provider/adapter boundaries.

| Engine | Observed implementation and role | Current integration qualification |
|---|---|---|
| Desktop Trading Engine | Desktop provider catalogue, provider adapters/bridges, provider test and synchronization orchestration; also supports approved Windows Agent binding for selected providers. | Registered by the current Evidence Acquisition bootstrap. Provider readiness and live acceptance vary by provider. |
| Gateway Engine | Gateway provider registry, adapters/connectors and Provider Connections test/create/synchronize lifecycle. Interactive Brokers is handled through Gateway connection setup and the Agent selection UI explicitly directs IBKR to Gateway. | Gateway registration is explicitly deferred in the current Evidence Acquisition bootstrap, although Gateway Provider Connections code and engine components exist. Reporting must not imply the global bootstrap currently registers it. |
| Financial Engine | Financial acquisition engine, provider abstractions, registry and Financial-to-RawEvidence mapping into the UEA lifecycle. | Registered by the current Evidence Acquisition bootstrap. The overview describes this as a reserved financial capability and does not infer operational provider counts. |

The current bootstrap registers Desktop Trading Engine and Financial Infrastructure Engine. Its own source comment says Gateway registration is intentionally deferred. This is a material distinction between a coded engine/connection capability and registration in the global Evidence Acquisition Runtime.

### 4.4 Institutional Evidence Connectivity (IEC)

IEC is the institutional connectivity control plane used by organizations to describe and govern sources beyond standard trading-platform integrations.

Observed capabilities include:

- create, list and retire institutional profiles;
- inspect an institution's source topology;
- attach an existing PSC to a profile;
- declare relationships between source nodes;
- register an institution-owned HTTP(S) JSON API source;
- configure, test and decommission an institutional system connection;
- discover owner-declared child APIs and declared source capabilities;
- select source capability families;
- create, list and revoke scoped authorization grants;
- review material-change events.

Source test and capability discovery are not the same as evidence acquisition. The source listing route explicitly states that connection and capability discovery do not retrieve or register evidence. Changing an institutional source configuration invalidates previous health/discovery proof; the operator must retest and rediscover before downstream authorization can use the source.

An authorization grant is scoped to the selected source nodes/PSCs and can constrain operations, evidence families, record types, fields, source metric keys, authorized scope and time window. Credential and secret references are returned as redacted presence indicators rather than raw values. Grants can be revoked, with the lifecycle recorded.

IEC General Acquisition is the execution handoff for an explicitly authorized institution-owned source. The route delegates to the shared general-acquisition use case and is described as acquiring institutional source evidence and metrics into the canonical Evidence Registry. Its response includes canonical raw-evidence and source-metric references, along with route/source-contract outcomes and errors.

### 4.5 TTL Windows Agent

The Windows Agent is an additive customer-side Windows runtime for read-only discovery of supported Desktop trading applications and for approved, provider-specific local capabilities. It does not replace the Desktop Trading Engine, Gateway Engine, provider adapters, bridges, registries, UEA or PSC.

Observed lifecycle and control-plane responsibilities include:

1. local installation and first-run activation;
2. one-time human-readable activation code with a ten-minute expiry;
3. user-initiated code entry in TTL;
4. workspace-side review and explicit approval of the device;
5. authenticated outbound Agent transport and heartbeat;
6. privacy-minimized provider/installation inventory;
7. workspace-visible Agent register and revocation;
8. provider-specific readiness/account information where supported;
9. an explicit binding step associating a selected Agent installation/account to a Desktop Provider Connection.

The Agent uses a device identity/token separate from the user's TTL web session. The security design describes outbound-only transport, DPAPI-protected local key material, no customer-computer inbound listener, and no arbitrary shell/command execution from the cloud. The generic discovery projection excludes local filesystem paths, executable paths, process IDs and raw account identifiers.

A Desktop Agent binding is a discovery association, not provider verification. The binding contract returns `binding_status=discovery_bound` and `provider_verification_status=not_verified`. It rejects stale Agent heartbeat/inventory, changed inventory checksum, inactive/revoked Agents, unsupported or undetected providers, accounts outside the selected installation and environment mismatches.

The provider matrix documents ten Agent Desktop providers and explicitly excludes IBKR as Gateway-owned. Provider-specific native live acceptance remains outstanding for several providers; a local process or bridge listener is not itself a successful provider-authenticated session.

**Customer release status at this audit:** the repository's GitHub Releases endpoint returned no published releases. The Windows Agent page will expose a customer download only when it finds a non-draft, non-prerelease versioned release containing the installer, checksum and `BUILD-TYPE.txt` marker with value `signed-release`, and the installer URL/checksum pass validation. The page's fallback is to state that a signed installer is not yet published and to warn against distributing internal artifacts. Therefore do not describe the signed Agent installer as generally available on this audit basis.

## 5. Canonical data flow and handoffs

### 5.1 Trading provider path

1. A workspace operator selects the owning engine and provider, environment, connection name and requested evidence categories/synchronization profile.
2. Provider-specific onboarding supplies the necessary credential reference, secure OAuth lifecycle or connection-scoped bridge pairing. Credentials are not to be copied into guidebook examples or support messages.
3. Provider Connections tests the provider where the provider's lifecycle allows a pre-create test. The test is a connectivity/authentication check and does not ingest evidence.
4. Provider Connections creates and persists the workspace Provider Connection. The lifecycle may remain waiting for a bridge, OAuth completion or Agent binding, depending on provider.
5. The operator completes any provider-specific OAuth/bridge/Agent binding and runs Verify on the saved connection.
6. Synchronization is requested only when the connection and applicable entitlement/certification/source gates allow it.
7. The engine-specific acquisition path obtains provider data and translates it across the RawEvidence boundary. Gateway and Financial synchronization implementations route through UEA synchronizers; Desktop uses the established Desktop synchronization orchestrator.
8. The canonical evidence pipeline handles its owning normalization/canonicalization, integrity, deduplication and Registry handoff. Synchronization reports registered, duplicate, published and failed outcomes where the engine path provides them.
9. Evidence Registry owns the canonical registered evidence and recorded lifecycle state. Downstream verification/claims consume that evidence under their own domain rules.

### 5.2 Institution-owned source path

1. Workspace operator creates or selects an institutional profile.
2. The institution attaches an existing PSC or registers an institution-owned HTTPS JSON API source under the profile.
3. The source endpoint is tested and its declared capabilities are discovered. These actions do not yet acquire or register evidence.
4. The operator selects the source's explicit capability families and creates a source-scoped authorization grant that reflects the approved data, operations, fields, metric keys and time scope.
5. IEC General Acquisition executes against the selected source and grant.
6. The shared use case validates the grant and runtime scope, executes the authorized source operation and passes the resulting source evidence/metrics into the canonical Registry pathway.
7. The response reports canonical evidence and source-metric references, or bounded route/source-contract/acquisition errors.
8. If a provider dispatch is uncertain, the reconciliation workflow requires reviewed evidence and does not replay the provider request.

## 6. Data inputs, outputs and persistent records

### Inputs

- workspace and actor identity from authenticated TTL session and route authorization;
- provider, engine, environment and connection name;
- provider-specific credential reference or provider-managed OAuth/SDK authorization;
- synchronization profile and selected evidence categories;
- Agent activation code, approved device identity, current inventory snapshot, opaque installation/account references and selected environment;
- IEC institutional profile, source configuration, PSC identity, discovered capability snapshot, explicit authorization grant and approved acquisition scope.

### Outputs

- process-local engine/provider/bridge/runtime observations;
- saved workspace Provider Connection records and their status/health/verification/synchronization counters;
- Agent pairing, heartbeat, inventory, device lifecycle and binding projections;
- IEC institution profiles, source topology nodes, relationships, source configuration, capability declarations, authorization grants and event history;
- engine synchronization outcomes and canonical raw-evidence / source-metric references;
- canonical evidence records and their Registry lifecycle states.

### Data ownership rules

- Provider Connections owns the saved connection lifecycle.
- Runtime registries are process-local and may be unavailable after restart; they do not erase persisted connections.
- Agent identity and inventory are not a Provider Connection and are not a source of canonical evidence ownership.
- PSC owns source identity/context associations and provenance linkage.
- UEA and Evidence Registry own canonical evidence handling and registration.
- IEC topology and grants describe permitted source context and authorized scope; they do not replace the source's Provider Connection or the canonical Registry record.

## 7. Access, authorization and security boundaries

All operational routes are workspace-scoped. The reviewed APIs enforce workspace membership and route/capability policies. Provider Connections reads require membership and the Provider Connections page capability/entitlement. Connection changes and source I/O require workspace operator/owner rights. Separate engine entitlements govern Desktop, Gateway and Financial operations; a mapped standard-connector entitlement gates connection creation where configured.

The UI exposes only the operations available to the user's workspace role and effective subscription/feature entitlements. Read access to workspace projections is distinct from permission to create, verify, synchronize or delete a connection. IEC source registration, grant administration and General Acquisition have their own capability/entitlement controls. The internal reviewer appendix records the exact implementation keys; they are not part of the customer-facing explanation.

Security operating rules:

- Use server-side credential references, provider-managed OAuth or existing SDK boundaries. Do not place passwords, access/refresh tokens, API secrets or private keys in guidebooks, screenshots, examples or support bundles.
- Agent device credentials are separate from human web JWTs; the server persists token verifiers, not raw device tokens.
- Treat Agent inventory account identifiers as opaque references. UI labels are masked; do not reproduce native identifiers in guidebooks.
- Treat a successful local discovery/listener check as readiness evidence only, not proof of authenticated provider connectivity.
- Do not describe any workflow as enabled for customers unless its entitlement, provider-specific acceptance and release requirements are satisfied.

## 8. Operational procedures

### 8.1 Read acquisition coverage

1. Open Evidence Acquisition in the intended workspace.
2. Check configured, connected, healthy and verified connection counts separately.
3. Review the three engine cards, their entitlement, process registration and connection counts as separate signals.
4. Inspect the persisted source register for engine/provider rows and the counts attributed to each.
5. Review Evidence Registry volume and lifecycle distribution. Do not infer verification or publication from registration volume.
6. Review synchronization attempts, successes and failures as persisted Provider Connection statistics.
7. Use Refresh overview to obtain a new read-only projection. This action does not run a provider health probe or initiate synchronization.

### 8.2 Configure and synchronize a trading provider

1. Confirm the target workspace and that the acting user has operator/owner authority for connection changes.
2. Open Provider Connections and choose the correct engine. Do not select an engine based only on a familiar vendor name; use the current provider ownership decision and the route's engine.
3. Select the provider, environment, connection name, synchronization profile and evidence categories required for the intended scope.
4. Provide provider authorization using the documented provider-specific mechanism: secure server-side credential reference, OAuth/SDK authorization or a supported bridge.
5. Run the provider test where the provider lifecycle supports it. Interpret the result only as connectivity/authentication evidence.
6. Create the saved Provider Connection. Complete any waiting bridge, OAuth, Agent or account-selection step.
7. Open the saved connection, run Verify and inspect the returned checks/status.
8. Synchronize only after the saved connection is verified and all applicable engine, adapter certification, source-context and entitlement controls pass.
9. Inspect the recorded synchronization result and canonical Registry outcome. Investigate partial/failing registration separately from provider connectivity.

### 8.3 Enrol and bind a Windows Agent

1. Install the official signed customer release only when the Windows Agent page exposes a release that passes its signing/checksum gate. Do not distribute internal validation artifacts.
2. Run the Agent and obtain the time-limited activation code.
3. In TTL, open Desktop Provider Connections and enter the code in the Agent enrollment panel.
4. Review the device label, Agent version and public-key fingerprint, then explicitly approve the device.
5. Refresh the inventory after the Agent reports its first scan.
6. Select a supported provider, the exact installation and an account belonging to that installation. Confirm Demo/Live or other supported environment alignment.
7. Create or open the corresponding canonical Desktop Provider Connection and complete the explicit Agent binding.
8. Treat the result as discovery-bound only. Run provider verification through the Provider Connections lifecycle before any evidence synchronization.
9. Revoke retired or compromised Agents. Device revocation does not delete Provider Connections or previously registered evidence.

### 8.4 Register an institution-owned source through IEC

1. Open Institutional Connectivity and create/select the institution profile.
2. Attach the approved existing PSC or register the institution-owned HTTP(S) JSON API under the profile.
3. Test authorized connectivity and discover the source's declared capability contract.
4. Select only the required source capability families and review the source's record types, fields, operations, evidence basis and declared historical coverage.
5. Create a scoped authorization grant for the selected source. Confirm evidence families, record types, field allowlist, source metric keys, time limits, license/consent state, and credential/secret references.
6. Trigger General Acquisition only after the grant and runtime scope are valid.
7. Record the returned canonical evidence and metric references and review any route/source-contract errors.
8. Revoke the grant when authorization expires or is withdrawn; retain the lifecycle event.

## 9. State interpretation and failure handling

| Signal | What it means | What it does not prove |
|---|---|---|
| Provider registered | A provider definition is present in the process-local runtime catalogue. | A saved workspace connection exists or the provider is connected. |
| Connection configured | A Provider Connection record exists with a saved configuration. | Provider authentication or synchronization success. |
| Connected | The recorded provider connection reports a connected state. | Evidence has been acquired or registered. |
| Healthy | Recorded connection health is healthy. | The current provider data is complete or claim-sufficient. |
| Verified | The saved connection has a recorded successful provider verification state. | A synchronization has occurred or the Registry is complete. |
| Synchronizing | A provider synchronization is in progress. | The synchronization will finish successfully. |
| Certified | The provider/adapter has a certification state from the relevant certification mechanism. | Every connection to that provider is currently healthy or verified. |
| Agent active / heartbeat recent | Agent identity is active and recently reporting. | The broker session is logged in or the account is verified. |
| Discovery bound | A selected Agent, installation and masked account reference have been associated with the connection. | Provider verification has passed; the binding contract starts at not-verified. |
| Evidence registered | The canonical Registry has recorded an evidence record. | The record is verified or published unless its lifecycle explicitly says so. |

Common conditions to recognize:

- **Waiting for bridge:** a bridge-paired provider requires the existing provider bridge and connection-scoped pairing to become available before verification.
- **cTrader authorization pending/expired:** use the established OAuth start/complete and account-selection lifecycle; do not request raw tokens by chat or email.
- **Agent inventory stale/changed:** keep the Agent running and refresh its latest inventory; stale heartbeat, stale snapshot, checksum change or revoked device blocks binding.
- **Provider not detected / account mismatch:** verify the terminal installation, provider key, account-to-installation relation and environment. Never substitute a guessed account.
- **Adapter certification unavailable:** do not bypass the certification gate for acquisition. A pre-create verification path may exist without the later synchronization certification gate; these are intentionally distinct.
- **Diagnostics UI placeholder:** do not use the current Diagnostics page as evidence that runtime checks have completed.
- **No signed Agent release:** do not distribute internal test builds. Use only the release page's signed-release path once a qualifying release is published.

## 10. Internal reviewer appendix — audit findings and unresolved product decisions

<em>Internal review material — exclude this section from the customer-facing guidebook.</em>

These findings are intentionally separated from the public-facing guidebook narrative. They are not implementation authorization.

| ID | Severity | Finding observed on audited `main` | Documentation / product consequence |
|---|---|---|---|
| EA-01 | High | Diagnostics page renders “Institutional Module / Reserved for future implementation”, although a gated backend diagnostics read endpoint exists. | Do not document Diagnostics as an available operational console. The UI/endpoint projection needs a separately approved product backlog item. |
| EA-02 | High | Adapter Registry UI calls the legacy broker-adapters API and displays fixed “3 Operational • 7 Planned” labels, hard-coded sync/import/status rules and a static three-tier trust hierarchy. | It is not a reliable register of current adapter certification or provider readiness. Do not repeat those operational counts or tier labels as current product facts. PR #47 proposes a replacement but remains isolated and unmerged. |
| EA-03 | High | Evidence Acquisition bootstrap registers Desktop and Financial engines; its code comment says Gateway registration is intentionally deferred. Gateway Engine components and Provider Connections test/create/synchronize routes nevertheless exist. | The global overview can report a different runtime registration posture from Gateway Provider Connections availability. Domain documentation must describe the split until a product decision and verified acceptance reconcile it. |
| EA-04 | High | Desktop provider catalogue currently includes Interactive Brokers, while the Windows Agent provider matrix excludes IBKR and says it is Gateway-owned; the Agent selection UI directs IBKR to Gateway, and Gateway setup includes IBKR. | The authoritative engine/provider ownership map needs a product-owner decision. Do not treat the Windows Agent's ten-provider matrix as the full Desktop Engine catalogue or label IBKR unambiguously without resolving the conflicting paths. |
| EA-05 | Medium | Windows Agent Stage 4 provider plugins exist, but its provider matrix lists provider-native live acceptance still outstanding for multiple providers. The Stage 5 checklist remains unchecked even though Agent inventory binding API/UI and contract tests exist. | Describe the current binding as a partial/explicit discovery-binding capability. Do not declare full Stage 5 completion or general provider acceptance based only on code presence. |
| EA-06 | High | No published GitHub Releases were returned for the repository at the audit point; the Windows Agent page exposes the customer download only after release tag, installer, checksum and signed-release marker checks pass. | Customer installer is not evidenced as generally available on this source audit. Do not document the internal validation build as a customer download. |
| EA-07 | Medium | Existing Volume III/Volume IV PDF material calls the area “Institutional Evidence Infrastructure / Evidence Intake”, uses old subdomains such as Broker Connections, Import Center, Sync Center and Adapter Registry, and describes Tier I live broker API / Tier II historical broker file / Tier III manual evidence. | This legacy taxonomy and trust-tier wording do not map directly to the current product's UI, API and ownership model. Retain as historical publication content until each assertion has been reconciled; do not carry forward as current operational truth. |

### Findings explicitly not changed in this work

- No Diagnostics UI, Adapter Registry, engine bootstrap, provider taxonomy, Agent release, provider adapter, authorization, billing or backend code has been modified.
- PR #47 remains a separate draft implementation. Its changes are not treated as part of `main`.
- PR #49 delivered the initial public Guidebook Centre and Domain 01 reader. This revision removes implementation-version branding, serves the complete article on the first response, and aligns the reader with the TTL navigation shell. The customer-facing guidebook remains a draft until product-owner approval and witnessed live-workflow acceptance are complete.
- This revision does not change backend, database, schema, RLS, credential, entitlement, billing or provider lifecycle behavior. It changes documentation, guidebook rendering, reader metadata, routes for the publication asset and regression coverage only.

## 11. Internal reviewer appendix — acceptance checklist

<em>Internal review material — exclude this section from the customer-facing guidebook.</em>

This draft can proceed to product-owner review when the following are confirmed:

- [ ] Domain name and boundary are accepted as **Domain 01 — Evidence Acquisition**.
- [ ] The separation between overview/Sources projections and operational Provider Connections workflows is accepted.
- [ ] Desktop, Gateway and Financial engine descriptions reflect the intended and actual runtime boundaries.
- [ ] The IBKR/Desktop/Gateway ownership conflict is resolved or explicitly retained as an open decision.
- [ ] The Windows Agent's current release and provider acceptance status is rechecked before public publication.
- [ ] The IEC source authorization and General Acquisition handoff is accepted as described.
- [ ] EA-01 through EA-07 are accepted into a separate product audit/backlog, not silently folded into documentation.
- [ ] A live workspace walkthrough validates page names, labels and step-by-step procedures using approved test connections and non-sensitive data.
- [ ] Appropriate operator/member access checks and at least one supported provider lifecycle are witnessed.
- [ ] Reviewers approve the final wording and publication state before the guidebook is marked published.

---

## 12. Internal reviewer appendix — source register

<em>Internal review material — exclude this section from the customer-facing guidebook.</em>

The source links below are pinned to the reviewed `main` snapshot or to repository documentation. They are included so a reviewer can inspect the source of each product statement.

### Frontend surfaces

- [Evidence Acquisition overview](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/evidence-acquisition/page.tsx)
- [Evidence Acquisition page entitlement](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/evidence-acquisition/layout.tsx)
- [Sources page](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/components/evidence-acquisition/EvidenceSourcesClient.tsx)
- [Provider Connections engine view](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/components/provider-connections/ProviderConnectionsEngineClient.tsx)
- [Provider Connections overview](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/components/provider-connections/ProviderConnectionsOverviewClient.tsx)
- [Desktop provider setup](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/provider-connections/desktop/new/page.tsx)
- [Provider connection detail](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/provider-connections/%5BconnectionId%5D/page.tsx)
- [Windows Agent control-plane page](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/provider-connections/windows-agent/page.tsx)
- [Windows Agent enrolment panel](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/components/provider-connections/DesktopAgentEnrollmentPanel.tsx)
- [Windows Agent provider selection panel](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/components/provider-connections/DesktopAgentProviderSelectionPanel.tsx)
- [Institutional Connectivity page](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/institutional-evidence-connectivity/page.tsx)
- [Legacy Adapter Registry page](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/adapter-registry/page.tsx)
- [Diagnostics placeholder page](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/diagnostics/page.tsx)
- [Domain 01 entry in the Guidebook registry](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/lib/guidebooks.ts)

### Backend and lifecycle owners

- [Evidence Acquisition API routes](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/api/routes/evidence_acquisition.py)
- [Evidence Acquisition read-only projection and overview service](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/evidence_acquisition/service.py)
- [Evidence Acquisition engine bootstrap](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/evidence_acquisition/bootstrap.py)
- [Runtime provider registry](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/evidence_acquisition/provider_registry.py)
- [Provider Connections API routes and policy boundaries](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/api/routes/provider_connections.py)
- [Provider Connections application service](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/provider_connections/service.py)
- [Desktop Agent binding contract](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/provider_connections/desktop_agent_binding.py)
- [TTL Windows Agent API](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/api/routes/ttl_windows_agent_v1.py)
- [Institutional Evidence Connectivity API](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/api/routes/institutional_evidence_connectivity.py)
- [IEC General Acquisition API](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/api/routes/iec_general_acquisition.py)
- [Evidence Acquisition overview contract test](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/tests/test_evidence_acquisition_overview_contract.py)
- [Desktop Agent binding contract tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/tests/provider_connections/test_desktop_agent_binding.py)

### Windows Agent product documentation

- [TTL Windows Agent README](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/desktop/ttl-windows-agent/README.md)
- [Windows Agent implementation stages](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/desktop/ttl-windows-agent/docs/IMPLEMENTATION_STAGES.md)
- [Windows Agent Desktop provider matrix](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/desktop/ttl-windows-agent/docs/PROVIDER_MATRIX.md)
- [Windows Agent security model](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/desktop/ttl-windows-agent/docs/SECURITY_MODEL.md)

### Legacy guidebook material reviewed for reconciliation

- [Volume IV documentation methodology](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/pdf/guidebooks/volume_4/documentation_methodology.py)
- [Volume IV domain register](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/pdf/guidebooks/volume_4/ttl_domains.py)
- [Volume IV Domain II — Evidence Intake](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/pdf/guidebooks/volume_4/domain_2_evidence_intake.py)
- [Volume III — Institutional Evidence Acquisition](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/pdf/guidebooks/volume_3/evidence_acquisition.py)

---

**End of draft — Domain 01.**  
For a future customer publication, use only Sections 1–9 after the product owner approves the wording and validates the live workflows. Omit Sections 10–12. No implementation work is authorized by this document. Product findings remain separate until explicitly approved for remediation.
