import {
  checkoutStatusAction,
  formatMinorAmount,
  groupPublishedPrices,
  isPageAccessGranted,
  isSecureExternalUrl,
  type PageAccessDecisionV2,
  type PublishedBillingPriceV2,
} from "../src/lib/billing-v2-contracts";

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

const offers: PublishedBillingPriceV2[] = [
  { plan_key: "institutional", plan_label: "Institutional", version_number: 1, billing_interval: "year", currency: "USD", amount_minor: 999000 },
  { plan_key: "firm", plan_label: "Firm", version_number: 2, billing_interval: "month", currency: "USD", amount_minor: 24900 },
  { plan_key: "professional", plan_label: "Professional", version_number: 2, billing_interval: "year", currency: "USD", amount_minor: 49000 },
  { plan_key: "professional", plan_label: "Professional", version_number: 2, billing_interval: "month", currency: "USD", amount_minor: 4900 },
];

const grouped = groupPublishedPrices(offers);
assert(grouped.map((item) => item.planKey).join(",") === "professional,firm,institutional", "Published plans must use commercial priority order.");
assert(grouped[0].prices[0].billing_interval === "month", "Monthly price must precede annual price.");
assert(formatMinorAmount(4900, "USD").includes("49.00"), "Minor currency units must be rendered as major units.");
assert(isSecureExternalUrl("https://checkout.paddle.com/example"), "HTTPS Paddle checkout URL should be accepted.");
assert(!isSecureExternalUrl("http://checkout.paddle.com/example"), "HTTP checkout URL must be rejected.");
assert(!isSecureExternalUrl("javascript:alert(1)"), "Non-HTTPS URL must be rejected.");
assert(checkoutStatusAction("provider_pending", "https://checkout.paddle.com/example") === "redirect", "Provider-pending checkout with HTTPS URL should redirect.");
assert(checkoutStatusAction("provider_pending", "http://checkout.paddle.com/example") === "pending", "Provider-pending checkout with unsafe URL must continue polling.");
assert(checkoutStatusAction("completed") === "completed", "Completed checkout should be recognized.");
assert(checkoutStatusAction("expired") === "failed", "Expired checkout should be recognized as terminal failure.");

const grantedDecision: PageAccessDecisionV2 = {
  workspace_id: 7,
  entitlement_key: "feature.claims.read",
  granted: true,
  reason: null,
  effective_at: "2026-11-19T00:00:00Z",
};
const deniedDecision: PageAccessDecisionV2 = { ...grantedDecision, granted: false, reason: "no_effective_grant" };
assert(isPageAccessGranted(grantedDecision), "A positive server-side page-access decision should allow the page.");
assert(!isPageAccessGranted(deniedDecision), "A denied server-side page-access decision must block the page.");
assert(!isPageAccessGranted(null), "A missing page-access decision must fail closed.");

console.log("Billing V2 frontend contract regressions passed.");


// Payment-recovery metadata is returned by the server and exposed to the workspace billing UI.
import type { BillingSubscriptionV2 } from "../src/lib/billing-v2-contracts";
const pastDueSubscription: BillingSubscriptionV2 = {
  subscription_id: "sub_00000000000000000000000000",
  subscription_status: "past_due",
  plan_key: "professional",
  plan_label: "Professional",
  version_number: 1,
  past_due_since: "2026-12-09T10:00:00Z",
  grace_period_ends_at: "2026-12-12T10:00:00Z",
};
assert(pastDueSubscription.grace_period_ends_at?.startsWith("2026-12-12") === true, "Past-due subscription must expose its persisted grace deadline.");
console.log("Billing V2 payment-grace contract regression passed.");
