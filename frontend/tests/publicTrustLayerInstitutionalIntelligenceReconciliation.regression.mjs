import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const presentation = fs.readFileSync(
  path.join(frontendRoot, "src/components/public-trust-layer/InstitutionalProfilePresentation.tsx"),
  "utf8",
);
const foundation = fs.readFileSync(
  path.join(frontendRoot, "src/components/public-trust-layer/ProfileFoundationWorkspace.tsx"),
  "utf8",
);
const ptlApi = fs.readFileSync(path.join(frontendRoot, "src/lib/public-trust-layer-api.ts"), "utf8");

let assertions = 0;
function check(condition, message) {
  assert.equal(Boolean(condition), true, message);
  assertions += 1;
}

// Canonical relationship semantics: relationship lifecycle is distinct from subject lifecycle.
check(presentation.includes("function isCurrentPTLRelationship(relationship: PTLRelationship, workspaceId: number)"), "Current PTL relationship resolver is explicit");
check(presentation.includes('relationship.status === "ACTIVE"'), "Only canonically ACTIVE relationships are included");
check(presentation.includes("relationship.effective_to"), "Ended/effectively closed relationships are excluded");
check(presentation.includes("relationship.effective_from"), "Future-effective relationships are not presented as current");
check(presentation.includes('relationship.relationship_type === "INSTITUTION_MANAGES_FUND"'), "Institution-to-fund link uses its canonical directed relationship type");
check(presentation.includes('relationship.relationship_type === "INSTITUTION_MANAGES_STRATEGY"'), "Institution-to-strategy link uses its canonical directed relationship type");
check(presentation.includes('relationship.relationship_type === "FUND_HAS_STRATEGY"'), "Fund-to-strategy link uses its canonical directed relationship type");
check(presentation.includes("relationship.source_subject_id === subject.subject_id"), "Institutional relationship direction is validated from the institution");
check(presentation.includes('activeFundIds.has(relationship.source_subject_id)'), "Fund-to-strategy source must belong to an institution-linked active fund");
check(presentation.includes("const fund = fundById.get(relationship.source_subject_id)") && presentation.includes("const strategy = strategyById.get(relationship.target_subject_id)"), "Fund-to-strategy edge resolves its exact source fund and target strategy IDs");

const fundResolverStart = presentation.indexOf("const fundById = new Map(");
const fundResolverEnd = presentation.indexOf("const fundRelationshipById = new Map(", fundResolverStart);
const fundRelationshipBlock = presentation.slice(fundResolverStart, fundResolverEnd);
check(fundResolverStart >= 0 && fundResolverEnd > fundResolverStart, "Canonical fund resolver block is present and bounded");
check(fundRelationshipBlock.includes('candidate.subject_type === "FUND"'), "Related PTL fund subject type is checked");
check(!fundRelationshipBlock.includes('candidate.profile_status === "ACTIVE"'), "Draft funds are not dropped from active relationship graph");
check(!presentation.includes('candidate.subject_type === "FUND" && candidate.profile_status === "ACTIVE"'), "Fund traversal does not confuse subject lifecycle with relationship lifecycle");
check(presentation.includes('candidate.subject_type === "STRATEGY"'), "Related PTL strategy subject type is checked");
check(!presentation.includes('candidate.subject_type === "STRATEGY" && candidate.profile_status === "ACTIVE"'), "Draft strategies remain visible when linked by an active relationship");
check(presentation.includes("const relatedFundCount = new Set(directFunds.map"), "Related fund count is derived from canonical direct fund relationships");
check(presentation.includes("const relatedStrategyCount = new Set"), "Related strategy count is deduplicated across direct and fund paths");
check(presentation.includes("formatPtlDisplayLabel(related.profile_status).toUpperCase()"), "Related subject lifecycle is visibly displayed on relationship cards");
check(presentation.includes("Active PTL links; subject lifecycle shown below"), "Overview count explains relationship and subject lifecycle are separate");
check(foundation.includes("listPTLRelationships(workspaceId, selectedSubjectId)"), "Profile Foundation continues using the canonical relationship API");
check(ptlApi.includes("export function listPTLRelationships(workspaceId: number, subjectId: string)"), "Institutional profile reuses canonical PTL relationship endpoint");

