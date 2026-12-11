/**
 * Convert a browser datetime-local value into an explicit UTC timestamp.
 *
 * datetime-local values deliberately have no timezone. The browser interprets
 * the selection in its own local IANA timezone; converting through Date keeps
 * the selected instant unambiguous and emits the explicit Z offset required by
 * the IIS temporal API. No server or workspace timezone is guessed.
 */
export function localPickerDateTimeToUtcIso(value) {
  if (value === null || value === undefined || String(value).trim() === "") return undefined;

  const candidate = String(value).trim();
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(candidate);
  if (!match) {
    throw new Error("Choose a valid date and time using the calendar/time picker.");
  }

  const [, yearText, monthText, dayText, hourText, minuteText] = match;
  const year = Number(yearText);
  const month = Number(monthText);
  const day = Number(dayText);
  const hour = Number(hourText);
  const minute = Number(minuteText);

  const parsed = new Date(year, month - 1, day, hour, minute, 0, 0);
  if (
    Number.isNaN(parsed.getTime())
    || parsed.getFullYear() !== year
    || parsed.getMonth() !== month - 1
    || parsed.getDate() !== day
    || parsed.getHours() !== hour
    || parsed.getMinutes() !== minute
  ) {
    throw new Error("The selected local date and time is not valid in this browser timezone.");
  }

  return parsed.toISOString();
}

export function browserIanaTimeZone() {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return typeof zone === "string" && zone.trim() ? zone : "UTC";
  } catch {
    return "UTC";
  }
}
