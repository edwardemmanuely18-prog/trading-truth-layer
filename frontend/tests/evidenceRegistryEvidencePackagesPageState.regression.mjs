import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const root = process.cwd();
const read = (relativePath) => fs.readFileSync(path.join(root, relativePath), "utf8");
const route = read("src/app/workspace/[workspaceId]/evidence-packages/page.tsx");
const api = read("src/lib/api.ts");
const layout = read("src/app/workspace/[workspaceId]/evidence-packages/layout.tsx");
const banner = read("src/components/WorkspacePageStateBanner.tsx");
const registryClassifier = read("src/components/evidence-registry/evidenceRegistryPageState.ts");
const backendRoute = fs.readFileSync(path.resolve(root, "../backend/app/api/routes/evidence_registry_v2.py"), "utf8");
const entitlementGuard = fs.readFileSync(path.resolve(root, "../backend/app/api/evidence_registry_entitlement.py"), "utf8");
const rlsScope = fs.readFileSync(path.resolve(root, "../backend/app/api/workspace_rls_scope.py"), "utf8");
const authorizationDeps = fs.readFileSync(path.resolve(root, "../backend/app/api/authorization_v2_deps.py"), "utf8");

let assertions = 0;
function check(condition, message) {
  assertions += 1;
  assert.ok(condition, message);
}
function includes(text, fragment, message) {
  check(text.includes(fragment), message);
}

// Parse the TSX with the exact TypeScript dependency used by the frontend build.
const require = createRequire(import.meta.url);
const ts = require("typescript");
const sourceFile = ts.createSourceFile(
  "evidence-packages-page.tsx",
  route,
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TSX,
);
check(sourceFile.parseDiagnostics.length === 0, "Evidence Packages TSX parses without syntax diagnostics");
const transpiled = ts.transpileModule(route, {
  compilerOptions: {
    jsx: ts.JsxEmit.ReactJSX,
    target: ts.ScriptTarget.ES2020,
    module: ts.ModuleKind.ESNext,
  },
  reportDiagnostics: true,
});
check(!(transpiled.diagnostics ?? []).some((item) => item.category === ts.DiagnosticCategory.Error), "Evidence Packages TSX transpiles without syntax errors");

// Shared page-state presentation and source-backed Evidence Registry classification.
includes(route, 'import WorkspacePageStateBanner from "../../../../components/WorkspacePageStateBanner";', "route uses the shared page-state banner");
includes(route, "resolveEvidenceRegistryPageFailure", "route uses the existing Evidence Registry failure classifier");
includes(route, 'state: "authorization_restricted"', "structured workspace denials use authorization presentation");
includes(route, 'state: "plan_unavailable"', "only the classifier's explicit core entitlement denial reaches plan presentation");
includes(route, 'state: "service_unavailable"', "recognized transport or server failures use service presentation");
includes(route, "data-evidence-registry-neutral=\"packages\"", "configuration and unclassified failures remain neutral");
includes(route, 'nextStep: "Retry loading this Evidence Packages page."', "service retry text identifies the affected package page");
includes(registryClassifier, 'code === "workspace_entitlement_denied"', "classifier requires the structured entitlement denial code");
includes(registryClassifier, 'record.entitlement_key === "feature.evidence.registry.core"', "classifier keeps the exact canonical registry-core entitlement key");
includes(registryClassifier, 'code === "entitlements_v2_disabled"', "inactive entitlement rollout remains neutral");
includes(banner, 'title = "Access restricted"', "shared authorization banner copy remains intact");
includes(banner, 'title = "Plan unavailable"', "shared plan banner copy remains intact");
includes(banner, 'title = "Service unavailable"', "shared service banner copy remains intact");

