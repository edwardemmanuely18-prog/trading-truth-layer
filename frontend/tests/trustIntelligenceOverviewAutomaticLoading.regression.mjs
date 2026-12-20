import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const root = process.cwd();
const overview = fs.readFileSync(
  path.join(root, "src", "components", "trust-intelligence-v2", "TrustIntelligenceOverview.tsx"),
  "utf8",
);
const hierarchy = fs.readFileSync(
  path.join(root, "src", "components", "trust-intelligence-v2", "TrustIntelligenceWorkspaceClaimMonitoring.tsx"),
  "utf8",
);
const boundary = fs.readFileSync(
  path.join(root, "src", "components", "trust-intelligence-v2", "TrustIntelligenceDataBoundary.tsx"),
  "utf8",
);

const checks = [
  [
    "Workspace history continues automatically after each completed page",
    /workspaceHistory\.loaded[\s\S]*?workspaceHistory\.hasMore[\s\S]*?workspaceHistory\.loadMore\(\)/.test(overview),
  ],
  [
    "Automatic pagination pauses while a request is active",
    /workspaceHistory\.loading/.test(overview) && /!workspaceHistory\.loading/.test(overview),
  ],
  [
    "Automatic pagination stops on a reported read error",
    /!workspaceHistory\.error/.test(overview),
  ],
  [
    "Analytical overview remains part of the normal page",
    overview.includes("<TrustIntelligenceAnalyticalOverview analytical={analyticalIntelligence} data={overviewData} />"),
  ],
  [
    "Institutional monitoring graph gallery remains part of the normal page",
    overview.includes("<TrustIntelligenceGraphGallery"),
  ],
  [
    "Pillar diagnostics remain part of the normal page",
    overview.includes("<TrustIntelligencePillarIntelligence data={overviewData} />"),
  ],
  [
    "History details remain rendered in the hierarchy component",
    hierarchy.includes("Workspace claim monitoring hierarchy") && hierarchy.includes("Version history"),
  ],
  [
    "No user-triggered first-page or next-page actions remain",
    !hierarchy.includes("Load workspace claim history") &&
      !hierarchy.includes("Load next page") &&
      !hierarchy.includes("onLoadMoreHistory") &&
      !hierarchy.includes("onLoadHistory"),
  ],

  [
    "A failed projection request must not start canonical history fallback",
    /projectionFallbackAllowed[\s\S]*?!projectionRequestFailed[\s\S]*?\["NOT_BUILT", "NOT_CONFIGURED"\]/.test(overview) &&
      /if \(projectionFallbackAllowed && !inlineHistoryComplete\)/.test(overview),
  ],
  [
    "Projection transport is decoded by the browser boundary",
    boundary.includes("decodeWorkspaceProjectionTransport") &&
      /payload_transport/.test(boundary),
  ],
  [
    "Projection errors are shown instead of silently falling back",
    overview.includes("Automatic history fallback is paused"),
  ],
  [
    "Background requests use the maximum supported bounded page size",
    /getTrustIntelligenceWorkspaceClaimPage\(workspaceId,\s*\{\s*limit:\s*10,/.test(boundary),
  ],
];

for (const [description, passed] of checks) {
  assert.equal(passed, true, description);
}

console.log(`Trust Intelligence overview automatic loading regression: PASS (${checks.length} assertions)`);
