import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const appRoot = resolve(here, "..");
const registry = readFileSync(resolve(appRoot, "src/lib/guidebooks.ts"), "utf8");
const page = readFileSync(resolve(appRoot, "src/app/guidebooks/page.tsx"), "utf8");

assert.equal((registry.match(/volume: "VOLUME /g) ?? []).length, 4,
  "The public publication catalogue must contain four volumes.");

const domainBlock = registry.match(
  /export const V2_DOMAIN_GUIDEBOOKS[\s\S]*?= \[([\s\S]*?)\] as const;/,
)?.[1];
assert.ok(domainBlock, "The canonical V2 domain guidebook registry must exist.");
assert.equal((domainBlock.match(/number: "/g) ?? []).length, 8,
  "The operational guidebook programme must contain exactly eight domains.");
assert.match(domainBlock, /title: "Market Environment"/,
  "Market Environment must be a first-class operational domain.");
assert.match(domainBlock, /title: "Trust Intelligence"/,
  "Trust Intelligence must be a first-class operational domain.");
assert.doesNotMatch(domainBlock, /title: "Dashboard"/,
  "Dashboard is a cross-domain overview, not a ninth institutional domain.");
assert.doesNotMatch(domainBlock, /title: "TVS"|title: "Trading Verification System"/,
  "TVS is a system, not a top-level domain.");

const volumeFour = registry.match(/volume: "VOLUME IV"[\s\S]*?\n  },/)?.[0];
assert.ok(volumeFour, "Volume IV must be present.");
assert.match(volumeFour, /status: "UNDER_REVIEW"/,
  "Volume IV must remain under architecture review until its taxonomy is reconciled.");

assert.match(page, /guidebook\.status === "AVAILABLE"/,
  "Only available public volumes may expose publication links.");
assert.match(page, /isAuthenticated && activeWorkspaceId/,
  "Domain audit links must respect authenticated workspace context.");
assert.match(page, /Audit, implement, validate, publish/,
  "The controlled audit-to-release workflow must be visible.");
assert.match(page, /TVS is a verification system within Claim Operations/,
  "The guidebooks page must explain TVS ownership accurately.");

console.log("PASS: Guidebooks V2 hub taxonomy, publication gating and workflow contract.");
