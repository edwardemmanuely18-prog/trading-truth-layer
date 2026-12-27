# PTL Account Profile Architecture and Evidence Mapping Specification

**Status:** Phase 1 implementation contract  
**Subject type:** `ACCOUNT`  
**Scope:** Account profiles only. Fund and Strategy profile architectures are explicitly deferred to their own release phases.  
**Reference implementation:** Existing validated Institution profile and its twelve-pillar workspace.

## 1. Purpose and design boundary

A Provider Account is a canonical, workspace-scoped financial account identity observed by Institutional Source Topology. It is not an Institution, Fund or Strategy. The PTL Account profile must describe the account itself and may reference other subjects only through explicit, effective-dated relationships.

This phase extends the existing Account profile from its current eight-section composition contract to a twelve-pillar assessment framework. The eight sections remain intact and continue to govern which profile sections are included in an internal draft. Twelve pillars are a separate assessment/navigation contract; selecting a section does not imply that a pillar has evidence or that an assessment has been completed.

The Institution twelve-pillar definitions and claim projections remain unchanged.

## 2. Canonical subject and source authority

- Canonical identity authority: Institutional Source Topology `workspace_accounts`.
- Account subject identity: `workspace_id + workspace_account_id`.
- Provider/source authority: active `PROVIDER_CONNECTION` and `PROVIDER_SOURCE_CONTEXT` bindings owned by Institutional Source Topology.
- Native provider account identifiers remain masked in PTL projections. They are never used as PTL subject identity.
- Provider connection presence does not establish legal ownership, beneficial ownership, broker-account reconciliation, fund membership, strategy allocation or regulatory status.
- No provider-specific allowlist is permitted. Future provider and source-context implementations must enter through the same topology contract.
- PTL must not reconnect providers, modify credentials, alter source bindings or reconcile BrokerAccount records as a side effect of profile or pillar reads.

## 3. Account profile composition sections (existing contract)

The following eight section IDs and their current order remain unchanged:

1. `account_identity`
2. `account_provider`
3. `account_association`
4. `account_ownership`
5. `account_mandate`
6. `account_connections`
7. `account_documents`
8. `account_access_disclosure`

These sections define the internal draft composition only. They are not assessment outcomes and must not be renamed to the twelve pillar IDs.

## 4. Account twelve-pillar assessment architecture

Every Account has the following subject-specific pillar catalogue. Pillar IDs are stable, versioned domain identifiers and do not reuse Institution pillar titles.

| No. | Pillar key | Title | Assessment scope |
|---|---|---|---|
| 01 | `ACCOUNT_IDENTITY` | Account Identity & Classification | Canonical account identity, provider reference (masked), account type, currency, platform, Demo/Live environment and verified identity state. |
| 02 | `ACCOUNT_OWNERSHIP` | Legal Ownership & Beneficial Holders | Legal holder, beneficial owners, legal entity, ownership structure and evidence. No ownership is inferred from provider connectivity. |
| 03 | `ACCOUNT_PROVIDER` | Provider, Broker & Custodian | Provider, broker, custodian, service relationship and independently evidenced regulatory context. |
| 04 | `ACCOUNT_CONFIGURATION` | Account Configuration & Permissions | Account settings, authorized operations, access rights, supported instruments and restrictions. |
| 05 | `ACCOUNT_MANDATE` | Investment & Trading Mandate | Permitted investment activity, objectives, applicable mandate and operating restrictions. |
| 06 | `ACCOUNT_FUNDING` | Funding, Balances & Valuation | Deposits, withdrawals, cash balances, available funds, equity, valuation basis and timestamps. |
| 07 | `ACCOUNT_HOLDINGS` | Holdings & Portfolio Composition | Positions, instruments, exposures, asset allocation and portfolio composition. |
| 08 | `ACCOUNT_EXECUTION` | Trading & Execution Integrity | Orders, fills, execution records, transaction history, trade lifecycle and slippage. |
| 09 | `ACCOUNT_RISK` | Risk, Margin & Exposure | Leverage, margin, drawdown, concentration, liquidation exposure and risk limits. |
| 10 | `ACCOUNT_ALLOCATION` | Fund & Strategy Allocation | Explicitly linked funds/strategies, capital assignment, allocation percentages and attribution. |
| 11 | `ACCOUNT_AGREEMENTS` | Agreements, Fees & Disclosure | Account agreements, commissions, fees, applicable disclosures and documentary evidence. |
| 12 | `ACCOUNT_CONNECTIVITY` | Connectivity, Reconciliation & Audit | Provider connectivity, source bindings, synchronization, BrokerAccount reconciliation and audit history. |

