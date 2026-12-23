# MT5 Windows Agent — certification crosswalk v1

**Status:** implementation and automated contract validation have passed; live MT5 acquisition and production registry certification are not yet complete.

**Repository:** `edwardemmanuely18-prog/trading-truth-layer`  
**PR:** [#35 — MT5 Agent post-create routing and workspace-scoped ingestion](https://github.com/edwardemmanuely18-prog/trading-truth-layer/pull/35)  
**Reviewed source commit:** `6f4e6853d8a2ca321abe322bd34ec55897296d3e`  
**Source manifest:** [MT5_WINDOWS_AGENT_SOURCE_MANIFEST_V1.json](MT5_WINDOWS_AGENT_SOURCE_MANIFEST_V1.json)  
**Manifest SHA-256:** `1eadc0916b2fb7d2f72143f0c052c9edf0e9e6681b44836a21e35ebd340676d2`

## 1. Exact certification identity

| Field | Required value |
|---|---|
| Acquisition engine | `desktop_trading` |
| Provider code | `mt5` |
| Adapter key | `mt5_windows_agent_native` |
| Adapter display name | MetaTrader 5 — Windows Agent Native |
| Source reference | PR #35, commit above, manifest linked above |
| Source digest | Manifest SHA-256 above (the per-file SHA-256 entries are in the manifest) |

This identity must be used consistently in the adapter record and the exact adapter-level entitlement resource mapping. A legacy hosted MT5 adapter or a generic Desktop adapter must not be substituted.

## 2. Source-to-contract crosswalk

| Stage | Implementation | Contract / evidence |
|---|---|---|
| Local discovery | `desktop/ttl-windows-agent/src/ttl_windows_agent/mt5_acquisition.py`, `provider_plugins.py`, `inventory_projection.py` | Requires explicit local read-only discovery consent; uses opaque installation/account references and selected terminal inventory. |
| Terminal identity | `mt5_acquisition.py` | Rechecks executable path and running process before and after initialization; requires the selected account to belong to that installation and match the selected Demo/Live environment. |
| Native MT5 adapter | `mt5_runtime/adapters/mt5_adapter.py` | Attaches to the already-running terminal with `initialize(path=...)`; does not call `login()`; normal acquisition uses observation/history APIs and does not issue orders. |
| Normalization and privacy | `mt5_runtime/normalizer.py`, `mt5_acquisition.py` | Removes secrets and local terminal paths; replaces raw account identifiers with the selected HMAC reference. The required Account Evidence name is populated with the masked inventory label (for example, `Account ••••0167`), never the owner name. |
| Category enforcement | `backend/app/mt5_evidence_scope.py` | Server-side scope is re-applied after translation. Unselected evidence families are removed. USER and ACTIVITY are not supported MT5 categories. |
| Command authorization | `backend/app/api/routes/ttl_windows_agent_v1.py` | Verifies Agent bearer and the database-claimed command, exact installation/account binding, environment, categories, evidence hash and selected account before accepting results. |
| Source binding | Same route plus Provider Source Context service | Confirms the saved Agent binding and the active Provider Source Context belong to the exact workspace and Provider Connection. |
| RLS isolation | `backend/app/core/rls_context.py` | Agent result processing receives only the workspace from the database-verified command claim; it receives no human-user or API-client identity. The temporary scope is cleared on exit. |
| Canonical translation | `desktop_trading_engine/translators.py` | Agent-shaped provider-neutral payload becomes a canonical `DesktopEvidencePackage`. |
| Canonical validation | `desktop_trading_engine/validators.py` | Validates canonical evidence identity, metadata and provenance before raw transport generation. |
| Raw evidence lineage | `desktop_trading_engine/raw_evidence_adapter.py` | Attaches workspace, `DESKTOP_TRADING_ENGINE` source provenance, synchronization identifiers and Provider Source Context reference; computes transport hashes. |
| Registry pipeline | `universal_evidence_adapter/synchronization/synchronizer.py` | Handles synchronization, deduplication, provenance, canonicalization and registry publication through the established UEA path. |
| Entitlement gate | `backend/app/api/acquisition_entitlement.py` | Acquisition requires validated engine, exact validated adapter, source reference and SHA-256, verified timestamp, and exact validated entitlement resource mappings. |

## 3. Supported MT5 evidence scope

The native Agent adapter exposes exactly these 15 supported categories:

`trades`, `orders`, `deals`, `positions`, `account`, `balance`, `equity`, `margin`, `buying_power`, `broker`, `server`, `terminal`, `symbols`, `prices`, `history`.

The selected categories are enforced in the Agent and re-enforced on the backend. Normal symbol collection is restricted to instruments referenced by acquired positions, orders, deals or history; it does not enumerate the entire terminal symbol universe. `user` and `activity` are deliberately excluded.

## 4. Security and privacy invariants

- No broker password is entered, stored or transmitted by the Agent acquisition path.
- The Agent attaches to the user’s already-running MT5 terminal; it must not silently log in or change the active account.
- Only the selected terminal process, installation reference and account reference are accepted.
- Raw account login/number is replaced with an HMAC pseudonym before the result leaves the customer computer.
- The canonical account display name uses the masked inventory label; unmasked or missing labels are rejected.
- The signed command’s selected evidence categories are authoritative; a client cannot expand the requested scope in the result.
- A successful result must have the expected canonical payload SHA-256 and match the saved Agent/installation/account/PSC binding.
- No write or trading API operation is part of acquisition.
- Registry writes remain workspace-scoped and carry the original Provider Source Context lineage.

## 5. Automated validation evidence

On the reviewed source commit, the following results were observed:

| Validation | Result |
|---|---|
| Agent tests — Windows / Python 3.11 | Passed |
| Agent tests — Windows / Python 3.12 | Passed |
| Agent tests — Ubuntu / Python 3.11 | Passed |
| Agent tests — Ubuntu / Python 3.12 | Passed |
| Agent frontend TypeScript validation | Passed |
| Agent backend contract suite | 78 passed, 4 warnings |
| Provider Connections backend regression | Passed |
| Evidence Acquisition backend projection | Passed |
| Entitlement/billing backend and frontend checks | Passed |
| Permanent remediation/TI backend and frontend checks | Passed |
| Windows executable build and `--version` smoke test | Passed |
| Inno Setup compile and installer experience assertions | Passed |

The signed-installer workflow ran in pull-request context. Its signing step was skipped for the tagged-release-only certificate path. It produced an `unsigned-internal-test` installer artifact (artifact `TTLWindowsAgent-18`, uploaded ZIP SHA-256 `52eb6e6625eb806081ce7a63ccb996c8bee96412a9eaec2cdaa664d932d280af`). **This is not a customer-signed release and must not be treated as one or installed by bypassing Windows warnings.**

## 6. Simulation is not live certification

The repository’s `CertificationEngine` currently labels the MT5 simulator run as `SIMULATION`. `MT5Simulator` accepts synthetic credential fields and returns fabricated trade rows. The engine then records canonicalization, registry and integrity stages as passed after merely receiving a non-null simulated payload. That path is useful for a simulation-level contract check only; it does not execute the Windows Agent, the actual MT5 terminal, the real canonical translator/UEA registry write or the production entitlement gate.

Consequently, neither the simulator nor CI alone is evidence of live MT5 acquisition.

## 7. Production registry snapshot — read-only

The latest read-only production query returned:

| Registry item | Observed state |
|---|---|
| `ttl_acquisition_engines_v2.desktop_trading` | `not_assessed` |
| MT5 adapter row (`mt5_windows_agent_native`) | Absent |
| Exact MT5 adapter entitlement mapping | Absent |

No production registry, entitlement mapping, grant, environment variable or database permission was changed during this work.

The strict gate must remain closed until the engine and adapter records and both exact entitlement mappings have been separately approved and applied. Do not create a validated record from the source crosswalk or simulator result alone.

## 8. Live acceptance still required

The remaining gate is a real acquisition from the paired Windows Agent using the customer’s currently running MT5 terminal, with all of the following captured:

1. A customer-distributable installer built from the reviewed source commit, signed with the approved Authenticode certificate, with its executable/installer signatures verified and SHA-256 recorded.
2. Agent installation and explicit local read-only consent; successful session verification for the selected installation, account and environment.
3. A controlled acceptance acquisition using an authorized path that preserves the existing entitlement checks. Do not bypass or temporarily weaken the production gate.
4. A successful result hash, selected category list, masked account reference and environment.
5. Evidence Registry receipts for the same workspace and Provider Source Context, carrying `DESKTOP_TRADING_ENGINE` provenance and the expected canonical evidence types.
6. A retry demonstrating safe deduplication/idempotency, plus a negative scope test showing no records escape the selected categories or workspace.
7. Inspection confirming that no raw login, password, local executable path or unmasked owner name was persisted.

Only after those results are reviewed should the engine validation state, adapter implementation status/verification timestamp, source digest and exact resource mappings be applied through the controlled production change process.

## 9. Release posture

PR #35 is the implementation and source-evidence vehicle. Vercel production remains paused; no Render or production deployment was triggered from this feature branch. The customer-facing release must be one consolidated release after code review, full CI completion, signed installer availability and the controlled certification decision.
