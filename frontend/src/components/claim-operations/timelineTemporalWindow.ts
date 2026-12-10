import type { TimelineEventRecord } from "./claimEvidenceIntelligenceContracts";

export type TimelinePeriodRelation = "BEFORE" | "DURING" | "AFTER" | "UNCLASSIFIED";

type TemporalValue =
  | { kind: "INSTANT"; value: number; localDate: string }
  | { kind: "DATE_ONLY"; value: string }
  | { kind: "UNRESOLVED"; reason: string }
  | { kind: "NOT_SUPPLIED" };

type WindowBoundary = TemporalValue;

export interface TimelineWindow {
  start: WindowBoundary;
  end: WindowBoundary;
  valid: boolean;
  issue: string | null;
}

export interface TimelinePeriodCounts {
  before: number;
  during: number;
  after: number;
  unclassified: number;
}

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
const LOCAL_DATE_TIME = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/;
const HAS_EXPLICIT_ZONE = /(?:Z|[+-]\d{2}:?\d{2})$/i;

function localParts(epochMs: number, timeZone: string): { date: string; minute: number } | null {
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(new Date(epochMs));
    const part = (type: string) => parts.find((entry) => entry.type === type)?.value ?? "";
    const year = part("year");
    const month = part("month");
    const day = part("day");
    const hour = Number(part("hour"));
    const minute = Number(part("minute"));
    if (!year || !month || !day || !Number.isFinite(hour) || !Number.isFinite(minute)) return null;
    return { date: `${year}-${month}-${day}`, minute: hour * 60 + minute };
  } catch {
    return null;
  }
}

/**
 * Resolve a datetime-local wall-clock value in the institution's timezone.
 * No browser-local timezone assumption is made. Ambiguous and nonexistent DST
 * wall times are rejected instead of silently choosing an instant.
 */
