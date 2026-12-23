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
const domain02ReaderRoute = readFileSync(resolve(appRoot, "src/app/guidebooks/domains/evidence-registry/page.tsx"), "utf8");
const domain03ReaderRoute = readFileSync(resolve(appRoot, "src/app/guidebooks/domains/claim-operations/page.tsx"), "utf8");
const domain04ReaderRoute = readFileSync(resolve(appRoot, "src/app/guidebooks/domains/market-environment/page.tsx"), "utf8");
const domain05ReaderRoute = readFileSync(resolve(appRoot, "src/app/guidebooks/domains/trust-intelligence/page.tsx"), "utf8");
const domain06ReaderRoute = readFileSync(resolve(appRoot, "src/app/guidebooks/domains/investigation-centre/page.tsx"), "utf8");
const domain07ReaderRoute = readFileSync(resolve(appRoot, "src/app/guidebooks/domains/public-trust-layer/page.tsx"), "utf8");
const domain08ReaderRoute = readFileSync(resolve(appRoot, "src/app/guidebooks/domains/administration/page.tsx"), "utf8");
const publicContent = readFileSync(resolve(appRoot, "public/guidebooks/domain-01-evidence-acquisition.md"), "utf8");
const sourceDocument = readFileSync(resolve(appRoot, "../docs/guidebooks/domain-01-evidence-acquisition.md"), "utf8");
const publicStartMarker = "<!-- CUSTOMER_GUIDEBOOK_START -->";
const publicEndMarker = "<!-- CUSTOMER_GUIDEBOOK_END -->";
const domain02PublicContent = readFileSync(resolve(appRoot, "public/guidebooks/domain-02-evidence-registry.md"), "utf8");
const domain03PublicContent = readFileSync(resolve(appRoot, "public/guidebooks/domain-03-claim-operations.md"), "utf8");
const domain04PublicContent = readFileSync(resolve(appRoot, "public/guidebooks/domain-04-market-environment.md"), "utf8");
const domain05PublicContent = readFileSync(resolve(appRoot, "public/guidebooks/domain-05-trust-intelligence.md"), "utf8");
const domain06PublicContent = readFileSync(resolve(appRoot, "public/guidebooks/domain-06-investigation-centre.md"), "utf8");
const domain07PublicContent = readFileSync(resolve(appRoot, "public/guidebooks/domain-07-public-trust-layer.md"), "utf8");
const domain08PublicContent = readFileSync(resolve(appRoot, "public/guidebooks/domain-08-administration.md"), "utf8");
const domain02SourceDocument = readFileSync(resolve(appRoot, "../docs/guidebooks/domain-02-evidence-registry.md"), "utf8");
const domain03SourceDocument = readFileSync(resolve(appRoot, "../docs/guidebooks/domain-03-claim-operations.md"), "utf8");
const domain04SourceDocument = readFileSync(resolve(appRoot, "../docs/guidebooks/domain-04-market-environment.md"), "utf8");
const domain05SourceDocument = readFileSync(resolve(appRoot, "../docs/guidebooks/domain-05-trust-intelligence.md"), "utf8");
const domain06SourceDocument = readFileSync(resolve(appRoot, "../docs/guidebooks/domain-06-investigation-centre.md"), "utf8");
const domain07SourceDocument = readFileSync(resolve(appRoot, "../docs/guidebooks/domain-07-public-trust-layer.md"), "utf8");
const domain08SourceDocument = readFileSync(resolve(appRoot, "../docs/guidebooks/domain-08-administration.md"), "utf8");
const domain08PublicStart = domain08SourceDocument.indexOf(publicStartMarker);
const domain08PublicEnd = domain08SourceDocument.indexOf(publicEndMarker, domain08PublicStart + publicStartMarker.length);
assert.ok(domain08PublicStart >= 0 && domain08PublicEnd > domain08PublicStart, "The Domain 08 master source must clearly mark its public guidebook content.");
const domain08CanonicalPublicSource = domain08SourceDocument
  .slice(domain08PublicStart + publicStartMarker.length, domain08PublicEnd)
  .trim();
const domain07PublicStart = domain07SourceDocument.indexOf(publicStartMarker);
const domain07PublicEnd = domain07SourceDocument.indexOf(publicEndMarker, domain07PublicStart + publicStartMarker.length);
assert.ok(domain07PublicStart >= 0 && domain07PublicEnd > domain07PublicStart, "The Domain 07 master source must clearly mark its public guidebook content.");
const domain07CanonicalPublicSource = domain07SourceDocument
  .slice(domain07PublicStart + publicStartMarker.length, domain07PublicEnd)
  .trim();
const domain06PublicStart = domain06SourceDocument.indexOf(publicStartMarker);
const domain06PublicEnd = domain06SourceDocument.indexOf(publicEndMarker, domain06PublicStart + publicStartMarker.length);
assert.ok(domain06PublicStart >= 0 && domain06PublicEnd > domain06PublicStart, "The Domain 06 master source must clearly mark its public guidebook content.");
const domain06CanonicalPublicSource = domain06SourceDocument
  .slice(domain06PublicStart + publicStartMarker.length, domain06PublicEnd)
  .trim();
