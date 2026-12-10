import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const sourcePath = process.argv[2]
  ? path.resolve(process.argv[2])
  : path.resolve(process.cwd(), 'src/components/institutional-investigation-v2/reporting/ReportingClosureWorkbench.tsx');
const source = fs.readFileSync(sourcePath, 'utf8');
let assertions = 0;
function check(description, condition) {
  assertions += 1;
  assert.ok(condition, description);
  process.stdout.write(`PASS | ${description}\n`);
}

const loadingExpressionStart = source.indexOf('const approvedRequestWorkpaperId = firstText(selectedDerivedRequest, ["methodology_source_workpaper_id"]);');
const loadingExpressionEnd = source.indexOf('const methodologyNarrative = useMemo(() => {', loadingExpressionStart);
check('Request selection resolves the exact workpaper ID pinned by that request', loadingExpressionStart >= 0 && loadingExpressionEnd > loadingExpressionStart);
check('Loading remains active while the workpaper selector has not yet synchronized to the pinned ID', /workpaperId\s*!==\s*approvedRequestWorkpaperId/.test(source.slice(loadingExpressionStart, loadingExpressionEnd)));
check('Loading remains active while the full-workpaper request is in flight', /workpaperLoading/.test(source.slice(loadingExpressionStart, loadingExpressionEnd)));
check('A stale or different workpaper record cannot satisfy the selected request loading gate', /firstText\(selectedWorkpaper,\s*\["workpaper_id"\]\)\s*!==\s*approvedRequestWorkpaperId/.test(source.slice(loadingExpressionStart, loadingExpressionEnd)));

const methodologyStart = source.indexOf('const methodologyNarrative = useMemo(() => {');
const methodologyWorkpaperRead = source.indexOf('const workpaper = selectedWorkpaper;', methodologyStart);
check('Methodology returns a resolving state before interpreting an unloaded workpaper as incomplete', methodologyStart >= 0 && source.indexOf('if (approvedRequestWorkpaperLoading)', methodologyStart) >= methodologyStart && source.indexOf('if (approvedRequestWorkpaperLoading)', methodologyStart) < methodologyWorkpaperRead);
check('The methodology resolver suppresses transient issue messages while the request-pinned workpaper loads', /if \(approvedRequestWorkpaperLoading\)[\s\S]{0,450}issues:\s*\[\]/.test(source.slice(methodologyStart, methodologyWorkpaperRead + 50)));
check('Methodology memo re-evaluates when request-pinned workpaper loading changes', /planning\.assessment_criteria_available, currentScopeId, approvedProcedure, approvedRequestWorkpaperLoading\]\)/.test(source));

const validationStart = source.indexOf('const approvedDerivedValidation = useMemo(() => {');
const validationIssuesStart = source.indexOf('const issues: string[] = [];', validationStart);
check('Derived-request provenance validation waits instead of producing transient blockers during loading', validationStart >= 0 && source.indexOf('if (approvedRequestWorkpaperLoading)', validationStart) > validationStart && source.indexOf('if (approvedRequestWorkpaperLoading)', validationStart) < validationIssuesStart);
check('Derived-request validator re-evaluates when the pinned workpaper loading state changes', /generationSourceReferences, approvedRequestWorkpaperLoading\]\)/.test(source));

check('The provenance panel exposes an accessible live loading status', source.includes('role="status"') && source.includes('aria-live="polite"') && source.includes('aria-busy="true"'));
check('The provenance loader describes resolving the exact request-pinned workpaper', source.includes('Loading the exact request-pinned workpaper and verifying its source provenance...'));
check('Methodology status displays Resolving source instead of Source incomplete while loading', /approvedRequestWorkpaperLoading\s*\?\s*"Resolving source\.\.\."\s*:\s*methodologyNarrative\.valid/.test(source));
check('Genuine provenance failures remain visible after the selected workpaper has finished loading', source.includes('The exact reviewed workpaper has not loaded.') && source.includes('The workpaper hash does not match the approved request snapshot.') && source.includes('The exact methodology procedure is not present'));
check('The report-generation gate remains closed until the selected request provenance is valid', source.includes('const reportSourceReady = sourceManifestComplete && (!selectedDerivedRequest || approvedDerivedValidation.valid)'));
check('The asynchronous workpaper fetch still ignores stale responses after request changes', source.includes('if (!active) return;') && source.includes('return () => { active = false; };'));

process.stdout.write(`Reporting & Closure approved-request loading regression: PASS (${assertions}/${assertions})\n`);