export function resolveWorkspaceDateTime(value: string, timeZone: string): TemporalValue {
  const match = value.trim().match(LOCAL_DATE_TIME);
  if (!match) return { kind: "UNRESOLVED", reason: "Enter a valid date and time." };
  const [, yearText, monthText, dayText, hourText, minuteText, secondText] = match;
  const year = Number(yearText);
  const month = Number(monthText);
  const day = Number(dayText);
  const hour = Number(hourText);
  const minute = Number(minuteText);
  const second = Number(secondText ?? 0);
  const wallClockUtc = Date.UTC(year, month - 1, day, hour, minute, second);
  const check = new Date(wallClockUtc);
  if (check.getUTCFullYear() !== year || check.getUTCMonth() !== month - 1 || check.getUTCDate() !== day
      || hour > 23 || minute > 59 || second > 59) {
    return { kind: "UNRESOLVED", reason: "Enter a valid calendar date and time." };
  }

  const offsets = new Set<number>();
  try {
    // Sampling on both sides of the wall-clock date captures applicable zone
    // offsets around DST transitions without relying on the browser timezone.
    for (let deltaHours = -36; deltaHours <= 36; deltaHours += 6) {
      const sample = wallClockUtc + deltaHours * 3_600_000;
      const parts = localParts(sample, timeZone);
      if (!parts) continue;
      const [y, m, d] = parts.date.split("-").map(Number);
      const displayed = new Intl.DateTimeFormat("en-GB", {
        timeZone,
        year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
      }).formatToParts(new Date(sample));
      const get = (type: string) => Number(displayed.find((part) => part.type === type)?.value ?? 0);
      const displayedWallClock = Date.UTC(y, m - 1, d, get("hour"), get("minute"), get("second"));
      offsets.add(displayedWallClock - Math.floor(sample / 1000) * 1000);
    }
  } catch {
    return { kind: "UNRESOLVED", reason: `Workspace timezone ${timeZone} is unavailable.` };
  }
  if (offsets.size === 0) return { kind: "UNRESOLVED", reason: `Workspace timezone ${timeZone} is unavailable.` };
  const candidates = new Set<number>();
  for (const offset of offsets) {
    const candidate = wallClockUtc - offset;
    const parts = localParts(candidate, timeZone);
    if (!parts || parts.date !== `${yearText}-${monthText}-${dayText}` || parts.minute !== hour * 60 + minute) continue;
    const displayedSecond = new Intl.DateTimeFormat("en-GB", {
      timeZone, second: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).formatToParts(new Date(candidate)).find((part) => part.type === "second")?.value;
    if (Number(displayedSecond) === second) candidates.add(candidate);
  }
  if (candidates.size !== 1) {
    return {
      kind: "UNRESOLVED",
      reason: candidates.size > 1
        ? "This local time occurs twice because of a timezone transition. Choose a different time."
        : "This local time does not exist in the configured timezone. Choose a different time.",
    };
  }
  const instant = [...candidates][0];
  const parts = localParts(instant, timeZone);
  if (!parts) return { kind: "UNRESOLVED", reason: `Workspace timezone ${timeZone} is unavailable.` };
  return { kind: "INSTANT", value: instant, localDate: parts.date };
}

function sourceTemporalValue(
  rawValue: unknown,
  rawState: unknown,
  normalizedUtcValue?: unknown,
  timeZone = "Africa/Dar_es_Salaam",
): TemporalValue {
  const raw = String(rawValue ?? "").trim();
  if (!raw) return { kind: "NOT_SUPPLIED" };
  const state = String(rawState ?? "").trim().toUpperCase();
  if (state === "UNPARSEABLE_SOURCE_TIME") return { kind: "UNRESOLVED", reason: "The source timestamp is unparseable." };
  if (state === "TIMEZONE_NOT_PROVIDED_BY_SOURCE") return { kind: "UNRESOLVED", reason: "The source did not provide a timezone." };
  if (state === "DATE_ONLY_NO_INSTANT" || DATE_ONLY.test(raw)) {
    const date = state === "DATE_ONLY_NO_INSTANT" ? raw.match(/^(\d{4}-\d{2}-\d{2})/)?.[1] : raw;
    if (!date || !DATE_ONLY.test(date)) return { kind: "UNRESOLVED", reason: "The date-only source value is not a valid calendar date." };
    const parsedDate = new Date(`${date}T00:00:00Z`);
    if (Number.isNaN(parsedDate.getTime()) || parsedDate.toISOString().slice(0, 10) !== date) {
      return { kind: "UNRESOLVED", reason: "The date-only source value is not a valid calendar date." };
    }
    return { kind: "DATE_ONLY", value: date };
  }
  const normalizedUtc = String(normalizedUtcValue ?? "").trim();
  const candidate = normalizedUtc || (HAS_EXPLICIT_ZONE.test(raw) ? raw : "");
  if (!candidate) return { kind: "UNRESOLVED", reason: "The source timestamp has no explicit timezone." };
  const epoch = Date.parse(candidate);
  if (!Number.isFinite(epoch)) return { kind: "UNRESOLVED", reason: "The source timestamp is unparseable." };
  const parts = localParts(epoch, timeZone);
  if (!parts) return { kind: "UNRESOLVED", reason: `Workspace timezone ${timeZone} is unavailable.` };
  return { kind: "INSTANT", value: epoch, localDate: parts.date };
}

function declaredBoundary(value: unknown, side: "start" | "end", timeZone: string): TemporalValue {
  const raw = String(value ?? "").trim();
  if (!raw) return { kind: "NOT_SUPPLIED" };
  if (DATE_ONLY.test(raw)) {
    // A date-only declared claim boundary denotes a workspace calendar day;
    // source date-only evidence is still not promoted to a precise instant.
    const local = resolveWorkspaceDateTime(`${raw}T${side === "start" ? "00:00" : "23:59"}`, timeZone);
    if (local.kind !== "INSTANT") return local;
    return {
      ...local,
      value: side === "end" ? local.value + 59_999 : local.value,
    };
  }
  if (!HAS_EXPLICIT_ZONE.test(raw)) {
    return { kind: "UNRESOLVED", reason: "The declared period timestamp has no explicit timezone." };
  }
  const epoch = Date.parse(raw);
  if (!Number.isFinite(epoch)) return { kind: "UNRESOLVED", reason: "The declared period boundary is unparseable." };
  const parts = localParts(epoch, timeZone);
  return parts
    ? { kind: "INSTANT", value: epoch, localDate: parts.date }
    : { kind: "UNRESOLVED", reason: `Workspace timezone ${timeZone} is unavailable.` };
}

export function buildTimelineWindow(
  declaredPeriod: Record<string, unknown> | undefined,
  fromValue: string,
  toValue: string,
  timeZone: string,
): TimelineWindow {
  const declaredStart = declaredPeriod?.start ?? declaredPeriod?.start_date ?? declaredPeriod?.period_start;
  const declaredEnd = declaredPeriod?.end ?? declaredPeriod?.end_date ?? declaredPeriod?.period_end;
  const start = fromValue ? resolveWorkspaceDateTime(fromValue, timeZone) : declaredBoundary(declaredStart, "start", timeZone);
  const end = toValue ? resolveWorkspaceDateTime(toValue, timeZone) : declaredBoundary(declaredEnd, "end", timeZone);
  const issue = start.kind === "UNRESOLVED" ? start.reason
    : end.kind === "UNRESOLVED" ? end.reason
      : start.kind === "NOT_SUPPLIED" || end.kind === "NOT_SUPPLIED" ? "Both timeline window boundaries are required."
        : start.kind === "INSTANT" && end.kind === "INSTANT" && start.value > end.value
          ? "The selected start must be earlier than or equal to the selected end." : null;
  return { start, end, valid: issue === null, issue };
}

function nextCalendarDate(value: string): string | null {
  const parsed = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== value) return null;
  parsed.setUTCDate(parsed.getUTCDate() + 1);
  return parsed.toISOString().slice(0, 10);
}

