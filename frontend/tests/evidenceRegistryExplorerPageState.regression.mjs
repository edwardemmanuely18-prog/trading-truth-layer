import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const routePath = path.join(root, "src/app/workspace/[workspaceId]/evidence-explorer/page.tsx");
const helperPath = path.join(root, "src/components/evidence-registry/evidenceRegistryPageState.ts");
const bannerPath = path.join(root, "src/components/WorkspacePageStateBanner.tsx");
const accessPath = path.join(root, "src/lib/workspace-access-messaging.ts");
const apiPath = path.join(root, "src/lib/api.ts");
const layoutPath = path.join(root, "src/app/workspace/[workspaceId]/evidence-explorer/layout.tsx");
const backendRoutePath = path.join(root, "../backend/app/api/routes/evidence_registry_v2.py");
const backendGuardPath = path.join(root, "../backend/app/api/evidence_registry_entitlement.py");
const backendRlsPath = path.join(root, "../backend/app/api/workspace_rls_scope.py");
const backendAuthorizationPath = path.join(root, "../backend/app/api/authorization_v2_deps.py");

const route = fs.readFileSync(routePath, "utf8");
const helper = fs.readFileSync(helperPath, "utf8");
const banner = fs.readFileSync(bannerPath, "utf8");
const access = fs.readFileSync(accessPath, "utf8");
const api = fs.readFileSync(apiPath, "utf8");
const layout = fs.readFileSync(layoutPath, "utf8");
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

compile(route, "evidence-explorer-page.tsx");
compile(helper, "evidenceRegistryPageState.ts");
compile(banner, "WorkspacePageStateBanner.tsx");
compile(access, "workspace-access-messaging.ts");

// Execute the production access resolver and Evidence Registry classifier without a browser.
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
check(typeof classify === "function", "Evidence Registry failure classifier is exported");

const accessDenied = classify({
  status: 403,
  payload: {
    code: "workspace_domain_access_denied",
    domain: "evidence_registry",
    required_level: "read_only",
    actual_level: "no_access",
  },
});
check(accessDenied.kind === "authorization", "structured workspace-domain denial is authorization-restricted");

const planDenied = classify({
  status: 403,
  payload: {
    code: "workspace_entitlement_denied",
    entitlement_key: "feature.evidence.registry.core",
  },
});
check(planDenied.kind === "plan", "explicit core registry entitlement denial is plan-unavailable");

const wrongEntitlement = classify({
  status: 403,
  payload: {
    code: "workspace_entitlement_denied",
    entitlement_key: "feature.evidence.registry.other",
  },
});
check(wrongEntitlement.kind === "neutral", "a denial for another entitlement is not misclassified as core registry plan denial");

const mappingNotValidated = classify({
  status: 503,
  payload: { code: "evidence_registry_resource_mapping_unvalidated" },
});
check(mappingNotValidated.kind === "configuration", "unvalidated resource mapping remains a neutral configuration state");

const mappingEvaluatorError = classify({
  status: 403,
  payload: { code: "resource_mapping_unvalidated", entitlement_key: "feature.evidence.registry.core" },
});
check(mappingEvaluatorError.kind === "configuration", "evaluator resource-mapping failure remains neutral");

const rolloutDisabled = classify({
  status: 503,
  payload: { code: "entitlements_v2_disabled" },
});
check(rolloutDisabled.kind === "neutral", "unactivated entitlement service remains neutral");

for (const status of [500, 502, 503, 504]) {
  const result = classify({ status, payload: { code: "temporary_registry_failure" } });
  check(result.kind === "service", `HTTP ${status} is recognized as a transient service failure`);
}
check(classify(new TypeError("Failed to fetch")).kind === "service", "browser fetch transport failure is recognized");
check(classify({ name: "TypeError", message: "NetworkError when attempting to fetch resource." }).kind === "service", "browser network transport error name/message is recognized");
check(classify({ status: 429, payload: { code: "quota_limit_reached" } }).kind === "neutral", "rate/quota response is not mislabeled as service failure or usage limit");
check(classify({ status: 403, payload: { code: "unknown_forbidden" } }).kind === "neutral", "unstructured 403 is not mislabeled as authorization denial");
check(classify({ status: 404, payload: { code: "not_found" } }).kind === "neutral", "unclassified 404 remains neutral");
check(classify(new Error("Invalid filter value")).kind === "neutral", "ordinary validation failure remains neutral");

