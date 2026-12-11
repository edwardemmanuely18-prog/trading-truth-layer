import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");
const api = read("src/lib/public-trust-layer-api.ts");
const component = read("src/components/public-trust-layer/InvestigationDisclosureHandoffsWorkspace.tsx");
const route = read("src/app/workspace/[workspaceId]/public-trust-layer/investigation-disclosure-handoffs/page.tsx");
const home = read("src/app/workspace/[workspaceId]/public-trust-layer/page.tsx");
const backend = fs.readFileSync(path.resolve(root, "../backend/app/api/routes/public_trust_layer_v2.py"), "utf8");
const service = fs.readFileSync(path.resolve(root, "../backend/app/services/public_trust_layer_v2/services/investigation_disclosure_handoff_service.py"), "utf8");
const routePolicyInventory = JSON.parse(fs.readFileSync(path.resolve(root, "../backend/app/services/authorization_v2/route_policy_inventory.json"), "utf8"));

let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

check(api.includes("export type PTLIISHandoffListItem"), "handoff list response type exists");
check(api.includes("export type PTLIISHandoffDetail"), "handoff detail response type exists");
check(api.includes("function listPTLIISHandoffs"), "bounded handoff inbox API exists");
check(api.includes("function getPTLIISHandoff"), "exact handoff detail API exists");
check(api.includes("cache: \"no-store\""), "handoff reads disable browser caching");
check(api.includes("encodeURIComponent(handoffId)"), "handoff reference is path encoded");
check(component.includes("listPTLIISHandoffs"), "workspace loads handoff inbox");
check(component.includes("getPTLIISHandoff"), "workspace loads exact redacted handoff detail");
check(component.includes("WorkspaceRequestFailureNotice"), "workspace has request-failure presentation");
check(component.includes('areaLabel="IIS disclosure handoff review inbox"'), "inbox error notice includes its required area label");
check(component.includes('areaLabel="IIS disclosure handoff detail"'), "detail error notice includes its required area label");
check(component.includes("PUBLIC_TRUST_LAYER:PUBLISH"), "separate elevated permission is explained");
check(component.includes("Not published"), "not-published boundary is visible");
check(component.includes("public_url_created"), "no-public-url invariant is surfaced");
check(component.includes("approval.approved_count"), "two-person approval count is displayed");
check(component.includes("projection.source_lineage"), "safe lineage projection is displayed");
check(component.includes("projection.sections"), "redacted report sections are displayed");
check(component.includes("detail.integrity"), "integrity checks are displayed");
check(api.includes("EXPIRED_BEFORE_PTL_REVIEW"), "expired handoffs are a distinct state");
check(api.includes("BLOCKED_INTEGRITY_NOT_ESTABLISHED"), "blocked handoffs remain a distinct state");
check(!/onClick=\{[^}]*publish/i.test(component), "no publish click action is present");
check(!/onClick=\{[^}]*approve/i.test(component), "no approval click action is present");
check(!/onClick=\{[^}]*revoke/i.test(component), "no revoke click action is present");
check(!/window\.open|location\.href|public_url\s*=/i.test(component), "no external route or public URL is constructed");
check(route.includes("InvestigationDisclosureHandoffsWorkspace"), "dedicated Next.js page mounts the workspace");
check(route.includes("Navbar"), "page uses the shared workspace navigation");
check(home.includes("/investigation-disclosure-handoffs"), "PTL landing page links to the new review inbox");
check(home.includes("elevated read-only PTL review inbox"), "landing page identifies the elevated review gate");
check(backend.includes('require_route_policy("ptl.iis_handoffs.list")') && backend.includes('require_route_policy("ptl.iis_handoffs.read")'), "both IIS handoff routes bind to explicit route policies");
check(backend.includes('@router.get("/investigation-disclosure-handoffs")'), "backend inbox route is GET-only");
check(backend.includes('@router.get("/investigation-disclosure-handoffs/{handoff_id}")'), "backend detail route is GET-only");
check(backend.includes('Depends(require_route_policy("ptl.iis_handoffs.list"))') && backend.includes('Depends(require_route_policy("ptl.iis_handoffs.read"))'), "routes require their explicit PTL route policies");
check(["ptl.iis_handoffs.list", "ptl.iis_handoffs.read"].every((policyId) => routePolicyInventory.routes.some((item) => item.policy_id === policyId && item.elevated_action === "publish")), "route policy inventory retains elevated publish requirements");
check(service.includes("PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW"), "accepted handoff remains pending independent PTL review");
check(service.includes('"publication_state": "NOT_PUBLISHED"'), "service explicitly returns not-published state");
check(service.includes('"public_url_created": False'), "service explicitly denies a public URL");
check(service.includes("verify_event_chain"), "service verifies canonical IIS distribution event chain");
check(service.includes("grant_approval_manifest_sha256"), "service verifies approval manifest hash");
check(service.includes("source_document_sha256"), "service verifies immutable source document hash");
check(service.includes("case_event_joined_id"), "service binds exact case audit event");
check(service.includes("WHERE workspace_id = :workspace_id"), "IIS source queries are workspace scoped");
check(!/\b(?:INSERT|UPDATE|DELETE|CREATE|ALTER|DROP)\s+(?:INTO|TABLE|SET|FROM)?\s/i.test(service), "IIS integration service contains no database writes or DDL");

console.log(`Public Trust Layer PTL-06 IIS disclosure handoff regression: PASS (${assertions} assertions)`);
