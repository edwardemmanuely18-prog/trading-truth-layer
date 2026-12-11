import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import ts from "typescript";

const frontend = process.cwd();
const routePath = path.join(frontend, "src/app/workspace/[workspaceId]/trading-records/page.tsx");
const helperPath = path.join(frontend, "src/components/evidence-registry/evidenceRegistryPageState.ts");
const accessPath = path.join(frontend, "src/lib/workspace-access-messaging.ts");
const apiPath = path.join(frontend, "src/lib/api.ts");
const layoutPath = path.join(frontend, "src/app/workspace/[workspaceId]/trading-records/layout.tsx");
const bannerPath = path.join(frontend, "src/components/WorkspacePageStateBanner.tsx");
const backendRoutePath = path.join(frontend, "../backend/app/api/routes/evidence_registry_v2.py");
const backendGuardPath = path.join(frontend, "../backend/app/api/evidence_registry_entitlement.py");
const backendRlsPath = path.join(frontend, "../backend/app/api/workspace_rls_scope.py");
const backendAuthorizationPath = path.join(frontend, "../backend/app/api/authorization_v2_deps.py");

const read = (p) => fs.readFileSync(p, "utf8");
const route = read(routePath);
const helper = read(helperPath);
const access = read(accessPath);
const api = read(apiPath);
const layout = read(layoutPath);
const banner = read(bannerPath);
const backendRoute = read(backendRoutePath);
const backendGuard = read(backendGuardPath);
const backendRls = read(backendRlsPath);
const backendAuthorization = read(backendAuthorizationPath);

let assertions = 0;
function check(condition, message) {
  assertions += 1;
  assert.ok(condition, message);
}

function compile(file, fileName) {
  const output = ts.transpileModule(file, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2020,
      esModuleInterop: true,
    },
    fileName,
    reportDiagnostics: true,
  });
  const errors = (output.diagnostics || []).filter((d) => d.category === ts.DiagnosticCategory.Error);
  assert.equal(errors.length, 0, `${fileName} must transpile without syntax diagnostics`);
  return output.outputText;
}

const tradingRouteJavaScript = compile(route, "trading-records/page.tsx");
check(tradingRouteJavaScript.length > 0, "Trading Records TSX transpiles without syntax diagnostics");

const accessModule = { exports: {} };
vm.runInNewContext(compile(access, "workspace-access-messaging.ts"), {
  module: accessModule,
  exports: accessModule.exports,
}, { timeout: 1000 });
const helperModule = { exports: {} };
vm.runInNewContext(compile(helper, "evidenceRegistryPageState.ts"), {
  module: helperModule,
  exports: helperModule.exports,
  require: (id) => {
    if (id === "@/lib/workspace-access-messaging") return accessModule.exports;
    throw new Error(`Unexpected module dependency: ${id}`);
  },
}, { timeout: 1000 });
const classify = helperModule.exports.resolveEvidenceRegistryPageFailure;
check(typeof classify === "function", "Trading Records reuses the shared Evidence Registry classifier");
check(classify({status:403,payload:{code:"workspace_domain_access_denied",domain:"evidence_registry",required_level:"read_only",actual_level:"no_access"}}).kind === "authorization", "structured domain denial is authorization-restricted");
check(classify({status:403,payload:{code:"workspace_entitlement_denied",entitlement_key:"feature.evidence.registry.core"}}).kind === "plan", "explicit registry-core denial is plan-unavailable");
check(classify({status:403,payload:{code:"workspace_entitlement_denied",entitlement_key:"feature.evidence.registry.lineage.advanced"}}).kind === "neutral", "advanced-lineage denial does not block Trading Records");
check(classify({status:503,payload:{code:"evidence_registry_resource_mapping_unvalidated"}}).kind === "configuration", "unvalidated resource mapping remains a neutral configuration state");
check(classify({status:503,payload:{code:"entitlements_v2_disabled"}}).kind === "neutral", "inactive entitlement rollout remains neutral");
for (const status of [500,502,503,504]) check(classify({status,payload:{code:"temporary_registry_failure"}}).kind === "service", `HTTP ${status} is recognized as a transient service failure`);
check(classify(new TypeError("Failed to fetch")).kind === "service", "recognized transport failure is a service failure");
check(classify({status:404,payload:{detail:"Not found"}}).kind === "neutral", "404 is not misclassified as service failure");
check(classify({status:429,payload:{code:"quota_limit_reached"}}).kind === "neutral", "quota-like unknown is not inferred as a usage decision");
check(classify({status:403,payload:{code:"unknown_forbidden"}}).kind === "neutral", "unknown forbidden response remains neutral");

