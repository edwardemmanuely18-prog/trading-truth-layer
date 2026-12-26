import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const api = readFileSync("src/lib/platform-feedback-intelligence-api.ts", "utf8");
const component = readFileSync("src/components/feedback-centre/FeedbackIntelligenceDashboard.tsx", "utf8");
const page = readFileSync("src/app/internal/feedback-operations/intelligence/page.tsx", "utf8");

for (const endpoint of [
  "/overview",
  "/product-areas",
  "/recurring",
  "/assessments/run",
  "/assessments/pending",
  "/review",
]) assert.ok(api.includes(endpoint), "Missing intelligence API endpoint: " + endpoint);

for (const contract of [
  "Reported sentiment",
  "Product-area reporting",
  "Recurring themes",
  "PENDING_HUMAN",
  "Generate suggestions",
  "Confirm",
  "Reject",
  "feedback.investigate",
  "feedback.analytics.read",
  "Customer-reported sentiment was not changed",
]) assert.ok(component.toLowerCase().includes(contract.toLowerCase()), "Missing intelligence UI contract: " + contract);

assert.ok(page.includes("FeedbackIntelligenceDashboard"));
assert.ok(page.includes("index: false") && page.includes("follow: false"));
assert.ok(!/type=["']file["']/i.test(component), "Intelligence must not expose attachment upload controls.");
console.log("FC-P05 Feedback Intelligence source regression passed.");
