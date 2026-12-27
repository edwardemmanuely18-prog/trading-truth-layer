export type FeedbackTimestamp = string | Date | null | undefined;

const ISO_DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
const ISO_DATETIME_WITHOUT_ZONE = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/;
const EXPLICIT_TIMEZONE = /(?:Z|[+-]\d{2}:?\d{2})$/i;

/**
 * Parse a Feedback Centre timestamp as an instant.
 *
 * API timestamps normally include Z or an explicit offset. For legacy ISO
 * datetime strings without an offset, TTL's canonical default is UTC, so add
 * Z instead of letting the browser interpret the value in its local timezone.
 * Date-only values are also treated as UTC calendar dates.
 */
function parseFeedbackTimestamp(value: FeedbackTimestamp): Date | null {
  if (value == null || value === "") return null;

  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : value;
  }

  const trimmed = value.trim();
  if (!trimmed) return null;

  let normalized = trimmed;
  if (ISO_DATE_ONLY.test(normalized)) {
    normalized = normalized + "T00:00:00.000Z";
  } else {
    normalized = normalized.replace(" ", "T");
    if (ISO_DATETIME_WITHOUT_ZONE.test(normalized) && !EXPLICIT_TIMEZONE.test(normalized)) {
      normalized += "Z";
    }
  }

  // JavaScript Date stores milliseconds; truncate excess precision before parsing.
  normalized = normalized.replace(/(\.\d{3})\d+(?=(?:Z|[+-]\d{2}:?\d{2})?$)/i, "$1");

  const parsed = new Date(normalized);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/**
 * Format a date/time in TTL's canonical timezone, regardless of browser locale.
 * The visible UTC suffix is intentional: it makes the rendered timezone explicit.
 */
export function formatFeedbackUtcDateTime(value: FeedbackTimestamp): string {
  const parsed = parseFeedbackTimestamp(value);
  if (!parsed) return "—";

  try {
    const formatted = new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "medium",
      timeZone: "UTC",
    }).format(parsed);
    return formatted + " UTC";
  } catch {
    return parsed.toISOString().replace("T", " ").replace(/\.\d{3}Z$/, " UTC");
  }
}

/**
 * Format a UTC date bucket (for example an intelligence daily-trend key).
 * Date-only values are treated as midnight UTC and carry an explicit UTC label.
 */
export function formatFeedbackUtcDate(value: FeedbackTimestamp): string {
  const parsed = parseFeedbackTimestamp(value);
  if (!parsed) return "—";

  try {
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeZone: "UTC",
    }).format(parsed) + " UTC";
  } catch {
    return parsed.toISOString().slice(0, 10) + " UTC";
  }
}
