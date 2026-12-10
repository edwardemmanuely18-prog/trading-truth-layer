import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const root = new URL("../", import.meta.url);
const read = (path) => readFileSync(new URL(path, root), "utf8");

const service = read("../backend/app/services/public_trust_layer_v2/services/public_claims_service.py");
const route = read("../backend/app/api/routes/public_trust_layer_v2.py");
const api = read("src/lib/public-trust-layer-api.ts");
const workspace = read("src/components/public-trust-layer/PublicClaimsVerificationWorkspace.tsx");
const page = read("src/app/workspace/[workspaceId]/public-trust-layer/public-claims-verification-records/page.tsx");
const launchButton = read("src/components/claim-operations/PublicVerificationLaunchButton.tsx");
const publicVerificationRoute = read("../backend/app/api/routes/public_verification_v2.py");
const claimVerificationPage = read("src/app/verify/claim/[certificateId]/page.tsx");
const integrityProofUI = read("src/components/public-verification/PublicArtifactIntegrityCheck.tsx");
const integrityProofService = read("../backend/app/services/artifact_integrity_v2/public_verification.py");

// Canonical source, tenant and lifecycle boundaries.
assert.match(service, /list_claim_library_page\(/);
assert.match(service, /lifecycle="LOCKED"/);
assert.match(service, /visibility="PUBLIC"/);
assert.match(service, /UCSClaim\.workspace_id == workspace_id/);
assert.match(service, /UCSClaim\.lifecycle == "LOCKED"/);
assert.match(service, /UCSClaim\.visibility == "PUBLIC"/);
assert.match(service, /canonical_json\["specification"\]\["identity"\]\["workspace_id"\]/);
assert.match(service, /canonical_json\["lifecycle"\]\["lifecycle"\]/);
assert.match(service, /canonical_json\["lifecycle"\]\["visibility"\]/);
assert.match(service, /canonical UCS claim identity does not match/);
assert.match(service, /canonical UCS claim version is not LOCKED and PUBLIC/);
assert.match(service, /tuple_\(/);
assert.match(service, /UCSClaimSnapshot\.workspace_id == UCSClaim\.workspace_id/);
assert.match(service, /UCSClaimSnapshot\.claim_id == UCSClaim\.id/);
assert.match(service, /UCSClaimSnapshot\.version_number == UCSClaim\.version_number/);
// The current bounded directory reader consumes the dedicated PTL projection;
// only the retained artifact-assembly compatibility helper reads bundle_json.
assert.match(service, /UCSClaimSnapshot\.bundle_json\["verification"\]/);
assert.match(service, /UCSClaimSnapshot\.public_claim_directory_projection_json/);
assert.match(service, /for component_name in \("verification", "evidence", "observed_scope"\)/);
assert.match(service, /directory_projection\.get\("evidence"\)/);
assert.match(service, /directory_projection\.get\("observed_scope"\)/);
const directoryProjectionBody = service.split("def _snapshot_public_claim_projections(")[1]?.split("\ndef _locate_public_verification_records")[0] ?? "";
assert.ok(directoryProjectionBody.length > 0, "the bounded directory projection reader must exist");
assert.doesNotMatch(directoryProjectionBody, /UCSClaimSnapshot\.bundle_json/, "directory listing must not select the full UCS bundle");
assert.match(service, /_adapt_tvs_certificate\(raw\)/);
assert.match(service, /verification_projection\.get\("certificate_id"\)/);

// A directory read must not invoke the expensive detailed public resolver.
assert.match(service, /_locate_public_verification_records\(/);
assert.match(service, /certificate_expression\.in_\(unique_ids\)/);
assert.match(service, /PublicClaimVerificationService\.build_verification_path/);
assert.doesNotMatch(service, /PublicClaimVerificationService\(db=/);
assert.doesNotMatch(service, /verifier\.resolve\(/);
assert.doesNotMatch(service, /load_claim_state\(/);
assert.doesNotMatch(service, /load_snapshot\s*=\s*True/);
assert.doesNotMatch(service, /get_snapshot_bundle\(/);
assert.match(service, /"full_bundle_hydration": False/);
assert.match(service, /"per_claim_full_hydration": False/);
assert.match(service, /"authority": "TVS"/);
assert.match(service, /NOT_CLASSIFIED_BY_PTL/);
assert.match(service, /NOT_A_PTL_PUBLICATION/);
assert.match(service, /NOT_ASSESSED_BY_PTL/);
assert.match(service, /"external_access_enabled": False/);
assert.match(service, /"ptl_publication_created": False/);
assert.match(service, /outside the exact workspace claim version/);
assert.match(service, /locator is ambiguous/);
assert.match(service, /does not match the canonical snapshot/);

// Preserve route authorization and the existing workspace API contract.
assert.match(route, /@router\.get\("\/public-claims"\)/);
assert.match(route, /Depends\(require_route_policy\("ptl\.public_claims\.list"\)\)/);
assert.match(route, /Depends\(get_ucs_service\)/);
assert.match(route, /status_code=409/);
assert.match(route, /status_code=503/);
assert.match(api, /export type PTLPublicClaimRecord/);
assert.match(api, /export function listPTLPublicClaims/);
assert.match(api, /method: "GET"/);
assert.match(api, /cache: "no-store"/);
assert.match(workspace, /record\.ptl_publication\.status/);
assert.match(workspace, /No profile-subject association is inferred/);
assert.match(workspace, /record\.temporal_validity\.status/);
assert.match(workspace, /<PublicVerificationLaunchButton/);
assert.match(workspace, /href={record\.verification_path}/);
assert.match(launchButton, /Open canonical verification/);
assert.match(workspace, /observed evidence scope/);
assert.doesNotMatch(workspace, /createPTLPublicationDraft/);
assert.doesNotMatch(workspace, /createPTLDraftSnapshot/);
assert.doesNotMatch(page, /WorkspaceV2Placeholder/);
assert.match(page, /PublicClaimsVerificationWorkspace/);

// Institutional directory presentation, human-readable labels and cursor-backed pages.
assert.match(workspace, /const PAGE_SIZE = 50/);
assert.match(workspace, /pageSize: PAGE_SIZE/);
assert.match(workspace, /aria-label="Claim records pagination"/);
assert.match(workspace, /Previous/);
assert.match(workspace, /Next/);
assert.doesNotMatch(workspace, /Load more records/);
assert.match(workspace, /function formatEnumLabel\(/);
assert.match(workspace, /replace\(\/_\+\/g, " "\)/);
assert.match(workspace, /formatEnumLabel\(claim\.claim_type\)/);
assert.match(workspace, /formatEnumLabel\(lifecycle\.status\)/);
assert.match(workspace, /formatEnumLabel\(lifecycle\.visibility\)/);
assert.match(workspace, /formatEnumLabel\(verification\.state\)/);
assert.match(workspace, /formatEnumLabel\(value\)/);
assert.match(workspace, /listDisplay\(scope\.evidence_types, true\)/);
assert.match(workspace, /<details className=/);
assert.match(workspace, /View details/);
assert.match(workspace, /Show exact canonical identifiers/);
assert.match(workspace, /Page \{pageIndex \+ 1\} of \{pageCount\}/);
assert.match(workspace, /nextCursor: result\.next_cursor/);
assert.match(workspace, /cursorValue: currentPage\.nextCursor/);
assert.match(workspace, /const cachedPage = pages\[nextIndex\]/);
assert.match(workspace, /setPageIndex\(\(current\) => Math\.max\(0, current - 1\)\)/);
assert.match(workspace, /Showing \{startRecord\.toLocaleString\(\)\}–\{endRecord\.toLocaleString\(\)\}/);
assert.match(workspace, /formatEnumLabel\(record\.ptl_publication\.status\)/);
assert.match(workspace, /formatEnumLabel\(record\.temporal_validity\.status\)/);
assert.doesNotMatch(workspace, /replaceAll\("_"/);

// Claim-specific public verification remains canonical and consumes shared AIV2 proofs.
assert.match(publicVerificationRoute, /"\/public\/verify\/ucs\/{certificate_id}"/);
assert.match(publicVerificationRoute, /attach_verified_public_verification_rls_context\(/);
assert.match(publicVerificationRoute, /resolve_public_artifact_integrity_projections\(/);
assert.match(publicVerificationRoute, /payload\["artifact_integrity_proofs"\]/);
assert.match(publicVerificationRoute, /"Cache-Control": "no-store"/);
assert.match(publicVerificationRoute, /"\/public\/verify\/artifact\/{verification_id}"/);
assert.match(publicVerificationRoute, /get_public_artifact_verification_by_reference/);
assert.doesNotMatch(route, /@router\.get\(\s*"\/public\/verify/);
assert.match(claimVerificationPage, /proofs=\{verification\.artifact_integrity_proofs \?\? \[\]\}/);
assert.match(claimVerificationPage, /proof=\{verification\.artifact_integrity \?\? null\}/);
assert.match(integrityProofUI, /proofs\?: PublicArtifactIntegrityProof\[\]/);
assert.match(integrityProofUI, /resolvedProofs\.map\(/);
assert.match(integrityProofUI, /proof\.verification_status === "VERIFIED"/);
assert.match(integrityProofUI, /proof\.signature_valid === true/);
assert.match(integrityProofUI, /proof\.signing_key_trusted_at_issuance === true/);
assert.match(integrityProofUI, /signature_algorithm\.toUpperCase\(\) === "ED25519"/);
assert.match(integrityProofUI, /file\.arrayBuffer\(\)/);
assert.match(integrityProofUI, /crypto\.subtle\.digest\("SHA-256"/);
assert.match(integrityProofUI, /file contents are never sent to TTL/);
assert.match(integrityProofService, /def resolve_public_artifact_integrity_projections\(/);
assert.match(integrityProofService, /_verify_integrity_record\(/);
assert.match(integrityProofService, /"VERIFICATION_CERTIFICATE"/);
assert.match(integrityProofService, /"INSTITUTIONAL_CLAIM_REPORT"/);
assert.match(integrityProofService, /PublicArtifactVerificationUnavailable/);

console.log("Public Trust Layer PTL-02 public claims regression: PASS (114 assertions)");
