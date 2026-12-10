import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const routePath = path.join(root, "src/app/workspace/[workspaceId]/claim-operations/builder/page.tsx");
const shellPath = path.join(root, "src/components/claim-operations/ClaimOperationsShell.tsx");
const helperPath = path.join(root, "src/components/claim-operations/claimOperationsPageState.ts");
const bannerPath = path.join(root, "src/components/WorkspacePageStateBanner.tsx");
const accessPath = path.join(root, "src/lib/workspace-access-messaging.ts");
const gatePath = path.join(root, "src/components/entitlement/EntitlementPageGate.tsx");
const builderLayoutPath = path.join(root, "src/app/workspace/[workspaceId]/claim-operations/builder/layout.tsx");
const billingContractPath = path.join(root, "src/lib/billing-v2-contracts.ts");
const billingApiPath = path.join(root, "src/lib/billing-v2-api.ts");

const route = fs.readFileSync(routePath, "utf8");
const shell = fs.readFileSync(shellPath, "utf8");
const helper = fs.readFileSync(helperPath, "utf8");
const banner = fs.readFileSync(bannerPath, "utf8");
const access = fs.readFileSync(accessPath, "utf8");
const gate = fs.readFileSync(gatePath, "utf8");
const builderLayout = fs.readFileSync(builderLayoutPath, "utf8");
const billingContract = fs.readFileSync(billingContractPath, "utf8");
const billingApi = fs.readFileSync(billingApiPath, "utf8");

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
  const errors = (result.diagnostics ?? []).filter(
    (item) => item.category === ts.DiagnosticCategory.Error,
  );
  assert.equal(errors.length, 0, `${fileName} transpiles without TypeScript syntax diagnostics`);
  assertions += 1;
  return result.outputText;
}

compile(route, "claim-builder-page.tsx");
compile(shell, "ClaimOperationsShell.tsx");
compile(helper, "claimOperationsPageState.ts");
compile(banner, "WorkspacePageStateBanner.tsx");
compile(access, "workspace-access-messaging.ts");

check(route.includes('import { resolveClaimOperationsReadFailure } from "@/components/claim-operations/claimOperationsPageState"'), "builder uses the established Claim Operations classifier");
check(route.includes('type BuilderReadResource = "accounts" | "parentConnections" | "draft" | "template"'), "builder enumerates the four existing read resources explicitly");
check(route.includes("type BuilderReadFailure = NonNullable<ReturnType<typeof resolveClaimOperationsReadFailure>>"), "builder failure state is constrained to established classifier results");
check(route.includes("const recordPageReadFailure = useCallback"), "builder centralizes structured read-failure recording");
check(route.includes("const clearPageReadFailure = useCallback"), "builder clears a resource failure only through a successful read path");
check(route.includes("const [pageReadFailures, setPageReadFailures] = useState"), "builder aggregates independent read failures");
check(route.includes('failure.state === "authorization_restricted"'), "authorization state receives priority in the shared page banner");
check(route.includes('failure.state === "service_unavailable"'), "service state is used only from established classification");
check(route.includes("pageState={pageState}"), "builder sends the composed state to the shared Claim Operations shell");
check(route.includes("pageStateContext={pageStateContext || undefined}"), "builder supplies the source-specific context for the banner");
check(route.includes("onPageStateRetry={pageState?.state === \"service_unavailable\" ? retryFailedPageReads : undefined}"), "only service failures expose the read retry action");
check(shell.includes("pageState?: WorkspacePageState | null"), "Claim Operations shell already supports an optional state");
check(shell.includes("onPageStateRetry?: () => void"), "Claim Operations shell already supports retry callbacks");
check(shell.includes("<WorkspacePageStateBanner"), "Claim Operations shell renders the shared banner");

// Four read-only resource groups each record failure only after their existing read fails.
check(route.includes('recordPageReadFailure("accounts", error, "Institutional account registry")'), "account read uses structured access/service classification");
check(route.includes('clearPageReadFailure("accounts")'), "successful account registry read clears its prior state");
check(route.includes('recordPageReadFailure("parentConnections", error, "IEC parent connection topology")'), "IEC hierarchy reads use structured access/service classification");
check(route.includes('clearPageReadFailure("parentConnections")'), "successful IEC hierarchy read clears its prior state");
check(route.includes('recordPageReadFailure("draft", error, "Draft claim")'), "canonical draft retrieval uses structured access/service classification");
check(route.includes('clearPageReadFailure("draft")'), "successful canonical draft retrieval clears its prior state");
check(route.includes('recordPageReadFailure("template", error, "Selected institutional template")'), "selected-template retrieval uses structured access/service classification");
check(route.includes('clearPageReadFailure("template")'), "successful template/preset retrieval clears its prior state");

// Retry is explicitly limited to failed GET/read flows and never replays reconciliation or draft mutation.
const retryStart = route.indexOf("const retryFailedPageReads = useCallback(() => {");
const retryEnd = route.indexOf("  const selectedParentScopeConnectionCount", retryStart);
check(retryStart >= 0 && retryEnd > retryStart, "read-only retry callback is present and delimited");
const retryBody = route.slice(retryStart, retryEnd);
check(retryBody.includes("loadInstitutionalAccounts(false)"), "account retry retrieves existing registry without reconciliation");
check(retryBody.includes("loadInstitutionalParentConnections()"), "IEC retry re-runs only the existing read loader");
check(retryBody.includes("setEditLoadAttempt"), "draft retry re-runs canonical read effect");
check(retryBody.includes("setTemplateLoadAttempt"), "template retry re-runs existing template/preset read effect");
check(!retryBody.includes("reconcileInstitutionalAccounts"), "banner retry does not trigger account reconciliation mutation");
check(!retryBody.includes("createUcsV2DraftClaim"), "banner retry does not replay draft creation");
check(!retryBody.includes("updateUcsV2DraftClaim"), "banner retry does not replay draft update");
check(!retryBody.includes("getPageAccessDecision"), "builder retry does not fetch or recalculate commercial entitlement");

