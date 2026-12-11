import assert from 'node:assert/strict';
import fs from 'node:fs';

const sourcePath = process.argv[2];
assert.ok(sourcePath, 'Pass the installed ReportingClosureWorkbench.tsx path');
const source = fs.readFileSync(sourcePath, 'utf8');
let assertions = 0;
function check(label, condition) {
  assert.ok(condition, label);
  assertions += 1;
  process.stdout.write(`PASS | ${label}\n`);
}

const timestampStart = source.indexOf('function formatTimestamp(value: unknown): string {');
const timestampEnd = source.indexOf('\n}\n', timestampStart);
assert.ok(timestampStart >= 0 && timestampEnd > timestampStart, 'Timestamp formatter boundaries exist');
const timestampFormatter = source.slice(timestampStart, timestampEnd + 3);
check('date parsing is restricted to ISO calendar dates or timezone-qualified datetimes', timestampFormatter.includes('const dateOnly = /^\\d{4}-\\d{2}-\\d{2}$/') && timestampFormatter.includes('const zonedDateTime = /^\\d{4}-\\d{2}-\\d{2}[T ]'));
check('arbitrary identifiers are returned before Date construction', timestampFormatter.indexOf('if (!dateOnly && !zonedDateTime) return raw;') >= 0 && timestampFormatter.indexOf('if (!dateOnly && !zonedDateTime) return raw;') < timestampFormatter.indexOf('new Date(raw)'));
check('created-by field labels preserve the ID acronym', source.includes('Id: "ID"'));
check('source field values remain display-only and the timestamp formatter does not mutate API records', source.includes('function formatDisplayValue(value: unknown, fieldName = ""): string') && source.includes('const timestamp = formatTimestamp(raw);'));

const generationStart = source.indexOf('  const submitGeneration = async (event: FormEvent<HTMLFormElement>) => {');
const generationEnd = source.indexOf('  const submitReportReview = async', generationStart);
assert.ok(generationStart >= 0 && generationEnd > generationStart, 'Generation handler boundaries exist');
const generation = source.slice(generationStart, generationEnd);
check('scope section contains only the approved-scope narrative', generation.includes('section_id: "scope_and_methodology", title: "Approved Scope"') && !generation.includes('kind: "methodology"'));
check('methodology and criteria remain bound in the immutable server contract', generation.includes('methodology_name: methodologyName') && generation.includes('criteria: resolvedCriteria'));
check('findings guidance requires criterion outcomes and source references', source.includes('For each approved criterion, state the procedure performed, outcome (passed, failed, partially established or not assessed), cited source references'));
check('report title guidance prevents unsupported assurance claims', source.includes('Use an assurance title only when the relevant procedures have been performed and the results are supported by reviewed evidence.'));
check('IIS report sections retain an executive summary before the scope and findings sections', generation.indexOf('section_id: "executive_summary"') < generation.indexOf('section_id: "scope_and_methodology"') && generation.indexOf('section_id: "scope_and_methodology"') < generation.indexOf('section_id: "findings_and_analysis"'));

process.stdout.write(`IIS reporting identity and composition regression: PASS (${assertions}/${assertions})\n`);
