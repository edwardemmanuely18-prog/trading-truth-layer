import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const pagePath = path.resolve(here, "../src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/temporal-reconstruction/page.tsx");
const workbenchPath = path.resolve(here, "../src/components/institutional-investigation-v2/operations/IISOperationalWorkbench.tsx");
const page = fs.readFileSync(pagePath, "utf8");
const workbench = fs.readFileSync(workbenchPath, "utf8");

let checks = 0;
function check(condition, message) {
  checks += 1;
  assert.ok(condition, message);
}

check(page.includes('kind: "datetime"'), "Temporal operations must use the shared native date-time field kind");
check((page.match(/kind: "datetime"/g) || []).length === 6, "Only six meaningful date-time picker inputs remain across the five operations");
check(!page.includes('label: "Event-time precision"'), "Precision is inferred from source timestamps and dates");
check(!page.includes('label: "Effective from"') && !page.includes('label: "Effective to"'), "Effective timestamps are source-derived");
check(!page.includes('label: "Observation period start"') && !page.includes('label: "Observation period end"'), "Observation period dates are source-derived");
check(!page.includes('label: "Source published at"'), "Publication time is source-derived");
check(!page.includes('label: "Source as-of timestamp"'), "Source as-of time is source-derived");
check(!page.includes('label: "Source vintage date"'), "Source vintage date is source-derived");
check(!page.includes('label: "Source timezone override"'), "Source timezone is not manually entered");
check(!page.includes('label: "Timezone override"'), "Timezone overrides are removed from investigator forms");
check(!page.includes('label: "Calendar code override"'), "Calendar metadata is derived from the source context");
check(!page.includes('label: "Cutoff timezone"'), "Replay timezone is resolved from the browser's IANA timezone");
check(!page.includes('label: "Cutoff granularity"'), "Replay granularity is fixed to the exact instant selected by the picker");
check(!page.includes('label: "Allow explained overlap"'), "Non-default overlap controls are removed from the routine workflow");
check(!page.includes('label: "Overlap rationale"'), "Routine episode creation no longer asks for irrelevant overlap rationale");
check(!page.includes('placeholder: "2026-'), "No ISO timestamp strings are typed manually");
check(!page.includes('kind: "text", required: true, placeholder: "2026-'), "No required timestamp is rendered as a free-text field");

check(workbench.includes('"datetime"'), "Shared field contract supports the datetime field kind");
check(workbench.includes('type={field.kind === "datetime" ? "datetime-local" : "text"}'), "Datetime fields render the native browser calendar/time picker");
check(workbench.includes('step={field.kind === "datetime" ? 60 : undefined}'), "Date-time picker uses minute precision");

check(page.includes("localPickerDateTimeToUtcIso(values.event_occurred_at)"), "Event time picker is converted to an explicit timestamp");
check(page.includes("localPickerDateTimeToUtcIso(values.starts_at)"), "Episode and strategy start values are converted");
check(page.includes("localPickerDateTimeToUtcIso(values.ends_at)"), "Episode and strategy end values are converted");
check(page.includes("localPickerDateTimeToUtcIso(values.as_of_cutoff)"), "Historical replay cutoff is converted");
check(page.includes('event_time_precision: precision'), "Event time precision remains in the API contract");
check(page.includes('cutoff_granularity: "INSTANT"'), "Historical replay cutoff granularity remains explicit");
check(page.includes("cutoff_timezone: browserIanaTimeZone()"), "Replay timezone is populated automatically");
check(page.includes("const timezone = browserIanaTimeZone()"), "Episode and strategy intervals record the browser IANA timezone used by the native picker");
check(page.includes("calendar_code: calendarCode"), "Episode calendar code remains in the API payload");
check(!page.includes('label: "Uncertainty statement"'), "Uncertainty is not asked as a redundant extra prompt; explicit limitations remain the investigator input");
check(!page.includes('uncertainty_statement: limitations.join'), "Limitations are not silently misrepresented as a separate uncertainty statement");
check(page.includes("methodologyFromSelection"), "Approved workplan methodology resolution is retained");
check(page.includes("canonicalEvidenceReference(source)"), "Canonical evidence identity remains source-bound");
check(page.includes("safeContextFromSource(source)"), "Safe source context remains internally assembled");
check(page.includes("idempotency_key: buildContext.idempotencyKey"), "Idempotency remains automatically generated");
check(page.includes("registered_at: registrationTimestampFor(buildContext.idempotencyKey)"), "Required registration timestamp is hidden and stable across retries");
check(page.includes("temporal_record_ids: temporalIds"), "Replay temporal selectors are retained");
check(page.includes("evidence_link_ids: evidenceIds"), "Replay evidence selectors are retained");
check(page.includes("api.createTemporalRecord(context, body)"), "Existing temporal-record API is unchanged");
check(page.includes("api.createTemporalEpisodeWindows(context, ids.temporalRecordId, body)"), "Existing episode-window API is unchanged");
check(page.includes("api.createStrategyLifecycleSegment(context, body)"), "Existing strategy lifecycle API is unchanged");
check(page.includes("api.createTemporalReconstruction(context, ids.temporalRecordId, body)"), "Existing reconstruction API is unchanged");
check(page.includes("api.createHistoricalTemporalReplay(context, body)"), "Existing historical replay API is unchanged");
check(!page.includes("api.getHistoricalTemporalReplay"), "Batch A does not reintroduce an unsupported manual replay-ID lookup");
check(page.includes("IISCaseSubpageLoader activeModule=\"temporal-reconstruction\""), "Existing IIS route and case access loader remain intact");

console.log(`IIS-05 Temporal Reconstruction streamlined-form regression: PASS (${checks} assertions)`);