function isWholeCalendarDayIncluded(value: string, window: TimelineWindow, timeZone: string): boolean {
  if (window.start.kind !== "INSTANT" || window.end.kind !== "INSTANT") return false;
  const nextDate = nextCalendarDate(value);
  if (!nextDate) return false;
  const dayStart = resolveWorkspaceDateTime(`${value}T00:00`, timeZone);
  const nextDayStart = resolveWorkspaceDateTime(`${nextDate}T00:00`, timeZone);
  if (dayStart.kind !== "INSTANT" || nextDayStart.kind !== "INSTANT") return false;
  // Compare real instants so 23-hour/25-hour calendar days around DST
  // transitions are handled correctly.
  return window.start.value <= dayStart.value && window.end.value >= nextDayStart.value - 1;
}

function classifyDateOnlyPoint(value: string, window: TimelineWindow, timeZone: string): TimelinePeriodRelation {
  if (window.start.kind !== "INSTANT" || window.end.kind !== "INSTANT") return "UNCLASSIFIED";
  if (value < window.start.localDate) return "BEFORE";
  if (value > window.end.localDate) return "AFTER";
  return isWholeCalendarDayIncluded(value, window, timeZone) ? "DURING" : "UNCLASSIFIED";
}

function classifySourceInterval(
  start: TemporalValue,
  end: TemporalValue,
  window: TimelineWindow,
  timeZone: string,
): TimelinePeriodRelation {
  if (start.kind === "INSTANT" && end.kind === "INSTANT"
      && window.start.kind === "INSTANT" && window.end.kind === "INSTANT") {
    if (start.value > end.value) return "UNCLASSIFIED";
    if (end.value < window.start.value) return "BEFORE";
    if (start.value > window.end.value) return "AFTER";
    // Interval comparisons are inclusive at both selected boundaries.
    return "DURING";
  }
  if (start.kind === "DATE_ONLY" && end.kind === "DATE_ONLY"
      && window.start.kind === "INSTANT" && window.end.kind === "INSTANT") {
    if (start.value > end.value) return "UNCLASSIFIED";
    if (end.value < window.start.localDate) return "BEFORE";
    if (start.value > window.end.localDate) return "AFTER";
    const firstDayIncluded = isWholeCalendarDayIncluded(start.value, window, timeZone);
    const lastDayIncluded = isWholeCalendarDayIncluded(end.value, window, timeZone);
    return firstDayIncluded && lastDayIncluded ? "DURING" : "UNCLASSIFIED";
  }
  return "UNCLASSIFIED";
}

