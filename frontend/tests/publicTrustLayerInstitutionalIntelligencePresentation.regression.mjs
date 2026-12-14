import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const read = (relative) => fs.readFileSync(path.join(frontendRoot, relative), "utf8");

const presentation = read("src/components/public-trust-layer/InstitutionalProfilePresentation.tsx");
const api = read("src/lib/api.ts");
const marketApi = read("src/lib/market-environment-api.ts");
const ptlApi = read("src/lib/public-trust-layer-api.ts");

let assertions = 0;
function check(condition, message) {
  assert.equal(Boolean(condition), true, message);
  assertions += 1;
}

// Full institutional intelligence navigation is present.
for (const [id, label] of [
  ["overview", "Overview"],
  ["identity-iec", "Identity & IEC"],
  ["relationships", "Funds & Strategies"],
  ["financial-trading", "Financial & Trading"],
  ["risk-market", "Risk & Market"],
  ["evidence", "Evidence"],
  ["claims-tvs", "Claims & TVS"],
  ["trust-intelligence", "Trust Intelligence"],
  ["iis-investigations", "IIS Investigations"],
  ["governance-compliance", "Governance & Compliance"],
  ["publications-disclosure", "Publications & Disclosure"],
]) {
  check(presentation.includes(`"${id}"`) && presentation.includes(`"${label}"`), `Institutional profile navigation contains ${label}`);
}

// Institutional graph uses one bounded, workspace-scoped two-hop canonical projection.
check(presentation.includes("getPTLRelationshipGraph(workspaceId, match.subject_id)"), "Institutional graph uses the bounded graph API from the exact root subject");
check(presentation.includes("graph.workspace_id !== workspaceId || graph.subject_id !== match.subject_id"), "Graph response is verified against the exact workspace and root subject");
check(presentation.includes("graph.items.filter((item) => item.workspace_id === workspaceId)"), "Relationship edges are restricted to the exact workspace");
check(presentation.includes("graph.subjects.filter((item) => item.workspace_id === workspaceId)"), "Related subjects are restricted to the exact workspace");
check(presentation.includes('relationship.status === "ACTIVE"'), "Inactive relationships are excluded");
check(presentation.includes('candidate.subject_type === "FUND"') && presentation.includes('candidate.subject_type === "STRATEGY"'), "Graph resolver validates canonical fund and strategy subject types");
check(presentation.includes('relationship.source_subject_id === subject.subject_id'), "Institution-to-fund direction is validated from the institution");
check(presentation.includes('relationship.relationship_type === "FUND_HAS_STRATEGY"') && presentation.includes('activeFundIds.has(relationship.source_subject_id)'), "Fund-to-strategy edges are restricted to institution-linked fund sources");
check(presentation.includes('fundById.get(relationship.source_subject_id)') && presentation.includes('strategyById.get(relationship.target_subject_id)'), "Fund and strategy endpoints are resolved from canonical directed edge IDs");
check(presentation.includes("relationshipPathTruncated"), "Graph projection exposes its bounded traversal status");
check(presentation.includes("relatedStrategyTotal") === false, "No unimplemented relationship total is referenced");

// Exact canonical Trust Intelligence mapping and version binding.
check(presentation.includes("latestMappedClaim(institutionalClaims, 12)"), "Trust Intelligence is resolved from mapped pillar 12");
check(presentation.includes("api.getTrustIntelligence(workspaceId, { claimId: tiClaim.claim_id, versionNumber: tiClaim.version_number, profileProjection: true })"), "Trust Intelligence read is bound to the exact mapped claim/version and enables the profile fast path");
check(presentation.includes("value.claim_id === tiClaim?.claim_id && value.version_number === tiClaim?.version_number"), "Trust Intelligence response is checked against exact claim/version");
check(presentation.includes("Pillar 12") || presentation.includes("P12"), "Pillar 12 synthesis role is described in the presentation");
check(presentation.includes("pillar_intelligence"), "Canonical lower-pillar intelligence is displayed");
check(presentation.includes("No numerical score is inferred by this profile"), "No frontend Trust Intelligence score is manufactured");

