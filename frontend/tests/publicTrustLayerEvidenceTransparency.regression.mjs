import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, '..');
const repoRoot = path.resolve(frontendRoot, '..');
const read = (relative) => fs.readFileSync(path.join(repoRoot, relative), 'utf8');

const service = read('backend/app/services/public_trust_layer_v2/services/evidence_transparency_service.py');
const route = read('backend/app/api/routes/public_trust_layer_v2.py');
const exportsFile = read('backend/app/services/public_trust_layer_v2/services/__init__.py');
const api = read('frontend/src/lib/public-trust-layer-api.ts');
const component = read('frontend/src/components/public-trust-layer/EvidenceTransparencyProvenanceWorkspace.tsx');
const page = read('frontend/src/app/workspace/[workspaceId]/public-trust-layer/evidence-transparency-provenance/page.tsx');
const landing = read('frontend/src/app/workspace/[workspaceId]/public-trust-layer/page.tsx');

let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

// Canonical source ownership and exact identity pinning.
check(service.includes('db.query(UCSClaim)'), 'Uses the canonical UCS claim model.');
check(service.includes('UCSClaim.workspace_id == workspace_id'), 'Pins UCS claim query to workspace.');
check(service.includes('UCSClaim.id == claim_id'), 'Pins UCS claim query to exact claim.');
check(service.includes('UCSClaim.version_number == version_number'), 'Pins UCS claim query to exact version.');
check(service.includes('db.query(UCSClaimSnapshot)'), 'Uses the canonical UCS snapshot model.');
check(service.includes('UCSClaimSnapshot.workspace_id == workspace_id'), 'Pins snapshot query to workspace.');
check(service.includes('UCSClaimSnapshot.claim_id == claim_id'), 'Pins snapshot query to claim.');
check(service.includes('UCSClaimSnapshot.version_number == version_number'), 'Pins snapshot query to version.');
check(service.includes('UCSClaimSnapshot') && service.includes('bundle_json'), 'Reads the canonical UCS snapshot bundle.');
check(service.includes('!= "LOCKED"') && service.includes('!= "PUBLIC"'), 'Contains explicit LOCKED/PUBLIC claim gate.');
check(service.includes('raise PTLEvidenceNotFound'), 'Fails closed for non-addressable claim versions.');
check(service.includes('db.query(EvidenceRegistryModel)'), 'Uses canonical Evidence Registry rows.');
check(service.includes('EvidenceRegistryModel.workspace_id == workspace_id'), 'Pins Registry lookup to workspace.');
check(service.includes('EvidenceRegistryModel.canonical_evidence_id.in_(chunk)'), 'Uses stable canonical Registry IDs.');
check(service.includes('int(getattr(row, "workspace_id", 0) or 0) == workspace_id'), 'Rechecks Registry workspace in-process.');
check(service.includes('MAX_REFERENCE_CANDIDATES = 250'), 'Caps snapshot reference scan.');
check(service.includes('MAX_PROJECTED_RECORDS = 100'), 'Caps projected records.');
check(service.includes('REFERENCE_QUERY_CHUNK = 100'), 'Bounds Registry query chunks.');
check(service.includes('def _safe_denominators'), 'Applies an allowlist to source coverage denominator metadata.');
check(service.includes('def _finite_number'), 'Rejects malformed coverage ratios.');
check(service.includes('def _nonnegative_count'), 'Rejects invalid or negative counts.');

// Evidence semantics, privacy and fail-closed disclosure.
check(service.includes('INCLUDED_IN_OBSERVED_EVIDENCE_SCOPE'), 'Uses precise observed-scope relationship semantics.');
check(!service.includes('relationship_type="SUPPORTS"'), 'Does not invent a support relationship.');
check(!service.includes('relationship_type="DERIVES_FROM"'), 'Does not invent a derivation relationship.');
check(service.includes('NOT_ASSESSED'), 'Preserves not-assessed coverage/freshness state.');
check(service.includes('NOT_ESTABLISHED_BY_CANONICAL_REGISTRY_MODEL'), 'Does not invent supersession history.');
check(service.includes('full_reference_exposed": False'), 'Never returns full fingerprint.');
check(service.includes('raw_evidence_included": False'), 'Excludes raw evidence.');
check(service.includes('external_access_enabled": False'), 'Keeps external access disabled.');
check(service.includes('ptl_publication_created": False'), 'Does not create a publication.');
check(service.includes('CANONICAL_UCS_SNAPSHOT'), 'Retains canonical UCS authority for coverage context.');
check(service.includes('not_claim_declared_scope": True'), 'Does not relabel observed period as claim scope.');
check(service.includes('NOT_JOINED_IN_THIS_PROJECTION'), 'Does not claim unresolved Provider Source Context was joined.');
check(service.includes('provider_source_context_detail'), 'Labels provider-source-context limitation.');

