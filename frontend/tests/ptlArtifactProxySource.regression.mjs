import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const api = readFileSync("src/lib/public-trust-layer-api.ts", "utf8");
const route = readFileSync(
  "src/app/api/internal/ptl-artifact-gateway/[workspaceId]/route.ts",
  "utf8",
);

assert.match(
  api,
  /return `\/api\/internal\/ptl-artifact-gateway\/\$\{workspaceId\}`/,
  "PTL artifact list/create must use the same-origin function gateway",
);
assert.match(
  api,
  /apiFetch<PTLArtifactList>\(\`\$\{artifactGatewayPath\(workspaceId\)\}\?\$\{query\.toString\(\)\}\`/,
  "PTL artifact listing must use the gateway and preserve pagination filters",
);
assert.match(
  api,
  /apiFetch<PTLArtifactRecord>\(artifactGatewayPath\(workspaceId\)/,
  "PTL artifact creation must use the gateway",
);
assert.match(route, /export const runtime = "nodejs"/);
assert.match(route, /export const maxDuration = 300/);
assert.match(route, /export async function GET/);
assert.match(route, /export async function POST/);

process.stdout.write("PTL artifact proxy source contract: passed\\n");
