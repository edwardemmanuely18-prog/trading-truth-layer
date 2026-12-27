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
check(presentation.includes("ACCOUNT_NAVIGATION") && presentation.includes("!isAccount"), "account presentation does not offer institutional pillar navigation");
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

console.log("Public Trust Layer institution/account profile access regression: PASS (" + assertions + " assertions)");
