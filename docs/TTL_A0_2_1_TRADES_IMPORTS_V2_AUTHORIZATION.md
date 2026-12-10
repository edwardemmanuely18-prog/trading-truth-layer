# TTL A0.2.1 — Trade Ledger and Import API V2 Authorization

**Status:** Implementation patch; local installation and regression validation required.  
**Scope:** Backend trade and import routes only.  
**Prerequisite:** A0.1 must be installed and validated.

## 1. Objective

Move the live trade-ledger and import API routes away from legacy membership-role checks and onto the shared Administration V2 member-assignment authorization boundary.

Every request must resolve an authenticated, verified user, an active workspace membership, and one effective V2 member assignment before the route can read or mutate workspace data. Domain permissions are enforced separately from mere membership.

## 2. Route policy

| API surface | Required domain access |
|---|---|
| Trade list, trade metrics, strategy performance | `evidence_registry: read_only` |
| Create, update, delete trade | `evidence_registry: operating` |
| Trade CSV import | `evidence_acquisition: operating` |
| Import batch list / detail | `evidence_acquisition: read_only` |
| Import batch creation, upload, preview, confirm, reject | `evidence_acquisition: operating` |
| Webhook and stream-event ingestion | `evidence_acquisition: operating` |

The existing V1 commercial capacity enforcement remains in place. This batch changes authorization, not entitlement or billing authority.

## 3. Security corrections

- Removed the role-based `require_workspace_operator_or_owner()` helper from `trades.py`.
- Replaced legacy membership checks on trade routes with `require_v2_domain_access()`.
- Removed the unauthenticated `/debug/trades` endpoint.
- Applied V2 operating authorization to import preview, upload, confirm, reject, webhook, stream, and configuration routes.
- Applied read-only V2 authorization to import batch reads.
- Resolved workspace authorization for `/webhooks/trades` from its body `workspace_id`, and for `/imports/{import_id}` from the batch's workspace.
- Added/retained explicit preview-session-to-workspace checks on both current and legacy confirmation/rejection paths to prevent cross-workspace preview IDs from being used.
- Attributed ingestion writes to the authenticated V2 principal (`access.user_id`) rather than `None`.
- Removed debug statements that emitted raw trade/import rows or payloads.

## 4. Deliberate compatibility and behavior notes

### Machine-to-machine integrations

`POST /webhooks/trades` was previously unauthenticated. This patch now requires a TTL-authenticated, verified user with `evidence_acquisition: operating`. Existing external senders that post without a TTL bearer token will receive an authentication/authorization failure. A0.2.1 does **not** invent a machine credential scheme; IEC/service-principal and signed webhook authentication must be handled as a separate integration contract before those senders are re-enabled.

### Existing workspaces without an effective assignment

A0.1 deliberately fails closed when a membership has no effective V2 assignment. Franc's workspace 13 currently has one active owner membership and zero V2 assignments. This package does not backfill or infer any role. After these guards are active, Franc will not pass this V2 boundary until a separately approved V2 owner baseline assignment is provisioned. The legacy `owner` string is not converted into operating access.

The A0.1 workspace-owner baseline is read-only for evidence acquisition and evidence registry, with operating administration access. It does not automatically grant trade creation or ingestion. Any operating grant must be assigned explicitly through the V2 role/domain-access process.

### Workspaces domain

This is sub-batch A0.2.1. The `workspaces.py` lifecycle, settings, governance, broker, sync, invite, and legacy helper consumers are not changed here. They are the next A0.2.2 batch, after this sub-batch is installed and validated.

## 5. Files changed

- `backend/app/api/routes/trades.py`
- `backend/app/api/routes/imports.py`

New regression contract test:

- `backend/tests/test_a0_2_1_trades_imports_v2_authorization.py`

## 6. Validation

The included tests inspect route declarations and source contracts for:

- V2 domain/level policy on every trade route;
- absence of legacy role-based authorization and the public debug route;
- V2 guards on import routes, including request-body/object-resolved workspace routes;
- preview-session workspace binding;
- authenticated actor attribution on ingestion writes.

Python compilation is also required. These checks do not replace a full API integration test with a dedicated non-production database.

## 7. Installation boundaries

The installer validates exact source baselines and patch hashes, creates a timestamped backup, applies only the manifest files, verifies installed hashes, and rolls back the batch on failure.

It does not read or change `.env` files, run SQL, perform migrations, stage/commit Git changes, start the application, or deploy to production.
