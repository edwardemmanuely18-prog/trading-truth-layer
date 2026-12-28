import { formatNotificationUtcTimestamp } from "../src/lib/notifications-v2-time";

function assertEqual(actual: string, expected: string, label: string): void {
  if (actual !== expected) {
    throw new Error(label + ": expected \"" + expected + "\", received \"" + actual + "\"");
  }
}
function assert(condition: boolean, label: string): void {
  if (!condition) throw new Error(label);
}

const utc = formatNotificationUtcTimestamp("2026-12-28T17:36:41Z", "en-US", "YYYY-MM-DD");
const positiveOffset = formatNotificationUtcTimestamp("2026-12-28T19:36:41+02:00", "en-US", "YYYY-MM-DD");
const negativeOffset = formatNotificationUtcTimestamp("2026-12-28T09:36:41-08:00", "en-US", "YYYY-MM-DD");
const legacyNaiveUtc = formatNotificationUtcTimestamp("2026-12-28T17:36:41", "en-US", "YYYY-MM-DD");

assertEqual(positiveOffset, utc, "positive offsets for the same instant normalize to UTC");
assertEqual(negativeOffset, utc, "negative offsets for the same instant normalize to UTC");
assertEqual(legacyNaiveUtc, utc, "legacy timezone-less notification times default to UTC");
assert(utc.endsWith(" UTC"), "notification timestamps always expose the UTC suffix");
assert(utc.includes("17:36") || utc.includes("5:36 PM"), "notification timestamps show UTC wall-clock time");
assertEqual(
  formatNotificationUtcTimestamp(null, "en-US", "YYYY-MM-DD"),
  "Not recorded UTC",
  "missing notification timestamps remain explicit",
);

console.log("Notifications V2 UTC timestamp regression checks passed.");
