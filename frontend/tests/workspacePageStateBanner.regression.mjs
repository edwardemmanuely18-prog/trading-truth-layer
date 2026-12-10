import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const componentPath = resolve(
  process.cwd(),
  "frontend/src/components/WorkspacePageStateBanner.tsx",
);
const source = readFileSync(componentPath, "utf8");
let assertions = 0;

function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

const requiredCopy = [
  "Access restricted",
  "You do not have permission to access this operation.",
  "Your assigned workspace permissions do not include the required authority.",
  "Contact your workspace administrator.",
  "Plan unavailable",
  "This functionality is not included in your current workspace plan.",
  "Current plan",
  "Required plan",
  "Contact your workspace billing administrator.",
  "Limit reached",
  "Your workspace has reached its available usage capacity.",
  "Applicable limit",
  "Usage window",
  "Review workspace usage or eligible capacity options.",
  "Service unavailable",
  "This service is temporarily unavailable.",
  "TTL could not retrieve the requested information because of a network or service problem.",
  "Retry the request.",
  "Retry request",
];
for (const copy of requiredCopy) {
  check(source.includes(copy), `Missing approved state copy: ${copy}`);
}

check(source.includes('state: "authorization_restricted"'), "Authorization state is a distinct presentation type.");
check(source.includes('state: "plan_unavailable"'), "Plan state is a distinct presentation type.");
check(source.includes('state: "usage_limit_reached"'), "Usage-limit state is a distinct presentation type.");
check(source.includes('state: "service_unavailable"'), "Service-failure state is a distinct presentation type.");
check(source.includes('role={isServiceFailure ? "status" : "alert"}'), "Service failures use status semantics while restrictions use alert semantics.");
check(source.includes('aria-live={isServiceFailure ? "polite" : "assertive"}'), "Service failures use a non-urgent announcement; restrictions are assertive.");
check(source.includes('data-workspace-page-state={state.state}'), "Rendered state remains inspectable for focused UI tests.");
check(source.includes('state.onRetry'), "Retry action is wired only from a supplied callback.");
check(source.includes('cleanMetric(state.used)'), "Usage is displayed only from a validated supplied value.");
check(source.includes('cleanMetric(state.limit)'), "The applicable limit is displayed only from a validated supplied value.");
check(source.includes('cleanText(state.currentPlan)'), "Current plan is displayed only when supplied by a trusted caller.");
check(source.includes('cleanText(state.requiredPlan)'), "Required plan is displayed only when supplied by a trusted caller.");
check(!source.includes("/pricing"), "The banner does not add an unapproved pricing upsell.");
check(!source.includes("getWorkspacePageAccess"), "The presentation component does not perform entitlement decisions.");
check(!source.includes("getWorkspaceQuotaProjection"), "The presentation component does not fetch quota data.");
check(!/\bV[12]\b/.test(source), "No internal version labels appear in the banner component.");

console.log(`Workspace page-state banner regression: PASS (${assertions} assertions)`);