// Existing API and pagination contract.
includes(route, "api.getV2EvidencePackagesPage(", "page continues to use the typed package GET");
includes(route, "const PACKAGE_PAGE_SIZE = 25;", "existing 25-package page size is preserved");
includes(route, "workspaceId,\n                requestedPage,\n                PACKAGE_PAGE_SIZE,", "GET preserves workspace, requested page and page size");
includes(api, "getV2EvidencePackagesPage: async (", "central API object retains package GET method");
includes(api, '/workspaces/${workspaceId}/evidence-registry/v2/packages?${params.toString()}', "API package route remains unchanged");
includes(backendRoute, '@router.get(\n    "/packages"', "backend keeps the existing package GET route");
includes(backendRoute, "page_size: int = 25", "backend package route retains the 25-row default");
includes(backendRoute, 'Depends(require_registry_core_access)', "backend router retains registry-core access enforcement");
includes(backendRoute, 'require_v2_domain_access("evidence_registry", "read_only")', "backend router retains read-only Evidence Registry domain access");
includes(backendRoute, "@with_workspace_rls_context", "backend package read remains inside workspace RLS context");
includes(entitlementGuard, 'REGISTRY_CORE_ENTITLEMENT = "feature.evidence.registry.core"', "backend guard retains the canonical registry-core key");
includes(rlsScope, "verified_workspace_rls_scope", "workspace RLS scope resolver remains present");
includes(authorizationDeps, "require_v2_domain_access", "Authorization V2 domain dependency remains present");
includes(layout, 'feature.evidence.registry.page.evidence_package.access', "existing Evidence Packages page entitlement key is preserved");
includes(layout, "EntitlementPageGate", "existing Evidence Packages entitlement gate remains active");

// Response scope and shape must be verified before rendering records, totals or empty state.
includes(route, "function isValidPackagePageResponse(", "dedicated package response verifier exists");
includes(route, "value.workspace_id !== requestedWorkspaceId", "response workspace must match requested workspace");
includes(route, "pagination.page !== requestedPage", "response page must match requested page");
includes(route, "pagination.page_size !== PACKAGE_PAGE_SIZE", "response page size must match the canonical contract");
includes(route, "isNonNegativeInteger(pagination.total_packages)", "total package count must be a valid non-negative integer");
includes(route, "isNonNegativeInteger(pagination.total_pages)", "total page count must be a valid non-negative integer");
includes(route, 'typeof pagination.has_previous !== "boolean"', "previous-page flag must be structurally valid");
includes(route, 'typeof pagination.has_next !== "boolean"', "next-page flag must be structurally valid");
includes(route, "typeof item.synchronization_batch === \"string\"", "package batch identifier must be a string");
includes(route, "isNonNegativeInteger(item.record_count)", "package evidence count must be a valid non-negative integer");
includes(route, "isNullableString(item.provider_name)", "nullable provider name shape is verified");
includes(route, "isNullableString(item.provider_platform)", "nullable provider platform shape is verified");
includes(route, "isNullableString(item.broker_account_id)", "nullable account reference shape is verified");
includes(route, "isNullableString(item.synchronization_session)", "nullable synchronization session shape is verified");
includes(route, "isNullableString(item.first_registered_at)", "nullable first-registration date shape is verified");
includes(route, "isNullableString(item.last_registered_at)", "nullable last-registration date shape is verified");
includes(route, "isValidPackagePageResponse(response, workspaceId, requestedPage)", "unverified response is rejected before state publication");
includes(route, "Package data remains hidden until the response can be verified.", "invalid response stays neutral and does not imply a genuine empty registry");

