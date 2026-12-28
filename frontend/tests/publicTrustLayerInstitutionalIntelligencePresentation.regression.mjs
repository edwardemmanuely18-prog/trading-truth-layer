import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const read = (relative) => fs.readFileSync(path.join(frontendRoot, relative), "utf8");

const presentation = read("src/components/public-trust-layer/InstitutionalProfilePresentation.tsx");
const pillarDirectory = read("src/components/public-trust-layer/PTLPillarProfileDirectory.tsx");
const pillarWorkspace = read("src/components/public-trust-layer/PTLPillarProfileWorkspace.tsx");
const ptlApi = read("src/lib/public-trust-layer-api.ts");
const generalApi = read("src/lib/api.ts");

let assertions = 0;
function check(condition, message) {
  assert.equal(Boolean(condition), true, message);
  assertions += 1;
}

// Permanent institutional navigation: identity and entity management only.
const institutionalSections = [
  ["identity-registration", "Entity Identity & Registration"],
  ["source-connections", "Identity & Source Connections"],
  ["entity-relationships", "Corporate Structure & Entity Relationships"],
  ["business-mandate", "Business Activities & Mandate"],
  ["institutional-documents", "Institutional Documents & Declarations"],
  ["profile-governance", "Access, Administration & Profile Governance"],
  ["mapped-claims", "Mapped Claims & Pillar Directory"],
  ["publication-disclosure", "Publication, Sharing & Disclosure"],
];
for (const [id, label] of institutionalSections) {
  check(presentation.includes('id: "' + id + '"'), "institutional section id is present: " + id);
  check(presentation.includes('label: "' + label + '"'), "institutional section label is present: " + label);
}
check(institutionalSections.every(([id]) => presentation.includes('id: "' + id + '"')), "institutional navigation declares all eight fixed sections");

// Account navigation is a separate subject-specific configuration.
const accountSections = [
  ["account-identity", "Account Identity & Classification"],
  ["account-provider", "Provider, Custodian & Issuer"],
  ["account-association", "Account Holder & Associated Institution"],
  ["account-ownership", "Account Ownership & Authorised Parties"],
  ["account-mandate", "Account Configuration & Mandate"],
  ["account-connections", "Linked Systems & Source Connections"],
  ["account-documents", "Account Agreements & Documentation"],
  ["account-access-disclosure", "Access, Administration & Disclosure"],
];
for (const [id, label] of accountSections) {
  check(presentation.includes('id: "' + id + '"'), "account section id is present: " + id);
  check(presentation.includes('label: "' + label + '"'), "account section label is present: " + label);
}
check(presentation.includes("const navigation = isAccount ? ACCOUNT_NAVIGATION : INSTITUTION_NAVIGATION"), "navigation selects the correct subject-specific structure");

// Institutional profile reads only identity, relationship, IEC, document-status and disclosure metadata.
for (const method of [
  "getPTLSubject",
  "getPTLRelationshipGraph",
  "getPTLOwnershipStructure",
  "getProfileTopology",
  "getPTLInstitutionalClaims",
  "listPTLPublicationDrafts",
]) {
  check(presentation.includes(method), "identity profile uses an existing canonical read: " + method);
}
for (const forbidden of [
  "getPTLInstitutionalEvidence",
  "getPTLInstitutionalInvestigations",
  "getTrustIntelligence",
  "marketEnvironmentApi",
  "getPTLInstitutionalClaimVersionAnalytics",
  "getPTLInstitutionalClaimEvidenceAssuranceDetail",
  "getPTLInstitutionalClaimVersionEventsTimeline",
  "getPTLInstitutionalClaimVersionInvestigations",
]) {
  check(!presentation.includes(forbidden), "institutional profile does not call analytical domain read " + forbidden);
}
check(!presentation.includes("institutionalEvidence.evidence_count"), "institutional profile does not repeat Evidence Registry totals");
check(!presentation.includes("trustIntelligence"), "institutional profile does not embed Trust Intelligence assessment details");
check(!presentation.includes("MarketContextSummary"), "institutional profile does not embed Market Environment analytics");
check(!presentation.includes("institutionalInvestigations"), "institutional profile does not duplicate IIS case intelligence");
check(!presentation.includes("claim_evidence_intelligence"), "mapped claim directory does not duplicate CEI assessment content");
check(!presentation.includes("tvs_verification"), "mapped claim directory does not duplicate TVS assessment content");

