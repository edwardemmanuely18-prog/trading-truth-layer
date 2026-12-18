import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const componentPath = path.join(
  process.cwd(),
  "src",
  "components",
  "public-trust-layer",
  "InstitutionalProfilePresentation.tsx"
);

const source = fs.readFileSync(componentPath, "utf8");
const normalized = source.replace(/\s+/g, " ");

const checks = [
  [
    "Ownership panel is conditional on the configured section",
    normalized.includes(
      'includedSections.some((section) => String(section).toLowerCase() === "ownership_and_structure")'
    ),
  ],
  [
    "Ownership disclosure is restricted to institutional subjects",
    normalized.indexOf('{isInstitution ? <InstitutionalProfileSectionCoverage') >= 0 &&
      normalized.indexOf('ownershipContent={includedSections.some((section) => String(section).toLowerCase() === "ownership_and_structure")') >
        normalized.indexOf('{isInstitution ? <InstitutionalProfileSectionCoverage'),
  ],
  [
    "Ownership panel has a stable test identifier",
    normalized.includes('data-testid="ptl-ownership-structure-not-assessed"'),
  ],
  [
    "Ownership status is explicitly NOT ASSESSED",
    normalized.includes("NOT ASSESSED"),
  ],
  [
    "PTL relationship records are distinguished from legal ownership",
    normalized.includes("they are not legal ownership, parent/subsidiary or control evidence"),
  ],
  [
    "Beneficial ownership and controlling persons are not inferred",
    normalized.includes("beneficial owners, controlling persons"),
  ],
  [
    "Authoritative subject-scoped ownership evidence is required",
    normalized.includes("authoritative, subject-scoped legal ownership source"),
  ],
  [
    "IEC topology and discovery observations are not ownership substitutes",
    normalized.includes("IEC source topology, discovery candidates and raw source relationship observations are not substitutes"),
  ],
  [
    "Existing Institution-linked strategies label is preserved",
    normalized.includes("Institution-linked strategies"),
  ],
];

for (const [description, passed] of checks) {
  assert.equal(passed, true, description);
}

console.log(
  `Public Trust Layer Ownership & Structure disclosure regression: PASS (${checks.length} assertions)`
);