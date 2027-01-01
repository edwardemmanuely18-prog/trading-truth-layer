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
assert.match(panel, /No workspace-wide public-publish, automatic-publish or automatic-verification switch/);
assert.doesNotMatch(panel, /setPTLProfileConfiguration|savePTLProfileConfiguration|createPTLPublicationDraft|publishPTL/);
assert.match(ptlApi, /export function listPTLPublicationDrafts\(workspaceId: number, subjectId\?: string\)/);
assert.match(ptlApi, /if \(subjectId\) query\.set\("subject_id", subjectId\)/);
assert.match(settingsService, /"public_trust_preferences": "partial"/);
assert.match(settingsService, /ptl_read_only_subject_and_draft_overview_preferences_not_yet_configurable/);

console.log("Public Trust Settings read-only PTL overview and workspace-isolation regression: PASS");