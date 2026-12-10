import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const sourcePath = new URL('../src/components/institutional-investigation-v2/authority/AssessmentCriteriaWorkbench.tsx', import.meta.url);
const source = readFileSync(sourcePath, 'utf8');

const checks = [
  ['approve action has a distinct in-flight key', source.includes('busyKey === `approve:${revisionId}`')],
  ['approve action exposes an accessible busy state', source.includes('aria-busy={busyKey === `approve:${revisionId}`}')],
  ['approve action renders escaped ellipsis progress text while pending', source.includes('"Approving\\u2026" : "Approve revision"')],
  ['approve action preserves its idle label', source.includes(': "Approve revision"')],
  ['reject action has a distinct in-flight key', source.includes('busyKey === `reject:${revisionId}`')],
  ['reject action exposes an accessible busy state', source.includes('aria-busy={busyKey === `reject:${revisionId}`}')],
  ['reject action renders escaped ellipsis progress text while pending', source.includes('"Rejecting\\u2026" : "Reject revision"')],
  ['reject action preserves its idle label', source.includes(': "Reject revision"')],
  ['decision actions remain disabled during any operation and require rationale', (source.match(/disabled=\{Boolean\(busyKey\) \|\| decisionRationale\.trim\(\)\.length < 16\}/g) ?? []).length >= 2],
  ['approve and reject retain their governed API decisions', source.includes('decision: "APPROVE"') && source.includes('decision: "REJECT"')],
];

for (const [label, ok] of checks) {
  assert.ok(ok, label);
  process.stdout.write(`PASS | ${label}\n`);
}
process.stdout.write(`Assessment Criteria decision progress regression: PASS (${checks.length}/${checks.length})\n`);
