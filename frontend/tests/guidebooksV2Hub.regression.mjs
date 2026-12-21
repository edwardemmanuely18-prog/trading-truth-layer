import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const appRoot = resolve(here, "..");
const registry = readFileSync(resolve(appRoot, "src/lib/guidebooks.ts"), "utf8");
const page = readFileSync(resolve(appRoot, "src/app/guidebooks/page.tsx"), "utf8");
const reader = readFileSync(resolve(appRoot, "src/components/guidebooks/Domain01GuidebookReader.tsx"), "utf8");
const readerRoute = readFileSync(resolve(appRoot, "src/app/guidebooks/domains/evidence-acquisition/page.tsx"), "utf8");
const publicContent = readFileSync(resolve(appRoot, "public/guidebooks/domain-01-evidence-acquisition.md"), "utf8");
const sourceDocument = readFileSync(resolve(appRoot, "../docs/guidebooks/domain-01-evidence-acquisition.md"), "utf8");
const publicStartMarker = "<!-- CUSTOMER_GUIDEBOOK_START -->";
const publicEndMarker = "<!-- CUSTOMER_GUIDEBOOK_END -->";
const publicStart = sourceDocument.indexOf(publicStartMarker);
const publicEnd = sourceDocument.indexOf(publicEndMarker, publicStart + publicStartMarker.length);
assert.ok(publicStart >= 0 && publicEnd > publicStart, "The master source must clearly mark the public guidebook content.");
const canonicalPublicSource = sourceDocument
  .slice(publicStart + publicStartMarker.length, publicEnd)
  .trim();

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
assert.match(domainBlock, /number: "01"[\s\S]*?guidebookPath: "\/guidebooks\/domains\/evidence-acquisition"[\s\S]*?publicationState: "PUBLIC_PREVIEW"/,
  "Evidence Acquisition must be the first public preview and have a dedicated reader route.");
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
assert.match(page, /Open operational domain/,
  "Authenticated users must have a clearly labelled route into the workspace's operational domain.");
assert.doesNotMatch(page, /Sign in to inspect|Sign in to select a workspace/,
  "Public guidebook previews must not present sign-in as a prerequisite to reading.");
assert.match(page, /Read guidebook/,
  "The public guidebook reader must be directly accessible without workspace sign-in.");
assert.match(page, /domain\.publicationState/,
  "Publication badges must be driven by the canonical registry state.");
assert.match(page, /domain\.guidebookPath/,
  "Published domain readers must be linked from the canonical domain registry.");
assert.match(page, /Read guidebook/,
  "The domain card must expose a dedicated guidebook reader link.");
assert.match(page, /Open operational domain/,
  "The workspace product surface must remain a separate destination.");
assert.match(readerRoute, /Domain01GuidebookReader/,
  "The Domain 01 guidebook route must mount its reader component.");
assert.match(readerRoute, /readFile\(/,
  "The guidebook markdown must be loaded on the server for first-response rendering.");
assert.match(readerRoute, /domain-01-evidence-acquisition\.md/,
  "The server route must load the version-neutral publication asset.");
assert.match(readerRoute, /"public",\s*"guidebooks"/,
  "The server route must resolve the article from the deployed public guidebook directory.");
assert.match(reader, /<Navbar workspaceId=\{workspaceId\} \/>/,
  "The reader must use the native TTL navigation shell.");
assert.doesNotMatch(reader, /useEffect|Loading Domain 01 guidebook/,
  "The reader must not wait for a client-side content fetch before showing the article.");
assert.match(readerRoute, /domain-01-evidence-acquisition\.md/,
  "The server route must load the version-neutral public Domain 01 content asset.");
assert.doesNotMatch(reader, /Guidebooks V2|\/guidebooks\/v2\//,
  "The public reader must not expose release-version branding or versioned asset URLs.");
assert.doesNotMatch(readerRoute, /V2/i,
  "The reader metadata must not expose release-version branding.");
assert.doesNotMatch(page, /V2 documentation programme/,
  "The Guidebook Centre must not expose internal programme versioning.");
assert.doesNotMatch(sourceDocument, /\bV2\b/i,
  "The complete guidebook master document must not contain version labels.");
assert.match(reader, /aria-label="Guidebook contents"/,
  "The reader must expose section-based table-of-contents navigation.");
assert.match(reader, /parseMarkdown/,
  "The reader must format Markdown content as semantic page elements.");
assert.match(publicContent, /^# Domain 01 — Evidence Acquisition$/m,
  "The customer article must start directly with its title, without internal audit metadata.");
assert.doesNotMatch(publicContent, /Source audit snapshot|Post-audit source review|Audit qualification|product-owner review|commit [0-9a-f]{7,}/i,
  "Internal audit history and source-control details must not appear in the public article.");
assert.doesNotMatch(publicContent, /Adapter Registry|Diagnostics|Domain II|Volume III|Volume IV|retired documentation|legacy guidebook/i,
  "Retired pages and earlier guidebook history must not appear in the customer article.");
assert.doesNotMatch(publicContent, /\b(?:UEA|PSC|IEC|JWT|DPAPI|RawEvidence)\b|process-local|binding_status|provider_verification_status|canonicalization|source topology/i,
  "Internal implementation terminology must not appear in the customer article.");
assert.match(publicContent, /test does not collect records|test.*does not collect/i,
  "The article must distinguish connection testing from evidence collection.");
assert.match(publicContent, /does not mean a collection has completed/i,
  "The article must distinguish connection verification from evidence collection.");
assert.match(publicContent, /Evidence Registry/,
  "The article must explain where collected records are recorded.");
assert.match(reader, /Guidebook preview/);
assert.doesNotMatch(reader, /Public review preview · Draft|product-owner review|Internal audit findings and reviewer appendices/);

assert.match(publicContent, /^# Domain 01 — Evidence Acquisition$/m,
  "The public asset must use the customer-facing Domain 01 heading.");
assert.doesNotMatch(publicContent, /\bV2\b|_v2|\/v2\b/i,
  "The public guidebook must not contain version labels or versioned asset references.");
assert.equal((publicContent.match(/^## \d+\. /gm) ?? []).length, 8,
  "The public reader must include exactly the eight customer-facing sections.");
assert.doesNotMatch(publicContent, /^## 10\.|^## 11\.|^## 12\.|EA-0[1-7]|Internal reviewer appendix/m,
  "Internal audit findings, acceptance checklist and source register must not be in the public asset.");
assert.equal(publicContent.trim(), canonicalPublicSource,
  "The public asset must exactly match Sections 1–9 of the master guidebook.");
assert.match(readerRoute, /alternates:[\s\S]*canonical:/,
  "The reader must declare its canonical URL for search indexing.");
assert.match(page, /TVS is a verification system within Claim Operations/,
  "The page must explain TVS ownership accurately.");
assert.doesNotMatch(page, /VOLUME I|VOLUME II|VOLUME III|VOLUME IV|Public guidebook volumes|Publications|Download PDF|Read online/,
  "The Guidebooks V2 page must not display legacy publication volumes or links.");

console.log("PASS: Guidebook Centre, eight-domain taxonomy, three families, workspace routing and version-neutral publication.");
