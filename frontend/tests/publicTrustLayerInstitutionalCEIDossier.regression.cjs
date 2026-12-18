const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');

const root = path.resolve(__dirname, '..');
const componentPath = path.join(root, 'src/components/public-trust-layer/InstitutionalClaimsRepresentations.tsx');
const source = fs.readFileSync(componentPath, 'utf8');

// The institutional profile is a concise, full-width register of source-returned CEI records.
assert.match(source, /function CompactCEISummary/, 'The exact-version CEI summary must remain present.');
assert.match(source, /function CEICollection/, 'Each CEI collection must render in a bounded title-and-summary register.');
assert.match(source, /function CEIItemRow/, 'Source records must be contained in their own responsive rows.');
assert.match(source, /section\.items_truncated === true \|\| total > items\.length/, 'Truncation must be detected explicitly.');
assert.match(source, /\$\{data\.items\.length\} of \$\{data\.total\} returned/, 'Truncated collections must show returned versus total counts.');

for (const title of [
  'Assessment and requirement coverage',
  'Decision intelligence',
  'Findings and supporting evidence',
  'Evidence quality',
  'Limitations, controls and observed risks',
  'Continuous assurance',
  'Revalidation, follow-up and source history',
  'Requirement posture',
  'Key findings',
  'Supporting findings',
  'Weaknesses and limitations',
  'Observed controls',
  'Observed risks',
  'Revalidation impacts',
  'Follow-up actions',
  'Configured reassessment triggers',
  'Trust drivers',
  'Evidence timeline',
  'Relationship dependency context',
]) {
  assert.ok(source.includes(title), `Missing CEI section or collection: ${title}`);
}

// Generic source collection titles must be replaced with non-invented descriptive labels
// derived from source display summaries or a neutral sequence label.
assert.match(source, /Identity evidence limitation/, 'Generic weakness titles must be disambiguated from their source summary.');
assert.match(source, /if \(kind === "control"\) \{[\s\S]*?summary\.split/, 'Observed-control titles must be derived from their source summary prefix.');
assert.match(source, /Follow-up action \$\{index \+ 1\}/, 'Generic follow-up titles must use neutral sequence labels.');
assert.match(source, /Configured reassessment condition:/, 'Trigger labels must be derived from configured source conditions.');

// Complete lists are shown only when returned; incomplete projections remain explicitly bounded.
assert.match(source, /data\.items\.map/, 'Every returned source record must be rendered.');
assert.match(source, /data\.emptyExplanation \|\| emptyMessage/, 'Empty collections must retain their source explanation or a qualified fallback.');
assert.match(source, /evidence_timeline/, 'The returned evidence timeline must remain represented.');
assert.match(source, /No qualifying adverse signal met the current evidence and classification threshold/, 'Zero risks must not be represented as absence of risk.');
assert.match(source, /not a finding that trust is absent/i, 'No qualifying trust drivers must not be presented as absence of trust.');
assert.match(source, /does not assert that the condition occurred/i, 'Configured triggers must not be presented as observed events.');
assert.match(source, /not verified relationships/i, 'Unresolved relationship candidates must not be promoted to verified relationships.');
assert.match(source, /Chronological proximity alone does not establish causation|timeline order does not establish causation/i, 'Evidence timeline must not imply causation.');

// Avoid duplicated executive metrics and the former false zero-review-candidates display.
assert.match(source, /function CEISummaryPreview[\s\S]*?return \([\s\S]*?decision_summary/, 'The loading preview must be summary-only.');
assert.doesNotMatch(source.match(/function CEISummaryPreview[\s\S]*?\n\}/)?.[0] ?? '', /SummaryMetric|Review candidates/, 'Loading preview must not duplicate metrics or show the misleading review-candidate count.');
assert.match(source, /ceiCurrent && cei && !ceiDetail \? <CEISummaryPreview/, 'The summary preview must disappear after exact-version detail is loaded.');
assert.match(source, /Follow-up actions.*?collection=\{followUps\}/s, 'The actual returned follow-up actions must be listed, rather than inferred from a compact count.');

// Presentation and card containment.
assert.match(source, /min-w-0 w-full max-w-full overflow-hidden/, 'CEI sections must be full-width and overflow-contained.');
assert.match(source, /grid min-w-0 w-full max-w-full grid-cols-1 gap-2/, 'CEI records must use a bounded single-column register.');
assert.match(source, /\[overflow-wrap:anywhere\]/, 'Long source text must wrap without escaping its card.');
assert.match(source, /Intl\.DateTimeFormat/, 'Timestamps must be human-readable local date/time values.');
assert.doesNotMatch(source, /schema_version|engine_version/, 'CEI schema and engine versions must not be surfaced in the institutional profile.');
assert.doesNotMatch(source, /snapshot_revision_id|composite_snapshot_id|source_event_time\s*\}\s*\}/, 'Raw snapshot identifiers and raw event timestamps must not be rendered.');
assert.doesNotMatch(source, /<table|Detailed relationship graph|Raw graph nodes/, 'Full evidence tables and the detailed graph must remain in canonical detail views.');

// Exact canonical identity, hash and audience boundaries remain untouched.
assert.match(source, /nestedClaimId !== undefined && rootClaimId !== undefined && nestedClaimId !== rootClaimId/, 'Conflicting nested/root claim identities must be rejected.');
assert.match(source, /resolvedClaimId !== claim\.claim_id \|\| resolvedVersion !== claim\.version_number/, 'Exact claim and version guards must remain enforced.');
assert.match(source, /detail\.workspace_id !== workspaceId/, 'Exact workspace guard must remain enforced.');
assert.match(source, /returnedHash !== expectedHash/, 'Exact source claim hash guard must remain enforced.');
assert.match(source, /isLockedPublic\(claim\)/, 'Detailed CEI retrieval must remain limited to LOCKED/PUBLIC versions.');
assert.match(source, /DRAFT \/ PRIVATE claim versions remain internal/, 'DRAFT/PRIVATE versions must remain internal.');
assert.match(source, /TVS verification record/, 'TVS must remain a separate canonical authority.');
assert.match(source, /Open exact claim version in Claim Operations/, 'Exact-version Claim Operations drill-through must remain available.');
assert.match(source, /Open PTL-02 Claims &amp; Verification/, 'PTL-02 drill-through must remain available.');

console.log('PTL institutional CEI findings-register regression: PASS');
console.log('All returned CEI records are presented by title and concise source summary, with truncation disclosed.');
console.log('Four CEI sections, empty-state qualifications, card containment and human-readable timestamps are preserved.');
console.log('Exact workspace/claim/version/hash guards, DRAFT/PRIVATE separation, TVS boundary and canonical drill-throughs remain enforced.');
