import {
  buildIISAccessPurposeStorageKey,
  createIISAccessPurposeRecord,
  readIISAccessPurposeRecord,
  readIISAccessPurposeRecordWithWorkspaceSharing,
  writeIISAccessPurposeRecord,
  writeIISAccessPurposeRecordWithWorkspaceSharing,
  type IISAccessPurposeScope,
  type IISSessionStorageLike,
} from "../src/lib/iis-access-purpose-session";

class MemoryStorage implements IISSessionStorageLike {
  private readonly values = new Map<string, string>();
  get length(): number { return this.values.size; }
  key(index: number): string | null { return [...this.values.keys()][index] ?? null; }
  getItem(key: string): string | null { return this.values.get(key) ?? null; }
  setItem(key: string, value: string): void { this.values.set(key, String(value)); }
  removeItem(key: string): void { this.values.delete(key); }
}

function check(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
  console.log(`PASS | ${message}`);
}

const session = new MemoryStorage();
const shared = new MemoryStorage();
const workspaceScope: IISAccessPurposeScope = { kind: "workspace", id: "workspace" };
const expected = { userId: 12, workspaceId: 1, scope: workspaceScope };
const workspaceKey = buildIISAccessPurposeStorageKey(12, 1, workspaceScope);
const originalPurpose = "Quarterly institutional diligence and review";

// A purpose applied in another tab is represented by a draft-free shared row.
const sharedSeed = createIISAccessPurposeRecord(12, 1, workspaceScope, "", originalPurpose, 2_000);
check(writeIISAccessPurposeRecord(shared, workspaceKey, sharedSeed), "seed shared workspace purpose");
const restored = readIISAccessPurposeRecordWithWorkspaceSharing(session, shared, workspaceKey, expected);
check(restored?.applied === originalPurpose, "shared workspace purpose hydrates into the profile tab");
check(readIISAccessPurposeRecord(session, workspaceKey, expected)?.applied === originalPurpose, "shared purpose is mirrored into the current tab session");
check(readIISAccessPurposeRecord(shared, workspaceKey, expected)?.draft === "", "shared workspace record does not contain an editable draft");

const updatedPurpose = "Board-approved quarterly institutional review and monitoring";
const updatedRecord = createIISAccessPurposeRecord(12, 1, workspaceScope, "editable draft", updatedPurpose, 3_000);
const saved = writeIISAccessPurposeRecordWithWorkspaceSharing(session, shared, workspaceKey, updatedRecord);
check(saved.sessionSaved && saved.sharedSaved && saved.persisted, "applied workspace purpose saves to both stores");
check(readIISAccessPurposeRecord(shared, workspaceKey, expected)?.applied === updatedPurpose, "updated applied purpose is visible to sibling tabs");
check(readIISAccessPurposeRecord(shared, workspaceKey, expected)?.draft === "", "editable draft remains tab-local after update");

const caseScope: IISAccessPurposeScope = { kind: "case", id: "case-77" };
const caseKey = buildIISAccessPurposeStorageKey(12, 1, caseScope);
const caseRecord = createIISAccessPurposeRecord(12, 1, caseScope, "case draft", "Case-specific investigative review", 4_000);
const caseSaved = writeIISAccessPurposeRecordWithWorkspaceSharing(
  session,
  shared,
  caseKey,
  caseRecord,
);
check(caseSaved.sessionSaved && caseSaved.persisted, "case-specific purpose remains usable in its own tab");
check(shared.getItem(caseKey) === null, "case-specific purpose is never written to shared workspace storage");
check(session.getItem(caseKey) !== null, "case-specific purpose stays in session storage");

console.log("RESULT: 10/10 runtime helper assertions passed.");
