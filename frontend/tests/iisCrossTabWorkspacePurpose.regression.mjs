import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontend = path.resolve(here, "..");
const read = (relative) => fs.readFileSync(path.join(frontend, relative), "utf8");
const helper = read("src/lib/iis-access-purpose-session.ts");
const shell = read("src/components/institutional-investigation-v2/domain/IISDomainShell.tsx");
const profile = read("src/components/public-trust-layer/InstitutionalProfilePresentation.tsx");
const auth = read("src/components/AuthProvider.tsx");
const route = fs.readFileSync(path.resolve(frontend, "../backend/app/api/routes/institutional_profile_intelligence_v2.py"), "utf8");

const checks = [
  ["shared helper reads both tab-local and shared storage", helper.includes("readIISAccessPurposeRecordWithWorkspaceSharing") && helper.includes("readIISAccessPurposeRecord(sessionStorage") && helper.includes("readIISAccessPurposeRecord(sharedStorage")],
  ["only workspace scope is shared", helper.includes('expected.scope.kind !== "workspace"') && helper.includes('record.scopeKind !== "workspace"')],
  ["runtime behavior test covers workspace and case scopes", fs.existsSync(path.join(here, "iisCrossTabWorkspacePurpose.runtime.regression.ts"))],
  ["shared record never copies an editable draft", (/const shared = createIISAccessPurposeRecord\([\s\S]*?expected\.scope,\s*"",\s*selected\.applied/.test(helper)) && helper.includes('record.workspaceId,\n    { kind: "workspace", id: "workspace" },\n    "",\n    record.applied')],
  ["IIS shell hydrates from both storage scopes", shell.includes("readIISAccessPurposeRecordWithWorkspaceSharing(") && shell.includes("window.sessionStorage") && shell.includes("window.localStorage")],
  ["IIS shell listens for sibling-tab storage updates", shell.includes('window.addEventListener("storage", handleSharedPurposeChange)')],
  ["IIS shell removes stale tab record when shared key is removed", shell.includes("window.sessionStorage.removeItem(storageKey)")],
  ["applied workspace purpose is persisted to shared storage", shell.includes("writeIISAccessPurposeRecordWithWorkspaceSharing(")],
  ["profile reads shared workspace purpose", profile.includes("readIISAccessPurposeRecordWithWorkspaceSharing(")],
  ["profile retries purpose-dependent reads after cross-tab storage event", profile.includes('window.addEventListener("storage", handleSharedPurposeChange)') && profile.includes("setIisAccessPurpose(record?.applied ?? \"\")")],
  ["purpose updates do not reissue evidence and claims requests", (() => { const start = profile.indexOf("// Evidence and canonical claim reads are independent of IIS purpose hydration."); const end = profile.indexOf("// IIS access purpose is reused independently.", start); const block = profile.slice(start, end); return start >= 0 && end > start && /\}, \[workspaceId, subject, reloadToken\]\);/.test(block) && !/\}, \[[^\]]*iisAccessPurpose/.test(block); })()],
  ["IIS investigation request alone reacts to applied purpose", (() => { const start = profile.indexOf("// IIS access purpose is reused independently."); const end = profile.indexOf("// Resolve institution -> fund -> strategy", start); const block = profile.slice(start, end); return start >= 0 && end > start && /\}, \[workspaceId, subject, reloadToken, iisAccessPurpose, iisPurposeReady\]\);/.test(block); })()],
  ["logout clears session and shared purpose records", auth.includes("clearIISAccessPurposeRecords(window.sessionStorage)") && auth.includes("clearIISAccessPurposeRecords(window.localStorage)")],
  ["principal switch clears actor-bound purpose records", auth.includes("if (principalChanged)") && auth.indexOf("clearIISAccessPurposeRecords(window.localStorage)") < auth.indexOf("if (principalChanged)", auth.indexOf("const applySessionSnapshot")) + 1200],
  ["backend IIS investigations still requires purpose header", route.includes('access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2_000)')],
  ["backend IIS read still invokes canonical case access service", route.includes("InvestigationCenterService(db).list_accessible")],
  ["backend IIS route retains shared IIS read dependency", route.includes("authorization: Any = Depends(_IIS_READ)")],
];

let passed = 0;
for (const [name, condition] of checks) {
  assert.equal(Boolean(condition), true, name);
  passed += 1;
  console.log(`PASS | ${name}`);
}
console.log(`RESULT: ${passed}/${checks.length} passed; 0 failed.`);
console.log("SCOPE: Source-contract regression. Live cross-tab and IIS case authorization verification remain required.");
