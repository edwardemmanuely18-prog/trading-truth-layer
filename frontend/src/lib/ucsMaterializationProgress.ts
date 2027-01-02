export type ImmediateUcsMaterializationProgress<TClaimType extends string> = {
  workspace_id: number;
  claim_id: number;
  version_number: number;
  claim_type: TClaimType;
  status: "QUEUED";
  operation_id: null;
  progress_percent: 0;
  stage: "Submitting request";
  stage_index: 0;
  stage_count: 12;
  message: string;
};

export function createImmediateUcsMaterializationProgress<
  TClaimType extends string,
>(input: {
  workspaceId: number;
  claimId: number;
  versionNumber: number;
  claimType: TClaimType;
}): ImmediateUcsMaterializationProgress<TClaimType> {
  return {
    workspace_id: input.workspaceId,
    claim_id: input.claimId,
    version_number: input.versionNumber,
    claim_type: input.claimType,
    status: "QUEUED",
    operation_id: null,
    progress_percent: 0,
    stage: "Submitting request",
    stage_index: 0,
    stage_count: 12,
    message:
      "Sending the materialization request. Authoritative server progress will appear when the operation is accepted.",
  };
}


/**
 * Wait until the browser has crossed a paint boundary after a React state
 * update. A single requestAnimationFrame callback runs before paint; resolving
 * there can resume the awaiting async function before pixels are presented.
 * Two frames allow the browser to paint the optimistic banner between them.
 */
export function waitForBrowserPaint(
  scheduleAnimationFrame: (callback: FrameRequestCallback) => number,
): Promise<void> {
  return new Promise((resolve) => {
    scheduleAnimationFrame(() => {
      scheduleAnimationFrame(() => resolve());
    });
  });
}

/**
 * Return the exact durable lease expiry when an operation can be safely
 * reclaimed. Missing or invalid metadata is not evidence that a lease expired.
 */
export function expiredMaterializationLease(
  metadata: Record<string, unknown> | null | undefined,
  nowMs = Date.now(),
): string | null {
  const raw = metadata?.lease_expires_at;
  if (typeof raw !== "string" || !raw.trim()) return null;
  const expiryMs = Date.parse(raw);
  if (!Number.isFinite(expiryMs) || expiryMs > nowMs) return null;
  return raw;
}

/**
 * A materialization status read is observational: retry transient transport
 * and availability failures against the same operation ID. Never retry an
 * explicit validation, authorization, or terminal-operation response here.
 */
export function isRetryableMaterializationStatusError(error: unknown): boolean {
  if (error instanceof TypeError) return true;

  if (!error || typeof error !== "object" || !("status" in error)) {
    return false;
  }

  const status = Number((error as { status?: unknown }).status);
  return [408, 425, 429, 500, 502, 503, 504].includes(status);
}


export type MaterializationRecoveryRecord = {
  workspaceId: number;
  claimId: number;
  versionNumber: number;
  claimType: string;
  idempotencyKey: string;
  operationId: string | null;
};

export type MaterializationRecoveryStorage = Pick<
  Storage,
  "getItem" | "setItem" | "removeItem"
>;

export function materializationRecoveryStorageKey(
  workspaceId: number,
  claimId: number,
  versionNumber: number,
): string {
  return `ttl:ucs:materialization:${workspaceId}:${claimId}:${versionNumber}`;
}

/**
 * Persist only the small durable-operation locator needed to reconnect after a
 * browser refresh. The key is scoped to one workspace/claim/version; no claim
 * payload, evidence graph, snapshot, or certificate is copied into storage.
 */
export function writeMaterializationRecovery(
  storage: MaterializationRecoveryStorage,
  key: string,
  record: MaterializationRecoveryRecord,
): void {
  storage.setItem(key, JSON.stringify(record));
}

export function readMaterializationRecovery(
  storage: Pick<Storage, "getItem">,
  key: string,
): MaterializationRecoveryRecord | null {
  const raw = storage.getItem(key);
  if (!raw) return null;

  try {
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== "object") return null;
    const record = value as Partial<MaterializationRecoveryRecord>;
    if (
      !Number.isSafeInteger(record.workspaceId) ||
      !Number.isSafeInteger(record.claimId) ||
      !Number.isSafeInteger(record.versionNumber) ||
      typeof record.claimType !== "string" ||
      !record.claimType.trim() ||
      typeof record.idempotencyKey !== "string" ||
      !record.idempotencyKey.trim() ||
      !(
        record.operationId === null ||
        record.operationId === undefined ||
        (typeof record.operationId === "string" && record.operationId.trim())
      )
    ) {
      return null;
    }

    return {
      workspaceId: Number(record.workspaceId),
      claimId: Number(record.claimId),
      versionNumber: Number(record.versionNumber),
      claimType: record.claimType.trim(),
      idempotencyKey: record.idempotencyKey.trim(),
      operationId:
        typeof record.operationId === "string"
          ? record.operationId.trim()
          : null,
    };
  } catch {
    return null;
  }
}

export function clearMaterializationRecovery(
  storage: Pick<Storage, "removeItem">,
  key: string,
): void {
  storage.removeItem(key);
}

/** Durable terminal success always renders as the final canonical stage. */
export type CompletedMaterializationStatus =
  | "COMPLETED"
  | "COMPLETED_WITH_WARNINGS";

export function completedMaterializationProgress<
  T extends object,
  TStatus extends CompletedMaterializationStatus = "COMPLETED",
>(
  progress: T,
  status: TStatus = "COMPLETED" as TStatus,
): T & {
  status: TStatus;
  progress_percent: 100;
  phase: "completed";
  stage: "Materialization complete";
  stage_index: 13;
  stage_count: 13;
} {
  return {
    ...progress,
    status,
    progress_percent: 100,
    phase: "completed",
    stage: "Materialization complete",
    stage_index: 13,
    stage_count: 13,
  };
}




/** True only when Plane B is backed by an attached canonical snapshot. */
export function isUcsMaterializedSnapshotReady(response: {
  metadata?: { snapshot_available?: boolean | null } | null;
  state?: { materialized?: boolean | null } | null;
} | null | undefined): boolean {
  return Boolean(
    response?.metadata?.snapshot_available === true &&
      response.state?.materialized !== false,
  );
}

/** Bounded backoff for reading a snapshot immediately after its commit. */
export function materializationRefreshRetryDelay(attempt: number): number {
  const boundedAttempt = Number.isFinite(attempt)
    ? Math.max(0, Math.min(4, Math.floor(attempt)))
    : 0;
  return Math.min(500 * 2 ** boundedAttempt, 4000);
}

/** A 404 from the durable status route means this operation locator is stale. */
export function isMissingMaterializationOperationError(error: unknown): boolean {
  if (!error || typeof error !== "object" || !("status" in error)) {
    return false;
  }
  return Number((error as { status?: unknown }).status) === 404;
}
