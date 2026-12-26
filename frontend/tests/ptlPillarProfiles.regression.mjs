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
  check(catalog.includes(`id: "${id}",`) && catalog.includes('integration: "AVAILABLE"'), `${id} is backed by an implemented canonical profile integration`);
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
check((catalog.match(/integration: "AVAILABLE",/g) ?? []).length === 6, "all six canonical profile sections are marked integrated");
check(workspace.includes("<PTLAnalyticsSection"), "profile renders the native analytics section");
check(workspace.includes("<PTLEventsTimelineSection"), "profile renders the Temporal Trust timeline section");
check(workspace.includes("<PTLEvidenceMarketDependenciesSection"), "profile renders the Registry and Market Environment section");
check(workspace.includes("<PTLInvestigationsSection"), "profile renders the purpose-authorized IIS section");
check(!workspace.includes("function IntegrationSection("), "obsolete generic integration placeholder is removed");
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
check(apiSource.includes("PTLInstitutionalClaimVersionAnalyticsProjection"), "P03 exposes native exact-version DAS/TPS analytics");
check(apiSource.includes("PTLInstitutionalClaimVersionEvidenceMarketDependencies"), "P03 exposes exact-version Registry and dependency data");
check(apiSource.includes("PTLInstitutionalClaimVersionMarketContext"), "P03 exposes the independent Market Environment response");
check(apiSource.includes("PTLInstitutionalClaimVersionInvestigations"), "P03 exposes exact-version IIS case details");
check(apiSource.includes("getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics("), "P03 exposes the canonical TI analytics client");
check(apiSource.includes("getPTLInstitutionalClaimVersionEventsTimeline("), "P03 exposes the bounded Temporal Trust timeline client");
check(apiSource.includes("limit < 1 || limit > 100"), "timeline client enforces the 1–100 event limit");
check(apiSource.includes("Number.isSafeInteger(claimId)") && apiSource.includes("Number.isSafeInteger(versionNumber)"), "both exact-version clients reject invalid claim/version identity");

check(workspace.includes("PTLAnalyticsSection"), "P03 replaces the generic analytics placeholder with the analytics section");
check(workspace.includes("PTLEventsTimelineSection"), "P03 replaces the generic event timeline placeholder");
check(workspace.includes("if (pillarNumber === 12)"), "P12 uses the canonical Trust Intelligence analytics presentation");
check(workspace.includes("pillar?.pillar_number === 12"), "only selected P12 claim versions request Trust Intelligence analytics");
check(workspace.includes("getPTLInstitutionalClaimVersionAnalytics("), "P01–P11 request native exact-version DAS/TPS analytics");
check(workspace.includes("getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics("), "P12 analytics request is exact claim-version scoped");
check(workspace.includes("getPTLInstitutionalClaimVersionEventsTimeline("), "event timeline request is exact claim-version scoped");
check(workspace.includes("selectedClaimVersionKey"), "profile lets reviewers select the exact canonical claim version");
check(workspace.includes("setSelectedClaimVersionKey"), "selected claim-version changes drive the timeline request");
check(workspace.includes("readState.key === selectedReadKey"), "profile suppresses stale reads when claim version selection changes");
check(workspace.includes("readState.timeline.may_be_truncated"), "timeline displays the canonical bounded-result warning");
check(workspace.includes("No Temporal Trust event records were returned"), "timeline shows an honest empty state rather than inferred events");
check(workspace.includes("<PTLEvidenceMarketDependenciesSection"), "evidence, market and dependency content is fully wired");
check(workspace.includes("<PTLInvestigationsSection"), "IIS investigations are wired into the shared profile");
check(workspace.includes("getPTLInstitutionalClaimVersionMarketContext("), "Market Environment is read through its own endpoint and guard");
check(workspace.includes("getPTLInstitutionalClaimVersionInvestigations("), "claim-specific IIS investigations are read on demand");
check(workspace.includes("formatTimelineTimestamp"), "timeline timestamps are rendered defensively");


