import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(process.cwd(), "src");
const billing = readFileSync(resolve(root, "components/billing/WorkspaceBillingConsole.tsx"), "utf8");
const pricing = readFileSync(resolve(root, "components/billing/PricingCatalogue.tsx"), "utf8");
const gate = readFileSync(resolve(root, "components/entitlement/EntitlementPageGate.tsx"), "utf8");
const navbar = readFileSync(resolve(root, "components/Navbar.tsx"), "utf8");

for (const [name, source] of [["billing console", billing], ["pricing catalogue", pricing], ["page gate", gate]]) {
  assert.doesNotMatch(source, /Billing V2|Entitlements V2|usage metering may not be enabled|Legacy billing consumers remain active/i, `${name} must not expose internal release terminology`);
}
assert.doesNotMatch(billing, /reason\.message|\{error\}/, "billing console must not render raw API error details");
assert.match(billing, /function checkoutFailureMessage\(error: unknown\)/, "checkout failures must have a dedicated safe diagnostic formatter");
assert.match(billing, /catch \(error\) \{\s*setCheckoutBusy\(false\);\s*setCheckoutMessage\(checkoutFailureMessage\(error\)\);/, "checkout UI must clear the request lock and surface the typed API failure when creation is rejected");
assert.match(billing, /HTTP \\?\$\{error\.status\}/, "checkout diagnostics must include the HTTP status");
assert.match(billing, /error\.payload\?\.code/, "checkout diagnostics must include a safe provider/API error code");
assert.match(billing, /error\.payload\?\.request_id/, "checkout diagnostics must include a request reference when available");
assert.match(billing, /disabled=\{!selectedPublishedPrice \|\| checkoutBlocked \|\| checkoutBusy \|\| checkoutPolling\}/, "checkout must remain disabled while Paddle prepares the hosted session");
assert.match(billing, /checkoutBusy \|\| checkoutPolling \? "Preparing secure checkout…"/, "checkout UI must communicate that secure checkout preparation is still running");
assert.match(billing, /if \(action === "completed"\) \{\s*setCheckoutPolling\(false\);\s*setCheckoutBusy\(false\);/, "checkout request lock must be released after confirmed completion");
assert.match(billing, /if \(action === "failed"\) \{\s*setCheckoutPolling\(false\);\s*setCheckoutBusy\(false\);/, "checkout request lock must be released after a terminal processor failure");
assert.match(billing, /: "Cancel subscription"/, "active subscriptions must expose the customer-facing cancellation action");
assert.doesNotMatch(billing, /effective entitlements|billing and entitlement records/i, "billing console must use customer-facing plan language");
assert.match(billing, /Subscription information is temporarily unavailable/, "missing summary must not be represented as no subscription");
assert.match(billing, /Published subscription offers could not be retrieved/, "catalogue failure must not be represented as an empty published catalogue");
assert.match(pricing, /Subscription pricing is temporarily unavailable/, "pricing page must have a friendly unavailable state");
assert.doesNotMatch(pricing, /Catalogue status: \{error\}/, "pricing page must not print raw catalogue errors");
assert.doesNotMatch(gate, /\{error\}/, "page access gate must not print raw API error details");
assert.doesNotMatch(billing, /Restricted Live acceptance|this workspace only/i, "billing page must not display the retired workspace-specific acceptance gate");
assert.match(billing, /isBillingReconciliationPending/, "billing page must distinguish provider activity awaiting subscription reconciliation");
assert.match(billing, /Paddle subscription confirmation is still being reconciled/, "billing page must explain pending subscription reconciliation");
assert.match(billing, /Your free trial is active/, "trialing subscriptions must have a clear invoice-empty state");
assert.match(billing, /Paddle issues the first paid invoice after the free trial ends/, "trial invoice messaging must explain when the first paid invoice is expected");
assert.match(billing, /Domain access/, "plan access must use readable domain access cards");
assert.match(billing, /Usage allowances/, "usage details must be grouped into readable allowance cards");
assert.doesNotMatch(billing, /JSON\.stringify\(row\.value\)/, "billing UI must not expose raw configuration JSON values");
const adminLinksIndex = navbar.indexOf("const adminLinks = resolvedWorkspaceId");
const billingLinkIndex = navbar.indexOf('label: "Billing"', adminLinksIndex);
const ieanLinkIndex = navbar.indexOf('label: "IEAN"', adminLinksIndex);
assert.ok(adminLinksIndex >= 0 && billingLinkIndex > adminLinksIndex && ieanLinkIndex > billingLinkIndex, "Administration navigation must put Billing before IEAN");
assert.match(navbar, /const administrationLandingHref = pageEnabled\("feature\.administration\.page\.billings\.access"\)/, "Administration must land on Billing when the billing page is accessible");

console.log("Billing customer-facing copy regressions passed.");
