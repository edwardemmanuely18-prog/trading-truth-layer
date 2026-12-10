import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontend = path.resolve(here, "..");
const read = (relative) => fs.readFileSync(path.join(frontend, relative), "utf8");
const shell = read("src/components/institutional-investigation-v2/domain/IISDomainShell.tsx");
const helper = read("src/lib/iis-access-purpose-session.ts");
const profile = read("src/components/public-trust-layer/InstitutionalProfilePresentation.tsx");

const hydrationStart = shell.indexOf("const sessionStore = window.sessionStorage;");
const workspaceKeyAt = shell.indexOf("const workspaceStorageKey = buildIISAccessPurposeStorageKey(", hydrationStart);
const workspaceReadAt = shell.indexOf("const workspaceRecord = readIISAccessPurposeRecordWithWorkspaceSharing(", workspaceKeyAt);
const routeReadAt = shell.indexOf("const record = scope.kind === \"workspace\"", workspaceReadAt);

const checks = [
  ["workspace-purpose migration runs independently of current IIS case/workspace route", hydrationStart >= 0 && workspaceKeyAt > hydrationStart && workspaceReadAt > workspaceKeyAt],
  ["migration derives the canonical workspace scope key", /const workspaceScope = \{ kind: \"workspace\" as const, id: \"workspace\" \}/.test(shell) && /userId,\s*workspaceId,\s*workspaceScope/.test(shell.slice(workspaceKeyAt, workspaceReadAt))],
  ["migration reads the legacy tab record and shared record", /sessionStore,\s*sharedStore,\s*workspaceStorageKey/.test(shell.slice(workspaceReadAt, routeReadAt))],
  ["workspace migration happens before route-specific purpose hydration", routeReadAt > workspaceReadAt],
  ["case-specific purpose continues to hydrate from session storage", /: readIISAccessPurposeRecordWithWorkspaceSharing\(\s*sessionStore,\s*sessionStore,\s*storageKey/.test(shell)],
  ["shared copy remains draft-free", /const shared = createIISAccessPurposeRecord\([\s\S]*?expected\.scope,\s*\"\",\s*selected\.applied/.test(helper)],
  ["case-specific purposes are never written to shared storage", /if \(record\.scopeKind !== \"workspace\"\)/.test(helper)],
  ["profile reacts to sibling-tab shared-purpose changes", profile.includes('window.addEventListener("storage", handleSharedPurposeChange)')],
  ["profile continues to read the shared workspace-purpose record", profile.includes("readIISAccessPurposeRecordWithWorkspaceSharing(")],
];

let passed = 0;
for (const [name, ok] of checks) {
  assert.equal(Boolean(ok), true, name);
  passed += 1;
  console.log(`PASS | ${name}`);
}
console.log(`RESULT: ${passed}/${checks.length} passed; 0 failed.`);
console.log("SCOPE: Route-independent migration contract. Live browser storage and IIS authorization remain separate acceptance gates.");
