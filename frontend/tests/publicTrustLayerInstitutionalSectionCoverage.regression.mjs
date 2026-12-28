import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const presentationPath = "src/components/public-trust-layer/InstitutionalProfilePresentation.tsx";
const presentation = readFileSync(presentationPath, "utf8");

const expectedInstitutionSections = [
  ["identity-registration", "Entity Identity & Registration"],
  ["source-connections", "Identity & Source Connections"],
  ["entity-relationships", "Corporate Structure & Entity Relationships"],
  ["business-mandate", "Business Activities & Mandate"],
  ["institutional-documents", "Institutional Documents & Declarations"],
  ["profile-governance", "Access, Administration & Profile Governance"],
  ["mapped-claims", "Mapped Claims & Pillar Directory"],
  ["publication-disclosure", "Publication, Sharing & Disclosure"],
];

for (const [id, label] of expectedInstitutionSections) {
  assert.ok(presentation.includes('id: "' + id + '"'), "Missing permanent institution navigation id: " + id);
  assert.ok(presentation.includes('label: "' + label + '"'), "Missing permanent institution navigation label: " + label);
  assert.ok(presentation.includes('id="' + id + '"'), "Missing institution section destination: " + id);
}

const expectedAccountSections = [
  ["account-identity", "Account Identity & Classification"],
  ["account-provider", "Provider, Custodian & Issuer"],
  ["account-association", "Account Holder & Associated Institution"],
  ["account-ownership", "Account Ownership & Authorised Parties"],
  ["account-mandate", "Account Configuration & Mandate"],
  ["account-connections", "Linked Systems & Source Connections"],
  ["account-documents", "Account Agreements & Documentation"],
  ["account-access-disclosure", "Access, Administration & Disclosure"],
];
for (const [id, label] of expectedAccountSections) {
  assert.ok(presentation.includes('id: "' + id + '"'), "Missing permanent account navigation id: " + id);
  assert.ok(presentation.includes('label: "' + label + '"'), "Missing permanent account navigation label: " + label);
  assert.ok(presentation.includes('id="' + id + '"'), "Missing account section destination: " + id);
}

assert.ok(presentation.includes("const navigation = isAccount ? ACCOUNT_NAVIGATION : INSTITUTION_NAVIGATION"));
assert.ok(presentation.includes("getPTLSubject(workspaceId, subjectId)"));
assert.ok(presentation.includes("getPTLRelationshipGraph(workspaceId, match.subject_id)"));
assert.ok(presentation.includes("getProfileTopology(workspaceId, match.iec_institutional_profile_id)"));
assert.ok(presentation.includes("getPTLInstitutionalClaims(workspaceId, match.subject_id)"));
assert.ok(presentation.includes("listPTLPublicationDrafts(workspaceId, match.subject_id)"));
assert.ok(presentation.includes("getPTLOwnershipStructure(workspaceId, match.subject_id)"));

assert.ok(presentation.includes("Legal form and registration number not available"));
assert.ok(presentation.includes("Registered addresses and official contacts not available"));
assert.ok(presentation.includes("Regulatory registration identifiers not available"));
assert.ok(presentation.includes("Institution-scoped document register not integrated"));
assert.ok(presentation.includes("Subject-scoped access-role contract not integrated"));
assert.ok(presentation.includes("Account-holder relationship not present in matched evidence"));
assert.ok(presentation.includes("Ownership and authorised-party declarations not present in matched evidence"));
assert.ok(presentation.includes("Formal mandate and permission declarations not present in matched evidence"));
assert.ok(presentation.includes("Account agreements and document references not present in matched evidence"));
assert.ok(presentation.includes("Account access-role and administration records not present in matched evidence"));
assert.ok(presentation.includes("getPTLAccountEvidence(workspaceId, match.subject_id)"));
assert.ok(presentation.includes('label="Margin mode"'));
assert.ok(presentation.includes('label="Leverage"'));
assert.ok(presentation.includes('label="Limited-risk account"'));
assert.ok(presentation.includes('label="French-risk classification"'));
assert.ok(presentation.includes('label="Provider account access rights"'));
const accountAccessRightsField = presentation.slice(
  presentation.indexOf('label="Provider account access rights"'),
  presentation.indexOf('title="Formal mandate and permission declarations not present in matched evidence"'),
);
assert.ok(accountAccessRightsField.includes('.replaceAll("_", " ")'), "provider account access-rights values render spaces instead of underscores");
assert.ok(presentation.includes("It is not a TTL workspace role, authorized user or ownership declaration."));
assert.ok(!presentation.includes('<DataField label="Subject record version"'));

assert.ok(presentation.includes("not automatically a legal parent, subsidiary, ownership or control finding"));
assert.ok(presentation.includes("Independent verification not established"));
assert.ok(presentation.includes("A claim identity and navigation register only"));
assert.ok(presentation.includes("No assessment, CEI findings, evidence timeline or analytical output is copied here"));
assert.ok(presentation.includes("external_access_enabled === false"));
assert.ok(presentation.includes("External access: disabled"));

console.log("PTL institution/account profile section architecture regression: PASS (8 institution sections, 8 account sections, data ownership boundaries)");
