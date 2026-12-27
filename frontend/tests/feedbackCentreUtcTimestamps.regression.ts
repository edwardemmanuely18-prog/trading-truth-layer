import {
  formatFeedbackUtcDate,
  formatFeedbackUtcDateTime,
} from "../src/lib/feedback-centre-time";

function expectEqual(actual: string, expected: string, label: string): void {
  if (actual !== expected) {
    throw new Error(`${label}: expected "${expected}", received "${actual}"`);
  }
}

function expect(condition: boolean, label: string): void {
  if (!condition) throw new Error(label);
}

const utcInstant = "2026-12-27T19:36:41Z";
const sameInstantWithOffset = "2026-12-27T20:36:41+01:00";
const legacyTimestampWithoutZone = "2026-12-27T19:36:41";

const utcDisplay = formatFeedbackUtcDateTime(utcInstant);
expectEqual(formatFeedbackUtcDateTime(sameInstantWithOffset), utcDisplay, "explicit offsets represent the same instant");
expectEqual(formatFeedbackUtcDateTime(legacyTimestampWithoutZone), utcDisplay, "timezone-less API ISO datetime defaults to UTC");
expect(utcDisplay.endsWith(" UTC"), "date/time output must explicitly identify UTC");
expect(/(?:19:36:41|7:36:41 PM)/.test(utcDisplay), "date/time output must display the UTC wall-clock time");
expectEqual(
  formatFeedbackUtcDateTime("2026-12-27T19:36:41.123456Z"),
  formatFeedbackUtcDateTime("2026-12-27T19:36:41.123Z"),
  "sub-millisecond API precision is safely normalized",
);

const dateOnly = formatFeedbackUtcDate("2026-12-27");
expectEqual(
  dateOnly,
  formatFeedbackUtcDate("2026-12-27T00:00:00Z"),
  "date-only buckets represent midnight UTC",
);
expect(dateOnly.endsWith(" UTC"), "date-only output must explicitly identify UTC");

expectEqual(formatFeedbackUtcDateTime(null), "—", "null date/time fallback");
expectEqual(formatFeedbackUtcDateTime("not-a-date"), "—", "invalid date/time fallback");
expectEqual(formatFeedbackUtcDate(undefined), "—", "missing date fallback");

const dateObjectDisplay = formatFeedbackUtcDateTime(new Date(utcInstant));
expectEqual(dateObjectDisplay, utcDisplay, "Date objects are rendered as UTC instants");

console.log("Feedback Centre UTC timestamp regression: PASS");
