export const NOTIFICATION_TOAST_AUTO_DISMISS_MS = 6_000;
export const MAX_VISIBLE_NOTIFICATION_TOASTS = 3;

export type NotificationToastClaim = { tabId: string; visible: boolean };

/**
 * Select one visible tab deterministically so the same notification does not
 * create duplicate toast popups across simultaneously open workspace tabs.
 */
export function chooseNotificationToastOwner(
  claims: readonly NotificationToastClaim[],
): string | null {
  const eligible = claims
    .filter((claim) => typeof claim.tabId === "string" && claim.tabId.length > 0 && claim.visible)
    .map((claim) => claim.tabId)
    .sort();
  return eligible.length > 0 ? eligible[0] : null;
}

export function shouldShowNotificationToast(recipientState: string): boolean {
  return recipientState === "UNREAD";
}

export function normalizeNotificationUnreadCount(value: unknown): number {
  if (typeof value !== "number" || !Number.isFinite(value) || value <= 0) return 0;
  return Math.min(Number.MAX_SAFE_INTEGER, Math.floor(value));
}
