import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const routePath = path.join(root, "src/app/workspace/[workspaceId]/evidence-explorer/[canonicalEvidenceId]/page.tsx");
const helperPath = path.join(root, "src/components/evidence-registry/evidenceRegistryPageState.ts");
const bannerPath = path.join(root, "src/components/WorkspacePageStateBanner.tsx");
const accessPath = path.join(root, "src/lib/workspace-access-messaging.ts");
const apiPath = path.join(root, "src/lib/api.ts");
const pageLayoutPath = path.join(root, "src/app/workspace/[workspaceId]/evidence-explorer/layout.tsx");
const backendRoutePath = path.join(root, "../backend/app/api/routes/evidence_registry_v2.py");
const backendGuardPath = path.join(root, "../backend/app/api/evidence_registry_entitlement.py");
const backendRlsPath = path.join(root, "../backend/app/api/workspace_rls_scope.py");
const backendAuthorizationPath = path.join(root, "../backend/app/api/authorization_v2_deps.py");
const route = fs.readFileSync(routePath, "utf8");
const helper = fs.readFileSync(helperPath, "utf8");
const banner = fs.readFileSync(bannerPath, "utf8");
const access = fs.readFileSync(accessPath, "utf8");
const api = fs.readFileSync(apiPath, "utf8");
const pageLayout = fs.readFileSync(pageLayoutPath, "utf8");
const backendRoute = fs.readFileSync(backendRoutePath, "utf8");
const backendGuard = fs.readFileSync(backendGuardPath, "utf8");
const backendRls = fs.readFileSync(backendRlsPath, "utf8");
const backendAuthorization = fs.readFileSync(backendAuthorizationPath, "utf8");

let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}
function compile(source, fileName) {
  const result = ts.transpileModule(source, {
    fileName,
    reportDiagnostics: true,
    compilerOptions: {
      target: ts.ScriptTarget.ES2020,
      module: ts.ModuleKind.CommonJS,
      jsx: ts.JsxEmit.ReactJSX,
      strict: true,
    },
  });
  const errors = (result.diagnostics ?? []).filter((d) => d.category === ts.DiagnosticCategory.Error);
  assert.equal(errors.length, 0, `${fileName} transpiles without TypeScript syntax diagnostics`);
  assertions += 1;
  return result.outputText;
}

compile(route, "evidence-explorer-detail-page.tsx");
compile(helper, "evidenceRegistryPageState.ts");
compile(banner, "WorkspacePageStateBanner.tsx");
compile(access, "workspace-access-messaging.ts");

const accessModule = { exports: {} };
vm.runInNewContext(compile(access, "workspace-access-messaging.ts"), {
  module: accessModule,
  exports: accessModule.exports,
}, { timeout: 1000 });
const helperModule = { exports: {} };
const helperRequire = (id) => {
  if (id === "@/lib/workspace-access-messaging") return accessModule.exports;
  throw new Error(`Unexpected module dependency: ${id}`);
};
vm.runInNewContext(compile(helper, "evidenceRegistryPageState.ts"), {
  module: helperModule,
  exports: helperModule.exports,
  require: helperRequire,
}, { timeout: 1000 });
const classify = helperModule.exports.resolveEvidenceRegistryPageFailure;
check(typeof classify === "function", "shared Evidence Registry failure classifier is used");
check(classify({status:403,payload:{code:"workspace_domain_access_denied",domain:"evidence_registry",required_level:"read_only",actual_level:"no_access"}}).kind === "authorization", "structured domain denial is authorization-restricted");
check(classify({status:403,payload:{code:"workspace_entitlement_denied",entitlement_key:"feature.evidence.registry.core"}}).kind === "plan", "explicit core registry denial is plan-unavailable");
check(classify({status:403,payload:{code:"workspace_entitlement_denied",entitlement_key:"feature.evidence.registry.lineage.advanced"}}).kind === "neutral", "advanced-lineage denial is not treated as core page restriction");
check(classify({status:503,payload:{code:"evidence_registry_resource_mapping_unvalidated"}}).kind === "configuration", "unvalidated resource mapping remains configuration notice");
check(classify({status:503,payload:{code:"entitlements_v2_disabled"}}).kind === "neutral", "disabled entitlement rollout remains neutral");
for (const status of [500,502,503,504]) check(classify({status,payload:{code:"temporary_registry_failure"}}).kind === "service", `HTTP ${status} is a service failure`);
check(classify(new TypeError("Failed to fetch")).kind === "service", "network transport TypeError is service failure");
check(classify({status:404,payload:{detail:"V2 evidence record not found."}}).kind === "neutral", "not-found record is not misclassified as service outage");
check(classify({status:403,payload:{code:"unknown_forbidden"}}).kind === "neutral", "unstructured forbidden response remains neutral");
check(classify({status:429,payload:{code:"quota_limit_reached"}}).kind === "neutral", "quota-like unknown is not inferred as usage-limit decision");
check(classify(new Error("Invalid evidence identifier")).kind === "neutral", "ordinary invalid input remains neutral");

