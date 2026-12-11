import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const routePath = path.join(root, "src/app/workspace/[workspaceId]/document-records/page.tsx");
const helperPath = path.join(root, "src/components/evidence-registry/evidenceRegistryPageState.ts");
const bannerPath = path.join(root, "src/components/WorkspacePageStateBanner.tsx");
const accessPath = path.join(root, "src/lib/workspace-access-messaging.ts");
const apiPath = path.join(root, "src/lib/api.ts");
const layoutPath = path.join(root, "src/app/workspace/[workspaceId]/document-records/layout.tsx");
const backendRoutePath = path.join(root, "../backend/app/api/routes/evidence_registry_v2.py");
const backendGuardPath = path.join(root, "../backend/app/api/evidence_registry_entitlement.py");
const backendRlsPath = path.join(root, "../backend/app/api/workspace_rls_scope.py");
const backendAuthorizationPath = path.join(root, "../backend/app/api/authorization_v2_deps.py");
const read = (file) => fs.readFileSync(file, "utf8");
const route = read(routePath);
const helper = read(helperPath);
const banner = read(bannerPath);
const access = read(accessPath);
const api = read(apiPath);
const layout = read(layoutPath);
const backendRoute = read(backendRoutePath);
const backendGuard = read(backendGuardPath);
const backendRls = read(backendRlsPath);
const backendAuthorization = read(backendAuthorizationPath);
let assertions = 0;
function check(value, message) { assert.ok(value, message); assertions += 1; }
function compile(source, fileName) {
  const result = ts.transpileModule(source, {
    fileName,
    reportDiagnostics: true,
    compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, strict: true },
  });
  const errors = (result.diagnostics ?? []).filter((item) => item.category === ts.DiagnosticCategory.Error);
  assert.equal(errors.length, 0, `${fileName} transpiles without TypeScript syntax diagnostics`);
  assertions += 1;
  return result.outputText;
}

compile(route, "document-records-page.tsx");
compile(helper, "evidenceRegistryPageState.ts");
compile(banner, "WorkspacePageStateBanner.tsx");
compile(access, "workspace-access-messaging.ts");

const accessModule = { exports: {} };
vm.runInNewContext(compile(access, "workspace-access-messaging.ts"), {
  module: accessModule,
  exports: accessModule.exports,
}, { timeout: 1000 });
const helperModule = { exports: {} };
vm.runInNewContext(compile(helper, "evidenceRegistryPageState.ts"), {
  module: helperModule,
  exports: helperModule.exports,
  require: (id) => id === "@/lib/workspace-access-messaging" ? accessModule.exports : (() => { throw new Error(`Unexpected dependency ${id}`); })(),
}, { timeout: 1000 });
const classify = helperModule.exports.resolveEvidenceRegistryPageFailure;
check(typeof classify === "function", "Document Records uses the shared Evidence Registry failure classifier");
check(classify({status:403,payload:{code:"workspace_domain_access_denied",domain:"evidence_registry",required_level:"read_only",actual_level:"no_access"}}).kind === "authorization", "structured workspace-domain denial remains authorization state");
check(classify({status:403,payload:{code:"workspace_entitlement_denied",entitlement_key:"feature.evidence.registry.core"}}).kind === "plan", "only explicit core registry entitlement denial becomes plan state");
check(classify({status:403,payload:{code:"workspace_entitlement_denied",entitlement_key:"feature.evidence.registry.page.document_records.access"}}).kind === "neutral", "page-level entitlement denial is not reclassified as core registry plan denial");
check(classify({status:403,payload:{code:"workspace_entitlement_denied",entitlement_key:"feature.evidence.registry.lineage.advanced"}}).kind === "neutral", "advanced lineage entitlement denial remains separate");
check(classify({status:503,payload:{code:"evidence_registry_resource_mapping_unvalidated"}}).kind === "configuration", "unvalidated resource mapping remains neutral configuration state");
check(classify({status:503,payload:{code:"entitlements_v2_disabled"}}).kind === "neutral", "inactive rollout remains neutral");
for (const status of [500,502,503,504]) check(classify({status,payload:{code:"temporary_registry_failure"}}).kind === "service", `HTTP ${status} is recognized as transient service failure`);
check(classify(new TypeError("Failed to fetch")).kind === "service", "fetch transport failure is service failure");
check(classify({status:404,payload:{detail:"Not found"}}).kind === "neutral", "unclassified 404 remains neutral");
check(classify({status:429,payload:{code:"quota_limit_reached"}}).kind === "neutral", "unknown quota response is not inferred as a usage-limit decision");
check(classify({status:403,payload:{code:"unknown_forbidden"}}).kind === "neutral", "unstructured forbidden response remains neutral");

