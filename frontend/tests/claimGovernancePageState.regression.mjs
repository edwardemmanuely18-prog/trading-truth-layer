import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const routePath = path.join(root, "src/app/workspace/[workspaceId]/claim-operations/governance/page.tsx");
const shellPath = path.join(root, "src/components/claim-operations/ClaimOperationsShell.tsx");
const bannerPath = path.join(root, "src/components/WorkspacePageStateBanner.tsx");
const helperPath = path.join(root, "src/components/claim-operations/claimOperationsPageState.ts");
const accessPath = path.join(root, "src/lib/workspace-access-messaging.ts");
const pageGatePath = path.join(root, "src/components/entitlement/EntitlementPageGate.tsx");
const parentLayoutPath = path.join(root, "src/app/workspace/[workspaceId]/claim-operations/layout.tsx");
const billingContractPath = path.join(root, "src/lib/billing-v2-contracts.ts");
const billingApiPath = path.join(root, "src/lib/billing-v2-api.ts");
const backendEntitlementsPath = path.join(root, "../backend/app/api/routes/entitlements_v2.py");
const backendAuthorizationPath = path.join(root, "../backend/app/api/authorization_v2_deps.py");
const backendClaimOperationsPath = path.join(root, "../backend/app/api/routes/claim_operations_v2.py");

const route = fs.readFileSync(routePath, "utf8");
const shell = fs.readFileSync(shellPath, "utf8");
const banner = fs.readFileSync(bannerPath, "utf8");
const helper = fs.readFileSync(helperPath, "utf8");
const access = fs.readFileSync(accessPath, "utf8");
const gate = fs.readFileSync(pageGatePath, "utf8");
const parentLayout = fs.readFileSync(parentLayoutPath, "utf8");
const billingContract = fs.readFileSync(billingContractPath, "utf8");
const billingApi = fs.readFileSync(billingApiPath, "utf8");
const backendEntitlements = fs.readFileSync(backendEntitlementsPath, "utf8");
const backendAuthorization = fs.readFileSync(backendAuthorizationPath, "utf8");
const backendClaimOperations = fs.readFileSync(backendClaimOperationsPath, "utf8");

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

compile(route, "claim-governance-page.tsx");
compile(shell, "ClaimOperationsShell.tsx");
compile(banner, "WorkspacePageStateBanner.tsx");
compile(helper, "claimOperationsPageState.ts");
compile(access, "workspace-access-messaging.ts");

// Exact classifier logic: known execution-scope / feature activation cases stay neutral.
const helperAst = ts.createSourceFile("claimOperationsPageState.ts", helper, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
const classifierDeclaration = helperAst.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === "isNetworkOrServiceFailure");
check(Boolean(classifierDeclaration), "shared Claim Operations service classifier exists");
const classifierModule = { exports: {} };
const classifierCode = `${classifierDeclaration.getText(helperAst)}\nmodule.exports = { isNetworkOrServiceFailure };`;
vm.runInNewContext(compile(classifierCode, "claim-governance-service-classifier.ts"), { module: classifierModule, exports: classifierModule.exports }, { timeout: 1000 });
const isServiceFailure = classifierModule.exports.isNetworkOrServiceFailure;
for (const [input, expected, label] of [
  [{ name: "TypeError", message: "Failed to fetch" }, true, "transport failure is recognized"],
  [{ status: 500 }, true, "HTTP 500 is a service failure"],
  [{ status: 502 }, true, "HTTP 502 is a service failure"],
  [{ status: 503 }, true, "HTTP 503 is a service failure"],
  [{ status: 504 }, true, "HTTP 504 is a service failure"],
  [{ status: 403, payload: { code: "workspace_domain_access_denied" } }, false, "authorization denial is not a service failure"],
  [{ status: 429, payload: { code: "plan_limit_reached" } }, false, "quota restriction is not a service failure"],
  [{ status: 503, payload: { code: "claim_execution_scope_unavailable" } }, false, "known execution-scope unavailability remains neutral"],
  [{ status: 503, payload: { code: "entitlements_v2_disabled" } }, false, "unactivated entitlement rollout remains neutral"],
  [new Error("ordinary validation error"), false, "ordinary application error remains neutral"],
]) {
  check(isServiceFailure(input) === expected, label);
}

