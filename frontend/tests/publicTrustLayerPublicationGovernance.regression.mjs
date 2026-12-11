import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const repoRoot = path.resolve(frontendRoot, "..");

function read(relativePath) {
  const fullPath = path.join(repoRoot, relativePath);
  assert.ok(fs.existsSync(fullPath), `Expected source file: ${relativePath}`);
  return fs.readFileSync(fullPath, "utf8");
}

function check(label, condition) {
  assert.ok(condition, label);
  console.log(`PASS | ${label}`);
}

const api = read("frontend/src/lib/public-trust-layer-api.ts");
const workspace = read("frontend/src/components/public-trust-layer/PublicationGovernanceWorkspace.tsx");
const recipientRoute = read("backend/app/api/routes/ptl_recipient_access_v2.py");
const governanceRoute = read("backend/app/api/routes/ptl_governance_v2.py");
const page = read("frontend/src/app/workspace/[workspaceId]/public-trust-layer/publication-sharing-disclosure-governance/page.tsx");
const homePage = read("frontend/src/app/workspace/[workspaceId]/public-trust-layer/page.tsx");
const homeContent = read("frontend/src/components/public-trust-layer/PublicTrustLayerHomeContent.tsx");

check("Typed API exposes publication governance register and detail", api.includes("listPTLGovernancePublications") && api.includes("getPTLPublicationGovernance"));
check("Typed API exposes disclosure snapshot, approval and publication operations", api.includes("createPTLDisclosureSnapshot") && api.includes("recordPTLPublicationApproval") && api.includes("publishPTLPublication"));
check("Typed API exposes revision, recipient grant and revocation operations", api.includes("createPTLPublicationRevision") && api.includes("issuePTLRecipientGrant") && api.includes("revokePTLRecipientGrant"));
check("Audience and purpose policy options are explicit in the governance workspace", workspace.includes("const AUDIENCES") && workspace.includes("const PURPOSES"));
check("Workspace requires the exact disclosure snapshot for review and approval", workspace.includes("selectedDisclosureId") && workspace.includes("disclosure_snapshot_id"));
check("Two independent approval stages are represented", workspace.includes("INSTITUTIONAL_ATTESTATION") && workspace.includes("TTL_PUBLICATION_APPROVAL"));
check("Rejected approval can be revised and creates a new draft", workspace.includes('lifecycle === "APPROVAL"') && workspace.includes('approval.decision === "REJECTED"') && workspace.includes("Create revision draft"));
check("Non-public recipient delivery binds the opaque recipient registry reference", workspace.includes("X-PTL-Recipient-Reference") && workspace.includes("Recipient reference to deliver separately"));
check("Governance workspace exposes revision, suspension, withdrawal and revalidation", workspace.includes("createPTLPublicationRevision") && workspace.includes('"suspend"') && workspace.includes('"withdraw"') && workspace.includes('"revalidation-result"'));
check("Recipient grant token is shown once and delivered through a header, not a URL", workspace.includes("X-PTL-Recipient-Token") && workspace.includes("token shown once") && !workspace.includes("recipient_token=") && !workspace.includes("?token="));
check("Recipient API requires token header and supports opaque recipient reference binding", recipientRoute.includes('alias="X-PTL-Recipient-Token"') && recipientRoute.includes('alias="X-PTL-Recipient-Reference"') && !recipientRoute.includes("Query("));
check("Recipient response sets private no-store and noindex protections", recipientRoute.includes("private, no-store") && recipientRoute.includes("X-Robots-Tag") && recipientRoute.includes("no-referrer"));
check("Governance routes bind separate approve and publish actions to canonical route policies", governanceRoute.includes('require_route_policy("ptl.governance.publications.approve")') && governanceRoute.includes('require_route_policy("ptl.governance.publications.publish")') && governanceRoute.includes("access.user_id"));
check("Recipient disclosure scope warns about identity-only projection and artifact exclusion", workspace.includes("current source snapshot materializes identity only") && workspace.includes("PTL-07 report artifacts remain internal previews"));
check("All 47 internal PTL routes are policy-bound; shared IDs are limited to equivalent public-verification operations", (() => { const inventory = JSON.parse(read("backend/app/services/authorization_v2/route_policy_inventory.json")); const rows = inventory.routes.filter((row) => ["app.api.routes.public_trust_layer_v2", "app.api.routes.ptl_governance_v2"].includes(row.module)); const groups = new Map(); for (const row of rows) { if (!row.policy_id || row.coverage_status !== "v2_route_policy_registry" || !row.route_id) return false; const group = groups.get(row.policy_id) ?? []; group.push(row); groups.set(row.policy_id, group); } const duplicates = [...groups.entries()].filter(([, group]) => group.length > 1); const expected = new Set(["POST|post_ptl_artifact_public_verification", "DELETE|delete_ptl_artifact_public_verification"]); const shared = duplicates[0]; return rows.length === 47 && new Set(rows.map((row) => row.route_id)).size === 47 && groups.size === 46 && duplicates.length === 1 && shared[0] === "ptl.artifacts.public_verification.manage" && shared[1].length === 2 && [...expected].every((key) => shared[1].some((row) => `${row.method}|${row.endpoint}` === key)) && new Set(shared[1].map((row) => JSON.stringify([row.required_domain, row.minimum_level, row.elevated_action ?? null, row.scope_kind ?? "workspace"]))).size === 1; })());
check("Public recipient route is IP-rate-limited without using query-string bearer material", recipientRoute.includes('@limiter.limit("60/minute")') && recipientRoute.includes("X-PTL-Recipient-Token") && !recipientRoute.includes("Query("));
check("Successful recipient access events are typed and visible in governance", api.includes("PTLRecipientAccessEvent") && api.includes("recipient_access_events: PTLRecipientAccessEvent[]") && workspace.includes("Successful recipient access register"));
check("Governance page mounts the dedicated workspace component", page.includes("PublicationGovernanceWorkspace"));
check("Public Trust Layer home route mounts its content component and exposes publication sharing governance", homePage.includes("PublicTrustLayerHomeContent") && homeContent.includes("publication-sharing-disclosure-governance") && homeContent.includes("Publication, Sharing & Disclosure Governance"));
check("PTL-07 report artifacts remain internal previews and are not granted by governance", workspace.includes("PTL-07 report artifacts remain internal previews") && workspace.includes("does not publish or grant access to their file bytes"));

console.log("Public Trust Layer PTL-08/09 Publication, Sharing, Disclosure & Security regression: PASS (20 checks)");
