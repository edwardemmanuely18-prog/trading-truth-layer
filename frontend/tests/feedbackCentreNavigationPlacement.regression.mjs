import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const navbar = readFileSync("src/components/Navbar.tsx", "utf8");
const utilityStart = navbar.indexOf('aria-label="TTL public and reference navigation"');
const utilityEnd = navbar.indexOf("</nav>", utilityStart);
assert.ok(utilityStart >= 0 && utilityEnd > utilityStart, "global utility navigation must exist");
const utility = navbar.slice(utilityStart, utilityEnd);

for (const label of ["Home", "How It Works", "Guidebooks", "Feedback Centre"]) {
  assert.ok(utility.includes(label), label + " must be in the global utility navigation");
}
assert.ok(utility.includes('href={base + "/feedback"}'), "Feedback Centre must route to the active workspace");
assert.ok(utility.includes("utilityNavClass(feedbackCentreActive)"), "active route styling must be preserved");
assert.ok(utility.includes("resolvedWorkspaceId ? ("), "Feedback Centre must be scoped to a resolved workspace");

const institutionalStart = navbar.indexOf('aria-label="Primary institutional domains"');
const institutionalEnd = navbar.indexOf("</nav>", institutionalStart);
assert.ok(institutionalStart >= 0 && institutionalEnd > institutionalStart, "institutional domain navigation must exist");
const institutional = navbar.slice(institutionalStart, institutionalEnd);
assert.ok(!institutional.includes('"Feedback Centre"'), "Feedback Centre must not remain an institutional-domain tile");
console.log("Feedback Centre global navigation placement regression passed.");
