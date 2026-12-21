import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const pricing = readFileSync("src/components/billing/PricingCatalogue.tsx", "utf8");
const billing = readFileSync("src/components/billing/WorkspaceBillingConsole.tsx", "utf8");

assert.match(pricing, /useSyncExternalStore/);
assert.doesNotMatch(pricing, /setLocalPreviewEnabled/);
assert.match(pricing, /Purchases unavailable/);
assert.match(pricing, /const catalogueStatus =/);
assert.match(pricing, /hasCompletePublishedCatalogue/);
assert.match(pricing, /"Operational"/);
assert.match(pricing, /checkoutEnabled/);
assert.match(pricing, /commercialStatus === "operational"/);
assert.match(pricing, /"Published offers — activation pending"/);
assert.match(pricing, /"Local preview only"/);
assert.match(pricing, /price\.source !== "published"/);
assert.match(pricing, /Review offer in workspace billing/);
assert.match(pricing, /resolveBillingWorkspace/);
assert.doesNotMatch(
  pricing.match(/disabled=\{([^}]+)\}/)?.[1] ?? "",
  /checkoutEnabled/,
  "Public pricing navigation must remain available for a published offer even when the global checkout flag is off; the workspace API enforces restricted acceptance."
);
assert.match(billing, /getWorkspaceNavigationEntitlementsV2/);
assert.match(billing, /processorEnvironment/);
assert.doesNotMatch(billing, /Restricted Live acceptance|this workspace only/i, "billing page must not present the retired workspace-specific acceptance gate");
assert.match(billing, /checkoutMode === "product_wide"/, "billing page must report product-wide checkout only when the backend confirms it");
assert.match(billing, /isBillingReconciliationPending/, "provider activity without a subscription must be shown as reconciliation pending rather than Sandbox");
assert.match(billing, /Paddle subscription confirmation is still being reconciled/, "billing page must explain the missing provider subscription confirmation");
assert.match(billing, /Awaiting subscription confirmation/, "billing summary must distinguish pending reconciliation from Sandbox");
assert.match(billing, /Domain access/, "plan access must be presented as readable domain access");
assert.match(billing, /Usage allowances/, "usage must be presented as readable allowances");
assert.match(billing, /30-day free trial/);
assert.match(pricing, /Retry pricing/);

assert.match(billing, /getApiErrorCode/);
assert.match(billing, /billing_v2_disabled/);
assert.match(billing, /entitlements_v2_disabled/);
assert.match(billing, /usage_metering_v2_disabled/);
assert.match(billing, /billing_account_not_provisioned/);
assert.match(billing, /Published subscription offers could not be retrieved/);
assert.doesNotMatch(billing, /coreErrors\.push\("catalogue_unavailable"\)/);
assert.match(billing, /entitlementUnavailableMessage/);
assert.match(billing, /checkoutEnabled/);
assert.match(billing, /Checkout currently unavailable/i, "checkout must explain that the product-wide activation state is not ready");
assert.match(billing, /No paid subscription/);
assert.match(billing, /Your free trial is active/, "trialing subscriptions must explain the current free-trial state");
assert.match(billing, /No paid invoice has been issued during the trial/, "trial invoices must not be represented as missing billing data");
assert.match(billing, /Your first invoice is expected when the trial ends/, "trial billing copy must explain when the first paid invoice is expected");
assert.match(billing, /No invoice is recorded yet because the subscription notification has not been reconciled into TTL/, "unreconciled subscriptions must explain why invoice records are not present");
assert.match(billing, /No invoice has been issued for this billing account yet/, "invoice empty state must remain accurate outside trial reconciliation");
assert.match(billing, /No transaction records are currently available/);

console.log("Billing V2 availability-state regressions passed.");
