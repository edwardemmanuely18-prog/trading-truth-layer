import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const routePath = path.join(root, "src/app/workspace/[workspaceId]/account-records/page.tsx");
const helperPath = path.join(root, "src/components/evidence-registry/evidenceRegistryPageState.ts");
const bannerPath = path.join(root, "src/components/WorkspacePageStateBanner.tsx");
const accessPath = path.join(root, "src/lib/workspace-access-messaging.ts");
const apiPath = path.join(root, "src/lib/api.ts");
const layoutPath = path.join(root, "src/app/workspace/[workspaceId]/account-records/layout.tsx");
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
compile(route, "account-records-page.tsx");
compile(helper, "evidenceRegistryPageState.ts");
compile(banner, "WorkspacePageStateBanner.tsx");
compile(access, "workspace-access-messaging.ts");

const accessModule = { exports: {} };
vm.runInNewContext(compile(access, "workspace-access-messaging.ts"), { module: accessModule, exports: accessModule.exports }, { timeout: 1000 });
const helperModule = { exports: {} };
vm.runInNewContext(compile(helper, "evidenceRegistryPageState.ts"), {
  module: helperModule,
  exports: helperModule.exports,
  require: (id) => id === "@/lib/workspace-access-messaging" ? accessModule.exports : (() => { throw new Error(`Unexpected dependency ${id}`); })(),
}, { timeout: 1000 });
const classify = helperModule.exports.resolveEvidenceRegistryPageFailure;
check(typeof classify === "function", "shared Evidence Registry classifier is used");
check(classify({status:403,payload:{code:"workspace_domain_access_denied",domain:"evidence_registry",required_level:"read_only",actual_level:"no_access"}}).kind === "authorization", "structured workspace domain denial remains authorization state");
check(classify({status:403,payload:{code:"workspace_entitlement_denied",entitlement_key:"feature.evidence.registry.core"}}).kind === "plan", "only explicit registry core entitlement denial becomes plan state");
check(classify({status:403,payload:{code:"workspace_entitlement_denied",entitlement_key:"feature.evidence.registry.lineage.advanced"}}).kind === "neutral", "advanced lineage entitlement does not become core registry plan denial");
check(classify({status:503,payload:{code:"evidence_registry_resource_mapping_unvalidated"}}).kind === "configuration", "unvalidated resource mapping stays neutral configuration state");
check(classify({status:503,payload:{code:"entitlements_v2_disabled"}}).kind === "neutral", "inactive rollout stays neutral");
for (const status of [500,502,503,504]) check(classify({status,payload:{code:"temporary_registry_failure"}}).kind === "service", `HTTP ${status} is transient service failure`);
check(classify(new TypeError("Failed to fetch")).kind === "service", "fetch transport failure is service failure");
check(classify({status:404,payload:{detail:"Not found"}}).kind === "neutral", "unclassified 404 stays neutral");
check(classify({status:429,payload:{code:"quota_limit_reached"}}).kind === "neutral", "unknown quota response is not inferred as usage state");
check(classify({status:403,payload:{code:"unknown_forbidden"}}).kind === "neutral", "unstructured forbidden response stays neutral");

// The two data reads remain separate and retry only their original GET calls.
check(route.includes("async function loadAccountRecords("), "account page GET remains an independent operation");
check(route.includes("api.getV2EvidenceRegistryPage("), "records continue using typed registry page API");
check(route.includes("async function loadAccountSummary("), "summary GET is independently managed");
check(route.includes("api.getV2EvidenceRegistrySummary("), "tab counts continue using typed summary API");
check(route.includes("const requestSequenceRef = useRef(0);"), "records requests use sequence protection");
check(route.includes("const summaryRequestSequenceRef = useRef(0);"), "summary requests use independent sequence protection");
check(route.includes("if (requestId !== requestSequenceRef.current) return;"), "stale records response is ignored");
check(route.includes("if (requestId !== summaryRequestSequenceRef.current) return;"), "stale summary response is ignored");
check(route.includes("requestSequenceRef.current += 1;"), "route cleanup invalidates records requests");
check(route.includes("summaryRequestSequenceRef.current += 1;"), "route cleanup invalidates summary requests");
check(route.includes("type AccountRecordsScope"), "record snapshot records exact scope");
check(route.includes("type AccountSummaryScope"), "summary snapshot records workspace scope");
check(route.includes("recordsScope?.workspaceId === workspaceId"), "record snapshot is workspace scoped");
check(route.includes("recordsScope?.page === requestedPage"), "record snapshot is page scoped");
check(route.includes("recordsScope?.tab === requestedTab"), "record snapshot is account tab scoped");
check(route.includes('failure.kind !== "service" || !sameSnapshotScope'), "only same-scope service failure may retain page data");
check(route.includes('failure.kind !== "service" || !sameWorkspaceSnapshot'), "only same-workspace service failure may retain counts");
check(route.includes("const hasCurrentRecordsSnapshot ="), "table rendering requires verified current record scope");
check(route.includes("const visibleRecords = hasCurrentRecordsSnapshot ? records : [];"), "wrong-scope rows cannot render");
check(route.includes("const visiblePagination = hasCurrentRecordsSnapshot ? pagination : null;"), "pagination is tied to verified record snapshot");
check(route.includes("const hasCurrentSummarySnapshot ="), "summary counts require verified workspace snapshot");
check(route.includes("const visibleTabCounts = hasCurrentSummarySnapshot ? tabCounts : null;"), "wrong-workspace counts cannot render");
check(route.includes('onRetry={() => void loadAccountRecords(page, activeTab)}'), "records retry repeats same active page and tab GET");
check(route.includes('onRetry={() => void loadAccountSummary(workspaceId)}'), "summary retry repeats same workspace summary GET");
check(route.includes("setRecords([]);"), "invalid page/workspace scope clears records");
check(route.includes("setTabCounts(null);"), "unverified counts are null, not initialized zeroes");
check(route.includes('visibleTabCounts[tab.key].toLocaleString()'), "tab count renders only from verified summary");
check(route.includes(': "—"'), "unknown tab counts display as unknown dash");
check(route.includes('visiblePagination\n                                    ? visiblePagination.total_records.toLocaleString()\n                                    : "—"'), "record total stays unknown until verified");
check(route.includes("hasCurrentRecordsSnapshot && visibleRecords.length === 0"), "empty state requires successfully verified current record set");
check(route.includes("loading && !hasCurrentRecordsSnapshot"), "initial/cross-scope loading does not claim empty records");
check(route.includes("visiblePageFailure && ("), "records read failure is displayed independently");
check(route.includes("visibleSummaryFailure && ("), "summary read failure is displayed independently");
check(route.includes('nextStep: area === "records"'), "service banner action copy identifies failing operation");
check(route.includes("Showing the last successfully retrieved account-record snapshot for this workspace, tab and page."), "retained records snapshot is explicitly labelled during service failure");
check(route.includes("Showing the last successfully retrieved tab counts for this workspace."), "retained summary counts are explicitly labelled during service failure");
check(route.includes("setWorkspaceProblem(null);") && route.includes("setPage(1);") && route.includes("void Promise.all(["), "workspace setup resets page scope before fetching the new workspace");
check(route.includes("loading || summaryLoading") && route.includes("animate-spin"), "refresh indicator reflects either independent read");
check(route.includes("Account records are not currently available because the requested registry read has not been verified."), "unverified registry read is not represented as genuine empty state");
check(route.includes('aria-live="polite"'), "neutral and error state updates are accessible");
check(!route.includes("Account Records unavailable"), "legacy generic red error panel removed");
check(!route.includes("setError("), "legacy string-only error state removed");
check(!route.includes("setTabCounts({\n        ACCOUNT: 0"), "summary counts no longer initialize as false zeroes");

