import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const routePath = path.join(root, "src/app/workspace/[workspaceId]/claim-operations/templates/page.tsx");
const shellPath = path.join(root, "src/components/claim-operations/ClaimOperationsShell.tsx");
const helperPath = path.join(root, "src/components/claim-operations/claimOperationsPageState.ts");
const bannerPath = path.join(root, "src/components/WorkspacePageStateBanner.tsx");
const accessPath = path.join(root, "src/lib/workspace-access-messaging.ts");
const gatePath = path.join(root, "src/components/entitlement/EntitlementPageGate.tsx");
const templatesLayoutPath = path.join(root, "src/app/workspace/[workspaceId]/claim-operations/templates/layout.tsx");
const parentLayoutPath = path.join(root, "src/app/workspace/[workspaceId]/claim-operations/layout.tsx");
const billingContractPath = path.join(root, "src/lib/billing-v2-contracts.ts");
const billingApiPath = path.join(root, "src/lib/billing-v2-api.ts");
const backendEntitlementsPath = path.join(root, "../backend/app/api/routes/entitlements_v2.py");
const backendAuthorizationPath = path.join(root, "../backend/app/api/authorization_v2_deps.py");

const route = fs.readFileSync(routePath, "utf8");
const shell = fs.readFileSync(shellPath, "utf8");
const helper = fs.readFileSync(helperPath, "utf8");
const banner = fs.readFileSync(bannerPath, "utf8");
const access = fs.readFileSync(accessPath, "utf8");
const gate = fs.readFileSync(gatePath, "utf8");
const templatesLayout = fs.readFileSync(templatesLayoutPath, "utf8");
const parentLayout = fs.readFileSync(parentLayoutPath, "utf8");
const billingContract = fs.readFileSync(billingContractPath, "utf8");
const billingApi = fs.readFileSync(billingApiPath, "utf8");
const backendEntitlements = fs.readFileSync(backendEntitlementsPath, "utf8");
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
  const errors = (result.diagnostics ?? []).filter((item) => item.category === ts.DiagnosticCategory.Error);
  assert.equal(errors.length, 0, `${fileName} transpiles without TypeScript syntax diagnostics`);
  assertions += 1;
}

compile(route, "claim-templates-page.tsx");
compile(shell, "ClaimOperationsShell.tsx");
compile(helper, "claimOperationsPageState.ts");
compile(banner, "WorkspacePageStateBanner.tsx");
compile(access, "workspace-access-messaging.ts");

check(route.includes('resolveClaimOperationsReadFailure') && route.includes('isNetworkOrServiceFailure'), "Templates uses the established Claim Operations failure classifier");
check(route.includes('import ClaimOperationsPageShell'), "Templates keeps the existing Claim Operations shell");
check(route.includes('import { Fragment, useCallback, useEffect, useMemo, useRef, useState }'), "Templates uses callback and request generation tracking");
check(route.includes('const [registryError, setRegistryError] = useState("")'), "registry read errors are separated from authoring validation errors");
check(route.includes('const [templatesLoaded, setTemplatesLoaded] = useState(false)'), "registry has an explicit successful-read state");
check(route.includes('const [templatesWorkspaceId, setTemplatesWorkspaceId] = useState<number | null>(null)'), "registry snapshot is scoped to its successful workspace read");
check(route.includes('const loadRequestSequence = useRef(0)'), "out-of-date reads are guarded by a request sequence");
check(route.includes('const pageStateSourceRef = useRef<"registry_read" | "create_mutation" | null>(null)'), "read and mutation state origins are distinguished");
check(route.includes("const applyPageState = useCallback("), "page-state origin updates are centralized in a stable callback");

