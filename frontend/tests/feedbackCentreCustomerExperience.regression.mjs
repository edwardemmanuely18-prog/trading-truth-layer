import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const api = readFileSync("src/lib/feedback-centre-api.ts", "utf8");
const ui = readFileSync("src/components/feedback-centre/FeedbackCentreWorkspace.tsx", "utf8");
const route = readFileSync("../backend/app/api/routes/feedback_centre_v1.py", "utf8");
const service = readFileSync("../backend/app/services/feedback_centre_v1/service.py", "utf8");

for (const marker of [
  "getFeedbackOverview",
  "/overview",
  "FeedbackListFilters",
  "total_count: number",
  "status?: string",
  "feedback_type_code?: string",
  "product_area_code?: string",
  "sort_by?: \"created_at\" | \"updated_at\"",
]) assert.ok(api.includes(marker), "Missing customer Feedback Centre API contract: " + marker);

for (const marker of [
  "Your feedback at a glance",
  "Total submissions",
  "Under review",
  "Awaiting your input",
  "Recently updated",
  "My Feedback register",
  "Search by title or reference",
  "Apply filters",
  "Reset filters",
  "All statuses",
  "All types",
  "All product areas",
  "Recently updated",
  "Newest submitted",
  "goToNextPage",
  "goToPreviousPage",
  "Page {pageIndex + 1}",
  "Customer-visible progress",
  "STATUS_UPDATED",
  "DECISION_PUBLISHED",
]) assert.ok(ui.includes(marker), "Missing customer-facing Feedback Centre refinement: " + marker);

assert.ok(route.includes("/workspaces/{workspace_id}/feedback/v1/overview"));
assert.ok(route.includes("get_customer_feedback_overview("));
assert.ok(route.includes("status=status"));
assert.ok(route.includes("feedback_type_code=feedback_type_code"));
assert.ok(route.includes("product_area_code=product_area_code"));
assert.ok(route.includes("search=search"));
assert.ok(route.includes("sort_by=sort_by"));
assert.ok(service.includes("FeedbackItemV1.workspace_id == workspace_id"));
assert.ok(service.includes("FeedbackItemV1.submitter_user_id == user_id"));
assert.ok(service.includes("total_count = int(query.order_by(None).count())"));
assert.ok(service.includes("sort_column.desc(), FeedbackItemV1.feedback_id.desc()"));
assert.ok(service.includes("_decode_cursor(cursor, sort_by=sort_by)"));
assert.ok(service.includes("FeedbackItemV1.title.icontains(search_term, autoescape=True)"));

assert.ok(!/type=["']file["']/i.test(ui), "Customer UI must not enable attachment uploads.");
assert.ok(!ui.includes("unread messages"), "UI must not claim unread-message counts without read receipts.");
console.log("Feedback Centre customer overview, register, pagination and detail regression passed.");

assert.ok(ui.includes("feedbackDecisionLabel(item.customer_decision_code)"), "Customer decision labels must be human-readable.");
