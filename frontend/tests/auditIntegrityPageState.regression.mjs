import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import vm from "node:vm";

const require = createRequire(import.meta.url);
const frontendRoot = fs.existsSync(path.join(process.cwd(), "src")) ? process.cwd() : path.join(process.cwd(), "frontend");
const helperPath = path.join(frontendRoot, "src/components/evidence-registry/auditIntegrityPageState.ts");
const routePath = path.join(frontendRoot, "src/app/workspace/[workspaceId]/audit-integrity/page.tsx");
const helperText = fs.readFileSync(helperPath, "utf8");
const routeText = fs.readFileSync(routePath, "utf8");
const ts = require("typescript");
const transpiled = ts.transpileModule(helperText, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, strict: true },
  reportDiagnostics: true,
});
const diagnostics = (transpiled.diagnostics ?? []).filter((item) => item.category === ts.DiagnosticCategory.Error);
assert.equal(diagnostics.length, 0, "pure page-state helper transpiles without TypeScript errors");
const sandboxModule = { exports: {} };
vm.runInNewContext(transpiled.outputText, { module: sandboxModule, exports: sandboxModule.exports, require, console });
const helper = sandboxModule.exports;
let assertions = 0;
function check(condition, message) { assertions += 1; assert.ok(condition, message); }

// Transport classification is deliberately narrow: only explicit 5xx or named network TypeError.
check(helper.isTransientReadFailure({ status: 503, message: "upstream unavailable" }), "HTTP 503 is transient");
check(helper.isTransientReadFailure({ status: 599 }), "HTTP 599 is transient");
check(helper.isTransientReadFailure({ name: "TypeError", message: "Failed to fetch" }), "recognized network TypeError is transient");
check(helper.isTransientReadFailure({ name: "TypeError", message: "NetworkError when attempting to fetch resource." }), "recognized NetworkError is transient");
check(!helper.isTransientReadFailure({ status: 403, code: "workspace_domain_access_denied" }), "structured 403 is not transient");
check(!helper.isTransientReadFailure({ status: 404 }), "404 is not transient");
check(!helper.isTransientReadFailure({ status: 429 }), "429 is not silently converted into service outage");
check(!helper.isTransientReadFailure({ name: "TypeError", message: "Invalid URL" }), "unrelated TypeError is not transient");
check(helper.isTransientReadFailure({ payload: { status: 502 } }), "nested 502 is transient");
check(helper.isTransientReadFailure({ payload: { detail: { status: 504 } } }), "nested detail 504 is transient");

const workspaceId = 71;
const goodEvents = [
  { id: 1, workspace_id: workspaceId, event_type: "claim.verified", event_category: "verification" },
  { id: 2, workspace_id: workspaceId, event_type: "claim.updated", event_category: "governance" },
];
check(helper.isValidAuditEventsResponse(goodEvents, workspaceId), "audit events from exact workspace are accepted");
check(helper.isValidAuditEventsResponse([], workspaceId), "verified empty audit response is accepted");
check(!helper.isValidAuditEventsResponse({ events: goodEvents }, workspaceId), "non-array audit payload is rejected");
check(!helper.isValidAuditEventsResponse([{ ...goodEvents[0], workspace_id: 72 }], workspaceId), "cross-workspace audit event is rejected");
check(!helper.isValidAuditEventsResponse([{ ...goodEvents[0], workspace_id: null }], workspaceId), "missing audit workspace scope is rejected");
check(!helper.isValidAuditEventsResponse([{ ...goodEvents[0], id: "bad" }], workspaceId), "invalid audit event id is rejected");
check(!helper.isValidAuditEventsResponse([{ ...goodEvents[0], event_type: null }], workspaceId), "invalid event type is rejected");
check(!helper.isValidAuditEventsResponse([null], workspaceId), "null audit row is rejected");

