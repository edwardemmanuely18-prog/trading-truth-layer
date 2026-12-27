import assert from "node:assert/strict";
import fs from "node:fs";

const paths = [
  "src/components/feedback-centre/FeedbackCentreWorkspace.tsx",
  "src/components/feedback-centre/FeedbackOperationsWorkbench.tsx",
  "src/components/feedback-centre/FeedbackIntelligenceDashboard.tsx",
  "src/components/feedback-centre/TTLStaffAccessManagement.tsx",
];

for (const path of paths) {
  const source = fs.readFileSync(path, "utf8");
  assert.ok(
    source.includes('from "@/lib/feedback-centre-time"'),
    `${path} must use the shared Feedback Centre UTC formatter`,
  );
  assert.ok(
    !source.includes("toLocaleDateString(") && !source.includes("date.toLocaleString(") && !source.includes("parsed.toLocaleString("),
    `${path} must not format dates or timestamps using the browser's local timezone`,
  );
}

const customer = fs.readFileSync(paths[0], "utf8");
const operations = fs.readFileSync(paths[1], "utf8");
const intelligence = fs.readFileSync(paths[2], "utf8");
const staffAccess = fs.readFileSync(paths[3], "utf8");

assert.ok(customer.includes("formatFeedbackUtcDateTime("), "customer feedback history and details use UTC date/time");
assert.ok(operations.includes("formatFeedbackUtcDateTime("), "operations history and activity use UTC date/time");
assert.ok(intelligence.includes("formatFeedbackUtcDate("), "intelligence daily trend uses UTC date buckets");
assert.ok(intelligence.includes("formatFeedbackUtcDateTime("), "intelligence recurring-theme timestamps use UTC date/time");
assert.ok(staffAccess.includes("formatFeedbackUtcDateTime("), "staff grant history and review queue use UTC date/time");

console.log("Feedback Centre UTC source regression: PASS");
