import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = process.env.TTL_REPOSITORY_ROOT
  ? path.resolve(process.env.TTL_REPOSITORY_ROOT)
  : path.resolve(here, "../..");
const read = (file) => readFileSync(path.join(root, file), "utf8");

const panel = read("frontend/src/components/settings-v2/DataGovernancePanel.tsx");
const operations = read("frontend/src/components/settings-v2/DataGovernanceArchiveDispositionPanel.tsx");
const api = read("frontend/src/lib/workspace-data-governance-v2-api.ts");
const routes = read("backend/app/api/routes/workspace_settings_v2.py");
const archiveService = read("backend/app/services/data_governance_v2/archival.py");
const dispositionService = read("backend/app/services/data_governance_v2/disposition.py");
const overviewService = read("backend/app/services/data_governance_v2/service.py");

for (const endpoint of [
  "/data-governance/archives?",
  "/data-governance/archives/",
  "/data-governance/dispositions/eligibility/",
  "/data-governance/dispositions?",
  "/data-governance/dispositions/",
]) assert.ok(api.includes(endpoint), "Missing Settings API client route: " + endpoint);

for (const routeName of [
  "read_workspace_record_archives",
  "read_workspace_record_archive",
  "read_workspace_disposition_eligibility",
  "read_workspace_dispositions",
  "read_workspace_disposition",
  "post_workspace_disposition_request",
  "post_workspace_disposition_decision",
]) assert.ok(routes.includes("def " + routeName + "("), "Missing backend handler " + routeName);

assert.match(panel, /<DataGovernanceArchiveDispositionPanel key=\{workspaceId\} workspaceId=\{workspaceId\} permissions=\{data\.permissions\} \/>/);
// Internal DG phase identifiers stay in contracts/tests, not user-facing Settings labels.
assert.doesNotMatch(panel, /DG-\d{2}/, "Data Governance controls must not show internal DG phase identifiers.");
assert.doesNotMatch(operations, /DG-\d{2}/, "Archive and disposition headings must not show internal DG phase identifiers.");
assert.match(operations, /workspace_id !== workspaceId/);
assert.match(operations, /activeWorkspaceId\.current !== workspaceId/);
assert.match(operations, /archivePage\.next_offset/);
assert.match(operations, /dispositionPage\.next_offset/);
assert.match(api, /page_size: String\(pageSize\)/);
assert.match(operations, /source_record_key_sha256/);
assert.doesNotMatch(operations, /source_record_key\s*:/);
assert.match(operations, /Immutable archive event history/);
assert.match(operations, /Complete immutable disposition event history/);
assert.match(operations, /Execution-attempt history/);
assert.match(operations, /EXECUTION_BLOCKED/);
assert.match(operations, /REVALIDATION_REQUIRED/);
assert.match(operations, /No compiled source-specific adapter is registered/);
assert.match(operations, /Reject disposition request/);
assert.doesNotMatch(operations, /executeDataGovernanceDisposition|\/execute/);

assert.match(archiveService, /source_record_key_sha256/);
assert.match(archiveService, /disposition_enabled": False/);
assert.match(dispositionService, /DISPOSITION_ADAPTER_BINDINGS: dict\[str, Any\] = \{\}/);
assert.match(dispositionService, /source_mutation_performed/);
assert.match(dispositionService, /NO_COMPILED_SOURCE_DISPOSITION_ADAPTER/);
assert.match(overviewService, /GOVERNED_HOLD_SUBMISSION_APPROVAL_ACTIVATION_AND_RELEASE_AVAILABLE/);
assert.match(overviewService, /EXPLICIT_VERIFIED_RECORD_ARCHIVAL_AVAILABLE/);
assert.match(overviewService, /REQUEST_AND_INDEPENDENT_DECISION_AVAILABLE_EXECUTION_DISABLED/);
assert.match(overviewService, /NO_COMPILED_SOURCE_ADAPTER_REGISTERED/);

console.log("PASS: DG-08/09/10 Settings archive, disposition, immutable-history and fail-closed UI contracts.");
