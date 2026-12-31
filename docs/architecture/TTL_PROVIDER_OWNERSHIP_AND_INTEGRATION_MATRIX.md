# TTL Provider Ownership and Integration Matrix
## LPC-01 supporting decision record

- Status: Proposed target ownership
- Date: 2027-01-01
- Scope: The 15 planned providers across TTL's three evidence acquisition engines

This matrix is the target architecture. An integration mode marked "candidate" must be confirmed against the customer's product edition, vendor agreement, deployed version, API entitlement, regional availability and network topology. A generic transport adapter or an application-discovery plugin does not establish a completed provider integration.

## 1. Canonical ownership

| Engine | Canonical provider | Preferred initial integration mode | LPC requirement | Platform/deployment notes | Key acceptance gate |
|---|---|---|---|---|---|
| Desktop Trading | MetaTrader 4 | Existing connection-scoped EA/TTL bridge | Optional for discovery, device lifecycle and bridge readiness | Provider terminal is Windows-oriented; validate actual terminal environment | Preserve current bridge; live pairing, account selection, multi-terminal isolation |
| Desktop Trading | MetaTrader 5 | Existing outbound EA/TTL bridge | Optional for discovery, consent and local readiness | Native MetaTrader5 Python package is Windows-specific; current hosted path avoids importing it | Preserve EA flow; consented read-only inspection; account/terminal binding |
| Desktop Trading | cTrader | Existing TTL-managed OAuth/Open API | Normally no | Cloud-first; local connector may support discovery but must not be required for API access | OAuth refresh/rotation, explicit account selection, environment and permission checks |
| Desktop Trading | NinjaTrader | Native AddOn / local bridge | Yes for local AddOn path | Windows/.NET runtime; do not advertise native macOS support without a separate supported provider interface | Authenticated AddOn handshake, scoped account snapshot, reconnect and read-only evidence |
| Gateway | Interactive Brokers (IBKR) | Local TWS / IB Gateway socket API | Yes | Windows and macOS bridge target; official SDK bundling has a separate redistribution/commercial-use gate | Paper acceptance, explicit environment/account checks, read-only API, verified vs synchronized separation |
| Gateway | Match-Trader | Broker API v2 REST/gRPC | Normally no | Direct cloud path preferred; private relay only if customer topology requires it | Contract and Broker API v2 entitlement; REST/gRPC auth, stream and account scope |
| Gateway | DXtrade | Authorized REST/WebSocket/FIX | Normally no | Direct cloud path preferred; relay conditional on private network | Customer-enabled API/FIX permissions, stream sequence/reconnect and account scope |
| Gateway | Rithmic | Vendor-authorized R|API+ or R|Protocol API | Conditional | Local SDK worker only where required by selected deployment; assess Windows/macOS/Linux support per SDK | Vendor conformance, entitlement, SDK licensing, session and account isolation |
| Gateway | CQG | Hosted WebAPI where contracted; Client API where required | Conditional | WebAPI is cloud/stream capable; Client API may require a local Windows client environment | Confirm CQG product/API contract, entitlements, subscription and supported data scope |
| Gateway | Trading Technologies (TT) | Authorized REST/FIX or approved server-side SDK | Conditional | Local .NET worker or Linux Core SDK only where the customer's approved integration requires it | Canonical Gateway ownership, TT access/SDK entitlement, session/account scope and evidence acceptance |
| Financial | Addepar | Authorized cloud API | Normally no | Cloud-first; customer-authorized scopes and secrets remain server-managed | API entitlement, least-privilege access, data scope, pagination and source provenance |
| Financial | FundCount | Approved API/report/export channel | Conditional | On-prem/private-cloud deployment may require an LPC private-network relay or file exchange | Confirm version, REST/OData/report interfaces, customer entitlement and file provenance |
| Financial | SimCorp One | Approved API/data service/file integration | Conditional | Deployment-specific; use a private relay only when the approved endpoint is inside the institution network | Confirm actual SimCorp One modules, data services, access scopes and vendor approval |
| Financial | SS&C Geneva | Vendor-approved API/report/file integration to be determined | Unresolved | No universal local/cloud mode assumed; depends on Geneva product/version and customer deployment | Obtain vendor/customer interface documentation and entitlement before implementation |
| Financial | Bloomberg AIM | Bloomberg-approved and customer-entitled interface | Conditional | May use approved server/API, FIX or file mechanisms depending on service contract | Confirm AIM deployment, Bloomberg entitlements, data rights and approved connectivity |

