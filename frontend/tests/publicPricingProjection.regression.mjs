import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(process.cwd(), "src");
const pricing = readFileSync(resolve(root, "components/billing/PricingCatalogue.tsx"), "utf8");
const pricingPage = readFileSync(resolve(root, "app/pricing/page.tsx"), "utf8");
const comparison = readFileSync(resolve(root, "components/billing/PlanComparison.tsx"), "utf8");
const comparisonPage = readFileSync(resolve(root, "app/pricing/compare/page.tsx"), "utf8");
const billing = readFileSync(resolve(root, "components/billing/WorkspaceBillingConsole.tsx"), "utf8");
const billingRoute = readFileSync(resolve(root, "app/workspace/[workspaceId]/billing/page.tsx"), "utf8");
const publicContent = JSON.parse(readFileSync(resolve(root, "data/public-pricing-content.json"), "utf8"));
const api = readFileSync(resolve(root, "lib/billing-v2-api.ts"), "utf8");

assert.match(api, /getPublicBillingCatalogue/);
assert.match(pricing, /getPublicBillingCatalogue/);
assert.match(pricing, /process\.env\.NODE_ENV === "development"/);
assert.match(pricing, /window\.location\.hostname/);
assert.match(pricing, /Purchases unavailable/);
assert.match(pricing, /Local preview only/);
assert.match(pricing, /Open workspace/);
assert.match(pricing, /resolveBillingWorkspace/);
assert.match(pricing, /30-day free trial/);
assert.match(pricing, /payment method is required/);
assert.match(pricing, /plan === "Sandbox" \? row\.amount_minor === 0 : row\.amount_minor > 0/);
assert.match(pricing, /planName === "Sandbox" \? "Free" : formatMinorAmount/);
assert.match(pricing, /No subscription checkout/);
assert.match(pricing, /latestPublishedPrice\(publishedPrices, plan, interval\)/);
assert.match(pricing, /href="\/pricing\/compare"/);
assert.match(pricing, /md:grid-cols-2/);
assert.doesNotMatch(pricing, /xl:grid-cols-4/);
assert.doesNotMatch(pricing, /page_access|ptl_subdomains|profile_read_publish|claim_pillars|engines\.map/,
  "The overview must not render the detailed comparison matrices.");
assert.match(pricing, /plan\.highlights\.map/);
assert.doesNotMatch(pricing, /plan\.workflow_steps|plan\.services|plan\.limits|plan\.upgrade_trigger/);
assert.doesNotMatch(pricingPage, /published plan versions|Paddle processes paid subscriptions/i);
assert.match(pricingPage, /Choose the plan that fits your team and operating scope/);
assert.doesNotMatch(pricing, /createWorkspaceCheckout|Continue to workspace billing/);

assert.deepEqual(publicContent.plans.map((plan) => plan.display_name), ["Sandbox", "Professional", "Firm", "Institutional"]);
assert.equal(publicContent.page_access.length, 64);
assert.equal(publicContent.engines.length, 5);
assert.equal(publicContent.ptl_subdomains.length, 6);
assert.equal(publicContent.profile_read_publish.length, 4);
assert.equal(publicContent.claim_pillars.length, 12);
for (const plan of publicContent.plans) assert.equal(plan.highlights.length, 3, `${plan.display_name} must have three concise highlights.`);
assert.doesNotMatch(JSON.stringify(publicContent), /4900|49000|24900|249000|99900|999000/, "Private local preview prices must not be embedded in the static public content asset.");
assert.deepEqual(
  publicContent.profile_read_publish.map((row) => [row.plan, row.read_mode, row.publication_mode]),
  [
    ["Sandbox", "Preview only", "Not included"],
    ["Professional", "Limited access", "Limited access"],
    ["Firm", "Limited access", "Limited access"],
    ["Institutional", "Full access", "Full access"],
  ],
);

assert.match(comparison, /publicPricingContent\.page_access\.map|groupAccessRows\(publicPricingContent\.page_access\)/);
assert.match(comparison, /publicPricingContent\.engines\.map/);
assert.match(comparison, /publicPricingContent\.ptl_subdomains\.map/);
assert.match(comparison, /publicPricingContent\.profile_read_publish\.map/);
assert.match(comparison, /publicPricingContent\.claim_pillars\.map/);
assert.match(comparisonPage, /PlanComparison/);
assert.match(comparisonPage, /canonical: "https:\/\/www\.tradingtruthlayer\.com\/pricing\/compare"/);

assert.match(billing, /import PlanComparison from "@\/components\/billing\/PlanComparison"/);
assert.match(billing, /<PlanComparison \/>/);
assert.match(billing, /<details className="group">/);
assert.match(billing, /This is the general published plan comparison/);
assert.match(billing, /Plan access and usage/);
assert.match(billing, /getEffectiveEntitlementProjection/);
assert.match(billing, /getWorkspaceNavigationEntitlementsV2/);
assert.match(billing, /quotaProjection\.quota_usage/);
assert.match(billing, /quotaProjection\.quota_limits/);
assert.match(billing, /Checkout posture/);
assert.match(billing, /Commercial authority/);
assert.match(billing, /30-day free trial/);
assert.match(billing, /card required/);
assert.match(billingRoute, /EntitlementPageGate/);
assert.match(billingRoute, /WorkspaceBillingConsole/);

const publicUiSources = `${pricingPage}\n${pricing}\n${comparison}\n${comparisonPage}`;
const publicTextNodes = [...publicUiSources.matchAll(/>([^<>{}]+)</g)].map((match) => match[1]).join(" ");
assert.doesNotMatch(publicTextNodes, /\bV1\b|\bV2\b/i);
assert.doesNotMatch(publicTextNodes, /feature\.[a-z_]+\.|route_policy|entitlement_key/i);
assert.doesNotMatch(comparison, /public\/claims/i);

console.log("Public pricing and comparison separation regressions passed.");
