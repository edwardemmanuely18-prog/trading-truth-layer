import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const routePath = path.join(root, "src/app/workspace/[workspaceId]/claim-operations/evidence-review/page.tsx");
const helperPath = path.join(root, "src/components/claim-operations/claimOperationsPageState.ts");
const shellPath = path.join(root, "src/components/claim-operations/ClaimOperationsShell.tsx");
const bannerPath = path.join(root, "src/components/WorkspacePageStateBanner.tsx");
const accessPath = path.join(root, "src/lib/workspace-access-messaging.ts");
const routeLayoutPath = path.join(root, "src/app/workspace/[workspaceId]/claim-operations/evidence-review/layout.tsx");
const pageGatePath = path.join(root, "src/components/entitlement/EntitlementPageGate.tsx");
const billingContractPath = path.join(root, "src/lib/billing-v2-contracts.ts");
const billingApiPath = path.join(root, "src/lib/billing-v2-api.ts");
const apiPath = path.join(root, "src/lib/api.ts");

const routeSource = fs.readFileSync(routePath, "utf8");
const helperSource = fs.readFileSync(helperPath, "utf8");
const shellSource = fs.readFileSync(shellPath, "utf8");
const bannerSource = fs.readFileSync(bannerPath, "utf8");
const accessSource = fs.readFileSync(accessPath, "utf8");
const routeLayoutSource = fs.readFileSync(routeLayoutPath, "utf8");
const pageGateSource = fs.readFileSync(pageGatePath, "utf8");
const billingContractSource = fs.readFileSync(billingContractPath, "utf8");
const billingApiSource = fs.readFileSync(billingApiPath, "utf8");
const apiSource = fs.readFileSync(apiPath, "utf8");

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

compileTypeScript(routeSource, "evidence-review-page.tsx");
const compiledHelper = compileTypeScript(helperSource, "claimOperationsPageState.ts");
compileTypeScript(shellSource, "ClaimOperationsShell.tsx");
compileTypeScript(bannerSource, "WorkspacePageStateBanner.tsx");
compileTypeScript(accessSource, "workspace-access-messaging.ts");

