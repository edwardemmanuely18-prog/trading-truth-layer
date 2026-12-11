import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontend = path.resolve(here, "..");
const project = path.resolve(frontend, "..");
const read = (relative) => fs.readFileSync(path.join(project, relative), "utf8");
const navbar = read("frontend/src/components/Navbar.tsx");
const domainShell = read("frontend/src/components/institutional-investigation-v2/domain/IISDomainShell.tsx");
const caseShell = read("frontend/src/components/institutional-investigation-v2/cases/CaseWorkspaceShell.tsx");
const caseLoader = read("frontend/src/components/institutional-investigation-v2/shared/IISCaseSubpageLoader.tsx");
const iisLayout = read("frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/layout.tsx");

let passed = 0;
function check(condition, label) {
  assert.ok(condition, label);
  passed += 1;
  process.stdout.write(`PASS | ${label}\n`);
}
function branchWraps(source, startToken, openToken, closeToken, endToken) {
  const start = source.indexOf(startToken);
  if (start < 0) return false;
  const open = source.lastIndexOf(openToken, start);
  const close = source.indexOf(closeToken, start);
  const end = source.indexOf(endToken, start);
  return open >= 0 && close > start && end > close;
}
function branchUsesFragment(source, startToken, openToken, closeToken, endToken) {
  const start = source.indexOf(startToken);
  if (start < 0) return false;
  const open = source.lastIndexOf(openToken, start);
  const fragmentOpen = source.indexOf("<>", open);
  const close = source.indexOf(closeToken, start);
  const fragmentClose = source.lastIndexOf("</>", close);
  const end = source.indexOf(endToken, start);
  return open >= 0 && fragmentOpen > open && fragmentOpen < start && fragmentClose > start && fragmentClose < close && end > close;
}

