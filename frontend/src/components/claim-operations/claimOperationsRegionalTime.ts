"use client";

import { useOptionalWorkspaceTime } from "@/components/WorkspaceTimeProvider";
import { resolveRegionalTimePreferences } from "@/lib/ptl-public-display";
import {
  formatWorkspaceDateOnly,
  formatWorkspaceDateTimeWithPreferences,
  type WorkspaceDatePreferences,
} from "@/lib/workspace-time";

export type ClaimOperationsRegionalTime = WorkspaceDatePreferences & {
  timezone: string;
  locale: string;
  dateFormat: string;
};

/**
 * Read workspace presentation preferences when the workspace provider exists.
 * Public verification routes intentionally render outside that provider and
 * receive an explicit UTC fallback instead of throwing a React context error.
 */
export function useClaimOperationsRegionalTime(
  fallbackTimezone?: string,
): ClaimOperationsRegionalTime {
  const workspaceTime = useOptionalWorkspaceTime();
  return resolveRegionalTimePreferences(workspaceTime, fallbackTimezone);
}

function isValidCalendarDate(value: string): boolean {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return false;
  const [year, month, day] = match.slice(1).map(Number);
  const parsed = new Date(Date.UTC(year, month - 1, day));
  return parsed.getUTCFullYear() === year && parsed.getUTCMonth() === month - 1 && parsed.getUTCDate() === day;
}

function dateOnly(value: string, preferences: ClaimOperationsRegionalTime): string {
  if (!isValidCalendarDate(value)) return `${value} · Invalid calendar date; review required`;
  return `${formatWorkspaceDateOnly(value, preferences.timezone, preferences.locale, preferences.dateFormat)} · date only`;
}

function formatZoneSuffix(instant: Date, preferences: ClaimOperationsRegionalTime): string {
  try {
    const timeZone = preferences.timezone || "UTC";
    const zoneName = new Intl.DateTimeFormat(preferences.locale, {
      timeZone,
      timeZoneName: "short",
    }).formatToParts(instant).find((part) => part.type === "timeZoneName")?.value ?? "";
    const rawOffset = new Intl.DateTimeFormat("en-US", {
      timeZone,
      timeZoneName: "longOffset",
    }).formatToParts(instant).find((part) => part.type === "timeZoneName")?.value ?? "";
    const offset = rawOffset.startsWith("GMT") ? rawOffset.replace(/^GMT/i, "UTC") : rawOffset;
    const key = timeZone.trim().toLowerCase();
    if (["africa/dar_es_salaam", "africa/nairobi", "africa/kampala"].includes(key)) return "EAT (UTC+03:00)";
    if (["utc", "etc/utc", "gmt"].includes(key)) return "UTC";
    if (/^GMT[+-]/i.test(zoneName)) return offset || zoneName.replace(/^GMT/i, "UTC");
    if (zoneName && offset && offset !== "UTC+00:00" && zoneName !== offset) return `${zoneName} (${offset})`;
    return zoneName || offset;
  } catch {
    return "Workspace timezone unavailable";
  }
}

function formatInstant(instant: Date, preferences: ClaimOperationsRegionalTime): string {
  const formatted = formatWorkspaceDateTimeWithPreferences(
    instant,
    preferences,
    { dateStyle: "medium", timeStyle: "medium" },
  );
  const zone = formatZoneSuffix(instant, preferences);
  return zone ? `${formatted} ${zone}` : formatted;
}

