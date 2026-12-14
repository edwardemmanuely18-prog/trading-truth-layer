import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const root = new URL("../", import.meta.url);
const read = (path) => readFileSync(new URL(path, root), "utf8");

const page = read("src/app/workspace/[workspaceId]/public-trust-layer/public-claims-verification-records/page.tsx");
const workspace = read("src/components/public-trust-layer/PublicClaimsVerificationWorkspace.tsx");
const api = read("src/lib/public-trust-layer-api.ts");
const navbar = read("src/components/Navbar.tsx");

// The existing route shell and global navigation remain the page owner.
assert.match(page, /import Navbar from "@\/components\/Navbar"/);
assert.match(page, /<Navbar workspaceId=\{workspaceId\} \/>/);
assert.match(page, /<PublicClaimsVerificationWorkspace workspaceId=\{workspaceId\} \/>/);
assert.match(navbar, /export default function Navbar/);

// Live workspace portfolio metrics are sourced from the existing API summary.
assert.match(workspace, /portfolioSummary/);
assert.match(workspace, /eligible_claim_version_count/);
assert.match(workspace, /current_hash_matched_snapshot_count/);
assert.match(workspace, /current_cei_projection_count/);
assert.match(workspace, /Versions without a current CEI projection/);
assert.match(workspace, /includeSummary: options\.pageIndexValue === 0/);

// Twelve server-defined pillars remain selectable and stay visible while the register scrolls.
assert.match(workspace, /Twelve Pillars/);
assert.match(workspace, /summary\?\.pillars/);
assert.match(workspace, /runPillarFilter/);
assert.match(workspace, /CROSS_PILLAR_SYNTHESIS/);
assert.match(workspace, /xl:sticky xl:top-3/);
assert.match(workspace, /xl:max-h-\[calc\(100dvh-1\.5rem\)\]/);
assert.match(workspace, /xl:overflow-y-auto xl:overscroll-contain/);
assert.match(workspace, /aria-label="Twelve canonical pillars"/);
assert.match(workspace, /aria-pressed=\{selected\}/);

// The register is a bounded, responsive card ledger rather than a forced-width table.
assert.match(workspace, /Canonical claims register/);
assert.match(workspace, /<article aria-label=\{`Claim/);
assert.match(workspace, /ClaimRecordCard/);
assert.match(workspace, /SummaryBlock/);
assert.match(workspace, /xl:grid-cols-\[minmax\(0,0\.86fr\)_minmax\(0,0\.9fr\)_minmax\(0,2\.45fr\)\]/);
assert.doesNotMatch(workspace, /min-w-\[1120px\]/);
assert.doesNotMatch(workspace, /overflow-x-auto/);
assert.doesNotMatch(workspace, /<table/);
assert.doesNotMatch(workspace, /View details/);

// Search, claim type and sort continue to use the canonical cursor-backed API.
assert.match(workspace, /Search claims/);
assert.match(workspace, /Claim type/);
assert.match(workspace, /Sort records/);
assert.match(workspace, /Apply filters/);
assert.match(workspace, /listPTLPublicClaims\(workspaceId/);
assert.match(workspace, /pageSize: PAGE_SIZE/);
assert.match(workspace, /cursor: options\.cursorValue/);
assert.match(workspace, /aria-label="Claim records pagination"/);
assert.match(workspace, /nextCursor: result\.next_cursor/);
assert.match(workspace, /cursorValue: currentPage\.nextCursor/);

// Each register card shows the four CEI summary groups but not the full internal CEI dossier.
assert.match(workspace, /CEI assessment · summary/);
assert.match(workspace, /Assessment/);
assert.match(workspace, /Decision Intelligence/);
assert.match(workspace, /Evidence Quality/);
assert.match(workspace, /Continuous Assurance/);
assert.match(workspace, /record\.claim_evidence_intelligence/);
assert.match(workspace, /Open claim view/);
assert.match(workspace, /version_number=\$\{claim\.version\}/);
assert.match(workspace, /Current CEI projection/);
assert.match(workspace, /No current hash match/);
assert.doesNotMatch(workspace, /getPTLPublicClaimCEIDetail/);
assert.doesNotMatch(workspace, /CEIDetailPanels/);
assert.doesNotMatch(workspace, /Detailed evidence timeline/);
assert.doesNotMatch(workspace, /Relationship dependency summary/);

// TVS verification remains independently accessible; no extra publication or write authority.
assert.match(workspace, /PublicVerificationLaunchButton/);
assert.match(workspace, /href=\{record\.verification_path\}/);
assert.match(workspace, /TVS and CEI remain independent authorities/);
assert.match(workspace, /does not create a PTL publication/);
assert.doesNotMatch(workspace, /createPTLPublicationDraft/);
assert.doesNotMatch(workspace, /createPTLDraftSnapshot/);
assert.match(api, /portfolio_summary\?: PTLClaimPortfolioSummary/);
assert.match(api, /include_summary/);
assert.match(api, /pillar_number/);

console.log("PTL-02 sticky pillar and responsive register regression: PASS (57 assertions)");
