import {
  buildTimelineWindow,
  classifyTimelineItem,
  countTimelinePeriodRelations,
  resolveWorkspaceDateTime,
} from "../src/components/claim-operations/timelineTemporalWindow";
import type { TimelineEventRecord } from "../src/components/claim-operations/claimEvidenceIntelligenceContracts";

function equal<T>(actual: T, expected: T, label: string): void {
  if (actual !== expected) throw new Error(`${label}: expected ${String(expected)}, received ${String(actual)}`);
}

function assert(condition: unknown, label: string): asserts condition {
  if (!condition) throw new Error(label);
}

const zone = "Africa/Dar_es_Salaam";
const selected = buildTimelineWindow(undefined, "2026-10-01T09:00", "2026-10-15T17:00", zone);
assert(selected.valid, "custom EAT window should be valid");

const point = (eventId: string, time: string, state = "EXPLICIT_TIMEZONE"): TimelineEventRecord => ({
  event_id: eventId,
  source_event_time: time,
  source_event_timezone_state: state,
});
equal(classifyTimelineItem(point("before", "2026-10-01T05:59:59Z"), selected, zone), "BEFORE", "event immediately before start");
equal(classifyTimelineItem(point("at-start", "2026-10-01T06:00:00Z"), selected, zone), "DURING", "inclusive start boundary");
equal(classifyTimelineItem(point("at-end", "2026-10-15T14:00:00Z"), selected, zone), "DURING", "inclusive end boundary");
equal(classifyTimelineItem(point("after", "2026-10-15T14:00:01Z"), selected, zone), "AFTER", "event immediately after end");
equal(classifyTimelineItem(point("same-instant-offset", "2026-10-01T07:00:00+01:00"), selected, zone), "DURING", "equivalent explicit offsets normalize to same instant");
equal(classifyTimelineItem(point("naive", "2026-10-03T09:00:00", "TIMEZONE_NOT_PROVIDED_BY_SOURCE"), selected, zone), "UNCLASSIFIED", "timezone-naive event is not inferred");
equal(classifyTimelineItem(point("date-interior", "2026-10-03", "DATE_ONLY_NO_INSTANT"), selected, zone), "DURING", "date-only day fully inside selected window");
equal(classifyTimelineItem(point("date-boundary", "2026-10-01", "DATE_ONLY_NO_INSTANT"), selected, zone), "UNCLASSIFIED", "date-only boundary day does not imply an instant");
const sameDayWindow = buildTimelineWindow(undefined, "2026-10-03T00:00", "2026-10-03T23:59", zone);
equal(classifyTimelineItem(point("date-only-end-minute", "2026-10-03", "DATE_ONLY_NO_INSTANT"), sameDayWindow, zone), "UNCLASSIFIED", "date-only observation is not assumed to fit a window ending at 23:59:00");

const interval: TimelineEventRecord = {
  event_id: "period-overlap",
  temporal_basis: "EVIDENCE_PERIOD",
  evidence_period_start: "2026-10-02T09:00:00+03:00",
  evidence_period_start_utc: "2026-10-02T06:00:00+00:00",
  evidence_period_start_timezone_state: "EXPLICIT_TIMEZONE",
  evidence_period_end: "2026-10-16T09:00:00+03:00",
  evidence_period_end_utc: "2026-10-16T06:00:00+00:00",
  evidence_period_end_timezone_state: "EXPLICIT_TIMEZONE",
};
equal(classifyTimelineItem(interval, selected, zone), "DURING", "period interval intersecting selected window");
equal(classifyTimelineItem({ ...interval, evidence_period_end: null, evidence_period_end_utc: null }, selected, zone), "UNCLASSIFIED", "missing interval boundary is not fabricated");

const snapshot = [
  point("before", "2026-10-01T05:59:59Z"),
  point("inside-old-window", "2026-10-02T08:00:00Z"),
  point("inside", "2026-10-03T08:00:00Z"),
  point("after", "2026-10-16T06:00:00Z"),
  point("naive", "2026-10-03T09:00:00", "TIMEZONE_NOT_PROVIDED_BY_SOURCE"),
];
const firstCounts = countTimelinePeriodRelations(snapshot, selected, zone);
equal(firstCounts.before, 1, "full snapshot before count");
equal(firstCounts.during, 2, "full snapshot during count");
equal(firstCounts.after, 1, "full snapshot after count");
equal(firstCounts.unclassified, 1, "full snapshot unclassified count");
const narrower = buildTimelineWindow(undefined, "2026-10-03T09:00", "2026-10-05T17:00", zone);
const secondCounts = countTimelinePeriodRelations(snapshot, narrower, zone);
equal(secondCounts.before, 2, "changing start automatically recalculates before count");
equal(secondCounts.during, 1, "changing window automatically recalculates during count");
equal(secondCounts.after, 1, "changing window retains after count");
equal(secondCounts.unclassified, 1, "changing window retains unclassified count");

const declared = { start: "2026-10-01", end: "2026-10-15" };
const fallback = buildTimelineWindow(declared, "", "", zone);
assert(fallback.valid, "declared claim period is the default when no custom window is selected");
equal(classifyTimelineItem(point("date-only-declared-full-day", "2026-10-03", "DATE_ONLY_NO_INSTANT"), fallback, zone), "DURING", "date-only source day inside full declared claim dates is classified during");
equal(declared.start, "2026-10-01", "declared period remains unchanged");

const utcWallClock = resolveWorkspaceDateTime("2026-10-31T20:20", "UTC");
assert(utcWallClock.kind === "INSTANT", "UTC workspace wall clock resolves");
equal(new Date(utcWallClock.value).toISOString(), "2026-10-31T20:20:00.000Z", "UTC workspace selection has no hidden offset");
equal(resolveWorkspaceDateTime("2026-03-29T01:30", "Europe/London").kind, "UNRESOLVED", "nonexistent DST wall time is rejected");
equal(resolveWorkspaceDateTime("2026-10-25T01:30", "Europe/London").kind, "UNRESOLVED", "ambiguous DST wall time is rejected");

console.log("timeline temporal-window regression checks passed");
