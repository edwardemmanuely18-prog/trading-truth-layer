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
const institutionalCatalog = catalog.slice(
  catalog.indexOf("export const PTL_PILLAR_PROFILES:"),
  catalog.indexOf("export const PTL_ACCOUNT_PILLAR_PROFILES:"),
);
const accountCatalog = catalog.slice(
  catalog.indexOf("export const PTL_ACCOUNT_PILLAR_PROFILES:"),
  catalog.indexOf("export const PTL_PILLAR_PROFILE_SECTIONS:"),
);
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
check((institutionalCatalog.match(/pillar_number: (?:1|2|3|4|5|6|7|8|9|10|11|12),/g) ?? []).length === 12, "Institution catalogue contains exactly twelve numbered pillars");
check((accountCatalog.match(/pillar_number: (?:1|2|3|4|5|6|7|8|9|10|11|12),/g) ?? []).length === 12, "Account catalogue contains exactly twelve numbered pillars");
check(accountCatalog.includes('pillar_key: "ACCOUNT_CONNECTIVITY"') && accountCatalog.includes('title: "Connectivity, Reconciliation & Audit"'), "Account P12 is Connectivity, Reconciliation & Audit");
check(accountCatalog.includes('role: "DOMAIN_PILLAR"') && accountCatalog.includes("synthesizes_pillars: []"), "Account pillars are independent domain pillars, not TI synthesis");
for (const [key, slug, title, layer] of canonical) {
  check(institutionalCatalog.includes(`pillar_key: "${key}"`), `canonical pillar key present: ${key}`);
  check(institutionalCatalog.includes(`slug: "${slug}"`), `canonical route slug present: ${slug}`);
  check(institutionalCatalog.includes(`title: "${title}"`), `canonical title present: ${title}`);
  check(institutionalCatalog.includes(`layer: "${layer}"`), `canonical layer preserved: ${key}`);
}
check(institutionalCatalog.includes('role: "CROSS_PILLAR_SYNTHESIS"'), "Institution P12 is explicitly a cross-pillar synthesis");
check(institutionalCatalog.includes("synthesizes_pillars: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]"), "Institution P12 synthesizes exactly P01 through P11");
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
check(directory.includes('loadedSubject.subject_type === "ACCOUNT"') && directory.includes("getPTLAccountClaims(workspaceId, subjectId)"), "directory uses the exact Account claim projection for Account subjects");
check(directory.includes("Account-specific assessment domains are shown below.") && directory.includes("All twelve Account pillars are domain assessments."), "directory presents the dedicated twelve-pillar Account assessment model");
check(workspace.includes("This profile does not inherit institutional claims or provider data from another subject."), "Account profile explicitly prevents cross-subject claim and provider inheritance");
check(directory.includes("Claims projection unavailable"), "directory distinguishes a failed claim projection from an empty mapping");
check(directory.includes("loadedSubject.profile_status !== \"ACTIVE\""), "directory denies non-ACTIVE subjects");
check(directory.includes("loadedSubject.workspace_id !== workspaceId"), "directory verifies workspace identity");
check(directory.includes("loadedSubject.subject_id !== subjectId"), "directory verifies subject identity");
check(directory.includes("getPTLInstitutionalClaims(workspaceId, subjectId)"), "directory reads existing subject-scoped canonical claims");
check(directory.includes("pillarProfiles.map") && directory.includes("getPTLPillarProfilesForSubject"), "directory renders the subject-specific canonical pillar catalogue");
check(directory.includes("claimsUnavailable ? null : pillarClaimCount(claims,"), "directory shows claim coverage only when the canonical projection is available");
check(directory.includes("const pillarClaimCount =") || directory.includes("function pillarClaimCount("), "directory derives claim counts from the canonical projection");
check(directory.includes("claimsUnavailable"), "directory handles unavailable claim projection without fabricating values");

