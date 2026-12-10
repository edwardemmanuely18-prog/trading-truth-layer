import {
  formatPublicDateValue,
  normalizePublicLabelSource,
  resolveRegionalTimePreferences,
} from "../src/lib/ptl-public-display";

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

function test(name: string, run: () => void): void {
  run();
  console.log(`PASS ${name}`);
}

test("standalone public route receives explicit UTC preferences", () => {
  const result = resolveRegionalTimePreferences(null);
  assert(result.timezone === "UTC", "public timezone must default to UTC");
  assert(result.locale === "en-US", "public locale must be deterministic");
  assert(result.dateFormat === "YYYY-MM-DD", "public date format must be deterministic");
});

test("workspace preferences remain authoritative when provider exists", () => {
  const result = resolveRegionalTimePreferences({
    timezone: "Africa/Dar_es_Salaam",
    locale: "sw-TZ",
    dateFormat: "DD/MM/YYYY",
  }, "Europe/London");
  assert(result.timezone === "Africa/Dar_es_Salaam", "workspace timezone must win");
  assert(result.locale === "sw-TZ", "workspace locale must win");
  assert(result.dateFormat === "DD/MM/YYYY", "workspace date format must win");
});

test("explicit fallback timezone is used when workspace context is absent", () => {
  const result = resolveRegionalTimePreferences(undefined, "Europe/London");
  assert(result.timezone === "Europe/London", "explicit route timezone fallback must be used");
});

test("missing and invalid date inputs never leak raw source values", () => {
  assert(formatPublicDateValue(null) === "Not supplied", "null must be labeled not supplied");
  assert(formatPublicDateValue("not-a-date") === "Date unavailable", "invalid source must not be echoed");
  assert(formatPublicDateValue("1787063796515") !== "1787063796515", "epoch milliseconds must be formatted");
});

test("ISO date-only values preserve their calendar date", () => {
  assert(formatPublicDateValue("2026-10-21") === "21 Oct 2026", "date-only source must not be timezone shifted");
});

test("Unix epoch seconds and milliseconds resolve to the same instant", () => {
  const milliseconds = Date.UTC(2026, 10, 29, 12, 0, 0);
  const secondsValue = String(Math.floor(milliseconds / 1000));
  const millisecondsValue = String(milliseconds);
  const secondsDisplay = formatPublicDateValue(secondsValue);
  const millisecondsDisplay = formatPublicDateValue(millisecondsValue);
  assert(secondsDisplay === millisecondsDisplay, "seconds and milliseconds must format identically");
  assert(secondsDisplay.endsWith("UTC"), "standalone public instant must use an explicit UTC fallback");
});

test("workspace East Africa timezone is preserved in public-directory date display", () => {
  const value = formatPublicDateValue("2026-10-21T12:00:00Z", "Africa/Dar_es_Salaam");
  assert(value.endsWith("EAT"), "Dar es Salaam timezone must display as EAT");
});

test("unqualified ISO wall-clock values disclose missing timezone", () => {
  const value = formatPublicDateValue("2026-10-21T14:30:00");
  assert(value.includes("Timezone not supplied"), "unqualified time must not infer a timezone");
  assert(!value.includes("2026-10-21T14:30:00"), "raw timestamp must not leak");
});

test("internal score readiness label is version-neutral", () => {
  assert(normalizePublicLabelSource("V2 Score Ready") === "Score Ready", "spaced state label must be normalized");
  assert(normalizePublicLabelSource("V2_SCORE_READY") === "Score Ready", "enum state label must be normalized");
});

console.log("PTL public display regression suite passed.");
