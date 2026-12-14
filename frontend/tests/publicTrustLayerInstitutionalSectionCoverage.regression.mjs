import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const componentPath = "src/components/public-trust-layer/InstitutionalProfileSectionCoverage.tsx";
const presentationPath = "src/components/public-trust-layer/InstitutionalProfilePresentation.tsx";
const component = readFileSync(componentPath, "utf8");
const presentation = readFileSync(presentationPath, "utf8");

const sectionKeys = [
  "institutional_identity",
  "ownership_and_structure",
  "leadership_and_personnel",
  "governance",
  "operational_arrangements",
  "investment_operations",
  "claims_and_representations",
  "institutional_assessment",
  "historical_development",
];

for (const key of sectionKeys) {
  assert.ok(component.includes(`key: "${key}"`), `Missing institutional section mapping: ${key}`);
}

const canonicalPillarAnchors = [
  "P01 · Identity",
  "P02 · Infrastructure",
  "P03 · Financial",
  "P04 · Trading",
  "P05 · Risk",
  "P06 · Governance",
  "P07 · Due Diligence",
  "P11 · Reputation",
  "P01–P11 lower pillars · P12 synthesis",
];
for (const pillar of canonicalPillarAnchors) {
  assert.ok(component.includes(pillar), `Missing canonical pillar crosswalk anchor: ${pillar}`);
}

assert.ok(component.includes("P01–P12 as assigned by Claim Operations"));
assert.ok(component.includes("P08 Transparency and P09 Integrity"));
assert.ok(component.includes("P12 remains the Trust Intelligence synthesis of P01–P11"));
assert.ok(component.includes("not proof of legal ownership or beneficial control"));
assert.ok(component.includes("do not establish operating effectiveness or successful acquisition"));
assert.ok(component.includes("NOT PRESENT IN PTL-01"));
assert.ok(component.includes("SEPARATE WORKSPACE"));

assert.ok(presentation.includes('import InstitutionalProfileSectionCoverage from "@/components/public-trust-layer/InstitutionalProfileSectionCoverage";'));
assert.ok(presentation.includes("<InstitutionalProfileSectionCoverage"));
assert.ok(presentation.includes("includedSections={includedSections}"));

// Ensure the required component props are represented by the parent invocation.
for (const prop of [
  "workspaceId",
  "includedSections",
  "hasIecIdentity",
  "activeRelationshipCount",
  "sourceConnectionCount",
  "sourceNodeCount",
  "hasGovernanceSummary",
  "hasFinancialSummary",
  "hasTradingSummary",
  "hasRiskSummary",
  "mappedClaimVersionCount",
  "hasTrustAssessment",
]) {
  assert.ok(component.includes(`${prop}:`), `Missing component prop contract: ${prop}`);
  assert.ok(presentation.includes(`${prop}=`), `Parent does not provide component prop: ${prop}`);
}
assert.doesNotMatch(component, /evidenceRecordCount/, "Unused, unprovided evidenceRecordCount prop must not remain");

// Preserve the existing twelve-section presentation navigation.
for (const label of [
  "Overview",
  "Identity & IEC",
  "Funds & Strategies",
  "Profile Sections",
  "Financial & Trading",
  "Risk & Market",
  "Evidence",
  "Claims & TVS",
  "Trust Intelligence",
  "IIS Investigations",
  "Governance & Compliance",
  "Publications & Disclosure",
]) {
  assert.ok(presentation.includes(`"${label}"`), `Existing profile navigation label changed or removed: ${label}`);
}

// The section crosswalk is read-only and must not introduce write operations.
assert.doesNotMatch(component, /fetch\s*\(|\bPOST\b|\bPATCH\b|\bPUT\b|savePTL|updatePTLSubject/);

console.log(`PTL Institutional Section Coverage regression: PASS (${sectionKeys.length} section contracts, canonical P01–P12 boundary, 12 navigation labels, read-only boundary)`);
