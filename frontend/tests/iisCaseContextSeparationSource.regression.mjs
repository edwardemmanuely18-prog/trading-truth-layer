import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const testDirectory = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(testDirectory, "..");
const read = (relativePath) => readFileSync(path.join(frontendRoot, relativePath), "utf8");

const shell = read("src/components/institutional-investigation-v2/cases/CaseWorkspaceShell.tsx");
const overview = read("src/components/institutional-investigation-v2/cases/CaseOverview.tsx");
const loader = read("src/components/institutional-investigation-v2/shared/IISCaseSubpageLoader.tsx");
const operationalWorkbench = read("src/components/institutional-investigation-v2/operations/IISOperationalWorkbench.tsx");

const overviewBranchStart = shell.indexOf('{activeModule === "overview" ? (');
const governanceBoundaryStart = shell.indexOf('<section\n        aria-label="Case governance boundary"');
assert.notEqual(overviewBranchStart, -1, "Case shell must branch on the overview module.");
assert.notEqual(governanceBoundaryStart, -1, "Mandatory governance boundary must remain in the shared shell.");
assert.ok(governanceBoundaryStart > overviewBranchStart, "Overview-specific context must precede the persistent governance boundary.");

const conditionalContext = shell.slice(overviewBranchStart, governanceBoundaryStart);
assert.match(conditionalContext, /<CaseHeader workspaceId=\{workspaceId\} record=\{record\} \/>/, "Full case introduction must render in the overview branch.");
assert.match(conditionalContext, /<CaseStatusPanel record=\{record\} \/>/, "Full case status panel must render in the overview branch.");
assert.match(conditionalContext, /data-iis-case-context="operational-section"/, "Operational sections must receive the compact case identity context.");
assert.match(conditionalContext, /Case overview/, "Operational sections must have a direct path back to the Overview route.");
assert.match(conditionalContext, /encodeURIComponent\(String\(record\.investigation_id/, "Overview link must encode the case identifier.");
assert.match(conditionalContext, /record\.case_classification/, "Operational case context must retain the classification label.");
assert.equal((shell.match(/<CaseHeader workspaceId=/g) || []).length, 1, "Full case introduction must have a single conditional render location.");
assert.equal((shell.match(/<CaseStatusPanel record=/g) || []).length, 1, "Full case status panel must have a single conditional render location.");

const lifecycleStart = overview.indexOf('data-iis-case-lifecycle="required-path"');
assert.notEqual(lifecycleStart, -1, "Overview must own the positive-path authority lifecycle guide.");
const lifecycleEnd = overview.indexOf('<section className={sectionCard}>', lifecycleStart);
assert.ok(lifecycleEnd > lifecycleStart, "Lifecycle guide must be a separate Overview section.");
const lifecycle = overview.slice(lifecycleStart, lifecycleEnd);
assert.match(lifecycle, /id="iis-overview-authority-lifecycle-heading"/, "Lifecycle heading must satisfy its accessible labelled-by reference.");
for (const label of [
  "Case registered",
  "Mandate and scope prepared",
  "Independent approval",
  "Governed execution",
  "Draft creation is not approval",
  "does not grant access",
]) {
  assert.ok(lifecycle.includes(label), `Overview lifecycle guide is missing: ${label}`);
}

assert.match(shell, /aria-label="Case governance boundary"/, "Case-level governance boundary must remain present on every case page.");
assert.ok(shell.includes("Case-level access remains mandatory"), "Governance boundary heading must remain visible on every case page.");
assert.match(shell, /activeModule\?: ActiveCaseModule/, "Case shell must preserve explicit page identity.");
assert.match(loader, /activeModule=\{activeModule\}/, "Shared subpage loader must continue forwarding each active module.");
assert.match(operationalWorkbench, /<h1[^>]*>\{title\}<\/h1>/, "Reusable workbench must retain its page-specific title.");
assert.match(operationalWorkbench, /\{subtitle\}/, "Reusable workbench must retain its page-specific description.");
assert.match(operationalWorkbench, /Governed operations/, "Operational action context must remain present.");

console.log("IIS case context separation source-contract regression: PASS");
console.log("Assertions: 27");
console.log("Scope: Overview-only introduction, required authority lifecycle guide, compact operational context, persistent governance boundary and section context.");