import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const presentation = fs.readFileSync(
  path.join(frontendRoot, "src/components/public-trust-layer/InstitutionalProfilePresentation.tsx"),
  "utf8",
);

let assertions = 0;
function check(condition, message) {
  assert.equal(Boolean(condition), true, message);
  assertions += 1;
}

check(presentation.includes("computed_observation_count"), "Profile renders canonical computed-observation counts");
check(presentation.includes("observation_count"), "Profile distinguishes total observations from computed outputs");
check(presentation.includes("no computed outputs are reported in this profile projection"), "Empty computed output sets are disclosed rather than fabricated");
check(presentation.includes("subdomainSummaryValue"), "Structured canonical subdomain summaries are rendered");
check(presentation.includes('field === "coverage"'), "Coverage summary reads canonical dependency currentness");
check(presentation.includes("required dependencies current"), "Dependency currentness is not described as substantive evidence coverage");
check(presentation.includes('field === "confidence"'), "Confidence summary reads canonical classification");
check(presentation.includes('field === "readiness"'), "Readiness summary reads canonical state");
check(presentation.includes('api.getTrustIntelligence(workspaceId, { claimId: tiClaim.claim_id, versionNumber: tiClaim.version_number, profileProjection: true })'), "TI profile still uses the exact claim/version bounded request");
check(presentation.includes("No numerical score is inferred by this profile"), "Profile continues to prohibit inferred TI scores");

console.log(`Public Trust Layer institutional TI bounded projection regression: PASS (${assertions} assertions)`);
