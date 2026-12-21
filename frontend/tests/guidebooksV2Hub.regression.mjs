import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const appRoot = resolve(here, "..");
const registry = readFileSync(resolve(appRoot, "src/lib/guidebooks.ts"), "utf8");
const page = readFileSync(resolve(appRoot, "src/app/guidebooks/page.tsx"), "utf8");

const domainBlock = registry.match(
  /export const V2_DOMAIN_GUIDEBOOKS[\s\S]*?= \[([\s\S]*?)\] as const;/,
)?.[1];
assert.ok(domainBlock, "The canonical V2 domain guidebook registry must exist.");
assert.equal((domainBlock.match(/number: "/g) ?? []).length, 8,
  "The operational guidebook programme must contain exactly eight domains.");
assert.equal((domainBlock.match(/publicationState: "PUBLIC_PREVIEW"/g) ?? []).length, 1,
  "Exactly one domain must be marked as the available public preview.");
assert.equal((domainBlock.match(/publicationState: "IN_PREPARATION"/g) ?? []).length, 7,
  "The remaining seven domains must remain in preparation.");
assert.equal((domainBlock.match(/auditState: "AWAITING_AUDIT"/g) ?? []).length, 8,
  "Internal audit state must remain separately recorded for every domain.");
assert.match(domainBlock, /number: "01"[\\s\\S]*?publicationState: "PUBLIC_PREVIEW"/,
  "Evidence Acquisition must be the first public preview.");
assert.doesNotMatch(domainBlock, /auditState: "PUBLIC_PREVIEW"|publicationState: "AWAITING_AUDIT"/,
  "Publication availability and internal audit state must not be conflated.");
assert.match(domainBlock, /title: "Market Environment"/,
  "Market Environment must be a first-class operational domain.");
assert.match(domainBlock, /title: "Trust Intelligence"/,
  "Trust Intelligence must be a first-class operational domain.");
assert.doesNotMatch(domainBlock, /title: "Dashboard"/,
  "Dashboard is a cross-domain overview, not a ninth institutional domain.");
assert.doesNotMatch(domainBlock, /title: "TVS"|title: "Trading Verification System"/,
  "TVS is a system, not a top-level domain.");

assert.doesNotMatch(registry, /VOLUME I|VOLUME II|VOLUME III|VOLUME IV|PublicGuidebook|downloadUrl|readUrl/,
  "The V2 guidebook registry must not contain the legacy V1 publication catalogue.");

assert.equal((registry.match(/id: "(domains|workflows|roles)"/g) ?? []).length, 3,
  "The V2 guidebook model must expose exactly three guidebook families.");
assert.match(registry, /Domain guidebooks/);
assert.match(registry, /Institutional workflows/);
assert.match(registry, /Role-based guidebooks/);

assert.match(page, /<Navbar workspaceId=/,
  "The guidebook page must use the native TTL navigation shell.");
assert.match(page, /Guidebook Centre/,
  "The page must be presented as the V2 Guidebook Centre.");
assert.match(page, /GUIDEBOOK_FAMILIES\.map/,
  "The three guidebook families must be selectable.");
assert.match(page, /V2_DOMAIN_GUIDEBOOKS\.filter/,
  "The searchable domain list must be derived from the canonical registry.");
assert.match(page, /filteredDomains\.map/,
  "The eight domain guidebook cards must render the filtered canonical registry.");
assert.doesNotMatch(page, /GUIDEBOOK_DELIVERY_WORKFLOW|Controlled delivery|Audit, reconcile, implement, validate/i,
  "Internal controlled-delivery methodology must not appear in the customer-facing Guidebook Centre.");
assert.match(page, /Guidebook Centre is intentionally public/,
  "The Guidebook Centre must remain publicly readable regardless of authentication.");
assert.match(page, /isAuthenticated && activeWorkspaceId/,
  "Only workspace-audit links may depend on authenticated workspace context.");
assert.match(page, /Open workspace audit/,
  "Authenticated users must have a clearly labelled route into workspace audit.");
assert.doesNotMatch(page, /Sign in to inspect|Sign in to select a workspace/,
  "Public guidebook previews must not present sign-in as a prerequisite to reading.");
assert.match(page, /public preview is readable without an account/i,
  "The public preview's access boundary must be explicit.");
assert.match(page, /domain\\.publicationState/,
  "Publication badges must be driven by the canonical registry state.");
assert.match(page, /TVS is a verification system within Claim Operations/,
  "The page must explain TVS ownership accurately.");
assert.doesNotMatch(page, /VOLUME I|VOLUME II|VOLUME III|VOLUME IV|Public guidebook volumes|Publications|Download PDF|Read online/,
  "The Guidebooks V2 page must not display legacy publication volumes or links.");

console.log("PASS: Guidebooks V2 native page, eight-domain taxonomy, three families, workspace routing and legacy-volume removal.");