const page = {
  workspace_id: workspaceId,
  evidence_type: null,
  evidence_types: null,
  records: [{ canonical_evidence_id: "ev-1", workspace_id: workspaceId, provider: { provider_name: "Broker", provider_platform: "API" } }],
  pagination: { page: 1, page_size: 50, total_records: 1, total_pages: 1, has_previous: false, has_next: false },
};
check(helper.isValidEvidenceRegistryPageResponse(page, workspaceId, 1, 50), "canonical records page validates");
check(helper.isValidEvidenceRegistryPageResponse({ ...page, records: [] }, workspaceId, 1, 50), "verified empty canonical page validates");
check(!helper.isValidEvidenceRegistryPageResponse({ ...page, workspace_id: 72 }, workspaceId, 1, 50), "cross-workspace records page is rejected");
check(!helper.isValidEvidenceRegistryPageResponse({ ...page, pagination: { ...page.pagination, page: 2 } }, workspaceId, 1, 50), "wrong requested page is rejected");
check(!helper.isValidEvidenceRegistryPageResponse({ ...page, pagination: { ...page.pagination, page_size: 25 } }, workspaceId, 1, 50), "wrong page size is rejected");
check(!helper.isValidEvidenceRegistryPageResponse({ ...page, pagination: { ...page.pagination, total_records: -1 } }, workspaceId, 1, 50), "negative total record count is rejected");
check(!helper.isValidEvidenceRegistryPageResponse({ ...page, pagination: { ...page.pagination, total_pages: 1.5 } }, workspaceId, 1, 50), "fractional page total is rejected");
check(!helper.isValidEvidenceRegistryPageResponse({ ...page, pagination: { ...page.pagination, has_next: 1 } }, workspaceId, 1, 50), "nonboolean pagination flag is rejected");
check(!helper.isValidEvidenceRegistryPageResponse({ ...page, records: [{ ...page.records[0], workspace_id: 72 }] }, workspaceId, 1, 50), "record with mismatched non-null workspace is rejected");
check(!helper.isValidEvidenceRegistryPageResponse({ ...page, records: [{ canonical_evidence_id: "ev-1" }] }, workspaceId, 1, 50), "record missing provider shape is rejected");
check(!helper.isValidEvidenceRegistryPageResponse({ ...page, records: [{ ...page.records[0], canonical_evidence_id: " " }] }, workspaceId, 1, 50), "blank canonical evidence id is rejected");
check(!helper.isValidEvidenceRegistryPageResponse({ ...page, pagination: null }, workspaceId, 1, 50), "missing pagination structure is rejected");
check(!helper.isValidEvidenceRegistryPageResponse({ ...page, records: null }, workspaceId, 1, 50), "missing records array is rejected");

const summary = { workspace_id: workspaceId, total_records: 15, lifecycle_counts: { active: 15 }, provider_counts: { broker: 15 }, evidence_type_counts: { trading: 15 } };
check(helper.isValidEvidenceRegistrySummaryResponse(summary, workspaceId), "workspace summary validates");
check(helper.isValidEvidenceRegistrySummaryResponse({ ...summary, total_records: 0 }, workspaceId), "verified zero summary validates");
check(!helper.isValidEvidenceRegistrySummaryResponse({ ...summary, workspace_id: 72 }, workspaceId), "cross-workspace summary is rejected");
check(!helper.isValidEvidenceRegistrySummaryResponse({ ...summary, total_records: -2 }, workspaceId), "negative summary total is rejected");
check(!helper.isValidEvidenceRegistrySummaryResponse({ ...summary, total_records: "unknown" }, workspaceId), "non-numeric summary total is rejected");
check(!helper.isValidEvidenceRegistrySummaryResponse({ ...summary, provider_counts: null }, workspaceId), "missing summary counts are rejected");
check(!helper.isValidEvidenceRegistrySummaryResponse([], workspaceId), "array summary is rejected");