// Shared presentation and classifier integration.
check(route.includes('import WorkspacePageStateBanner from "../../../../components/WorkspacePageStateBanner";'), "page imports shared page-state banner");
check(route.includes("resolveEvidenceRegistryPageFailure"), "page uses shared source-backed Evidence Registry failure classifier");
check(route.includes('state: "authorization_restricted"'), "structured authorization failures use shared authorization banner");
check(route.includes('state: "plan_unavailable"'), "only explicit registry-core denial reaches plan banner");
check(route.includes('state: "service_unavailable"'), "recognized transport/5xx failures use service banner");
check(route.includes('data-evidence-registry-neutral={area}'), "unknown/configuration failures remain neutral and accessible");
check(!route.includes("feature.evidence.registry.core"), "page does not duplicate commercial entitlement key evaluation");
check(!route.includes("resolveWorkspaceAccessError"), "page does not duplicate Authorization V2 classification");
check(!route.includes("setError("), "legacy string-only error state is removed");
check(!route.includes("Trading Records unavailable\"\n            </div>"), "legacy red raw-error panel is removed");

// Independent page and summary read states.
check(route.includes("async function loadTradingRecords("), "existing paginated record read remains isolated");
check(route.includes("api.getV2EvidenceRegistryPage("), "record page continues using typed API client GET");
check(route.includes("async function loadTradingSummary("), "workspace summary read is independently managed");
check(route.includes("api.getV2EvidenceRegistrySummary("), "summary continues using typed API client GET");
check(route.includes("const requestSequenceRef = useRef(0);"), "record page request sequencing remains guarded");
check(route.includes("const summaryRequestSequenceRef = useRef(0);"), "summary request sequencing is independently guarded");
check(route.includes("if (requestId !== requestSequenceRef.current)"), "stale page responses are ignored");
check(route.includes("if (requestId !== summaryRequestSequenceRef.current)"), "stale summary responses are ignored");
check(route.includes("requestSequenceRef.current += 1;"), "workspace change/unmount invalidates record reads");
check(route.includes("summaryRequestSequenceRef.current += 1;"), "workspace change/unmount invalidates summary reads");
check(route.includes("type TradingRecordsScope"), "records snapshot is tagged by workspace, page and tab");
check(route.includes("type TradingSummaryScope"), "summary snapshot is tagged by workspace");
check(route.includes("recordsScope?.workspaceId === workspaceId"), "records snapshot is workspace-scoped");
check(route.includes("recordsScope?.page === requestedPage"), "records snapshot is page-scoped");
check(route.includes("recordsScope?.tab === requestedTab"), "records snapshot is tab-scoped");
check(route.includes('failure.kind !== "service" || !sameSnapshotScope'), "only same-scope transient page service failure may retain records");
check(route.includes('failure.kind !== "service" || !sameWorkspaceSnapshot'), "only same-workspace transient summary service failure may retain counts");
check(route.includes("const hasCurrentRecordsSnapshot ="), "rendering is gated on the current verified records snapshot");
check(route.includes("const visibleRecords = hasCurrentRecordsSnapshot ? records : [];"), "stale tab/page records cannot be rendered");
check(route.includes("const visibleTabCounts = summaryScope?.workspaceId === workspaceId"), "summary counts are rendered only for the active workspace");
check(route.includes('onRetry={() => void loadTradingRecords(page, activeTab)}'), "page banner retry repeats only the same tab/page GET");
check(route.includes('onRetry={() => void loadTradingSummary(workspaceId)}'), "summary banner retry repeats only the same workspace summary GET");
check(route.includes("setRecords([]);"), "invalidated record snapshots are cleared");
check(route.includes("setTabCounts(null);"), "unverified summary counts are not represented as zero");
check(route.includes('tabCounts[tab.key]') === false, "tab badges do not read an unverified zero-initialized count object");
check(route.includes('visibleTabCounts[tab.key].toLocaleString()'), "tab counts appear only after successful summary retrieval");
check(route.includes('visiblePagination\n                  ? visiblePagination.total_records.toLocaleString()\n                  : "—"'), "record count is unknown rather than zero before a verified page read");
check(route.includes("hasCurrentRecordsSnapshot && filteredRecords.length === 0"), "genuine empty state requires successful current-scope retrieval");
check(route.includes("loading && !hasCurrentRecordsSnapshot"), "initial/cross-scope loading cannot render a false empty state");
check(route.includes("visiblePageFailure ? ("), "page read failure is presented independently");
check(route.includes("visibleSummaryFailure ? ("), "summary read failure is presented independently");
check(route.includes("nextStep: area === \"records\""), "service next step identifies the failed read operation");

