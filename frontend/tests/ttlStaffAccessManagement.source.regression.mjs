import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const component = readFileSync("src/components/feedback-centre/TTLStaffAccessManagement.tsx", "utf8");
const api = readFileSync("src/lib/platform-ttl-staff-access-api.ts", "utf8");
const navbar = readFileSync("src/components/Navbar.tsx", "utf8");
const route = readFileSync("src/app/internal/feedback-operations/access/page.tsx", "utf8");

for (const token of [
  "Request a capability",
  "Your capability status",
  "Your request and grant history",
  "Access review queue",
  "No access has been activated",
  "Decision reason",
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