// Market contexts are exact-claim/version reads and raw context payload is not retained in state.
check(presentation.includes("marketEnvironmentApi.getClaimContext(workspaceId, claim.claim_id!, claim.version_number)"), "Market Environment context is retrieved for exact mapped claim versions");
check(presentation.includes("value.workspace_id === workspaceId && value.claim_id === target.claim.claim_id && value.version_number === target.claim.version_number"), "Market context response is checked against exact workspace/claim/version");
check(presentation.includes("type MarketContextSummary = Pick<"), "Market context UI stores an explicit metadata allow-list");
check(!presentation.includes("context_payload:"), "Raw Market Environment context payload is not copied into presentation state");

// IEC topology, events, grants and disclosure drafts remain tied to the exact institution.
check(presentation.includes("getProfileTopology(workspaceId, subject.iec_institutional_profile_id)"), "IEC topology uses the exact linked institutional profile");
check(presentation.includes("listEvents(workspaceId, subject.iec_institutional_profile_id, 50)"), "IEC events use the exact linked institutional profile and bounded limit");
check(presentation.includes("listGrants(workspaceId, subject.iec_institutional_profile_id)"), "IEC grants use the exact linked institutional profile");
check(presentation.includes("listPTLPublicationDrafts(workspaceId, subject.subject_id)"), "Publication drafts use the exact PTL subject");
check(presentation.includes("draft.external_access_enabled === false"), "Only internal drafts without external access are shown");
check(!presentation.includes("grant.authorized_scope"), "Private IEC authorization scope is not displayed");
check(!presentation.includes("grant.has_secret_reference"), "IEC secret-reference presence is not exposed in the profile");
check(!presentation.includes("grant.has_credential_reference"), "IEC credential-reference presence is not exposed in the profile");
check(!presentation.includes("event.actor_ref") && !presentation.includes("event.reason") && !presentation.includes("event.metadata"), "Private IEC event actor references, reasons and metadata are not displayed");

// Domain data boundaries and governance are explicit.
check(presentation.includes("IIS_ACCESS_PURPOSE_REQUIRED"), "IIS access-purpose prerequisite remains enforced");
check(presentation.includes("No placeholder purpose was sent"), "No generic IIS purpose is fabricated");
check(presentation.includes("No recipient grants or external access are created"), "Opening the profile cannot create disclosure grants");
check(presentation.includes("not, by itself, evidence verification"), "IEC linkage is not represented as evidence verification");
check(presentation.includes("No value is inferred for an unavailable canonical domain metric"), "Unavailable canonical metrics are not inferred");
check(presentation.includes("workspace-wide account, ledger or trade totals"), "Workspace-wide trading metrics are not substituted");
check(presentation.includes("Refresh institutional profile"), "User can refresh independently loaded institutional projections");

// Required existing canonical client methods are used; no new backend route is invented by this UI batch.
check(api.includes("getTrustIntelligence: async (") && /claimId\?: number;\s*versionNumber\?: number;\s*profileProjection\?: boolean;/.test(api), "Existing Trust Intelligence client supports exact claim/version selection and profile mode");
check(api.includes('query.set("claim_id", String(params.claimId))') && api.includes('query.set("version_number", String(params.versionNumber))') && api.includes('query.set("profile_projection", "true")'), "Trust Intelligence client transmits the exact claim, version and profile projection flag");
check(marketApi.includes("getClaimContext: (workspaceId: number, claimId: number, versionNumber: number)"), "Existing Market Environment claim-context client is reused");
check(ptlApi.includes("export function listPTLPublicationDrafts"), "Existing PTL publication draft reader is reused");

console.log(`Public Trust Layer PTL-01-B2 Institutional Intelligence Presentation regression: PASS (${assertions} assertions)`);
