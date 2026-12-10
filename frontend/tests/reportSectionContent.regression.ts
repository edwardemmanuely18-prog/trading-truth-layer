import {
  measureReportSectionContent,
  REPORT_SECTION_MAX_CHARACTERS,
  REPORT_SECTION_MIN_CHARACTERS,
} from "../src/lib/report-section-content";

function assert(condition: boolean, message: string): void {
  if (!condition) throw new Error(message);
}

const empty = measureReportSectionContent("  \n\t ");
assert(empty.status === "empty", "Whitespace-only content must be empty after trimming.");
assert(empty.wordCount === 0 && empty.characterCount === 0, "Empty content must have zero words and characters.");
assert(!empty.isValid && empty.charactersNeeded === REPORT_SECTION_MIN_CHARACTERS, "Empty content must report the full minimum requirement.");

const below = measureReportSectionContent("Elevenchars");
assert(below.characterCount === 11 && below.status === "below_minimum", "Eleven characters must remain below the minimum.");
assert(below.charactersNeeded === 1 && !below.isValid, "Below-minimum content must report one required character.");

const exactMinimum = measureReportSectionContent("123456789012");
assert(exactMinimum.characterCount === 12 && exactMinimum.isValid, "Exactly twelve characters must be valid.");

const trimmed = measureReportSectionContent("  Alpha beta\nGamma  ");
assert(trimmed.characterCount === 16, "Character count must exclude leading and trailing whitespace but include internal whitespace.");
assert(trimmed.wordCount === 3, "Word count must recognize whitespace-separated words.");

const unicode = measureReportSectionContent("😀".repeat(12));
assert(unicode.characterCount === 12 && unicode.isValid, "Unicode code-point counting must match server string-length semantics.");

const exactMaximum = measureReportSectionContent("a".repeat(REPORT_SECTION_MAX_CHARACTERS));
assert(exactMaximum.characterCount === REPORT_SECTION_MAX_CHARACTERS && exactMaximum.isValid, "Exactly 12,000 characters must be valid.");
assert(exactMaximum.charactersRemaining === 0, "The maximum boundary must report no remaining characters.");

const overMaximum = measureReportSectionContent("a".repeat(REPORT_SECTION_MAX_CHARACTERS + 1));
assert(overMaximum.status === "over_limit" && overMaximum.charactersOverLimit === 1, "12,001 characters must report one character over the limit.");
assert(!overMaximum.isValid, "Over-limit content must be invalid.");

console.log("REPORT SECTION CONTENT REGRESSION PASSED");