function isImmediatelyGuardedByCaseRoute(source, sectionMarker) {
  const markerIndex = source.indexOf(sectionMarker);
  if (markerIndex < 0) return false;
  const prefix = source.slice(Math.max(0, markerIndex - 120), markerIndex);
  return /!isIISCaseWorkspaceRoute\s*\?\s*\(\s*<>\s*$/.test(prefix);
}
check(navbar.includes("const caseRouteMatch = currentPath.match("), "Navbar detects IIS case routes from the current path");
check(navbar.includes("const isIISCaseWorkspaceRoute = caseWorkspaceBaseHref !== null;"), "Case-route state is derived from the matched workspace and investigation route");
check(branchWraps(navbar, "{/* Current system context", "{!isIISCaseWorkspaceRoute ? (", ") : null}", "{/* Primary institutional domain navigation */}"), "Repeated current-system context row is suppressed on case routes");
check(branchUsesFragment(navbar, "{/* Current system context", "{!isIISCaseWorkspaceRoute ? (", ") : null}", "{/* Primary institutional domain navigation */}"), "Current-system context branch uses a JSX fragment for valid sibling structure");
check(navbar.includes('aria-label="Primary institutional domains"'), "Primary institutional domain navigation is present on case routes");
check(!isImmediatelyGuardedByCaseRoute(navbar, "{/* Primary institutional domain navigation */}"), "Primary institutional domain navigation is not hidden by the case-route guard");
check(navbar.includes('aria-label="Current system modules"'), "Current Module navigation is present on case routes");
check(!isImmediatelyGuardedByCaseRoute(navbar, "{/* Secondary module navigation: one authoritative subdomain navigation row. */}"), "Current Module navigation is not hidden by the case-route guard");
check(navbar.includes('data-iis-case-navigation="compact"'), "Case workspace navigation uses the compact-shell marker");
check(navbar.includes('className="flex min-w-0 items-center gap-2"'), "Case navigation remains on one compact row");
check(navbar.includes('aria-label="IIS case workspace views"'), "Case navigation retains its accessible navigation name");
check(navbar.includes('aria-current={item.active ? "page" : undefined}'), "Active case route remains announced to assistive technology");
check(navbar.includes('{ slug: "governance-access", label: "Governance" }'), "Governance tab uses the approved shortened navigation label");
check(navbar.includes('{ slug: "recommendations-actions", label: "Recommendations" }'), "Recommendations tab uses the approved shortened navigation label");
check(navbar.includes('slug: "governance-access"') && !navbar.includes('{ slug: "governance-access", label: "Governance & Access" }'), "Governance route identity is preserved while only its label changes");
check(navbar.includes('slug: "recommendations-actions"') && !navbar.includes('{ slug: "recommendations-actions", label: "Recommendations & Actions" }'), "Recommendations route identity is preserved while only its label changes");
check(navbar.includes('{ slug: "scope-plan", label: "Authority & Scope" }'), "Authority & Scope tab uses the approved shortened navigation label");
check(navbar.includes('slug: "scope-plan"') && !navbar.includes('{ slug: "scope-plan", label: "Authority, Scope & Planning" }'), "Scope Plan route identity is preserved while only its navigation label changes");
check(navbar.includes('{ slug: "reporting-closure", label: "Reporting & Closure" }'), "Reporting & Closure tab uses the approved shortened navigation label");
check(navbar.includes('slug: "reporting-closure"') && !navbar.includes('{ slug: "reporting-closure", label: "Reporting, Disclosure & Closure" }'), "Reporting and Closure route identity is preserved while only its navigation label changes");
check(navbar.includes('{ slug: "evidence-coordination", label: "Evidence & Preservation" }') && !navbar.includes('{ slug: "evidence-coordination", label: "Evidence Coordination & Preservation" }'), "Evidence Coordination route keeps its route identity and uses the approved shortened navigation label");
check(navbar.includes('{ slug: "reporting-closure", label: "Reporting & Closure" }') && !navbar.includes('{ slug: "reporting-closure", label: "Reporting, Disclosure & Closure" }'), "Reporting and Closure route keeps its route identity and uses the approved shortened navigation label");
check(navbar.includes('href: `${base}/institutional-investigation-v2`'), "Case navigation retains the Investigation Centre domain destination");
check(navbar.includes("value={resolvedWorkspaceId ?? \"\"}") && navbar.includes("handleWorkspaceChange(Number(event.target.value))"), "Workspace selector and workspace-change behavior are retained");
check(navbar.includes("<LogoutButton"), "Operator logout control is retained");
check(navbar.includes('data-ttl-iis-navbar="true"'), "Navbar measurement anchor required by global notifications is retained");
check(navbar.includes('data-iis-case-shell-aware="true"'), "Navbar exposes the case-shell-aware render marker");

check(domainShell.includes("const isCaseWorkspacePath = /^\\/workspace\\/\\d+\\/institutional-investigation-v2\\/cases\\/[^/]+(?:\\/|$)/.test(pathname);"), "IIS domain shell identifies all investigation case routes");
check(domainShell.includes("!isCaseWorkspacePath ? ("), "Repeated IIS identity introduction is limited to non-case routes");
check(domainShell.includes("<AccessPurposeCapture"), "Access-purpose control remains mounted");
check(domainShell.includes("purposeHydrated ? children :"), "Protected case content remains gated on access-purpose hydration");
check(domainShell.includes("<IISOperationFeedbackBanner"), "Global operation notification remains mounted");
check(domainShell.includes("resolveIISAccessPurposeScope(pathname, workspaceId)"), "Access-purpose session scope remains workspace and route aware");

check(caseShell.includes('data-active-module={activeModule}'), "Case shell retains its active-module identity");
check(caseShell.includes('{activeModule === "overview" ? ('), "Full case introduction is still restricted to Overview");
check(caseShell.includes('data-iis-case-context="operational-section"'), "Operational pages retain the compact case identity strip");
check(caseShell.includes('aria-label="Case governance boundary"'), "Mandatory case governance boundary remains present");
check(caseLoader.includes('activeModule={activeModule}'), "Subpage loader continues passing the route-specific active module");
check(iisLayout.includes('<Navbar workspaceId={workspaceId} />'), "IIS route layout retains the shared Navbar component");
check(iisLayout.includes('<IISDomainShell workspaceId={workspaceId}>'), "IIS route layout retains the domain shell and access-purpose provider");
check(iisLayout.includes('<EntitlementPageGate'), "Entitlement page gate remains intact");
check(iisLayout.includes('<IISCommercialPageGate>'), "IIS commercial gate remains intact");

process.stdout.write(`RESULT: ${passed}/${passed} passed; 0 failed.\n`);
process.stdout.write("SCOPE: Static source-contract regression only. Browser verification remains required.\n");