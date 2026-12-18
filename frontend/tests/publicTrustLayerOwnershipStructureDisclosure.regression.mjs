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
    profileNormalized.includes("{isInstitution ? <InstitutionalProfileSectionCoverage"),
  ],
  [
    "Ownership disclosure is restricted to the configured ownership section",
    profileNormalized.includes(
      'ownershipContent={includedSections.some((section) => String(section).toLowerCase() === "ownership_and_structure")'
    ),
  ],
  [
    "Ownership read model is mounted in the profile presentation",
    profileNormalized.includes("<PTLOwnershipStructureReadOnly workspaceId={workspaceId} subjectId={subject.subject_id} />"),
  ],
  [
    "Ownership panel has a stable test identifier",
    ownership.includes('data-testid="ptl-ownership-structure-projection"'),
  ],
  [
    "Missing ownership state is explicitly NOT ASSESSED",
    ownership.includes('current ? label(current.lifecycle_state) : "NOT ASSESSED"'),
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
    "Existing Institution-linked strategies label is preserved",
    profileNormalized.includes("Institution-linked strategies"),
  ],
];

for (const [description, passed] of checks) {
  assert.equal(passed, true, description);
}

console.log(
  `Public Trust Layer Ownership & Structure disclosure regression: PASS (${checks.length} assertions)`
);
