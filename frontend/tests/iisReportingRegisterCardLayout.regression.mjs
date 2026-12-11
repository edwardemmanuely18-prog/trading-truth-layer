import assert from 'node:assert/strict';
import fs from 'node:fs';

const sourcePath = process.argv[2];
assert.ok(sourcePath, 'Pass the staged or installed ReportingClosureWorkbench.tsx path');
const source = fs.readFileSync(sourcePath, 'utf8');
let assertions = 0;
function check(label, condition) {
  assert.ok(condition, label);
  assertions += 1;
  process.stdout.write(`PASS | ${label}\n`);
}

check('A dedicated record-list renderer is used for non-readiness registers', source.includes('function RegisterRecordList('));
check('Report records render from the normalized report collection', source.includes('renderValue={() => <RegisterRecordList rows={reports} recordLabel="Report" />}'));
check('Distribution records render from the normalized distribution collection', source.includes('renderValue={() => <RegisterRecordList rows={distributions} recordLabel="Distribution request" />}'));
check('Closure and reopening events render from normalized lifecycle rows', source.includes('renderValue={() => <RegisterRecordList rows={lifecycleRows} recordLabel="Lifecycle event" />}'));
check('Final case snapshots render from normalized snapshot rows', source.includes('renderValue={() => <RegisterRecordList rows={snapshots} recordLabel="Final case snapshot" />}'));
check('Every register record uses a full-width, min-width-safe article container', source.includes('className="w-full min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-sm"'));
check('The record list itself spans the full register width', source.includes('return <div className="w-full min-w-0 space-y-3">'));
check('Record metadata uses a balanced responsive grid across the full card', source.includes('grid w-full min-w-0 gap-x-5 gap-y-2') && source.includes('md:grid-cols-2 xl:grid-cols-3'));
check('Canonical uppercase enum tokens are formatted for display only', source.includes('function formatDisplayValue(') && source.includes('canonicalToken && (raw.includes("_") || enumField) ? formatLabel(raw) : raw'));
check('Status and event fields use human-readable display labels', source.includes('formatDisplayValue(status, statusKey)'));
check('Nested values inherit their source field name for enum display formatting', source.includes('fieldName={key}') && source.includes('formatDisplayValue(value, fieldName)'));
check('Record identifiers and hash-like values remain visible and safely wrapped', source.includes('break-all font-mono text-[10px]') && source.includes('break-words'));
check('Register summary fields are not duplicated in the record detail grid', source.includes('omitKeys={omitted}') && source.includes('omitKeys.includes(key)'));
check('The five register panels retain the existing dedicated closure-readiness renderer', source.includes('renderValue={(value) => <ClosureReadinessView value={value} />}'));
check('Register loading, error, empty-state and refresh handling remain in RegisterPanel', source.includes('Loading authorized case records…') && source.includes('Refresh register') && source.includes('count === 0 ?') && source.includes('role="alert"'));
check('UI formatting preserves canonical row objects and renders them without cloning or rewriting', source.includes('<ValueView value={row} depth={0} omitKeys={omitted} />') && !source.includes('row.status =') && !source.includes('row.report_type ='));

process.stdout.write(`Reporting register card layout regression: PASS (${assertions}/${assertions})\n`);