// Document Records is a classification/summary view. The source exposes a summary GET,
// not document-artifact category counts or a separate document page endpoint.
check(route.includes("api.getV2EvidenceRegistrySummary(requestedWorkspaceId)"), "page continues using the existing workspace registry summary GET");
check((route.match(/getV2EvidenceRegistrySummary\(/g) ?? []).length === 1, "exactly one existing summary operation is used");
check(route.includes("export interface V2EvidenceRegistrySummary") === false, "route does not duplicate API response type declarations");
check(api.includes("export interface V2EvidenceRegistrySummary"), "API client remains the canonical summary type source");
check(api.includes("total_records: number;"), "summary API contract exposes canonical total record count");
check(api.includes("evidence_type_counts: Record<string, number>;"), "summary API contract exposes canonical evidence type counts");
check(route.includes("visibleSummary.total_records"), "displayed total comes from the verified summary contract");
check(route.includes("visibleSummary.evidence_type_counts"), "evidence type chips are derived from the verified canonical summary");
check(route.includes("count.toLocaleString()"), "canonical evidence type chips display their actual summary count");
check(route.includes("Document categories are artifact classifications, not canonical evidence types."), "artifact/document taxonomy remains separate from canonical evidence types");
check(route.includes("does not return document-artifact rows or category-specific counts"), "UI explicitly avoids implying unsupported category rows or counts");
for (const label of ["Statements", "Trade Reports", "Confirmations", "Contracts", "Images", "OCR"]) {
  check(route.includes(`label: "${label}"`), `existing ${label} artifact category remains available`);
}
check(route.includes('"STATEMENTS"') && route.includes('"TRADE_REPORTS"') && route.includes('"CONFIRMATIONS"') && route.includes('"CONTRACTS"') && route.includes('"IMAGES"') && route.includes('"OCR"'), "all six document artifact tab keys remain intact");
check(!route.includes('>0</span>'), "hard-coded zero tab badges are removed");
check(!route.includes('>0 records</div>'), "hard-coded zero records label is removed");
check(!route.includes("getV2EvidenceRegistryPage("), "Document Records does not invent a records-page query for document artifacts");
check(!route.includes("searchV2EvidenceRegistry("), "Document Records does not repurpose generic search as document artifact retrieval");

// Workspace scope, response contract and stale request protections.
check(route.includes("type SummaryScope"), "summary snapshot records its workspace scope");
check(route.includes("summaryScope?.workspaceId === requestedWorkspaceId"), "snapshot retention requires the same requested workspace");
check(route.includes("value.workspace_id !== requestedWorkspaceId"), "response is rejected if its workspace ID differs from the requested workspace");
check(route.includes("!Number.isFinite(value.total_records)"), "invalid total-record values are rejected");
check(route.includes("Array.isArray(value.evidence_type_counts)"), "summary evidence-type counts must be a record, not an array");
check(route.includes("Object.values(value.evidence_type_counts).every"), "all evidence-type counts must be finite and non-negative");
check(route.includes("const requestSequenceRef = useRef(0);"), "summary requests use a monotonic request sequence");
check(route.includes("if (requestId !== requestSequenceRef.current) return;"), "stale response is ignored before state mutation");
check(route.includes("requestSequenceRef.current += 1;"), "workspace changes and unmount invalidate pending reads");
check(route.includes("summaryScope?.workspaceId === workspaceId"), "visible snapshot must match URL workspace");
check(route.includes("summaryFailureScope?.workspaceId === workspaceId"), "failure notice must match URL workspace");
check(route.includes('failure.kind !== "service" || !sameWorkspaceSnapshot'), "only same-workspace service failures may retain the summary snapshot");
check(route.includes('visibleSummaryFailure?.kind === "service"'), "retained snapshot label is limited to a service failure");
check(route.includes("Showing the last successfully retrieved registry summary for this workspace"), "retained summary is explicitly labelled");
check(route.includes("setSummary(null);"), "non-retainable failures clear the summary snapshot");
check(route.includes("setSummaryScope(null);"), "cleared summary also clears its verified scope");
check(route.includes("setSummaryFailureScope({ workspaceId: requestedWorkspaceId })"), "failure state is tagged to the requested workspace");
check(route.includes("if (!validWorkspaceId)"), "invalid workspace IDs are rejected before data retrieval");
check(route.includes("Number.isSafeInteger(workspaceId) && workspaceId > 0"), "workspace ID must be a positive safe integer");
check(route.includes('onRetry={() => {'), "service banner has a retry dispatcher");
check(route.includes("void loadSummary(workspaceId)"), "retry repeats only the exact same workspace summary GET");
check(route.includes("if (!loading) void loadSummary(workspaceId);"), "retry is guarded against concurrent summary reads");
check(route.includes("disabled={loading || !validWorkspaceId}"), "manual refresh is disabled during load or invalid workspace context");

// Correct presentation: no false empty/zero category states while a summary is unverified.
check(route.includes('state={{ state: "authorization_restricted" }}'), "authorization failure uses shared authorization presentation");
check(route.includes('state={{ state: "plan_unavailable" }}'), "explicit core entitlement failure uses shared plan presentation");
check(route.includes('state: "service_unavailable"'), "recognized transient service failure uses shared service presentation");
check(route.includes("Registry response not verified"), "configuration/unclassified failures use neutral notice");
check(route.includes("The workspace registry summary has not been verified."), "unverified initial read is not shown as a genuine empty registry");
check(route.includes("Retrieving the verified workspace registry summary"), "initial load is described as loading, not zero records");
check(route.includes("No canonical evidence types are currently registered in this workspace."), "empty canonical evidence type state requires a verified successful summary");
check(route.includes("visibleSummary && Object.keys(visibleSummary.evidence_type_counts).length === 0"), "verified empty-state condition depends on a current snapshot");
check(route.includes("visibleSummary.total_records === 0"), "empty evidence-type message is used only when the verified total is also zero");
check(route.includes("aria-live=\"polite\""), "neutral and summary content state updates are accessible");
check(!route.includes("Document Registry unavailable"), "legacy generic red failure panel is removed");
check(!route.includes("setError("), "legacy string-only error state is removed");

// Existing page entitlement, backend access, core entitlement and RLS controls stay authoritative.
check(layout.includes('feature.evidence.registry.page.document_records.access'), "Document Records page entitlement key remains exact");
check(layout.includes("EntitlementPageGate"), "existing page gate remains authoritative");
check(backendRoute.includes('require_v2_domain_access("evidence_registry", "read_only")'), "backend registry read requires workspace domain access");
check(backendRoute.includes("Depends(require_registry_core_access)"), "backend registry read independently requires core registry entitlement");
check(backendRoute.includes("@with_workspace_rls_context"), "backend registry routes retain workspace RLS context");
check(backendGuard.includes('REGISTRY_CORE_ENTITLEMENT = "feature.evidence.registry.core"'), "plan classification remains tied to exact backend core entitlement");
check(backendRls.includes("verified_workspace_rls_scope"), "workspace RLS scope remains verified");
check(backendAuthorization.includes("require_v2_domain_access"), "Authorization V2 remains authoritative");
check(!api.includes("feature.evidence.registry.core"), "no duplicate frontend core entitlement decision is introduced");

console.log(`Evidence Registry Document Records page-state regression: PASS (${assertions} assertions)`);
