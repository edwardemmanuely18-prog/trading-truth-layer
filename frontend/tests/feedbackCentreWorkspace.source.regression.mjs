import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const api = readFileSync("src/lib/feedback-centre-api.ts", "utf8");
const workspace = readFileSync("src/components/feedback-centre/FeedbackCentreWorkspace.tsx", "utf8");
const navbar = readFileSync("src/components/Navbar.tsx", "utf8");

for (const contract of ["Idempotency-Key", "Feedback-Form-Version", "/forms", "/items", "/messages", "/withdraw"]) {
  assert.ok(api.includes(contract), "Missing API contract: " + contract);
}
for (const contract of ["customer_status_label", "Conversation timeline", "feedback.centre", "feedback.shared.read", "PRIVATE"]) {
  assert.ok(workspace.includes(contract), "Missing customer workflow contract: " + contract);
}
assert.ok(workspace.includes("File uploads are temporarily unavailable"));
assert.ok(!/type=["']file["']/i.test(workspace), "Uploads must remain unavailable before FC-P02 runtime acceptance.");
assert.ok(navbar.includes("Feedback Centre"));
assert.ok(navbar.includes("/feedback"));
console.log("FC-P03 customer workspace source contract passed.");
