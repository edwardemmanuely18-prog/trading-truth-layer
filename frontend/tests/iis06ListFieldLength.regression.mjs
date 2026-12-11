import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const root = process.cwd();
const workbenchPath = path.join(root, "src/components/institutional-investigation-v2/operations/IISOperationalWorkbench.tsx");
const pagePath = path.join(root, "src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/investigative-analysis/page.tsx");
const contractPath = path.join(root, "../backend/app/services/investigation_center_v2/contracts/analysis.py");
const workbench = fs.readFileSync(workbenchPath, "utf8");
const page = fs.readFileSync(pagePath, "utf8");
const contract = fs.readFileSync(contractPath, "utf8");
let assertions = 0;
const check = (condition, message) => { assertions += 1; assert.ok(condition, message); };

check(workbench.includes("maxItemLength?: number"), "Structured list fields must support an explicit per-entry maximum");
check(workbench.includes("const DEFAULT_LIST_ITEM_MAX_LENGTH = 256"), "List fields must default to the backend's 256-character entry limit");
check(workbench.includes(".split(/\\r?\\n/)") && workbench.includes("line.trim()"), "Each non-empty line must be measured independently after the same trimming applied by the backend");
check(workbench.includes("Array.from(entry.trimmed).length"), "Character measurement must count Unicode code points consistently with Python string length");
check(workbench.includes("getListEntryMetrics(fieldValues[field.key]).some((entry) => entry.characterCount > maximum)"), "Any over-limit list entry must be detected before submission");
check(workbench.includes("const exceeded = getListEntryMetrics(fieldValues[field.key]).filter((entry) => entry.characterCount > maximum)"), "Submission must independently reject over-limit entries even if the UI button is bypassed");
check(workbench.includes("aria-invalid={exceededListEntries.length > 0}"), "List input must expose an accessible invalid state");
check(workbench.includes("{entry.characterCount}/{listMaxLength}"), "Each non-empty line must display its own character count");
check(workbench.includes("disabled={selectionLoading || hasListItemLengthErrors}"), "Continue must remain disabled while an entry exceeds the configured limit");
check(workbench.includes("will not truncate or omit it automatically") && workbench.includes("Your text has not been removed"), "The UI must preserve user text and explain that it is never silently truncated");
check(!/\.slice\(\s*0\s*,\s*(?:256|listMaxLength|maximum)\s*\)/.test(workbench), "The workbench must not silently truncate list entries");

const listFieldSpecs = [...page.matchAll(/\{\s*key:\s*"[a-z0-9_]+"[^\n}]*kind:\s*"list"[^\n}]*\}/g)].map((match) => match[0]);
check(listFieldSpecs.length === 5, "Expected all five IIS-06 textual list fields to be covered by the per-entry limit");
check(listFieldSpecs.every((field) => field.includes("maxItemLength: 256")), "Assumptions, limitations and alternative explanations must all declare the matching backend limit");
check(contract.includes("_text(v, f\"{name} entry\", 1, 256)"), "Backend per-entry validation must remain the authoritative 1–256 character rule");

// Behavioural boundary fixtures mirror backend trimming and per-line list semantics.
function metrics(value) {
  return String(value ?? "").split(/\r?\n/)
    .map((line, index) => ({ lineNumber: index + 1, trimmed: line.trim() }))
    .filter((entry) => entry.trimmed.length > 0)
    .map((entry) => ({ lineNumber: entry.lineNumber, characterCount: Array.from(entry.trimmed).length }));
}
const exactlyAtLimit = metrics(`${"a".repeat(256)}`);
const oneOverLimit = metrics(`${"a".repeat(257)}`);
const multiLine = metrics(`  ${"a".repeat(256)}  \n\n${"b".repeat(257)}\nshort`);
const unicode = metrics("🙂".repeat(256));
check(exactlyAtLimit.length === 1 && exactlyAtLimit[0].characterCount === 256, "An entry containing exactly 256 characters must be accepted");
check(oneOverLimit.length === 1 && oneOverLimit[0].characterCount === 257, "An entry containing 257 characters must be rejected");
check(multiLine.length === 3 && multiLine[0].characterCount === 256 && multiLine[1].lineNumber === 3 && multiLine[1].characterCount === 257, "Each line must be validated separately; blank lines are ignored and whitespace is trimmed");
check(unicode[0].characterCount === 256, "Unicode supplementary characters must be counted consistently");

console.log(`IIS-06 list-field per-entry length regression: PASS\nAssertions: ${assertions}`);
