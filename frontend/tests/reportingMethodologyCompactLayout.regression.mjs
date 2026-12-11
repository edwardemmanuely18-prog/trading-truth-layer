import fs from 'node:fs';
import assert from 'node:assert/strict';

const sourcePath = process.argv[2];
assert.ok(sourcePath, 'Pass the staged or installed ReportingClosureWorkbench.tsx path');
const source = fs.readFileSync(sourcePath, 'utf8');
let assertions = 0;
function check(label, condition) {
  assert.ok(condition, label);
  assertions += 1;
  process.stdout.write(`PASS | ${label}\n`);
}

const methodologyStart = source.indexOf('<h4 className="text-xs font-semibold text-slate-900">Methodology');
const methodologyEnd = source.indexOf('<h4 className="text-xs font-semibold text-slate-900">Report content', methodologyStart);
assert.ok(methodologyStart >= 0 && methodologyEnd > methodologyStart, 'Methodology rendering section boundaries must resolve');
const methodology = source.slice(methodologyStart, methodologyEnd);

check('Methodology categories use a compact single-column stack instead of equal-height four-column cards', methodology.includes('className="space-y-2"') && !methodology.includes('xl:grid-cols-4'));
check('All four governed methodology categories remain present', ['Assessment criteria', 'Assumptions', 'Exclusions', 'Limitations'].every((label) => methodology.includes(`"${label}"`)));
check('Each category uses a native collapsed details panel', methodology.includes('<details key={title}') && methodology.includes('<summary') && !methodology.includes('open={'));
check('Accordion summaries use valid phrasing-content previews rather than nested block lists or paragraphs', ![...methodology.matchAll(/<summary[^>]*>([\s\S]*?)<\/summary>/g)].some((match) => /<(?:div|ul|ol|p|li)\b/.test(match[1])));
check('Category preview is capped at two items without truncating the underlying source array', methodology.includes('const previewItems = items.slice(0, 2)') && methodology.includes('items.map('));
check('Preview text extracts the criterion statement before long metadata sections', methodology.includes('Evaluation method|Acceptance condition|Failure condition|Evidence requirements'));
check('Assessment criteria have individually expandable detail records', methodology.includes('title === "Assessment criteria"') && methodology.includes('<details key={`${title}-${index}`}') && methodology.includes('View full criterion'));
check('Expanded criterion view retains the complete original criterion narrative', methodology.includes('<p className="whitespace-pre-wrap break-words border-t border-slate-100 p-3 text-[11px] leading-5 text-slate-700">{item}</p>'));
check('Assumptions, exclusions and limitations retain their complete source values when expanded', methodology.includes('items.map((item, index) => <li key={`${title}-${index}`}'));
check('Empty methodology categories retain explicit empty-state copy', methodology.includes('No approved {title.toLowerCase()} recorded.'));
check('Preview count reports additional items without deleting or mutating methodology data', methodology.includes('items.length - previewItems.length') && methodology.includes('items.length}'));
check('Approved method description remains read-only and fully rendered', methodology.includes('{methodologyNarrative.description || "The current approved procedure method is not available."}') && methodology.includes('whitespace-pre-wrap'));
check('Exact approved procedure and scope/workplan summary remain visible', methodology.includes('Approved procedure') && methodology.includes('Linked approved scope records') && methodology.includes('currentScopeVersion'));
check('The methodology validity badge retains resolving, resolved and incomplete states', methodology.includes('approvedRequestWorkpaperLoading ? "Resolving source..." : methodologyNarrative.valid ? "Source resolved" : "Source incomplete"'));
check('Real methodology blockers remain visible and continue to block report generation', methodology.includes('!methodologyNarrative.valid') && source.includes('!reportSourceReady || !methodologyNarrative.valid'));
check('Methodology issue list remains visible when validation has completed', methodology.includes('methodologyNarrative.issues.map'));
check('Approved Derived Artifact generation remains blocked when its selected request provenance is invalid', source.includes('(Boolean(selectedDerivedRequest) && !approvedDerivedValidation.valid)'));
check('Methodology arrays remain wired to their original derived narrative values', ['methodologyNarrative.criteria', 'methodologyNarrative.assumptions', 'methodologyNarrative.exclusions', 'methodologyNarrative.limitations'].every((value) => methodology.includes(value)));

process.stdout.write(`Reporting methodology compact-layout regression: PASS\nAssertions: ${assertions}\nScope: methodology rendering and preservation of existing validation/source gates.\n`);