## 2. Current repository ownership observations

Static inspection of the current `main` tree identified the following items to preserve and reconcile:

| Provider | Existing repository observation | Target treatment |
|---|---|---|
| MT4 | Desktop Trading Engine adapter and bridge; Windows Agent provider discovery/bridge lifecycle | Keep Desktop canonical; connector reuses existing contracts |
| MT5 | Desktop Trading Engine adapter and bridge; consent-gated Agent discovery | Keep Desktop canonical; preserve outbound EA acquisition |
| cTrader | Desktop Trading Engine Open API/OAuth adapter and TTL token lifecycle | Keep Desktop canonical; cloud-first, LPC optional |
| NinjaTrader | Desktop adapter, bridge and Agent AddOn readiness support | Keep Desktop canonical; implement/validate local worker path |
| IBKR | Dedicated Gateway Engine adapter/paired bridge plus legacy Desktop adapter references; separate cross-platform desktop bridge | Gateway canonical; preserve old references until route/data/connection compatibility audit |
| Trading Technologies | Desktop adapter/catalogue and Agent Desktop discovery references | Gateway canonical target; compatibility audit before moving registrations or persisted provider keys |
| Match-Trader, DXtrade, Rithmic, CQG | No provider-specific LPC implementation was established by this architecture review | Gateway vendor/API discovery required |
| Addepar, FundCount, SimCorp One, SS&C Geneva, Bloomberg AIM | No dedicated provider-specific Financial Engine adapters were established in the inspected adapter directory | Financial provider discovery and interface confirmation required |

The findings above are a repository tree/source inspection, not a live runtime acceptance test. They do not invalidate existing integrations; they identify where canonical ownership and implementation maturity need to be verified.

## 3. Integration mode selection rules

Choose the least complex mode that satisfies the customer's real deployment and data-access requirement:

1. Prefer a vendor-supported direct cloud API when the customer authorizes it and the endpoint can be securely reached.
2. Use a provider-local worker when the API requires a local application, local socket, desktop AddOn, native SDK, OS-specific runtime or customer-local credential/session context.
3. Use an institutional on-premises relay when a provider endpoint or approved report source is reachable only from the institution's private network.
4. Use controlled file exchange only when the customer/vendor supports it; preserve original bytes, file hash, source identity, acquisition timestamp and import provenance.
5. Do not use screen scraping, browser-profile extraction, process-memory inspection or credential harvesting as substitutes for an official provider interface.

## 4. Provider maturity vocabulary

These terms must not be conflated:

- **Catalogued:** appears in TTL's provider catalogue with canonical engine ownership.
- **Transport available:** a generic API/socket/FIX/file transport exists; this is not a provider implementation.
- **Adapter implemented:** provider-specific operations map to the canonical engine contract.
- **Authorized:** vendor/customer credentials, scopes and entitlements have been accepted.
- **Verified:** canonical engine verification contract passed for the selected connection and account.
- **Evidence acquired:** requested evidence was received.
- **Evidence validated:** canonical validation, integrity and provenance checks passed.
- **Operational:** product-wide capability passed provider-specific acceptance and release gates.
- **Workspace action required:** one particular workspace still needs authorization, pairing, account selection or configuration.

A provider may be catalogued while its adapter is unimplemented. An LPC device may be enrolled while no provider is authorized. A provider can be operational product-wide while an individual workspace remains unconfigured.

## 5. Required discovery record before provider implementation

For each provider, create a versioned discovery record containing:
- Vendor product and edition, version and deployment model.
- Canonical engine owner and any legacy provider IDs/registrations.
- Vendor-published API/SDK documentation and exact interface selected.
- Required vendor/customer entitlements, licences and approvals.
- SDK redistribution and commercial-use terms.
- Authentication flow and credential ownership.
- Windows/macOS/Linux compatibility of the chosen integration.
- Network topology, endpoints, proxy/private-network requirements and certificate expectations.
- Supported evidence categories and explicit out-of-scope operations.
- Account/environment selection and authorization semantics.
- Rate limits, pagination, streaming sequence and reconnect behavior.
- Source timestamps, identifiers, data rights and provenance requirements.
- Security threat review, test evidence and vendor/customer acceptance owner.

Do not mark an adapter operational until this discovery record and the relevant tests are complete.
