const DATE_ONLY_FIELD = /(?:_date|period_start|period_end|vintage_date|cutoff_date)$/i;
const ISO_DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
const ISO_TIMESTAMP = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?$/i;
const EXPLICIT_ZONE = /(?:Z|[+-]\d{2}:?\d{2})$/i;
const SOURCE_TIME_FIELD = /(?:event|effective|window|starts|ends|observed|published|vintage|as_of|cutoff|available)/i;

function isRecord(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

export function recordTimezone(record, fallback) {
  const candidates = [record?.source_timezone, record?.timezone, record?.cutoff_timezone, record?.calendar_timezone, fallback];
  for (const candidate of candidates) {
    if (typeof candidate !== "string" || !candidate.trim()) continue;
    try {
      new Intl.DateTimeFormat("en-GB", { timeZone: candidate }).format(0);
      return candidate;
    } catch {
      // Ignore malformed/non-IANA labels; do not silently reinterpret them.
    }
  }
  return undefined;
}

/**
 * Convert ISO temporal fields to readable UI text.
 * Explicit timestamps are formatted in the source timezone for event/availability fields,
 * otherwise in the browser timezone. Date-only fields remain date-only.
 * Naive datetimes preserve their wall-clock text and explicitly disclose the missing zone.
 */
export function formatTemporalValue(value, fieldName, record, inheritedTimezone) {
  if (typeof value !== "string") return null;
  const raw = value.trim();
  if (!raw) return null;

  const isDateOnly = ISO_DATE_ONLY.test(raw) && DATE_ONLY_FIELD.test(String(fieldName || ""));
  const isTimestamp = ISO_TIMESTAMP.test(raw);
  if (!isDateOnly && !isTimestamp) return null;

  const hasExplicitZone = isTimestamp && EXPLICIT_ZONE.test(raw);
  let parsed;
  if (isDateOnly) {
    parsed = new Date(`${raw}T00:00:00Z`);
  } else if (hasExplicitZone) {
    parsed = new Date(raw);
  } else {
    const parts = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?$/.exec(raw);
    if (!parts) return null;
    // Keep naive source wall-clock exactly as supplied. Do not assume UTC or browser time.
    const milliseconds = Number((parts[7] || "0").slice(0, 3).padEnd(3, "0"));
    parsed = new Date(Date.UTC(
      Number(parts[1]), Number(parts[2]) - 1, Number(parts[3]),
      Number(parts[4]), Number(parts[5]), Number(parts[6] || 0), milliseconds,
    ));
  }
  if (Number.isNaN(parsed.getTime())) return null;

  if (!isDateOnly && !hasExplicitZone) {
    const wallClock = new Intl.DateTimeFormat("en-GB", {
      day: "2-digit", month: "short", year: "numeric",
      hour: "2-digit", minute: "2-digit", second: "2-digit",
      hourCycle: "h23", timeZone: "UTC",
    }).format(parsed);
    return `${wallClock} (timezone not supplied)`;
  }

  const timeZone = isDateOnly
    ? "UTC"
    : (SOURCE_TIME_FIELD.test(String(fieldName || "")) ? recordTimezone(record, inheritedTimezone) : undefined);
  const options = isDateOnly
    ? { day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" }
    : {
        day: "2-digit", month: "short", year: "numeric",
        hour: "2-digit", minute: "2-digit", second: "2-digit",
        hourCycle: "h23", timeZoneName: "short",
        ...(timeZone ? { timeZone } : {}),
      };
  try {
    return new Intl.DateTimeFormat("en-GB", options).format(parsed);
  } catch {
    return hasExplicitZone ? parsed.toISOString() : `${raw.replace("T", " ")} (timezone not supplied)`;
  }
}

export function formatDetailLabel(key) {
  return String(key || "")
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replaceAll("_", " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^\w/, (letter) => letter.toUpperCase());
}
