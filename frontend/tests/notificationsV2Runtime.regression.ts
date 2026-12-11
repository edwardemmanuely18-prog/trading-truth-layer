import {
  chooseNotificationToastOwner,
  MAX_VISIBLE_NOTIFICATION_TOASTS,
  normalizeNotificationUnreadCount,
  NOTIFICATION_TOAST_AUTO_DISMISS_MS,
  shouldShowNotificationToast,
} from "../src/lib/notifications-v2-runtime-contracts";

function assertEqual<T>(actual: T, expected: T, label: string): void {
  if (actual !== expected) {
    throw new Error(`${label}: expected ${String(expected)}, received ${String(actual)}`);
  }
}

function assert(condition: boolean, label: string): void {
  if (!condition) throw new Error(label);
}

assertEqual(chooseNotificationToastOwner([
  { tabId: "tab-b", visible: true },
  { tabId: "tab-a", visible: true },
]), "tab-a", "toast owner is deterministic across visible tabs");
assertEqual(chooseNotificationToastOwner([
  { tabId: "tab-a", visible: false },
  { tabId: "tab-b", visible: false },
]), null, "hidden tabs do not claim toast ownership");
assertEqual(chooseNotificationToastOwner([
  { tabId: "tab-b", visible: true },
  { tabId: "tab-a", visible: false },
]), "tab-b", "visible tab wins over hidden tab");
assert(shouldShowNotificationToast("UNREAD"), "unread notifications may show a toast");
assert(!shouldShowNotificationToast("READ"), "read notifications must not show a toast");
assert(!shouldShowNotificationToast("ARCHIVED"), "archived notifications must not show a toast");
assertEqual(normalizeNotificationUnreadCount(4.9), 4, "unread count is an integer");
assertEqual(normalizeNotificationUnreadCount(-1), 0, "negative unread count is rejected");
assertEqual(normalizeNotificationUnreadCount(Number.NaN), 0, "invalid unread count is rejected");
assertEqual(NOTIFICATION_TOAST_AUTO_DISMISS_MS, 6000, "toast auto-dismiss duration");
assertEqual(MAX_VISIBLE_NOTIFICATION_TOASTS, 3, "maximum visible toast stack");

console.log("Notifications V2 global runtime contract regression checks passed.");
