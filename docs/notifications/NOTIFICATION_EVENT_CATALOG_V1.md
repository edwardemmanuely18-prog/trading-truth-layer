# Notifications V2 — Event Catalogue v1

This is the bounded catalogue of notification events that already have source publishers or durable source-outbox contracts. It is not the Batch 2 expansion list. New event codes require an approved source transition, workspace/recipient policy, idempotency contract and tests before publication.

| Source domain | Event code | Audience | Recipient policy | Severity | Publisher path | Icon category |
|---|---|---|---|---|---|---|
| `provider_connections` | `PROVIDER_CONNECTION_SYNC_COMPLETED` | Workspace | Authenticated initiating actor | INFO | Direct recipient enqueue | Provider |
| `provider_connections` | `PROVIDER_CONNECTION_SYNC_COMPLETED_WITH_WARNINGS` | Workspace | Authenticated initiating actor | MEDIUM | Direct recipient enqueue | Provider |
| `provider_connections` | `PROVIDER_CONNECTION_SYNC_FAILED` | Workspace | Authenticated initiating actor | HIGH | Direct recipient enqueue | Provider |
| `feedback_centre` | `FEEDBACK_CUSTOMER_RESPONSE_SENT` | Workspace | Feedback submitter | INFO | Direct inbox trigger | Feedback |
| `feedback_centre` | `FEEDBACK_SUBMITTED` | Platform | Active feedback-triage grants | INFO | Source projector | Feedback |
| `market_environment` | `MARKET_ENVIRONMENT_ACQUISITION_COMPLETED` | Workspace | Original requester | INFO | Source projector | Market activity |
| `market_environment` | `MARKET_ENVIRONMENT_ACQUISITION_FAILED` | Workspace | Original requester | HIGH | Source projector | Market activity |
| `administration` | `EVIDENCE_REQUEST_SUBMISSION_RECEIVED` | Workspace | Request owner or assigned reviewer | INFO | Source projector | Evidence |
| `administration` | `EVIDENCE_SUBMISSION_REVIEWED` | Workspace | Request owner or designated internal owner | Source-defined INFO/LOW/MEDIUM | Source projector | Evidence |
| `administration` | `WORKSPACE_INVITATION_ACCEPTED` | Workspace | Original inviter or active administrator | INFO | Source projector | Administration |
| `administration` | `WORKSPACE_MEMBER_LIFECYCLE_CHANGED` | Workspace | Active workspace administrator or affected member | INFO | Source projector | Administration |
| `administration` | `WORKSPACE_ACCESS_PROFILE_ASSIGNED` | Workspace | Affected member | INFO | Source projector | Administration |
| `administration` | `ELEVATED_PERMISSION_DECISION_RECORDED` | Workspace | Original requester | INFO | Source projector | Security |

## Routing and safety invariants

- Workspace source events remain workspace-scoped; platform feedback is a distinct platform audience and uses explicit active feedback-triage grants.
- Recipient snapshots are sealed at source-event time. The projector never chooses new recipients based on current role names.
- Current unresolved IEAN reviewer/owner assignments remain fail-closed and are not silently mapped to workspace administrators.
- Event identity and payload hashes remain immutable. Existing publisher idempotency rules are unchanged.
- Read/unread/archive state is personal inbox state; it does not mutate source records.
- Email delivery remains subject to workspace policy and explicit recipient consent. This batch does not activate the email dispatcher; end-to-end email delivery is Batch 3.
- The catalogue contains no inferred events. Claims, billing, reports, certificates and additional security events are proposed for Batch 2 and must receive explicit contracts before their publishers are enabled.

## Operational recovery

The source projector is a dedicated process and never runs inside the API process. Its Render worker definition runs a read-only deployment preflight as the dedicated `ttl_notifications_source_projector_worker` role before starting the bounded, lease-fenced worker. The worker has no direct table access to protected notification/source tables and does not use the email dispatcher.