// Same-workspace/page-only snapshot retention, request sequencing and cleanup.
includes(route, "type PackageReadScope", "package snapshot scope is explicit");
includes(route, "snapshotScopeRef", "snapshot scope ref prevents stale cross-scope retention");
includes(route, "const sameSnapshotScope = snapshotScopeRef.current === requestedScopeKey", "only an identical workspace/page can retain its snapshot");
includes(route, 'failure.kind !== "service" || !sameSnapshotScope', "non-service or cross-scope failures invalidate the prior package snapshot");
includes(route, "const requestSequenceRef = useRef(0);", "request sequencing ref is used");
includes(route, "if (requestId !== requestSequenceRef.current) return;", "late responses are discarded");
includes(route, "requestSequenceRef.current += 1;", "workspace change and unmount invalidate outstanding requests");
includes(route, "!Number.isInteger(workspaceId) || workspaceId <= 0", "invalid workspace IDs are rejected before requesting package data");
includes(route, "const hasCurrentSnapshot =", "rendering derives an explicit current-snapshot condition");
includes(route, "snapshotScope?.workspaceId === workspaceId", "snapshot render requires current workspace scope");
includes(route, "snapshotScope?.page === page", "snapshot render requires current page scope");
includes(route, "const visiblePackages = hasCurrentSnapshot ? packages : [];", "cross-workspace and cross-page snapshots cannot render");
includes(route, "const visiblePagination = hasCurrentSnapshot ? pagination : null;", "unverified totals and pagination cannot render");
includes(route, "const visibleFailure = pageFailureScope === currentScopeKey ? pageFailure : null;", "failure notice is tied to the requested workspace/page scope");
includes(route, "Showing the last successfully retrieved package page for this workspace and page.", "retained snapshot is visibly labelled as prior verified data");

// Loading, empty state, totals and pagination are not fabricated.
includes(route, 'visiblePagination?.total_packages.toLocaleString() ?? "—"', "total count is unknown until a verified response exists");
includes(route, "!hasCurrentSnapshot ? (", "unverified page cannot render a genuine empty state");
includes(route, "No synchronization packages found", "genuine empty-state copy remains available after verification");
includes(route, "Loading evidence packages...", "initial read has an explicit loading state");
includes(route, "visiblePagination && visiblePagination.total_pages > 1", "pagination renders only from a verified response");
includes(route, "loadPackages(visiblePagination.page - 1)", "previous navigation requests the adjacent page only");
includes(route, "loadPackages(visiblePagination.page + 1)", "next navigation requests the adjacent page only");
includes(route, "onClick={() => void loadPackages(page)}", "refresh retries the current page only");
includes(route, "onRetry={() => void loadPackages(page)}", "service-banner retry repeats the same page GET only");
check(route.indexOf("isValidPackagePageResponse(response, workspaceId, requestedPage)") < route.indexOf("setPackages(response.packages);"), "package snapshot publication occurs only after response validation");

// Existing package table and domain semantics are retained.
for (const label of ["Synchronization Batch", "Provider", "Account", "Evidence", "Session", "Latest Registered"]) {
  includes(route, label, `${label} package table column remains present`);
}
includes(route, "item.synchronization_batch", "canonical synchronization batch remains displayed");
includes(route, "item.provider_name", "provider name remains displayed");
includes(route, "item.provider_platform", "provider platform remains displayed");
includes(route, "item.broker_account_id", "broker account reference remains displayed");
includes(route, "item.record_count", "registered evidence count remains displayed");
includes(route, "item.synchronization_session", "synchronization session remains displayed");
includes(route, "item.last_registered_at", "latest registration timestamp remains displayed");
includes(route, "formatWorkspaceDateTime", "workspace timezone formatter remains in use");
includes(route, "Package governance classifications such as", "existing package governance caveat is preserved");

// No mutation or duplicate enforcement is introduced.
check(!/\b(fetch|axios)\s*\(/.test(route), "route continues to use the centralized API client");
check(!/\.post\s*\(|\.put\s*\(|\.patch\s*\(|\.delete\s*\(/i.test(route), "no package mutation operation is added");
check(!route.includes("feature.evidence.registry.core"), "route does not duplicate registry-core entitlement evaluation");
check(!route.includes("require_registry_core_access"), "frontend does not duplicate backend authorization enforcement");
check(!route.includes("localStorage") && !route.includes("sessionStorage"), "no browser-side storage of registry evidence is introduced");

console.log(`Evidence Registry Evidence Packages page-state regression: PASS (${assertions} assertions)`);
