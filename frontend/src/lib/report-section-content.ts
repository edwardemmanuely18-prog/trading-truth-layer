/**
 * Character and word metrics for the four governed IIS report narrative sections.
 * Character counts use Unicode code points after trimming outer whitespace, matching
 * Python/Pydantic string-length semantics and the existing report-generation contract.
 */
export const REPORT_SECTION_MIN_CHARACTERS = 12;
export const REPORT_SECTION_MAX_CHARACTERS = 12_000;

export type ReportSectionContentStatus =
  | "empty"
  | "below_minimum"
  | "within_limit"
  | "over_limit";

export interface ReportSectionContentMetrics {
  wordCount: number;
  characterCount: number;
  charactersNeeded: number;
  charactersOverLimit: number;
  charactersRemaining: number;
  isValid: boolean;
  status: ReportSectionContentStatus;
}

function countWords(value: string): number {
  const normalized = value.trim();
  if (!normalized) return 0;
  // Count whitespace-delimited tokens consistently across supported browsers.
  return normalized.split(/\s+/u).filter(Boolean).length;
}

export function measureReportSectionContent(value: string): ReportSectionContentMetrics {
  const normalized = value.trim();
  const characterCount = Array.from(normalized).length;
  const status: ReportSectionContentStatus = normalized.length === 0
    ? "empty"
    : characterCount < REPORT_SECTION_MIN_CHARACTERS
      ? "below_minimum"
      : characterCount > REPORT_SECTION_MAX_CHARACTERS
        ? "over_limit"
        : "within_limit";

  return {
    wordCount: countWords(normalized),
    characterCount,
    charactersNeeded: Math.max(0, REPORT_SECTION_MIN_CHARACTERS - characterCount),
    charactersOverLimit: Math.max(0, characterCount - REPORT_SECTION_MAX_CHARACTERS),
    charactersRemaining: Math.max(0, REPORT_SECTION_MAX_CHARACTERS - characterCount),
    isValid: status === "within_limit",
    status,
  };
}
