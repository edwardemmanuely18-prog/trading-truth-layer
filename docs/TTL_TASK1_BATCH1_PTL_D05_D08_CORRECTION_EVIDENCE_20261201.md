# Task 1 Batch 1 — PTL D05/D07/D08 Correction Evidence

Date: 1 December 2026

## Scope and boundaries

This change aligns PTL V2 page visibility and service enforcement to the approved D05 design, enforces the accepted D07 subscription-expiry boundary for new revisions and revalidation PASS, and constrains D08 recipient access to the currently supported named recipient classes. It does not activate Entitlements V2, create plan values or grants, publish a catalogue, create Paddle prices, change subscriptions, or deploy the application.

V1 assets are outside scope and are not changed. Billing V2 and Entitlements V2 catalogue/activation state are not changed. The narrow Entitlements V2 page-decision allowlist is extended only to expose the six D05 page decisions and six existing operation decisions to PTL UI gates. The code-side resource map is an expected target contract; `require_validated_resource_mapping` still requires an exact validated live database mapping when the feature is enabled.

## D05 page access

Six existing boolean page keys are used without duplicate keys:

- `feature.public_trust.page.fund_institution_strategy_profile.access`
- `feature.public_trust.page.public_claims_verification_records.access`
- `feature.public_trust.page.evidence_transparency_provenance.access`
- `feature.public_trust.page.trust_intelligence_disclosure.access`
- `feature.public_trust.page.institutional_reports_certificates_evidence_packages.access`
- `feature.public_trust.page.publication_sharing_disclosure_governance.access`

The PTL home composes these six independent decisions; it does not derive one page entitlement that grants all sections. Page access controls visibility only and never substitutes for actor authorization or operation entitlement.

## D05 operation keys and enforcement

The existing operation definitions are retained as the only operation keys in the PTL source contract:

- `feature.public_trust.profile.publish`
- `feature.public_trust.claims.publish`
- `feature.public_trust.provenance.read`
- `feature.public_trust.trust_disclosure.read`
- `feature.public_trust.institutional_reports.publish`
- `feature.public_trust.disclosure.manage`

Page reads use their exact page key. Evidence transparency and trust-intelligence disclosure reads additionally require `provenance.read` and `trust_disclosure.read` respectively. Publication draft/snapshot/review/approval and recipient grant issuance use `disclosure.manage`. Profile publication and new paid publication revisions use both `disclosure.manage` and `profile.publish`.

Profile authoring/configuration operations (subject create/update, relationship creation and profile configuration changes) have no verified approved D05 operation key in the current catalogue extract. They therefore fail closed while Entitlements V2 is enabled; no substitute key was invented. Protective relationship ending remains actor-authorized. Internal artifact generation also remains fail-closed until its artifact-type/issuer/audience allowlist and `institutional_reports.publish` mapping are validated. The generic `claims.publish` and `institutional_reports.publish` definitions are exposed but are not attached to operations whose source/resource semantics have not been proven.

The source-side resource map describes expected keys and resource identifiers only. No live DB resource mapping, plan value or effective grant is written or asserted by this package.

## D07

A new publication revision is treated as a new paid publication decision and now requires the current `disclosure.manage` and `profile.publish` checks. Revalidation PASS uses the same commercial checks because it restores external publication capability. Revalidation FAIL, suspension, withdrawal, expiry and recipient-grant revocation remain protective actor-authorized actions and are not blocked by subscription expiry.

This correction does not claim that automatic persisted publication expiry is implemented. The global source scan did not establish a PTL-specific scheduled expiry worker. The database state machine `ttl_ptl_apply_publication_transition_v2` was not found in the collected SQL source, so supersession and PASS/FAIL transition semantics still require database-source verification and acceptance.

## D08 and D09 recipient boundary

Supported D08 recipient classes remain `ALLOCATOR`, `REGULATOR`, `INDEPENDENT_AUDITOR`, `MANAGEMENT_REPRESENTATIVE`, and `INTERNAL_USER`, each with its purpose allowlist. `PUBLIC` and generic `AUTHORIZED_EXTERNAL` are not accepted. Every recipient grant requires an opaque registry reference. Bearer tokens remain header-only and stored as hashes; the recipient resolver must match the opaque reference hash, publication version, disclosure snapshot, audience, purpose, source profile version, expiry and revocation state before returning a payload. The access event is written by the resolver in the same transaction as a successful resolution.

The IIS grant and PTL recipient grant remain distinct authorization layers. This package does not change IIS handoff eligibility or its two-person distribution-approval workflow.

## SQL source staging

SQL 015 is a read-only D08 preflight. SQL 016 is a forward-only D08 apply. SQL 017 is a read-only postcheck. They are staged source files only. The installer copies and hash-verifies them; it does not invoke `psql`, Neon, SQL clients or execute any SQL.

The scripts contain strict guards for database name `ttl244_acceptance`, operator role `neondb_owner`, expected PTL tables/constraints, the SQL-005 recipient resolver baseline, and unsupported recipient records. SQL 016 stops if unsupported PUBLIC/AUTHORIZED_EXTERNAL records exist; it does not delete or reclassify those records. It must not be run against production. Because the former isolated acceptance branch is currently missing, none of these SQL scripts is authorized to run until an isolated acceptance environment has been recreated/verified and a separate execution authorization is given.

## Route and authorization preservation

The route-policy inventory retains 39 internal PTL routes and 39 distinct Authorization V2 policy IDs, plus the separate public recipient bearer route. Global counts remain 619 route registrations and 615 unique method/path pairs. Authorization V2 actor policy, workspace scope, recipient grant and PTL commercial entitlement are separate checks.

## Acceptance still required

This patch does not close PTL runtime acceptance. The following remain separate:

- full user-repository pytest regression and frontend TypeScript validation;
- HTTP tests for recipient identity, audience, purpose, missing/mismatched opaque reference, expiry and revocation, rate limiting and response headers;
- PostgreSQL `ttl_app_runtime` / RLS positive and negative actor-spoof tests;
- read-only verification of current catalogue resource mappings and exact transition-function source;
- any eventual isolated execution of SQL 015/016/017, only after the acceptance branch has been recreated and separately authorized;
- later live browser acceptance, deferred until the user-authorized activation stage.

No production database state is inferred from the historical isolated SQL 006 PASS evidence.
