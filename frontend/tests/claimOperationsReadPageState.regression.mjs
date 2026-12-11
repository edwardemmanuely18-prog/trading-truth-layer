import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const helperPath = path.join(root, "src/components/claim-operations/claimOperationsPageState.ts");
const shellPath = path.join(root, "src/components/claim-operations/ClaimOperationsShell.tsx");
const libraryPath = path.join(root, "src/app/workspace/[workspaceId]/claim-operations/library/page.tsx");
const schemaPath = path.join(root, "src/app/workspace/[workspaceId]/claim-operations/schema-registry/page.tsx");
const bannerPath = path.join(root, "src/components/WorkspacePageStateBanner.tsx");
const accessPath = path.join(root, "src/lib/workspace-access-messaging.ts");
const entitlementGatePath = path.join(root, "src/components/entitlement/EntitlementPageGate.tsx");
const billingContractPath = path.join(root, "src/lib/billing-v2-contracts.ts");
const billingApiPath = path.join(root, "src/lib/billing-v2-api.ts");

const helperSource = fs.readFileSync(helperPath, "utf8");
const shellSource = fs.readFileSync(shellPath, "utf8");
const librarySource = fs.readFileSync(libraryPath, "utf8");
const schemaSource = fs.readFileSync(schemaPath, "utf8");
const bannerSource = fs.readFileSync(bannerPath, "utf8");
const accessSource = fs.readFileSync(accessPath, "utf8");
const gateSource = fs.readFileSync(entitlementGatePath, "utf8");
const billingContractSource = fs.readFileSync(billingContractPath, "utf8");
const billingApiSource = fs.readFileSync(billingApiPath, "utf8");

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

const compiledHelper = compileTypeScript(helperSource, "claimOperationsPageState.ts");
compileTypeScript(shellSource, "ClaimOperationsShell.tsx");
compileTypeScript(librarySource, "claim-library-page.tsx");
compileTypeScript(schemaSource, "claim-schema-registry-page.tsx");
compileTypeScript(bannerSource, "WorkspacePageStateBanner.tsx");
compileTypeScript(accessSource, "workspace-access-messaging.ts");

// Run the exact service classifier from the captured helper source.
const helperAst = ts.createSourceFile(
  "claimOperationsPageState.ts",
  helperSource,
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TS,
);
const classifierDeclaration = helperAst.statements.find(
  (statement) => ts.isFunctionDeclaration(statement) && statement.name?.text === "isNetworkOrServiceFailure",
);
check(Boolean(classifierDeclaration), "shared Claim Operations helper declares its service classifier");
const classifierModule = { exports: {} };
const classifierOnly = `${classifierDeclaration.getText(helperAst)}\nmodule.exports = { isNetworkOrServiceFailure };`;
vm.runInNewContext(compileTypeScript(classifierOnly, "claim-operations-service-classifier.ts"), {
  module: classifierModule,
  exports: classifierModule.exports,
}, { timeout: 1000 });
const isNetworkOrServiceFailure = classifierModule.exports.isNetworkOrServiceFailure;

const serviceCases = [
  [{ name: "TypeError", message: "Failed to fetch" }, true, "browser fetch failure is recognized"],
  [{ name: "TypeError", message: "Network request failed" }, true, "network request failure is recognized"],
  [{ status: 500, message: "Internal Server Error" }, true, "HTTP 500 is a service failure"],
  [{ status: 502, message: "Bad Gateway" }, true, "HTTP 502 is a service failure"],
  [{ status: 503, message: "Service Unavailable" }, true, "HTTP 503 is a service failure"],
  [{ status: 504, message: "Gateway Timeout" }, true, "HTTP 504 is a service failure"],
  [{ payload: { code: "upstream_service_error" } }, true, "structured upstream service failure is recognized"],
  [{ payload: { code: "service_unavailable" } }, true, "structured service-unavailable failure is recognized"],
  [{ status: 400, message: "Bad Request" }, false, "ordinary HTTP 400 remains outside service state"],
  [{ status: 403, payload: { code: "workspace_domain_access_denied" } }, false, "structured authorization denial is not a service failure"],
  [{ status: 429, payload: { code: "plan_limit_reached" } }, false, "quota restriction is not a service failure"],
  [{ name: "TypeError", message: "Invalid URL" }, false, "unrelated TypeError is not a network failure"],
  [new Error("Unexpected application error"), false, "ordinary application error remains neutral"],
  [{ status: 503, payload: { code: "sandbox_claim_isolation_not_available" } }, false, "unimplemented sandbox isolation remains a neutral unavailable state"],
  [{ status: 503, payload: { code: "claim_execution_scope_unavailable" } }, false, "unavailable execution scope is not mislabeled as network failure"],
  [{ status: 503, payload: { code: "entitlements_v2_disabled" } }, false, "unactivated commercial rollout remains neutral"],
  [{ status: 503, payload: { code: "usage_metering_v2_disabled" } }, false, "unactivated usage metering remains neutral"],
];
for (const [input, expected, message] of serviceCases) {
  check(isNetworkOrServiceFailure(input) === expected, message);
}

