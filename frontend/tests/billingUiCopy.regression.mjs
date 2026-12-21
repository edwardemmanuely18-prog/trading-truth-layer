import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(process.cwd(), "src");
const billing = readFileSync(resolve(root, "components/billing/WorkspaceBillingConsole.tsx"), "utf8");
const pricing = readFileSync(resolve(root, "components/billing/PricingCatalogue.tsx"), "utf8");
const gate = readFileSync(resolve(root, "components/entitlement/EntitlementPageGate.tsx"), "utf8");

for (const [name, source] of [["billing console", billing], ["pricing catalogue", pricing], ["page gate", gate]]) {
  assert.doesNotMatch(source, /Billing V2|Entitlements V2|usage metering may not be enabled|Legacy billing consumers remain active/i, `${name} must not expose internal release terminology`);
}
assert.doesNotMatch(billing, /reason\.message|\{error\}/, "billing console must not render raw API error details");
assert.match(billing, /function checkoutFailureMessage\(error: unknown\)/, "checkout failures must have a dedicated safe diagnostic formatter");
assert.match(billing, /catch \(error\) \{\s*setCheckoutMessage\(checkoutFailureMessage\(error\)\);/, "checkout UI must surface the typed API failure instead of a generic message");
assert.match(billing, /HTTP \\?\$\{error\.status\}/, "checkout diagnostics must include the HTTP status");
assert.match(billing, /error\.payload\?\.code/, "checkout diagnostics must include a safe provider/API error code");
assert.match(billing, /error\.payload\?\.request_id/, "checkout diagnostics must include a request reference when available");
assert.doesNotMatch(billing, /effective entitlements|billing and entitlement records/i, "billing console must use customer-facing plan language");
assert.match(billing, /Subscription information is temporarily unavailable/, "missing summary must not be represented as no subscription");
assert.match(billing, /Published subscription offers could not be retrieved/, "catalogue failure must not be represented as an empty published catalogue");
assert.match(pricing, /Subscription pricing is temporarily unavailable/, "pricing page must have a friendly unavailable state");
assert.doesNotMatch(pricing, /Catalogue status: \{error\}/, "pricing page must not print raw catalogue errors");
assert.doesNotMatch(gate, /\{error\}/, "page access gate must not print raw API error details");

console.log("Billing customer-facing copy regressions passed.");