check(apiSource.includes("PTLInstitutionalClaimEvidenceAssuranceDetail"), "P03 exposes typed exact-subject CEI/TVS/assurance detail");
check(apiSource.includes("getPTLInstitutionalClaimEvidenceAssuranceDetail("), "P03 exposes exact-subject evidence-assurance read client");
check(apiSource.includes("evidence-assurance-detail"), "evidence-assurance client uses the dedicated subject-scoped route");
check(workspace.includes("View CEI, TVS & assurance"), "Claim Governance exposes on-demand evidence and assurance detail");
check(workspace.includes("Claim Evidence Intelligence"), "claim detail UI presents canonical CEI");
check(workspace.includes("TVS Verification"), "claim detail UI presents canonical TVS verification");
check(workspace.includes("Continuous Assurance"), "claim detail UI presents continuous assurance");
check(workspace.includes("Canonical question"), "CEI detail shows the canonical decision question");
check(workspace.includes("Effective decision question"), "CEI detail shows the effective decision question");
check(workspace.includes("requirementAssessments.map"), "CEI detail shows requirement-level assessments");
check(workspace.includes("Registry quality / freshness"), "Registry panel shows evidence quality and freshness");
check(workspace.includes("Requirement mapping"), "Registry panel shows canonical requirement mapping coverage");
check(workspace.includes("Authorized case events"), "IIS panel shows bounded, authorized case events");
check(workspace.includes("subject_linkage.validated"), "frontend verifies exact subject linkage");
check(workspace.includes("detail.tvs_verification.verification_path"), "frontend links to canonical verification when available");


// Corrective one-batch historical, temporal and structured-data acceptance.
check(apiSource.includes("PTLHistoricalProfileIntelligence"), "Pillar profiles consume the canonical PTL-05 historical projection");
check(apiSource.includes("getPTLClaimHistoricalProfileIntelligence("), "Historical Profile Intelligence reuses the existing canonical read service");
check(apiSource.includes("getPTLInstitutionalClaimVersionInvestigationTimeline("), "Pillar profile exposes the dedicated IIS temporal read client");
check(apiSource.includes("PTLInstitutionalTemporalEpisodeWindow"), "Pre/during/post windows have an explicit typed contract");
check(apiSource.includes("X-IIS-Access-Purpose"), "Temporal profile requests preserve the IIS access-purpose header");
check(workspace.includes("function PTLHistoricalIntelligenceSection"), "Historical Profile renders a dedicated five-track view");
for (const track of ["Market-state history", "Strategy performance", "Drawdown and recovery", "Material events", "Evidence coverage"]) {
  check(workspace.includes(track), `Historical Profile renders the ${track} track`);
}
check(workspace.includes("Historical Findings & Activity Register"), "Historical Profile renders the bounded source-typed activity register");
check(workspace.includes("PRE_EVENT") && workspace.includes("DURING_EVENT") && workspace.includes("POST_EVENT"), "IIS episode windows distinguish pre-event, during-event and post-event phases");
check(workspace.includes("getPTLInstitutionalClaimVersionInvestigationTimeline("), "IIS episode windows are loaded on demand through the dedicated temporal read");
check(workspace.includes("READ_TEMPORAL"), "The user-facing investigation view distinguishes strict temporal authorization");
check(workspace.includes("Not established in the authorized IIS episode record"), "Missing event windows are not inferred");
check(!workspace.includes('return "Structured detail available"'), "Nested domain data is no longer discarded behind the generic structured-detail placeholder");
check(workspace.includes("serialized.slice(0, 480)"), "Deep nested objects are rendered through a bounded canonical-field serializer");

