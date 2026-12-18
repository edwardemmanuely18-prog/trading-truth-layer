import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const overviewPath = path.join(
  process.cwd(),
  "src",
  "components",
  "trust-intelligence-v2",
  "TrustIntelligenceOverview.tsx"
);
const hierarchyPath = path.join(
  process.cwd(),
  "src",
  "components",
  "trust-intelligence-v2",
  "TrustIntelligenceWorkspaceClaimMonitoring.tsx"
);
const boundaryPath = path.join(
  process.cwd(),
  "src",
  "components",
  "trust-intelligence-v2",
  "TrustIntelligenceDataBoundary.tsx"
);

const overview = fs.readFileSync(overviewPath, "utf8");
const hierarchy = fs.readFileSync(hierarchyPath, "utf8");
const boundary = fs.readFileSync(boundaryPath, "utf8");

const checks = [
  [
    "All workspace history pages are fetched automatically",
    overview.includes("void workspaceHistory.loadMore();"),
  ],
  [
    "Background paging waits for an active load to finish",
    overview.includes("!workspaceHistory.loading") &&
      overview.includes("!workspaceHistory.error"),
  ],
  [
    "The analytical overview is rendered from the arriving canonical workspace data",
    /workspaceHistory\.loaded[\s\S]*?TrustIntelligenceAnalyticalOverview analytical=\{analyticalIntelligence\}/.test(overview),
  ],
  [
    "Pillar intelligence is restored from the canonical workspace data",
    /workspaceHistory\.loaded[\s\S]*?TrustIntelligencePillarIntelligence data=\{overviewData\}/.test(overview),
  ],
  [
    "Institutional monitoring graphs receive loaded history before the last page",
    /if \(!inlineHistoryComplete && !workspaceHistory\.loaded\) return \{\};[\s\S]*?pillar_intelligence: pillarIntelligence/.test(overview),
  ],
  [
    "The monitoring hierarchy contains no user-triggered page-loading buttons",
    !/<button\b|Load next page|Load workspace claim history|onLoadMoreHistory|onLoadHistory/.test(hierarchy),
  ],
  [
    "Workspace history requests use the maximum bounded page size",
    /limit:\s*10/.test(boundary),
  ],
  [
    "Progress is explicit while history is still being assembled",
    hierarchy.includes("Loading remaining history…") &&
      overview.includes("projection_population_status"),
  ],
];

for (const [description, passed] of checks) {
  assert.equal(passed, true, description);
}

console.log(
  `Trust Intelligence automatic history and restored overview regression: PASS (${checks.length} assertions)`
);
