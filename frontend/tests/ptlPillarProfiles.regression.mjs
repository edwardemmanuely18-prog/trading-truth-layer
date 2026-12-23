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
check(workspace.includes('section.integration === "AVAILABLE"'), "profile shell distinguishes available canonical projections from pending integrations");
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


const apiRoot = resolve(process.cwd(), "src");
const apiSource = readFileSync(resolve(apiRoot, "lib/public-trust-layer-api.ts"), "utf8");
check(apiSource.includes("PTLInstitutionalClaimVersionTIAnalyticsProjection"), "P03 exposes a typed exact-version TI analytics projection");
check(apiSource.includes("PTLInstitutionalClaimVersionEventsTimeline"), "P03 exposes a typed exact-version Temporal Trust timeline");
check(apiSource.includes("getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics("), "P03 exposes the canonical TI analytics client");
check(apiSource.includes("getPTLInstitutionalClaimVersionEventsTimeline("), "P03 exposes the bounded Temporal Trust timeline client");
check(apiSource.includes("limit < 1 || limit > 100"), "timeline client enforces the 1–100 event limit");
check(apiSource.includes("Number.isSafeInteger(claimId)") && apiSource.includes("Number.isSafeInteger(versionNumber)"), "both exact-version clients reject invalid claim/version identity");

check(workspace.includes("PTLAnalyticsSection"), "P03 replaces the generic analytics placeholder with the analytics section");
check(workspace.includes("PTLEventsTimelineSection"), "P03 replaces the generic event timeline placeholder");
check(workspace.includes('pillarNumber !== 12'), "P01–P11 never substitute P12 Trust Intelligence for their own analytics authority");
check(workspace.includes("pillar.pillar_number === 12"), "P12 alone requests the canonical Trust Intelligence profile projection");
check(workspace.includes("getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics("), "P12 analytics request is exact claim-version scoped");
check(workspace.includes("getPTLInstitutionalClaimVersionEventsTimeline("), "event timeline request is exact claim-version scoped");
check(workspace.includes("selectedClaimVersionKey"), "profile lets reviewers select the exact canonical claim version");
check(workspace.includes("setSelectedClaimVersionKey"), "selected claim-version changes drive the timeline request");
check(workspace.includes("readState.key === selectedReadKey"), "profile suppresses stale reads when claim version selection changes");
check(workspace.includes("readState.timeline.may_be_truncated"), "timeline displays the canonical bounded-result warning");
check(workspace.includes("No Temporal Trust event records were returned"), "timeline shows an honest empty state rather than inferred events");
check(workspace.includes('section.id !== "overview" && section.id !== "claim-governance"') === false, "P03 section placeholders are not rendered over the integrated Analytics and Events Timeline");
check(workspace.includes('["overview", "analytics", "events-timeline", "claim-governance"].includes(section.id)'), "other pending P03 sections remain distinct placeholders");
check(workspace.includes("formatTimelineTimestamp"), "timeline timestamps are rendered defensively");

check(workspace.includes("function CEIClaimSummary("), "P03 renders a dedicated canonical CEI summary");
check(workspace.includes("function TVSClaimAvailability("), "P03 renders a dedicated canonical TVS availability summary");
check(workspace.includes("claim.claim_evidence_intelligence"), "Claim Governance uses the existing exact-version CEI summary");
check(workspace.includes("claim.tvs_verification"), "Claim Governance uses the existing exact-version TVS availability summary");
check(workspace.includes("CURRENT_HASH_MATCH"), "CEI is presented as current only when its source hash matches");
check(workspace.includes("UNSUPPORTED_CEI_SCHEMA"), "unsupported CEI schema states remain explicitly unavailable");
check(workspace.includes("NOT_IN_LOCKED_PUBLIC_SCOPE"), "non-LOCKED/PUBLIC claims are not described as negative TVS outcomes");
check(workspace.includes("CANONICAL_VERIFICATION_UNAVAILABLE"), "TVS unavailable states are not presented as failed verification");
check(workspace.includes("verification_path?.startsWith(\"/\")"), "TVS verification links must be local canonical paths");
check(workspace.includes("summary.snapshot?.provenance_status"), "TVS snapshot provenance is surfaced");
check(workspace.includes("summary.sections?.[key]"), "CEI section summary reads canonical section states");
check(workspace.includes("requirements_with_evidence_gaps"), "CEI governance summary displays evidence-gap counts");
check(workspace.includes("revalidation_required"), "CEI governance summary displays canonical revalidation state");
check(workspace.includes("Full CEI detail remains in Claim Operations"), "PTL leaves detailed CEI content in its canonical owner");
check(workspace.includes("Verification result, band and score remain in the canonical PTL-02 verification record"), "PTL does not duplicate TVS result/band/score fields");
check(apiSource.includes("PTLClaimCEISummary"), "frontend consumes the existing typed CEI summary contract");
check(apiSource.includes("PTLInstitutionalClaimTVSSummary"), "frontend consumes the existing typed TVS availability contract");


console.log(`PTL-P03 twelve-pillar profile regression: PASS (${assertions} assertions)`);