// Preserve account-specific classification and page contract.
const tabs = ["ACCOUNT","BALANCE","PORTFOLIO","MARGIN","EQUITY","BUYING_POWER","COLLATERAL","CASH_FUNDING_TRANSACTION","DEPOSIT","WITHDRAWAL","FEE_COMMISSION","DIVIDEND_INCOME","CORPORATE_ACTION","ADJUSTMENT","RISK"];
for (const tab of tabs) check(route.includes(`key: "${tab}"`), `${tab} tab is preserved`);
check(route.includes("const pageSize = 50;"), "50-record page size is preserved");
check(route.includes("tab?.evidenceTypes"), "server-side evidence type filters are preserved");
check(route.includes("counts.POSITION ?? 0"), "portfolio count remains sourced from POSITION type");
check(route.includes("RISK: equityCount + marginCount + buyingPowerCount + collateralCount"), "risk aggregate retains its defined count composition");
check(route.includes("record.canonical_evidence_id"), "canonical evidence IDs remain visible and key table rows");
check(route.includes("record.evidence_hash"), "evidence hash remains visible");
check(route.includes("record.provider"), "provider reference presentation remains intact");
check(route.includes("record.provider\n                                                                    .broker_account_id"), "broker account identifier remains visible");
check(route.includes("record.lifecycle.replace("), "lifecycle label formatting remains intact");
check(route.includes("formatDate(\n                                                            record.registered_at"), "workspace date formatting remains intact");
check(route.includes("/evidence-explorer/${encodeURIComponent("), "detail links use encoded canonical evidence IDs");
check(route.includes("Previous") && route.includes("Next"), "page navigation remains present");
check(route.includes("pagination.has_previous") === false, "unverified pagination state is not read in controls");
check(route.includes("visiblePagination.has_previous"), "previous button uses only current verified pagination");
check(route.includes("visiblePagination.has_next"), "next button uses only current verified pagination");
check(!route.includes("fetch("), "centralized API client is retained");
check(!/\.post|\.put|\.patch|\.delete/i.test(route), "no registry mutation is introduced");

// Existing page gate and backend tenant/access boundaries are only read for verification.
check(layout.includes('feature.evidence.registry.page.account_records.access'), "Account Records page-specific entitlement key is preserved");
check(layout.includes("EntitlementPageGate"), "Account Records retains its authoritative page gate");
check(api.includes("getV2EvidenceRegistryPage: async ("), "existing registry page client remains present");
check(api.includes("getV2EvidenceRegistrySummary: async ("), "existing registry summary client remains present");
check(backendRoute.includes('require_v2_domain_access("evidence_registry", "read_only")'), "backend retains workspace Evidence Registry read authorization");
check(backendRoute.includes("Depends(require_registry_core_access)"), "backend retains registry-core entitlement enforcement");
check(backendRoute.includes("@with_workspace_rls_context"), "backend registry routes retain verified workspace RLS context");
check(backendGuard.includes('REGISTRY_CORE_ENTITLEMENT = "feature.evidence.registry.core"'), "exact backend core entitlement contract remains unchanged");
check(backendRls.includes("verified_workspace_rls_scope"), "workspace RLS helper remains unchanged");
check(backendAuthorization.includes("require_v2_domain_access"), "Authorization V2 read dependency remains unchanged");
check(banner.includes('title = "Access restricted"'), "shared banner authorization language remains intact");
check(!api.includes("feature.evidence.registry.core"), "no client-side duplicate entitlement evaluation is introduced");

console.log(`Evidence Registry Account Records page-state regression: PASS (${assertions} assertions)`);
