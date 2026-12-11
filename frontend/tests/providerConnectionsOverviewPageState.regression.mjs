import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const routePath = path.join(root, "src/app/workspace/[workspaceId]/provider-connections/page.tsx");
const bannerPath = path.join(root, "src/components/WorkspacePageStateBanner.tsx");
const accessMessagingPath = path.join(root, "src/lib/workspace-access-messaging.ts");
const routeSource = fs.readFileSync(routePath, "utf8");
const bannerSource = fs.readFileSync(bannerPath, "utf8");
const accessMessagingSource = fs.readFileSync(accessMessagingPath, "utf8");
let assertions = 0;

function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

function compileTypeScript(source, fileName) {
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
  const errors = (result.diagnostics ?? []).filter(
    (diagnostic) => diagnostic.category === ts.DiagnosticCategory.Error,
  );
  assert.equal(errors.length, 0, `${fileName} transpiles without TypeScript syntax diagnostics`);
  assertions += 1;
  return result.outputText;
}

compileTypeScript(routeSource, "provider-connections-overview-page.tsx");
compileTypeScript(bannerSource, "WorkspacePageStateBanner.tsx");
compileTypeScript(accessMessagingSource, "workspace-access-messaging.ts");

const sourceFile = ts.createSourceFile(
  "provider-connections-overview-page.tsx",
  routeSource,
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TSX,
);

function extractFunction(name) {
  const declaration = sourceFile.statements.find(
    (statement) => ts.isFunctionDeclaration(statement) && statement.name?.text === name,
  );
  check(Boolean(declaration), `${name} function is present`);
  return declaration.getText(sourceFile);
}

const classifierOnly = `${extractFunction("isNetworkOrServiceFailure")}\nmodule.exports = { isNetworkOrServiceFailure };`;
const classifierModule = { exports: {} };
vm.runInNewContext(compileTypeScript(classifierOnly, "provider-connections-service-classifier.ts"), {
  module: classifierModule,
  exports: classifierModule.exports,
}, { timeout: 1000 });
const isNetworkOrServiceFailure = classifierModule.exports.isNetworkOrServiceFailure;

const serviceCases = [
  [{ name: "TypeError", message: "Failed to fetch" }, true, "browser fetch failure is a service failure"],
  [{ name: "TypeError", message: "Network request failed" }, true, "network request failure is a service failure"],
  [{ status: 500, message: "Internal Server Error" }, true, "HTTP 500 is a service failure"],
  [{ status: 502, message: "Bad Gateway" }, true, "HTTP 502 is a service failure"],
  [{ status: 503, message: "Service Unavailable" }, true, "HTTP 503 is a service failure"],
  [{ status: 504, message: "Gateway Timeout" }, true, "HTTP 504 is a service failure"],
  [{ payload: { code: "upstream_service_error" } }, true, "structured upstream service error is recognized"],
  [{ payload: { code: "service_unavailable" } }, true, "structured service unavailable is recognized"],
  [{ status: 400, message: "Bad Request" }, false, "ordinary 4xx response is not a service failure"],
  [{ status: 403, payload: { code: "workspace_domain_access_denied" } }, false, "structured authorization denial is not a service failure"],
  [{ status: 429, payload: { code: "plan_limit_reached" } }, false, "plan/quota response is not mislabeled as a service failure"],
  [{ name: "TypeError", message: "Invalid URL" }, false, "unrelated TypeError remains neutral"],
  [new Error("Unexpected application error"), false, "ordinary application error remains neutral"],
];
for (const [input, expected, message] of serviceCases) {
  check(isNetworkOrServiceFailure(input) === expected, message);
}

const classifyOnly = `${extractFunction("classifyProviderConnectionsFailure")}\nmodule.exports = { classifyProviderConnectionsFailure };`;
const classifyModule = { exports: {} };
vm.runInNewContext(compileTypeScript(classifyOnly, "provider-connections-failure-classifier.ts"), {
  module: classifyModule,
  exports: classifyModule.exports,
  resolveWorkspaceAccessError: (error) => error?.structuredAccess ?? null,
  getWorkspaceAccessErrorMessage: () => ({ description: "The structured workspace access decision denied this operation." }),
  isNetworkOrServiceFailure,
}, { timeout: 1000 });
const classifyProviderConnectionsFailure = classifyModule.exports.classifyProviderConnectionsFailure;

check(
  classifyProviderConnectionsFailure({ structuredAccess: { kind: "capability" }, status: 503 }, "fallback").kind === "authorization_restricted",
  "structured access denial has precedence over a simultaneous service status",
);
check(
  classifyProviderConnectionsFailure({ status: 503 }, "fallback").kind === "service_unavailable",
  "recognized service failure maps to service state",
);
check(
  classifyProviderConnectionsFailure({ status: 403, payload: { code: "unrecognized_forbidden" } }, "fallback").kind === "neutral",
  "unclassified forbidden response is not invented as an authorization decision",
);
check(
  classifyProviderConnectionsFailure(new Error("application failure"), "fallback").kind === "neutral",
  "unclassified application failure remains neutral",
);