// Route-level contract checks: three separate GET readers, no Promise.all coupling or mutation calls.
check(routeText.includes("api.getUcsV2AuditEventsForWorkspace("), "audit history keeps its existing read API");
check(routeText.includes("api.getV2EvidenceRegistryPage("), "canonical evidence keeps existing page API");
check(routeText.includes("api.getV2EvidenceRegistrySummary("), "registry summary keeps existing read API");
check(!routeText.includes("Promise.all("), "reads are not coupled by fail-fast Promise.all");
check(routeText.includes("const loadAuditEvents = useCallback"), "audit history owns independent loader");
check(routeText.includes("const loadEvidenceRecords = useCallback"), "canonical evidence owns independent loader");
check(routeText.includes("const loadSummary = useCallback"), "registry summary owns independent loader");
check(routeText.includes("auditRequestSequence"), "audit request sequence rejects stale responses");
check(routeText.includes("evidenceRequestSequence"), "evidence request sequence rejects stale responses");
check(routeText.includes("summaryRequestSequence"), "summary request sequence rejects stale responses");
check(routeText.includes("currentWorkspaceIdRef.current !== requestWorkspaceId"), "all read responses are workspace scoped");
check(routeText.includes("resolveWorkspaceAccessError(error)"), "audit errors use workspace authorization contract");
check(routeText.includes("resolveEvidenceRegistryPageFailure(error)"), "registry reads use Evidence Registry failure contract");
check(routeText.includes("onRetry={() => void loadAuditEvents()}"), "audit history retry repeats only audit GET");
check(routeText.includes("onRetry={() => void loadEvidenceRecords()}"), "canonical evidence retry repeats only evidence GET");
check(routeText.includes("onRetry={() => void loadSummary()}"), "summary retry repeats only summary GET");
check(routeText.includes("setAuditSnapshotStale(true)"), "same-workspace audit snapshot gets stale label on transient failure");
check(routeText.includes("setEvidenceSnapshotStale(true)"), "same-workspace evidence snapshot gets stale label on transient failure");
check(routeText.includes("setSummarySnapshotStale(true)"), "same-workspace summary snapshot gets stale label on transient failure");
check(routeText.includes("auditSnapshotWorkspaceRef.current === requestWorkspaceId"), "audit snapshot retained only same workspace");
check(routeText.includes("evidenceSnapshotWorkspaceRef.current === requestWorkspaceId"), "evidence snapshot retained only same workspace");
check(routeText.includes("summarySnapshotWorkspaceRef.current === requestWorkspaceId"), "summary snapshot retained only same workspace");
check(routeText.includes("isValidAuditEventsResponse(response, requestWorkspaceId)"), "audit workspace response validation is applied");
check(routeText.includes("isValidEvidenceRegistryPageResponse(response, requestWorkspaceId, 1, 50)"), "evidence page response validation is applied");
check(routeText.includes("isValidEvidenceRegistrySummaryResponse(response, requestWorkspaceId)"), "summary response validation is applied");
check(routeText.includes("{ limit: 100 }"), "audit history keeps existing 100-event cap");
check(routeText.includes("requestWorkspaceId,\n                1,\n                50,"), "canonical evidence keeps page one and 50-row contract");
check(routeText.includes("No dedicated digital-signature registry is currently exposed."), "digital-signature absence is not fabricated");
check(routeText.includes("AUDIT_TIMELINE") && routeText.includes("INTEGRITY_REGISTRY") && routeText.includes("CHAIN_OF_CUSTODY") && routeText.includes("DIGITAL_SIGNATURES") && routeText.includes("VERIFICATION_EVENTS"), "all five existing tabs remain");
check(!/api\.(?:post|put|patch|delete)[A-Z]/.test(routeText), "Audit & Integrity adds no mutation calls");
check(routeText.includes("{auditCount === null ? \"—\""), "unverified audit count is not shown as zero");
check(routeText.includes("{integrityCount === null ? \"—\""), "unverified integrity count is not shown as zero");
check(routeText.includes("{verificationCount === null ? \"—\""), "unverified verification count is not shown as zero");
check(routeText.includes("<DataUnavailableNotice label=\"Audit events\" />"), "unverified audit state is not presented as an empty history");
check(routeText.includes("<DataUnavailableNotice label=\"Canonical evidence records\" />"), "unverified integrity data is not presented as empty registry");
check(routeText.includes("<DataUnavailableNotice label=\"Verification events\" />"), "unverified verification state is not presented as an empty result");
check(routeText.includes("summarySnapshotStale"), "summary stale state is communicated");
check(routeText.includes("evidenceSnapshotStale"), "evidence snapshot status is communicated");
check(routeText.includes("auditSnapshotStale"), "audit snapshot status is communicated");

console.log(`Audit & Integrity page-state regression: PASS (${assertions} assertions)`);