// Governance API errors retain the HTTP code and full structured response for both access and service classifiers.
check(route.includes("class GovernanceApiError extends Error"), "Governance defines a structured API error type");
check(route.includes("readonly status: number"), "Governance API error retains HTTP status");
check(route.includes("readonly payload: unknown"), "Governance API error retains the response payload");
check(route.includes("readonly rawBody: unknown"), "Governance API error retains raw body for shared access parsing");
check(route.includes("const normalizedPayload = detailRecord"), "nested API detail codes are normalized before service/access classification");
check(route.includes("body,\n    );"), "original response body remains preserved for structured authorization parsing");
check(route.includes("throw new GovernanceApiError("), "failed HTTP responses throw the structured error object");
check(route.includes("response.status"), "request classifier receives the actual HTTP response status");
check(route.includes("resolveClaimOperationsReadFailure(cause, \"Governance history\")"), "history read uses the established structured failure classifier");
check(route.includes("resolveWorkspaceAccessError(error)"), "governance mutation errors use the canonical access classifier");
check(route.includes("type GovernanceActionFailure ="), "governance action failure keeps context separate from the banner's typed state");
check(route.includes("toGovernanceWorkspacePageState(failure)"), "mutation outcomes are converted to the exact discriminated banner union");
check(route.includes("isNetworkOrServiceFailure(error)"), "governance mutation errors only classify recognized transport/service failures");

// The shared route shell now includes Governance without replacing its existing page shell identity.
check(shell.includes('| "governance";'), "Claim Operations shell exposes the Governance subdomain");
check(shell.includes('governance: "Governance"'), "Governance has its own route label");
check(shell.includes('governance: "Governance Control"'), "Governance has its own control-plane context");
check(shell.includes("<WorkspacePageStateBanner"), "shared shell still renders the page-state banner");
check(shell.includes("pageState?: WorkspacePageState | null"), "shared shell retains the typed state contract");
check(shell.includes("onRetry: onPageStateRetry"), "shared service retry callback remains wired");
check(route.includes('current="governance"'), "Governance route uses the shared Claim Operations shell");
check(route.includes("pageState={pageState}"), "Governance passes shared page state into the shell");
check(route.includes("pageStateContext={pageStateContext}"), "Governance passes verified context into the shell");
check(route.includes('pageStateSource === "history_read"'), "banner retry is offered only for a retryable history GET failure");
check(route.includes("onPageStateRetry={pageState?.state === \"service_unavailable\" && pageStateSource === \"history_read\" ? () => void load() : undefined}"), "banner retry cannot replay a governance write");
check(route.includes("current=\"governance\""), "Governance route preserves shared navigation state");

// History GET is scope-safe and retry is read-only.
check(route.includes("const currentHistoryScopeKey = `${workspaceId}:${claimId}:${version}:${claimType}`"), "history is keyed to exact workspace/claim/version/type context");
check(route.includes("const currentHistory = historyScopeKey === currentHistoryScopeKey ? history : null"), "prior claim history cannot appear under a different claim context");
check(!route.includes("history.approvals") && !route.includes("history.challenges") && !route.includes("history.disputes") && !route.includes("history.reviews") && !route.includes("history[key].length"), "all rendered governance history reads use the current context-bound snapshot");
check(route.includes("const requestId = ++loadSequence.current"), "history requests carry a monotonically increasing request id");
check(route.includes("if (requestId !== loadSequence.current) return;"), "stale history responses are ignored");
check(route.includes("/ucs/governance/history?${query}"), "history read uses the existing exact claim/version endpoint");
check(route.includes("Refresh"), "manual history refresh remains available");
check(route.includes("onClick={() => void load()}"), "manual refresh repeats only the history GET");
check(route.includes("pageState || error"), "classified history errors do not become false empty records");
check(route.includes("Governance history could not be verified."), "failed initial history read is not presented as a genuine empty history");
check(route.includes("last successful history remains visible"), "failed refresh retains the last successful same-scope history");
check(route.includes("setHistoryScopeKey(requestScopeKey)"), "history snapshot is bound to the requested claim context");
check(route.includes("return () => {\n      // Ignore late responses"), "effect invalidates pending reads on context change or unmount");

