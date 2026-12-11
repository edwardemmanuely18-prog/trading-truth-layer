import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const testDirectory = dirname(fileURLToPath(import.meta.url));
const frontendRoot = resolve(testDirectory, "..");
const projectRoot = resolve(frontendRoot, "..");
const results = [];

function check(name, condition, detail = "") {
  results.push({ name, passed: Boolean(condition), detail });
}

function read(relativePath) {
  try {
    return readFileSync(resolve(frontendRoot, relativePath), "utf8");
  } catch (error) {
    check(`source exists: ${relativePath}`, false, String(error));
    return "";
  }
}

function includes(source, fragment) {
  return source.includes(fragment);
}

const routeRoot = "src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]";
const overview = read(`${routeRoot}/page.tsx`);
const shell = read("src/components/institutional-investigation-v2/cases/CaseWorkspaceShell.tsx");
const caseHeader = read("src/components/institutional-investigation-v2/cases/CaseHeader.tsx");
const statusPanel = read("src/components/institutional-investigation-v2/cases/CaseStatusPanel.tsx");
const caseOverview = read("src/components/institutional-investigation-v2/cases/CaseOverview.tsx");
const subpageLoader = read("src/components/institutional-investigation-v2/shared/IISCaseSubpageLoader.tsx");
const workbench = read("src/components/institutional-investigation-v2/operations/IISOperationalWorkbench.tsx");
const domainShell = read("src/components/institutional-investigation-v2/domain/IISDomainShell.tsx");
const notification = read("src/components/institutional-investigation-v2/shared/IISStates.tsx");
const navbar = read("src/components/Navbar.tsx");
const api = read("src/lib/api.ts");
const layout = read("src/app/workspace/[workspaceId]/institutional-investigation-v2/layout.tsx");

const routeDefinitions = [
  {
    slug: "scope-plan",
    module: "scope-plan",
    component: "AuthorityPlanningWorkbench",
    title: "Authority and scope planning",
  },
  {
    slug: "governance-access",
    module: "governance-access",
    component: "CaseGovernanceWorkbench",
    title: "Governance and access",
  },
  {
    slug: "evidence-coordination",
    module: "evidence-coordination",
    component: "EvidenceCoordinationWorkbench",
    title: "Evidence coordination",
  },
  {
    slug: "temporal-reconstruction",
    module: "temporal-reconstruction",
    component: "Temporal Reconstruction",
    title: "Temporal Reconstruction",
  },
  {
    slug: "investigative-analysis",
    module: "investigative-analysis",
    component: "ClaimIntelligenceContextPanel",
    title: "Investigative Analysis & Hypothesis Testing",
  },
  {
    slug: "findings-conclusions",
    module: "findings-conclusions",
    component: "Findings, Conclusions & Independent Review",
    title: "Findings and conclusions",
  },
  {
    slug: "recommendations-actions",
    module: "recommendations-actions",
    component: "Recommendations, Resolution & Action Monitoring",
    title: "Recommendations and actions",
  },
  {
    slug: "reporting-closure",
    module: "reporting-closure",
    component: "ReportingClosureWorkbench",
    title: "Reporting and closure",
  },
];

check("Overview route loads the case workspace shell", includes(overview, "CaseWorkspaceShell") && includes(overview, "CaseOverview"));
check("Overview route relies on the shell's Overview default", !/activeModule\s*=/.test(overview));
check("Overview route applies the access-purpose gate", includes(overview, "accessPurpose.trim().length < 8"));
check("Overview route uses the authorized case-detail API", includes(overview, "institutionalInvestigationV2Api.getCase(context)"));

for (const route of routeDefinitions) {
  const page = read(`${routeRoot}/${route.slug}/page.tsx`);
  check(`${route.slug}: page uses IISCaseSubpageLoader`, includes(page, "IISCaseSubpageLoader"));
  check(`${route.slug}: exact active module is assigned`, includes(page, `activeModule="${route.module}"`));
  check(`${route.slug}: page-specific component or heading remains`, includes(page, route.component));
}

check("All eight operational routes are represented", routeDefinitions.length === 8);
check("All eight operational module IDs are unique", new Set(routeDefinitions.map((route) => route.module)).size === 8);

check("Case shell defaults to Overview", includes(shell, 'activeModule = "overview"'));
check("Overview keeps the full CaseHeader", includes(shell, "<CaseHeader") && includes(shell, "<CaseStatusPanel"));
check("Operational pages use the compact context strip", includes(shell, 'data-iis-case-context="operational-section"'));
check("Operational pages have a Case overview return link", includes(shell, "Case overview"));
check("The governance boundary remains present for every module", includes(shell, 'aria-label="Case governance boundary"'));
check("The governance boundary is rendered after the overview/operations branch", shell.indexOf('aria-label="Case governance boundary"') > shell.indexOf('{activeModule === "overview" ? ('));
check("Case-level access policy boundary is explicit", includes(shell, "Case-level access remains mandatory") && includes(shell, "Workspace membership alone does not grant case access."));
check("Operational branch does not duplicate the full case header", !shell.slice(shell.indexOf(": (")).includes("<CaseHeader") && !shell.slice(shell.indexOf(": (")).includes("<CaseStatusPanel"));
check("Case identity strip retains workspace, investigation ID and classification", includes(shell, "Workspace #") && includes(shell, "record.investigation_id") && includes(shell, "record.case_classification"));

