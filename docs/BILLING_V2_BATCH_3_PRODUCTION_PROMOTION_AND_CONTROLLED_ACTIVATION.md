# TTL Billing 13 — Batch 3: Production Promotion and Controlled Activation

**Release class:** controlled commercial activation  
**Current disposition:** implementation/readiness improvements may be applied; commercial and production activation remains BLOCKED  
**Protected boundaries:** Billing V1, production data, existing `.env` files, `DATABASE_URL`, and unrelated uncommitted work

## 1. Purpose

Batch 3 promotes the already-implemented Billing V2 and Entitlements V2 capabilities through a controlled, evidence-backed release. It is not a licence to publish draft plans, approve proposed quota values, create subscriptions, grant entitlements, turn on all feature flags, or enable Paddle production processing indiscriminately.

The Pricing page derives its operational status from the canonical published catalogue. It must never display `Operational` merely because a frontend flag or local preview is enabled.

The workspace Billing portal is a control surface for billing administrators. Access to this portal is based on the actor's `billing.read` Authorization V2 capability and Administration domain access, not on a paid entitlement that can only be purchased from the portal. All billing records, checkout actions, cancellation actions and entitlement projections remain independently server-authorized.

## 2. Batch 3 implementation scope

The included source patch implements the following controls:

1. **Billing customer experience**
   - A published-catalogue lookup failure no longer hides an independently retrieved billing account or subscription.
   - A real account with no subscription is rendered as `No paid subscription`.
   - Empty invoices and transactions remain empty states rather than retrieval errors.
   - `billing_v2_disabled`, `billing_account_not_provisioned`, `entitlements_v2_disabled`, `usage_metering_v2_disabled`, and missing billing capability states are explained separately.
   - The Plan Access and Usage panel identifies when the relevant V2 projection is not enabled and confirms that existing workspace access controls remain enforced.

2. **Pricing customer experience**
   - Preview-host detection uses `useSyncExternalStore`, avoiding synchronous state updates inside an effect.
   - Preview pricing remains development-loopback-only.
   - Preview values never enable a purchase action.
   - The page reports `Operational` only when all six Professional/Firm/Institutional monthly and annual prices are published and the backend's explicit controlled-activation attestation is true.
   - A published catalogue without activation is displayed as `Published offers — activation pending`; local preview remains development-loopback-only.
   - Pricing actions remain disabled until the backend reports checkout enabled; the checkout API independently enforces the same release gate.

3. **Billing portal access**
   - The page-access decision still requires Administration domain access and the exact validated `administration:billings` resource mapping.
   - It then requires the actor's `billing.read` capability. It does not require a paid-plan grant merely to open the billing portal.
   - The Billing V2 summary, invoices, transactions, checkout and cancellation endpoints continue to enforce their own backend capabilities and workspace scope.

4. **Server-enforced checkout readiness**
   - `TTL_BILLING_PUBLIC_PRICING_OPERATIONAL` is a separate, default-false release attestation.
   - The public catalogue returns `checkout_enabled` only when all six paid catalogue terms are published, Billing V2, Entitlements V2, Usage Metering V2 and the dedicated processor are enabled, both V2 Paddle credentials are configured, the selected Paddle environment matches its exact official host, and the attestation is true.
   - The checkout mutation endpoint independently rejects requests with HTTP 503 until the same readiness predicate passes. A frontend state or deep link cannot bypass this gate.

5. **Paddle environment isolation**
   - `TTL_PADDLE_V2_ENVIRONMENT` is an explicit `sandbox` or `production` selector.
   - The default environment and API host are Sandbox.
   - A Sandbox selector accepts only `https://sandbox-api.paddle.com`.
   - A Production selector accepts only `https://api.paddle.com`.
   - Invalid selectors and mismatched hosts fail closed.
   - The Paddle client requires `TTL_BILLING_PROCESSOR_ENABLED`; enabling Billing V2 read APIs alone cannot initialize provider traffic.
   - The readiness gate rejects V2 credential values that are identical to the V1 credentials.
   - Paddle V1 credentials are not reused by the V2 client.

## 3. Required release gates

The following are mandatory, not optional recommendations.

### G-13 — commercial publication and activation

The approved commercial decision record retains:

- Professional: USD 49/month and USD 490/year.
- Firm: USD 249/month and USD 2,490/year.
- Institutional: USD 999/month and USD 9,990/year.

The same decision record explicitly prohibits Paddle price creation, catalogue publication, plan/grant activation, subscription migration, entitlement-flag activation and production rollout until the approved plan versions and final quota schedule are ready and separate release approval is granted.

### Integrated Billing and Entitlements acceptance

Before activation, the release evidence must prove:

- Workspace/billing-account identity and time-effective ownership.
- Subscription lifecycle and plan/price-version binding.
- Billing-account customer ownership and provider identity.
- Signed, idempotent and correctly ordered Paddle webhook handling.
- Failed-payment, grace and recovery states.
- Renewal, scheduled cancellation and plan transitions.
- Entitlement grant materialization, expiry, revocation and snapshots.
- Exact resource mapping, quota projection, reservation, settlement and rollback.
- Workspace/actor isolation and audit evidence.

