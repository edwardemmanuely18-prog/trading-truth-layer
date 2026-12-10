import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const sourcePath = new URL('../src/components/institutional-investigation-v2/authority/AssessmentCriteriaWorkbench.tsx', import.meta.url);
const source = readFileSync(sourcePath, 'utf8');

const checks = [
  ['criteria history has an independent expanded/collapsed state', source.includes('const [historyExpanded, setHistoryExpanded] = useState(true)')],
  ['history section toggle is accessible', source.includes('aria-expanded={historyExpanded}') && source.includes('aria-controls="criteria-revision-history-list"')],
  ['history can be hidden and shown without dropping its revision count', source.includes('"Hide history" : "Show history"') && source.includes('{revisions.length} revision')],
  ['individual revision cards start collapsed unless explicitly expanded', source.includes('const isExpanded = expandedRevisionIds[revisionId] === true')],
  ['individual cards expose accessible expand/collapse controls', source.includes('aria-expanded={isExpanded}') && source.includes('aria-controls={revisionPanelId}')],
  ['revision details are conditionally rendered', source.includes('{isExpanded ? (') && source.includes('<div id={revisionPanelId}')],
  ['collapsed cards show a short rationale preview', source.includes('const rationalePreview = previewText(payload.rationale, 240)') && source.includes('{rationalePreview || "No rationale recorded"}')],
  ['collapsed cards preview up to three criteria statements', source.includes('const previewCriteria = details.slice(0, 3)') && source.includes('previewCriteria.map')],
  ['collapsed previews show the count of remaining criteria', source.includes('details.length - previewCriteria.length') && source.includes('more criterion')],
  ['collapsed cards expose current/historical binding state', source.includes('exactCurrentBinding ? "Current basis" : "Historical basis"')],
  ['collapsed cards expose integrity state', source.includes('integrityValid ? "Integrity verified" : "Integrity failed"')],
  ['review recommendation progress label is preserved', source.includes('"Recommending\\u2026" : "Recommend approval"')],
  ['return progress label is preserved', source.includes('"Returning\\u2026" : "Return to author"')],
  ['final approval progress label is preserved', source.includes('"Approving\\u2026" : "Approve revision"')],
  ['rejection progress label is preserved', source.includes('"Rejecting\\u2026" : "Reject revision"')],
  ['review and decision API contracts are preserved', ['decision: "RECOMMEND"', 'decision: "RETURN"', 'decision: "APPROVE"', 'decision: "REJECT"'].every((item) => source.includes(item))],
  ['revision digest and exact current binding checks are preserved', source.includes('revision.integrity_valid === true') && source.includes('textValue(revision.workplan_hash)') && source.includes('textValue(revision.question_record_hash)')],
  ['independent review and final decision history remain visible in expanded details', source.includes('Independent review') && source.includes('Final decision') && source.includes('{revision.review_decision ?') && source.includes('{revision.final_decision ?')],
  ['review and final decision rationale inputs remain available', source.includes('Independent review rationale (minimum 16 characters)') && source.includes('Final decision rationale (minimum 16 characters)')],
  ['all revision lifecycle controls remain inside the expanded revision details', source.includes('Submit for independent review') && source.includes('Recommend approval') && source.includes('Return to author') && source.includes('Approve revision') && source.includes('Reject revision')],
  ['expand-all and collapse-all controls are available when multiple revisions exist', source.includes('Expand all') && source.includes('Collapse all') && source.includes('setExpandedRevisionIds({})')],
];

for (const [label, ok] of checks) {
  assert.ok(ok, label);
  process.stdout.write(`PASS | ${label}\n`);
}
process.stdout.write(`Assessment Criteria revision history UI regression: PASS (${checks.length}/${checks.length})\n`);