// Mapped claims are directory metadata only and preserve exact destination identity.
for (const field of ["claim.name", "claim.claim_id", "claim.version_number", "claim.lifecycle", "claim.visibility"]) {
  check(presentation.includes(field), "mapped claims show directory field " + field);
}
check(presentation.includes("getPTLPillarProfileHref"), "each mapped claim can navigate to its owning pillar");
check(presentation.includes('"/workspace/" + workspaceId + "/ucs/" + claim.claim_id + "?version_number=" + claim.version_number'), "claim link preserves exact claim and version identity");
check(presentation.includes("claim_scan.may_have_more"), "bounded mapped-claim projections expose truncation");

// Account overview remains an identity-and-evidence page, not a second
// intelligence dashboard. The redundant subject version tile is removed.
check(!presentation.includes('<DataField label="Subject record version"'), "Account identity section does not display the internal subject record version");
check(presentation.includes("getPTLAccountEvidence(workspaceId, match.subject_id)"), "Account overview reads the exact Account Evidence Registry projection");
check(presentation.includes("projection.workspace_account_id === match.workspace_account_id"), "evidence is accepted only for the canonical workspace Account identity");
check(presentation.includes("accountEvidence?.account_type.availability"), "account type is mapped from consistent Account evidence with conflict handling");
check(presentation.includes("accountEvidence?.broker_server.availability"), "broker server is mapped from consistent Account evidence with conflict handling");
check(!presentation.includes("accountEvidence.account_type") || presentation.includes("Section 01"), "Account evidence mapping remains on the overview page");

for (const invariant of [
  "provider_account_id_masked",
  "broker_account_reconciliation.notice",
  "Account-holder relationship not present in matched evidence",
  "Ownership and authorised-party declarations not present in matched evidence",
  "Formal mandate and permission declarations not present in matched evidence",
  "Account agreements and document references not present in matched evidence",
  "Account access-role and administration records not present in matched evidence",
]) {
  check(presentation.includes(invariant), "account evidence boundary is explicit: " + invariant);
}
check(!presentation.includes("provider_account_id}"), "raw provider account identifier is never rendered");

// The pillar workspace is the analytical destination, not the institution page.
check(pillarDirectory.includes('getPTLPillarProfilesForSubject(subject?.subject_type ?? "INSTITUTION")'), "pillar directory selects the canonical subject-specific twelve-pillar catalogue");
check(pillarWorkspace.includes("function PTLAnalyticsSection"), "pillar profiles retain canonical analytics");
check(pillarWorkspace.includes("function PTLEventsTimelineSection"), "pillar profiles retain their canonical event timeline");
check(pillarWorkspace.includes("function PTLEvidenceMarketDependenciesSection"), "pillar profiles retain evidence/market/dependency intelligence");
check(pillarWorkspace.includes("function PTLInvestigationsSection"), "pillar profiles retain investigation intelligence");
check(pillarWorkspace.includes("function PTLClaimGovernanceSection") || pillarWorkspace.includes("Claim Governance"), "pillar profiles retain claim governance");

check(ptlApi.includes("getPTLAccountEvidence"), "Account page uses the typed Account Evidence Registry API");
check(ptlApi.includes("PTLAccountEvidenceValue"), "Account evidence value contract distinguishes available, conflicting and missing values");
check(ptlApi.includes("getPTLInstitutionalClaims"), "claim identity directory uses the existing PTL claims projection");
check(generalApi.includes("getTrustIntelligence: async ("), "Trust Intelligence remains owned by its domain API");

console.log("PTL identity/intelligence ownership boundary regression: PASS (" + assertions + " assertions)");