// The account registry's error path must not masquerade as a genuine zero/empty result.
check(route.includes("accountReadFailed || accountError"), "account rows distinguish unreadable registry from a genuine empty result");
check(route.includes("Account registry could not be verified"), "account count does not display a false zero when its read failed");
check(route.includes("Institutional account availability could not be verified"), "account selector shows unavailable state rather than empty registry after failure");
check(route.includes("accountScopeMode === \"SELECTED\" && (accountLoading || accountError || accountReadFailed)"), "selected-account submit requires a verified registry read");

// The IEC topology's error path must not masquerade as a genuine lack of parent APIs.
check(route.includes("parentConnectionReadFailed || parentConnectionError"), "parent API list distinguishes unreadable topology from a genuine empty result");
check(route.includes("IEC parent API topology could not be verified"), "parent API count does not show false zero after read failure");
check(route.includes("parentConnectionLoading || parentConnectionError || parentConnectionReadFailed"), "draft creation remains blocked until required IEC topology has been read");
check(route.includes("IEC parent connections could not be verified"), "parent list displays unavailable status on classified read failure");

// Edit/template load failures prevent blank or unverified authoring forms from being submitted.
check(route.includes("const [editLoadFailed, setEditLoadFailed] = useState(false)"), "edit mode tracks canonical-draft load failure separately");
check(route.includes("isEditMode && editLoadFailed ? ("), "edit form is withheld when canonical draft retrieval fails");
check(route.includes("Editing is paused so that an incomplete or non-editable record is not overwritten."), "failed edit read cannot expose a blank overwrite form");
check(route.includes("setEditLoadAttempt((current) => current + 1)"), "edit failure screen retries the canonical GET");
check(route.includes("const [templateLoadFailed, setTemplateLoadFailed] = useState(false)"), "template flow tracks selected-template failure separately");
check(route.includes("hasTemplate && templateLoadFailed"), "template form is withheld after selected-template read failure");
check(route.includes("No template values were applied, and draft creation is paused"), "failed template load cannot be mistaken for an applied template");
check(route.includes("setTemplateLoadAttempt((current) => current + 1)"), "template failure screen retries the existing template/preset GET flow");
check(route.includes("const [editLoadAttempt, setEditLoadAttempt] = useState(0)"), "draft read effect is explicitly retryable");
check(route.includes("const [templateLoadAttempt, setTemplateLoadAttempt] = useState(0)"), "template read effect is explicitly retryable");
check(route.includes("[workspaceId, editClaimId, isEditMode, editLoadAttempt, recordPageReadFailure, clearPageReadFailure]"), "draft effect observes its retry generation");
check(route.includes("[workspaceId, templateId, isEditMode, templateLoadAttempt, recordPageReadFailure, clearPageReadFailure]"), "template effect observes its retry generation");

// Save/update is non-idempotent: only structured authorization is promoted, no service retry is offered.
const submitStart = route.indexOf("async function handleSubmitDraftClaim() {");
const submitEnd = route.indexOf("\n  return (\n    <ClaimOperationsPageShell", submitStart);
const submitBody = route.slice(submitStart, submitEnd);
check(submitBody.includes("resolveClaimOperationsReadFailure(error, \"Draft claim operation\")"), "draft mutation catch only consults the existing structured classifier");
check(submitBody.includes('failure?.state === "authorization_restricted"'), "structured mutation denial uses the authorization restriction banner");
check(submitBody.includes("Do not expose a retry action for create/update"), "mutation response-loss risk is documented in source");
check(!submitBody.includes("retryFailedPageReads"), "draft save failure does not expose a blind replay");
check(!submitBody.includes("setEditLoadAttempt"), "draft save failure does not rerun the edit read as though save succeeded");

// Preserve commercial and tenant authorization boundaries.
check(builderLayout.includes('entitlementKey="feature.claim_operations.page.claim_builder.access"'), "existing Claim Builder entitlement key remains in its route layout");
check(builderLayout.includes("<EntitlementPageGate"), "existing Claim Builder entitlement gate remains in place");
check(gate.includes("useWorkspacePageAccessV2"), "existing page access gate implementation remains intact");
check(billingContract.includes("isPageAccessGranted"), "existing billing decision contract remains present");
check(billingApi.includes("getPageAccessDecision"), "existing billing page-access API remains present");
check(!route.includes("billing-v2-api"), "builder does not introduce Billing V2 API calls");
check(!route.includes("useWorkspaceEntitlementsV2"), "builder does not duplicate entitlement reads");
check(!route.includes('state: "plan_unavailable"'), "builder does not infer plan restrictions");
check(!route.includes('state: "usage_limit_reached"'), "builder does not infer quota restrictions");
check(!route.includes("getWorkspaceUsage"), "builder does not add quota usage reads");
check(!route.includes("reconcileInstitutionalAccounts()"), "builder does not change existing account reconciliation function contract");
check(!/\bV[12]\b/.test(banner), "shared user-facing banner copy contains no internal release labels");

console.log(`Claim Builder page-state regression: PASS (${assertions} assertions)`);