// Execute the actual shared read-failure resolver with the existing structured
// access contract isolated behind a test double. The dependency hashes are
// independently guarded by the installer.
const helperModule = { exports: {} };
const helperRequire = (specifier) => {
  if (specifier === "@/lib/workspace-access-messaging") {
    return {
      resolveWorkspaceAccessError(error) {
        const code = error?.payload?.code;
        return code === "workspace_domain_access_denied"
          ? { kind: "domain_access" }
          : null;
      },
      getWorkspaceAccessErrorMessage() {
        return {
          description: "Evidence Review access is restricted.",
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
const isNetworkOrServiceFailure = helperModule.exports.isNetworkOrServiceFailure;

const serviceCases = [
  [{ name: "TypeError", message: "Failed to fetch" }, true, "browser fetch failure is recognized"],
  [{ name: "TypeError", message: "Network request failed" }, true, "network request failure is recognized"],
  [{ status: 500, message: "Internal Server Error" }, true, "HTTP 500 is recognized"],
  [{ status: 502, message: "Bad Gateway" }, true, "HTTP 502 is recognized"],
  [{ status: 503, message: "Service Unavailable" }, true, "HTTP 503 is recognized"],
  [{ status: 504, message: "Gateway Timeout" }, true, "HTTP 504 is recognized"],
  [{ payload: { code: "upstream_service_error" } }, true, "structured upstream service failure is recognized"],
  [{ payload: { code: "service_unavailable" } }, true, "structured service-unavailable failure is recognized"],
  [{ status: 400, message: "Bad Request" }, false, "HTTP 400 is not a service outage"],
  [{ status: 403, payload: { code: "workspace_domain_access_denied" } }, false, "structured access denial is not a service outage"],
  [{ status: 429, payload: { code: "plan_limit_reached" } }, false, "quota denial is not a service outage"],
  [{ message: "Invalid URL" }, false, "unrelated request errors remain neutral"],
  [new Error("Unexpected application error"), false, "ordinary application errors remain neutral"],
  [{ status: 503, payload: { code: "sandbox_claim_isolation_not_available" } }, false, "sandbox not-activated state remains neutral"],
  [{ status: 503, payload: { code: "claim_execution_scope_unavailable" } }, false, "execution-scope unavailability remains neutral"],
  [{ status: 503, payload: { code: "entitlements_v2_disabled" } }, false, "commercial rollout-disabled state remains neutral"],
  [{ status: 503, payload: { code: "usage_metering_v2_disabled" } }, false, "usage-metering rollout-disabled state remains neutral"],
];
for (const [input, expected, message] of serviceCases) {
  check(isNetworkOrServiceFailure(input) === expected, message);
}

const authorizationFailure = resolveReadFailure(
  { status: 403, payload: { code: "workspace_domain_access_denied" } },
  "Evidence Review",
);
check(authorizationFailure?.state === "authorization_restricted", "structured authorization decision maps to access restriction");
check(authorizationFailure?.context.includes("Contact the workspace administrator"), "authorization detail retains approved next-step wording");

const transportFailure = resolveReadFailure(
  { name: "TypeError", message: "Failed to fetch" },
  "Evidence Review",
);
check(transportFailure?.state === "service_unavailable", "network failure maps to service unavailable");
check(transportFailure?.context === "Evidence Review could not be retrieved.", "service context identifies Evidence Review");

const serverFailure = resolveReadFailure({ status: 503 }, "Evidence Review");
check(serverFailure?.state === "service_unavailable", "HTTP 503 maps to service unavailable");
const neutralFeature = resolveReadFailure(
  { status: 503, payload: { code: "claim_execution_scope_unavailable" } },
  "Evidence Review",
);
check(neutralFeature === null, "known unavailable execution scope remains neutral");
const ordinaryFailure = resolveReadFailure(
  { status: 422, payload: { detail: "The requested claim version is invalid." } },
  "Evidence Review",
);
check(ordinaryFailure === null, "unclassified validation failures retain existing page-local treatment");

// Route-to-shell integration and retry lifecycle.
check(routeSource.includes('resolveClaimOperationsReadFailure(cause, "Evidence Review")'), "both canonical and materialized reads use the shared resolver");
check(routeSource.includes('type ClaimOperationsReadFailure'), "route uses the typed shared failure contract");
check(routeSource.includes('useState<ClaimOperationsReadFailure | null>(null)'), "route stores a nullable classified read failure");
check(routeSource.includes("const lastRequest = useRef<"), "route retains the exact last claim/version request for retry");
check(routeSource.includes("lastRequest.current = nextRequest"), "route records the request that actually failed or succeeded");
check(routeSource.includes("if (!isSameRequest) setReadFailure(null)"), "new claim selection clears a prior request failure but same-request retry preserves it");
check(routeSource.includes("setReadFailure(null);"), "successful materialized hydration clears the prior page-state banner");
check(routeSource.includes("function retryPageState()"), "route defines a retry callback");
check((routeSource.match(/setReadFailure\(null\);\s*setError\(\s*"A positive (?:internal claim ID|version number) is required\./g) ?? []).length === 2, "invalid claim or version input clears a prior request failure before showing validation feedback");
check(/void loadCanonicalReview\(\s*request\.claimId,\s*request\.claimType,\s*request\.versionNumber/.test(routeSource), "retry repeats the same claim id, type and version");
check(routeSource.includes('pageStateContext={readFailure?.context}'), "route passes classified detail into common banner");
check(routeSource.includes('readFailure?.state === "authorization_restricted"'), "authorization banner state is mapped explicitly");
check(routeSource.includes('readFailure?.state === "service_unavailable"'), "service banner state is mapped explicitly");
check(routeSource.includes("? retryPageState"), "retry is exposed only for the service-unavailable state");
check(routeSource.includes(") : error && !readFailure ? ("), "classified errors use the common banner instead of the old misleading red error panel");
check(routeSource.includes("setResult(canonical);"), "canonical Plane A result remains visible while materialized state loads");
check(routeSource.includes("setResult(materialized);"), "successful Plane B hydration replaces canonical response with the materialized response");
check(routeSource.includes("setSnapshotError("), "existing snapshot-unavailable detail remains available");

// Preserve the deliberate two-stage review contract and stale-request guard.
check(/getUcsV2Claim\([\s\S]{0,220}?false\s*\)/.test(routeSource), "canonical Plane A request remains separate from materialization");
check(/getUcsV2Claim\([\s\S]{0,220}?true\s*\)/.test(routeSource), "materialized Plane B request remains a separate read");
check((routeSource.match(/if \(requestId !== requestSequence\.current\) return;/g) ?? []).length >= 3, "stale canonical and materialized request results are ignored");
const snapshotCatchStart = routeSource.indexOf("      } catch (cause) {", routeSource.indexOf("const materialized = await api.getUcsV2Claim"));
const snapshotCatchEnd = routeSource.indexOf("      } finally {", snapshotCatchStart);
const snapshotCatchBlock = routeSource.slice(snapshotCatchStart, snapshotCatchEnd);
check(snapshotCatchStart >= 0 && !snapshotCatchBlock.includes("setResult(null)"), "Plane B failure does not erase the valid canonical Plane A record");
check(!/api\.(create|update|delete|publish|lock|verify)[A-Za-z0-9_]*/.test(routeSource), "Evidence Review retry does not invoke mutation APIs");
check(!routeSource.includes("getWorkspaceUsage"), "Evidence Review does not introduce a quota/usage read");
check(!routeSource.includes("billing-v2"), "Evidence Review does not introduce Billing V2 reads");
check(!routeSource.includes("getWorkspacePageAccess"), "Evidence Review does not add a duplicate page-entitlement decision");
check(!routeSource.includes('state: "plan_unavailable"'), "Evidence Review does not infer a plan restriction");
check(!routeSource.includes('state: "usage_limit_reached"'), "Evidence Review does not infer a quota restriction");
check(routeSource.includes('current="evidence-review"'), "existing Evidence Review shell identity remains in place");

// Existing route gate and contracts remain present; this batch is presentation-only.
check(routeLayoutSource.includes("EntitlementPageGate"), "existing Evidence Review layout still uses its original entitlement gate");
check(pageGateSource.includes("useWorkspacePageAccessV2"), "existing page gate implementation remains available");
check(billingContractSource.includes("isPageAccessGranted"), "existing page access decision contract remains available");
check(billingApiSource.includes("getPageAccessDecision"), "existing billing decision API remains available");
check(apiSource.includes("getUcsV2Claim"), "existing canonical claim API client remains available");
check(accessSource.includes("export function resolveWorkspaceAccessError"), "existing structured workspace access classifier remains intact");
check(shellSource.includes("pageState?: WorkspacePageState | null"), "common Claim Operations shell accepts page-state presentation");
check(shellSource.includes("onPageStateRetry?: () => void"), "common Claim Operations shell accepts retry callback");
check(bannerSource.includes('title = "Access restricted"'), "shared authorization copy remains unchanged");
check(bannerSource.includes('title = "Service unavailable"'), "shared service copy remains unchanged");
check(bannerSource.includes("onClick={state.onRetry}"), "shared retry button remains actionable");
check(!/\bV[12]\b/.test(bannerSource), "shared banner contains no internal version labels in user-facing copy");

console.log(`Evidence Review page-state regression: PASS (${assertions} assertions)`);