function parseNaturalTimestamp(value: string): { instant: Date | null; wallClock: string; reason: string | null } | null {
  const match = value.match(/^(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})(?:\s*[,·]\s*|\s+)(\d{1,2}):\s*(\d{2})(?::\s*(\d{2}))?(?:\s+(.+?))?$/);
  if (!match) return null;
  const months: Record<string, number> = {
    jan: 0, january: 0, feb: 1, february: 1, mar: 2, march: 2, apr: 3, april: 3,
    may: 4, jun: 5, june: 5, jul: 6, july: 6, aug: 7, august: 7,
    sep: 8, sept: 8, september: 8, oct: 9, october: 9, nov: 10, november: 10,
    dec: 11, december: 11,
  };
  const month = months[match[2].toLowerCase()];
  if (month === undefined) return null;
  const day = Number(match[1]);
  const year = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = Number(match[6] ?? 0);
  const zoneText = String(match[7] ?? "").trim();
  const wallClock = `${String(day).padStart(2, "0")} ${match[2]} ${year}, ${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}:${String(second).padStart(2, "0")}`;
  const wallClockUtc = new Date(Date.UTC(year, month, day, hour, minute, second));
  if (wallClockUtc.getUTCFullYear() !== year || wallClockUtc.getUTCMonth() !== month || wallClockUtc.getUTCDate() !== day || hour > 23 || minute > 59 || second > 59) {
    return { instant: null, wallClock, reason: "Invalid source timestamp; review required" };
  }

  let offsetMinutes: number | null = null;
  const gmt = zoneText.match(/\bGMT\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?\b/i);
  const utcOffset = zoneText.match(/\bUTC\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?\b/i);
  const numericOffset = zoneText.match(/(?:^|\s)([+-])(\d{2}):(\d{2})(?:\s|$)/);
  if (/\bEAT\b/i.test(zoneText)) offsetMinutes = 180;
  else if (gmt || utcOffset) {
    const zoneMatch = gmt ?? utcOffset!;
    const magnitude = Number(zoneMatch[2]) * 60 + Number(zoneMatch[3] ?? 0);
    offsetMinutes = (zoneMatch[1] === "-" ? -1 : 1) * magnitude;
  } else if (numericOffset) {
    const magnitude = Number(numericOffset[2]) * 60 + Number(numericOffset[3]);
    offsetMinutes = (numericOffset[1] === "-" ? -1 : 1) * magnitude;
  } else if (/\b(?:UTC|GMT)\b/i.test(zoneText)) offsetMinutes = 0;

  if (offsetMinutes === null) return { instant: null, wallClock, reason: "Timezone not provided by source" };
  return {
    instant: new Date(wallClockUtc.getTime() - offsetMinutes * 60_000),
    wallClock,
    reason: null,
  };
}

/**
 * Display a source timestamp under current workspace preferences without
 * assigning a timezone to unqualified source wall-clock values.
 */
export function formatClaimOperationsDateTime(
  value: unknown,
  preferences: ClaimOperationsRegionalTime,
  suppliedQuality?: string,
): string {
  const trimmed = String(value ?? "").trim();
  if (!trimmed) return "Not recorded";
  const quality = String(suppliedQuality ?? "").trim().toUpperCase();
  if (quality === "UNPARSEABLE_SOURCE_TIME") return `${trimmed} · Source timestamp is unparseable`;

  const dateMatch = trimmed.match(/^(\d{4}-\d{2}-\d{2})$/);
  if (dateMatch || quality === "DATE_ONLY_NO_INSTANT") {
    const date = dateMatch?.[1] ?? trimmed.slice(0, 10);
    return dateOnly(date, preferences);
  }

  const unknownTimezone = quality === "TIMEZONE_NOT_PROVIDED_BY_SOURCE";
  const natural = parseNaturalTimestamp(trimmed);
  if (natural) {
    if (unknownTimezone || natural.reason === "Timezone not provided by source") {
      return `${natural.wallClock} · Timezone not provided by source`;
    }
    if (!natural.instant) return `${natural.wallClock} · ${natural.reason ?? "Source timestamp unavailable"}`;
    return formatInstant(natural.instant, preferences);
  }

  if (!/^\d{4}-\d{2}-\d{2}(?:$|[T\s])/.test(trimmed)) return trimmed;
  const normalized = trimmed
    .replace(/\s+\((?:UTC|GMT(?:\s*[+-]\s*\d{1,2}(?::?\d{2})?)?)\)$/i, "")
    .replace(/\s+EAT$/i, "+03:00")
    .replace(/\s+(?:GMT|UTC)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$/i, (_match, sign: string, hour: string, minute: string | undefined) =>
      `${sign}${hour.padStart(2, "0")}:${(minute ?? "00").padStart(2, "0")}`)
    .replace(/\s+(?:UTC|GMT)$/i, "Z");
  const hasExplicitTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized);
  if (!hasExplicitTimezone || unknownTimezone) {
    return `${normalized.replace("T", " ").replace(/\s+/g, " ")} · Timezone not provided by source`;
  }
  const parsed = new Date(normalized);
  if (Number.isNaN(parsed.getTime())) return `${trimmed} · Source timezone could not be normalized`;
  return formatInstant(parsed, preferences);
}