// API boundary, exports and workspace-only authorization.
check(route.includes('@router.get("/public-claims/{claim_id}/versions/{version_number}/evidence-transparency")'), 'Registers the exact GET endpoint.');
check(route.includes('Depends(require_route_policy("ptl.public_claims.evidence_transparency.read"))'), 'Protects evidence-transparency endpoint with its explicit PTL route policy.');
check(route.includes('except PTLEvidenceNotFound'), 'Maps inaccessible claims to not-found.');
check(route.includes('except PTLEvidenceSourceUnavailable'), 'Maps missing upstream snapshots to safe source-unavailable response.');
check(exportsFile.includes('get_public_claim_evidence_transparency'), 'Exports PTL-03 service.');
check(api.includes('getPTLClaimEvidenceTransparency'), 'Defines typed PTL-03 API client.');
check(api.includes('/evidence-transparency'), 'Uses the workspace PTL evidence-transparency route.');
check(api.includes('cache: "no-store"'), 'Disables client cache for canonical evidence projection.');

// UI projection and disclosure constraints.
check(page.includes('EvidenceTransparencyProvenanceWorkspace'), 'Uses the PTL-03 workspace component.');
check(!page.includes('WorkspaceV2Placeholder'), 'Removes PTL-03 placeholder.');
check(component.includes('listPTLPublicClaims'), 'Selects from canonical public claim directory.');
check(component.includes('getPTLClaimEvidenceTransparency'), 'Loads exact claim-version evidence projection.');
check(component.includes('pageSize: 50'), 'Bounds claim directory page size.');
check(component.includes('Load more claim versions'), 'Supports pagination for eligible claims.');
check(component.includes('workspace-internal Level 1 summary preview') || component.includes('workspace-internal Level 1'), 'Clearly marks the workspace-internal preview.');
check(component.includes('does not expose raw evidence'), 'States raw evidence disclosure boundary.');
check(component.includes('not the full declared claim scope'), 'Displays observed-scope limitation.');
check(component.includes('does not establish that evidence is absent'), 'Does not treat unresolved Registry references as no evidence.');
check(component.includes('do not establish truth, completeness or issuer authenticity'), 'Explains integrity semantics.');
check(component.includes('Level 2 authorized evidence inspection'), 'Keeps authorized inspection disabled.');
check(landing.includes('Available: workspace-internal evidence summary preview'), 'Activates only the internal preview entry.');

// Bounded PTL-03 layout: claim picker and registry records scroll independently.
check(component.includes('aria-label="Eligible claim versions list"'), 'Makes the eligible-claim picker an accessible scroll region.');
check(component.includes('xl:max-h-[calc(200vh-44rem)]'), 'Doubles the eligible-claim list height on desktop.');
check(component.includes('sticky top-0 z-10 flex justify-between'), 'Keeps claim-list count metadata sticky while scrolling.');
check(component.includes('max-h-[140vh] min-h-[440px] space-y-3 overflow-y-auto'), 'Doubles the evidence provenance register height independently.');
check(component.includes('aria-label="Evidence provenance and integrity records"'), 'Names the evidence-record scroll region for assistive technology.');
check(component.includes('sticky top-0 z-10 -mx-1 -mt-1 flex items-center justify-between'), 'Keeps the evidence-register heading sticky inside its scroll region.');
check(component.includes('min-h-[18rem] max-h-72 overflow-y-auto'), 'Doubles the observed evidence-type collection height.');

// Progressive disclosure retains summaries while allowing details to be expanded.
check((component.match(/<details/g) ?? []).length >= 2, 'Uses native disclosure elements for sections and individual evidence records.');
check((component.match(/<summary/g) ?? []).length >= 2, 'Provides native keyboard-accessible disclosure summaries.');
check(component.includes('collapsible') && component.includes('defaultOpen={false}'), 'Makes non-critical evidence sections collapsed by default.');
check(component.includes('details withheld until expanded'), 'Keeps the evidence register disclosure summary explicit.');
check(component.includes('Disclosure boundaries and limitations'), 'Preserves disclosure-boundary content inside an expandable section.');
check(component.includes('No eligible canonical Registry records could be projected'), 'Preserves the no-records limitation message.');

console.log(`Public Trust Layer PTL-03 evidence transparency regression: PASS (${assertions} assertions)`);
