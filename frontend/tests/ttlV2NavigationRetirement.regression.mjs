import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const read = (p) => fs.readFileSync(path.join(frontendRoot, p), "utf8");
const navbar = read("src/components/Navbar.tsx");
const rootLayout = read("src/app/layout.tsx");
const placeholder = read("src/components/WorkspaceV2Placeholder.tsx");

const retiredLabels = [
  'label: "Executive Dashboard"',
  'label: "Historical Trade Ledger"',
  'label: "Import Center"',
  'label: "Synchronization Center"',
  'label: "Public Records"',
  'label: "Verification Routes"',
  'label: "Trust Directory"',
  'label: "Verification Network"',
  'label: "External Reviews"',
  'label: "Evidence Graph"',
  'label: "Public Profiles"',
];
for (const label of retiredLabels) {
  assert.equal(navbar.includes(label), false, `Retired V1 item remains in navbar: ${label}`);
}

const dashboardLabels = [
  "Institutional Overview",
  "Evidence & Source Coverage",
  "Claims & Verification Oversight",
  "Trust Intelligence & Assessment",
  "Investigation & Action Oversight",
  "Market Environment Context",
  "Operational Health & Control Posture",
];
for (const label of dashboardLabels) {
  assert.ok(navbar.includes(`label: "${label}"`), `Dashboard V2 navigation missing: ${label}`);
}

const publicTrustLabels = [
  "Fund / Institution & Strategy Profile",
  "Public Claims & Verification Records",
  "Evidence Transparency & Provenance",
  "Trust Intelligence Disclosure",
  "Institutional Reports, Certificates & Evidence Packages",
  "Publication, Sharing & Disclosure Governance",
];
for (const label of publicTrustLabels) {
  assert.ok(navbar.includes(`label: "${label}"`), `Public Trust Layer V2 navigation missing: ${label}`);
}

assert.ok(navbar.includes('"feature.public_trust.page.fund_institution_strategy_profile.access"'), "PTL top-level navigation must use canonical Public Trust Layer access capabilities.");
assert.ok(navbar.includes("publicClaimsHref,"), "PTL top-level navigation must use the canonical Public Trust Layer landing route variable.");
assert.ok(navbar.includes('`${base}/public-trust-layer`'), "PTL top-level link must target the V2 landing route.");
assert.ok(navbar.includes('`${base}/evidence-acquisition`'), "Evidence Acquisition top-level link must not target Import Center.");
assert.equal(navbar.includes('href: `${base}/import-center`'), false, "Import Center must not remain a visible navbar link.");
assert.equal(navbar.includes('href: `${base}/sync-center`'), false, "Synchronization Center must not remain a visible navbar link.");
assert.ok(navbar.includes('`${base}/sync-jobs`'), "Preserved sync-jobs direct route must retain Evidence Acquisition context.");
assert.equal(navbar.includes('href: `${base}/ledger`'), false, "Historical Trade Ledger must not remain a visible navbar link.");

const expectedPages = [
  "src/app/workspace/*/dashboard/page.tsx",
  "src/app/workspace/*/dashboard/evidence-source-coverage/page.tsx",
  "src/app/workspace/*/dashboard/claims-verification-oversight/page.tsx",
  "src/app/workspace/*/dashboard/trust-intelligence-assessment/page.tsx",
  "src/app/workspace/*/dashboard/investigation-action-oversight/page.tsx",
  "src/app/workspace/*/dashboard/market-environment-context/page.tsx",
  "src/app/workspace/*/dashboard/operational-health-control-posture/page.tsx",
  "src/app/workspace/*/public-trust-layer/page.tsx",
  "src/app/workspace/*/public-trust-layer/fund-institution-strategy-profile/page.tsx",
  "src/app/workspace/*/public-trust-layer/public-claims-verification-records/page.tsx",
  "src/app/workspace/*/public-trust-layer/evidence-transparency-provenance/page.tsx",
  "src/app/workspace/*/public-trust-layer/trust-intelligence-disclosure/page.tsx",
  "src/app/workspace/*/public-trust-layer/institutional-reports-certificates-evidence-packages/page.tsx",
  "src/app/workspace/*/public-trust-layer/publication-sharing-disclosure-governance/page.tsx",
];
const workspaceAppRoot = path.join(frontendRoot, "src/app/workspace");
const workspaceSegment = fs.readdirSync(workspaceAppRoot).find((entry) =>
  fs.statSync(path.join(workspaceAppRoot, entry)).isDirectory()
);
assert.ok(workspaceSegment, "Workspace route segment must exist in the frontend source tree.");
for (const p of expectedPages) {
  const resolvedPath = p.replace("src/app/workspace/*/", `src/app/workspace/${workspaceSegment}/`);
  const source = read(resolvedPath);
  const isImplementedPtlPage = resolvedPath.includes("/public-trust-layer/");

  if (isImplementedPtlPage) {
    assert.equal(
      source.includes("WorkspaceV2Placeholder"),
      false,
      `Implemented PTL page must not render a placeholder: ${resolvedPath}`
    );
    assert.equal(
      /Implementation pending/i.test(source),
      false,
      `Implemented PTL page must not declare implementation pending: ${resolvedPath}`
    );
  } else {
    assert.ok(source.includes("WorkspaceV2Placeholder"), `V2 placeholder component missing from ${resolvedPath}`);
    assert.ok(source.includes("Implementation pending") || source.includes("implementation pending"), `Explicit pending status missing from ${resolvedPath}`);
  }
}
assert.ok(placeholder.includes("does not create, modify, verify, publish or expose institutional records"), "Placeholder must explicitly disclaim live operations.");
assert.ok(placeholder.includes("No operational data, metrics or actions"), "Placeholder must not imply live metrics or actions.");

const platformLinksStart = rootLayout.indexOf("const platformLinks = [");
const platformLinksEnd = rootLayout.indexOf("] as const;", platformLinksStart);
assert.ok(platformLinksStart >= 0 && platformLinksEnd > platformLinksStart, "Root layout platform links must be discoverable.");
const platformLinksSource = rootLayout.slice(platformLinksStart, platformLinksEnd);
assert.equal(
  platformLinksSource.includes('["Public Verification", "/leaderboard"]'),
  false,
  "Homepage footer must not expose the legacy V1 Public Verification leaderboard link.",
);
assert.equal(
  platformLinksSource.includes("/leaderboard"),
  false,
  "Homepage footer must not point to the retired V1 leaderboard route.",
);
assert.ok(
  platformLinksSource.includes('["Workspace Sign In", "/login"]'),
  "Removing Public Verification must preserve Workspace Sign In navigation.",
);

console.log("TTL V2 navigation retirement and placeholder regression: PASS (" + (retiredLabels.length + dashboardLabels.length + publicTrustLabels.length + 7 + expectedPages.length * 2 + 5) + " assertions)");