// Route wiring: all three existing GET operations retain their API contracts.
check(route.includes("api.getV2EvidenceRegistryPage("), "registry page read uses the existing API client");
check(route.includes("api.getV2EvidenceRegistrySummary("), "summary read uses the existing API client");
check(route.includes("api.searchV2EvidenceRegistry("), "search read uses the existing API client");
check(!route.includes("setPage(1);\n      setPagination(null);"), "search success does not trigger a duplicate page-load effect that overwrites search results");
check(route.includes("Promise.all(["), "registry page and summary remain a coordinated read snapshot");
check((route.match(/resolveEvidenceRegistryPageFailure\(err\)/g) ?? []).length === 2, "both registry loading and search classify read failures");
check(route.includes("function retryFailedRead()"), "shared banner retry dispatcher exists");
check(route.includes("retry.workspaceId !== workspaceId || loading || searching"), "retry cannot start a concurrent read or act on another workspace");
check(route.includes("void loadRegistry(retry.page)"), "registry retry repeats the exact failed page read");
check(route.includes("void executeSearch(retry.query)"), "search retry repeats the exact failed query");
check(route.includes("readSequence.current += 1;"), "workspace/page effect invalidates stale in-flight responses");
check(route.includes("if (requestId !== readSequence.current) return;"), "stale read responses cannot overwrite the current workspace/page state");
check(route.includes("setPageFailure(null);\n    setFailedRead(null);"), "changing workspace or page clears the prior request notice and retry target");
check(route.includes("recordsWorkspaceId === workspaceId"), "record snapshots are bound to the URL workspace");
check(route.includes("summaryWorkspaceId === workspaceId"), "summary snapshots are bound to the URL workspace");
check(route.includes('pageFailure.kind === "service"'), "only recognized service failures may retain a last successful snapshot");
check(route.includes('pageFailure?.kind === "authorization"'), "authorization banner is wired to structured access decisions");
check(route.includes('pageFailure?.kind === "plan"'), "plan banner is wired to the explicit core entitlement denial");
check(route.includes('pageFailure?.kind === "service"'), "service banner is wired to recognized transient read failures");
check(route.includes("hasCurrentSummary && ("), "summary metrics are hidden until a verified summary exists for the current workspace");
check(route.includes("hasCurrentRecords ?"), "record totals are not rendered as zero before a successful read");
check(route.includes("!hasCurrentRecords ? ("), "initial/denied failures do not render a false empty registry");
check(route.includes("last successfully retrieved snapshot remains visible"), "a transient refresh failure labels the retained same-workspace snapshot");
check(route.includes("Registry records are not currently available"), "unverified initial reads use a neutral unavailable state instead of a false empty state");
check(route.includes("aria-live=\"polite\""), "neutral configuration/unclassified notices are announced accessibly");
check(!route.includes("Evidence Registry unavailable"), "legacy red error panel is removed");
check(!route.includes("setError("), "legacy unclassified string-only error state is removed");

// Commercial and tenant controls remain owned by the existing source contracts.
check(layout.includes('feature.evidence.registry.page.evidence_explorer.access'), "existing page-specific entitlement gate remains in place");
check(layout.includes("EntitlementPageGate"), "Evidence Explorer route continues using the authoritative page gate");
check(backendRoute.includes('require_v2_domain_access("evidence_registry", "read_only")'), "backend still requires workspace Evidence Registry read access");
check(backendRoute.includes("Depends(require_registry_core_access)"), "backend still requires the core registry entitlement independently");
check(backendRoute.includes("@with_workspace_rls_context"), "backend registry GET routes retain verified workspace RLS scope");
check(backendGuard.includes('REGISTRY_CORE_ENTITLEMENT = "feature.evidence.registry.core"'), "frontend plan classification is tied to the exact backend core entitlement key");
check(backendGuard.includes('code": "workspace_entitlement_denied"'), "explicit backend core-entitlement denial contract remains unchanged");
check(backendGuard.includes('code": "evidence_registry_resource_mapping_unvalidated"'), "unvalidated entitlement mapping remains distinguishable from service failure");
check(backendRls.includes("verified_workspace_rls_scope"), "RLS scope helper continues using verified workspace identity");
check(backendAuthorization.includes('require_v2_domain_access'), "Authorization V2 domain guard remains available and unchanged");
check(!api.includes("feature.evidence.registry.core"), "no client-side duplicate core-entitlement evaluation is added");

console.log(`Evidence Registry Explorer page-state regression: PASS (${assertions} assertions)`);