// Exercise the composed helper with a test double for the already-tested shared
// structured authorization contract; the real import/hash is separately guarded.
const helperModule = { exports: {} };
const helperRequire = (specifier) => {
  if (specifier === "@/lib/workspace-access-messaging") {
    return {
      resolveWorkspaceAccessError(error) {
        const code = error && error.payload && error.payload.code;
        return code === "workspace_domain_access_denied" ? { kind: "domain_access" } : null;
      },
      getWorkspaceAccessErrorMessage() {
        return {
          description: "Claim Operations access is restricted.",
          nextStep: "Contact the workspace administrator.",
        };
      },
    };
  }
  throw new Error(`Unexpected module import in isolated helper test: ${specifier}`);
};
vm.runInNewContext(compiledHelper, {
  module: helperModule,
  exports: helperModule.exports,
  require: helperRequire,
}, { timeout: 1000 });
const resolveReadFailure = helperModule.exports.resolveClaimOperationsReadFailure;

const authorizationFailure = resolveReadFailure(
  { status: 403, payload: { code: "workspace_domain_access_denied" } },
  "Claim Library",
);
check(authorizationFailure?.state === "authorization_restricted", "structured workspace denial maps to access restriction");
check(authorizationFailure?.context.includes("Contact the workspace administrator"), "authorization context retains existing approved guidance");

const transportFailure = resolveReadFailure(
  { name: "TypeError", message: "Failed to fetch" },
  "Claim Library",
);
check(transportFailure?.state === "service_unavailable", "transport failure maps to service unavailable");
check(transportFailure?.context === "Claim Library could not be retrieved.", "service context uses the correct page label");

const serverFailure = resolveReadFailure({ status: 503 }, "Schema Registry");
check(serverFailure?.state === "service_unavailable", "HTTP service failure maps to shared service state");

const unavailableFeature = resolveReadFailure(
  { status: 503, payload: { code: "claim_execution_scope_unavailable" } },
  "Claim Library",
);
check(unavailableFeature === null, "execution-scope unavailability remains neutral rather than a service outage");

const unclassified = resolveReadFailure(
  { status: 422, payload: { detail: "Invalid filter" } },
  "Claim Library",
);
check(unclassified === null, "validation and other unclassified errors remain with existing neutral handling");

// Shared shell and both route integrations.
check(shellSource.includes('import WorkspacePageStateBanner'), "Claim Operations shell imports the common banner");
check(shellSource.includes("pageState?: WorkspacePageState | null"), "Claim Operations shell accepts an optional presentation state");
check(shellSource.includes("pageStateContext?: string"), "Claim Operations shell accepts contextual copy");
check(shellSource.includes("onPageStateRetry?: () => void"), "Claim Operations shell accepts a read retry callback");
check(shellSource.includes("<WorkspacePageStateBanner"), "Claim Operations shell renders the common banner");
check(shellSource.includes("onRetry: onPageStateRetry"), "service banner retry invokes the route-provided read callback");
check(shellSource.includes("{children}"), "normal Claim Operations page content is retained when no failure state exists");

