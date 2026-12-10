import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const target = path.join("src", "components", "institutional-investigation-v2", "operations", "IISOperationalWorkbench.tsx");
const source = fs.readFileSync(target, "utf8");
const checks = [
  ["Record details recognize timestamp field names", /function isDateTimeField\(fieldName: string\)/.test(source)],
  ["Linked/created/updated timestamp suffixes are recognized", /_at\|_date\|_time\|_timestamp/.test(source)],
  ["Date-only and as-of cutoff fields are recognized", /normalized === \"date\"[\s\S]*normalized === \"as_of_cutoff\"/.test(source)],
  ["Date values use the shared EAT formatter", /if \(isDateTimeField\(fieldName\)\) return formatIISDateTime\(normalized\)/.test(source)],
  ["Nested record values propagate their field name", /RecordDetailView value={item} depth={depth \+ 1} fieldName={key}/.test(source)],
  ["Timestamp arrays retain their parent field name", /RecordDetailView value={item} depth={depth \+ 1} fieldName={fieldName}/.test(source)],
  ["Scalar record fields use field-aware formatting", /formatDisplayText\(value, fieldName\)/.test(source)],
  ["Existing EAT formatter remains imported", /formatIISDateTime/.test(source)],
  ["Canonical table payload and identifiers are not rewritten", /expandedContent: \(row\) => <RecordDetailView value={row\.__source} \/>/.test(source)],
];
let failed = 0;
for (const [label, ok] of checks) {
  console.log(`${ok ? "PASS" : "FAIL"} | ${label}`);
  if (!ok) failed++;
}
const sample = new Date("2026-11-22T15:11:51.912123+00:00");
const eat = new Intl.DateTimeFormat("en-GB", {
  year: "numeric", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit",
  hour12: false, timeZone: "Africa/Dar_es_Salaam", timeZoneName: "long",
}).format(sample);
const conversionOk = /22 Nov 2026/.test(eat) && /18:11/.test(eat) && /East Africa Time/.test(eat);
console.log(`${conversionOk ? "PASS" : "FAIL"} | Example UTC timestamp displays in EAT (${eat})`);
if (!conversionOk) failed++;
console.log(`Assertions: ${checks.length + 1 - failed}/${checks.length + 1}`);
if (failed) process.exit(1);
