import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const appRoot = resolve(here, "..");
const registry = readFileSync(resolve(appRoot, "src/lib/guidebooks.ts"), "utf8");
const page = readFileSync(resolve(appRoot, "src/app/guidebooks/page.tsx"), "utf8");
const metadata = readFileSync(resolve(appRoot, "src/app/guidebooks/layout.tsx"), "utf8");
const publicNavbar = readFileSync(resolve(appRoot, "src/components/guidebooks/GuidebooksPublicNavbar.tsx"), "utf8");
const evidenceAcquisition = readFileSync(
  resolve(appRoot, "src/app/guidebooks/domains/evidence-acquisition/page.tsx"),
  "utf8",
);

const domainBlock = registry.match(
  /export const V2_DOMAIN_GUIDEBOOKS[\s\S]*?= \[([\s\S]*?)\] as const;/,
)?.[1];
assert.ok(domainBlock, "The canonical V2 domain guidebook registry must exist.");
assert.equal((domainBlock.match(/number: "/g) ?? []).length, 8,
  "The operational guidebook programme must contain exactly eight domains.");
assert.match(domainBlock, /title: "Market Environment"/);
assert.match(domainBlock, /title: "Trust Intelligence"/);
assert.doesNotMatch(domainBlock, /title: "Dashboard"/,
  "Dashboard is a cross-domain overview, not a ninth institutional domain.");
assert.doesNotMatch(domainBlock, /title: "TVS"|title: "Trading Verification System"/,
  "TVS is a system, not a top-level domain.");
assert.doesNotMatch(registry, /VOLUME I|VOLUME II|VOLUME III|VOLUME IV|PublicGuidebook|downloadUrl|readUrl/);
assert.equal((registry.match(/id: "(domains|workflows|roles)"/g) ?? []).length, 3,
  "Exactly three guidebook families must exist.");
assert.match(registry, /Domain guidebooks/);
assert.match(registry, /Institutional workflows/);
assert.match(registry, /Role-based guidebooks/);
assert.doesNotMatch(registry, /GUIDEBOOK_DELIVERY_WORKFLOW|Controlled delivery/);

assert.match(page, /<GuidebooksPublicNavbar\s*\/>/,
  "The Guidebook Centre must use its dedicated public navigation.");
assert.match(page, /Guidebook Centre/);
assert.match(page, /Public knowledge library/);
assert.match(page, /GUIDEBOOK_FAMILIES\.map/);
assert.match(page, /V2_DOMAIN_GUIDEBOOKS\.filter/);
assert.match(page, /filteredDomains\.map/);
assert.doesNotMatch(page, /useAuth|AuthProvider|isAuthenticated|activeWorkspaceId|workspaceId|Audit workspace|Workspace context|Sign in to inspect|\/login/,
  "Public guidebook browsing must not depend on authentication or workspace context.");
assert.doesNotMatch(page, /Controlled delivery|GUIDEBOOK_DELIVERY_WORKFLOW|Audit, reconcile, implement, validate/,
  "Internal production methodology must not appear in the public Guidebook Centre.");
assert.doesNotMatch(page, /VOLUME I|VOLUME II|VOLUME III|VOLUME IV|Publications|Download PDF|Read online/);
assert.doesNotMatch(page, /href=\{\x60\/guidebooks\/(domains|workflows|roles)\//,
  "Unpublished guidebook detail routes must not be advertised as working links.");

assert.match(publicNavbar, /Trading Truth Layer/);
assert.match(publicNavbar, /href="\/"/);
assert.match(publicNavbar, /href="\/how-it-works"/);
assert.match(publicNavbar, /href="\/guidebooks"/);
assert.doesNotMatch(publicNavbar, /useAuth|AuthProvider|workspace|notifications|entitlement/i,
  "Public guidebook navigation must not invoke workspace or session dependencies.");

assert.match(metadata, /canonical: "https:\/\/www\.tradingtruthlayer\.com\/guidebooks"/);
assert.match(metadata, /Public TTL V2 guidebooks/);

assert.match(evidenceAcquisition, /TTL-GB-DOM-01/);
assert.match(evidenceAcquisition, /Institutional Evidence Connectivity/);
assert.match(evidenceAcquisition, /General acquisition is disabled/);
assert.match(evidenceAcquisition, /Device approval registers the computer only/);
assert.match(evidenceAcquisition, /verification before synchronization/);
assert.match(evidenceAcquisition, /canonical evidence registration/);
assert.match(evidenceAcquisition, /Adapter Registry/);
assert.match(evidenceAcquisition, /Diagnostics/);
assert.match(evidenceAcquisition, /Preview status/);
assert.doesNotMatch(evidenceAcquisition, /\/workspace\/\$\{workspaceId\}|useAuth|AuthProvider|Sign in to/);

console.log("PASS: Public Guidebook Centre, anonymous navigation, three-family/eight-domain taxonomy, no internal delivery or V1 volume catalogue, no unpublished links, SEO metadata and Evidence Acquisition domain guidebook contract.");