All twelve Account pillars are domain pillars. Account P12 is **not** the Institution's Trust Intelligence synthesis. Account P12 must not invoke Institutional Trust Intelligence or any numeric-P12 special case.

## 5. Pillar inspection workspace

Reuse the existing six-section PTL pillar inspection shell:

1. Overview
2. Analytics
3. Events Timeline
4. Evidence, Market & Dependencies
5. Investigations
6. Claim Governance

The shell is reusable navigation/presentation infrastructure, not a shared evidence store. Each section must display Account-scoped data only when an exact Account-to-source/claim mapping is available. If an owning TTL domain has no Account-scoped projection, show an explicit unavailable/not-mapped state; never call an Institution-only projection and silently reuse its records.

Exact claim-version readers may only be reused after the API proves that the selected claim version is attributable to the exact workspace Account. A claim's presence in the same workspace is not sufficient.

## 6. Claim and evidence attribution contract

Canonical Claim Operations remains the owner of claim identity, lifecycle, version, canonical evidence, analytics and verification. PTL is a read-only projection of that authoritative data.

### 6.1 Canonical Account scope on new claims

- The Claim Builder's selected Account value must be `workspace_account_id`, not the provider's native `provider_account_id`.
- `account_ids` in newly authored UCS claim scope stores canonical workspace Account IDs.
- The UI must continue to display a human-safe provider/account label and masked native reference.
- Draft edit loading must safely resolve legacy `account_ids` values: only translate a legacy native provider identifier when it resolves to exactly one Account in the current workspace. If it is ambiguous or unresolved, preserve it as unresolved and require the author to correct the scope; do not silently select a different Account.
- Scope resolution and claim-version persistence must preserve the exact selected Account IDs in the canonical claim version and its hash/snapshot contract.
- Empty `account_ids` retains existing Claim Builder “All eligible accounts” semantics and is a workspace/aggregate scope, not an individual Account scope.

### 6.2 Individual Account attribution

A claim version may be marked `DIRECT_ACCOUNT_SCOPE` for one Account only when:
- Its canonical scope explicitly includes exactly one Account ID that resolves to the current `workspace_account_id`; and
- It has no additional Account IDs; and
- It has no IEC parent/child connection boundary mixed into the same scope; and
- The claim belongs to the same workspace and an exact version is addressable.

For legacy claim versions, a bare native provider Account ID can resolve to a canonical Account only when the value is unique across that workspace's canonical account inventory. If multiple provider/environment identities share that native ID, it is ambiguous and must not be attributed directly.

### 6.3 Aggregate, mixed and related evidence

- More than one Account in the scope: `AGGREGATE_ACCOUNT_CONTEXT`; it is not direct Account evidence.
- Account plus IEC source connection scope: `MIXED_SOURCE_CONTEXT`; it is not direct Account evidence.
- All Eligible / empty account scope: workspace aggregate; it is not automatically mapped to every Account.
- IEC-only claims are not Account claims.
- Claim-level scope alone cannot prove that a particular evidence item belongs to an Account inside an aggregate/mixed claim. Such evidence remains aggregate/related unless the canonical evidence item contains exact, validated per-Account provenance.
- If a direct Account mapping is unavailable, the UI must not show it as an Account's verified or direct claim.
- Account and IEC evidence may coexist within one claim, but source identity and provenance remain separate.

### 6.4 Account pillar-to-claim mapping

The Account pillar catalogue is Account-specific and may map multiple canonical Claim Operations claim types to one Account assessment pillar where the mapping is explicitly defined. A canonical claim is never re-labelled or rewritten to fit an Account pillar. The Account projection must return:
- canonical `claim_type` and original canonical `pillar_number`;
- mapped Account `pillar_key`/number;
- exact claim ID and version;
- `DIRECT_ACCOUNT_SCOPE`, `AGGREGATE_ACCOUNT_CONTEXT` or `MIXED_SOURCE_CONTEXT` attribution;
- lifecycle and visibility;
- exact source/provenance summary and limitations.

