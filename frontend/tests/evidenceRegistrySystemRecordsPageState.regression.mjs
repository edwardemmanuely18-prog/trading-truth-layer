import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import ts from "typescript";

const frontend = process.cwd();
const routePath = path.join(frontend, "src/app/workspace/[workspaceId]/system-records/page.tsx");
const helperPath = path.join(frontend, "src/components/evidence-registry/evidenceRegistryPageState.ts");
const accessPath = path.join(frontend, "src/lib/workspace-access-messaging.ts");
const apiPath = path.join(frontend, "src/lib/api.ts");
const layoutPath = path.join(frontend, "src/app/workspace/[workspaceId]/system-records/layout.tsx");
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
function check(condition, message) { assertions += 1; assert.ok(condition, message); }
function compile(file, fileName) {
  const output = ts.transpileModule(file, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, esModuleInterop: true }, fileName, reportDiagnostics: true });
  const errors = (output.diagnostics || []).filter((d) => d.category === ts.DiagnosticCategory.Error);
  assert.equal(errors.length, 0, `${fileName} must transpile without syntax diagnostics`);
  return output.outputText;
}
const js = compile(route, "system-records/page.tsx");
check(js.length > 0, "System Records TSX transpiles without syntax diagnostics");
const accessModule = { exports: {} };
vm.runInNewContext(compile(access, "workspace-access-messaging.ts"), { module: accessModule, exports: accessModule.exports }, { timeout: 1000 });
const helperModule = { exports: {} };
vm.runInNewContext(compile(helper, "evidenceRegistryPageState.ts"), { module: helperModule, exports: helperModule.exports, require: (id) => { if (id === "@/lib/workspace-access-messaging") return accessModule.exports; throw new Error(`Unexpected module dependency: ${id}`); } }, { timeout: 1000 });
const classify = helperModule.exports.resolveEvidenceRegistryPageFailure;
check(typeof classify === "function", "System Records uses the shared Evidence Registry failure classifier");
check(classify({status:403,payload:{code:"workspace_domain_access_denied",domain:"evidence_registry",required_level:"read_only",actual_level:"no_access"}}).kind === "authorization", "structured workspace-domain denial is authorization-restricted");
check(classify({status:403,payload:{code:"workspace_entitlement_denied",entitlement_key:"feature.evidence.registry.core"}}).kind === "plan", "explicit registry-core denial is plan-unavailable");
check(classify({status:403,payload:{code:"workspace_entitlement_denied",entitlement_key:"feature.evidence.registry.lineage.advanced"}}).kind === "neutral", "advanced-lineage denial does not become a page restriction");
check(classify({status:503,payload:{code:"evidence_registry_resource_mapping_unvalidated"}}).kind === "configuration", "unvalidated mapping stays a neutral configuration state");
check(classify({status:503,payload:{code:"entitlements_v2_disabled"}}).kind === "neutral", "inactive rollout stays neutral");
for (const status of [500,502,503,504]) check(classify({status,payload:{code:"temporary_registry_failure"}}).kind === "service", `HTTP ${status} is recognized as a service failure`);
check(classify(new TypeError("Failed to fetch")).kind === "service", "recognized network failure is a service failure");
check(classify({status:404,payload:{detail:"Not found"}}).kind === "neutral", "404 remains neutral");
check(classify({status:429,payload:{code:"quota_limit_reached"}}).kind === "neutral", "unknown quota-like response does not infer a usage decision");
check(classify({status:403,payload:{code:"unknown_forbidden"}}).kind === "neutral", "unknown forbidden response remains neutral");

// Shared presentation, one source-backed classifier and no duplicated policy decisions.
check(route.includes('import WorkspacePageStateBanner from "../../../../components/WorkspacePageStateBanner";'), "route imports shared page-state banner");
check(route.includes("resolveEvidenceRegistryPageFailure"), "route uses the existing Evidence Registry failure classifier");
check(route.includes('state: "authorization_restricted"'), "structured denials use authorization presentation");
check(route.includes('state: "plan_unavailable"'), "only explicit registry-core denials use plan presentation");
check(route.includes('state: "service_unavailable"'), "recognized transport/5xx failures use service presentation");
check(route.includes("data-evidence-registry-neutral={area}"), "neutral outcomes remain separately and accessibly presented");
check(!route.includes("feature.evidence.registry.core"), "route does not duplicate core entitlement evaluation");
check(!route.includes("resolveWorkspaceAccessError"), "route does not duplicate Authorization V2 classification");
check(!route.includes("setError("), "legacy raw string error state is removed");
check(!route.includes("System Registry unavailable"), "legacy red generic error panel is removed");