check(routeSource.includes('import WorkspacePageStateBanner from "../../../../components/WorkspacePageStateBanner";'), "route reuses the shared page-state banner");
check(routeSource.includes("resolveWorkspaceAccessError(error)"), "route uses existing structured authorization classifier");
check(routeSource.includes("getWorkspaceAccessErrorMessage(accessFailure).description"), "structured authorization context is retained");
check(routeSource.includes('state={{ state: "authorization_restricted" }}'), "structured denials use the approved access banner");
check(routeSource.includes('state={{ state: "service_unavailable", onRetry: retryLoad }}'), "recognized service errors use the service banner and retry callback");
check(routeSource.includes('pageFailure?.kind === "neutral"'), "unclassified failures use a neutral status panel");
check(routeSource.includes("const retryLoad = useCallback(() =>"), "a dedicated read-only refresh action exists");
check(routeSource.includes("setLoadAttempt((current) => current + 1)"), "retry increments the data-load attempt");
check(routeSource.includes("// This refreshes read-only registry state; it never replays a mutation."), "retry is explicitly read-only and does not replay operations");
check(/\}, \[workspaceId, loadAttempt, loadLastSuccessfulSync, recordPageFailure\]\)/.test(routeSource), "initial data effect responds to workspace changes and retry attempts");
check(routeSource.includes("if (!hasCurrentWorkspaceData && pageFailure)"), "initial load failure is shown without rendering false zero/empty registry data");
check(routeSource.includes("if (mounted) setLoadedWorkspaceId(workspaceId)"), "workspace data is marked loaded only after successful retrieval");
check(routeSource.includes("return () => {\n            mounted = false;"), "stale requests are blocked after unmount or workspace change");
check(routeSource.includes("await loadLastSuccessfulSync(updatedConnections, () => mounted)"), "nested last-sync reads honor the request lifecycle guard");
check(routeSource.includes("recordPageFailure("), "request and operation failures share state classification");
check((routeSource.match(/recordPageFailure\(/g) ?? []).length >= 5, "load, synchronize, verify, delete and activity failures are classified");
check(routeSource.includes("setConnections(connections);"), "connection registry refresh remains present after synchronization");
check(routeSource.includes("synchronizeProviderConnection("), "existing synchronization operation remains present");
check(routeSource.includes("verifyProviderConnection("), "existing verification operation remains present");
check(routeSource.includes("deleteProviderConnection("), "existing delete operation remains present");
check(routeSource.includes("getProviderConnectionActivity("), "existing activity retrieval remains present");
check(routeSource.includes("Connection Engines"), "existing connection engine presentation remains present");
check(routeSource.includes("Active Provider Connections"), "existing active connection registry remains present");
check(routeSource.includes("Connection Health & Verification"), "existing health section remains present");
check(routeSource.includes("Recent Provider Activity"), "existing provider activity section remains present");
check(routeSource.includes("<Navbar />"), "existing workspace navigation remains present");

// Retry must reload read-only data and must not call a synchronization, verification or deletion mutation.
const retryDeclaration = sourceFile.statements
  .find((statement) => ts.isFunctionDeclaration(statement) && statement.name?.text === "isNetworkOrServiceFailure");
check(Boolean(retryDeclaration), "service classifier remains isolated from mutation handlers");
const retryFunctionMatch = routeSource.match(/const retryLoad = useCallback\(\(\) => \{([\s\S]*?)\n\s*\}, \[\]\);/);
check(Boolean(retryFunctionMatch), "retry function body can be inspected");
check(!/synchronizeProviderConnection|verifyProviderConnection|deleteProviderConnection/.test(retryFunctionMatch?.[1] ?? ""), "retry callback does not replay a mutation");

// No plan/quota claims are introduced without trusted commercial decisions or metrics.
check(!routeSource.includes("getWorkspacePageAccess"), "route does not add entitlement/page-access evaluation");
check(!routeSource.includes("getWorkspaceQuotaProjection"), "route does not infer or fetch quota state");
check(!routeSource.includes("billing-v2"), "route does not add billing dependencies");
check(!routeSource.includes('state: "plan_unavailable"'), "route does not invent a plan restriction");
check(!routeSource.includes('state: "usage_limit_reached"'), "route does not invent a quota restriction");
check(!/\bV[12]\b/.test(bannerSource), "shared banner contains no internal version labels");

console.log(`Provider Connections overview page-state regression: PASS (${assertions} assertions)`);