// Exact route integration and lifecycle assertions.
check(route.includes('import WorkspacePageStateBanner from "../../../../../components/WorkspacePageStateBanner";'), "detail route imports shared page-state banner");
check(route.includes("resolveEvidenceRegistryPageFailure"), "detail route uses shared Evidence Registry classifier");
check(route.includes("api.getV2EvidenceRecord("), "detail route preserves canonical API client GET");
check(route.includes("targetWorkspaceId,\n        targetEvidenceId,"), "the existing record GET receives exact workspace and canonical evidence ID");
check(route.includes("const requestSequence = useRef(0);"), "request sequence ref guards stale reads");
check(route.includes("if (requestId !== requestSequence.current) return;"), "stale response is ignored before applying result");
check(route.includes("response.workspace_id === targetWorkspaceId"), "detail response workspace ID must match the requested workspace before storage");
check(route.includes("response.canonical_evidence_id === targetEvidenceId"), "detail response canonical evidence ID must match the requested record before storage");
check(route.indexOf("responseMatchesRequestedScope") < route.indexOf("setRecord(response);"), "response scope validation occurs before record storage");
check(route.includes('kind: "neutral"'), "scope-mismatched detail response is neutral rather than an authorization or service denial");
check(route.includes("setRecord(null);"), "scope-mismatched or otherwise invalid response clears the record");
check(route.includes("requestSequence.current += 1;"), "route cleanup invalidates in-flight response");
check(route.includes("recordScopeRef.current = null;"), "new route scope invalidates prior snapshot scope");
check(route.includes("recordScope?.workspaceId === workspaceId"), "visible record is bound to active workspace");
check(route.includes("recordScope?.canonicalEvidenceId === canonicalEvidenceId"), "visible record is bound to active canonical ID");
check(route.includes("failure.kind !== \"service\" || !sameRecordContext"), "only same-context transient service failure may retain prior record");
check(route.includes("setRecord(null);"), "non-service and cross-context failure clears prior record");
check(route.includes("setPageFailure(null);"), "successful record retrieval clears previous page failure");
check(route.includes("visiblePageFailure?.kind === \"authorization\""), "authorization decision renders shared restriction banner");
check(route.includes("visiblePageFailure?.kind === \"plan\""), "explicit core entitlement decision renders plan banner");
check(route.includes("visiblePageFailure?.kind === \"service\""), "service failure renders retryable service banner");
check(route.includes("visiblePageFailure?.kind === \"configuration\" || visiblePageFailure?.kind === \"neutral\""), "configuration and unknown failures render neutral notice");
check(route.includes("onRetry: () => void loadRecord(workspaceId, canonicalEvidenceId)"), "retry replays only the exact same record GET");
check(route.includes("nextStep: \"Retry retrieving this evidence record.\""), "service banner has operation-specific next step");
check(route.includes("{loading && !visibleRecord && ("), "initial loading does not hide a same-context verified snapshot during refresh");
check(route.includes("{visibleRecord && ("), "record details render only for a non-null record bound to current workspace and canonical ID");
check(route.includes("visibleRecord?.canonical_payload"), "derived canonical sections are scoped to visible record");
check(route.includes("visibleRecord?.provenance_payload"), "derived provenance sections are scoped to visible record");
check(route.includes("const visiblePageFailure ="), "page failures are scoped to the active workspace and evidence ID");
check(route.includes("pageFailureScope?.workspaceId === workspaceId"), "failure state cannot leak across workspace routes");
check(route.includes("pageFailureScope?.canonicalEvidenceId === canonicalEvidenceId"), "failure state cannot leak across evidence IDs");
const visibleBlock = route.slice(route.indexOf("{visibleRecord && ("));
check(!/\brecord\.[A-Za-z_]/.test(visibleBlock), "rendered evidence detail fields use the null-checked visible record rather than an independently nullable state");
check(!/\brecord\s*(?:,|\)|\})/.test(visibleBlock), "rendered child operations receive only the verified non-null record snapshot");
check(!visibleBlock.includes("record={record}"), "record-bearing children do not receive the independently nullable record state");
check(visibleBlock.includes("record={visibleRecord}"), "record-bearing children receive the verified visible record");
check(!route.includes("setError("), "legacy string-only error state removed");
check(!route.includes("Evidence Record Unavailable"), "legacy red raw-error panel removed");
check(!route.includes("feature.evidence.registry.core"), "frontend does not duplicate core entitlement evaluation");
check(!route.includes("resolveWorkspaceAccessError"), "route does not duplicate Authorization V2 classifier");
check(!route.includes("api.postV2Evidence"), "detail page adds no write operation");
check(!route.includes("fetch("), "detail route continues to use the shared API client");
check(route.includes('role="status"') && route.includes('aria-live="polite"'), "neutral/configuration notices are accessible status messages");
check(route.includes("Invalid evidence record."), "invalid route input is handled without misclassifying authorization");
check(route.includes("Advanced provenance and lineage"), "advanced lineage redaction presentation remains in place");
check(route.includes("advanced_lineage_available === false"), "backend advanced-lineage redaction contract remains supported");

