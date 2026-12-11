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
const api = fs.readFileSync(path.join(frontendRoot, "src/lib/api.ts"), "utf8");

let assertions = 0;
function check(condition, message) {
  assert.equal(Boolean(condition), true, message);
  assertions += 1;
}

// The exact institution-to-claim mapping should publish independently of
// slower evidence and IIS reads.
const claimRead = presentation.indexOf(
  "const claimsRead = getPTLInstitutionalClaims(workspaceId, subject.subject_id)",
);
const claimPublication = presentation.indexOf("void claimsRead.then", claimRead);
const sharedSettled = presentation.indexOf(
  "Promise.allSettled([evidenceRead, claimsRead, investigationRead])",
  claimRead,
);
check(claimRead >= 0, "Institutional claims projection is started as its own request");
check(claimPublication > claimRead, "Claims projection has its own completion handler");
check(sharedSettled > claimPublication, "Claims are published before the shared remaining-domain loading barrier");
check(
  presentation.includes("setInstitutionalClaims(value)"),
  "Exact scoped claim mapping is committed as soon as its request resolves",
);
check(
  presentation.includes("setDomainLoading(false)"),
  "The remaining evidence/IIS loading indicator still settles after all domain requests",
);
check(
  presentation.includes("Promise.allSettled([evidenceRead, claimsRead, investigationRead])"),
  "Evidence, claims and IIS requests remain concurrent and independently failure-tolerant",
);

// Trust Intelligence is requested from the exact mapped P12 claim and version
// with a bounded profile projection, not a workspace-wide overview register.
check(
  presentation.includes("api.getTrustIntelligence(workspaceId, { claimId: tiClaim.claim_id, versionNumber: tiClaim.version_number, profileProjection: true })"),
  "Institutional profile sends the exact P12 claim/version and profile projection selector",
);
check(
  presentation.includes("value.workspace_id === workspaceId && value.claim_id === tiClaim?.claim_id && value.version_number === tiClaim?.version_number"),
  "Trust Intelligence response is still reconciled to the exact workspace/claim/version",
);
check(
  api.includes("profileProjection?: boolean"),
  "Trust Intelligence API client supports the optional profile projection",
);
check(
  api.includes('query.set("profile_projection", "true")'),
  "Trust Intelligence API client sends the profile-only projection selector",
);
check(
  presentation.includes("setTrustIntelligenceLoading(Boolean(tiClaim?.claim_id))"),
  "Trust Intelligence has an independent loading state",
);

console.log(
  `Public Trust Layer Institutional Profile Trust Intelligence latency regression: PASS (${assertions} assertions)`,
);
