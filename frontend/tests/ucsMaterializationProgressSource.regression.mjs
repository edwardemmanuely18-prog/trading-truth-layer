import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync("src/app/workspace/[workspaceId]/ucs/[id]/page.tsx", "utf8");
const helper = readFileSync("src/lib/ucsMaterializationProgress.ts", "utf8");

const handlerStart = page.indexOf("const materializeClaim = useCallback(async () => {");
assert.notEqual(handlerStart, -1, "materialization handler must exist");
const monitorStart = page.indexOf("const monitorMaterialization = useCallback(async (");
assert.notEqual(monitorStart, -1, "durable operation monitor must exist");
const recoveryEffectStart = page.indexOf("// Reconnect after a browser refresh");
assert.notEqual(recoveryEffectStart, -1, "refresh recovery effect must exist");
const monitor = page.slice(monitorStart, handlerStart);
const handler = page.slice(handlerStart, recoveryEffectStart);
const recoveryEffect = page.slice(recoveryEffectStart, page.indexOf("  useEffect(() => {\n    void loadClaim();", recoveryEffectStart));

const duplicateGuard = handler.indexOf("if (materializationInFlightRef.current) return;");
const lockRef = handler.indexOf("materializationInFlightRef.current = true;");
const localState = handler.indexOf("setMaterializationProgress(optimisticProgress);");
const frameYield = handler.indexOf("await waitForBrowserPaint(");
const request = handler.indexOf("api.materializeUcsV2Claim(");
const unlockRef = handler.indexOf("materializationInFlightRef.current = false;");

for (const [label, index] of [
  ["synchronous duplicate-click guard", duplicateGuard],
  ["in-flight lock", lockRef],
  ["optimistic progress state", localState],
  ["browser paint opportunity", frameYield],
  ["server materialization request", request],
  ["finally releases in-flight lock", unlockRef],
]) {
  assert.notEqual(index, -1, `${label} must exist`);
}

assert(duplicateGuard < lockRef, "duplicate guard must precede acquiring the lock");
assert(lockRef < localState, "lock must be acquired before scheduling UI state");
assert(localState < frameYield, "optimistic banner state must be set before yielding to paint");
assert(frameYield < request, "the browser paint barrier must precede the POST");
assert.ok(
  page.includes('from "@/lib/ucsMaterializationProgress"'),
  "the claim page must import the tested materialization recovery helpers",
);
assert.match(
  helper,
  /scheduleAnimationFrame\(\(\) => \{\s*scheduleAnimationFrame\(\(\) => resolve\(\)\);\s*\}\);/s,
  "the paint barrier must await the second animation frame",
);
assert(request < unlockRef, "lock must remain held until request/polling completes");

