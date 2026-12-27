import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const component = readFileSync("src/components/feedback-centre/TTLStaffAccessManagement.tsx", "utf8");
const api = readFileSync("src/lib/platform-ttl-staff-access-api.ts", "utf8");
const navbar = readFileSync("src/components/Navbar.tsx", "utf8");
const route = readFileSync("src/app/internal/feedback-operations/access/page.tsx", "utf8");
const presentation = readFileSync("src/lib/feedback-centre-presentation.ts", "utf8");

for (const token of [
  "Request access",
  "Your capability overview",
  "Request and grant history",
  "Access review queue",
  "Waiting for the first administrator request",
  "First reviewer",
  "CapabilityName",
  "feedbackCapabilityLabel",
  "Decision rationale",
  "Revocation reason",
  "feedback.access.manage",
]) assert.ok(component.includes(token), `missing staff-access UI contract: ${token}`);

for (const token of [
  "getMyTTLStaffAccess",
  "requestTTLStaffAccess",
  "getTTLStaffAccessRequests",
  "decideTTLStaffAccessRequest",
  "revokeTTLStaffAccessGrant",
]) assert.ok(api.includes(token), `missing staff-access API operation: ${token}`);

assert.ok(navbar.includes("TTL Staff Access"));
assert.ok(route.includes("TTLStaffAccessManagement"));
assert.ok(!component.includes("workspace_id"));
console.log("TTL Staff Access Management source regression: PASS");

for (const token of [
  '"feedback.triage":',
  '"feedback.access.manage":',
  'Staff access administration',
  'Feedback triage',
  'Case operations',
  'Access governance',
  'Independent approval required',
]) assert.ok(presentation.includes(token), `missing human-readable capability presentation: ${token}`);

assert.ok(component.includes("feedbackCapabilityLabel(grant.capability_code)"));
assert.ok(!component.includes("{grant.capability_code}"), "Capability codes must not be presented as user-facing labels.");
assert.ok(!component.includes("{item.code} —"), "Capability selector must use friendly names.");
