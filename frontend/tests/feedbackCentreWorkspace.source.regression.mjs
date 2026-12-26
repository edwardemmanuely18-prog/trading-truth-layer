import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const api = readFileSync("src/lib/feedback-centre-api.ts", "utf8");
const workspace = readFileSync("src/components/feedback-centre/FeedbackCentreWorkspace.tsx", "utf8");
const navbar = readFileSync("src/components/Navbar.tsx", "utf8");

for (const contract of [
  "Idempotency-Key",
  "Feedback-Form-Version",
  "/forms",
  "/items",
  "/messages",
  "/withdraw",
  "cache: \"no-store\"",
]) {
  assert.ok(api.includes(contract), "Missing API contract: " + contract);
}

for (const contract of [
  "customer_status_label",
  "Conversation timeline",
  "feedback.centre",
  "feedback.shared.read",
  "PRIVATE",
  "WORKSPACE_SHARED",
  'contact_channel: "IN_APP"',
  "getMyWorkspaceAuthorizationV2",
  "customer_status_summary",
  "customer_reply_allowed",
  "timeline_events",
  "WITHDRAWAL_REQUESTED",
  "timelineEntries",
  'event.event_code === "WITHDRAWAL_REQUESTED"',
  "await loadDetail()",
  "customer_decision_code",
  "item.expected_outcome",
  "item.actual_outcome",
  "item.reproduction_steps",
  "Object.entries(item.form_answers || {})",
  "replyWindowClosed",
]) {
  assert.ok(workspace.includes(contract), "Missing customer workflow contract: " + contract);
}

assert.ok(
  workspace.includes('authorization?.capabilities?.includes("feedback.shared.read")'),
  "Workspace-shared visibility must require explicit shared-read capability.",
);
assert.ok(workspace.includes("File uploads are temporarily unavailable"));
assert.ok(!/type=["']file["']/i.test(workspace), "Uploads must remain unavailable before FC-P02 runtime acceptance.");
assert.ok(!workspace.includes("internal_status"), "Internal workflow status must not be exposed in customer UI.");
assert.ok(!workspace.includes("internal_severity"), "Internal severity must not be exposed in customer UI.");
assert.ok(navbar.includes("Feedback Centre"));
assert.ok(navbar.includes("/feedback"));

const routeContracts = [
  ["src/app/workspace/[workspaceId]/feedback/page.tsx", 'mode="home"'],
  ["src/app/workspace/[workspaceId]/feedback/mine/page.tsx", 'mode="mine"'],
  ["src/app/workspace/[workspaceId]/feedback/new/page.tsx", 'mode="new"'],
  ["src/app/workspace/[workspaceId]/feedback/[feedbackId]/page.tsx", 'mode="detail"'],
];
for (const [path, mode] of routeContracts) {
  const page = readFileSync(path, "utf8");
  assert.ok(page.includes("FeedbackCentreWorkspace"), "Page must use shared workspace component: " + path);
  assert.ok(page.includes(mode), "Page has incorrect view mode: " + path);
}
console.log("FC-P03 customer workspace source contract passed.");
