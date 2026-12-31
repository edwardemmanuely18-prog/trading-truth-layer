import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync("src/app/workspace/[workspaceId]/ucs/[id]/page.tsx", "utf8");

const handlerStart = page.indexOf("const materializeClaim = useCallback(async () => {");
assert.notEqual(handlerStart, -1, "materialization handler must exist");
const handlerEnd = page.indexOf("  useEffect(() => {", handlerStart);
assert.notEqual(handlerEnd, -1, "materialization handler boundary must exist");
const handler = page.slice(handlerStart, handlerEnd);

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
assert.match(
  page,
  /import \{ waitForBrowserPaint \} from "@\/lib\/ucsMaterializationProgress";/,
  "the CIL page must use the tested paint-barrier helper",
);
const helper = readFileSync("src/lib/ucsMaterializationProgress.ts", "utf8");
assert.match(
  helper,
  /scheduleAnimationFrame\(\(\) => \{\s*scheduleAnimationFrame\(\(\) => resolve\(\)\);\s*\}\);/s,
  "the paint barrier must await the second animation frame",
);
assert(request < unlockRef, "lock must remain held until request/polling completes");

assert.match(handler, /expiredMaterializationLease\(statusMetadata\)/, "durable expired leases must trigger a recovery attempt");
assert.match(handler, /maximumExpiredLeaseRecoveries = 2/, "automatic recovery attempts must be bounded");
assert.match(handler, /api\.materializeUcsV2Claim\([\s\S]*?recoveryKey/s, "recovery must resubmit the same semantic materialization request");
assert.match(handler, /setTimeout\(resolve, 1000\)/, "status polling must be bounded to one-second intervals");
assert.match(
  helper,
  /export function expiredMaterializationLease\([\s\S]*?lease_expires_at[\s\S]*?expiryMs > nowMs/s,
  "lease recovery must require a valid timestamp that has actually expired",
);
assert.match(handler, /setMaterializationProgress\(\{\s*\.\.\.optimisticProgress,\s*\.\.\.queued/s, "server acknowledgement must replace the optimistic progress fields");
assert.match(handler, /getUcsV2MaterializationStatus\(/, "existing server status polling must remain");
assert.match(handler, /normalizedStatus === "FAILED"/, "failure handling must remain");
assert.match(handler, /setMaterializationProgress\(null\)/, "completed operations must clear the transient progress panel");

console.log("PASS  progress panel state is committed before the materialization POST");
console.log("PASS  two-frame browser paint barrier completes before the materialization POST");
console.log("PASS  duplicate clicks are blocked until the operation exits");
console.log("PASS  server progress, polling, failure and completion handling are preserved");
