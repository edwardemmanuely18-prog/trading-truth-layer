import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const component = readFileSync("src/components/feedback-centre/TTLStaffAccessManagement.tsx", "utf8");
const api = readFileSync("src/lib/platform-ttl-staff-access-api.ts", "utf8");
const navbar = readFileSync("src/components/Navbar.tsx", "utf8");
const route = readFileSync("src/app/internal/feedback-operations/access/page.tsx", "utf8");

for (const token of [
  "Request access",
  "Your capability overview",
  "Request and grant history",
  "Access review queue",
  "No access has been activated",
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

assert.ok(navbar.includes("TTL Staff Workspace"));
assert.ok(route.includes("TTLStaffAccessManagement"));
assert.ok(!component.includes("workspace_id"));
assert.ok(component.includes('active={item.active}'), "capability overview must pass the actual grant state into the sensitive-permission badge");
assert.ok(component.includes('active ? "Independently approved" : "Independent approval required"'), "sensitive badge must distinguish an active approved grant from a permission still awaiting approval");
assert.ok(component.includes("Each grant requires approval from a different active access manager."), "request guidance must describe the continuing independent-approval rule");
console.log("TTL Staff Access Management source regression: PASS");
