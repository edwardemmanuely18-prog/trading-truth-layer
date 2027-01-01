import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (file) => readFileSync(new URL("../" + file, import.meta.url), "utf8");
const page = read("src/components/settings-v2/WorkspaceSettingsV2Page.tsx");
const panel = read("src/components/settings-v2/PublicTrustSettingsPanel.tsx");
const ptlApi = read("src/lib/public-trust-layer-api.ts");
const settingsService = read("../backend/app/services/workspace_settings_v2/service.py");

assert.match(page, /<PublicTrustSettingsPanel key=\{workspaceId\} workspaceId=\{workspaceId\} \/>/);
assert.match(panel, /Promise\.allSettled/);
assert.match(panel, /item\.workspace_id !== workspaceId/);
assert.match(panel, /draftResult\.value\.items\.filter\(\(item\) => item\.workspace_id !== workspaceId\)/);
assert.match(panel, /listPTLSubjects\(workspaceId\)/);
assert.match(panel, /listPTLPublicationDrafts\(workspaceId\)/);
assert.match(panel, /public-claims-verification-records/);
assert.match(panel, /publication-sharing-disclosure-governance/);
assert.match(panel, /Workspace publication and verification preferences/);
assert.match(panel, /getWorkspacePublicTrustPreferences\\(workspaceId\\)/);
assert.match(panel, /updateWorkspacePublicTrustPreferences\\(workspaceId, payload\\)/);
assert.match(panel, /independent_publication_approval_required/);
assert.match(panel, /immutable_disclosure_snapshot_required/);
assert.match(panel, /automatic_publication_enabled/);
assert.match(panel, /result\\.workspace_id !== workspaceId/);
assert.doesNotMatch(panel, /setPTLProfileConfiguration|savePTLProfileConfiguration|createPTLPublicationDraft|publishPTL/);
assert.match(ptlApi, /export function listPTLPublicationDrafts\(workspaceId: number, subjectId\?: string\)/);
assert.match(ptlApi, /if \(subjectId\) query\.set\("subject_id", subjectId\)/);
assert.match(settingsService, /"public_trust_preferences": "operational"/);
assert.match(settingsService, /workspace_publication_and_verification_ceilings_default_deny_with_audited_updates/);

console.log("Public Trust Settings read-only PTL overview and workspace-isolation regression: PASS");