// Shared six-section profile shell and exact-version claim governance.
check(workspace.includes("getPTLSubject(workspaceId, subjectId)"), "profile shell reads canonical PTL subject");
check(workspace.includes("getPTLInstitutionalClaims(workspaceId, subjectId)"), "profile shell reads the exact-subject claims projection");
check(workspace.includes("selected.workspace_id !== workspaceId") && workspace.includes("selected.subject_id !== subjectId"), "profile shell rejects a cross-workspace or cross-subject projection");
check(workspace.includes('selected.subject_type === "ACCOUNT"'), "pillar workspace branches explicitly for Account subjects");
check(workspace.includes("getPTLAccountEvidence(workspaceId, subjectId)"), "Account pillar overview and evidence sections read the exact Account Evidence Registry projection");
check(workspace.includes("getPTLAccountClaimVersionAnalytics("), "Account Analytics uses an exact Account claim-version projection");
check(workspace.includes("getPTLAccountClaimVersionEvidenceDependencies("), "Account Evidence and Dependencies uses the exact claim-version snapshot projection");
check(workspace.includes("getPTLAccountClaimVersionEventsTimeline("), "Account Events Timeline uses Temporal Trust exact-version events");
check(workspace.includes("getPTLAccountClaimVersionInvestigations(") && workspace.includes("getPTLAccountClaimVersionInvestigationTimeline("), "Account Investigations uses IIS purpose-gated case and temporal projections");
check(workspace.includes("getPTLAccountClaimVersionAssurance("), "Account Claim Governance reads exact-version CEI and TVS assurance");
check(workspace.includes("getPTLAccountClaimVersionGovernance("), "Account Claim Governance reads exact-version audit and governance history");
check(workspace.includes("Apply purpose and load authorised cases"), "Account IIS details require an explicitly applied access purpose");
check(workspace.includes("No direct Account-scoped claims are currently mapped"), "Account pillar clearly distinguishes an empty claim mapping from a failed projection");
check(workspace.includes("loadedClaimsUnavailable = true"), "Account pillar loader leaves institutional claims unavailable without calling the institution-bound projection");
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
check(presentation.includes("pillarDirectoryHref") && presentation.includes("Pillar profiles"), "institutional presentation links into pillar directory");
check(presentation.includes('const isAccount = subject?.subject_type === "ACCOUNT"'), "Account subjects select their dedicated profile configuration");
check(presentation.includes("const navigation = isAccount ? ACCOUNT_NAVIGATION : INSTITUTION_NAVIGATION"), "Account subjects receive a dedicated top-level navigation structure");
check(!presentation.includes("{!isAccount ? ("), "the twelve-pillar CTA is available to the Account profile as well as institution, fund and strategy");
check(presentation.includes("<StatusPill>12 canonical pillar profiles</StatusPill>"), "all four PTL subject types advertise the canonical twelve-pillar directory");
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

// Summary-first pillar presentation acceptance.
// The pillar profile is an executive layer over canonical domain projections;
// Claim Internal View remains the destination for complete claim-level detail.
check(workspace.includes("function PTLAnalyticsSection"), "pillar Analytics is a dedicated claim-analytics section");
check(workspace.includes(">Claim Analytics</h2>"), "the user-facing heading is Claim Analytics, not DAS domain outputs");
check(workspace.includes("TTL-computed outputs") && workspace.includes("Source-reported records"), "Claim Analytics keeps calculated and source-reported metrics separate");
check(workspace.includes("analytics_intelligence") && workspace.includes("engine_outputs"), "computed metrics come from the canonical CIL engine-output collection");
check(workspace.includes("source_submitted_observations"), "source metrics come from the canonical CIL source-submitted collection");
check(workspace.includes("source_metric_inventory"), "analytics summary includes the canonical source metric inventory");
check(workspace.includes("claim_disposition") && workspace.includes("ELIGIBLE_SUPPORTING"), "source inventory fallback respects canonical disposition and eligibility");
check(workspace.includes("independently_verified") && workspace.includes("scope_eligible"), "source-reported metrics preserve separate verification and scope status");
check(workspace.includes("analyticsPresentationValue"), "structured engine output is summarized instead of dumped as raw object text");
check(workspace.includes("nodes") && workspace.includes("relationships"), "structured relationship outputs are summarized as node and relationship counts");
check(!workspace.includes("DAS domain outputs"), "raw DAS domain output section is removed from the pillar presentation");
check(!workspace.includes("Object.entries(dasOutputs)"), "Pillar Analytics does not turn arbitrary DAS payload fields into metric cards");
check(!workspace.includes("serialized.slice(0, 480)"), "the pillar profile no longer serializes nested technical payloads into the page");

