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
const presentationRouteLoading = read("src/app/workspace/[workspaceId]/public-trust-layer/institutional-profile-access/[subjectId]/loading.tsx");
const presentationRouteError = read("src/app/workspace/[workspaceId]/public-trust-layer/institutional-profile-access/[subjectId]/error.tsx");

let assertions = 0;
function check(condition, message) {
  assert.equal(Boolean(condition), true, message);
  assertions += 1;
}

// Existing Profile Foundation workflows remain the source of truth.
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
  check(foundation.includes(invariant), `Existing Profile Foundation invariant retained: ${invariant}`);
}
check(foundation.includes("Institutional Profile Access"), "Profile Foundation adds the Institutional Profile Access entry section");
check(foundation.includes("/institutional-profile-access"), "Profile Foundation entry opens the new access workspace");
check(foundation.includes("same workspace PTL subject register"), "Access reuses the canonical PTL subject register");

// The access workspace contains the three agreed sections.
for (const section of [
  "Three distinct subjects. Shared governed infrastructure.",
  "Profile review depth",
  "Profile subjects and entity discovery workspace",
]) {
  check(access.includes(section), `Institutional Profile Access includes agreed section: ${section}`);
}
check(access.includes("listPTLSubjects(workspaceId)"), "Access subjects are loaded from the canonical workspace PTL subject API");
check(access.includes("item.workspace_id === workspaceId"), "Access list rejects subject records from another workspace");
check(access.includes("listPTLRelationships(workspaceId, selectedSubject.subject_id)"), "Selected subject relationships use the existing PTL API");
check(access.includes("getPTLProfileConfiguration(workspaceId, selectedSubject.subject_id)"), "Selected profile configuration uses the existing PTL API");
check(access.includes("listPTLEntityDiscoveryRuns(workspaceId, selectedSubject.subject_id"), "Institution entity-discovery runs use the existing read API");
check(access.includes("listPTLEntityDiscoveryCandidates(workspaceId, selectedSubject.subject_id"), "Institution entity-discovery candidates use the existing read API");
check(access.includes('selectedSubject.profile_status === "ACTIVE"'), "Only ACTIVE subjects receive the presentation action");
check(access.includes("Complete setup and activate in Profile Foundation"), "Draft and archived subjects receive a clear lifecycle gate");
check(!/\b(createPTLSubject|activatePTLSubject|updatePTLSubject|createPTLRelationship|savePTLProfileConfiguration|createPTLPublicationDraft)\s*\(/.test(access), "Access workspace performs no PTL mutations");
check(access.includes("not completion states, scores, verification outcomes"), "Review depth cannot be mistaken for verified assessment");

// Both new routes preserve workspace navigation and the current PTL entitlement.
for (const [name, route] of [["access", accessRoute], ["presentation", presentationRoute]]) {
  check(route.includes("<Navbar workspaceId={workspaceId} />"), `${name} route retains workspace navigation`);
  check(route.includes('entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access"'), `${name} route retains the established PTL entitlement gate`);
  check(route.includes("Number.isSafeInteger(workspaceId)"), `${name} route validates workspace identity`);
}
check(presentationRoute.includes("subjectId"), "Presentation route uses the selected PTL subject identifier");

// Presentation is a workspace-scoped, read-only projection of existing PTL records.
check(presentation.includes("listPTLSubjects(workspaceId)"), "Presentation retrieves the current subject from the canonical PTL list");
check(presentation.includes("item.workspace_id === workspaceId") && presentation.includes("item.subject_id === subjectId"), "Presentation binds subject identity to the current workspace");
check(presentation.includes('match.profile_status !== "ACTIVE"'), "Direct route access is blocked for non-active subjects");
check(presentation.includes("listPTLRelationships(workspaceId, match.subject_id)"), "Presentation loads current subject relationships");
check(presentation.includes("getPTLProfileConfiguration(workspaceId, match.subject_id)"), "Presentation loads current saved profile configuration");
check(presentation.includes("configuration.section_order"), "Presentation respects configured profile section order");
check(presentation.includes("Financial & Trading"), "Presentation explicitly identifies financial and trading integration as deferred pending subject-scoped projection");
check(presentation.includes("Risk & Market"), "Presentation explicitly identifies risk and market integration as deferred pending subject-scoped projection");
check(presentation.includes("Trust Intelligence"), "Presentation includes a canonical Trust Intelligence data-availability state");
check(presentation.includes("Workspace-wide metrics are not substituted here"), "Presentation does not substitute workspace-wide metrics for institution-specific metrics");
check(presentation.includes("not, by itself, evidence verification"), "IEC identity association is not represented as verification");
check(presentation.includes("No recipient grants or external access are created"), "Opening presentation cannot be confused with publication or access granting");
check(!/\b(createPTLSubject|activatePTLSubject|updatePTLSubject|createPTLRelationship|savePTLProfileConfiguration|createPTLPublicationDraft|createPTLDraftSnapshot)\s*\(/.test(presentation), "Presentation performs no PTL mutations");
check(api.includes("export function listPTLSubjects"), "Implementation reuses the existing PTL subject API");
check(api.includes("export function listPTLRelationships"), "Implementation reuses the existing PTL relationship API");
check(api.includes("export function getPTLProfileConfiguration"), "Implementation reuses the existing profile configuration API");


// Cross-domain institutional projection and authorization boundaries.
for (const endpoint of [
  "getPTLInstitutionalEvidence",
  "getPTLInstitutionalClaims",
  "getPTLInstitutionalInvestigations",
]) {
  check(api.includes(`export function ${endpoint}`), `Frontend API exposes the institutional projection: ${endpoint}`);
}
check(api.includes("institutional-intelligence/${section}"), "Domain projections use the exact PTL subject-scoped institutional-intelligence route");
check(api.includes("accessPurpose: string"), "IIS case projection requires an explicit caller-supplied access purpose");
check(api.includes('"X-IIS-Access-Purpose": normalizedPurpose'), "IIS request sends the applied purpose header without a hard-coded fallback");
check(!api.includes("Internal institutional profile review"), "Frontend does not invent a generic IIS access purpose");
check(presentation.includes("useAuth"), "Institutional profile resolves the authenticated user for IIS purpose scoping");
check(presentation.includes("buildIISAccessPurposeStorageKey"), "Institutional profile reuses the existing IIS workspace-scoped purpose key");
check(presentation.includes("readIISAccessPurposeRecord"), "Institutional profile reads only a validated applied IIS purpose record");
check(presentation.includes("IIS_ACCESS_PURPOSE_REQUIRED"), "IIS summary read is withheld until a valid purpose exists");
check(presentation.includes("Apply an access purpose in IIS"), "Profile directs the user to apply an auditable purpose in the IIS workspace");
check(presentation.includes("Pillar 12 — Trust Intelligence"), "Presentation explicitly describes pillar 12 as cross-pillar synthesis");
check(presentation.includes("institutionalClaims.pillars.map"), "Presentation renders the full canonical pillar catalogue returned by Claims & TVS");
check(presentation.includes("institutionalClaims.claim_scan.may_have_more") && presentation.includes("candidate_limit"), "Presentation identifies bounded institution-scoped claim results when the candidate limit is reached");
check(presentation.includes("getPTLInstitutionalEvidence") && presentation.includes("getPTLInstitutionalClaims") && presentation.includes("getPTLInstitutionalInvestigations"), "Presentation reads each domain projection independently");
check(presentation.includes("Promise.allSettled"), "An unavailable domain does not block other institutional domain panels");
check(presentation.includes("candidate_limit"), "Evidence candidate truncation is displayed explicitly");
check(api.includes("NO_AUTHORIZED_MATCHING_CASES"), "IIS no-authorized-match state is distinct from domain failure");
check(access.includes("Opening ") && access.includes("Profile..."), "Open Profile exposes a visible pending state");
check(access.includes("startNavigation") && access.includes("router.push"), "Open Profile uses explicit Next.js client navigation feedback");
check(presentationRouteLoading.includes("Opening institutional profile"), "Presentation route has a visible loading boundary");
check(presentationRouteError.includes("Institutional profile could not be opened"), "Presentation route has a visible error boundary");
check(presentationRouteError.includes("Retry profile"), "Presentation route error boundary offers retry");

console.log(`Public Trust Layer PTL-01 Institutional Profile Access regression: PASS (${assertions} assertions)`);

