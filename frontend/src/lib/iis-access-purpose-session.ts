import { isIISAccessPurposeHeaderByteSafe, normalizeIISAccessPurposeHeaderValue } from "./iis-text-integrity";

export const IIS_ACCESS_PURPOSE_STORAGE_PREFIX = "ttl:iis:access-purpose:v1:";
export const IIS_ACCESS_PURPOSE_LOGOUT_EVENT = "ttl:iis:access-purpose:logout";

export type IISAccessPurposeScope = {
  kind: "workspace" | "case";
  id: string;
};

export type IISAccessPurposeRecord = {
  version: 1;
  userId: number;
  workspaceId: number;
  scopeKind: "workspace" | "case";
  scopeId: string;
  draft: string;
  applied: string;
  updatedAt: number;
};

export interface IISSessionStorageLike {
  readonly length: number;
  key(index: number): string | null;
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

function decodeRouteSegment(value: string): string {
  try {
    const decoded = decodeURIComponent(value);
    // A case identifier is one route segment. Never decode separators into path structure.
    if (decoded.includes("/") || decoded.includes("\\") || decoded.includes("\0")) return value;
    return decoded;
  } catch {
    return value;
  }
}

export function resolveIISAccessPurposeScope(pathname: string, workspaceId: number): IISAccessPurposeScope {
  const escapedWorkspaceId = String(workspaceId).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const pattern = new RegExp(`(?:^|/)workspace/${escapedWorkspaceId}/institutional-investigation-v2/cases/([^/]+)(?:/|$)`);
  const match = pathname.match(pattern);
  if (match?.[1]) return { kind: "case", id: decodeRouteSegment(match[1]) };
  return { kind: "workspace", id: "workspace" };
}

export function buildIISAccessPurposeStorageKey(
  userId: number,
  workspaceId: number,
  scope: IISAccessPurposeScope,
): string {
  if (!Number.isSafeInteger(userId) || userId < 1) throw new Error("A valid authenticated user ID is required.");
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) throw new Error("A valid workspace ID is required.");
  const scopePart = scope.kind === "case" ? `case:${encodeURIComponent(scope.id)}` : "workspace:workspace";
  return `${IIS_ACCESS_PURPOSE_STORAGE_PREFIX}user:${userId}:workspace:${workspaceId}:${scopePart}`;
}

export function createIISAccessPurposeRecord(
  userId: number,
  workspaceId: number,
  scope: IISAccessPurposeScope,
  draft = "",
  applied = "",
  updatedAt = Date.now(),
): IISAccessPurposeRecord {
  return {
    version: 1,
    userId,
    workspaceId,
    scopeKind: scope.kind,
    scopeId: scope.id,
    draft: draft.slice(0, 2_000),
    applied: normalizeIISAccessPurposeHeaderValue(applied).slice(0, 2_000),
    updatedAt,
  };
}

export function parseIISAccessPurposeRecord(
  raw: string | null,
  expected: { userId: number; workspaceId: number; scope: IISAccessPurposeScope },
): IISAccessPurposeRecord | null {
  if (!raw) return null;
  try {
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    const candidate = value as Partial<IISAccessPurposeRecord>;
    if (
      candidate.version !== 1 ||
      candidate.userId !== expected.userId ||
      candidate.workspaceId !== expected.workspaceId ||
      candidate.scopeKind !== expected.scope.kind ||
      candidate.scopeId !== expected.scope.id ||
      typeof candidate.draft !== "string" ||
      typeof candidate.applied !== "string" ||
      candidate.draft.length > 2_000 ||
      candidate.applied.length > 2_000 ||
      typeof candidate.updatedAt !== "number" ||
      !Number.isFinite(candidate.updatedAt)
    ) return null;

    const applied = normalizeIISAccessPurposeHeaderValue(candidate.applied);
    if (applied.length > 0 && (applied.length < 8 || applied.length > 2_000 || !isIISAccessPurposeHeaderByteSafe(applied))) return null;

    return {
      version: 1,
      userId: candidate.userId,
      workspaceId: candidate.workspaceId,
      scopeKind: candidate.scopeKind,
      scopeId: candidate.scopeId,
      draft: candidate.draft,
      applied,
      updatedAt: candidate.updatedAt,
    };
  } catch {
    return null;
  }
}

export function readIISAccessPurposeRecord(
  storage: IISSessionStorageLike,
  key: string,
  expected: { userId: number; workspaceId: number; scope: IISAccessPurposeScope },
): IISAccessPurposeRecord | null {
  try {
    const raw = storage.getItem(key);
    const parsed = parseIISAccessPurposeRecord(raw, expected);
    if (raw && !parsed) storage.removeItem(key);
    return parsed;
  } catch {
    return null;
  }
}

