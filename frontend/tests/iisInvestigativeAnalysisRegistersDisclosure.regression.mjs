import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const root = process.cwd();
const workbenchPath = path.join(root, "src/components/institutional-investigation-v2/operations/IISOperationalWorkbench.tsx");
const pagePath = path.join(root, "src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/investigative-analysis/page.tsx");
const temporalPagePath = path.join(root, "src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/temporal-reconstruction/page.tsx");

const workbench = fs.readFileSync(workbenchPath, "utf8");
const page = fs.readFileSync(pagePath, "utf8");
const temporalPage = fs.readFileSync(temporalPagePath, "utf8");
let assertions = 0;
const check = (condition, message) => {
  assertions += 1;
  assert.ok(condition, message);
};

const expectedDatasets = [
  ["workpapers", "Analytical Workpapers"],
  ["market", "Market Environment"],
  ["exposures", "Strategy & Portfolio Exposures"],
  ["financing", "Financing & Liquidity"],
  ["events", "Observed Events"],
  ["outcomes", "Outcomes"],
  ["claim-context", "Evidence & Claim Context"],
];

for (const [id, title] of expectedDatasets) {
  check(page.includes(`id: "${id}", title: "${title}"`), `The ${title} authorized register must remain configured.`);
}
check(expectedDatasets.length === 7, "All seven user-visible case registers must be covered.");
check(page.includes("collapsibleDatasets"), "Investigative Analysis must opt into collapsible case registers.");
check(workbench.includes("collapsibleDatasets?: boolean"), "The workbench must expose an opt-in collapsible-register contract.");
check(workbench.includes("collapsibleDatasets = false"), "Collapsible registers must be disabled by default for other workbench pages.");
check(workbench.includes("collapsible={collapsibleDatasets}"), "The opt-in must be propagated to each visible register panel.");
check(workbench.includes("defaultOpen={collapsibleDatasets && index === 0}"), "Only the first register should default open, matching the temporal-register pattern.");
check(workbench.includes("const [expanded, setExpanded] = useState(defaultOpen)"), "Each register must retain its own disclosure state.");
check(workbench.includes("aria-expanded={expanded}"), "Each register disclosure must expose its expanded state accessibly.");
check(workbench.includes("aria-controls={contentId}"), "Each register disclosure must identify its controlled content.");
check(workbench.includes("hidden={!expanded}"), "Collapsed register content must be hidden without unmounting record tables.");
check(workbench.includes("Object.values(value).filter(Array.isArray)"), "The register count badge must derive from returned collection arrays.");
check(workbench.includes("records.length"), "Register counts must reflect returned record counts, not a fixed label.");
check(/<IISActionButton[\s\S]*?onClick=\{onReload\}[\s\S]*?>\s*Refresh\s*<\/IISActionButton>/.test(workbench), "Per-register refresh must remain available.");
check(/<\/button>\s*<IISActionButton/.test(workbench), "Refresh must remain a separate action, not nested inside the disclosure control.");
check(workbench.includes("Refreshing all registers…") && workbench.includes("onClick={() => void reloadAll()}"), "Refresh all must remain available.");
check(workbench.includes("<DatasetValueView value={value} fullWidth={fullWidth} />"), "Existing authorized register rendering and record detail tables must be preserved.");
check(workbench.includes("visibleDatasets.map((spec, index)"), "The register panels must continue to render from the existing authorized visible dataset set.");
check(workbench.includes("const lookupErrors = datasets.filter((spec) => spec.visible === false && datasetErrors[spec.id])"), "Hidden lookup error handling must remain unchanged.");
check(!temporalPage.includes("collapsibleDatasets"), "Temporal Reconstruction must not be opted into the new workbench accordion mode by this patch.");
check(workbench.includes("if (collapsible)"), "The existing non-collapsible workbench presentation must remain the default branch.");
check(workbench.includes("{group.items.map((spec) => <OperationPanel"), "Governed operation panels must remain independent of register disclosure state.");

console.log(`IIS Investigative Analysis register disclosure regression: PASS\nAssertions: ${assertions}`);