const readStart = route.indexOf("const loadTemplates = useCallback(async () => {");
const readEnd = route.indexOf("\n  useEffect(() => {", readStart);
check(readStart >= 0 && readEnd > readStart, "template registry read handler is present and delimited");
const readBody = route.slice(readStart, readEnd);
check(readBody.includes("api.getClaimPresets(workspaceId)"), "registry loader calls the existing template registry GET");
check(readBody.includes("resolveClaimOperationsReadFailure("), "registry failure uses structured access/service classification");
check(readBody.includes('"Institutional template registry"'), "registry failure has page-specific context");
check(readBody.includes("requestId !== loadRequestSequence.current"), "stale registry responses cannot update the page");
check(readBody.includes("setTemplatesWorkspaceId(workspaceId)"), "successful read associates the snapshot with the active workspace");
check(readBody.includes("setTemplatesLoaded(true)"), "registry is marked loaded only on a successful read");
check(readBody.includes('applyPageState(failure, "registry_read")'), "structured registry denial/service failure is recorded as a read state");
check(readBody.includes("if (pageStateSourceRef.current === \"registry_read\")"), "successful registry reads clear only registry-originated page state");
check(readBody.includes("Preserve the last successful registry"), "failed refresh explicitly retains prior successful data");
check(!readBody.includes("setTemplates([])"), "failed reads never clear the registry into a false empty result");
check(!readBody.includes("setTemplates(Array.isArray(result) ? (result as TemplateRecord[]) : [])") || readBody.indexOf("setTemplates(Array.isArray(result)") > readBody.indexOf("if (requestId !== loadRequestSequence.current) return"), "template array is assigned only after current request succeeds");

check(route.includes("loadRequestSequence.current += 1"), "workspace changes and unmount invalidate in-flight reads");
check(route.includes("}, [applyPageState, workspaceId]);"), "registry loader callback tracks its workspace and stable page-state handler");
check(route.includes("}, [loadTemplates]);"), "registry effect tracks its memoized loader dependency");
check(route.includes("[applyPageState, workspaceId]"), "registry loader lifecycle follows workspace identity");
check(route.includes("registryReadyForWorkspace = templatesLoaded && templatesWorkspaceId === workspaceId"), "only this workspace's successful registry read is treated as verified");
check(route.includes('const metricValue = (value: number) => registryReadyForWorkspace ? String(value) : "—"'), "metrics do not falsely show zero before current-workspace read success");
check(route.includes("loading && !registryReadyForWorkspace"), "initial or cross-workspace registry load remains in loading state");
check(route.includes("!registryReadyForWorkspace ? ("), "unverified registry read has its own unavailable state instead of empty registry state");
check(route.includes("No builder-ready institutional templates are registered for this workspace."), "genuine empty registry message remains available after successful read only");
check(route.includes("Showing the last successfully retrieved registry data."), "stale snapshot is explicitly labelled after failed refresh");
check(route.includes("Registry unverified"), "registry count badge does not show a false zero before first successful retrieval");
check(route.includes("{registryError ? <p className=\"mt-1\">{registryError}</p> : null}"), "neutral refresh errors remain visible alongside the last good registry snapshot");
check(route.includes('onPageStateRetry={pageState?.state === "service_unavailable" ? () => void loadTemplates() : undefined}'), "service banner retries only the registry read");
check(route.includes('pageState={pageState ?? undefined}'), "page-state banner is rendered by the existing Claim Operations shell");
check(route.includes("pageStateContext={pageState?.context}"), "page-specific failure context is passed into the shared banner");

