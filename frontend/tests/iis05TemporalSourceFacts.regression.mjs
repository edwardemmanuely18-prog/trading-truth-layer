import assert from 'node:assert/strict';
import {
  canonicalReferencesMatch,
  extractTemporalSourceFacts,
  matchingSupersessionCandidates,
  temporalPayloadFieldsFromSourceFacts,
} from '../src/components/institutional-investigation-v2/temporal/temporalSourceFacts.mjs';

const inspection = {
  canonical_evidence_id: 'CE-8AAA9D2224274CD2B4FAF53230C08FE0',
  workspace_id: 1,
  evidence_version: 1,
  evidence_hash: '8b4c4f267940af459161fdf8960500fd5f660b94d0ddb66760a3dd1ab6aef3e8',
  lifecycle: 'REGISTERED',
  metadata: {
    institutional_source_fields: {
      decision_id: 'MCC-IC-2026-093',
      decision_date: '2026-09-22T14:00:00Z',
      effective_at: '2026-11-22T07:13:00Z',
      observed_at: '2026-11-22T07:13:00Z',
      committee_name: 'Investment Committee',
      strategy_name: 'Meridian Crown Global Macro',
      decision_status: 'APPROVED_WITH_LIMITS',
    },
  },
};

const facts = extractTemporalSourceFacts(inspection);
assert.equal(facts.decisionId, 'MCC-IC-2026-093');
assert.equal(facts.eventOccurredAt, '2026-09-22T14:00:00Z');
assert.equal(facts.effectiveFrom, '2026-11-22T07:13:00Z');
assert.equal(facts.sourceObservedAt, '2026-11-22T07:13:00Z');
assert.equal(facts.sourceAsOfAt, undefined, 'observed_at must not be substituted for source_as_of_at');
assert.equal(facts.sourceTimezone, 'UTC');
assert.equal(facts.eventTimePrecision, 'EXACT');
assert.equal(facts.decisionStatus, 'APPROVED_WITH_LIMITS');
assert.equal(facts.committeeName, 'Investment Committee');
assert.equal(facts.strategyName, 'Meridian Crown Global Macro');
assert.equal(facts.hasSourceTemporalFacts, true);

const sourcePayloadFields = temporalPayloadFieldsFromSourceFacts(facts);
assert.equal(sourcePayloadFields.event_occurred_at, "2026-09-22T14:00:00Z");
assert.equal(sourcePayloadFields.effective_from, "2026-11-22T07:13:00Z");
assert.equal(sourcePayloadFields.source_published_at, undefined);
assert.equal(sourcePayloadFields.source_as_of_at, undefined, "observed_at must never populate source_as_of_at");
assert.equal(sourcePayloadFields.source_observed_at, undefined, "source observation is displayed separately and never submitted as a substitute temporal field");
assert.equal(sourcePayloadFields.acquired_at, undefined);

const reference = {
  domain: 'EVIDENCE_REGISTRY',
  object_type: 'INSTITUTIONAL_SOURCE_RECORD',
  canonical_id: inspection.canonical_evidence_id,
  version: '1',
};
const sameSource = (id, extra = {}) => ({
  temporal_record_id: id,
  canonical_reference_json: { ...reference },
  ...extra,
});
const unrelated = sameSource('iis-temporal:other', {
  canonical_reference_json: { ...reference, canonical_id: 'CE-OTHER' },
});
const wrongVersion = sameSource('iis-temporal:wrong-version', {
  canonical_reference_json: { ...reference, version: '2' },
});
const original = sameSource('iis-temporal:original');
const successor = sameSource('iis-temporal:successor', { supersedes_record_id: original.temporal_record_id });
const eligible = matchingSupersessionCandidates(
  [original, sameSource('iis-temporal:intermediate'), successor, unrelated, wrongVersion],
  reference,
).map((record) => record.temporal_record_id);
assert.deepEqual(eligible.sort(), ['iis-temporal:intermediate', 'iis-temporal:successor']);
assert.equal(canonicalReferencesMatch(reference, { ...reference, version: 1 }), true);
assert.equal(canonicalReferencesMatch(reference, { ...reference, version: '2' }), false);

const malformed = extractTemporalSourceFacts({ metadata: { institutional_source_fields: {
  decision_date: '2026-09-22T14:00:00',
  effective_at: 'not-a-timestamp',
  observed_at: '2026-11-22T07:13:00Z',
} } });
assert.equal(malformed.eventOccurredAt, undefined, 'naive source timestamp must not be treated as an exact instant');
assert.equal(malformed.effectiveFrom, undefined, 'malformed effective timestamp must be rejected');
assert.equal(malformed.sourceObservedAt, '2026-11-22T07:13:00Z');
assert.equal(malformed.hasSourceTemporalFacts, true);

console.log('IIS-05 temporal source fact and supersession regression: PASS (28 assertions)');