// Preserve independent server reads and source-backed request parameters.
check(route.includes("async function loadSystemRecords("), "paginated system-record GET is isolated");
check(route.includes("api.getV2EvidenceRegistryPage("), "records continue through the typed API client");
check(route.includes("async function loadSystemSummary("), "workspace summary GET is independently managed");
check(route.includes("api.getV2EvidenceRegistrySummary("), "summary continues through the typed API client");
check(route.includes("SYSTEM_EVIDENCE_TYPES"), "server query remains restricted to the existing system evidence type set");
check(route.includes("const requestSequenceRef = useRef(0);"), "records request sequencing is guarded");
check(route.includes("const summaryRequestSequenceRef = useRef(0);"), "summary request sequencing is independently guarded");
check(route.includes("if (requestId !== requestSequenceRef.current) return;"), "stale records responses are ignored");
check(route.includes("if (requestId !== summaryRequestSequenceRef.current) return;"), "stale summary responses are ignored");
check(route.includes("requestSequenceRef.current += 1;"), "workspace change or unmount invalidates records requests");
check(route.includes("summaryRequestSequenceRef.current += 1;"), "workspace change or unmount invalidates summary requests");
check(route.includes("type SystemRecordsScope"), "records snapshots carry an explicit workspace/page scope");
check(route.includes("type SystemSummaryScope"), "summary snapshots carry an explicit workspace scope");
check(route.includes("recordsScope?.workspaceId === workspaceId"), "record snapshots are workspace-scoped");
check(route.includes("recordsScope?.page === requestedPage"), "record snapshots are page-scoped");
check(route.includes("summaryScope?.workspaceId === requestedWorkspaceId"), "summary snapshots are workspace-scoped");
check(route.includes("pageResponse.workspace_id" ) === false, "workspace validation is performed by the dedicated response guard");
check(route.includes("isValidSystemRecordsPageResponse(pageResponse, workspaceId, requestedPage)"), "records response workspace, page and shape are validated");
check(route.includes("isValidSystemSummaryResponse(summaryResponse, requestedWorkspaceId)"), "summary response workspace and canonical totals are validated");
check(route.includes('failure.kind !== "service" || !sameSnapshotScope'), "only same-scope transient page service failures retain records");
check(route.includes('failure.kind !== "service" || !sameWorkspaceSnapshot'), "only same-workspace transient summary service failures retain counts");
check(route.includes("const hasCurrentRecordsSnapshot ="), "records rendering requires a current verified snapshot");
check(route.includes("const visibleRecords = hasCurrentRecordsSnapshot ? records : [];"), "unverified or other-workspace records cannot render");
check(route.includes("const hasCurrentSummarySnapshot ="), "summary rendering requires a current verified snapshot");
check(route.includes("const visibleSummary = hasCurrentSummarySnapshot ? summary : null;"), "unverified or other-workspace summary cannot render");
check(route.includes('onRetry={() => void loadSystemRecords(page)}'), "records retry repeats the same page GET");
check(route.includes('onRetry={() => void loadSystemSummary(workspaceId)}'), "summary retry repeats only the same workspace summary GET");
check(route.includes("setRecords([]);"), "invalidated records snapshots are cleared");
check(route.includes("setSummary(null);"), "invalidated summary snapshots are cleared");
check(route.includes("getSystemTabCount(tab.key)"), "tab badges use the verified-source count resolver");
check(route.includes('count === null ? "—" : count.toLocaleString()'), "unverified tab counts display unknown, not zero");
check(route.includes("if (!hasCurrentRecordsSnapshot) return null;"), "client-derived tab counts remain unknown before verified page data");
check(route.includes("if (!systemTypeCounts) return null;"), "canonical type counts remain unknown before verified summary data");
check(route.includes("visibleSummary?.total_records.toLocaleString() ?? \"—\""), "total evidence requires a verified workspace summary");
check(route.includes("hasCurrentRecordsSnapshot &&"), "genuine empty state requires a verified current page snapshot");
check(route.includes("!hasCurrentRecordsSnapshot ? ("), "an unverified result cannot appear as an empty registry");
check(route.includes("summaryLoading ? \"Retrieving verified registry totals...\""), "first-load summary remains visibly unverified while loading");
check(route.includes("visiblePageFailure ?" ) === false, "page failure is handled through its explicit presence guard");
check(route.includes("visibleSummaryFailure &&"), "summary failure presentation is independent from records failure");
check(route.includes("nextStep: area === \"records\""), "service next step identifies the affected operation");

