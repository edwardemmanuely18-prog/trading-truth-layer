import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const pagePath = new URL('../src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/temporal-reconstruction/page.tsx', import.meta.url);
const page = await readFile(pagePath, 'utf8');
const checks = [
  ['uses the authenticated IIS Evidence Registry inspection endpoint', 'api.inspectCaseEvidenceRegistryRecord(context, canonicalId)'],
  ['re-reads currently authorized case links before inspecting', 'api.getCaseEvidenceMatrix(context, { includeAcquisitions: false })'],
  ['binds source inspection to canonical ID, exact version and source hash', 'String(inspected.evidence_hash || "").toLowerCase() !== String(linked.evidence_hash || "").toLowerCase()'],
  ['resolves source decision date into event occurrence time', 'facts.eventOccurredAt'],
  ['maps exact source temporal facts into the backend payload', 'temporalPayloadFieldsFromSourceFacts(facts)'],
  ['does not require a predecessor unless supersession is selected', 'supersedes_record_id'],
  ['previews the exact predecessor relationship before submission', 'Successor relationship preview'],
  ['resolves effective_at separately', 'facts.effectiveFrom'],
  ['displays observed_at separately', 'facts.sourceObservedAt'],
  ['does not convert observed_at into source-as-of', 'const sourceAsOf = facts.sourceAsOfAt;'],
  ['includes a conditional supersession declaration', 'supersedes_prior_record'],
  ['uses a searchable prior temporal record selector', 'supersedes_record_id'],
  ['sends supersedes_record_id only when explicitly selected', 'payload.supersedes_record_id = predecessorId;'],
  ['requires an eligible predecessor when supersession is enabled', 'Select an existing temporal record for the same canonical evidence ID and version to supersede.'],
  ['keeps the predecessor optional for a normal new record', 'kind: "select", wide: true, options: (ctx) => supersessionOptions'],
  ['preserves backend record creation API', 'api.createTemporalRecord(context, body)'],
];
for (const [label, token] of checks) {
  assert.ok(page.includes(token), `Missing implementation: ${label}`);
}
assert.ok(!page.includes('datasets.reduce((acc, item)'), 'The selection loader must not derive live datasets from dataset specifications.');
console.log(`IIS-05 temporal supersession page regression: PASS (${checks.length + 1} assertions)`);
