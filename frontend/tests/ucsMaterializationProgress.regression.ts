import {
  createImmediateUcsMaterializationProgress,
  expiredMaterializationLease,
  isRetryableMaterializationStatusError,
  isUcsMaterializedSnapshotReady,
  materializationRefreshRetryDelay,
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


import {
  clearMaterializationRecovery,
  completedMaterializationProgress,
  materializationRecoveryStorageKey,
  readMaterializationRecovery,
  writeMaterializationRecovery,
} from "../src/lib/ucsMaterializationProgress";

const entries = new Map<string, string>();
const fakeStorage = {
  getItem: (key: string) => entries.get(key) ?? null,
  setItem: (key: string, value: string) => { entries.set(key, value); },
  removeItem: (key: string) => { entries.delete(key); },
};

const recoveryKey = materializationRecoveryStorageKey(1, 50, 1);
const recoveryRecord = {
  workspaceId: 1,
  claimId: 50,
  versionNumber: 1,
  claimType: "DUE_DILIGENCE",
  idempotencyKey: "stable-idempotency-key",
  operationId: "durable-operation-50",
};

assertEqual(recoveryKey, "ttl:ucs:materialization:1:50:1", "recovery storage is scoped to the canonical claim version");
writeMaterializationRecovery(fakeStorage, recoveryKey, recoveryRecord);
const restoredRecovery = readMaterializationRecovery(fakeStorage, recoveryKey);
assertEqual(restoredRecovery?.workspaceId, 1, "recovery workspace identity");
assertEqual(restoredRecovery?.claimId, 50, "recovery claim identity");
assertEqual(restoredRecovery?.versionNumber, 1, "recovery version identity");
assertEqual(restoredRecovery?.idempotencyKey, recoveryRecord.idempotencyKey, "same idempotency key survives refresh");
assertEqual(restoredRecovery?.operationId, recoveryRecord.operationId, "durable operation ID survives refresh");
console.log("PASS  refresh recovery stores only the canonical operation locator and idempotency key");

writeMaterializationRecovery(fakeStorage, recoveryKey, { ...recoveryRecord, operationId: null });
assertEqual(readMaterializationRecovery(fakeStorage, recoveryKey)?.operationId, null, "lost POST response can be replayed with the same idempotency key");
entries.set(recoveryKey, "{invalid-json");
assertEqual(readMaterializationRecovery(fakeStorage, recoveryKey), null, "malformed recovery metadata is ignored safely");
entries.set(recoveryKey, JSON.stringify({ ...recoveryRecord, workspaceId: "wrong" }));
assertEqual(readMaterializationRecovery(fakeStorage, recoveryKey), null, "mismatched recovery identity is rejected");
clearMaterializationRecovery(fakeStorage, recoveryKey);
assertEqual(readMaterializationRecovery(fakeStorage, recoveryKey), null, "terminal failure can clear stale recovery metadata");
console.log("PASS  malformed, mismatched, and cleared recovery metadata cannot trigger a request");

const terminalProgress = completedMaterializationProgress({
  status: "RUNNING",
  progress_percent: 73,
  phase: "persistence",
  stage: "Persisting snapshot",
  stage_index: 12,
  stage_count: 13,
  snapshot_id: "immutable-snapshot-id",
});
assertEqual(terminalProgress.status, "COMPLETED", "durable completion is authoritative");
assertEqual(terminalProgress.progress_percent, 100, "durable completion renders 100 percent");
assertEqual(terminalProgress.stage, "Materialization complete", "terminal stage label");
assertEqual(terminalProgress.stage_index, 13, "terminal stage index");
assertEqual(terminalProgress.stage_count, 13, "terminal stage count");
assertEqual(terminalProgress.snapshot_id, "immutable-snapshot-id", "terminal normalization preserves snapshot identity");
console.log("PASS  completed durable status is rendered as 100 percent at stage 13 of 13");

const readySnapshotResponse = {
  metadata: { snapshot_available: true },
  state: { materialized: true },
};
assertEqual(
  isUcsMaterializedSnapshotReady(readySnapshotResponse),
  true,
  "Plane B is ready only when the canonical snapshot is attached",
);
assertEqual(
  isUcsMaterializedSnapshotReady({
    metadata: { snapshot_available: false },
    state: { materialized: false },
  }),
  false,
  "Plane A-only response cannot masquerade as refreshed Plane B",
);
assertEqual(
  isUcsMaterializedSnapshotReady({
    metadata: { snapshot_available: true },
    state: { materialized: false },
  }),
  false,
  "snapshot marker must agree with materialized state",
);
assertEqual(
  materializationRefreshRetryDelay(0),
  500,
  "first refresh retry is short",
);
assertEqual(
  materializationRefreshRetryDelay(2),
  2000,
  "refresh retry backs off for an eventually visible projection",
);
assertEqual(
  materializationRefreshRetryDelay(99),
  4000,
  "refresh retry delay is capped",
);
console.log("PASS  terminal refresh requires the newly committed Plane B snapshot and uses bounded backoff");