// Read retry and write operations are intentionally disjoint.
const createStart = route.indexOf("async function createTemplate() {");
const createEnd = route.indexOf("\n  const builderReadyTemplates", createStart);
check(createStart >= 0 && createEnd > createStart, "template creation handler is present and delimited");
const createBody = route.slice(createStart, createEnd);
check(createBody.includes("api.createClaimTemplate({"), "template creation uses the existing create mutation");
check(createBody.includes('setError("");\n    setSaveOutcomeUncertain(false);'), "new manual submission resets any prior ambiguous-save warning before validation");
check((createBody.match(/api\.createClaimTemplate\(/g) ?? []).length === 1, "template create mutation is called exactly once per submit handler");
check(!createBody.includes("onRetry"), "template mutation never receives a service retry callback");
const createCatchStart = createBody.indexOf("} catch (cause) {");
const createFinallyStart = createBody.indexOf("} finally {", createCatchStart);
const createCatchBody = createBody.slice(createCatchStart, createFinallyStart);
check(createCatchStart >= 0 && createFinallyStart > createCatchStart, "template create catch path is isolated for mutation-safety checks");
check(!createCatchBody.includes("loadTemplates()"), "failed template mutation does not automatically trigger registry retry from its catch path");
check(createBody.includes('failure?.state === "authorization_restricted"'), "structured create denial uses the common authorization state");
check(createBody.includes("isNetworkOrServiceFailure(cause)"), "network/5xx write failure is identified without mislabelling it as a safe retry");
check(createCatchBody.includes("The save outcome could not be confirmed."), "network write failure communicates ambiguous save outcome without blind replay");
check(createCatchBody.includes("setSaveOutcomeUncertain(true)"), "ambiguous write outcome selects the neutral warning presentation");
check(route.includes("saveOutcomeUncertain ? \"rounded-2xl border border-amber-200"), "ambiguous write outcome is visually neutral/amber rather than an authorization denial");
check(createBody.includes("setCreating(false)"), "create button is re-enabled after a completed response path");
check(route.includes('disabled={creating} onClick={() => void createTemplate()}'), "authoring mutation remains user-initiated and disabled while submitting");
check(route.includes("applyPageState(null, null);\n      setSaveOutcomeUncertain(false);\n      setName(\"\");"), "successful template create clears its prior mutation denial before the read refresh");

check(route.includes("Create Blueprint"), "existing blueprint creation UI is preserved");
check(route.includes("Use Template"), "existing Use Template navigation is preserved");
check(route.includes("parseTemplateBlueprint"), "canonical blueprint parsing and legacy compatibility remain intact");
check(route.includes("TEMPLATE_BLUEPRINT_PREFIX"), "persisted blueprint envelope remains intact");
check(route.includes("account_scope_mode"), "account-scope authoring contract remains intact");
check(route.includes("temporal_scope"), "temporal scope contract remains intact");
check(route.includes("methodology_notes"), "methodology notes contract remains intact");
check(route.includes("visibility"), "visibility field remains intact");
check(route.includes("active: true"), "active template creation flag remains intact");
check(route.includes("included_member_ids_json: []"), "included-member payload remains unchanged");
check(route.includes("included_symbols_json: []"), "symbol payload remains unchanged");
check(route.includes("excluded_trade_ids_json: []"), "trade exclusion payload remains unchanged");

// Existing tenant, page-gate, and commercial boundaries remain read-only.
check(templatesLayout.includes("<EntitlementPageGate"), "Templates layout continues to use its existing page entitlement gate");
check(templatesLayout.includes('feature.claim_operations.page.templates.access'), "Templates retains its exact existing page entitlement key");
check(parentLayout.includes("<EntitlementPageGate"), "Claim Operations parent entitlement gate remains in place");
check(gate.includes("useWorkspacePageAccessV2"), "existing page access hook remains in gate implementation");
check(shell.includes("<WorkspacePageStateBanner"), "existing shared shell renders the common banner");
check(shell.includes("onPageStateRetry"), "existing shell already supports page-state retry callback");
check(billingContract.includes("isPageAccessGranted"), "existing Billing V2 decision contract remains intact");
check(billingApi.includes("getPageAccessDecision"), "existing Billing V2 page access API remains intact");
check(backendEntitlements.includes("get_page_access_entitlement_decision"), "backend entitlement endpoint contract remains present");
check(backendAuthorization.includes("missing_workspace_capability"), "backend authorization dependency retains structured workspace capability denials");
check(!route.includes("billing-v2-api"), "Templates does not add direct Billing V2 API requests");
check(!route.includes("useWorkspaceEntitlementsV2"), "Templates does not duplicate entitlement reads");
check(!route.includes('state: "plan_unavailable"'), "Templates does not infer subscription-plan restriction");
check(!route.includes('state: "usage_limit_reached"'), "Templates does not infer quota restriction");
check(!route.includes("getWorkspaceUsage"), "Templates does not add quota/usage reads");
check(!/\bV[12]\b/.test(banner), "shared user-facing banner contains no internal release labels");

console.log(`Claim Templates page-state regression: PASS (${assertions} assertions)`);
