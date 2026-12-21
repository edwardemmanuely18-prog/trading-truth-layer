import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(process.cwd(), "src");
const read = (relative) => readFileSync(resolve(root, relative), "utf8");
const catalog = read("lib/ptl-pillar-profiles.ts");
const directory = read("components/public-trust-layer/PTLPillarProfileDirectory.tsx");
const workspace = read("components/public-trust-layer/PTLPillarProfileWorkspace.tsx");
const access = read("components/public-trust-layer/InstitutionalProfileAccessWorkspace.tsx");
const presentation = read("components/public-trust-layer/InstitutionalProfilePresentation.tsx");
const api = read("lib/public-trust-layer-api.ts");
const directoryRoute = read("app/workspace/[workspaceId]/public-trust-layer/institutional-profile-access/[subjectId]/pillars/page.tsx");
const pillarRoute = read("app/workspace/[workspaceId]/public-trust-layer/institutional-profile-access/[subjectId]/pillars/[pillarSlug]/page.tsx");

let assertions = 0;
function check(condition, message) {
  assert.equal(Boolean(condition), true, message);
  assertions += 1;
}

// Canonical 12-pillar catalogue and layer mapping.
const canonical = [
  ["IDENTITY", "identity", "Identity", "LAYER_I_FOUNDATIONAL"],
  ["INFRASTRUCTURE", "infrastructure", "Infrastructure", "LAYER_I_FOUNDATIONAL"],
  ["FINANCIAL", "financial", "Financial", "LAYER_I_FOUNDATIONAL"],
  ["TRADING", "trading", "Trading", "LAYER_II_OPERATIONAL"],
  ["RISK", "risk", "Risk", "LAYER_II_OPERATIONAL"],
  ["GOVERNANCE", "governance", "Governance", "LAYER_II_OPERATIONAL"],
  ["DUE_DILIGENCE", "due-diligence", "Due Diligence", "LAYER_III_VERIFICATION"],
  ["TRANSPARENCY", "transparency", "Transparency", "LAYER_III_VERIFICATION"],
  ["INTEGRITY", "integrity", "Integrity", "LAYER_III_VERIFICATION"],
  ["COMPLIANCE", "compliance", "Compliance", "LAYER_IV_MARKET"],
  ["REPUTATION", "reputation", "Reputation", "LAYER_IV_MARKET"],
  ["TRUST_INTELLIGENCE", "trust-intelligence", "Trust Intelligence", "LAYER_IV_MARKET"],
];
check((catalog.match(/pillar_number: (?:1|2|3|4|5|6|7|8|9|10|11|12),/g) ?? []).length === 12, "catalog contains exactly twelve numbered pillars");
for (const [key, slug, title, layer] of canonical) {
  check(catalog.includes(`pillar_key: "${key}"`), `canonical pillar key present: ${key}`);
  check(catalog.includes(`slug: "${slug}"`), `canonical route slug present: ${slug}`);
  check(catalog.includes(`title: "${title}"`), `canonical title present: ${title}`);
  check(catalog.includes(`layer: "${layer}"`), `canonical layer preserved: ${key}`);
}
check(catalog.includes('role: "CROSS_PILLAR_SYNTHESIS"'), "P12 is explicitly a cross-pillar synthesis");
check(catalog.includes("synthesizes_pillars: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]"), "P12 synthesizes exactly P01 through P11");
check(catalog.includes("role: \"DOMAIN_PILLAR\""), "lower pillars remain domain pillars");

// Exactly six reusable sections are defined in the agreed order.
const sections = [
  ["overview", "Overview"],
  ["analytics", "Analytics"],
  ["events-timeline", "Events Timeline"],
  ["evidence-market-dependencies", "Evidence, Market & Dependencies"],
  ["investigations", "Investigations"],
  ["claim-governance", "Claim Governance"],
];
check((catalog.match(/id: "(?:overview|analytics|events-timeline|evidence-market-dependencies|investigations|claim-governance)",/g) ?? []).length === 6, "catalog exposes exactly six profile sections");
for (const [id, title] of sections) {
  check(catalog.includes(`id: "${id}"`) && catalog.includes(`title: "${title}"`), `shared section contract includes ${title}`);
}
for (const id of ["analytics", "events-timeline", "evidence-market-dependencies", "investigations"]) {
  check(catalog.includes(`id: "${id}",`) && catalog.includes('integration: "P03_INTEGRATION"'), `${id} is explicitly marked for P03 integration`);
}