// IEC grant status display reconciles timestamps without mutating canonical grant state.
check(presentation.includes("function effectiveIECGrantStatus(grant: IECGrant"), "IEC grant display validity is derived in a dedicated helper");
check(presentation.includes('if (storedState === "REVOKED") return "REVOKED"') && presentation.includes("const revokedAt = grant.revoked_at ? Date.parse(grant.revoked_at)"), "Revoked grants are classified using the canonical state and effective revocation timestamp");
check(presentation.includes('return "SCHEDULED"'), "Future-effective grants are visibly classified as scheduled");
check(presentation.includes('return "EXPIRED"'), "Expired grants are visibly classified using expires_at");
check(presentation.includes("Date.parse(grant.expires_at)"), "Grant expiration uses the canonical expires_at timestamp");
check(presentation.includes("Date.parse(grant.effective_from)"), "Grant effective status uses the canonical effective_from timestamp");
check(presentation.includes("Stored IEC state:"), "Stored IEC state remains visible separately from derived effective status");
check(presentation.includes("License state (separate from grant validity)"), "License state is not confused with authorization grant validity");
check(presentation.includes("The IEC acquisition authorization service rejects expired grants"), "Presentation explains the backend's authoritative expiry enforcement");
check(presentation.includes("the canonical grant record has not been changed"), "Display reconciliation does not mutate the IEC grant record");
check(!presentation.includes("grant.authorized_scope"), "No authorization scope payload is rendered in the new grant card");

// IEC source status semantics remain precise.
check(presentation.includes("Registered institutional source systems"), "Source systems are not generically described as live connected systems");
check(presentation.includes("CAPABILITY DISCOVERY COMPLETE"), "Capability discovery is distinguished from operational connection");
check(presentation.includes("Registered connection reference present"), "Source topology reference is not misrepresented as operational connectivity");
check(presentation.includes("technical connection metadata only"), "Source connection diagnostics are explicitly limited to technical metadata");
check(presentation.includes("do not establish provider authority, licence validity, effective authorization, successful acquisition or operating effectiveness"), "Source metadata does not overstate provider authority, licensing, authorization, acquisition or operational effectiveness");
check(presentation.includes("Acquisition posture:"), "IEC acquisition posture remains separately displayed");

// Trust Intelligence overview displays canonical state and its freshness.
check(presentation.includes("const trustOverviewValue = trustIntelligence"), "Trust Intelligence overview value follows the canonical state");
check(presentation.includes("const trustFreshnessDetail = tiGeneratedAt"), "Trust Intelligence freshness is exposed in the overview");
check(presentation.includes("{trustOverviewValue}"), "Institutional overview uses the reconciled TI state instead of a blank placeholder");
check(presentation.includes("{trustFreshnessDetail}"), "Institutional overview displays assessment freshness");
check(presentation.includes("No numerical score is inferred by this profile"), "No numerical Trust Intelligence score is manufactured");

// Global Market Environment snapshots remain explicitly global and separate from institutional risk.
check(presentation.includes('context.market_scope_code.trim().toUpperCase() === "GLOBAL"'), "Global market scope is detected explicitly");
check(presentation.includes("GLOBAL CONTEXT ONLY"), "Global snapshots receive a non-institutional status label");
check(presentation.includes("not an institution-specific market observation or risk assessment"), "Global snapshots cannot be mistaken for institutional risk data");
check(presentation.includes("No institution-specific risk analytical signals"), "Unavailable institutional risk is not substituted by global context");

// Evidence sample cards remain distinguishable and provenance-aware.
check(presentation.includes("Record ID {record.canonical_evidence_id.slice(0, 8)}"), "Evidence cards display a distinct canonical record identifier");
check(presentation.includes("SHA-256 {abbreviatedHash(record.evidence_hash)}"), "Evidence cards retain the canonical integrity hash");
check(presentation.includes("Showing up to 6"), "The evidence presentation remains a bounded sample");

// The canonical 12-pillar and B1 access boundaries remain intact.
check(presentation.includes('latestMappedClaim(institutionalClaims, 12)'), "Trust Intelligence remains bound to pillar 12 claim");
check(presentation.includes("Pillar 12") || presentation.includes("P12"), "Pillar 12 synthesis role remains visible");
check(presentation.includes("IIS_ACCESS_PURPOSE_REQUIRED"), "IIS access-purpose prerequisite remains enforced");
check(presentation.includes("No placeholder purpose was sent"), "No IIS access purpose is fabricated");
check(presentation.includes("No recipient grants or external access are created"), "Opening the profile remains read-only and non-publishing");

console.log(`Public Trust Layer PTL-01-B2.1 relationship and domain status regression: PASS (${assertions} assertions)`);