export function formatClaimOperationsInstant(
  timestamp: number,
  preferences: ClaimOperationsRegionalTime,
  withTime = true,
): string {
  if (!Number.isFinite(timestamp)) return "Date unavailable";
  const instant = new Date(timestamp);
  const options = withTime ? { dateStyle: "medium", timeStyle: "medium" } as const : { dateStyle: "medium" } as const;
  return formatWorkspaceDateTimeWithPreferences(instant, preferences, options);
}

export function formatClaimOperationsDateOnlyValue(
  value: string,
  preferences: ClaimOperationsRegionalTime,
): string {
  return isValidCalendarDate(value)
    ? formatWorkspaceDateOnly(value, preferences.timezone, preferences.locale, preferences.dateFormat)
    : `${value} · Invalid calendar date; review required`;
}

export function formatClaimOperationsClock(
  timestamp: number,
  preferences: ClaimOperationsRegionalTime,
): string {
  if (!Number.isFinite(timestamp)) return "Time unavailable";
  try {
    const instant = new Date(timestamp);
    const clock = new Intl.DateTimeFormat(preferences.locale, {
      timeZone: preferences.timezone,
      hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
    }).format(instant);
    const zone = formatZoneSuffix(instant, preferences);
    return `${clock}${zone ? ` ${zone}` : ""}`;
  } catch {
    return "Workspace timezone unavailable";
  }
}


/** Recursively format temporal values embedded in relationship and analytical text. */
export function formatClaimOperationsText(
  value: unknown,
  preferences: ClaimOperationsRegionalTime,
): string {
  if (value == null) return "Not supplied";
  if (Array.isArray(value)) {
    return value.map((item) => formatClaimOperationsText(item, preferences)).filter(Boolean).join(" · ");
  }
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .slice(0, 20)
      .map(([key, item]) => `${key.replace(/[_-]+/g, " ")}: ${formatClaimOperationsText(item, preferences)}`)
      .join(" · ");
  }
  if (typeof value !== "string") return String(value);
  const raw = value.replace(/\s+/g, " ").trim();
  if (!raw) return "Not supplied";
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw) || /^\d{4}-\d{2}-\d{2}(?:T|\s+)\d{2}:\d{2}:\d{2}/.test(raw)) {
    return formatClaimOperationsDateTime(raw, preferences);
  }
  const zoneSuffix = String.raw`(?:\s+(?:GMT\s*[+-]\s*\d{1,2}(?::?\d{2})?|UTC(?:[+-]\d{2}:?\d{2})?|EAT)(?:\s+\([^)]*\))?)?`;
  const isoTimestamp = new RegExp(String.raw`\b\d{4}-\d{2}-\d{2}(?:T|\s+)\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?${zoneSuffix}(?=$|[\s,;.)])`, "g");
  const naturalTimestamp = new RegExp(String.raw`\b\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}(?:,|·)?\s+\d{1,2}:\d{2}(?::\d{2})?${zoneSuffix}`, "gi");
  const dateOnly = /\b\d{4}-\d{2}-\d{2}\b(?![T\s]\d{2}:\d{2})/g;
  return raw
    .replace(isoTimestamp, (match) => formatClaimOperationsDateTime(match, preferences))
    .replace(naturalTimestamp, (match) => formatClaimOperationsDateTime(match, preferences))
    .replace(dateOnly, (match) => formatClaimOperationsDateTime(match, preferences));
}
