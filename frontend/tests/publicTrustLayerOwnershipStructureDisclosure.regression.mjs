import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const root = path.join(process.cwd(), "src", "components", "public-trust-layer");
const profile = fs.readFileSync(path.join(root, "InstitutionalProfilePresentation.tsx"), "utf8");
const coverage = fs.readFileSync(path.join(root, "InstitutionalProfileSectionCoverage.tsx"), "utf8");
const ownership = fs.readFileSync(path.join(root, "PTLOwnershipStructureReadOnly.tsx"), "utf8");
const profileNormalized = profile.replace(/\\s+/g, " ");
const allDisclosureText = [profile, coverage, ownership].join(" ").replace(/\\s+/g, " ");

const checks = [
  [
    "Ownership projection is mounted only for an INSTITUTION subject",
    profile.includes('{subject.subject_type === "INSTITUTION" ? (') &&
      profile.includes('data-testid="ptl-ownership-structure-projection"'),
  ],
  [
    "Ownership projection reads the exact workspace and subject",
    profile.includes("getPTLOwnershipStructure(workspaceId, match.subject_id)") &&
      ownership.includes("result.workspace_id !== workspaceId || result.subject_id !== subjectId"),
  ],
  [
    "Ownership API response is restricted to INSTITUTION subjects",
    ownership.includes('result.subject_type !== "INSTITUTION"'),
  ],
  [
    "Ownership panel has a stable regression identifier",
    ownership.includes('data-testid="ptl-ownership-structure-projection"') &&
      profile.includes('data-testid="ptl-ownership-structure-projection"'),
  ],
  [
    "Missing ownership declaration is shown as NOT ASSESSED",
    ownership.includes('current ? label(current.lifecycle_state) : "NOT ASSESSED"') &&
      ownership.includes("legal ownership and control structure remain not assessed"),
  ],
  [
    "Relationship graph associations are not presented as legal ownership",
    ownership.includes("not shareholders, parent/subsidiary entities, beneficial owners, controlling persons or equity percentages"),
  ],
  [
    "Ownership and control require an authoritative subject-scoped declaration",
    coverage.includes("No canonical subject-level legal-entity or ownership source is currently mapped into PTL-01") &&
      coverage.includes("remain unassessed here—not evidence of absence"),
  ],
  [
    "Entity Discovery and IEC topology are not treated as accepted legal ownership",
    coverage.includes("Entity Discovery preserves raw source relationship assertions") &&
      coverage.includes("does not assign legal semantics"),
  ],
  [
    "Account ownership remains a separate account-scoped contract",
    profile.includes('id="account-ownership"') &&
      profile.includes("No institution-level ownership record is copied into an account."),
  ],
  [
    "Ownership declaration status does not imply independent verification",
    ownership.includes("NOT INDEPENDENTLY VERIFIED") &&
      ownership.includes("Workspace review is not independent legal verification."),
  ],
  [
    "The institutional relationship view keeps the ownership panel within its subject section",
    profileNormalized.includes('subject.subject_type === "INSTITUTION" ? ( <div data-testid="ptl-ownership-structure-projection"'),
  ],
];

for (const [description, passed] of checks) {
  assert.equal(Boolean(passed), true, description);
}

console.log(
  `Public Trust Layer Ownership & Structure disclosure regression: PASS (${checks.length} assertions)`
);
