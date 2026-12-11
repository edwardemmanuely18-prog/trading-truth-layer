import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const component = fs.readFileSync(
  path.join(frontendRoot, "src/components/public-trust-layer/ProfileFoundationWorkspace.tsx"),
  "utf8",
);
const presentation = fs.readFileSync(
  path.join(frontendRoot, "src/lib/public-trust-layer-presentation.ts"),
  "utf8",
);

const requiredDisplayCallSites = [
  "formatPtlDisplayLabel(profile.institution_type)",
  "formatPtlDisplayLabel(selectedIecProfile.institution_type)",
  "formatPtlDisplayLabel(subject.profile_status)",
  "formatPtlDisplayLabel(selectedSubjectIecProfile.institution_type)",
  "formatPtlDisplayLabel(draft.lifecycle_state)",
  "formatPtlDisplayLabel(draft.publication_type)",
  "formatPtlDisplayLabel(section)",
  "formatPtlDisplayLabel(subject.subject_code)",
];
for (const callSite of requiredDisplayCallSites) {
  assert.ok(component.includes(callSite), `Missing readable PTL display formatter call: ${callSite}`);
}

const rawDisplayExpressions = [
  "{profile.institution_type}",
  "{selectedIecProfile.institution_type}",
  "{subject.profile_status}",
  "{selectedSubjectIecProfile?.institution_type ||",
  "{draft.lifecycle_state}",
  "{draft.publication_type}",
  "{SECTION_LABELS[section] ?? section}",
];
for (const expression of rawDisplayExpressions) {
  assert.ok(!component.includes(expression), `Raw machine-readable label remains visible: ${expression}`);
}

// Display formatting must never replace canonical values used in requests.
assert.ok(component.includes("value={profile.institutional_profile_id}"));
assert.ok(component.includes("iec_institutional_profile_id: selectedIecInstitutionalProfileId"));
assert.ok(component.includes("formatPtlDisplayLabel"));
assert.ok(presentation.includes('aifmd: "AIFMD"'));
assert.ok(presentation.includes('nav: "NAV"'));
assert.ok(presentation.includes('kyc: "KYC"'));
assert.ok(presentation.includes('mifid: "MiFID"'));

// The extracted visual concepts are presentation-only and preserve domain ownership.
assert.ok(component.includes("Three distinct subjects. Shared governed infrastructure."));
assert.ok(component.includes("Shared governed evidence and claim infrastructure"));
assert.ok(component.includes("Canonical claims, evidence, trust assessments and market context remain owned"));
assert.ok(component.includes("Profile review depth"));
assert.ok(component.includes("They are not completion states, scores or verification outcomes"));
assert.ok(component.includes("Evidence and assessment outcomes must be supplied by their authoritative TTL domains"));

console.log(`Profile Foundation presentation source regression: PASS (${requiredDisplayCallSites.length + rawDisplayExpressions.length + 12} assertions)`);