// Existing domain-specific page contracts remain intact.
for (const tab of ["TRADE", "ORDER", "POSITION", "EXECUTION", "DEAL", "INSTRUMENT", "MARKET_DATA", "QUOTE"]) {
  check(route.includes(`{ key: "${tab}"`), `${tab} tab is preserved`);
}
check(route.includes("const pageSize = 50;"), "50-row page size is preserved");
check(route.includes("api.getV2EvidenceRegistryPage(\n          workspaceId,\n          requestedPage,\n          pageSize,\n          requestedTab,"), "page GET preserves exact workspace/page/size/type parameters");
check(route.includes("record.canonical_evidence_id"), "canonical evidence identifiers remain visible");
check(route.includes("getProviderReference(record)"), "provider reference fallback remains intact");
check(route.includes("formatDate(record.registered_at"), "workspace-time registration formatting remains intact");
check(route.includes("/evidence-explorer/${encodeURIComponent("), "record links continue to use encoded canonical IDs");
check(route.includes("record.evidence_hash"), "evidence hash remains displayed");
check(route.includes("record.lifecycle.replace("), "lifecycle presentation remains intact");
check(route.includes("Previous") && route.includes("Next"), "pagination controls remain present");
check(route.includes("No "), "genuine no-record empty-state copy remains present");
check(!route.includes("fetch("), "page continues to use the centralized API client");
check(!/\.post|\.put|\.patch|\.delete/i.test(route), "no record mutation method is introduced");

// API, page gate and backend enforcement are verification-only contracts.
check(api.includes("getV2EvidenceRegistryPage: async ("), "existing page API method remains unchanged and available");
check(api.includes("getV2EvidenceRegistrySummary: async ("), "existing summary API method remains unchanged and available");
check(layout.includes('feature.evidence.registry.page.trading_records.access'), "existing Trading Records page entitlement key is preserved");
check(layout.includes("EntitlementPageGate"), "existing page-level entitlement gate remains active");
check(banner.includes('title = "Access restricted"'), "shared banner authorization copy remains intact");
check(backendRoute.includes("Depends(require_registry_core_access)"), "backend router retains registry-core entitlement enforcement");
check(backendRoute.includes('require_v2_domain_access("evidence_registry", "read_only")'), "backend retains read-only workspace domain authorization");
check(backendRoute.includes("@with_workspace_rls_context"), "backend registry reads retain workspace RLS context");
check(backendGuard.includes('REGISTRY_CORE_ENTITLEMENT = "feature.evidence.registry.core"'), "source-backed registry core entitlement key remains exact");
check(backendRls.includes("verified_workspace_rls_scope"), "workspace RLS scope implementation remains unchanged");
check(backendAuthorization.includes("require_v2_domain_access"), "Authorization V2 route dependency remains unchanged");

console.log(`Evidence Registry Trading Records page-state regression: PASS (${assertions} assertions)`);