export function writeIISAccessPurposeRecord(
  storage: IISSessionStorageLike,
  key: string,
  record: IISAccessPurposeRecord,
): boolean {
  try {
    storage.setItem(key, JSON.stringify(record));
    return true;
  } catch {
    return false;
  }
}

export function pruneIISAccessPurposeRecordsForUser(storage: IISSessionStorageLike, userId: number): boolean {
  try {
    const keepPrefix = `${IIS_ACCESS_PURPOSE_STORAGE_PREFIX}user:${userId}:`;
    const remove: string[] = [];
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index);
      if (key?.startsWith(IIS_ACCESS_PURPOSE_STORAGE_PREFIX) && !key.startsWith(keepPrefix)) remove.push(key);
    }
    remove.forEach((key) => storage.removeItem(key));
    return true;
  } catch {
    return false;
  }
}

export function clearIISAccessPurposeRecords(storage: IISSessionStorageLike): boolean {
  try {
    const remove: string[] = [];
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index);
      if (key?.startsWith(IIS_ACCESS_PURPOSE_STORAGE_PREFIX)) remove.push(key);
    }
    remove.forEach((key) => storage.removeItem(key));
    return true;
  } catch {
    return false;
  }
}

/**
 * Read the current IIS purpose for a workspace across this tab's session store
 * and the same-origin shared store. Only workspace-scoped applied purpose is
 * synchronized; case-scoped purpose and editable drafts remain tab-local.
 * The returned record is still context only: IIS authorization and case access
 * are enforced by the server on every request.
 */
export function readIISAccessPurposeRecordWithWorkspaceSharing(
  sessionStorage: IISSessionStorageLike,
  sharedStorage: IISSessionStorageLike,
  key: string,
  expected: { userId: number; workspaceId: number; scope: IISAccessPurposeScope },
): IISAccessPurposeRecord | null {
  const sessionRecord = readIISAccessPurposeRecord(sessionStorage, key, expected);
  if (expected.scope.kind !== "workspace") return sessionRecord;

  const sharedRecord = readIISAccessPurposeRecord(sharedStorage, key, expected);
  const selected = sharedRecord && (!sessionRecord || sharedRecord.updatedAt > sessionRecord.updatedAt)
    ? sharedRecord
    : sessionRecord ?? sharedRecord;

  if (!selected) return null;

  // Keep the existing tab-local record usable by the IIS shell, while sharing
  // only the applied purpose. Never replicate an un-applied editable draft.
  const selectedIsShared = selected === sharedRecord;
  const sessionDraft = selectedIsShared ? selected.applied : (sessionRecord?.draft ?? selected.applied);
  const normalized = createIISAccessPurposeRecord(
    expected.userId,
    expected.workspaceId,
    expected.scope,
    sessionDraft,
    selected.applied,
    selected.updatedAt,
  );
  writeIISAccessPurposeRecord(sessionStorage, key, normalized);

  const shared = createIISAccessPurposeRecord(
    expected.userId,
    expected.workspaceId,
    expected.scope,
    "",
    selected.applied,
    selected.updatedAt,
  );
  writeIISAccessPurposeRecord(sharedStorage, key, shared);

  return normalized;
}

/**
 * Persist drafts in the current tab. For workspace scope, also persist a
 * draft-free applied-purpose record for sibling same-origin tabs. For case
 * scope, no shared record is written.
 */
export function writeIISAccessPurposeRecordWithWorkspaceSharing(
  sessionStorage: IISSessionStorageLike,
  sharedStorage: IISSessionStorageLike,
  key: string,
  record: IISAccessPurposeRecord,
): { sessionSaved: boolean; sharedSaved: boolean; persisted: boolean } {
  const sessionSaved = writeIISAccessPurposeRecord(sessionStorage, key, record);
  if (record.scopeKind !== "workspace") {
    return { sessionSaved, sharedSaved: true, persisted: sessionSaved };
  }

  const shared = createIISAccessPurposeRecord(
    record.userId,
    record.workspaceId,
    { kind: "workspace", id: "workspace" },
    "",
    record.applied,
    record.updatedAt,
  );
  const sharedSaved = writeIISAccessPurposeRecord(sharedStorage, key, shared);
  return { sessionSaved, sharedSaved, persisted: sessionSaved && sharedSaved };
}