const domain05PublicStart = domain05SourceDocument.indexOf(publicStartMarker);
const domain05PublicEnd = domain05SourceDocument.indexOf(publicEndMarker, domain05PublicStart + publicStartMarker.length);
assert.ok(domain05PublicStart >= 0 && domain05PublicEnd > domain05PublicStart, "The Domain 05 master source must clearly mark its public guidebook content.");
const domain05CanonicalPublicSource = domain05SourceDocument
  .slice(domain05PublicStart + publicStartMarker.length, domain05PublicEnd)
  .trim();
const domain04PublicStart = domain04SourceDocument.indexOf(publicStartMarker);
const domain04PublicEnd = domain04SourceDocument.indexOf(publicEndMarker, domain04PublicStart + publicStartMarker.length);
assert.ok(domain04PublicStart >= 0 && domain04PublicEnd > domain04PublicStart, "The Domain 04 master source must clearly mark its public guidebook content.");
const domain04CanonicalPublicSource = domain04SourceDocument
  .slice(domain04PublicStart + publicStartMarker.length, domain04PublicEnd)
  .trim();
const domain03PublicStart = domain03SourceDocument.indexOf(publicStartMarker);
const domain03PublicEnd = domain03SourceDocument.indexOf(publicEndMarker, domain03PublicStart + publicStartMarker.length);
assert.ok(domain03PublicStart >= 0 && domain03PublicEnd > domain03PublicStart, "The Domain 03 master source must clearly mark its public guidebook content.");
const domain03CanonicalPublicSource = domain03SourceDocument
  .slice(domain03PublicStart + publicStartMarker.length, domain03PublicEnd)
  .trim();
const domain02PublicStart = domain02SourceDocument.indexOf(publicStartMarker);
const domain02PublicEnd = domain02SourceDocument.indexOf(publicEndMarker, domain02PublicStart + publicStartMarker.length);
assert.ok(domain02PublicStart >= 0 && domain02PublicEnd > domain02PublicStart, "The Domain 02 master source must clearly mark its public guidebook content.");
const domain02CanonicalPublicSource = domain02SourceDocument
  .slice(domain02PublicStart + publicStartMarker.length, domain02PublicEnd)
  .trim();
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
assert.equal((domainBlock.match(/publicationState: "PUBLIC_PREVIEW"/g) ?? []).length, 8,
  "All eight domains must be marked as available public previews.");
assert.equal((domainBlock.match(/publicationState: "IN_PREPARATION"/g) ?? []).length, 0,
  "No domain may remain in preparation after Domain 08 is published.");
assert.equal((domainBlock.match(/auditState: "AWAITING_AUDIT"/g) ?? []).length, 8,
  "Internal audit state must remain separately recorded for every domain.");
assert.match(domainBlock, /number: "01"[\s\S]*?guidebookPath: "\/guidebooks\/domains\/evidence-acquisition"[\s\S]*?publicationState: "PUBLIC_PREVIEW"/,
  "Evidence Acquisition must remain the first public preview and have a dedicated reader route.");
assert.match(domainBlock, /number: "02"[\s\S]*?title: "Evidence Registry"[\s\S]*?guidebookPath: "\/guidebooks\/domains\/evidence-registry"[\s\S]*?publicationState: "PUBLIC_PREVIEW"/,
  "Evidence Registry must be the second public preview and have a dedicated reader route.");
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
  "The Domain 01 public asset must exactly match the marked customer section in its master source.");
assert.match(readerRoute, /alternates:[\s\S]*canonical:/,
  "The reader must declare its canonical URL for search indexing.");
assert.match(page, /TVS is a verification system within Claim Operations/,
  "The page must explain TVS ownership accurately.");
assert.doesNotMatch(page, /VOLUME I|VOLUME II|VOLUME III|VOLUME IV|Public guidebook volumes|Publications|Download PDF|Read online/,
  "The Guidebooks V2 page must not display legacy publication volumes or links.");


assert.match(domain02ReaderRoute, /Domain01GuidebookReader/,
  "The Domain 02 reader route must mount the shared guidebook reader.");
