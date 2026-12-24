import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const nextConfig = readFileSync("next.config.ts", "utf8");
const route = readFileSync(
  "src/app/api/internal/ptl-artifact-gateway/[workspaceId]/route.ts",
  "utf8",
);

const specificRewrite = nextConfig.indexOf(
  'source: "/api/workspaces/:workspaceId/public-trust-layer/artifacts"',
);
const generalRewrite = nextConfig.indexOf('source: "/api/:path*"');

assert.ok(specificRewrite >= 0, "PTL artifact generation must have a dedicated internal rewrite");
assert.ok(generalRewrite >= 0, "The general API rewrite must remain configured");
assert.ok(
  specificRewrite < generalRewrite,
  "The PTL artifact rewrite must precede the general external API rewrite",
);
assert.match(
  nextConfig.slice(specificRewrite, generalRewrite),
  /destination:\s*"\/api\/internal\/ptl-artifact-gateway\/:workspaceId"/,
);
assert.match(route, /export const runtime = "nodejs"/);
assert.match(route, /export const maxDuration = 300/);
assert.match(route, /export async function GET/);
assert.match(route, /export async function POST/);

process.stdout.write("PTL artifact proxy source contract: passed\n");
