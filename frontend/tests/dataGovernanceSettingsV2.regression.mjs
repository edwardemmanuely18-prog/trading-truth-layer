import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = process.env.TTL_REPOSITORY_ROOT
  ? path.resolve(process.env.TTL_REPOSITORY_ROOT)
  : path.resolve(here, "../..");
const read = (relativePath) => readFileSync(path.join(repoRoot, relativePath), "utf8");

const panel = read("frontend/src/components/settings-v2/DataGovernancePanel.tsx");
const api = read("frontend/src/lib/workspace-data-governance-v2-api.ts");
const service = read("backend/app/services/data_governance_v2/service.py");
const route = read("backend/app/api/routes/workspace_settings_v2.py");
const settingsPage = read("frontend/src/components/settings-v2/WorkspaceSettingsV2Page.tsx");
const legalHoldRegister = read("frontend/src/components/settings-v2/LegalHoldRegister.tsx");

// Legal-hold UI uses a user-facing section name; DG phase identifiers remain internal.
assert.match(legalHoldRegister, /Legal Hold Register/);
assert.doesNotMatch(legalHoldRegister, /Legal Hold Register · DG-08/);

// Existing Settings ownership and workspace context remain canonical.
assert.match(settingsPage, /import DataGovernancePanel from "\.\/DataGovernancePanel"/);
assert.match(settingsPage, /<DataGovernancePanel workspaceId=\{overview\.workspace\.workspace_id\} \/>/);
assert.match(panel, /function DataGovernancePanel\(\{ workspaceId \}: \{ workspaceId: number \}\)/);
assert.match(panel, /activeWorkspaceId\.current !== workspaceId/);
assert.match(panel, /result\.workspace_id !== workspaceId/);

// The UI renders the complete append-only retention version history.
assert.match(service, /WITH version_lifecycle AS \(/);
assert.match(service, /,\s*version_history AS \(/);
assert.match(service, /jsonb_agg\(/);
assert.match(service, /WHERE workspace_id = :workspace_id/);
assert.match(service, /COALESCE\(h\.versions, '\[\]'::jsonb\) AS versions/);
assert.match(api, /export type DataGovernanceRetentionPolicyVersion/);
assert.match(api, /versions\?: DataGovernanceRetentionPolicyVersion\[\]/);
assert.match(panel, /Immutable version history/);
assert.match(panel, /policy\.versions\.map\(\(version\)/);
assert.match(panel, /version\.change_reason/);

// Effective dates use the workspace preference context, with UTC fallback.
assert.match(panel, /useOptionalWorkspaceTime/);
assert.match(panel, /formatWorkspaceDateTime/);
assert.match(panel, /fromWorkspaceDateTimeInput\(e\.target\.value, workspaceTimezone\)/);
assert.match(panel, /fromWorkspaceDateTimeInput\(event\.target\.value, workspaceTimezone\)/);
assert.doesNotMatch(panel, /new Date\((?:e|event)\.target\.value\)\.toISOString\(\)/);

// The Settings panel uses only the four approved Data Governance endpoints.
for (const endpoint of [
  "/settings/v2/data-governance/overview",
  "/settings/v2/data-governance/classifications/",
  "/settings/v2/data-governance/retention-policies",
]) assert.ok(api.includes(endpoint), `missing approved endpoint ${endpoint}`);
assert.match(route, /@router\.get\("\/workspaces\/\{workspace_id\}\/settings\/v2\/data-governance\/overview"/);
assert.match(route, /@router\.put\("\/workspaces\/\{workspace_id\}\/settings\/v2\/data-governance\/classifications\/\{record_type_code\}"/);
assert.match(route, /@router\.post\("\/workspaces\/\{workspace_id\}\/settings\/v2\/data-governance\/retention-policies"/);
assert.match(route, /@router\.post\("\/workspaces\/\{workspace_id\}\/settings\/v2\/data-governance\/retention-policies\/\{policy_id\}\/versions"/);

// DG-08/09/10 controls reflect the current backend contract and fail-closed boundary.
assert.match(api, /GOVERNED_HOLD_SUBMISSION_APPROVAL_ACTIVATION_AND_RELEASE_AVAILABLE/);
assert.match(api, /EXPLICIT_VERIFIED_RECORD_ARCHIVAL_AVAILABLE/);
assert.match(api, /REQUEST_AND_INDEPENDENT_DECISION_AVAILABLE_EXECUTION_DISABLED/);
assert.match(api, /NO_COMPILED_SOURCE_ADAPTER_REGISTERED/);
assert.match(panel, /DataGovernanceArchiveDispositionPanel/);
assert.match(panel, /Review only/);
assert.match(panel, /Automatic disposition remains disabled/);
assert.match(panel, /Versioned, not yet enforced/);

console.log("PASS: Data Governance Settings V2 frontend/API/source regression checks.");
