import assert from "node:assert/strict";
import {
  formatFeedbackUtcDate,
  formatFeedbackUtcDateTime,
} from "../src/lib/feedback-centre-time";

const utc = formatFeedbackUtcDateTime("2026-12-27T12:00:00Z");
const sameInstantWithOffset = formatFeedbackUtcDateTime("2026-12-27T13:00:00+01:00");
const sameInstantWithoutOffset = formatFeedbackUtcDateTime("2026-12-27T12:00:00");

assert.equal(utc, sameInstantWithOffset, "equivalent ISO offsets must display the same UTC instant");
assert.equal(utc, sameInstantWithoutOffset, "timezone-less API ISO datetimes must be interpreted as UTC");
assert.ok(utc.endsWith(" UTC"), "date-time labels must display an explicit UTC suffix");

const dateOnly = formatFeedbackUtcDate("2026-12-27");
assert.ok(dateOnly.endsWith(" UTC"), "date-only trend buckets must display an explicit UTC suffix");
assert.notEqual(dateOnly, "—");

assert.equal(formatFeedbackUtcDateTime(null), "—");
assert.equal(formatFeedbackUtcDateTime("not-a-timestamp"), "—");
assert.equal(formatFeedbackUtcDate(undefined), "—");

console.log("Feedback Centre UTC timestamp regression: PASS");