// Preserve the canonical System Records domain taxonomy and presentation.
for (const tab of ["TERMINAL","EXPERT_ADVISORS","INDICATORS","SCRIPTS","LOGS","CONFIGURATION","CHARTS","GATEWAYS","SESSIONS","AUTHENTICATIONS","ENDPOINTS","CONNECTIONS"]) {
  check(route.includes(`key: "${tab}"`), `${tab} system tab is preserved`);
}
for (const type of ["GATEWAY","SESSION","AUTHENTICATION","ENDPOINT","CONNECTION"]) {
  check(route.includes(`"${type}"`), `${type} remains an existing canonical system evidence type`);
}
check(route.includes("const pageSize = 50;"), "50-record page size is preserved");
check(route.includes("pagination.page_size === 50"), "response page size is verified against the 50-record contract");
check(route.includes("requestedPage,\n                pageSize,\n                undefined,\n                SYSTEM_EVIDENCE_TYPES,"), "records request preserves workspace/page/size/system-type parameters");
check(route.includes("matchesSystemTab(record, activeTab)"), "existing system category filtering remains client-side");
check(route.includes("isTerminalRecord"), "terminal metadata classification is preserved");
check(route.includes("getProviderReference"), "provider reference fallback remains intact");
check(route.includes("record.canonical_evidence_id"), "canonical evidence IDs remain displayed");
check(route.includes("record.evidence_hash"), "evidence hash remains displayed");
check(route.includes("record.lifecycle"), "lifecycle presentation remains intact");
check(route.includes("provider_platform"), "provider platform remains displayed");
check(route.includes("formatWorkspaceDateTime"), "workspace timezone formatting remains intact");
check(route.includes("/evidence-explorer/${encodeURIComponent("), "canonical evidence links remain encoded");
check(route.includes("Previous") && route.includes("Next"), "pagination controls remain present");
check(route.includes("records found") && route.includes("activeTabLabel.toLowerCase()"), "source-backed empty-state copy remains present");
check(!route.includes("fetch("), "route continues to use the centralized API client");
check(!/\.post|\.put|\.patch|\.delete/i.test(route), "no record mutation method is introduced");

// Protected contracts: page gate and backend remain authoritative.
check(api.includes("getV2EvidenceRegistryPage: async ("), "typed paginated registry method remains available");
check(api.includes("getV2EvidenceRegistrySummary: async ("), "typed summary method remains available");
check(layout.includes('feature.evidence.registry.page.system_records.access'), "existing System Records page entitlement key is preserved");
check(layout.includes("EntitlementPageGate"), "existing System Records entitlement gate remains active");
check(banner.includes('title = "Access restricted"'), "shared banner authorization copy remains intact");
check(backendRoute.includes("Depends(require_registry_core_access)"), "backend router retains registry-core entitlement enforcement");
check(backendRoute.includes('require_v2_domain_access("evidence_registry", "read_only")'), "backend retains read-only workspace domain authorization");
check(backendRoute.includes("@with_workspace_rls_context"), "backend registry reads retain workspace RLS context");
check(backendGuard.includes('REGISTRY_CORE_ENTITLEMENT = "feature.evidence.registry.core"'), "canonical registry core key remains exact");
check(backendRls.includes("verified_workspace_rls_scope"), "workspace RLS scope implementation remains unchanged");
check(backendAuthorization.includes("require_v2_domain_access"), "Authorization V2 dependencies remain unchanged");

console.log(`Evidence Registry System Records page-state regression: PASS (${assertions} assertions)`);
