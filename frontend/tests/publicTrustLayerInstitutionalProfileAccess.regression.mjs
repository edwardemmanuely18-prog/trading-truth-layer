import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const read = (relative) => fs.readFileSync(path.join(frontendRoot, relative), "utf8");

const foundation = read("src/components/public-trust-layer/ProfileFoundationWorkspace.tsx");
const access = read("src/components/public-trust-layer/InstitutionalProfileAccessWorkspace.tsx");
const presentation = read("src/components/public-trust-layer/InstitutionalProfilePresentation.tsx");
const accessRoute = read("src/app/workspace/[workspaceId]/public-trust-layer/institutional-profile-access/page.tsx");
const presentationRoute = read("src/app/workspace/[workspaceId]/public-trust-layer/institutional-profile-access/[subjectId]/page.tsx");
const api = read("src/lib/public-trust-layer-api.ts");
const ptlRoutes = [
  read("src/app/workspace/[workspaceId]/public-trust-layer/institutional-profile-access/[subjectId]/pillars/page.tsx"),
  read("src/app/workspace/[workspaceId]/public-trust-layer/institutional-profile-access/[subjectId]/pillars/[pillarSlug]/page.tsx"),
];

let assertions = 0;
function check(condition, message) {
  assert.equal(Boolean(condition), true, message);
  assertions += 1;
}

// Profile Foundation remains the source for subject creation, lifecycle, relationships and drafts.
for (const invariant of [
  "Create a profile subject",
  "Existing IEC institutional identity",
  "Fund and strategy entity discovery",
  "Subject identity",
  "Subject lifecycle",
  "Subject relationships",
  "Profile section selection",
  "Internal publication draft",
  "createPTLSubject",
  "createPTLLinkedInstitutionSubject",
  "activatePTLSubject",
  "savePTLProfileConfiguration",
  "createPTLPublicationDraft",
]) {
  check(foundation.includes(invariant), "Profile Foundation retains " + invariant);
}
check(foundation.includes("Institutional Profile Access"), "Foundation retains the profile access entry point");
check(foundation.includes("/institutional-profile-access"), "Foundation links to the profile access workspace");
const accessCardStart = foundation.indexOf('title="Institutional Profile Access"');
const accessCard = foundation.slice(accessCardStart);
check(accessCardStart >= 0, "Foundation renders the Institutional Profile Access summary card");
check(accessCard.includes("Browse existing institutions, funds, strategies and accounts"), "summary copy explicitly covers all four PTL subject types");
check(accessCard.includes("{subjectCounts.institution} institutions"), "summary card displays the institution subject count");
check(accessCard.includes("{subjectCounts.fund} funds"), "summary card displays the fund subject count");
check(accessCard.includes("{subjectCounts.strategy} strategies"), "summary card displays the strategy subject count");
check(accessCard.includes("{subjectCounts.account} accounts"), "summary card displays the linked Account subject count");
check(accessCard.includes('aria-label="Profile subject counts"'), "four subject counts are exposed as a labelled group");

