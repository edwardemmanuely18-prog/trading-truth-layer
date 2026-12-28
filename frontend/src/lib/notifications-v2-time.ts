import { formatWorkspaceDateTime } from "./workspace-time";

const ISO_DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
const ISO_DATETIME_WITHOUT_ZONE = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/;
const EXPLICIT_TIMEZONE = /(?:Z|[+-]\d{2}:?\d{2})$/i;

/**
 * Format TTL workspace notifications using the canonical UTC instant.
 *
 * API datetimes are emitted with an explicit UTC offset. Older timezone-less
 * ISO values are interpreted as UTC for backwards compatibility, never as the
 * browser's local timezone. The suffix is always visible to the recipient.
 */
export function formatNotificationUtcTimestamp(
  value: string | null | undefined,
  locale?: string,
  dateFormat?: string,
): string {
  if (value == null || value.trim() === "") return "Not recorded UTC";

  let normalized = value.trim();
  if (ISO_DATE_ONLY.test(normalized)) {
    normalized += "T00:00:00.000Z";
  } else {
    normalized = normalized.replace(" ", "T");
    if (ISO_DATETIME_WITHOUT_ZONE.test(normalized) && !EXPLICIT_TIMEZONE.test(normalized)) {
      normalized += "Z";
    }
  }

  return formatWorkspaceDateTime(
    normalized,
    "UTC",
    { dateStyle: "medium", timeStyle: "short" },
    locale,
    dateFormat,
  ) + " UTC";
}
