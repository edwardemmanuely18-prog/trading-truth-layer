import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const routePath = path.join(root, "src/app/workspace/[workspaceId]/evidence-acquisition/page.tsx");
const bannerPath = path.join(root, "src/components/WorkspacePageStateBanner.tsx");
const routeSource = fs.readFileSync(routePath, "utf8");
const bannerSource = fs.readFileSync(bannerPath, "utf8");
const accessNoticePath = path.join(root, "src/components/WorkspaceAccessNotice.tsx");
const accessNoticeSource = fs.readFileSync(accessNoticePath, "utf8");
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

// Compile the complete changed route and the shared state component for TSX syntax integrity.
compileTypeScript(routeSource, "evidence-acquisition-page.tsx");
compileTypeScript(bannerSource, "WorkspacePageStateBanner.tsx");

// Exercise the exact transient-failure classifier used by the route.
const sourceFile = ts.createSourceFile(
  "evidence-acquisition-page.tsx",
  routeSource,
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TSX,
);
const classifier = sourceFile.statements.find(
  (statement) => ts.isFunctionDeclaration(statement) && statement.name?.text === "isNetworkOrServiceFailure",
);
check(Boolean(classifier), "Evidence Acquisition route defines its network/service classifier");
const classifierModule = { exports: {} };
const classifierOnly = `${classifier.getText(sourceFile)}\nmodule.exports = { isNetworkOrServiceFailure };`;
vm.runInNewContext(compileTypeScript(classifierOnly, "service-failure-classifier.ts"), {
  module: classifierModule,
  exports: classifierModule.exports,
}, { timeout: 1000 });
const isNetworkOrServiceFailure = classifierModule.exports.isNetworkOrServiceFailure;

const serviceCases = [
  [{ name: "TypeError", message: "Failed to fetch" }, true, "browser fetch failure is a service/network failure"],
  [{ name: "TypeError", message: "Network request failed" }, true, "network request failure is a service/network failure"],
  [{ status: 503, message: "Service Unavailable" }, true, "HTTP 503 is a service failure"],
  [{ status: 502, message: "Bad Gateway" }, true, "HTTP 502 is a service failure"],
  [{ status: 504, message: "Gateway Timeout" }, true, "HTTP 504 is a service failure"],
  [{ payload: { code: "upstream_service_error" } }, true, "structured upstream service error is recognized"],
  [{ payload: { code: "service_unavailable" } }, true, "structured service unavailable error is recognized"],
  [{ status: 400, message: "Bad Request" }, false, "ordinary client errors are not mislabeled as service outages"],
  [{ status: 403, payload: { code: "workspace_domain_access_denied" } }, false, "authorization denials are not service failures"],
  [{ status: 429, payload: { code: "plan_limit_reached" } }, false, "quota/plan restrictions are not mislabeled as service failures"],
  [{ name: "TypeError", message: "Invalid URL" }, false, "unrelated TypeErrors are not classified as network failures"],
  [new Error("Unexpected application error"), false, "ordinary application errors remain outside the service state"],
];
for (const [input, expected, message] of serviceCases) {
  check(isNetworkOrServiceFailure(input) === expected, message);
}

// Preserve the approved split: structured authorization denials use WorkspaceAccessNotice;
// transient service failures use the shared page-state banner with a real retry callback.
check(routeSource.includes("resolveWorkspaceAccessError(error)"), "existing structured authorization classifier remains in use");
check(routeSource.includes("{accessFailure ? ("), "authorization denial retains precedence over service failure");
check(routeSource.includes("<WorkspaceAccessNotice failure={accessFailure} />"), "structured access failures use the approved WorkspaceAccessNotice component");
check(accessNoticeSource.includes("getWorkspaceAccessErrorMessage(failure)"), "access notice resolves the structured authorization message");
check(accessNoticeSource.includes("{message.description}"), "access notice presents the structured authorization description");
check(!routeSource.includes('state={{ state: "authorization_restricted" }}'), "authorization denial is not recast as a generic page-state banner");
check(routeSource.includes("!access && isNetworkOrServiceFailure(error)"), "service state is selected only when no structured authorization denial exists");
// Plan and quota states require separate trusted commercial contracts and are not guessed here.
check(!routeSource.includes("getWorkspacePageAccess"), "route does not introduce new page-entitlement evaluation");
check(!routeSource.includes("getWorkspaceQuotaProjection"), "route does not fetch or infer quota state");
check(!routeSource.includes("billing-v2"), "route does not add billing dependencies");
check(!routeSource.includes("state: \"plan_unavailable\""), "route does not invent plan-restriction state without verified plan data");
check(!routeSource.includes("state: \"usage_limit_reached\""), "route does not invent quota state without verified usage data");

// The shared banner's user-facing copy must remain free of internal version labels.
check(!/\bV[12]\b/.test(bannerSource), "shared banner contains no internal version labels");

console.log(`Evidence Acquisition page-state regression: PASS (${assertions} assertions)`);
