import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const root = process.cwd();
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");
const component = read("src/components/public-trust-layer/HistoricalProfileIntelligenceWorkspace.tsx");
const api = read("src/lib/public-trust-layer-api.ts");
const route = read("../backend/app/api/routes/public_trust_layer_v2.py");
const service = read("../backend/app/services/public_trust_layer_v2/services/historical_profile_intelligence_service.py");
const serviceExports = read("../backend/app/services/public_trust_layer_v2/services/__init__.py");
const page = read("src/app/workspace/[workspaceId]/public-trust-layer/historical-profile-intelligence/page.tsx");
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

// Canonical scope and source identity.
has(service, "db.query(UCSClaim)", "Uses canonical Claim Operations claim rows.");
has(service, "UCSClaim.workspace_id == workspace_id", "Pins claim source to workspace.");
has(service, "UCSClaim.id == claim_id", "Pins exact claim identity.");
has(service, "UCSClaim.version_number == version_number", "Pins exact claim version.");
has(service, 'getattr(claim, "lifecycle", "")).upper() != "LOCKED"', "Rechecks locked lifecycle in-process.");
has(service, 'getattr(claim, "visibility", "")).upper() != "PUBLIC"', "Rechecks public visibility in-process.");
has(service, "db.query(UCSClaimSnapshot)", "Uses canonical UCS claim snapshot.");
has(service, "UCSClaimSnapshot.workspace_id == workspace_id", "Pins snapshot to workspace.");
has(service, 'getattr(snapshot, "workspace_id", -1)', "Rechecks snapshot row workspace identity.");
has(service, "bundle_snapshot_id != _opaque_identity(snapshot.composite_snapshot_id)", "Requires exact composite snapshot identity without presentation redaction.");
has(service, "observed_scope.get(\"registry_evidence_ids\")", "Reads exact UCS evidence-scope membership.");
has(service, "registry_id not in allowed_registry_ids", "Excludes unlinked Registry timeline records.");

// Market Environment historical context.
has(service, "db.query(MarketEnvironmentClaimContextSnapshot)", "Reads canonical ME claim-context snapshots.");
has(service, "MarketEnvironmentClaimContextSnapshot.workspace_id == workspace_id", "Pins ME history to workspace.");
has(service, "MarketEnvironmentClaimContextSnapshot.claim_id == claim_id", "Pins ME history to claim.");
has(service, "MarketEnvironmentClaimContextSnapshot.version_number == version_number", "Pins ME history to claim version.");
has(service, "def _snapshot_integrity", "Verifies snapshot hash.");
has(service, "payload_claim.get(\"workspace_id\")", "Rechecks hashed payload identity.");
has(service, "scope_resolution.get(\"global_fallback_used\") is not False", "Withholds non-exact/global-fallback market context.");
has(service, "exact claim-version snapshots", "Documents exact ME context source.");

// Canonical analytics and temporal event semantics.
has(service, 'owner != "DAS"', "Only DAS-authoritative series are projected.");
has(service, 'output_state != "COMPUTED"', "Requires canonical COMPUTED state.");
has(service, "if not methodology or not unit", "Requires measurement metadata.");
has(service, "point.get(\"timestamp\")", "Requires explicit point timestamps.");
has(service, '"PERFORMANCE_SERIES_NOT_ESTABLISHED"', "Does not mislabel capital base as a return series.");
has(service, "No TWR, MWR or cumulative return is inferred by PTL", "Protects return methodology semantics.");
has(service, "TemporalTrustService(db).list_trust_intelligence_events", "Uses canonical Temporal Trust event ledger.");
has(service, "metadata.get(\"claim_id\")", "Rechecks temporal claim identity.");
has(service, "metadata.get(\"version_number\")", "Rechecks temporal version identity.");
has(service, '"NOT_ESTABLISHED"', "Preserves unestablished/unknown conditions.");

// Distinct records and chronology semantics.
for (const recordType of ["SOURCE_EVIDENCE_OBSERVATION", "MARKET_OBSERVATION", "ANALYTICAL_OUTPUT_CHANGE_OBSERVED"]) {
  has(service, recordType, `Preserves ${recordType} as a distinct record type.`);
}
has(service, "_date_sort_key", "Keeps explicit instants separate from source-local/date-only timestamps.");
has(service, "_chronology_precision", "Labels chronology precision.");
has(service, "causal_attribution", "Carries explicit causal-attribution boundary.");
has(service, "NOT_A_TVS_VERIFICATION_RESULT", "Does not replace TVS claim verification.");
has(service, '"NOT_ESTABLISHED_AS_MATERIAL_FINDINGS"', "Does not invent material findings.");
has(service, '"NOT_ESTABLISHED"', "Does not invent pre/during/post windows.");
has(service, "_MAX_REGISTER_RECORDS = 1600", "Bounds combined historical register size.");
has(service, "page_size > 100", "Bounds register page size.");
has(service, "normalized_search = str(search or \"\").strip()[:100]", "Bounds register search.");

// Read-only route with independent canonical authorization.
has(route, '"/public-claims/{claim_id}/versions/{version_number}/historical-profile-intelligence"', "Registers historical profile endpoint.");
has(route, 'require_v2_domain_access("claim_operations", "read_only")', "Requires Claim Operations read permission.");
has(route, 'require_market_environment_page_access(\n            "claim_context"', "Uses canonical ME claim-context access dependency.");
has(route, '"feature.market_environment.claim_context.read"', "Requires the existing ME claim-context operation entitlement.");
has(route, 'Depends(require_route_policy("ptl.public_claims.historical_intelligence.read"))', "Requires the explicit PTL historical-intelligence route policy.");
has(serviceExports, "get_public_claim_historical_profile_intelligence", "Exports the PTL-05 service.");

// Frontend and user-facing boundaries.
has(api, "getPTLClaimHistoricalProfileIntelligence", "Provides the typed historical API client.");
has(api, "historical-profile-intelligence", "Uses matching backend route.");
has(page, "HistoricalProfileIntelligenceWorkspace", "Renders the PTL-05 workspace page.");
has(component, "Synchronized historical timeline", "Presents the synchronized historical timeline.");
has(component, "Market-state history", "Includes market-state track.");
has(component, "Strategy performance and capital path", "Includes explicitly qualified performance/capital path.");
has(component, "Drawdown and recovery", "Includes drawdown/recovery track.");
has(component, "Material events and recorded observations", "Includes material event/observation track.");
has(component, "Evidence coverage and temporal continuity", "Includes evidence coverage track.");
has(component, "Historical Findings & Activity Register", "Includes detailed chronological register.");
has(component, "Shared date filters across all tracks", "Uses one time filter across five tracks.");
has(component, "Internal preview only", "Marks workspace-internal boundary.");
has(component, "do not establish cause", "States non-causality guardrail.");
has(component, "not investment returns", "Prevents equity/capital from being interpreted as return.");
lacks(component, "Publish", "No publication action is included.");
lacks(component, "Approve", "No approval action is included.");
has(home, "Historical Profile Intelligence", "Activates the PTL-05 home tile.");
has(home, "workspace-internal historical preview", "Home tile describes the internal preview accurately.");

console.log(`Public Trust Layer PTL-05 Historical Profile Intelligence regression: PASS (${checks} assertions)`);
