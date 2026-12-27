import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const api = readFileSync("src/lib/platform-feedback-operations-api.ts", "utf8");
const component = readFileSync("src/components/feedback-centre/FeedbackOperationsWorkbench.tsx", "utf8");
const page = readFileSync("src/app/internal/feedback-operations/operations/page.tsx", "utf8");
const staffShell = readFileSync("src/components/feedback-centre/FeedbackStaffWorkspaceShell.tsx", "utf8");
const presentation = readFileSync("src/lib/feedback-centre-presentation.ts", "utf8");

for (const endpoint of [
  "/overview",
  "/queues/",
  "/items/",
  "/triage",
  "/assignment",
  "/internal-notes",
  "/responses",
  "/decisions",
  "/transitions",
]) {
  assert.ok(api.includes(endpoint), "Missing API endpoint: " + endpoint);
}

for (const contract of [
  "expected_row_version",
  "customer_visible",
  "customer_rationale",
  "internal_rationale",
  "Internal investigation note",
  "Customer response",
  "Versioned decision",
  "Workflow transition",
  "Assignment history",
  "Decision history",
]) {
  assert.ok(component.toLowerCase().includes(contract.toLowerCase()), "Missing UI contract: " + contract);
}

assert.ok(component.includes("selected.row_version"), "Every mutation must use the current row version.");
assert.ok(component.toLowerCase().includes("separate investigation grant"), "Internal notes must be investigator-grant scoped.");
assert.ok(component.includes("feedback.respond"), "Customer responses require the separate response grant.");
assert.ok(component.includes("Attachment uploads are intentionally not included"));
assert.ok(!/type=["']file["']/i.test(component), "FC-P04 must not expose attachment upload controls.");
assert.ok(page.includes("FeedbackOperationsWorkbench"), "The dedicated operations route must render the existing workbench.");
assert.ok(page.includes("index: false") && page.includes("follow: false"), "Internal workbench page must not be indexed.");
console.log("FC-P04 internal workbench source regression passed.");

assert.ok(component.includes("feedbackWorkflowStatusLabel(row.workflow_status)"), "Queue statuses must use human-readable labels.");
assert.ok(component.includes("feedbackPriorityLabel(row.internal_priority)"), "Priority codes must not be shown raw.");
assert.ok(component.includes("feedbackDecisionLabel(entry.decision_code)"), "Decision codes must use friendly labels.");
assert.ok(staffShell.includes('href: BASE + "/access"'), "Shared staff navigation must link to Staff Access.");
assert.ok(presentation.includes('P0: "Critical"') && presentation.includes('P3: "Low"'), "Priority codes must have human-readable names.");
