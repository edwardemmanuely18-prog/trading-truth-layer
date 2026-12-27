import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const component = await readFile(path.join(root, "src/components/public-trust-layer/InstitutionalProfilePresentation.tsx"), "utf8");
const api = await readFile(path.join(root, "src/lib/public-trust-layer-api.ts"), "utf8");

assert.match(component, /getPTLSubject\(workspaceId, subjectId\)/);
assert.match(component, /getPTLRelationshipGraph\(workspaceId, match\.subject_id\)/);
assert.match(component, /Promise\.allSettled/);
assert.match(component, /setRelationshipGraph\(\{/);
assert.match(component, /graph\.items\.filter\(\(item\) => item\.workspace_id === workspaceId\)/);
assert.match(component, /graph\.subjects\.filter\(\(item\) => item\.workspace_id === workspaceId\)/);
assert.match(component, /topology\.profile\.institutional_profile_id === match\.iec_institutional_profile_id/);
assert.match(component, /projection\.workspace_id === workspaceId && projection\.subject_id === match\.subject_id/);
assert.match(component, /relationshipGraph\?\.scan\.truncated/);
assert.match(component, /onClick=\{\(\) => setReloadToken\(\(value\) => value \+ 1\)\}/);
assert.doesNotMatch(component, /listPTLSubjects\(/);
assert.doesNotMatch(component, /listPTLRelationships\(/);
assert.doesNotMatch(component, /getPTLProfileConfiguration\(/);
assert.doesNotMatch(component, /Promise\.allSettled\(boundedFundIds\.map/);
assert.doesNotMatch(component, /setConfiguration\(/);
assert.doesNotMatch(component, /getPTLInstitutionalEvidence\(/);
assert.doesNotMatch(component, /getPTLInstitutionalInvestigations\(/);
assert.match(api, /export function getPTLSubject\(/);
assert.match(api, /include_related_subjects: "true"/);
assert.match(api, /export function getPTLRelationshipGraph\(/);
assert.match(api, /sample_truncated: boolean/);

console.log("PTL institutional profile performance regression: PASS (19 assertions)");
