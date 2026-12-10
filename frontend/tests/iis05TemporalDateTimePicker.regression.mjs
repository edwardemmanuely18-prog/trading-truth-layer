import assert from "node:assert/strict";
import { browserIanaTimeZone, localPickerDateTimeToUtcIso } from "../src/components/institutional-investigation-v2/temporal/temporalDateTime.mjs";

process.env.TZ = "Africa/Dar_es_Salaam";

assert.equal(
  localPickerDateTimeToUtcIso("2026-12-07T10:30"),
  "2026-12-07T07:30:00.000Z",
  "Local picker selection must become the correct explicit UTC instant",
);
assert.equal(localPickerDateTimeToUtcIso(""), undefined, "Empty optional event time is omitted");
assert.throws(
  () => localPickerDateTimeToUtcIso("2026-12-07 10:30"),
  /calendar\/time picker/,
  "Free-form timestamp strings are rejected",
);
assert.throws(
  () => localPickerDateTimeToUtcIso("2026-02-31T10:30"),
  /not valid/,
  "Impossible calendar dates are rejected",
);
assert.equal(browserIanaTimeZone(), "Africa/Dar_es_Salaam", "IANA browser timezone is resolved automatically");

console.log("IIS temporal date-time picker regression: PASS (5 assertions)");
