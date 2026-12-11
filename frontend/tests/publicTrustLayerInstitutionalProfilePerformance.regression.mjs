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
assert.match(component, /setConfiguration\(match\.profile_configuration\)/);
assert.doesNotMatch(component, /listPTLSubjects\(/);
assert.doesNotMatch(component, /listPTLRelationships\(/);
assert.doesNotMatch(component, /getPTLProfileConfiguration\(/);
assert.doesNotMatch(component, /Promise\.allSettled\(boundedFundIds\.map/);
assert.match(component, /relationshipGraphTruncated|relationshipPathTruncated/);
assert.match(component, /relationshipPathLoading \? "Loading…" : relationshipPathError \? "Unavailable"/);
assert.match(component, /Loading relationship graph…/);
assert.match(component, /!directFunds\.length && !relationshipPathLoading && !relationshipPathError/);
assert.match(component, /No fund or strategy relationships are inferred from incomplete data/);
assert.doesNotMatch(component, /setContextError\(/);
assert.match(component, /areaLabel="profile relationship graph"/);
assert.match(component, /institutionalEvidence\.distributions\.evidence_types/);
assert.match(component, /institutionalEvidence\.distributions\.providers/);
assert.match(component, /institutionalEvidence\.distributions\.lifecycles/);
assert.match(component, /institutionalEvidence\.distributions\.source_environments/);
assert.match(api, /export function getPTLSubject\(/);
assert.match(api, /include_related_subjects: "true"/);
assert.match(api, /export function getPTLRelationshipGraph\(/);
assert.match(api, /sample_truncated: boolean/);

console.log("PTL institutional profile performance regression: PASS (22 assertions)");
