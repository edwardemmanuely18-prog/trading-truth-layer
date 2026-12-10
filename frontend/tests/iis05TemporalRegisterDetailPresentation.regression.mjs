import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";

const root = process.cwd();
const component = fs.readFileSync(path.join(root, "src/components/institutional-investigation-v2/temporal/TemporalReconstructionRegisters.tsx"), "utf8");
const page = fs.readFileSync(path.join(root, "src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/temporal-reconstruction/page.tsx"), "utf8");
const formattingSource = fs.readFileSync(path.join(root, "src/components/institutional-investigation-v2/temporal/temporalRegisterFormatting.mjs"), "utf8");
const formatting = await import("../src/components/institutional-investigation-v2/temporal/temporalRegisterFormatting.mjs");
let assertions = 0;
const check = (condition, message) => { assertions += 1; assert.ok(condition, message); };

check(component.includes("colSpan={columns.length + 1}"), "Expanded detail panel must span the complete register width");
check(component.includes("<RecordDetailPanel record={record}"), "Expanded register rows must render the shared full-width detail panel");
check(component.includes("sm:grid-cols-2 sm:p-4"), "Expanded details must use the two-column full-width layout");
check(!component.includes("max-w-[34rem]"), "Expanded details must not be constrained to a narrow fixed maximum width");
check(component.includes("aria-expanded={expanded}"), "Expanded detail control must expose accessible expanded state");
check(component.includes("aria-controls={expanded ? detailsId : undefined}"), "Expanded detail button must reference its detail panel");
check(component.includes("Hide details") && component.includes("Inspect"), "Detail panel must have explicit inspect and hide controls");
check(component.includes("uniqueRecordKeys(rows)"), "Duplicate-safe record keys must remain in place");
check(formattingSource.includes("new Intl.DateTimeFormat(\"en-GB\", options)"), "Date-time provenance must render in a human-readable localized format");
check(formattingSource.includes("timeZoneName: \"short\""), "Timestamp display must retain a timezone indicator");
check(component.includes("formatTemporalValue(value, fieldName, record, timezone)"), "Nested record detail timestamps must use human-readable formatting");
check(component.includes("const temporal = formatTemporalValue(value, fieldName, record)"), "Register table timestamp columns must use human-readable formatting");
check(!component.includes("JSON.stringify(value)"), "Raw JSON object strings must not be used as the detail display");
check(component.includes("DetailObject") && component.includes("formatDetailLabel"), "Nested metadata must be presented as labeled structured fields");
check(component.includes("No structured attributes recorded"), "Empty JSON objects must receive a human-readable empty state");
check(formattingSource.includes("source_timezone") && formattingSource.includes("cutoff_timezone"), "Timezone-aware formatting must use recorded source or cutoff timezone when available");
check(component.includes("max-h-[36rem]"), "Expanded register area must retain usable internal scrolling for long records");
check(component.includes("w-full min-w-0 overflow-hidden rounded-xl border"), "Register and expansion containers must use available width");

for (const title of [
  "Event chronology",
  "Evidence availability and lifecycle",
  "Strategy lifecycle",
  "Temporal observations and events",
  "Episode windows",
  "Historical reconstructions",
  "Historical as-of replays",
]) {
  check(component.includes(`title=\"${title}\"`), `Missing register section: ${title}`);
}

check(page.includes('return `${rawType.replaceAll("_", " ")} · ${canonicalId}`;'), "Evidence selector label must omit the version suffix");
check(!page.includes('` · v${version}`'), "Evidence selector must not append vN to the visible evidence label");
check(page.includes('version,') && page.includes('canonical_id: canonicalId'), "Exact evidence version must remain in the canonical payload");
check(page.includes('label: "Authorized source / evidence reference"'), "The existing authorized evidence selector must remain intact");
check(page.includes("api.getInvestigationTimeline(context)"), "Temporal register API call must remain unchanged");
check(page.includes("api.createTemporalRecord(context, body)"), "Temporal record creation API call must remain unchanged");

const eventAt = formatting.formatTemporalValue(
  "2026-12-07T19:15:37.995000+00:00",
  "event_occurred_at",
  { source_timezone: "Africa/Nairobi" },
);
check(eventAt?.includes("07 Dec 2026") && eventAt.includes("22:15:37") && /(EAT|GMT\+0?3)/.test(eventAt), "Source event timestamp must display in its declared Africa/Nairobi timezone");
const registrationAt = formatting.formatTemporalValue(
  "2026-12-07T19:15:37.995000+00:00",
  "registered_at",
  {},
);
const expectedLocalRegistration = new Intl.DateTimeFormat("en-GB", {
  day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
  hourCycle: "h23", timeZoneName: "short",
}).format(new Date("2026-12-07T19:15:37.995000+00:00"));
check(registrationAt === expectedLocalRegistration, "Registration timestamps must render in the browser's local timezone");
const dateOnly = formatting.formatTemporalValue("2026-09-22", "decision_date", { source_timezone: "Africa/Nairobi" });
check(/^22 Sep(?:t)? 2026$/.test(dateOnly || ""), "Date-only values must remain calendar dates without time or timezone conversion");
const naive = formatting.formatTemporalValue("2026-11-22T07:13:00", "observed_at", {});
check(naive?.includes("22 Nov 2026") && naive.includes("07:13:00") && naive.includes("timezone not supplied"), "Naive timestamps must preserve wall-clock value and disclose absent timezone");
check(formatting.formatTemporalValue("not-a-timestamp", "registered_at", {}) === null, "Non-timestamp strings must remain ordinary text");

console.log(`IIS-05 temporal register detail presentation regression: PASS\nAssertions: ${assertions}`);