assert.match(domain02ReaderRoute, /readFile\(/,
  "The Domain 02 markdown must be loaded on the server for first-response rendering.");
assert.match(domain02ReaderRoute, /domain-02-evidence-registry\.md/);
assert.match(domain02ReaderRoute, /domainNumber="02"/);
assert.match(domain02ReaderRoute, /domainTitle="Evidence Registry"/);
assert.match(domain02ReaderRoute, /operationalPath="evidence-explorer"/);
assert.match(domain02ReaderRoute, /canonical:/);
assert.match(reader, /domainNumber\?: string/);
assert.match(reader, /domainTitle\?: string/);
assert.match(reader, /operationalPath\?: string/);
assert.match(reader, /publicReaderPath\?: string/);
assert.match(reader, /publicReaderPath = "\/guidebooks\/domains\/evidence-acquisition"/,
  "Domain 01 must retain its original public login redirect by default.");
assert.match(reader, /domainNumber = "01"/);
assert.match(reader, /domainTitle = "Evidence Acquisition"/);
assert.match(reader, /operationalPath = "evidence-acquisition"/);
assert.match(domain02PublicContent, /^# Domain 02 — Evidence Registry$/m,
  "The customer article must begin directly with the Domain 02 title.");
assert.equal((domain02PublicContent.match(/^## \d+\. /gm) ?? []).length, 9,
  "The Domain 02 public reader must contain exactly nine customer-facing sections.");
assert.equal(domain02PublicContent.trim(), domain02CanonicalPublicSource,
  "The Domain 02 public asset must exactly match the marked customer section in the master source.");
assert.doesNotMatch(domain02CanonicalPublicSource, /\bV2\b|_v2|\/v2\b/i,
  "The marked customer-facing Domain 02 content must remain version-neutral.");
assert.doesNotMatch(domain02PublicContent, /Source audit snapshot|Post-snapshot comparison|Internal reviewer appendix|Audit qualification|commit [0-9a-f]{7,}/i,
  "Internal audit and source-control details must not appear in the public Domain 02 article.");
assert.doesNotMatch(domain02PublicContent, /\b(?:PostgreSQL|SQLAlchemy|JWT|RLS|UEA|PSC|IEC|B4\.2)\b|workspace_id|canonical_payload|provenance_payload|payload_hash|registry persistence|API route|entitlement key/i,
  "Internal implementation and access-control terminology must not appear in the public Domain 02 article.");
assert.doesNotMatch(domain02PublicContent, /Digital Signatures|signature registry|document vault/i,
  "The public article must not imply that placeholder or unavailable Registry functions are available.");
assert.match(domain02PublicContent, /category overview/);
assert.match(domain02PublicContent, /not a downloadable evidence bundle/);
assert.match(domain02PublicContent, /does not, by itself, mean that a claim has been verified/);
assert.match(domain02PublicContent, /person who opened a case cannot act as its independent reviewer/);
assert.match(domain02PublicContent, /ordinary browsing pages do not change the original source record/);


assert.match(domainBlock, /number: "03"[\s\S]*?title: "Claim Operations"[\s\S]*?guidebookPath: "\/guidebooks\/domains\/claim-operations"[\s\S]*?publicationState: "PUBLIC_PREVIEW"/,
  "Claim Operations must be the third public preview and have a dedicated reader route.");
assert.match(domainBlock, /number: "04"[\s\S]*?title: "Market Environment"[\s\S]*?guidebookPath: "\/guidebooks\/domains\/market-environment"[\s\S]*?publicationState: "PUBLIC_PREVIEW"/,
  "Market Environment must be the fourth public preview and have a dedicated reader route.");
assert.match(domainBlock, /number: "05"[\s\S]*?title: "Trust Intelligence"[\s\S]*?guidebookPath: "\/guidebooks\/domains\/trust-intelligence"[\s\S]*?publicationState: "PUBLIC_PREVIEW"/,
  "Trust Intelligence must be the fifth public preview and have a dedicated reader route.");
assert.match(domainBlock, /number: "06"[\s\S]*?title: "Investigation Centre"[\s\S]*?guidebookPath: "\/guidebooks\/domains\/investigation-centre"[\s\S]*?publicationState: "PUBLIC_PREVIEW"/,
  "Investigation Centre must be the sixth public preview and have a dedicated reader route.");
assert.match(domainBlock, /number: "07"[\s\S]*?title: "Public Trust Layer"[\s\S]*?guidebookPath: "\/guidebooks\/domains\/public-trust-layer"[\s\S]*?publicationState: "PUBLIC_PREVIEW"/,
  "Public Trust Layer must be the seventh public preview and have a dedicated reader route.");
assert.match(domainBlock, /number: "08"[\s\S]*?title: "Administration"[\s\S]*?guidebookPath: "\/guidebooks\/domains\/administration"[\s\S]*?publicationState: "PUBLIC_PREVIEW"/,
  "Administration must be the eighth and final public preview and have a dedicated reader route.");
assert.match(domain03ReaderRoute, /Domain01GuidebookReader/);
assert.match(domain03ReaderRoute, /readFile\(/);
assert.match(domain03ReaderRoute, /domain-03-claim-operations\.md/);
assert.match(domain03ReaderRoute, /domainNumber="03"/);
assert.match(domain03ReaderRoute, /domainTitle="Claim Operations"/);
assert.match(domain03ReaderRoute, /operationalPath="claim-operations"/);
assert.match(domain03ReaderRoute, /canonical:/);
assert.match(domain03PublicContent, /^# Domain 03 — Claim Operations$/m,
  "The customer article must begin directly with the Domain 03 title.");
assert.equal((domain03PublicContent.match(/^## \d+\. /gm) ?? []).length, 10,
  "The Domain 03 public reader must contain exactly ten customer-facing sections.");
assert.equal(domain03PublicContent.trim(), domain03CanonicalPublicSource,
  "The Domain 03 public asset must exactly match the marked customer section in the master source.");
assert.doesNotMatch(domain03CanonicalPublicSource, /\bV2\b|_v2|\/v2\b/i,
  "The marked customer-facing Domain 03 content must remain version-neutral.");
assert.doesNotMatch(domain03PublicContent, /Source audit snapshot|Internal reviewer appendix|Audit qualification|commit [0-9a-f]{7,}/i,
  "Internal audit and source-control details must not appear in the public Domain 03 article.");
assert.doesNotMatch(domain03PublicContent, /\b(?:PostgreSQL|SQLAlchemy|JWT|RLS|UCSClaim|ClaimLifecycleGate|workspace_id|Idempotency-Key|ThreadPoolExecutor)\b|API route|entitlement key/i,
  "Internal implementation and authorization terminology must not appear in the public Domain 03 article.");
assert.match(domain03PublicContent, /DRAFT/);
assert.match(domain03PublicContent, /VERIFIED/);
assert.match(domain03PublicContent, /PUBLISHED/);
assert.match(domain03PublicContent, /LOCKED/);
assert.match(domain03PublicContent, /twelve claim types/);
assert.match(domain03PublicContent, /The canonical claim is organized into twelve chapters/);
assert.match(domain03PublicContent, /authority, coverage, independence, reconciliation, freshness and integrity/);
assert.match(domain03PublicContent, /Claim-specific question/i);
assert.match(domain03PublicContent, /locked claim/);
assert.match(domain03PublicContent, /Plane A/);
assert.match(domain03PublicContent, /Plane B/);
assert.match(domain03PublicContent, /Claim Governance/);
assert.match(domain03PublicContent, /eligible institutional parent connections/);
assert.match(domain03PublicContent, /select a defined subset/);
for (const chapter of ["Claim Identity", "Institutional Purpose", "Evidence Provenance", "Evidence Scope", "Verification", "Claim Findings", "Trust Intelligence", "Analytics", "Governance", "Relationships", "Public Trust", "Governance History"]) {
  assert.ok(domain03PublicContent.includes(chapter), `Domain 03 must document the canonical claim chapter: ${chapter}.`);
}


assert.match(domain04ReaderRoute, /Domain01GuidebookReader/);
assert.match(domain04ReaderRoute, /readFile\(/);
assert.match(domain04ReaderRoute, /domain-04-market-environment\.md/);
assert.match(domain04ReaderRoute, /domainNumber="04"/);
assert.match(domain04ReaderRoute, /domainTitle="Market Environment"/);
assert.match(domain04ReaderRoute, /operationalPath="market-environment"/);
assert.match(domain04ReaderRoute, /canonical:/);
assert.match(domain04PublicContent, /^# Domain 04 — Market Environment$/m,
  "The customer article must begin directly with the Domain 04 title.");
assert.equal((domain04PublicContent.match(/^## \d+\. /gm) ?? []).length, 10,
  "The Domain 04 public reader must contain exactly ten customer-facing sections.");
assert.equal(domain04PublicContent.trim(), domain04CanonicalPublicSource,
  "The Domain 04 public asset must exactly match the marked customer section in the master source.");
assert.doesNotMatch(domain04CanonicalPublicSource, /\bV2\b|_v2|\/v2\b/i,
  "The marked customer-facing Domain 04 content must remain version-neutral.");
assert.doesNotMatch(domain04PublicContent, /Source audit snapshot|Internal reviewer appendix|Audit qualification|commit [0-9a-f]{7,}/i,
  "Internal audit and source-control details must not appear in the public Domain 04 article.");
assert.doesNotMatch(domain04PublicContent, /\b(?:PostgreSQL|SQLAlchemy|JWT|RLS|workspace_id|Idempotency-Key|ThreadPoolExecutor|CBOE_LICENSE_ENV|market_environment_dimensions)\b|API route|entitlement key|environment variable name/i,
  "Internal implementation, credential and authorization details must not appear in the public Domain 04 article.");
assert.match(domain04PublicContent, /Observation period/);
assert.match(domain04PublicContent, /TTL ingestion time/);
assert.match(domain04PublicContent, /FRED/);
assert.match(domain04PublicContent, /U\.S\. Treasury/);
assert.match(domain04PublicContent, /Bureau of Labor Statistics/);
assert.match(domain04PublicContent, /Bureau of Economic Analysis/);
assert.match(domain04PublicContent, /European Central Bank/);
assert.match(domain04PublicContent, /Bank for International Settlements/);
for (const method of ["Observed level", "Absolute change", "Percentage change", "Year-over-year change"]) {
  assert.ok(domain04PublicContent.includes(method), "Domain 04 must document registered deterministic method: " + method + ".");
}
for (const dimension of ["Monetary policy", "Sovereign rates", "Real rates and inflation expectations", "Inflation and price pressure", "Growth and activity", "Labor market", "Credit and financial conditions", "Funding-market liquidity", "Volatility and risk appetite", "FX conditions", "Commodities and supply", "Systemic cross-market stress"]) {
  assert.ok(domain04PublicContent.includes(dimension), "Domain 04 must document the market-context dimension: " + dimension + ".");
}
assert.match(domain04PublicContent, /does not produce a universal market score/i);
assert.match(domain04PublicContent, /not a directional judgement/i);
assert.match(domain04PublicContent, /explicit, reviewed market-scope applicability mapping/i);
assert.match(domain04PublicContent, /Claim Operations/);
assert.match(domain04PublicContent, /source publication time/);
assert.match(domain04PublicContent, /dedicated worker/);
assert.match(domain04PublicContent, /provider-readiness and current-observation summaries are platform-wide/);
assert.match(domain04PublicContent, /acquisition-run history is limited to the selected workspace/);
assert.match(domain04PublicContent, /no separate canonical sample catalogue/i);
assert.match(domain04PublicContent, /blocks access to the shared live observation catalogue/i);
assert.match(domain04PublicContent, /does not produce a universal market score/i);

assert.match(domain05ReaderRoute, /Domain01GuidebookReader/);
assert.match(domain05ReaderRoute, /readFile\(/);
assert.match(domain05ReaderRoute, /domain-05-trust-intelligence\.md/);
assert.match(domain05ReaderRoute, /domainNumber="05"/);
assert.match(domain05ReaderRoute, /domainTitle="Trust Intelligence"/);
assert.match(domain05ReaderRoute, /operationalPath="trust-intelligence"/);
assert.match(domain05ReaderRoute, /canonical:/);
assert.match(domain05PublicContent, /^# Domain 05 — Trust Intelligence$/m,
  "The customer article must begin directly with the Domain 05 title.");
assert.equal((domain05PublicContent.match(/^## \d+\. /gm) ?? []).length, 11,
  "The Domain 05 public reader must contain exactly eleven customer-facing sections.");
assert.equal(domain05PublicContent.trim(), domain05CanonicalPublicSource,
  "The Domain 05 public asset must exactly match the marked customer section in the master source.");
assert.doesNotMatch(domain05CanonicalPublicSource, /\bV2\b|_v2|\/v2\b/i,
  "The marked customer-facing Domain 05 content must remain version-neutral.");
assert.doesNotMatch(domain05PublicContent, /Source audit snapshot|Internal reviewer appendix|Audit qualification|commit [0-9a-f]{7,}|backend\/app\//i,
  "Internal audit, source-control and source-path details must not appear in the public Domain 05 article.");
assert.match(domain05PublicContent, /eleven lower trust pillars/i);
for (const pillar of ["Identity", "Infrastructure", "Financial", "Trading", "Risk", "Governance", "Due Diligence", "Transparency", "Integrity", "Compliance", "Reputation"]) {
  assert.ok(domain05PublicContent.includes(pillar), "Domain 05 must document lower trust pillar: " + pillar + ".");
}
for (const page of ["Cross-Pillar State", "Institutional Trust State", "Composition & Drivers", "Coverage, Confidence & Readiness", "Stability & Trend", "Material Change & Trust Events", "Revalidation", "Decision Context"]) {
  assert.ok(domain05PublicContent.includes(page), "Domain 05 must document its specialist page: " + page + ".");
}
assert.match(domain05PublicContent, /Temporal Trust/i);
assert.match(domain05PublicContent, /five dimensions/i);
assert.match(domain05PublicContent, /does not produce a universal numeric trust score/i);
assert.match(domain05PublicContent, /does not issue an investment recommendation/i);
assert.match(domain05PublicContent, /not established.*not be read as/i);
assert.match(domain05PublicContent, /does not assess event materiality.*or create a Temporal Trust revalidation request/i);

assert.match(domain06ReaderRoute, /Domain01GuidebookReader/);
assert.match(domain06ReaderRoute, /readFile\(/);
assert.match(domain06ReaderRoute, /domain-06-investigation-centre\.md/);
assert.match(domain06ReaderRoute, /domainNumber="06"/);
assert.match(domain06ReaderRoute, /domainTitle="Investigation Centre"/);
assert.match(domain06ReaderRoute, /operationalPath="institutional-investigation-v2"/);
assert.match(domain06ReaderRoute, /canonical:/);
assert.match(domain06PublicContent, /^# Domain 06 — Investigation Centre$/m,
  "The customer article must begin directly with the Domain 06 title.");
assert.equal((domain06PublicContent.match(/^## \d+\. /gm) ?? []).length, 12,
  "The Domain 06 public reader must contain exactly twelve customer-facing sections.");
assert.equal(domain06PublicContent.trim(), domain06CanonicalPublicSource,
  "The Domain 06 public asset must exactly match the marked customer section in the master source.");
assert.doesNotMatch(domain06CanonicalPublicSource, /\bV2\b|_v2|\/v2\b/i,
  "The marked customer-facing Domain 06 content must remain version-neutral.");
assert.doesNotMatch(domain06PublicContent, /Source audit snapshot|Internal reviewer appendix|Audit qualification|commit [0-9a-f]{7,}|backend\/app\//i,
  "Internal audit, source-control and source-path details must not appear in the public Domain 06 article.");
assert.doesNotMatch(domain06PublicContent, /\b(?:PostgreSQL|SQLAlchemy|JWT|RLS|API route|entitlement key|SQL migration|workspace_id)\b/i,
  "Internal implementation and access-control terminology must not appear in the public Domain 06 article.");

for (const module of [
  "Intake & Triage",
  "Authority, Scope & Planning",
  "Case Governance & Access",
  "Evidence Coordination & Preservation",
  "Temporal Reconstruction",
  "Investigative Analysis",
  "Findings, Conclusions & Actions",
  "Reporting, Disclosure & Closure",
]) {
  assert.ok(domain06PublicContent.includes(module), "Domain 06 must document IIS module: " + module + ".");
}
assert.match(domain06PublicContent, /Intake registration alone does not create an investigation case/i);
assert.match(domain06PublicContent, /Registration records the matter; it does not authorize investigative activity/i);
assert.match(domain06PublicContent, /Workspace membership alone does not grant access to every investigation/i);
assert.match(domain06PublicContent, /currently approved investigation scope/i);
assert.match(domain06PublicContent, /exact registered records/i);
assert.match(domain06PublicContent, /Chronological association does not establish causation/i);
assert.match(domain06PublicContent, /current approved workplan/i);
assert.match(domain06PublicContent, /not Claim Operations lifecycle states and are not TVS verification verdicts/i);
assert.match(domain06PublicContent, /designated internal action owner/i);
assert.match(domain06PublicContent, /eligible independent validator/i);
assert.match(domain06PublicContent, /integrity verification is not distribution approval|verification.*does not grant permission to distribute/i);
assert.match(domain06PublicContent, /PTL.*independent review/i);
assert.match(domain06PublicContent, /requester cannot approve their own closure/i);
assert.match(domain06PublicContent, /reopened.*governed trigger/i);

assert.match(domain07ReaderRoute, /Domain01GuidebookReader/);
assert.match(domain07ReaderRoute, /readFile\(/);
assert.match(domain07ReaderRoute, /domain-07-public-trust-layer\.md/);
assert.match(domain07ReaderRoute, /domainNumber="07"/);
assert.match(domain07ReaderRoute, /domainTitle="Public Trust Layer"/);
assert.match(domain07ReaderRoute, /operationalPath="public-trust-layer"/);
assert.match(domain07ReaderRoute, /canonical:/);
assert.match(domain07PublicContent, /^# Domain 07 — Public Trust Layer$/m,
  "The customer article must begin directly with the Domain 07 title.");
assert.equal((domain07PublicContent.match(/^## \d+\. /gm) ?? []).length, 12,
  "The Domain 07 public reader must contain exactly twelve customer-facing sections.");
assert.equal(domain07PublicContent.trim(), domain07CanonicalPublicSource,
  "The Domain 07 public asset must exactly match the marked customer section in the master source.");
assert.doesNotMatch(domain07CanonicalPublicSource, /\bV2\b|_v2|\/v2\b/i,
  "The marked customer-facing Domain 07 content must remain version-neutral.");
assert.doesNotMatch(domain07PublicContent, /Source audit snapshot|Internal reviewer appendix|Audit qualification|commit [0-9a-f]{7,}|backend\/app\//i,
  "Internal audit, source-control and source-path details must not appear in the public Domain 07 article.");
assert.doesNotMatch(domain07PublicContent, /\b(?:PostgreSQL|SQLAlchemy|JWT|RLS|API route|entitlement key|SQL migration|workspace_id|certificate_id)\b/i,
  "Internal implementation and identifier details must not appear in the public Domain 07 article.");
for (const area of [
  "Fund / Institution & Strategy Profile",
  "Public Claims & Verification Records",
  "Evidence Transparency & Provenance",
  "Trust Intelligence Disclosure",
  "Historical Profile Intelligence",
  "Investigation Disclosure Handoffs",
  "Institutional Reports, Certificates & Evidence Packages",
  "Publication, Sharing & Disclosure Governance",
]) {
  assert.ok(domain07PublicContent.includes(area), "Domain 07 must document PTL workspace area: " + area + ".");
}
assert.match(domain07PublicContent, /LOCKED and whose visibility is PUBLIC/i);
assert.match(domain07PublicContent, /canonical public-verification service/i);
assert.match(domain07PublicContent, /QR code is a locator/i);
assert.match(domain07PublicContent, /does not establish issuer authenticity.*factual truth/i);
assert.match(domain07PublicContent, /internal preview/i);
assert.match(domain07PublicContent, /does not invoke Trust Intelligence synthesis/i);
assert.match(domain07PublicContent, /IIS does not publish the report/i);
assert.match(domain07PublicContent, /current profile-disclosure contract is deliberately narrow/i);
assert.match(domain07PublicContent, /Account-profile external disclosure is not supported/i);
assert.match(domain07PublicContent, /generic PUBLIC or unrestricted external recipient class/i);
assert.match(domain07PublicContent, /one person cannot satisfy both independent approval stages/i);
assert.match(domain07PublicContent, /new workspace association begins in PENDING VERIFICATION/i);
assert.match(domain07PublicContent, /time-bounded/i);
assert.match(domain07PublicContent, /does not provide a publish action, public share link, recipient grant or external delivery action/i);

assert.match(domain08ReaderRoute, /Domain01GuidebookReader/);
assert.match(domain08ReaderRoute, /readFile\(/);
assert.match(domain08ReaderRoute, /domain-08-administration\.md/);
assert.match(domain08ReaderRoute, /domainNumber="08"/);
assert.match(domain08ReaderRoute, /domainTitle="Administration"/);
assert.match(domain08ReaderRoute, /operationalPath="administration"/);
assert.match(domain08ReaderRoute, /canonical:/);
assert.match(domain08PublicContent, /^# Domain 08 — Administration$/m,
  "The customer article must begin directly with the Domain 08 title.");
assert.equal((domain08PublicContent.match(/^## \d+\. /gm) ?? []).length, 13,
  "The Domain 08 public reader must contain exactly thirteen customer-facing sections.");
assert.equal(domain08PublicContent.trim(), domain08CanonicalPublicSource,
  "The Domain 08 public asset must exactly match the marked customer section in the master source.");
assert.doesNotMatch(domain08CanonicalPublicSource, /\bV2\b|_v2|\/v2\b/i,
  "The marked customer-facing Domain 08 content must remain version-neutral.");
assert.doesNotMatch(domain08PublicContent, /Source audit snapshot|Internal reviewer appendix|Audit qualification|commit [0-9a-f]{7,}|backend\/app\//i,
  "Internal audit, source-control and source-path details must not appear in the public Domain 08 article.");
assert.doesNotMatch(domain08PublicContent, /\b(?:PostgreSQL|SQLAlchemy|JWT|RLS|API route|entitlement key|SQL migration|workspace_id|certificate_id|SECURITY DEFINER)\b/i,
  "Internal implementation and identifier details must not appear in the public Domain 08 article.");
for (const domain of [
  "Dashboard",
  "Evidence Acquisition",
  "Evidence Registry",
  "Claim Operations",
  "Market Environment",
  "Trust Intelligence",
  "Institutional Investigation Centre",
  "Public Trust Layer",
  "Administration",
]) {
  assert.ok(domain08PublicContent.includes(domain), "Domain 08 must document access catalogue domain: " + domain + ".");
}
for (const level of ["No Access", "Read-only", "Operating"]) {
  assert.ok(domain08PublicContent.includes(level), "Domain 08 must explain base access level: " + level + ".");
}
for (const profile of [
  "Workspace Owner",
  "Workspace Administrator",
  "Domain Operator",
  "Reviewer / Approver",
  "Auditor",
  "Billing Administrator",
  "Read-only Viewer",
]) {
  assert.ok(domain08PublicContent.includes(profile), "Domain 08 must document system access profile: " + profile + ".");
}
for (const action of ["Approve", "Publish", "Lock", "Export", "Administer"]) {
  assert.ok(domain08PublicContent.includes(action), "Domain 08 must document elevated action: " + action + ".");
}
assert.match(domain08PublicContent, /all nine domains/);
assert.match(domain08PublicContent, /No Access across the TTL domains/i);
assert.match(domain08PublicContent, /Operating access does not silently grant Approve, Publish, Lock, Export or Administer/i);
assert.match(domain08PublicContent, /workspace, institution, fund, strategy, account, claim, investigation and record/i);
assert.match(domain08PublicContent, /published version is the version eligible for assignment/i);
assert.match(domain08PublicContent, /cannot approve or reject their own elevated-permission request/i);
assert.match(domain08PublicContent, /cannot be edited or removed through the ordinary member-access replacement route/i);
assert.match(domain08PublicContent, /founder-authority bootstrap/);
assert.match(domain08PublicContent, /data governance as partially implemented/i);
assert.match(domain08PublicContent, /public-trust preferences as planned/i);
assert.match(domain08PublicContent, /record-level expiry evaluation, preservation-hold integration, archival execution and disposition are not enabled/i);
assert.match(domain08PublicContent, /does not hard-delete the workspace or cascade-delete/i);
assert.ok(domain08PublicContent.includes("reserved/future implementation route"));
assert.match(domain08PublicContent, /no dedicated digital-signature registry is exposed/i);
assert.match(domain08PublicContent, /Administration owns the external participant, request, invitation and scoped-participation records/i);
assert.match(domain08PublicContent, /does not itself create canonical evidence registration/i);
assert.match(domain08PublicContent, /Billing, subscriptions, plan changes, invoices and commercial entitlement definitions remain owned by the Billing and Entitlements domains/i);
assert.match(domain08PublicContent, /TVS approval/i);


const WORKFLOW_GUIDES = [
  {
    number: "01",
    title: "Evidence-to-Claim Governance",
    slug: "evidence-to-claim-governance",
    sectionCount: 12,
    asset: "workflow-01-evidence-to-claim-governance.md",
    master: "workflow-01-evidence-to-claim-governance.md",
    route: "evidence-to-claim-governance",
    required: [
      "Claim-first start.",
      "Evidence-first start.",
      "Evidence Registry owns canonical evidence records.",
      "TVS owns claim verification.",
      "DRAFT", "VERIFIED", "PUBLISHED", "LOCKED",
      "does not itself create canonical evidence registration",
    ],
  },
  {
    number: "02",
    title: "Institutional Assessment and Monitoring",
    slug: "institutional-assessment-and-monitoring",
    sectionCount: 12,
    asset: "workflow-02-institutional-assessment-and-monitoring.md",
    master: "workflow-02-institutional-assessment-and-monitoring.md",
    route: "institutional-assessment-and-monitoring",
    required: [
      "Coverage", "Confidence", "Readiness",
      "Temporal Trust owns formal temporal events",
      "not established",
      "does not promise continuous detection",
      "investment recommendation",
    ],
  },
  {
    number: "03",
    title: "Investigation and Resolution",
    slug: "investigation-and-resolution",
    sectionCount: 13,
    asset: "workflow-03-investigation-and-resolution.md",
    master: "workflow-03-investigation-and-resolution.md",
    route: "investigation-and-resolution",
    required: [
      "IIS-01 — Intake and triage",
      "IIS-02 — Authority, scope and planning",
      "IIS-03 — Case governance and access",
      "IIS-04 — Evidence coordination and preservation",
      "IIS-05 — Temporal reconstruction",
      "IIS-06 — Investigative analysis",
      "IIS-07 — Findings, conclusions and independent review",
      "IIS-08 — Reporting and disclosure",
      "completion, validation and issue resolution remain separate states",
    ],
  },
  {
    number: "04",
    title: "External Verification and Disclosure",
    slug: "external-verification-and-disclosure",
    sectionCount: 12,
    asset: "workflow-04-external-verification-and-disclosure.md",
    master: "workflow-04-external-verification-and-disclosure.md",
    route: "external-verification-and-disclosure",
    required: [
      "LOCKED", "visibility is PUBLIC", "identity-only",
      "one person cannot satisfy both independent approval stages",
      "PENDING VERIFICATION", "time-bounded",
      "IEAN is an inbound participation workflow",
      "IIS does not publish the report",
    ],
  },
] as const;

for (const workflow of WORKFLOW_GUIDES) {
  const routePath = resolve(appRoot, "src/app/guidebooks/workflows", workflow.route, "page.tsx");
  const workflowRoute = readFileSync(routePath, "utf8");
  const workflowAsset = readFileSync(resolve(appRoot, "public/guidebooks", workflow.asset), "utf8");
  const workflowMaster = readFileSync(resolve(appRoot, "../docs/guidebooks", workflow.master), "utf8");
  const workflowStart = workflowMaster.indexOf(publicStartMarker);
  const workflowEnd = workflowMaster.indexOf(publicEndMarker, workflowStart + publicStartMarker.length);
  assert.ok(workflowStart >= 0 && workflowEnd > workflowStart,
    "Workflow " + workflow.number + " master source must mark the public article.");
  const canonicalWorkflowArticle = workflowMaster
    .slice(workflowStart + publicStartMarker.length, workflowEnd)
    .trim();

  assert.match(workflowRoute, /Domain01GuidebookReader/,
    "Workflow " + workflow.number + " must use the shared server-rendered reader.");
  assert.match(workflowRoute, /readFile\(/,
    "Workflow " + workflow.number + " must load its Markdown on the server.");
  assert.ok(workflowRoute.includes(workflow.asset),
    "Workflow " + workflow.number + " route must load its own public asset.");
  assert.ok(workflowRoute.includes('contentLabel="Workflow"'),
    "Workflow " + workflow.number + " must identify itself as a workflow.");
  assert.ok(workflowRoute.includes("showOperationalLink={false}"),
    "Workflow " + workflow.number + " must not expose a false single-domain operational shortcut.");
  assert.ok(workflowRoute.includes('/guidebooks/workflows/' + workflow.route),
    "Workflow " + workflow.number + " route must declare its canonical reader path.");

  assert.ok(workflowAsset.startsWith("# Workflow " + workflow.number + " — " + workflow.title + "\n"),
    "Workflow " + workflow.number + " public article must begin with its canonical title.");
  assert.equal((workflowAsset.match(/^## \d+\. /gm) ?? []).length, workflow.sectionCount,
    "Workflow " + workflow.number + " must contain the expected customer-facing section count.");
  assert.equal(workflowAsset.trim(), canonicalWorkflowArticle,
    "Workflow " + workflow.number + " public asset must exactly match its marked master article.");
  assert.doesNotMatch(canonicalWorkflowArticle, /\bV2\b|_v2|\/v2\b/i,
    "Workflow " + workflow.number + " customer article must remain version-neutral.");
  assert.doesNotMatch(workflowAsset, /Source audit snapshot|Internal reviewer appendix|Audit qualification|backend\/app\/|commit [0-9a-f]{7,}/i,
    "Workflow " + workflow.number + " public article must exclude internal audit and source-control material.");
  for (const phrase of workflow.required) {
    assert.ok(workflowAsset.toLowerCase().includes(phrase.toLowerCase()),
      "Workflow " + workflow.number + " must preserve source-mapped control: " + phrase + ".");
  }
}

assert.match(page, /const WORKFLOW_GROUPS = \[/,
  "The Guidebook Centre must retain the institutional workflow library.");
assert.equal((page.match(/guidebookPath: "\/guidebooks\/workflows\//g) ?? []).length, 4,
  "All four workflow cards must link to a dedicated public reader.");
assert.match(page, /Public preview/,
  "Mapped workflow guidebooks must be identified as public previews.");
assert.doesNotMatch(page, /Mapping pending/,
  "The workflow cards must not remain in mapping-pending state.");
assert.match(page, /Read workflow guidebook/,
  "Each mapped workflow card must expose its reader action.");
assert.match(reader, /contentLabel === "Workflow"/,
  "The shared reader must distinguish workflow previews from domain previews.");

console.log("PASS: Guidebook Centre, eight domains, Domain 01–08, four source-mapped workflow articles, public/master parity and workflow reader controls.");

