# TTL V2 Institutional Account Topology

## Purpose

This package introduces the missing institutional account layer needed by Claim
Builder.

It establishes a durable workspace account identity between source context and
claim scope:

```text
Provider Connection
      ↓
Provider Source Context (PSC)
      ↓
Institutional Account Registry
      ↓
Claim Builder / ClaimScope
      ↓
Evidence / CNS / TPS / DAS / TVS
```

### Ownership

- **Institutional Account Registry** — canonical workspace account identity and scope.
- **Provider Connections** — access mechanism, credentials and connection lifecycle.
- **PSC** — durable source context, capability/scope/representation context.
- **Evidence Registry** — canonical evidence.
- **UCS/Claim Operations** — claim-defined scope.
- **TVS** — verification.

The registry intentionally does **not** store credentials and does not become a
second evidence registry.

## Account identity semantics

`workspace_account_id` is TTL's durable internal identity.

`provider_account_id` remains the provider-native identity that is placed into
`ClaimScope.account_ids` so current evidence eligibility and TPS scope semantics
remain compatible.

The deterministic identity key is:

```text
workspace_id | provider_id | environment | provider_account_id
```

This means the same native account ID is not silently merged across providers or
between demo/live environments.

## Reconciliation sources

The reconcile operation checks, in order:

1. persisted Provider Connection configuration that already contains explicit
   account identities;
2. bound PSC `scope.account_ids` / `representation.account_ids`;
3. existing V2 Evidence Registry as a **backfill-only discovery source**.

The resulting account is persisted in the Institutional Account Registry.
Claim Builder reads the durable registry, not the Evidence Registry.

A backfill source is never promoted to VERIFIED merely because an evidence record
exists.

## No PSC frontend is required

This phase is backend-first. PSC frontend wiring is intentionally deferred.
Provider Connections already establish/bind PSC in the backend lifecycle, and the
new account registry can consume that backend state directly.

## Deployment

1. Add the new Python package and route.
2. Apply `sql/001_workspace_account_registry.sql` (or let the application's
   existing `Base.metadata.create_all()` register the SQLAlchemy models, then
   verify the resulting schema).
3. Register `institutional_accounts.router` in `app/main.py` alongside the
   current V2 workspace routers.
4. Deploy the updated frontend `api.ts` and Claim Builder.
5. Open Claim Builder. It will reconcile topology, then load the canonical
   account inventory.
6. Verify that existing selected account scopes continue to submit native
   `provider_account_id` values.

## Important

Do not make the Claim Builder selector depend directly on Evidence Registry
records again. Evidence availability is an attribute of an institutional account,
not the definition of account existence.
