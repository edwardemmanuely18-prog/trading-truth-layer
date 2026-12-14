import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const root = process.cwd();
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");
const component = read("src/components/public-trust-layer/TrustIntelligenceDisclosureWorkspace.tsx");
const api = read("src/lib/public-trust-layer-api.ts");
const route = read("../backend/app/api/routes/public_trust_layer_v2.py");
const service = read("../backend/app/services/public_trust_layer_v2/services/trust_intelligence_disclosure_service.py");
const home = read("src/app/workspace/[workspaceId]/public-trust-layer/page.tsx");

let checks = 0;
function has(source, value, message) {
  assert.ok(source.includes(value), message);
  checks += 1;
}
function lacks(source, value, message) {
  assert.ok(!source.includes(value), message);
  checks += 1;
}

has(route, "/trust-intelligence-disclosure", "Backend route must exist");
has(service, "load_materialized_trust_intelligence_disclosure", "Use ClaimOperationsService PTL-specific materialized TI disclosure reader");
lacks(service, "load_materialized_trust_intelligence_overview", "PTL disclosure must not invoke the generic TI Overview reader");
has(service, "INTERNAL_PREVIEW_ONLY", "Projection must remain internal-only");
has(service, "NOT_ESTABLISHED", "Missing TI values must remain not established");
has(service, "TEMPORAL_TRUST", "Temporal authority must remain separate");
has(service, "WITHHELD_PENDING_EXPLICIT_DISCLOSURE_APPROVAL", "Scores and bands must be withheld pending approval");
has(service, "ucs: ClaimOperationsService", "Do not bypass ClaimOperationsService or rebuild TI in PTL");
lacks(service, "get_trust_intelligence_overview_projection", "PTL must not call the persistence-adapter method directly");
has(service, "engine_metadata.get(field)", "Validate canonical snapshot identity");
has(service, "_safe_pillar_states", "Pillar state must be allowlisted");
has(service, "_safe_history", "History must be bounded and allowlisted");
has(service, '"external_access_enabled": False', "External access must remain disabled");
has(service, '"publication_snapshot_created": False', "Preview must not create publication snapshots");
lacks(service, "TrustIntelligenceService.synthesize", "PTL must not recalculate TI");
lacks(service, '"score": canonical_state.get', "Scores must not be projected");
lacks(service, '"verification_band": row.get', "Bands must not be projected");

has(api, "getPTLClaimTrustIntelligenceDisclosure", "Frontend API client must expose the disclosure reader");
has(api, "trust-intelligence-disclosure", "Frontend endpoint must match backend route");
lacks(component, 'claimType: "TRUST_INTELLIGENCE"', "Directory must preserve all locked/public Claim Operations claim versions");
has(component, "Locked public claim versions", "Directory heading must describe all eligible locked/public claim versions");
has(component, "All locked, public Claim Operations versions remain visible", "UI must explain the complete eligible directory and exact identity rule");
has(component, "No locked, public Claim Operations claim versions were found", "Empty state must describe the complete locked/public directory");
has(service, '"CANONICAL_TI_IDENTITY_NOT_ESTABLISHED"', "Incomplete or mismatched identity must produce an unavailable projection");
lacks(service, 'getattr(claim, \"claim_type\", None), default=\"\") != \"TRUST_INTELLIGENCE\"', "Backend must not remove lower-pillar claim versions from the directory/read path");
has(component, "INTERNAL PREVIEW ONLY", "UI must identify the internal preview boundary");
has(component, "No approval or audience authorization is inferred", "Existing claim visibility must not imply TI approval");
has(component, "Confidence classification", "UI must show categorical confidence only");
has(component, "Canonical pillar states", "UI must expose categorical pillar status");
has(component, "Historical assessment and material change", "UI must expose retained TI history");
has(component, "Temporal context and limitations", "UI must preserve Temporal Trust context");
has(component, "Scores, bands, confidence dimensions", "UI must disclose withheld numeric/dimension fields");
lacks(component, "Publish", "No publish control may be present");
lacks(component, "Approve", "No approval control may be present");

has(home, "Trust Intelligence Disclosure", "PTL landing page must expose the subdomain");
has(home, "workspace-internal assessment preview", "Landing state must accurately describe the internal preview");
lacks(home, 'status: "Planned",\n      icon: ShieldCheck,\n      available: false', "Trust Intelligence disclosure link must be enabled");

const requiredContractFields = [
  '"assessment"', '"coverage"', '"pillar_states"', '"history"',
  '"material_change"', '"temporal_context"', '"disclosure"',
  '"score_and_band_disclosure"', '"source_authority"',
];
for (const field of requiredContractFields) {
  has(service, field, `Service contract must contain ${field}`);
}

console.log(`Public Trust Layer PTL-04 Trust Intelligence Disclosure regression: PASS (${checks} assertions)`);