check("Overview preserves the required authority lifecycle block", includes(caseOverview, 'data-iis-case-lifecycle="required-path"'));
check("Overview lifecycle describes registration and governed investigation", includes(caseOverview, "From case registration to governed investigation"));
check("Overview lifecycle retains all four stages", ["Stage 01", "Stage 02", "Stage 03", "Stage 04"].every((stage) => includes(caseOverview, stage)));
check("Case status separates creation from authority and scope approval", includes(statusPanel, "Case creation does not itself authorize investigative activity.") && includes(statusPanel, "approved investigative scope"));
check("Case header retains case title, investigation ID and summary", includes(caseHeader, "record.title") && includes(caseHeader, "record.investigation_id") && includes(caseHeader, "record.summary"));

check("Subpage loader blocks protected reads before access purpose is ready", includes(subpageLoader, "accessPurpose.trim().length < 8"));
check("Subpage loader loads case detail using workspace/case/purpose context", includes(subpageLoader, "institutionalInvestigationV2Api.getCase(context)"));
check("Subpage loader distinguishes access denied, authentication and not found", includes(subpageLoader, '"access_denied"') && includes(subpageLoader, '"authentication"') && includes(subpageLoader, '"not_found"'));
check("Subpage loader retains a retry path for unclassified failures", includes(subpageLoader, "onRetry={load}"));
check("Subpage loader supplies active module to the shared case shell", includes(subpageLoader, "activeModule={activeModule}"));

check("Domain shell mounts the global IIS operation feedback banner", includes(domainShell, "IISOperationFeedbackBanner"));
check("Feedback state is scoped to the current workspace", includes(domainShell, "operationFeedbackState?.workspaceId === workspaceId"));
check("Feedback events for another workspace are rejected", includes(domainShell, "detail.workspace_id !== workspaceId"));
check("Feedback listener is removed on cleanup", includes(domainShell, "removeEventListener(IIS_OPERATION_FEEDBACK_EVENT"));
check("Workspace transition clears stale feedback", includes(domainShell, "current.workspaceId !== workspaceId"));
check("Access-purpose session state is keyed by authenticated user and workspace", includes(domainShell, "buildIISAccessPurposeStorageKey(userId, workspaceId, scope)"));
check("Protected child pages wait for purpose hydration", includes(domainShell, "purposeHydrated ? children"));

check("Feedback event name remains stable", includes(api, 'IIS_OPERATION_FEEDBACK_EVENT = "ttl:iis-operation-feedback"'));
check("Feedback is published through a browser CustomEvent", includes(api, "new CustomEvent<IISOperationFeedback | null>"));
check("Feedback contract retains structured reason, actor, next step and audit fields", ["reason_code", "required_actor", "next_step", "changes_applied", "audit_recorded"].every((field) => includes(api, `${field}?:`)));
check("Feedback publishing is limited to IIS mutation requests", includes(api, "isIISMutationRequest") && includes(api, "publishIISOperationFeedback"));

check("Success notification timeout is eight seconds", includes(notification, "IIS_SUCCESS_AUTO_DISMISS_MS = 8_000"));
check("Only success notifications auto-dismiss", includes(notification, 'feedback.outcome !== "success"'));
check("Pointer and keyboard focus pause auto-dismiss", includes(notification, "pointerInsideRef.current") && includes(notification, "focusInsideRef.current") && includes(notification, "onFocusCapture") && includes(notification, "onBlurCapture"));
check("Notification has accessible status/alert semantics", includes(notification, 'role={success ? "status" : "alert"}') && includes(notification, 'aria-live={success ? "polite" : "assertive"}'));
check("Notification has a keyboard-accessible dismiss control", includes(notification, 'aria-label="Dismiss IIS operation notification"') && includes(notification, "focus-visible:ring-2"));
check("Notification content is bounded and internally scrollable", includes(notification, "maxHeight:") && includes(notification, "overflowY: \"auto\""));
check("Mobile notification positioning uses the bottom edge", includes(notification, 'window.matchMedia("(max-width: 639px)")') && includes(notification, 'edge: "bottom"'));
check("Mobile notification respects bottom safe-area inset", includes(notification, "env(safe-area-inset-bottom"));
check("Desktop notification measures the non-sticky navbar", includes(notification, "navbarBottom") && includes(notification, "getBoundingClientRect().bottom"));
check("Navbar exposes the measurement anchor used by the banner", includes(navbar, "data-ttl-iis-navbar"));

check("IIS domain layout owns the shared shell for cross-page continuity", includes(layout, "IISDomainShell") && includes(layout, "children"));
check("Operational workbench preserves reusable register and action controls", includes(workbench, "IISRegisterTable") && includes(workbench, "IISActionButton"));
check("Operational workbench preserves idempotency-key generation", includes(workbench, "makeIISIdempotencyKey"));

const knownTests = [
  "tests/iisOperationFeedbackSource.regression.mjs",
  "tests/iisCaseContextSeparationSource.regression.mjs",
];
for (const testPath of knownTests) {
  try {
    readFileSync(resolve(frontendRoot, testPath), "utf8");
    check(`Existing frontend regression test discovered: ${testPath}`, true);
  } catch (error) {
    check(`Existing frontend regression test discovered: ${testPath}`, false, String(error));
  }
}

const passed = results.filter((result) => result.passed).length;
const failed = results.length - passed;
for (const result of results) {
  console.log(`${result.passed ? "PASS" : "FAIL"} | ${result.name}${result.detail ? ` | ${result.detail}` : ""}`);
}
console.log(`RESULT: ${passed}/${results.length} passed; ${failed} failed.`);
console.log("SCOPE: Static source-contract regression only. Browser acceptance is a separate required gate.");
if (failed > 0) process.exitCode = 1;