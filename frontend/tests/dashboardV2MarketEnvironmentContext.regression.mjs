import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const api = fs.readFileSync(path.join(root, "src/lib/dashboard-v2-api.ts"), "utf8");
const client = fs.readFileSync(path.join(root, "src/components/dashboard-v2/MarketEnvironmentContextClient.tsx"), "utf8");
const page = fs.readFileSync(path.join(root, "src/app/workspace/[workspaceId]/dashboard/market-environment-context/page.tsx"), "utf8");

assert.match(api, /getDashboardV2MarketEnvironmentContext\(/);
assert.match(api, /\/dashboard\/v2\/market-environment-context/);
assert.match(client, /apiFetch<DashboardMarketEnvironmentContextResponse>/);
assert.match(client, /method: "GET"/);
assert.match(client, /cache: "no-store"/);
assert.match(api, /PLATFORM_GLOBAL/);
assert.match(client, /GLOBAL scope only/);
assert.match(client, /Coverage state/);
assert.match(client, /Freshness assessment/);
assert.match(client, /older snapshots are not mixed/);
assert.match(client, /Not in latest snapshot/);
assert.match(api, /snapshot_is_complete/);
assert.match(api, /snapshot_coherence_status/);
assert.match(client, /Snapshot-level coherence/);
assert.doesNotMatch(client, /<p[^>]*>Coherence<\/p>/);
assert.match(api, /scope: "WORKSPACE"/);
assert.match(client, /universal_market_score/);
assert.match(client, /causal_attribution/);
assert.match(client, /regime_classification/);
assert.match(client, /"claim-context"/);
assert.doesNotMatch(client, /executeMarketEnvironmentAcquisition|materializeMarketEnvironmentState|recomputeMarketEnvironmentAnalytics|createMarketEnvironmentClaimContext/);
assert.doesNotMatch(client, /credential_env_names|API_TOKEN|raw_payload|credentials_configured|credentials_missing/);
assert.match(client, /credential_readiness_not_assessed/);
assert.match(page, /MarketEnvironmentContextClient/);
assert.doesNotMatch(page, /WorkspaceV2Placeholder/);

console.log("DASHBOARD_V2_MARKET_ENVIRONMENT_CONTEXT_SOURCE_REGRESSION=PASS");
