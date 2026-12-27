import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const profilePath = path.join(
  process.cwd(),
  "src",
  "components",
  "public-trust-layer",
  "InstitutionalProfilePresentation.tsx"
);
const coveragePath = path.join(
  process.cwd(),
  "src",
  "components",
  "public-trust-layer",
  "InstitutionalProfileSectionCoverage.tsx"
);
const ownershipPath = path.join(
  process.cwd(),
  "src",
  "components",
  "public-trust-layer",
  "PTLOwnershipStructureReadOnly.tsx"
);

const profile = fs.readFileSync(profilePath, "utf8");
const coverage = fs.readFileSync(coveragePath, "utf8");
const ownership = fs.readFileSync(ownershipPath, "utf8");
const profileNormalized = profile.replace(/\s+/g, " ");
const allDisclosureText = [profile, coverage, ownership].join(" ").replace(/\s+/g, " ");

const checks = [
  [
    "Ownership panel is nested under the institutional-subject branch",
    profileNormalized.includes('{subject.subject_type === "INSTITUTION" ? (') && profileNormalized.includes("Ownership and control declaration"),
  ],
  [
    "Ownership disclosure is restricted to the configured ownership section",
    profileNormalized.includes('const ownershipRead = match.subject_type === "INSTITUTION"') && profileNormalized.includes("getPTLOwnershipStructure(workspaceId, match.subject_id)"),
  ],
  [
    "Ownership read model is mounted in the profile presentation",
    profileNormalized.includes('ownershipStructure?.availability === "AVAILABLE"') && profileNormalized.includes('ownershipStructure?.availability === "NOT_RECORDED"'),
  ],
  [
    "Ownership panel has a stable test identifier",
    profile.includes('data-testid="ptl-ownership-structure-projection"'),
  ],
  [
    "Missing ownership state is explicitly NOT ASSESSED",
    profile.includes('ownershipStructure?.availability === "NOT_RECORDED"') && profile.includes("No ownership declaration is recorded for this institution."),
  ],
  [
    "PTL relationship records are distinguished from legal ownership",
    allDisclosureText.includes("not shareholders, parent/subsidiary entities, beneficial owners, controlling persons or equity percentages"),
  ],
  [
    "Beneficial ownership and controlling persons are not inferred",
    allDisclosureText.includes("beneficial owners, controlling persons or equity percentages"),
  ],
  [
    "Authoritative subject-scoped ownership evidence is required",
    allDisclosureText.includes("No canonical subject-level legal-entity or ownership source is currently mapped into PTL-01"),
  ],
  [
    "IEC topology and discovery observations are not ownership substitutes",
    allDisclosureText.includes("IEC topology, management associations or Entity Discovery records"),
  ],
  [
    "Institution-to-fund and strategy relationship wording is preserved",
    profileNormalized.includes("governed institution, fund and strategy associations") && profileNormalized.includes("Inspect fund and strategy links"),
  ],
];

for (const [description, passed] of checks) {
  assert.equal(passed, true, description);
}

console.log(
  `Public Trust Layer Ownership & Structure disclosure regression: PASS (${checks.length} assertions)`
);
