import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const root = path.join(process.cwd(), "src", "components", "public-trust-layer");
const profile = fs.readFileSync(path.join(root, "InstitutionalProfilePresentation.tsx"), "utf8");
const coverage = fs.readFileSync(path.join(root, "InstitutionalProfileSectionCoverage.tsx"), "utf8");
const ownership = fs.readFileSync(path.join(root, "PTLOwnershipStructureReadOnly.tsx"), "utf8");
const profileNormalized = profile.replace(/\s+/g, " ");
const allDisclosureText = [profile, coverage, ownership].join(" ").replace(/\s+/g, " ");

const checks = [
  [
    "Ownership declaration read is requested only for an institution subject",
    profile.includes('const ownershipRead = match.subject_type === "INSTITUTION"') &&
      profile.includes("getPTLOwnershipStructure(workspaceId, match.subject_id)"),
  ],
  [
    "Ownership declaration read validates exact workspace and subject",
    profile.includes("ownership.workspace_id === workspaceId && ownership.subject_id === match.subject_id"),
  ],
  [
    "Ownership disclosure is nested in the institutional relationship section",
    (() => {
      const relationshipSectionStart = profile.indexOf('id="entity-relationships"');
      const businessMandateSectionStart = profile.indexOf('id="business-mandate"');
      const relationshipSection = relationshipSectionStart >= 0 && businessMandateSectionStart > relationshipSectionStart
        ? profile.slice(relationshipSectionStart, businessMandateSectionStart)
        : "";
      return relationshipSection.includes('subject.subject_type === "INSTITUTION" ? (') &&
        relationshipSection.includes("Ownership and control declaration") &&
        relationshipSection.includes('className="mt-4 rounded-xl border border-slate-200 p-4"');
    })(),
  ],
  [
    "Ownership declaration is explicitly distinguished from independent verification",
    profile.includes("Independent verification not established"),
  ],
  [
    "Missing ownership state is explicitly NOT ASSESSED in the dedicated read model",
    ownership.includes('current ? label(current.lifecycle_state) : "NOT ASSESSED"') &&
      ownership.includes("legal ownership and control structure remain not assessed"),
  ],
  [
    "Dedicated ownership read model validates INSTITUTION subject type",
    ownership.includes('result.subject_type !== "INSTITUTION"'),
  ],
  [
    "Ownership panel has a stable test identifier",
    ownership.includes('data-testid="ptl-ownership-structure-projection"'),
  ],
  [
    "PTL relationship associations are not represented as legal ownership",
    allDisclosureText.includes("not shareholders, parent/subsidiary entities, beneficial owners, controlling persons or equity percentages"),
  ],
  [
    "Beneficial ownership and controlling persons are not inferred",
    allDisclosureText.includes("beneficial owners, controlling persons or equity percentages"),
  ],
  [
    "Authoritative subject-scoped ownership evidence is required",
    coverage.includes("No canonical subject-level legal-entity or ownership source is currently mapped into PTL-01") &&
      coverage.includes("remain unassessed here—not evidence of absence"),
  ],
  [
    "Entity Discovery relationship assertions are not treated as accepted legal semantics",
    coverage.includes("Entity Discovery preserves raw source relationship assertions") &&
      coverage.includes("does not assign legal semantics"),
  ],
  [
    "Account ownership remains a separate account-scoped contract",
    profile.includes('id="account-ownership"') &&
      profile.includes("No institution-level ownership record is copied into an account."),
  ],
  [
    "Institutional ownership disclosure is limited to declared records",
    profile.includes("ownershipStructure.current.structure_payload.relationships.slice(0, 8)") &&
      profile.includes("ownershipStructure.current.source_classification"),
  ],
];

for (const [description, passed] of checks) {
  assert.equal(Boolean(passed), true, description);
}

console.log(
  `Public Trust Layer Ownership & Structure disclosure regression: PASS (${checks.length} assertions)`
);
