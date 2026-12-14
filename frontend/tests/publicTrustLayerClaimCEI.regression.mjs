import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const root = new URL("../", import.meta.url);
const read = (path) => readFileSync(new URL(path, root), "utf8");

const home = read("src/components/public-trust-layer/PublicTrustLayerHomeContent.tsx");
const claims = read("src/components/public-trust-layer/PublicClaimsVerificationWorkspace.tsx");
const profile = read("src/components/public-trust-layer/InstitutionalProfilePresentation.tsx");
const api = read("src/lib/public-trust-layer-api.ts");
const profileRoute = read("../backend/app/api/routes/institutional_profile_intelligence_v2.py");
const ptlRoute = read("../backend/app/api/routes/public_trust_layer_v2.py");
const projection = read("../backend/app/services/public_trust_layer_v2/services/claim_evidence_intelligence_projection.py");
const claimsService = read("../backend/app/services/public_trust_layer_v2/services/public_claims_service.py");

// PTL Overview: a bounded portfolio summary, explicitly workspace-wide.
assert.match(home, /Workspace claim portfolio/);
assert.match(home, /includeSummary: true/);
assert.match(home, /workspace-wide view/);
assert.match(home, /not institution-specific/);
assert.match(home, /current_cei_projection_count/);
assert.match(home, /Open claim records/);
assert.match(home, /not a sufficiency score/);
assert.match(home, /not establish PTL publication or external access/);

// PTL-02: twelve pillars classify a potentially unbounded number of claim versions.
assert.match(claims, /Array\.from\(\{ length: 12 \}/);
assert.match(claims, /pillarNumber/);
assert.match(claims, /P12 · Cross-pillar synthesis of P01–P11/);
assert.match(claims, /Pillars classify claims; CEI remains independently materialized for each exact claim version/);
assert.match(claims, /Claim Evidence Intelligence/);
assert.match(claims, /01 · Assessment/);
assert.match(claims, /02 · Decision Intelligence/);
assert.match(claims, /03 · Evidence Quality/);
assert.match(claims, /04 · Continuous Assurance/);
assert.match(claims, /Key findings/);
assert.match(claims, /Supporting findings/);
assert.match(claims, /Weaknesses \/ limitations/);
assert.match(claims, /Observed controls/);
assert.match(claims, /Observed risks/);
assert.match(claims, /Revalidation impact/);
assert.match(claims, /Follow-up actions/);
assert.match(claims, /Trust drivers/);
assert.match(claims, /Revalidation triggers/);
assert.match(claims, /Detailed evidence timeline/);
assert.match(claims, /Evidence-backed relationship dependencies/);
assert.match(claims, /Open canonical Claim Operations CEI/);
assert.match(claims, /Claim Operations authority/);
assert.match(claims, /TVS outcome/);
assert.match(claims, /not automatically published externally/);
assert.match(claims, /No PTL publication or profile-subject association is inferred/);
assert.match(claims, /const PAGE_SIZE = 50/);
assert.match(claims, /current hash-matched claim version/);

// Institutional Profile: compact summary only, exact subject-mapped claims, capped preview.
assert.match(profile, /claim\.claim_evidence_intelligence/);
assert.match(profile, /pillar\.claims\.slice\(0, 3\)/);
assert.match(profile, /Open all claim details in PTL-02/);
assert.match(profile, /Full four-group CEI detail/);
assert.match(profile, /claims\.slice\(0, 5\)/);
assert.match(profile, /Open detailed claim intelligence in PTL-02/);
assert.doesNotMatch(profile, /getPTLPublicClaimCEIDetail/);
assert.doesNotMatch(profile, /groups\.continuous_assurance/);

// Typed API: exact claim/version detail through the existing internal PTL route.
assert.match(api, /export type PTLClaimCEISummary/);
assert.match(api, /export type PTLClaimCEIDetail/);
assert.match(api, /export function getPTLPublicClaimCEIDetail/);
assert.match(api, /include_cei_detail/);
assert.match(api, /claim_id/);
assert.match(api, /version_number/);
assert.match(api, /cache: "no-store"/);

// Institution profile summary: one batched scalar projection over exact IEC-mapped claims.
assert.match(profileRoute, /load_claim_cei_summaries/);
assert.match(profileRoute, /tuple\(matched_claim_versions\)/);
assert.match(profileRoute, /claim_evidence_intelligence/);
assert.match(profileRoute, /full CEI detail stays/);
assert.match(profileRoute, /_CLAIMS_READ/);

// PTL-02 detail: existing route and existing Claims capability; no new route/policy.
assert.match(ptlRoute, /@router\.get\("\/public-claims"\)/);
assert.match(ptlRoute, /include_cei_detail/);
assert.match(ptlRoute, /get_public_claim_cei_detail/);
assert.match(ptlRoute, /Depends\(_CLAIMS_READ\)/);
assert.match(ptlRoute, /requires exactly one claim_id and version_number/);
assert.doesNotMatch(ptlRoute, /@router\.get\("\/public-claims\/\{claim_id\}\/cei/);

// Projection safety: exact immutable revision, known schema, no raw bundle/graph exposure.
assert.match(projection, /CURRENT_HASH_MATCH/);
assert.match(projection, /SUPPORTED_CEI_SCHEMA_VERSIONS/);
assert.match(projection, /UCSClaimSnapshotCurrent/);
assert.match(projection, /UCSClaim\.lifecycle == "LOCKED"/);
assert.match(projection, /UCSClaim\.visibility == "PUBLIC"/);
assert.match(projection, /UCSClaim\.id == claim_id/);
assert.match(projection, /UCSClaim\.version_number == version_number/);
assert.match(projection, /snapshot_revision_id/);
assert.match(projection, /items\[:10\]/);
assert.match(projection, /Detailed Registry payloads, raw graph nodes\/edges, actor identifiers and internal workpapers are not exposed/);
assert.doesNotMatch(projection, /"graph"\s*:/);

// Summary query: current hash-matched snapshot only; claim summary does not hydrate whole bundles.
assert.match(claimsService, /UCSClaimSnapshotCurrent/);
assert.match(claimsService, /cei_summary_sql_columns/);
assert.match(claimsService, /full_bundle_hydration/);
assert.match(claimsService, /WORKSPACE_LOCKED_PUBLIC_CLAIM_VERSIONS/);
assert.match(claimsService, /CROSS_PILLAR_SYNTHESIS/);
assert.match(claimsService, /PILLAR_DEFINITIONS/);

console.log("PTL coordinated Overview + Public Claims CEI integration: PASS (", 78, " source-contract assertions)");