// API, entitlement, backend, workspace isolation contracts are unchanged.
check(api.includes("getV2EvidenceRecord: async ("), "existing typed detail API method remains available");
check(api.includes("/evidence-registry/v2/${encodeURIComponent("), "canonical ID remains URL-encoded by API client");
check(pageLayout.includes('feature.evidence.registry.page.evidence_explorer.access'), "detail route inherits existing Explorer page entitlement gate");
check(pageLayout.includes("EntitlementPageGate"), "existing parent entitlement gate remains active");
check(backendRoute.includes("Depends(require_registry_core_access)"), "backend router retains independent core registry entitlement dependency");
check(backendRoute.includes('require_v2_domain_access("evidence_registry", "read_only")'), "backend retains workspace domain read authorization");
check(backendRoute.includes("@with_workspace_rls_context"), "backend record GET retains workspace RLS context");
check(backendRoute.includes('"/{canonical_evidence_id}"'), "canonical detail endpoint path unchanged");
check(backendGuard.includes('REGISTRY_CORE_ENTITLEMENT = "feature.evidence.registry.core"'), "frontend plan mapping matches exact backend key in shared classifier");
check(backendRls.includes("verified_workspace_rls_scope"), "workspace RLS scope remains verified");
check(backendAuthorization.includes("require_v2_domain_access"), "Authorization V2 dependency remains in place");

console.log(`Evidence Registry Explorer detail page-state regression: PASS (${assertions} assertions)`);
