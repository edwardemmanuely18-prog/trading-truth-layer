import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const shell = readFileSync("src/components/feedback-centre/FeedbackStaffWorkspaceShell.tsx", "utf8");
const home = readFileSync("src/components/feedback-centre/FeedbackStaffWorkspaceHome.tsx", "utf8");
const layout = readFileSync("src/app/internal/feedback-operations/layout.tsx", "utf8");
const overviewRoute = readFileSync("src/app/internal/feedback-operations/page.tsx", "utf8");
const operationsRoute = readFileSync("src/app/internal/feedback-operations/operations/page.tsx", "utf8");
const intelligenceRoute = readFileSync("src/app/internal/feedback-operations/intelligence/page.tsx", "utf8");
const accessRoute = readFileSync("src/app/internal/feedback-operations/access/page.tsx", "utf8");
const navbar = readFileSync("src/components/Navbar.tsx", "utf8");
const customerFeedback = readFileSync("src/components/feedback-centre/FeedbackCentreWorkspace.tsx", "utf8");

for (const token of [
  "getMyTTLStaffAccess",
  'has("feedback.triage")',
  'has("feedback.analytics.read") || has("feedback.investigate")',
  'has("feedback.access.manage")',
  'BASE + "/operations"',
  'BASE + "/intelligence"',
  'BASE + "/access"',
  "AccessBlocked",
  "!sectionAllowed",
  "Verifying your TTL staff permissions",
]) {
  assert.ok(shell.includes(token), `unified staff shell must enforce: ${token}`);
}

assert.ok(home.includes("useFeedbackStaffWorkspace"), "staff overview must use the verified staff-access context");
assert.ok(home.includes("modules.filter((module) => module.available)"), "overview must show only authorized modules");
assert.ok(home.includes('has("feedback.triage")'), "Operations card must require triage");
assert.ok(home.includes('has("feedback.analytics.read") || has("feedback.investigate")'), "Intelligence card must require analytics or investigation");
assert.ok(home.includes("manager ?"), "overview must distinguish access-manager capabilities");

assert.ok(layout.includes("FeedbackStaffWorkspaceShell"), "all staff sections must share one workspace shell");
assert.ok(overviewRoute.includes("FeedbackStaffWorkspaceHome"), "canonical staff path must be the workspace overview");
assert.ok(operationsRoute.includes("FeedbackOperationsWorkbench"), "operations workbench must remain a separate route inside the shell");
assert.ok(intelligenceRoute.includes("FeedbackIntelligenceDashboard"), "intelligence must remain a separate route inside the shell");
assert.ok(accessRoute.includes("TTLStaffAccessManagement"), "staff access management must remain a separate route inside the shell");

assert.ok(navbar.includes("TTL Staff Workspace"), "global navigation must expose one staff workspace entry");
assert.ok(navbar.includes("user?.email_verified === true"), "global staff entry must be limited to verified users");
assert.ok(customerFeedback.includes("Feedback Centre"), "customer Feedback Centre remains a separate user-facing experience");

console.log("TTL unified staff workspace source regression: PASS");