// Directory is scoped to an existing ACTIVE PTL subject.
check(directory.includes("getPTLSubject(workspaceId, subjectId)"), "directory reads an existing PTL subject");
check(directory.includes('loadedSubject.subject_type === "ACCOUNT"'), "directory denies Account subjects from institutional pillar profiles");
check(directory.includes("loadedSubject.profile_status !== \"ACTIVE\""), "directory denies non-ACTIVE subjects");
check(directory.includes("loadedSubject.workspace_id !== workspaceId"), "directory verifies workspace identity");
check(directory.includes("loadedSubject.subject_id !== subjectId"), "directory verifies subject identity");
check(directory.includes("getPTLInstitutionalClaims(workspaceId, subjectId)"), "directory reads existing subject-scoped canonical claims");
check(directory.includes("PTL_PILLAR_PROFILES.map"), "directory renders the complete canonical pillar catalogue");
check(directory.includes("claimsUnavailable ? null : pillarClaimCount(claims,"), "directory shows claim coverage only when the canonical projection is available");
check(directory.includes("const pillarClaimCount =") || directory.includes("function pillarClaimCount("), "directory derives claim counts from the canonical projection");
check(directory.includes("claimsUnavailable"), "directory handles unavailable claim projection without fabricating values");

// Shared six-section profile shell and exact-version claim governance.
check(workspace.includes("getPTLSubject(workspaceId, subjectId)"), "profile shell reads canonical PTL subject");
check(workspace.includes("getPTLInstitutionalClaims(workspaceId, subjectId)"), "profile shell reads the exact-subject claims projection");
check(workspace.includes("selected.workspace_id !== workspaceId") && workspace.includes("selected.subject_id !== subjectId"), "profile shell rejects a cross-workspace or cross-subject projection");
check(workspace.includes('selected.subject_type === "ACCOUNT"'), "pillar workspace denies Account subjects from institutional pillar profiles");
check(workspace.includes("selected.profile_status !== \"ACTIVE\""), "profile shell requires ACTIVE subject");
check(workspace.includes("PTL_PILLAR_PROFILE_SECTIONS.map"), "profile shell renders shared section navigation");
check(workspace.includes("pillarClaims?.claims"), "Claim Governance uses canonical claims returned for the selected pillar");
check(workspace.includes("claim_scan.may_have_more"), "bounded canonical claim results disclose possible truncation");
check(workspace.includes("version_number") && workspace.includes("claim.claim_id"), "claim links preserve canonical claim and version identity");
check(workspace.includes("tvs_verification"), "Claim Governance displays the existing TVS availability projection");
check(workspace.includes("claim_evidence_intelligence"), "Claim Governance displays the existing exact-version CEI availability projection");
check(catalog.includes('integration: "P03_INTEGRATION"'), "canonical section contract marks P03-owned domains as pending integration");
check(workspace.includes('section.integration === "P03_INTEGRATION"'), "profile shell renders the P03 integration state from the canonical section contract");
check(workspace.includes("P03 domain integration"), "profile shell labels unavailable P03 domain projections explicitly");
check(workspace.includes("not create evidence, compute pillar analytics, issue verification"), "PTL profile shell is explicitly read-only");
check(!/\b(createPTLSubject|createPTLAccountSubject|activatePTLSubject|updatePTLSubject|createPTLRelationship|savePTLProfileConfiguration|createPTLPublicationDraft|savePTLOwnershipStructureDraft)\s*\(/.test(workspace), "pillar profile shell performs no PTL mutations");

// Route access and subject navigation remain behind current PTL page entitlement.
for (const [name, route] of [["directory", directoryRoute], ["pillar", pillarRoute]]) {
  check(route.includes("feature.public_trust.page.fund_institution_strategy_profile.access"), `${name} route uses existing PTL profile entitlement`);
  check(route.includes("<Navbar workspaceId={workspaceId} />"), `${name} route preserves workspace navigation`);
  check(route.includes("Number.isSafeInteger(workspaceId)"), `${name} route validates workspace ID`);
  check(route.includes("<EntitlementPageGate"), `${name} route is gated by page entitlement`);
}
check(directoryRoute.includes("subjectId"), "directory route requires a subject ID");
check(pillarRoute.includes("pillarSlug"), "pillar route requires a canonical pillar slug");
check(access.includes("/pillars") && access.includes("Twelve pillar profiles"), "Institutional Profile Access links into pillar directory");
check(presentation.includes("pillarProfilesHref") && presentation.includes("Twelve pillar profiles"), "institutional presentation links into pillar directory");
check(presentation.includes('if (subject.subject_type === "ACCOUNT")'), "Account subjects retain their dedicated profile early-return");
check(
  presentation.indexOf('if (subject.subject_type === "ACCOUNT")') < presentation.indexOf("Twelve pillar profiles"),
  "The twelve-pillar CTA is reached only after Account subjects have returned to their dedicated profile",
);
check(api.includes("getPTLInstitutionalClaims(") && api.includes("institutionalIntelligencePath(workspaceId, subjectId, \"claims\")"), "P02 reuses exact subject-scoped Claim Operations API");

console.log(`PTL-P02 twelve-pillar profile regression: PASS (${assertions} assertions)`);