// A successful write is persisted independently from Plane B rematerialization.
const resetIndex = route.indexOf("formElement.reset();");
const materializeIndex = route.indexOf("/ucs/materialize?claim_type=", resetIndex);
check(resetIndex >= 0, "governance form resets after a confirmed canonical record create");
check(materializeIndex > resetIndex, "form reset occurs before the independent rematerialization POST");
check(route.includes("The governance record is already persisted"), "rematerialization failure tells the operator the record is already saved");
check(route.includes("do not resubmit the governance form"), "rematerialization failure explicitly prevents duplicate record submission");
check(route.includes("Refresh Governance History to verify whether the record was saved before submitting again."), "ambiguous create response directs a read-only history check before another submit");
check(route.includes('"action_ambiguous_write"'), "ambiguous create response is kept distinct from history read failure");
check(route.includes('"action_rematerialize"'), "rematerialization outcome is kept distinct from governance record persistence");
check(route.includes("method: \"POST\""), "existing governance and rematerialization commands remain explicit POST operations");
check(!route.includes("retryMutation"), "no mutation retry helper was introduced");
check(!route.includes("setInterval"), "no automatic background mutation retry loop was introduced");
check(route.includes("reviews"), "independent review form and records are preserved");
check(route.includes("disputes"), "dispute form and records are preserved");
check(route.includes("challenges"), "challenge form and records are preserved");
check(route.includes("approvals"), "approval form and records are preserved");
check(route.includes("TVS alone calculates"), "TVS ownership of governed scores remains explicit");
check(route.includes("Plane B rematerialized"), "rematerialization confirmation remains visible");

// Safe service next-step override; default approved copy remains unchanged.
check(banner.includes("nextStep?: string"), "service state accepts a context-specific next step");
check(banner.includes('nextStep = cleanText(state.nextStep) ?? "Retry the request.";'), "existing service banner default remains Retry the request");
check(banner.includes('title = "Service unavailable"'), "shared service banner title remains unchanged");
check(banner.includes("TTL could not retrieve the requested information because of a network or service problem."), "shared service banner explanation remains unchanged");
check(!/\bV[12]\b/.test(banner), "shared banner copy contains no internal version labels");

// Preserve the existing entitlement gate and prohibit duplicate commercial logic.
check(parentLayout.includes('entitlementKey="feature.claim_operations.access"'), "Claim Operations parent entitlement gate remains in place");
check(gate.includes("useWorkspacePageAccessV2"), "existing entitlement gate still uses the canonical page-access hook");
check(billingContract.includes("isPageAccessGranted"), "Billing V2 decision contract remains intact");
check(billingApi.includes("getPageAccessDecision"), "Billing V2 page-access API remains intact");
check(!route.includes("billing-v2"), "Governance route introduces no Billing V2 calls");
check(!route.includes("getWorkspacePageAccess"), "Governance route introduces no new page-entitlement decision");
check(!route.includes('state: "plan_unavailable"'), "Governance does not infer plan restrictions");
check(!route.includes('state: "usage_limit_reached"'), "Governance does not infer quota restrictions");
check(backendEntitlements.includes("page_access"), "backend entitlement route remains part of protected dependency set");
check(backendAuthorization.length > 0 && backendClaimOperations.length > 0, "backend authorization and Claim Operations routes are present as protected contracts");
check(access.includes("export function resolveWorkspaceAccessError(error: unknown)"), "existing workspace access classifier remains authoritative");

console.log(`Claim Governance page-state regression: PASS (${assertions} assertions)`);
