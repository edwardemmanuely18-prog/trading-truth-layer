import {
  createImmediateUcsMaterializationProgress,
  expiredMaterializationLease,
  isRetryableMaterializationStatusError,
  waitForBrowserPaint,
} from "../src/lib/ucsMaterializationProgress";

function assertEqual(actual: unknown, expected: unknown, message: string): void {
  if (actual !== expected) {
    throw new Error(`${message}: expected ${String(expected)}, received ${String(actual)}`);
  }
}

function assertMatches(actual: string, pattern: RegExp, message: string): void {
  if (!pattern.test(actual)) throw new Error(message);
}

const progress = createImmediateUcsMaterializationProgress({
  workspaceId: 1,
  claimId: 56,
  versionNumber: 1,
  claimType: "DUE_DILIGENCE",
});

assertEqual(progress.workspace_id, 1, "workspace identity");
assertEqual(progress.claim_id, 56, "claim identity");
assertEqual(progress.version_number, 1, "version identity");
assertEqual(progress.claim_type, "DUE_DILIGENCE", "claim type");
assertEqual(progress.status, "QUEUED", "initial status");
assertEqual(progress.operation_id, null, "optimistic state must not invent a server operation ID");
assertEqual(progress.progress_percent, 0, "initial percentage");
assertEqual(progress.stage, "Submitting request", "initial stage");
assertEqual(progress.stage_index, 0, "initial stage index");
assertEqual(progress.stage_count, 12, "initial display stage count");
assertMatches(progress.message, /authoritative server progress/i, "initial message must distinguish local acknowledgement from server progress");

console.log("PASS  optimistic materialization state contains canonical request identity");
console.log("PASS  optimistic state does not invent a server operation identifier");

assertEqual(
  expiredMaterializationLease({ lease_expires_at: "2026-12-31T10:00:00Z" }, Date.parse("2026-12-31T10:01:00Z")),
  "2026-12-31T10:00:00Z",
  "expired durable lease is recoverable",
);
assertEqual(
  expiredMaterializationLease({ lease_expires_at: "2026-12-31T10:02:00Z" }, Date.parse("2026-12-31T10:01:00Z")),
  null,
  "active durable lease must never be displaced",
);
assertEqual(
  expiredMaterializationLease({}, Date.parse("2026-12-31T10:01:00Z")),
  null,
  "missing lease metadata must not trigger recovery",
);
assertEqual(
  expiredMaterializationLease({ lease_expires_at: "not-a-date" }, Date.parse("2026-12-31T10:01:00Z")),
  null,
  "invalid lease metadata must not trigger recovery",
);
console.log("PASS  initial progress is explicitly zero and marked as request submission");

assertEqual(
  isRetryableMaterializationStatusError(new TypeError("Failed to fetch")),
  true,
  "browser transport failures must be retried",
);
assertEqual(
  isRetryableMaterializationStatusError({ status: 503 }),
  true,
  "temporary service unavailability must be retried",
);
assertEqual(
  isRetryableMaterializationStatusError({ status: 504 }),
  true,
  "gateway timeouts must be retried",
);
assertEqual(
  isRetryableMaterializationStatusError({ status: 401 }),
  false,
  "authorization failures must not be treated as transient outages",
);
assertEqual(
  isRetryableMaterializationStatusError({ status: 404 }),
  false,
  "unknown operation responses must not be treated as transient outages",
);
console.log("PASS  transient status outages retry while permanent API errors remain terminal");



async function assertPaintBarrierCrossesTwoFrames(): Promise<void> {
  const scheduled: FrameRequestCallback[] = [];
  const scheduleFrame = (callback: FrameRequestCallback): number => {
    scheduled.push(callback);
    return scheduled.length;
  };

  let resolved = false;
  const barrier = waitForBrowserPaint(scheduleFrame).then(() => {
    resolved = true;
  });

  assertEqual(scheduled.length, 1, "first animation frame is scheduled immediately");
  scheduled.shift()?.(16);
  await Promise.resolve();

  assertEqual(resolved, false, "paint barrier must not resolve in the first frame");
  assertEqual(scheduled.length, 1, "second animation frame is scheduled after the first");

  scheduled.shift()?.(32);
  await barrier;

  assertEqual(resolved, true, "paint barrier resolves after the second frame");
}

void assertPaintBarrierCrossesTwoFrames().then(() => {
  console.log("PASS  optimistic banner paint barrier crosses two animation frames");
}).catch((error) => {
  console.error(error);
  throw error;
});