export function classifyTimelineItem(
  item: TimelineEventRecord,
  window: TimelineWindow,
  timeZone: string,
): TimelinePeriodRelation {
  if (!window.valid || window.start.kind !== "INSTANT" || window.end.kind !== "INSTANT") return "UNCLASSIFIED";

  const periodStartRaw = item.evidence_period_start;
  const periodEndRaw = item.evidence_period_end;
  const periodStartPresent = periodStartRaw != null && String(periodStartRaw).trim() !== "";
  const periodEndPresent = periodEndRaw != null && String(periodEndRaw).trim() !== "";
  const basis = String(item.temporal_basis ?? "").toUpperCase();
  const periodBased = /PERIOD|INTERVAL|RANGE/.test(basis) || (!item.source_event_time && periodStartPresent && periodEndPresent);

  if (periodBased) {
    if (!periodStartPresent || !periodEndPresent) return "UNCLASSIFIED";
    const start = sourceTemporalValue(
      periodStartRaw, item.evidence_period_start_timezone_state,
      item.evidence_period_start_utc, timeZone,
    );
    const end = sourceTemporalValue(
      periodEndRaw, item.evidence_period_end_timezone_state,
      item.evidence_period_end_utc, timeZone,
    );
    return classifySourceInterval(start, end, window, timeZone);
  }

  const eventPresent = item.source_event_time != null && String(item.source_event_time).trim() !== "";
  const observationPresent = item.source_observed_at != null && String(item.source_observed_at).trim() !== "";
  const point = eventPresent
    ? sourceTemporalValue(item.source_event_time, item.source_event_timezone_state, item.source_event_time_utc, timeZone)
    : observationPresent
      ? sourceTemporalValue(item.source_observed_at, item.source_observation_timezone_state, item.source_observed_at_utc, timeZone)
      : { kind: "NOT_SUPPLIED" } as TemporalValue;

  if (point.kind === "INSTANT") {
    if (point.value < window.start.value) return "BEFORE";
    if (point.value > window.end.value) return "AFTER";
    return "DURING";
  }
  if (point.kind === "DATE_ONLY") return classifyDateOnlyPoint(point.value, window, timeZone);

  // A period can be the only usable temporal basis even where the producer did
  // not explicitly label the record as period-based. Never synthesize a missing
  // boundary or substitute a lifecycle/ingestion timestamp.
  if (!eventPresent && !observationPresent && periodStartPresent && periodEndPresent) {
    const start = sourceTemporalValue(periodStartRaw, item.evidence_period_start_timezone_state, item.evidence_period_start_utc, timeZone);
    const end = sourceTemporalValue(periodEndRaw, item.evidence_period_end_timezone_state, item.evidence_period_end_utc, timeZone);
    return classifySourceInterval(start, end, window, timeZone);
  }
  return "UNCLASSIFIED";
}

export function countTimelinePeriodRelations(
  items: TimelineEventRecord[],
  window: TimelineWindow,
  timeZone: string,
): TimelinePeriodCounts {
  return items.reduce<TimelinePeriodCounts>((counts, item) => {
    const relation = classifyTimelineItem(item, window, timeZone);
    if (relation === "BEFORE") counts.before += 1;
    else if (relation === "DURING") counts.during += 1;
    else if (relation === "AFTER") counts.after += 1;
    else counts.unclassified += 1;
    return counts;
  }, { before: 0, during: 0, after: 0, unclassified: 0 });
}
