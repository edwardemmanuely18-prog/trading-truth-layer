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
assert.ok(adminLinksIndex >= 0 && billingLinkIndex > adminLinksIndex && ieanLinkIndex > adminLinksIndex, "Administration navigation must include Billing and IEAN after the module declaration");
assert.match(navbar, /const administrationLandingHref = pageEnabled\("feature\.administration\.page\.billings\.access"\)/, "Administration must land on Billing when the billing page is accessible");
const rolesLinkIndex = navbar.indexOf('label: "Roles & Permissions"', adminLinksIndex);
const settingsLinkIndex = navbar.indexOf('label: "Settings"', adminLinksIndex);
assert.ok(rolesLinkIndex > adminLinksIndex && billingLinkIndex > rolesLinkIndex && settingsLinkIndex > billingLinkIndex, "Administration tabs must order Roles & Permissions, Billing, then Settings");
assert.match(billing, /iis: "Investigation Center"/, "IIS domain label must display as Investigation Center");
assert.match(billing, /const PLAN_CARD_PROFILES/, "published plan cards must show differentiated plan descriptions and highlights");
assert.match(billing, /For independent operators|For growing teams|Complete platform coverage/, "plan cards must identify their intended customer tier");
assert.match(billing, /Seats|Workspaces|Provider connections/, "plan cards must show useful capacity details");
assert.match(billing, /max-h-\[360px\] overflow-auto/, "transaction history must scroll inside a bounded panel");
assert.match(billing, /<thead className="sticky top-0/, "transaction history headers must remain sticky while scrolling");
assert.match(billing, /role="progressbar"/, "usage allowances must display accessible progress bars");
assert.match(billing, /aria-valuenow=\{progress\}/, "usage progress bars must expose their percentage to assistive technology");
assert.match(billing, /\{progress\}% used/, "usage progress bars must show their percentage label");
assert.match(billing, /Not included in this plan/, "zero-allowance quotas must be clearly identified");
assert.match(billing, /function getUsagePercent/, "quota progress must use a bounded, safe percentage calculation");
assert.match(billing, /useWorkspaceTime\(\)/, "billing timestamps must use the workspace regional settings context");
assert.match(billing, /formatWorkspaceDateTime\(/, "billing timestamps must use the shared workspace date-time formatter");
assert.match(billing, /timeZoneName: "short"/, "billing timestamps must include an explicit timezone abbreviation or offset");
assert.match(billing, /workspaceTimezone/, "subscription, invoice and transaction sections must identify the active workspace timezone");
assert.match(billing, /UTC fallback — workspace regional settings unavailable/, "a failed workspace time lookup must not imply UTC is the saved workspace timezone");
assert.match(billing, /Loading workspace time…/, "billing timestamps must not render until regional settings finish loading");
assert.match(billing, /Issued \(workspace time\)/, "invoice issue timestamps must be labelled as workspace time");
assert.match(billing, /Date \(workspace time\)/, "transaction timestamps must be labelled as workspace time");
assert.match(billing, /min-w-0 max-w-\[55%\] break-words/, "plan capacity values must wrap within their card");
assert.match(billing, /grid-cols-1 gap-1\.5/, "plan capacity indicators must use readable full-width rows rather than narrow three-column chips");
assert.match(billing, /lg:grid-cols-\[minmax\(0,1\.35fr\)_minmax\(260px,0\.65fr\)\]/, "plan cards must receive more width relative to checkout selection");


assert.match(billing, /const requestedPlan = query\.get\("plan"\)/, "Billing must restore a selected published plan from the onboarding URL");
assert.match(billing, /const requestedInterval = query\.get\("interval"\)/, "Billing must restore the selected billing interval from the onboarding URL");
assert.match(billing, /\["professional", "firm", "institutional"\]\.includes\(requestedPlan\)/, "billing query restoration must allow only the published paid plans");
assert.match(billing, /requestedInterval === "month" \|\| requestedInterval === "year"/, "billing query restoration must allow only published monthly and annual intervals");

console.log("Billing customer-facing copy regressions passed.");