check(workspace.includes("function PTLPillarMappedClaimIntelligenceSection"), "The profile supports a pillar-wide mapped-claim source roll-up");
check(workspace.includes("Load all mapped claim versions"), "The mapped-claim source roll-up is explicitly user-triggered");
check(workspace.includes("boundedClaims = validClaims.slice(0, batchLimit)"), "The mapped source read uses an explicit bounded candidate set");
check(workspace.includes("(analyticsResult.value as PTLInstitutionalClaimVersionAnalyticsProjection).claim.claim_id === claimId"), "DAS/TPS data is checked against the exact nested claim identity");
check(workspace.includes("(analyticsResult.value as PTLInstitutionalClaimVersionTIAnalyticsProjection).claim_id === claimId"), "P12 TI data is checked against its exact synthesis claim identity");
check(workspace.includes("Market Environment") && workspace.includes("Evidence Registry") && workspace.includes("Temporal Trust"), "Mapped source roll-up displays canonical analytics, evidence, market and event sources");
check(workspace.includes("type PTLPillarIISClaimRead"), "IIS mapped-claim reads are grouped per exact claim version");
check(workspace.includes("claims={availableClaimsForPillar}"), "IIS investigation and event-phase reader receives all mapped claim versions");
check(workspace.includes("Load authorized investigations and event windows"), "One applied access purpose gates the mapped IIS temporal request set");
check(workspace.includes("PTLPillarSourcePeriodExplorer"), "Pillar profile combines Temporal Trust and Market Environment in a shared period explorer");
check(workspace.includes("ptl-pillar-source-period-explorer"), "The source-period explorer is exposed as a testable profile section");
check(workspace.includes("Source date/time from") && workspace.includes("Source date/time to"), "Pillar source period controls support a user-selected inclusive range");
check(workspace.includes("countTimelinePeriodRelations") && workspace.includes("classifyTimelineItem"), "Pillar period classifications reuse canonical Claim Internal View temporal semantics");
check(workspace.includes("Temporal Trust events") && workspace.includes("Market Environment observations"), "The event explorer keeps event and market period counts separate");
check(workspace.includes("observation_references") && workspace.includes("environment_state_references"), "Pillar market explorer consumes source observation and exact state references");
check(workspace.includes("release_published_at") && workspace.includes("release_vintage_date"), "Market observations retain release and vintage provenance separately");
check(workspace.includes("claimEvidenceIntelligence"), "The selected exact claim version loads its canonical CEI projection");
check(workspace.includes("ClaimEvidenceIntelligencePanel"), "The pillar profile reuses the full Claim Internal View CEI evidence and lineage component");
check(workspace.includes("claimEvidenceResult.value.definition.identity.version_number === selectedClaimVersion"), "CEI detail is withheld unless its exact canonical claim version matches");
check(workspace.includes("ptl-cross-claim-intelligence-summary"), "Mapped-claim roll-up exposes cross-claim intelligence summary metrics");
check(workspace.includes("Inspect all returned source details for this exact claim version"), "Mapped claims expose exact-version drill-down source details");
check(workspace.includes("Open exact claim version"), "Mapped-claim detail links to the exact canonical UCS version");
check(workspace.includes("Market Environment · source observations and release vintages"), "Cross-claim details expose individual Market Environment records");
check(workspace.includes("Canonical cross-pillar dependencies"), "Cross-claim details expose canonical dependency lineage");
console.log(`PTL-P03 twelve-pillar profile regression: PASS (${assertions} assertions)`);


check(workspace.includes("function RelationshipEdgeGroups"), "Pillar profile groups canonical relationship edges by class");
check(workspace.includes("relationship_edges_total"), "Pillar profile discloses total canonical relationship edge count");
check(workspace.includes("what_it_establishes"), "Pillar profile presents relationship evidence and meaning");
check(workspace.includes("missing_evidence_classes"), "Pillar profile presents missing evidence classes for decisions");
check(workspace.includes("Recommended action"), "Pillar profile presents canonical relationship remediation guidance");
check(workspace.includes("SOURCE_METRIC_REPORT"), "Pillar profile renders source metric reports as a separate record type");
check(workspace.includes("source_metric_value"), "Pillar profile presents source-reported metric values without recomputation");
check(workspace.includes("Source metric reports"), "Five-track view separately counts source metric reports");
check(apiSource.includes('"SOURCE_METRIC_REPORT"'), "Historical API type includes source metric reports");
check(apiSource.includes("relationship_edges_truncated"), "Dependency API type exposes relationship projection truncation");
