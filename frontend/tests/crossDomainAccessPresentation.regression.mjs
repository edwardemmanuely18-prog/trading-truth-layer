import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");
let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

const placeholder = read("src/components/WorkspaceV2Placeholder.tsx");
check(placeholder.includes("TTL Institutional Platform"), "shared placeholder uses product terminology");
check(placeholder.includes("Domain capability roadmap"), "shared placeholder uses user-facing roadmap terminology");
check(!/\bV[12]\b/i.test(placeholder), "shared placeholder contains no internal version labels");

const failureComponent = read("src/components/WorkspaceRequestFailureNotice.tsx");
check(failureComponent.includes("resolveWorkspaceAccessError"), "shared failure notice classifies structured workspace access errors");
check(failureComponent.includes("<WorkspaceAccessNotice failure={accessFailure} />"), "access denial uses the shared access notice");
check(failureComponent.includes('state={{ state: "plan_unavailable" }}'), "commercial plan locks use the separate plan-unavailable presentation");
check(failureComponent.indexOf("if (isPlanUnavailable(error))") < failureComponent.indexOf("resolveWorkspaceAccessError(error)"), "commercial plan state is handled before permission-denial presentation");
check(failureComponent.includes('state: "service_unavailable"'), "network and server failures use the shared service state banner");
check(failureComponent.includes("isNetworkOrServiceFailure"), "ordinary request failures are not mislabeled as service outages");
check(failureComponent.includes("Request could not be completed"), "ordinary request failures use neutral request-error copy");
check(!/getWorkspacePageAccess|getWorkspaceQuotaProjection|\/billing|router\./i.test(failureComponent), "failure notice is presentation-only and does not implement access or commercial policy");

const routes = [
  ["src/app/workspace/[workspaceId]/due-diligence/page.tsx", "Due Diligence"],
  ["src/app/workspace/[workspaceId]/evidence-analytics/page.tsx", "Evidence Analytics"],
  ["src/app/workspace/[workspaceId]/integrity-analytics/page.tsx", "Integrity Analytics"],
  ["src/app/workspace/[workspaceId]/integrity-registry/page.tsx", "Integrity Registry"],
  ["src/app/workspace/[workspaceId]/risk-analytics/page.tsx", "Risk Analytics"],
  ["src/app/workspace/[workspaceId]/verification-analytics/page.tsx", "Verification Analytics"],
  ["src/app/workspace/[workspaceId]/report-center/page.tsx", "Report Center"],
];
for (const [relative, area] of routes) {
  const source = read(relative);
  check(source.includes("WorkspaceRequestFailureNotice"), `${area} imports and renders the shared request-failure presentation`);
  check(source.includes("setRequestFailure("), `${area} stores request failures rather than throwing them into the route error overlay`);
  check(source.includes(`areaLabel="${area}"`), `${area} identifies its context in the shared request-failure notice`);
}

// Existing commercial behavior is deliberately unchanged: page locks still route to Billing.
for (const [relative, area] of routes.filter(([relative]) => !relative.includes("integrity-registry"))) {
  const source = read(relative);
  check(source.includes('"page_locked"'), `${area} retains the existing page-lock response check`);
  check(source.includes('upgrade_required === true'), `${area} retains the existing upgrade-required response check`);
  check(source.includes("/billing?upgrade=true"), `${area} retains the existing Billing redirect`);
}

// The shared placeholder is consumed by multiple route pages; all inherit the same terminology correction.
const workspacePages = path.join(root, "src/app/workspace");
function walk(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const target = path.join(dir, entry.name);
    return entry.isDirectory() ? walk(target) : [target];
  });
}
const placeholderConsumers = walk(workspacePages)
  .filter((file) => file.endsWith("page.tsx"))
  .filter((file) => fs.readFileSync(file, "utf8").includes("WorkspaceV2Placeholder"));
check(placeholderConsumers.length === 14, `all 14 shared placeholder consumers are covered (found ${placeholderConsumers.length})`);

console.log(`Cross-domain access presentation regression: PASS (${assertions} assertions)`);
