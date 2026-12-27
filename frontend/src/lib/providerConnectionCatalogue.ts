// These are the desktop providers with a complete live-domain workflow.
const LIVE_DESKTOP_PROVIDER_KEYS = new Set([
  "ctrader",
  "metatrader4",
  "mt4",
  "metatrader5",
  "mt5",
]);

export function normalizeProviderCatalogueKey(value: string): string {
  return String(value || "").trim().toLowerCase().replace(/[\s_-]+/g, "");
}

export function isLiveDesktopProviderName(value: string): boolean {
  return LIVE_DESKTOP_PROVIDER_KEYS.has(normalizeProviderCatalogueKey(value));
}
