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

assert.ok(staffShell.includes("feedbackWorkflowStatusLabel(item.workflow_status)"), "Sidebar queue statuses must use human-readable labels.");
assert.ok(staffShell.includes("feedbackPriorityLabel(item.internal_priority)"), "Sidebar queue priorities must not be shown raw.");
assert.ok(staffShell.includes("aria-label=\\"Operations queue\\""), "The operations queue must be rendered inside the workspace sidebar.");
assert.ok(staffShell.includes('Workspace navigation'), "The sidebar queue remains grouped under workspace navigation.");
assert.ok(component.includes("Feedback description"), "Feedback narrative is displayed under an explicit section heading.");
assert.ok(component.includes("Additional submitted details"), "Optional diagnostic fields have a titled section.");
assert.ok(component.includes("Submitted answers"), "Structured form responses have a titled section.");
assert.ok(component.includes("selected.form_answer_labels?.[key]"), "Structured form fields use canonical customer-facing labels.");
assert.ok(component.includes("field.value.trim().length > 0"), "Unsubmitted diagnostic fields are omitted instead of rendered as dashes.");
assert.ok(api.includes("form_answer_labels: Record<string, string>"), "Operations API types include canonical form-answer labels.");
assert.ok(component.includes("if (!selectedId)"), "A cleared queue selection removes stale detail content.");
assert.ok(component.includes("feedbackDecisionLabel(entry.decision_code)"), "Decision codes must use friendly labels.");
assert.ok(staffShell.includes('href: BASE + "/access"'), "Shared staff navigation must link to Staff Access.");
assert.ok(presentation.includes('P0: "Critical"') && presentation.includes('P3: "Low"'), "Priority codes must have human-readable names.");
