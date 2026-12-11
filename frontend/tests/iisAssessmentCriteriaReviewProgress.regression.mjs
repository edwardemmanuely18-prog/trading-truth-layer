import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const sourcePath = new URL('../src/components/institutional-investigation-v2/authority/AssessmentCriteriaWorkbench.tsx', import.meta.url);
const source = readFileSync(sourcePath, 'utf8');

const checks = [
  ['recommend action has a distinct in-flight key', source.includes('busyKey === `review:${revisionId}`')],
  ['recommend action exposes an accessible busy state', source.includes('aria-busy={busyKey === `review:${revisionId}`}')],
  ['recommend action renders escaped ellipsis progress text while pending', source.includes('"Recommending\\u2026" : "Recommend approval"')],
  ['recommend action preserves its idle label', source.includes(': "Recommend approval"')],
  ['return action has a distinct in-flight key', source.includes('busyKey === `return:${revisionId}`')],
  ['return action exposes an accessible busy state', source.includes('aria-busy={busyKey === `return:${revisionId}`}')],
  ['return action renders escaped ellipsis progress text while pending', source.includes('"Returning\\u2026" : "Return to author"')],
  ['return action preserves its idle label', source.includes(': "Return to author"')],
  ['review actions remain globally disabled during an operation', (source.match(/disabled=\{Boolean\(busyKey\) \|\| reviewRationale\.trim\(\)\.length < 16\}/g) ?? []).length >= 2],
  ['recommend and return retain their governed API decisions', source.includes('decision: "RECOMMEND"') && source.includes('decision: "RETURN"')],
];

for (const [label, ok] of checks) {
  assert.ok(ok, label);
  process.stdout.write(`PASS | ${label}\n`);
}
process.stdout.write(`Assessment Criteria review progress regression: PASS (${checks.length}/${checks.length})\n`);
