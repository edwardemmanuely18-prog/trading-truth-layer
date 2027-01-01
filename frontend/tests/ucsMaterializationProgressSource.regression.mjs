import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync("src/app/workspace/[workspaceId]/ucs/[id]/page.tsx", "utf8");
const api = readFileSync("src/lib/api.ts", "utf8");
const helper = readFileSync("src/lib/ucsMaterializationProgress.ts", "utf8");

const handlerStart = page.indexOf("const materializeClaim = useCallback(async () => {");
assert.notEqual(handlerStart, -1, "materialization handler must exist");
const handlerEnd = page.indexOf("  useEffect(() => {", handlerStart);
assert.notEqual(handlerEnd, -1, "materialization handler boundary must exist");
const handler = page.slice(handlerStart, handlerEnd);

const monitorStart = page.indexOf("const monitorMaterialization = useCallback(async (");
assert.notEqual(monitorStart, -1, "shared materialization monitor must exist");
const monitorEnd = page.indexOf("const materializeClaim = useCallback(async () => {", monitorStart);
assert.notEqual(monitorEnd, -1, "shared materialization monitor boundary must exist");
const monitor = page.slice(monitorStart, monitorEnd);

const duplicateGuard = handler.indexOf("if (materializationInFlightRef.current) return;");
const lockRef = handler.indexOf("materializationInFlightRef.current = true;");
const localState = handler.indexOf("setMaterializationProgress(optimisticProgress);");
const frameYield = handler.indexOf("await waitForBrowserPaint(");
const request = handler.indexOf("api.materializeUcsV2Claim(");
const monitorCall = handler.indexOf("monitorMaterialization(queued, canonicalClaimType, canonicalVersion, true);");
const unlockRef = handler.indexOf("materializationInFlightRef.current = false;");

for (const [label, index] of [
  ["synchronous duplicate-click guard", duplicateGuard],
  ["in-flight lock", lockRef],
  ["optimistic progress state", localState],
  ["browser paint opportunity", frameYield],
  ["server materialization request", request],
  ["shared monitor", monitorCall],
  ["finally releases in-flight lock", unlockRef],
]) {
  assert.notEqual(index, -1, `${label} must exist`);
}

assert(duplicateGuard < lockRef, "duplicate guard must precede acquiring the lock");
assert(lockRef < localState, "lock must be acquired before scheduling UI state");
assert(localState < frameYield, "optimistic banner state must be set before yielding to paint");
assert(frameYield < request, "the browser paint barrier must precede the POST");
assert(request < monitorCall, "accepted operation must be handed to the shared status monitor");
assert(monitorCall < unlockRef, "lock must remain held until monitoring completes");

assert.match(
  page,
  /import \{ waitForBrowserPaint \} from "@\/lib\/ucsMaterializationProgress";/,
  "the CIL page must use the tested paint-barrier helper",
);
assert.match(
  helper,
  /scheduleAnimationFrame\(\(\) => \{\s*scheduleAnimationFrame\(\(\) => resolve\(\)\);\s*\}\);/s,
  "the paint barrier must await the second animation frame",
);
assert.match(helper, /export function expiredMaterializationLease\(/,
  "expired durable lease parsing must remain shared and testable");
assert.match(
  helper,
  /lease_expires_at[\s\S]*?expiryMs > nowMs/,
  "lease recovery must require a valid timestamp that has actually expired",
);

assert.match(monitor, /expiredMaterializationLease\(statusMetadata\)/,
  "durable expired leases must trigger a recovery attempt");
assert.match(monitor, /maximumExpiredLeaseRecoveries = 2/,
  "automatic lease recovery attempts must be bounded");
assert.match(monitor, /maximumStatusFetchFailures = 12/,
  "status transport retries must be bounded");
assert.match(monitor, /isRetryableMaterializationStatusError\(statusError\)/,
  "only retryable status failures may reconnect");
assert.match(monitor, /Reconnecting to materialization/,
  "temporary connection failures must remain a running operation");
assert.match(monitor, /without submitting another operation/,
  "status reconnection must not create duplicate materializations");
assert.match(monitor, /getUcsV2MaterializationStatus\([\s\S]*?operationId/s,
  "status polling must retain the original operation identifier");
assert.match(monitor, /normalizedStatus === "FAILED"/,
  "terminal failures must remain visible");
assert.match(monitor, /progress_percent: 100/,
  "durable completion must explicitly reach 100 percent");
assert.match(monitor, /await refreshAfterAction\(\)/,
  "terminal completion must refresh the current claim page");
assert.match(monitor, /if \(refreshed\)[\s\S]*?setMaterializationProgress\(null\)/,
  "the completion panel may clear only after the compact snapshot refresh succeeds");

const recoveryStart = page.indexOf("api.getLatestUcsV2MaterializationStatus(");
assert.notEqual(recoveryStart, -1, "page reload must discover the latest durable request");
const recoveryEnd = page.indexOf("  const claim = response?.claim", recoveryStart);
assert.notEqual(recoveryEnd, -1, "durable status recovery effect boundary must exist");
const recovery = page.slice(recoveryStart, recoveryEnd);
assert.match(recovery, /status === "COMPLETED"/,
  "a reload must restore completed status");
assert.match(recovery, /status === "RUNNING"/,
  "a reload must restore running status");
assert.match(recovery, /monitorMaterialization\(/,
  "a reload must resume polling the original operation");
assert.doesNotMatch(recovery, /materializeUcsV2Claim\(/,
  "status recovery must not submit a second materialization");

assert.match(page, /requestedVersion,\s*true,\s*true,/,
  "Plane B page reads must request the compact snapshot projection");
assert.match(api, /compact_snapshot/ ,
  "the claim GET API must expose the opt-in compact snapshot parameter");
assert.match(api, /getLatestUcsV2MaterializationStatus/,
  "the frontend API must expose durable latest-status recovery");
assert.match(page, /const materialized = response\?\.metadata\.snapshot_available === true/,
  "Plane B presentation must use the canonical current-snapshot availability flag directly");
assert.match(page, /verification\?\.certificate_id/,
  "the locked TVS certificate card must render the canonical certificate identifier");
assert.match(page, /CERTIFICATE NOT EXPOSED/,
  "the certificate card must retain an explicit not-exposed state when canonical TVS has no ID");

console.log("PASS  optimistic progress and two-frame paint barrier precede a single materialization POST");
console.log("PASS  shared monitor retries the same operation and recovers expired leases safely");
console.log("PASS  durable completion reaches 100% and refreshes the compact snapshot before clearing");
console.log("PASS  page reload resumes the latest durable operation without submitting a duplicate");
console.log("PASS  Plane B page reads use the bounded snapshot projection");
