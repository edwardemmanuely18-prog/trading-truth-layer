import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const customerApi = readFileSync("src/lib/feedback-centre-api.ts", "utf8");
const customer = readFileSync("src/components/feedback-centre/FeedbackCentreWorkspace.tsx", "utf8");
const operationsApi = readFileSync("src/lib/platform-feedback-operations-api.ts", "utf8");
const operations = readFileSync("src/components/feedback-centre/FeedbackOperationsWorkbench.tsx", "utf8");

for (const contract of [
  "getFeedbackSatisfaction",
  "submitFeedbackSatisfaction",
  "/satisfaction",
  "Idempotency-Key",
]) assert.ok(customerApi.includes(contract), "Missing customer satisfaction API contract: " + contract);

for (const contract of [
  "Post-resolution feedback",
  "How was the outcome?",
  "satisfactionRating",
  "satisfactionHelpful",
  "satisfactionIdempotencyKey",
  "Submit satisfaction feedback",
  "satisfaction.submitted",
]) assert.ok(customer.includes(contract), "Missing post-resolution survey UI: " + contract);

for (const contract of [
  "createFeedbackImprovementLink",
  "retireFeedbackImprovementLink",
  "/improvement-links",
  "/retire",
  "expected_row_version",
]) assert.ok(operationsApi.includes(contract), "Missing product integration API contract: " + contract);

for (const contract of [
  "Product improvement integrations",
  "ENGINEERING",
  "INCIDENT",
  "ROADMAP",
  "RELEASE",
  "PULL_REQUEST",
  "DEPLOYMENT",
  "Retire link",
  "can_manage_improvement_links",
  "can_read_improvement_links",
  "selected.row_version",
  "rel=\"noopener noreferrer nofollow\"",
]) assert.ok(operations.includes(contract), "Missing staff link management UI: " + contract);

assert.ok(!/type=["']file["']/i.test(customer), "FC-P06 must not add attachment upload controls.");
assert.ok(!/type=["']file["']/i.test(operations), "FC-P06 must not add attachment upload controls.");
console.log("FC-P06 product improvement and satisfaction source regression passed.");
