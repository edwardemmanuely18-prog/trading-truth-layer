import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const routePath = path.join(root, "src/app/workspace/[workspaceId]/provider-connections/[connectionId]/page.tsx");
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

compileTypeScript(routeSource, "provider-connection-detail-page.tsx");
compileTypeScript(bannerSource, "WorkspacePageStateBanner.tsx");
compileTypeScript(accessMessagingSource, "workspace-access-messaging.ts");

const sourceFile = ts.createSourceFile(
  "provider-connection-detail-page.tsx",
  routeSource,
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TSX,
);
const classifier = sourceFile.statements.find(
  (statement) => ts.isFunctionDeclaration(statement) && statement.name?.text === "isNetworkOrServiceFailure",
);
check(Boolean(classifier), "Provider Connection detail route defines its network/service classifier");
const classifierModule = { exports: {} };
const classifierOnly = `${classifier.getText(sourceFile)}\nmodule.exports = { isNetworkOrServiceFailure };`;
vm.runInNewContext(compileTypeScript(classifierOnly, "provider-connection-service-classifier.ts"), {
  module: classifierModule,
  exports: classifierModule.exports,
}, { timeout: 1000 });
const isNetworkOrServiceFailure = classifierModule.exports.isNetworkOrServiceFailure;

const serviceCases = [
  [{ name: "TypeError", message: "Failed to fetch" }, true, "browser fetch failure is a service/network failure"],
  [{ name: "TypeError", message: "Network request failed" }, true, "network request failure is a service/network failure"],
  [{ status: 500, message: "Internal Server Error" }, true, "HTTP 500 is a service failure"],
  [{ status: 502, message: "Bad Gateway" }, true, "HTTP 502 is a service failure"],
  [{ status: 503, message: "Service Unavailable" }, true, "HTTP 503 is a service failure"],
  [{ status: 504, message: "Gateway Timeout" }, true, "HTTP 504 is a service failure"],
  [{ payload: { code: "upstream_service_error" } }, true, "structured upstream service error is recognized"],
  [{ payload: { code: "service_unavailable" } }, true, "structured service unavailable error is recognized"],
  [{ status: 400, message: "Bad Request" }, false, "ordinary client errors are not service failures"],
  [{ status: 403, payload: { code: "workspace_domain_access_denied" } }, false, "authorization denials are not service failures"],
  [{ status: 429, payload: { code: "plan_limit_reached" } }, false, "quota/plan restrictions are not service failures"],
  [{ name: "TypeError", message: "Invalid URL" }, false, "unrelated TypeErrors are not network failures"],
  [{ message: "Unexpected application error" }, false, "ordinary application errors remain neutral"],
];
for (const [input, expected, message] of serviceCases) {
  check(isNetworkOrServiceFailure(input) === expected, message);
}

check(routeSource.includes('import WorkspacePageStateBanner from "../../../../../components/WorkspacePageStateBanner";'), "route reuses the shared page-state banner");
check(routeSource.includes("resolveWorkspaceAccessError(err)"), "existing structured workspace access classifier is used");
check(routeSource.includes("getWorkspaceAccessErrorMessage(accessFailure).description"), "structured denial context comes from the existing access messaging contract");
check(routeSource.indexOf("const accessFailure = resolveWorkspaceAccessError(err)") < routeSource.indexOf("isNetworkOrServiceFailure(err)"), "authorization classification has precedence over service classification");
check(routeSource.includes('setLoadFailureState("authorization_restricted")'), "structured authorization denial maps to the approved access state");
check(routeSource.includes('setLoadFailureState("service_unavailable")'), "recognized transient failure maps to the service state");
check(routeSource.includes('state: "service_unavailable", onRetry: retryLoad'), "service banner is wired to the request retry action");
check(routeSource.includes('if (error || loadFailureState === "authorization_restricted" || !connection)'), "authorization failures prevent rendering connection details");
check(routeSource.includes('{loadFailureState === "service_unavailable" ? ('), "refresh service failures are shown without discarding an already loaded connection");
check(routeSource.includes("function retryLoad()"), "route provides an explicit retry callback");
check(routeSource.includes("void loadConnection(true)"), "retry re-runs the provider connection detail request");
check(routeSource.includes('role="status"') && routeSource.includes("border-slate-200 bg-white p-10 shadow-sm"), "unclassified failures render a neutral status panel");
check(routeSource.includes("Check the connection address and try loading the details again."), "unclassified failure explanation remains neutral");
check(routeSource.includes("<Navbar />"), "existing workspace navigation remains present");
check(routeSource.includes("getProviderConnection("), "existing provider connection read operation remains present");
check(routeSource.includes("synchronizeProviderConnection("), "existing synchronization operation remains present");
check(routeSource.includes("verifyProviderConnection("), "existing verification operation remains present");
check(routeSource.includes("handleSynchronize()") && routeSource.includes("handleVerify()"), "existing provider action handlers remain present");
check(accessMessagingSource.includes("export function resolveWorkspaceAccessError(error: unknown)"), "shared authorization classifier source contract remains available");
check(bannerSource.includes('title = "Access restricted"'), "shared banner retains approved authorization wording");
check(bannerSource.includes('title = "Service unavailable"'), "shared banner retains approved service wording");
check(bannerSource.includes("onClick={state.onRetry}"), "shared banner retry control invokes its callback");
check(!routeSource.includes("getWorkspacePageAccess"), "route does not add new page entitlement evaluation");
check(!routeSource.includes("getWorkspaceQuotaProjection"), "route does not infer quota state");
check(!routeSource.includes("billing-v2"), "route does not add billing dependencies");
check(!routeSource.includes('state: "plan_unavailable"'), "route does not invent plan state without verified commercial data");
check(!routeSource.includes('state: "usage_limit_reached"'), "route does not invent quota state without verified usage data");
check(!/\bV[12]\b/.test(bannerSource), "shared banner contains no internal version labels");

console.log(`Provider Connection detail page-state regression: PASS (${assertions} assertions)`);