Only direct Account scope contributes to the Account pillar's direct mapped-claim count. Aggregate and mixed claims may appear separately as contextual references, not as direct evidence. No score, sufficiency outcome, Trust Intelligence state or TVS result is recomputed by PTL.

## 7. Relationship contract

Relationships are independent of profile sections and assessment pillars. They are explicit, workspace-scoped, effective-dated and auditable.

Account relationship types introduced in this phase:

| Source subject | Target subject | Relationship type | Meaning |
|---|---|---|---|
| INSTITUTION | ACCOUNT | `INSTITUTION_OPERATES_ACCOUNT` | Institution operates an Account, supported by evidence. |
| INSTITUTION | ACCOUNT | `INSTITUTION_ADMINISTERS_ACCOUNT` | Institution administers an Account, supported by evidence. |
| INSTITUTION | ACCOUNT | `INSTITUTION_OVERSEES_ACCOUNT` | Institution oversees an Account, supported by evidence. |
| FUND | ACCOUNT | `FUND_HOLDS_ASSETS_THROUGH` | Fund holds assets through the Account, supported by evidence. |
| STRATEGY | ACCOUNT | `STRATEGY_EXECUTES_THROUGH` | Strategy executes through the Account, supported by evidence. |

The provider itself remains sourced from Institutional Source Topology, not represented as a PTL subject. No relationship is created just because an Account uses a provider connection. These relationship types require explicit evidence and do not infer beneficial ownership or legal holder identity.

## 8. Shared six-section data authority

| Pillar workspace section | Account-specific authority / rule |
|---|---|
| Overview | PTL Account subject + safe Institutional Source Topology identity projection + explicit Account pillar mapping. |
| Analytics | DAS/TPS or the canonical owning TTL domain, only for exact Account scope and exact claim version. |
| Events Timeline | Temporal Trust or source event ledger with exact Account attribution. |
| Evidence, Market & Dependencies | Evidence Registry + Market Environment; keep exact per-Account provenance and distinguish aggregate/mixed references. |
| Investigations | IIS case records only where the case/subject association and access purpose explicitly include this Account. |
| Claim Governance | Canonical Claim Operations lifecycle/version and CEI/TVS availability for exact Account-mapped versions; PTL does not duplicate or recalculate those outcomes. |

## 9. Versioning and assessment separation

Maintain independent version axes:
- canonical PTL Account subject version;
- eight-section profile configuration version;
- Account pillar catalogue/contract version;
- canonical claim version and exact evidence snapshot version;
- relationship effective dates/version/audit record;
- independent assessment/verification record versions owned by their TTL domains.

Changing selected sections does not complete an assessment. Creating a draft snapshot does not approve, verify, publish or disclose it. Missing ownership, mandate, allocation, broker reconciliation or regulatory evidence remains unresolved.

## 10. Phase 1 acceptance criteria

1. Existing six Account subjects and their canonical workspace Account identities remain unchanged.
2. Existing eight Account profile sections continue to load and save.
3. All twelve Account-specific pillars render for active Account subjects.
4. Institution pillars, mappings, exact claim projections and Trust Intelligence P12 remain unchanged.
5. The Account directory and pillar workspace do not inherit IEC/Institution claim rows.
6. Only explicitly and uniquely Account-scoped claim versions are mapped as direct.
7. Multi-Account, mixed Account+IEC and All Eligible claims are never represented as direct Account evidence.
8. New Claim Builder selections persist canonical `workspace_account_id` values.
9. Ambiguous legacy native account IDs are not resolved to an arbitrary Account.
10. Account relationships require explicit effective-dated records and preserve workspace isolation.
11. Provider connections, source bindings, provider credentials and BrokerAccount reconciliation are not modified by the profile read/assessment implementation.
12. The Account implementation is validated against cTrader …8956 and at least one other provider type without provider-specific code paths.
13. Backend and frontend regressions pass; separate PR, production deployment and workspace acceptance are completed before Fund work begins.

## 11. Deferred phases

- Fund: a separate Fund-specific twelve-pillar catalogue, legal/vehicle structure and Fund evidence mapping. Fund must not retain the current reused Institution section contract once the Fund phase starts.
- Strategy: a separate Strategy-specific twelve-pillar catalogue, methodology, research, signal, portfolio construction and validation mapping.

These deferred phases must not change the validated Institution pillar architecture or the Account contract delivered by Phase 1.