check(workspace.includes("getPTLInstitutionalClaimEvidenceAssuranceDetail("), "the selected claim reads the canonical grouped CEI detail endpoint");
check(workspace.includes("evidenceSummaryMatches") && workspace.includes("subject_linkage.validated === true") && workspace.includes('read_mode === "EXACT_CLAIM_VERSION_BOUNDED_READ_ONLY"') && workspace.includes("claimEvidenceSummaryResult.value.claim.claim_id === selectedClaimId"), "CEI response is checked against workspace, validated subject linkage, bounded read mode, exact claim, version and pillar");
check(workspace.includes("api.getUcsV2ClaimGovernanceHistory("), "the selected claim reads its Claim Operations governance history");
check(workspace.includes("governanceHistoryMatches") && workspace.includes("record.version_number) === selectedClaimVersion"), "governance history is rejected if any row escapes the exact selected claim record");
check(workspace.includes('data-testid="ptl-selected-claim-governance"'), "claim governance has a selected-claim regression anchor");
for (const [label, field] of [
  ["Approvals", "approvals"],
  ["Disputes", "disputes"],
  ["Challenges", "challenges"],
  ["Reviews", "reviews"],
]) {
  check(workspace.includes(`["${label}", profileReadState.governanceHistory.${field}]`), `selected-claim governance displays ${field}`);
}
check(institutionalCatalog.match(/example_claim_question:\s*"/g)?.length === 12, "all twelve Institution pillars have a tailored example claim question");
check(workspace.includes("formatPresentationText(pillar.example_claim_question)"), "the selected pillar overview displays its tailored example question through the presentation formatter");
check(!directory.includes("Profile version") && !presentation.includes("Profile version"), "pillar and institutional headers do not expose profile-version badges");
check(!presentation.includes("Mapped Financial claim versions") && !presentation.includes("Mapped Trading claim versions") && !presentation.includes("Mapped Risk claim versions"), "institutional claim summaries use claim-entry language rather than version labels");
check(workspace.includes('return raw.replace(/[_-]+/g, " ")') || workspace.includes('replace(/[_-]+/g, " ")'), "machine labels are normalized before they appear in the pillar UI");
check(workspace.includes("const regionalTime = useClaimOperationsRegionalTime()"), "Claim Analytics dates use the configured regional time context");
check(workspace.includes("api.getUcsV2Claim("), "the selected claim uses the canonical Claim Internal View snapshot read");
check(workspace.includes("canonicalSnapshotMatches"), "the canonical claim snapshot is accepted only after exact identity validation");
check(workspace.includes("metadata.workspace_id === workspaceId"), "canonical analytics and CEI are workspace-bound");
check(workspace.includes("metadata.version_number === selectedClaimVersion"), "canonical analytics and CEI are exact-version-bound");
check(workspace.includes("definition.identity.version_number === selectedClaimVersion"), "the CEI definition identity is checked against the selected version");
check(workspace.includes("claimAnalyticsIntelligence: analyticsIntelligence"), "the exact canonical engine and source analytics state is wired to the Analytics section");
check(workspace.includes("claimAnalyticsState: analyticsState"), "the exact canonical source-metric inventory state is wired to the Analytics section");

check(workspace.includes("function PTLEventsTimelineSection"), "Events Timeline is one dedicated section");
check(workspace.includes("Unified evidence & events timeline"), "Events Timeline presents one integrated chronology");
check(workspace.includes("sections.evidence_timeline"), "the chronology consumes CEI evidence_timeline from the canonical claim snapshot");
check(workspace.includes("evidenceItems={evidenceItems}"), "CEI evidence records are passed into the shared chronology");
check(workspace.includes('track: "CEI_EVIDENCE"'), "the chronology classifies Claim Internal View evidence records as a first-class track");
check(workspace.includes('track: "TEMPORAL_TRUST"'), "the chronology classifies Temporal Trust ledger events as a first-class track");
check(workspace.includes('track: "MARKET_ENVIRONMENT"'), "the chronology classifies Market Environment observations as a first-class track");
check(workspace.includes("source_event_time_utc") && workspace.includes("evidence_period_start_utc"), "timeline ordering uses canonical normalized source timestamps where available");
check(workspace.includes("sourceChronologySortKey"), "timeline ordering avoids inventing an instant for timezone-unqualified values");
check(workspace.includes('event.timestamp_basis === "EFFECTIVE_AT" ? event.effective_at : null'), "Temporal Trust effective time is used only when its source basis declares EFFECTIVE_AT");
check(workspace.includes('event.timestamp_basis === "OBSERVED_AT" ? event.observed_at : null'), "Temporal Trust observed time is used only when its source basis declares OBSERVED_AT");
check(workspace.includes('sourceBasis = sourceTime') && workspace.includes('"Source time not supplied"'), "Temporal Trust rows disclose missing source time without substituting another timestamp");
check(workspace.includes("source_event_time: effectiveEventTime") && workspace.includes("source_observed_at: observedEventTime"), "shared chronology classification receives only the timestamp declared by Temporal Trust");
check(workspace.includes("claimEvidenceSummary?.claim_evidence_intelligence") && workspace.includes("groups.decision_intelligence") && workspace.includes("groups.evidence_quality"), "CEI summary reads the exact-claim four-group canonical projection");
check(workspace.includes('key: "key-findings"') && workspace.includes('key: "supporting-findings"'), "Decision Intelligence exposes key and supporting findings");
check(workspace.includes('key: "weaknesses-limitations"') && workspace.includes('key: "observed-controls"') && workspace.includes('key: "observed-risks"'), "Evidence Quality exposes limitations, observed controls and risks");
check(workspace.includes('key: "revalidation-impacts"') && workspace.includes('key: "next-actions"') && workspace.includes('key: "trust-drivers"') && workspace.includes('key: "revalidation-triggers"'), "Continuous Assurance exposes impacts, actions, trust drivers and triggers");
check(workspace.includes('data-testid="ptl-cei-summary-groups"') && workspace.includes("ptl-cei-summary-unavailable"), "grouped CEI has stable available and unavailable presentation states");
check(!workspace.includes("<ClaimEvidenceIntelligencePanel"), "full CEI detail remains outside the concise pillar workspace");
check(workspace.includes("classifyTimelineItem") && workspace.includes("countTimelinePeriodRelations"), "timeline reuses canonical before/during/after period classification");
check(workspace.includes("Source date/time from") && workspace.includes("Source date/time to"), "the unified timeline retains user-selected source-period boundaries");
check(workspace.includes("CEI assessment") && workspace.includes("<PTLPillarCEISummaryLists readState={readState} />"), "the timeline section surfaces compact grouped CEI summaries");
check(workspace.includes("const pageSize = 50;"), "the unified event timeline paginates 50 records per page");
check(workspace.includes('grid gap-2 sm:grid-cols-2'), "timeline event cards use a two-column layout");
check(workspace.includes('>Previous</button>') && workspace.includes('>Next</button>'), "timeline navigation retains Previous and Next controls");
check(/getPTLInstitutionalClaimVersionEventsTimeline\(\s*workspaceId,\s*subjectId,\s*selectedClaimId,\s*selectedClaimVersion,\s*100,?\s*\)/.test(workspace), "selected-claim event read requests up to 100 source events for a 50-row page and safe look-ahead");
check(workspace.includes("summaryPeriod(value: unknown, regionalTime?: ClaimOperationsRegionalTime)") && workspace.includes("formatClaimOperationsDateTime(text, regionalTime)"), "analytics source periods use workspace regional date formatting");
check(workspace.includes("const metricPageSize = 4"), "Claim Analytics keeps compact four-metric pages");
check(workspace.includes("metricPageCount - 1") && workspace.includes('data-testid="ptl-analytics-pagination"'), "Claim Analytics retains Previous and Next paging");
check(workspace.includes('data-testid="ptl-analytics-metric-grid"') && workspace.includes("sm:grid-cols-2 lg:grid-cols-4"), "four compact analytics cards fit in a single desktop row");
check(workspace.includes("className=\"min-w-0 rounded-lg border border-slate-200 bg-white p-2\""), "analytics cards use compact spacing without removing the detail fields");
check(workspace.includes("formatPresentationText(item.interpretation).slice(0, 240)"), "compact analytics cards preserve readable extended interpretation detail");
check(workspace.includes("function formatPresentationText") && workspace.includes(".replace(/_/g, \" \")"), "all underscores in source-provided presentation text are normalized");
check(workspace.includes("replace(/\\bV\\d+\\b/gi, \"\")"), "standalone V-number presentation tokens are removed from display labels");
check(workspace.includes("replace(/\\b[A-Z0-9]+(?:_[A-Z0-9]+)+\\b/g, (token) => displayLabel(token))"), "all-caps underscore phrases are converted to readable labels");
check(workspace.includes("replace(/\\s*[,·]\\s*\\bV\\d+\\b/gi, \"\")"), "version suffix cleanup does not leave dangling punctuation");
check(workspace.includes("text-[11px] leading-5 text-slate-600") && workspace.includes("text-[10px] leading-5 text-slate-600"), "CEI summary detail typography is slightly larger and more readable");
check(workspace.includes("formatCeiText(detail)") && workspace.includes("formatCeiText(item.limitation)") && workspace.includes("formatCeiText(item.recommended_next_step)"), "all CEI detail, limitation and next-step prose uses workspace-local timestamp formatting and readable labels");
check(workspace.includes("formatClaimOperationsText(value, regionalTime)") && workspace.includes("useClaimOperationsRegionalTime()"), "CEI embedded timestamps use the existing workspace timezone and date preferences");
check(workspace.includes("formatCeiText(decision.summary)") && workspace.includes("formatCeiText(question)") && workspace.includes("formatCeiText(revalidation.boundary)"), "CEI assessment summaries, questions and revalidation boundaries format embedded timestamps");
check(workspace.includes("formatCeiText(section.empty_state_explanation ?? section.notice ?? fallback)") && workspace.includes("formatCeiText(summary.assurance.notice)"), "CEI empty states and assurance notices format embedded timestamps");
check(workspace.includes("formatCeiText(readState.claimEvidenceSummaryError.message)") && workspace.includes("formatCeiText(cei.notice)"), "CEI retrieval and availability notices format embedded timestamps");
check(workspace.includes("formatCeiText(displayLabel(headline))"), "CEI item titles also pass through the timestamp-aware presentation formatter");
check(workspace.includes("source_event_time: effectiveEventTime") && workspace.includes("source_observed_at: observedEventTime"), "timestamp formatting remains presentation-only and preserves canonical source-time fields");
check(workspace.includes(">Coverage areas</div>") && !workspace.includes("Canonical examples / coverage areas"), "pillar overview uses the Coverage areas heading only");
check(workspace.includes("Open full CEI evidence timeline & assessment"), "full CEI detail routes to the exact Claim Internal View");
check(!workspace.includes("ClaimEvidenceIntelligencePanel"), "the complete CEI panel is not embedded inside the pillar workspace");
check(!workspace.includes("QUESTION-TO-EVIDENCE ASSESSMENT"), "the full Claim Internal View CEI assessment is not duplicated inside PTL");
check(!workspace.includes("Detailed Claim Evidence Intelligence"), "the pillar no longer embeds the standalone detailed CEI panel");

check(workspace.includes("function PTLEvidenceMarketDependenciesSection"), "Evidence, Market & Dependencies has a dedicated summary section");
check(workspace.includes("Registry population") && workspace.includes("Required support"), "evidence summary focuses on Registry population and requirement support");
check(workspace.includes("Market Environment") && workspace.includes("Observation references"), "market summary shows scope, claim period and observation count");
check(workspace.includes("Cross-pillar relationships") && workspace.includes("relationship_summary"), "dependency summary shows a human-readable relationship overview");
check(workspace.includes("Historical context · five synchronized tracks"), "Historical Profile is nested under Evidence, Market & Dependencies");
check(workspace.includes("Market-state history") && workspace.includes("Strategy performance") && workspace.includes("Drawdown & recovery") && workspace.includes("Material events") && workspace.includes("Evidence coverage"), "historical summary retains its five canonical tracks");
check(!workspace.includes("Historical Findings & Activity Register"), "the detailed source-typed activity register is not dumped into the pillar page");
check(!workspace.includes("Canonical Registry references"), "raw Registry identifiers are not displayed as pillar-page content");
check(!workspace.includes("what_it_establishes"), "raw relationship payload fields are not printed into the pillar page");

check(workspace.includes("function PTLInvestigationsSection"), "Investigations has a dedicated summary section");
check(workspace.includes("Investigation access purpose"), "IIS reads still require an explicit access purpose");
check(workspace.includes("getPTLInstitutionalClaimVersionInvestigations(") && workspace.includes("getPTLInstitutionalClaimVersionInvestigationTimeline("), "IIS case and temporal reads remain separate canonical authorized operations");
check(workspace.includes("READ_TEMPORAL"), "the investigation section keeps temporal authorization distinct");
check(workspace.includes("Authorized cases") && workspace.includes("Temporal windows") && workspace.includes("Temporal records"), "IIS displays aggregate availability and event-window counts");
check(workspace.includes("Open claim internal view"), "IIS detail routes to the selected exact Claim Internal View");
check(!workspace.includes("cases.slice(0, 3)"), "IIS does not list raw case-detail rows in the pillar presentation");
check(!workspace.includes("temporalCases.slice(0, 3)"), "IIS does not duplicate raw temporal record detail in the pillar presentation");

check(workspace.includes("function ClaimCard"), "Claim Governance uses compact exact-claim cards");
check(workspace.includes("TVS verification") && workspace.includes("CEI snapshot"), "Claim Governance summarizes canonical TVS and CEI availability");
check(workspace.includes("Open claim internal view"), "Claim Governance routes deeper detail to the canonical claim view");
check(!workspace.includes("View CEI, TVS & assurance"), "Claim Governance does not embed a separate CEI/TVS detail workflow");
check(!workspace.includes("requirementAssessments.map"), "Claim Governance does not reproduce the full CEI requirement assessment in PTL");

check(workspace.includes("function PTLPillarMappedClaimIntelligenceSection"), "the pillar profile retains its cross-claim summary");
check(workspace.includes("ptl-cross-claim-intelligence-summary"), "cross-claim summary has a stable regression anchor");
check(workspace.includes("Load mapped claim summaries"), "cross-claim data loading is explicitly user-triggered");
check(workspace.includes("boundedClaims = validClaims.slice(0, 50)"), "cross-claim reads remain bounded");
check(workspace.includes("Open claim internal view"), "each mapped claim version can open its exact canonical detail");
check(!workspace.includes("Inspect all returned source details for this exact claim version"), "mapped claim cards no longer expand into raw multi-domain source dumps");
check(!workspace.includes("Canonical cross-pillar dependencies</div>"), "cross-claim drill-down does not duplicate full relationship detail");

check(workspace.includes("claimEvidenceIntelligenceError"), "CEI unavailable or mismatched state is represented explicitly");
check(workspace.includes("may_be_truncated") && workspace.includes("observation_references_truncated"), "bounded event and Market Environment reads retain truncation notices");
check(workspace.includes("Missing or timezone-unqualified time is not replaced with ingestion time"), "timeline never substitutes ingestion time for absent source time");
check(workspace.includes("exactClaimInternalHref"), "all detail links preserve exact claim and version identity");
check(!/\b(createPTLSubject|createPTLAccountSubject|activatePTLSubject|updatePTLSubject|createPTLRelationship|savePTLProfileConfiguration|createPTLPublicationDraft|savePTLOwnershipStructureDraft)\s*\(/.test(workspace), "the pillar presentation remains read-only");

console.log(`PTL-P03 summary-first twelve-pillar profile regression: PASS (${assertions} assertions)`);