### Paddle provider readiness

Before the processor can run:

- The dedicated V2 API key and webhook secret must be supplied through the approved secret-management process and must not reuse V1 credential values.
- `TTL_PADDLE_V2_ENVIRONMENT` and `PADDLE_V2_API_BASE_URL` must match exactly.
- The V2 product and price IDs must be checked against the selected Paddle environment.
- The worker must use `TTL_DATABASE_SERVICE=billing_processor` and its dedicated database role.
- Sandbox acceptance must pass before any production environment is selected.
- `TTL_BILLING_PUBLIC_PRICING_OPERATIONAL` must remain false until the separate release approval authorizes the tested catalogue/checkout workflow. It is not a substitute for any other readiness condition.

No values from V1 Paddle credentials may be copied into V2 settings.

### Entitlements and usage readiness

- `TTL_ENTITLEMENTS_V2_ENABLED` must not be enabled globally until all intended definitions, approved plan values, exact validated mappings and applicable time-effective grants are ready.
- `TTL_USAGE_METERING_V2_ENABLED` must not be enabled until Batch 2.4.4 metering and reservation/settlement acceptance is complete.
- Reserved or not-yet-implemented capabilities must remain reserved and must not receive active plan values, mappings or grants.
- The 49 commercial route gates labelled `implemented_pending_stage_acceptance` must not be silently relabelled accepted.

## 4. Staged rollout order

| Stage | Action | Required evidence |
|---|---|---|
| 0 — source acceptance | Apply the file-scoped source patch; run focused tests, Batch 2 regression, targeted lint and production build | Source hashes, report, zero unexpected failures |
| 1 — API read acceptance | In a dedicated API process selected by the TTL Database Target Router, enable only Billing V2 read APIs; keep Entitlements, usage metering and processor disabled | Workspace account/empty-subscription/invoice/transaction behavior; catalogue stays non-purchasable |
| 2 — Sandbox provider | Set V2 Sandbox credentials and matching Sandbox host through approved secret injection; run the dedicated processor only against a designated test workspace and test catalogue | Checkout intent, processor execution, signature verification, webhook replay/order, subscription projection and reconciliation evidence |
| 3 — entitlement canary | Only after approved quota schedule and integrated acceptance, enable Entitlements V2 for an approved canary cohort | Page and operation access decisions, actor capability matrix, quota and tenant-isolation evidence |
| 4 — usage canary | Only after Batch 2.4.4 acceptance, enable usage metering for the canary | Reservation, commit, release, idempotency, concurrency and period-boundary tests |
| 5 — production promotion | Only after separate G-13 release approval and live Paddle catalogue verification; explicitly select the Production environment | Exact product/price IDs, approval references, change record, deployment and rollback evidence |
| 6 — controlled expansion | Expand from the canary only after reconciliation and security review | No unexplained integrity, authorization, billing or usage discrepancy |

The stages must not be collapsed into one global switch flip.

## 5. Safe local API-read configuration

A read-only local Billing UI acceptance process may set `TTL_BILLING_V2_ENABLED=true` only in the dedicated API process launched through the existing TTL Database Target Router.

For that API-read-only stage, keep these controls false:

- `TTL_ENTITLEMENTS_V2_ENABLED`
- `TTL_USAGE_METERING_V2_ENABLED`
- `TTL_BILLING_PROCESSOR_ENABLED`

Do not configure V2 Paddle credentials for this stage. The public catalogue will contain only genuinely published records. When there are no published offers, checkout remains unavailable. The public Pricing page may display `Operational` only after all six paid terms are published and the backend's explicit attestation plus Entitlements/Usage/processor/Paddle configuration gates all pass.

This is an isolated process configuration, not an instruction to edit `.env`, replace `DATABASE_URL`, or start Uvicorn outside the approved Database Target Router.

## 6. Rollback

Rollback is a controlled stop, not data deletion:

1. Stop the dedicated Billing processor first by disabling its process switch and stopping the worker.
2. Preserve checkout attempts, billing commands, webhook inbox events, invoice/transaction records, grants, snapshots and audit history.
3. Stop new checkout admission using the approved Billing V2 control.
4. Disable usage metering and Entitlements V2 only according to the reviewed rollout plan; never rewrite mappings while effective grants still depend on them.
5. Restore only the file-scoped source patch if necessary, and only when the files have not changed since installation.
6. Verify that no worker lease remains active and that no external provider request is still in flight.

Do not delete billing history, purge outbox events, or restore V1 as a parallel billing authority.

## 7. Current release decision

**Batch 3 production activation is not authorized yet.**

Current observed blockers include draft product/plan/price records, proposed plan-entitlement values, incomplete resource-mapping validation, missing V2 Paddle secrets, and incomplete integrated acceptance. The local acceptance branch is not a substitute for the final production preflight or a release approval.

This package implements source safeguards and prepares a verifiable activation process. It does not publish the catalogue, create subscriptions or grants, turn on production flags, invoke Paddle, commit changes, or deploy the application.