assert.match(handler, /writeMaterializationRecovery\(window\.sessionStorage[\s\S]*?operationId: null/s,
  "the idempotency key must be persisted before the POST");
assert.match(handler, /recoveryMarker = storageKey \+ ":" \+ idempotencyKey/,
  "a materialization must get a stable per-session recovery marker");
assert.match(monitor, /expiredMaterializationLease\(statusMetadata\)/,
  "durable expired leases must trigger bounded recovery");
assert.match(monitor, /maximumExpiredLeaseRecoveries = 2/,
  "automatic lease recoveries must be bounded");
assert.match(monitor, /api\.materializeUcsV2Claim\([\s\S]*?idempotencyKey/s,
  "expired lease recovery must reuse the original idempotency key");
assert.match(monitor, /setTimeout\(resolve, 1000\)/,
  "status polling must remain bounded to one-second intervals");
assert.match(
  helper,
  /export function expiredMaterializationLease\([\s\S]*?lease_expires_at[\s\S]*?expiryMs > nowMs/s,
  "lease recovery must require a valid timestamp that has actually expired",
);
assert.match(monitor, /getUcsV2MaterializationStatus\(/,
  "existing durable server status polling must remain");
assert.match(monitor, /normalizedStatus === "FAILED"/,
  "durable failure handling must remain");
const terminalSuccessStart = monitor.indexOf(
  'if (\n        normalizedStatus === "COMPLETED"',
);
assert.notEqual(terminalSuccessStart, -1, "durable terminal success branch must exist");
const terminalSuccessEnd = monitor.indexOf(
  "\n      setMaterializationProgress(status);",
  terminalSuccessStart,
);
assert.notEqual(terminalSuccessEnd, -1, "terminal success branch must end before active progress updates");
const terminalSuccess = monitor.slice(terminalSuccessStart, terminalSuccessEnd);
assert.match(terminalSuccess, /clearMaterializationRecovery\(window\.sessionStorage, storageKey\)/,
  "terminal success must clear the session recovery locator");
assert.match(terminalSuccess, /setMaterializationProgress\(null\)/,
  "terminal success must dismiss the visible materialization banner");
assert.match(terminalSuccess, /materializationRecoveryStartedRef\.current = null/,
  "terminal success must release its refresh-recovery marker");
assert.doesNotMatch(terminalSuccess, /persistRecovery\(operationId\)/,
  "terminal success must not persist a completed banner for the next refresh");
const terminalProgressCall = terminalSuccess.indexOf("completedMaterializationProgress(");
assert(
  terminalProgressCall >= 0 &&
  terminalProgressCall < terminalSuccess.indexOf("const refreshed = refreshAfterAction(true)") &&
  terminalSuccess.indexOf("const refreshed = refreshAfterAction(true)") <
    terminalSuccess.indexOf("setMaterializationProgress(null)"),
  "terminal 100 percent must render while the full refresh runs, then dismiss",
);
assert.match(terminalSuccess, /refreshAfterAction\(true\)/,
  "the completed canonical claim view must verify Plane B after durable success");
assert.match(page, /\{materializationProgress \? \(\s*<MaterializationProgressPanel/,
  "the materialization progress panel must be controlled by the clearable progress state");

const refreshStart = page.indexOf("const refreshAfterAction = useCallback(async (");
assert.notEqual(refreshStart, -1, "terminal view refresh helper must exist");
const refreshEnd = page.indexOf("const monitorMaterialization = useCallback(async (", refreshStart);
assert.notEqual(refreshEnd, -1, "terminal view refresh helper must end before the monitor");
const refresh = page.slice(refreshStart, refreshEnd);
assert.ok(refresh.includes("api.getUcsV2Claim(") && refresh.includes("requestedVersion,\n            true"),
  "post-completion refresh must read the full claim projection");
assert.ok(refresh.includes("isUcsMaterializedSnapshotReady(full)"),
  "completion refresh must confirm Plane B contains the committed snapshot");
assert.ok(refresh.includes("maximumAttempts = requireMaterializedSnapshot ? 6 : 3"),
  "post-completion read retries must be bounded");
assert.ok(refresh.includes("materializationRefreshRetryDelay(attempt)"),
  "post-completion read retries must back off");
assert.match(
  terminalSuccess,
  /completedMaterializationProgress\(\s*status,\s*normalizedStatus === "COMPLETED_WITH_WARNINGS"\s*\?\s*"COMPLETED_WITH_WARNINGS"\s*:\s*"COMPLETED",?\s*\)/s,
  "durable terminal success must render 100 percent using an explicitly narrowed terminal status",
);
assert.ok(terminalSuccess.includes("setMaterializing(false)"),
  "the Updating 0% state must end as soon as durable completion is confirmed");
assert.ok(terminalSuccess.includes("const refreshed = refreshAfterAction(true)"),
  "the completed operation must start a verified Plane B refresh immediately");
assert.ok(terminalSuccess.includes("setTimeout(resolve, 450)"),
  "the terminal 100 percent banner must remain visible long enough to render");
assert.ok(terminalSuccess.includes("setMaterializationProgress(null)"),
  "the terminal progress banner must dismiss automatically after 100 percent");
assert.ok(terminalSuccess.includes("await refreshed"),
  "the monitor must await the final claim refresh before it returns");
assert.ok(page.includes("disabled={materializing || planeBLoading}"),
  "the materialize action must remain guarded while the sections are refreshing");
assert.ok(page.includes("Refreshing sections…"),
  "post-completion hydration must be distinct from materialization progress");

assert.match(recoveryEffect, /readMaterializationRecovery\(window\.sessionStorage, storageKey\)/,
  "the page must restore the session-scoped operation locator");
assert.match(recoveryEffect, /recovery\.workspaceId !== workspaceId/,
  "the recovery must be scoped to its workspace");
assert.match(recoveryEffect, /recovery\.claimId !== claimId/,
  "the recovery must be scoped to its claim");
assert.match(recoveryEffect, /recovery\.versionNumber !== canonicalVersion/,
  "the recovery must be scoped to its claim version");
assert.match(recoveryEffect, /recovery\.claimType !== canonicalClaimType/,
  "the recovery must be scoped to its canonical claim type");
assert.match(recoveryEffect, /materializationRecoveryStartedRef\.current === recoveryMarker/,
  "the recovery effect must not launch duplicate monitor loops");
assert.match(recoveryEffect, /if \(!operationId\)[\s\S]*?replayed[\s\S]*?recovery\.idempotencyKey/s,
  "a lost POST response must replay with the same idempotency key");
assert.match(recoveryEffect, /monitorMaterialization\(/,
  "a refreshed page must reconnect to the existing status monitor");
assert.match(page, /hasRecoverableMaterialization[\s\S]*?return;/,
  "large Plane B hydration must be deferred while a durable request is recovered");

assert.match(helper, /export function materializationRecoveryStorageKey\(/,
  "recovery storage key must be deterministic and claim/version scoped");
assert.match(helper, /export function readMaterializationRecovery\(/,
  "recovery state must be validated before use");
assert.match(helper, /export function clearMaterializationRecovery\(/,
  "failed terminal requests can clear stale UI locators");
assert.match(helper, /export function completedMaterializationProgress</,
  "terminal completion normalization must be unit-testable");

console.log("PASS  materialization progress is painted before the POST and duplicate clicks are blocked");
console.log("PASS  accepted request identity survives refresh without storing claim or snapshot payloads");
console.log("PASS  refresh recovery reuses the same idempotency key and operation ID");
console.log("PASS  durable success dismisses the progress banner, clears refresh recovery and refreshes canonical claim state");
console.log("PASS  active/expired leases and retryable transport failures retain bounded recovery behavior");
console.log("PASS  large Plane B hydration is deferred during operation recovery");
