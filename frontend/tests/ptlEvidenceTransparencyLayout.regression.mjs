import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const componentPath = path.resolve(here, '../src/components/public-trust-layer/EvidenceTransparencyProvenanceWorkspace.tsx');
const source = fs.readFileSync(componentPath, 'utf8');
let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

// Independently scrollable claim-version list with a pinned status row.
check(source.includes('aria-label="Eligible claim versions list"'), 'Claim list is an accessible named region.');
check(source.includes('xl:max-h-[calc(200vh-44rem)] xl:overflow-y-auto'), 'Claim-list maximum height is exactly doubled on wide layouts.');
check(source.includes('sticky top-0 z-10 flex justify-between'), 'Claim list status remains sticky while scrolling.');

// Evidence type chips and provenance cards are bounded separately.
check(source.includes('min-h-[18rem] max-h-72 overflow-y-auto overscroll-contain'), 'Evidence-type collection has a doubled minimum and maximum height.');
check(source.includes('aria-label="Observed evidence types"'), 'Evidence-type scroll region has an accessible name.');
check(source.includes('max-h-[140vh] min-h-[440px] space-y-3 overflow-y-auto'), 'Evidence provenance register has an independent scroll region with doubled height bounds.');
check(source.includes('aria-label="Evidence provenance and integrity records"'), 'Evidence register scroll region has an accessible name.');
check(source.includes('sticky top-0 z-10 -mx-1 -mt-1 flex items-center justify-between'), 'Evidence register heading remains sticky inside its scroll region.');

// Native disclosure elements provide keyboard-accessible expand/collapse.
check((source.match(/<details\b/g) ?? []).length >= 2, 'Sections and individual records use native disclosure elements.');
check((source.match(/<summary\b/g) ?? []).length >= 2, 'Disclosure elements have native summaries.');
check(source.includes('collapsible') && source.includes('defaultOpen={false}'), 'Secondary sections are collapsed by default.');
check(source.includes('details withheld until expanded'), 'Evidence register summary explains its collapsed detail.');
check(source.includes('Evidence record {index + 1}'), 'Each record keeps its stable ordinal identity in the summary.');

// Preserve source and disclosure semantics while changing layout only.
for (const text of [
  'Source attribution',
  'Acquisition and lineage',
  'Integrity and version',
  'Registry lifecycle:',
  'Provenance received:',
  'Source observed:',
  'do not establish truth, completeness or issuer authenticity',
  'Level 2 authorized evidence inspection',
  'This is a workspace-internal Level 1 summary preview only.',
  'does not establish that evidence is absent',
]) {
  check(source.includes(text), `Preserves disclosure content: ${text}`);
}

console.log(`PTL-03 evidence transparency layout regression: PASS (${assertions} assertions)`);
