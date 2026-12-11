export type RegionalTimePreferenceSource = {
  timezone?: string | null;
  locale?: string | null;
  dateFormat?: string | null;
} | null | undefined;

export type ResolvedRegionalTimePreferences = {
  timezone: string;
  locale: string;
  dateFormat: string;
};

const DEFAULT_PUBLIC_TIMEZONE = "UTC";
const DEFAULT_PUBLIC_LOCALE = "en-US";
const DEFAULT_PUBLIC_DATE_FORMAT = "YYYY-MM-DD";
const PUBLIC_DISPLAY_TIMEZONE = "UTC";

/**
 * Resolve display preferences without requiring an authenticated workspace.
 * Workspace preferences win when a provider exists; public/standalone routes
 * use an explicit UTC fallback instead of throwing or inferring a workspace.
 */
export function resolveRegionalTimePreferences(
  source: RegionalTimePreferenceSource,
  fallbackTimezone?: string | null,
): ResolvedRegionalTimePreferences {
  return {
    timezone: source?.timezone?.trim() || fallbackTimezone?.trim() || DEFAULT_PUBLIC_TIMEZONE,
    locale: source?.locale?.trim() || DEFAULT_PUBLIC_LOCALE,
    dateFormat: source?.dateFormat?.trim() || DEFAULT_PUBLIC_DATE_FORMAT,
  };
}

function isValidCalendarDate(year: number, month: number, day: number): boolean {
  if (month < 1 || month > 12 || day < 1 || day > 31) return false;
  const parsed = new Date(Date.UTC(year, month - 1, day));
  return parsed.getUTCFullYear() === year &&
    parsed.getUTCMonth() === month - 1 &&
    parsed.getUTCDate() === day;
}

function formatDateOnlyUtc(year: number, month: number, day: number): string {
  const date = new Date(Date.UTC(year, month - 1, day));
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC",
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(date);
}

function formatInstant(value: Date, timeZone = PUBLIC_DISPLAY_TIMEZONE): string {
  try {
    const rendered = new Intl.DateTimeFormat("en-GB", {
      timeZone,
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).format(value);
    const eatZones = ["Africa/Nairobi", "Africa/Dar_es_Salaam", "Africa/Kampala"];
    const suffix = eatZones.includes(timeZone) ? "EAT" : timeZone;
    return `${rendered} ${suffix}`;
  } catch {
    return "Date unavailable";
  }
}

function parseEpoch(value: unknown): Date | null {
  let numeric: number | null = null;
  if (typeof value === "number" && Number.isFinite(value)) {
    numeric = value;
  } else if (typeof value === "string" && /^-?\d{9,13}(?:\.\d+)?$/.test(value.trim())) {
    numeric = Number(value.trim());
  }
  if (numeric === null || !Number.isFinite(numeric)) return null;
  const milliseconds = Math.abs(numeric) < 100_000_000_000 ? numeric * 1000 : numeric;
  const parsed = new Date(milliseconds);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/**
 * Format public timestamp inputs without ever echoing raw epoch or malformed
 * values. Supports ISO date-only, timezone-qualified ISO instants, Unix
 * seconds, and Unix milliseconds. Unqualified wall-clock timestamps remain
 * explicit about their missing timezone rather than being silently inferred.
 */
export function formatPublicDateValue(value: unknown, displayTimezone = PUBLIC_DISPLAY_TIMEZONE): string {
  if (value === null || value === undefined || value === "") return "Not supplied";

  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? "Date unavailable" : formatInstant(value, displayTimezone);
  }

  const raw = String(value).trim();
  if (!raw) return "Not supplied";

  const epoch = parseEpoch(value);
  if (epoch) return formatInstant(epoch, displayTimezone);

  const dateOnlyMatch = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw);
  if (dateOnlyMatch) {
    const year = Number(dateOnlyMatch[1]);
    const month = Number(dateOnlyMatch[2]);
    const day = Number(dateOnlyMatch[3]);
    return isValidCalendarDate(year, month, day)
      ? formatDateOnlyUtc(year, month, day)
      : "Date unavailable";
  }

  const unqualifiedDateTime = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?$/.exec(raw);
  if (unqualifiedDateTime) {
    const [, yearText, monthText, dayText, hourText, minuteText, secondText] = unqualifiedDateTime;
    const year = Number(yearText);
    const month = Number(monthText);
    const day = Number(dayText);
    const hour = Number(hourText);
    const minute = Number(minuteText);
    const second = Number(secondText ?? 0);
    if (!isValidCalendarDate(year, month, day) || hour > 23 || minute > 59 || second > 59) {
      return "Date unavailable";
    }
    const date = formatDateOnlyUtc(year, month, day);
    const clock = `${hourText}:${minuteText}${secondText ? `:${secondText}` : ""}`;
    return `${date}, ${clock} · Timezone not supplied`;
  }

  const hasExplicitTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw);
  if (hasExplicitTimezone) {
    const parsed = new Date(raw);
    return Number.isNaN(parsed.getTime()) ? "Date unavailable" : formatInstant(parsed, displayTimezone);
  }

  // Support non-ISO date strings only when their timezone is explicit. Without
  // an offset, a browser-local interpretation would be an invented fact.
  return "Date unavailable";
}

/** Remove internal readiness labels while preserving the underlying state. */
export function normalizePublicLabelSource(value: unknown): string {
  return String(value ?? "").replace(
    /\bV2[\s_-]+SCORE[\s_-]+READY\b/gi,
    "Score Ready",
  );
}