check(librarySource.includes("resolveClaimOperationsReadFailure(cause, \"Claim Library\")"), "Claim Library uses the shared read failure classifier");
check(librarySource.includes("pageState={pageState}"), "Claim Library sends page state to the common shell");
check(librarySource.includes("onPageStateRetry={readFailure?.state === \"service_unavailable\" ? retryPageState : undefined}"), "Claim Library retry is wired only for service failures");
check(librarySource.includes("void load();"), "Claim Library retry re-runs the existing read-only load");
check(librarySource.includes("// This refreshes the read-only claim registry; it never replays a mutation."), "Claim Library retry is explicitly read-only");
check(librarySource.includes("{readFailure ? null : ("), "Claim Library hides zero/empty registry data after a classified read failure");
check(librarySource.indexOf("setReadFailure(null);", librarySource.indexOf("const payload = await fetchClaimLibrary")) > librarySource.indexOf("const payload = await fetchClaimLibrary"), "Claim Library retains the existing failure banner until a retry succeeds");
check(librarySource.includes("No claims match the current registry filters."), "Claim Library retains the genuine empty-result state after successful reads");
check(librarySource.includes("fetchClaimLibrary(workspaceId"), "Claim Library still uses its existing server-side data request");

check(schemaSource.includes("resolveClaimOperationsReadFailure(cause, \"Schema Registry\")"), "Schema Registry uses the shared read failure classifier");
check(schemaSource.includes("pageStateContext={readFailure?.context}"), "Schema Registry passes verified contextual detail");
check(schemaSource.includes("setLoadAttempt((current) => current + 1)"), "Schema Registry retry triggers a new read attempt");
check(schemaSource.includes("}, [workspaceId, loadAttempt]);"), "Schema Registry request lifecycle observes workspace changes and retry attempts");
check(schemaSource.indexOf("setReadFailure(null);", schemaSource.indexOf("if (!active) return;", schemaSource.indexOf("const [usageResult, claimsResult]"))) > schemaSource.indexOf("if (!active) return;", schemaSource.indexOf("const [usageResult, claimsResult]")), "Schema Registry retains the existing failure banner until both retry reads succeed");
check(schemaSource.includes("return () => {\n      active = false;"), "Schema Registry still prevents stale effects from updating after unmount or retry");
check(schemaSource.includes("{readFailure ? null : ("), "Schema Registry hides zero/empty governance metrics after a classified read failure");
check(schemaSource.includes("api.getWorkspaceUsage(workspaceId)"), "Schema Registry retains its existing usage read contract");
check(schemaSource.includes("api.getWorkspaceClaims(workspaceId)"), "Schema Registry retains its existing claim inventory read contract");

check(accessSource.includes("export function resolveWorkspaceAccessError(error: unknown)"), "the existing structured access classifier is retained");
check(bannerSource.includes('title = "Access restricted"'), "shared authorization wording remains unchanged");
check(bannerSource.includes('title = "Service unavailable"'), "shared service wording remains unchanged");
check(bannerSource.includes("onClick={state.onRetry}"), "shared retry control remains actionable");
check(!/\bV[12]\b/.test(bannerSource), "shared banner user-facing copy contains no internal version labels");

// The change is presentation-only. It must not add or mutate commercial decision logic.
check(!librarySource.includes("billing-v2"), "Claim Library does not add Billing V2 calls");
check(!schemaSource.includes("billing-v2"), "Schema Registry does not add Billing V2 calls");
check(!librarySource.includes("getWorkspacePageAccess"), "Claim Library does not introduce its own page-entitlement decision");
check(!schemaSource.includes("getWorkspacePageAccess"), "Schema Registry does not introduce its own page-entitlement decision");
check(!librarySource.includes('state: "plan_unavailable"'), "Claim Library does not infer plan restrictions");
check(!schemaSource.includes('state: "plan_unavailable"'), "Schema Registry does not infer plan restrictions");
check(!librarySource.includes('state: "usage_limit_reached"'), "Claim Library does not infer quota restrictions");
check(!schemaSource.includes('state: "usage_limit_reached"'), "Schema Registry does not infer quota restrictions");

check(gateSource.includes("useWorkspacePageAccessV2"), "existing commercial page-access hook remains intact");
check(billingContractSource.includes("isPageAccessGranted"), "existing page-access decision contract remains intact");
check(billingApiSource.includes("getPageAccessDecision"), "existing page-access API remains intact");

console.log(`Claim Operations Library and Schema Registry page-state regression: PASS (${assertions} assertions)`);
