export type WorkspaceDateTimeOptions = Intl.DateTimeFormatOptions;

export type WorkspaceDatePreferences = {
  timezone: string;
  locale?: string;
  dateFormat?: string;
};

const SUPPORTED_DATE_FORMATS = new Set([
  "YYYY-MM-DD",
  "DD/MM/YYYY",
  "MM/DD/YYYY",
  "DD.MM.YYYY",
  "DD-MM-YYYY",
  "YYYY/MM/DD",
  "DD MMM YYYY",
  "MMM DD, YYYY",
  "DD MMMM YYYY",
]);

function safeLocale(locale?: string): string {
  if (!locale || locale === "English") return "en-US";
  try {
    return Intl.getCanonicalLocales(locale)[0] ?? "en-US";
  } catch {
    return "en-US";
  }
}

function safeDateFormat(dateFormat?: string): string {
  return dateFormat && SUPPORTED_DATE_FORMATS.has(dateFormat) ? dateFormat : "YYYY-MM-DD";
}

function asValidDate(value: string | Date | null | undefined): Date | null {
  if (value == null || value === "") return null;
  const parsed = value instanceof Date ? value : new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function formatDateParts(parts: Record<string, string>, locale: string, dateFormat: string): string {
  const year = parts.year;
  const month = parts.month;
  const day = parts.day;
  const monthDate = new Date(Date.UTC(Number(year), Math.max(0, Number(month) - 1), 1));
  const monthShort = new Intl.DateTimeFormat(locale, {
    calendar: "gregory", month: "short", timeZone: "UTC",
  }).format(monthDate);
  const monthLong = new Intl.DateTimeFormat(locale, {
    calendar: "gregory", month: "long", timeZone: "UTC",
  }).format(monthDate);
  const values: Record<string, string> = { YYYY: year, MM: month, DD: day, MMM: monthShort, MMMM: monthLong };
  return dateFormat.replace(/YYYY|MMMM|MMM|MM|DD/g, (token) => values[token] ?? token);
}

function instantDateParts(value: Date, timezone: string, locale: string): Record<string, string> {
  const formatter = new Intl.DateTimeFormat(locale, {
    calendar: "gregory", timeZone: timezone || "UTC", year: "numeric", month: "2-digit", day: "2-digit",
  });
  return Object.fromEntries(
    formatter.formatToParts(value)
      .filter((part) => part.type === "year" || part.type === "month" || part.type === "day")
      .map((part) => [part.type, part.value]),
  );
}

function dateOnlyParts(value: string, locale: string): Record<string, string> | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim());
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const parsed = new Date(Date.UTC(year, month - 1, day));
  if (parsed.getUTCFullYear() !== year || parsed.getUTCMonth() !== month - 1 || parsed.getUTCDate() !== day) return null;
  return instantDateParts(parsed, "UTC", locale);
}

export function formatWorkspaceDateOnly(
  value: string | null | undefined,
  timezone: string,
  locale?: string,
  dateFormat?: string,
): string {
  if (!value) return "Not recorded";
  const resolvedLocale = safeLocale(locale);
  const parts = dateOnlyParts(value, resolvedLocale);
  if (parts) return formatDateParts(parts, resolvedLocale, safeDateFormat(dateFormat));
  return formatWorkspaceDateTime(value, timezone, { dateStyle: "medium" }, resolvedLocale, dateFormat);
}

export function formatWorkspaceDateTime(
  value: string | Date | null | undefined,
  timezone: string,
  options: WorkspaceDateTimeOptions = { dateStyle: "medium", timeStyle: "short" },
  locale?: string,
  dateFormat?: string,
): string {
  if (value == null || value === "") return "Not recorded";
  const parsed = asValidDate(value);
  if (!parsed) return typeof value === "string" ? value : "Date unavailable";
  const resolvedLocale = safeLocale(locale);
  const resolvedTimezone = timezone || "UTC";
  const includesDate = Boolean(options.dateStyle || options.year || options.month || options.day || options.weekday || options.era);
  if (dateFormat && includesDate) {
    try {
      const date = formatDateParts(instantDateParts(parsed, resolvedTimezone, resolvedLocale), resolvedLocale, safeDateFormat(dateFormat));
      const timeOptions: Intl.DateTimeFormatOptions = { ...options };
      delete timeOptions.dateStyle;
      delete timeOptions.year;
      delete timeOptions.month;
      delete timeOptions.day;
      delete timeOptions.weekday;
      delete timeOptions.era;
      const includesTime = Boolean(timeOptions.timeStyle || timeOptions.hour || timeOptions.minute || timeOptions.second || timeOptions.fractionalSecondDigits);
      if (!includesTime) return date;
      const time = new Intl.DateTimeFormat(resolvedLocale, { ...timeOptions, timeZone: resolvedTimezone }).format(parsed);
      return `${date}, ${time}`;
    } catch {
      return parsed.toISOString();
    }
  }
  try {
    return new Intl.DateTimeFormat(locale, { ...options, timeZone: resolvedTimezone }).format(parsed);
  } catch {
    return parsed.toISOString();
  }
}

export function formatWorkspaceTime(
  value: string | Date | null | undefined,
  timezone: string,
  locale?: string,
): string {
  return formatWorkspaceDateTime(value, timezone, { timeStyle: "short" }, locale);
}

export function formatWorkspaceDateTimeWithPreferences(
  value: string | Date | null | undefined,
  preferences: WorkspaceDatePreferences,
  options: WorkspaceDateTimeOptions = { dateStyle: "medium", timeStyle: "short" },
): string {
  return formatWorkspaceDateTime(value, preferences.timezone, options, preferences.locale, preferences.dateFormat);
}
