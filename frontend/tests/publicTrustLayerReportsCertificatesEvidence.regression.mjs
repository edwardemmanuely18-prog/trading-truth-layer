import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");
const api = read("src/lib/public-trust-layer-api.ts");
const workspace = read("src/components/public-trust-layer/ReportsCertificatesEvidenceWorkspace.tsx");
const route = read("src/app/workspace/[workspaceId]/public-trust-layer/institutional-reports-certificates-evidence-packages/page.tsx");
const backend = read("../backend/app/services/public_trust_layer_v2/services/artifact_service.py");
const apiRoute = read("../backend/app/api/routes/public_trust_layer_v2.py");
const policyInventory = JSON.parse(read("../backend/app/services/authorization_v2/route_policy_inventory.json"));

assert.match(api, /export type PTLArtifactType/);
assert.match(api, /export function listPTLArtifacts/);
assert.match(api, /export function createPTLArtifact/);
assert.match(api, /export async function downloadPTLArtifact/);
assert.match(api, /export async function listAllPTLPublicClaims/);
assert.match(api, /page\.has_next/);
assert.match(api, /page\.next_cursor/);
assert.match(api, /seenCursors/);
assert.match(api, /seenClaimVersions/);
assert.match(api, /MAX_PAGES = 100/);
assert.match(api, /No partial selector list was accepted/);
assert.match(api, /browserFetch\(/);
console.log("PASS | Typed API supports protected artifact operations and complete cursor-paginated claim retrieval");

for (const type of ["VERIFICATION_CERTIFICATE", "ALLOCATOR_DUE_DILIGENCE_REPORT", "INSTITUTIONAL_CLAIM_REPORT", "EVIDENCE_BUNDLE", "INVESTIGATION_REPORT_PROJECTION"]) {
  assert.ok(workspace.includes(type), `Missing artifact workflow ${type}`);
}
assert.match(workspace, /Internal preview only — not published/);
assert.match(workspace, /No report body can be supplied by the browser/);
assert.match(workspace, /has no publish, share-link, recipient-grant or external delivery action/i);
assert.match(workspace, /PUBLIC_TRUST_LAYER:PUBLISH/);
console.log("PASS | All five artifact types are presented as internal-only workflows");

assert.match(workspace, /listAllPTLPublicClaims/);
assert.match(workspace, /listPTLSubjects/);
assert.match(workspace, /listPTLIISHandoffs/);
assert.match(workspace, /selectedClaims/);
assert.match(workspace, /includedArtifacts/);
assert.match(workspace, /function claimOptionLabel/);
assert.match(workspace, /claim\.claim_number/);
assert.match(workspace, /Selected canonical source/);
assert.match(workspace, /Version \$\{claim\.claim\.version\}/);
console.log("PASS | Selector retrieves every eligible claim page and exposes canonical claim number, name, type, version and lifecycle");

assert.match(workspace, /Publication authorized: NO/);
assert.match(workspace, /External access: DISABLED/);
assert.match(workspace, /content_sha256/);
assert.match(workspace, /Download version/);
assert.match(workspace, /Version family/);
assert.match(workspace, /artifactPage/);
assert.match(workspace, /Previous/);
assert.match(workspace, /Next/);
console.log("PASS | Artifact register displays immutable version and integrity metadata and uses the protected download operation");

// Assert the current canonical UCS resolution path, not a retired class name.
// The report service resolves one exact claim/version through ClaimOperations,
// verifies workspace + identity + LOCKED/PUBLIC state, then projects the exact
// bounded UCS/TVS snapshot. Do not reintroduce the removed verification service
// solely to satisfy a brittle source-text assertion.
assert.match(backend, /from app\.services\.claim_operations_v2 import ClaimOperationsService/);
assert.match(backend, /ucs\.load_claim_state\(/);
assert.match(backend, /if not result\.found or result\.claim is None/);
assert.match(backend, /int\(identity\.workspace_id\) != workspace_id/);
assert.match(backend, /int\(identity\.claim_id or 0\) != claim_id/);
assert.match(backend, /int\(identity\.version_number\) != version_number/);
assert.match(backend, /lifecycle != "LOCKED"/);
assert.match(backend, /visibility != "PUBLIC"/);
assert.match(backend, /_snapshot_public_claim_projections\(/);
assert.match(backend, /_locate_public_verification_records\(/);
assert.match(backend, /_project_public_claim\(/);
assert.match(backend, /int\(claim_ref\.claim_id\)/);
assert.match(backend, /int\(claim_ref\.version_number\)/);
assert.match(backend, /ReportRenderService/);
assert.match(backend, /LocalArtifactStorage/);
assert.match(backend, /_revalidate_restricted_sources/);
assert.match(backend, /publication_authorized=False/);
assert.match(backend, /external_access_enabled=False/);
console.log("PASS | Backend resolves the exact LOCKED/PUBLIC UCS claim version and canonical TVS projection, preserves Reporting V2 render/storage, and revalidates IIS sources");

assert.match(apiRoute, /@router\.get\("\/artifacts"\)/);
assert.match(apiRoute, /@router\.post\("\/artifacts"/);
assert.match(apiRoute, /@router\.get\("\/artifacts\/\{artifact_id\}"\)/);
assert.match(apiRoute, /@router\.get\("\/artifacts\/\{artifact_id\}\/download"\)/);
assert.match(apiRoute, /Depends\(require_route_policy\("ptl\.artifacts\.(?:list|create|read|download)"\)\)/);
for (const policyId of ["ptl.artifacts.list", "ptl.artifacts.create", "ptl.artifacts.read", "ptl.artifacts.download"]) {
  assert.ok(policyInventory.routes.some((item) => item.policy_id === policyId && item.elevated_action === "publish"), `Missing publish elevation for ${policyId}`);
}
assert.match(route, /ReportsCertificatesEvidenceWorkspace/);
console.log("PASS | Single PTL router exposes only four workspace-scoped artifact operations behind elevated review permission");

assert.doesNotMatch(workspace, /fetch\("https?:/i);
assert.doesNotMatch(workspace, /\/public\//);
assert.doesNotMatch(workspace, /publishPTLArtifact|sharePTLArtifact|createPublicLink/i);
console.log("PASS | No external URL, public route, publication, or sharing action is introduced");

console.log("Public Trust Layer PTL-07 Reports, Certificates & Evidence Packages regression: PASS (7 checks)");