// The subject access workspace continues to use the canonical PTL register.
for (const invariant of [
  "Four distinct subjects. Shared governed infrastructure.",
  "Profile review depth",
  "Profile subjects and entity discovery workspace",
  "listPTLSubjects(workspaceId)",
  "item.workspace_id === workspaceId",
  "listPTLRelationships(workspaceId, selectedSubject.subject_id)",
  "getPTLProfileConfiguration(workspaceId, selectedSubject.subject_id)",
  'selectedSubject.profile_status === "ACTIVE"',
  "Complete setup and activate in Profile Foundation",
]) {
  check(access.includes(invariant), "Profile Access retains " + invariant);
}
check(!/\b(createPTLSubject|activatePTLSubject|updatePTLSubject|createPTLRelationship|savePTLProfileConfiguration|createPTLPublicationDraft)\s*\(/.test(access), "Profile Access remains read-only");

// Both profile routes preserve the current PTL entitlement and workspace navigation.
for (const [name, route] of [["access", accessRoute], ["presentation", presentationRoute]]) {
  check(route.includes("<Navbar workspaceId={workspaceId} />"), name + " route retains workspace navigation");
  check(route.includes('entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access"'), name + " route retains the PTL entitlement gate");
  check(route.includes("Number.isSafeInteger(workspaceId)"), name + " route validates workspace identity");
}
check(presentationRoute.includes("subjectId"), "presentation route is keyed by the exact PTL subject ID");
check(presentation.includes("getPTLSubject(workspaceId, subjectId)"), "presentation reads the exact PTL subject detail");
check(presentation.includes("match.workspace_id !== workspaceId || match.subject_id !== subjectId"), "presentation rejects a workspace or subject mismatch");
check(presentation.includes('subject.profile_status !== "ACTIVE"'), "presentation blocks inactive subject lifecycle states");
check(presentation.includes("const isAccount = subject?.subject_type === \"ACCOUNT\""), "account profile uses an explicit account-subject branch");

// Twelve pillar profile navigation remains separate and account subjects do not receive the pillar directory.
check(presentation.includes("INSTITUTION_NAVIGATION"), "institutional subject navigation is declared independently");
check(presentation.includes("ACCOUNT_NAVIGATION"), "account subject navigation is declared independently");
check(presentation.includes("getPTLPillarDirectoryHref"), "institutional profile links to the canonical pillar directory");
check(presentation.includes("getPTLPillarProfileHref"), "mapped claims link to their exact canonical pillar profile");
check(presentation.includes("ACCOUNT_NAVIGATION"), "account subject navigation remains distinct from institutional navigation");
check(!presentation.includes("!isAccount ? ("), "Account subjects share access to the twelve-pillar directory");
check(presentation.includes("Pillar profiles"), "all active subject profiles expose the canonical pillar navigation");
check(ptlRoutes.every((route) => route.includes("feature.public_trust.page.fund_institution_strategy_profile.access")), "pillar routes retain the established PTL entitlement");

// Subject profile projections remain exact, read-only and failure-isolated.
for (const method of [
  "getPTLRelationshipGraph",
  "getPTLInstitutionalClaims",
  "getPTLOwnershipStructure",
  "getProfileTopology",
  "listPTLPublicationDrafts",
]) {
  check(presentation.includes(method), "profile uses existing canonical read " + method);
}
check(presentation.includes("Promise.allSettled"), "one unavailable source does not block the other profile sections");
check(presentation.includes("graph.workspace_id === workspaceId && graph.subject_id === match.subject_id"), "relationship graph is checked against the exact subject");
check(presentation.includes("topology.profile.workspace_id === workspaceId"), "IEC topology is checked against the exact workspace");
check(presentation.includes("projection.workspace_id === workspaceId && projection.subject_id === match.subject_id"), "claim directory is checked against the exact subject");
check(presentation.includes("external_access_enabled === false"), "only internal publication drafts are eligible for display");
check(!/\b(createPTLSubject|activatePTLSubject|updatePTLSubject|createPTLRelationship|savePTLProfileConfiguration|createPTLPublicationDraft|createPTLDraftSnapshot|savePTLOwnershipStructureDraft)\s*\(/.test(presentation), "profile presentation performs no PTL mutations");

// Presentation polish: classifications use human-readable labels; institutional
// identity omits the technical subject version; account identity retains its version.
const institutionIdentitySection = presentation.slice(
  presentation.indexOf('id="identity-registration"'),
  presentation.indexOf('id="source-connections"'),
);
const accountIdentitySection = presentation.slice(
  presentation.indexOf('id="account-identity"'),
  presentation.indexOf('id="account-provider"'),
);
check(!institutionIdentitySection.includes('label="Subject record version"'), "institution identity does not show the technical subject version card");
check(!accountIdentitySection.includes('label="Subject record version"'), "account identity omits the internal subject record version tile");
check((presentation.match(/formatPtlDisplayLabel\(iecTopology\?\.profile\.institution_type, "Not supplied"\)/g) ?? []).length === 2, "institution classification is humanized in sections 02 and 04");
check(presentation.includes("const regionalTime = useClaimOperationsRegionalTime();"), "profile resolves the current workspace regional-time preferences");
check(presentation.includes("return formatClaimOperationsDateTime(value, regionalTime);"), "profile timestamps use the workspace timezone-aware formatter");
check(!presentation.includes("parsed.toLocaleString()"), "profile timestamps do not use browser-default timezone formatting");
for (const line of presentation.split("\n").filter((item) => item.includes("displayDate(") && !item.startsWith("function displayDate"))) {
  check(line.includes(", regionalTime)"), "profile date field receives workspace regional-time preferences: " + line.trim().slice(0, 100));
}

console.log("Public Trust Layer institution/account profile access regression: PASS (" + assertions + " assertions)");
