# Notifications V2 — Event Catalogue v2 (Batch 2)

This catalogue extends [Event Catalogue v1](./NOTIFICATION_EVENT_CATALOG_V1.md) with 11 exact event contracts from source adapters already present in the product. It adds no new source emitter and does not translate technical event codes into proposed logical aliases.

## Batch 2 additions

| Source domain | Exact current event code | Technical entity | Audience | Recipient policy | Severity |
|---|---|---|---|---|---|
| `provider_reporting` | `PROVIDER_REPORT_SYNC_COMPLETED` | `provider_reporting_connection` | Workspace | Authenticated initiating actor | INFO |
| `provider_reporting` | `PROVIDER_REPORT_SYNC_COMPLETED_WITH_WARNINGS` | `provider_reporting_connection` | Workspace | Authenticated initiating actor | MEDIUM |
| `provider_reporting` | `PROVIDER_REPORT_SYNC_FAILED` | `provider_reporting_connection` | Workspace | Authenticated initiating actor | HIGH |
| `claim_operations` | `CLAIM_VERIFIED` | `ucs_claim` | Workspace | Authenticated actor | INFO |
| `claim_operations` | `CLAIM_PUBLISHED` | `ucs_claim` | Workspace | Authenticated actor | INFO |
| `claim_operations` | `CLAIM_LOCKED` | `ucs_claim` | Workspace | Authenticated actor | INFO |
| `claim_operations` | `CLAIM_REVIEW_RECORDED` | `ucs_claim_governance` | Workspace | Authenticated actor | Source-defined INFO/MEDIUM/HIGH |
| `claim_operations` | `CLAIM_DISPUTE_RECORDED` | `ucs_claim_governance` | Workspace | Authenticated actor | Source-defined INFO/HIGH |
| `claim_operations` | `CLAIM_CHALLENGE_RECORDED` | `ucs_claim_governance` | Workspace | Authenticated actor | Source-defined INFO/HIGH |
| `claim_operations` | `CLAIM_GOVERNANCE_STATUS_CHANGED` | `ucs_claim_governance` | Workspace | Authenticated actor | Source-defined INFO/MEDIUM/HIGH |
| `temporal_trust` | `TEMPORAL_REVALIDATION_REQUIRED` | `temporal_change_event` | Workspace | Authenticated actor | Source-defined MEDIUM/HIGH |

These definitions preserve the source adapter's technical entity names (`provider_reporting_connection`, `ucs_claim`, `ucs_claim_governance`, `temporal_change_event`). Logical entity aliases are not activated. Claim review/dispute/challenge event names remain the exact currently persisted technical event codes; the catalogue does not rename them to proposed logical event names.

## Explicit exclusions and deferred events

- `CLAIM_APPROVAL_RECORDED` remains an observed implementation-only code and is not added to the active catalogue.
- `PROVIDER_SOURCE_CONTEXT_CREATED`, `PROVIDER_SOURCE_CONTEXT_DISCOVERY_UPDATED` and `PROVIDER_SOURCE_CONTEXT_STATE_CHANGED` remain outside the active catalogue. Their candidate dispositions do not authorize semantic mapping of generic state changes to established/degraded/revoked events or activation of the PSC critical-severity mapping.
- Evidence Acquisition and Evidence Registry candidates remain conditional; current source ownership, duplicate suppression, durable identities and recipient assignments are not established.
- Trust Intelligence, IEC and IIS notifications remain deferred pending their own source-owned publisher and outbound-recipient contracts.
- Temporal revalidation completion remains deferred because no persisted completion event contract is implemented.
- No source-projector allowlist expansion is made: it remains exactly eight source-outbox contracts.
- The candidate registry remains `0.2.0-candidate`, non-frozen, non-runtime-effective and `report_only`. These additions catalogue already-existing direct publishers; they do not mark the candidate registry frozen or enable a new source publisher.

## Identity, recipients and delivery

- Provider Reporting prefers its persisted synchronization/session identity. A request UUID fallback is not a cross-request retry guarantee; no global exactly-once guarantee is claimed.
- Claim lifecycle notifications retain the immutable audit identity plus workspace/claim/version. Governance records retain the persisted record/hash identity; status-change notifications retain the source audit identity.
- Temporal Trust retains the persisted Temporal event ID and only publishes when the source result indicates material revalidation and affected claim versions.
- Recipients remain the authenticated initiating actor, verified by the existing workspace-scoped publisher. No claim-owner, reviewer, administrator or workspace-wide fan-out is introduced.
- Email remains subject to workspace policy and recipient consent; no email dispatcher is activated in Batch 2. Email delivery remains Batch 3.
- Realtime 02C/02D delivery, database migrations, source-projector changes and legacy Notifications V1 modifications are outside this catalogue extension.
