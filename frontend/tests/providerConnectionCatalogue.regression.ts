import { isLiveDesktopProviderName, normalizeProviderCatalogueKey } from "../src/lib/providerConnectionCatalogue";

function assertEqual(actual: unknown, expected: unknown, message: string): void {
  if (actual !== expected) throw new Error(`${message}: expected ${String(expected)}, got ${String(actual)}`);
}

assertEqual(normalizeProviderCatalogueKey("MetaTrader 5"), "metatrader5", "spaces normalize");
assertEqual(normalizeProviderCatalogueKey("MetaTrader_5"), "metatrader5", "underscores normalize");
assertEqual(normalizeProviderCatalogueKey("MetaTrader-5"), "metatrader5", "hyphens normalize");
assertEqual(isLiveDesktopProviderName("MetaTrader 5"), true, "MT5 is visible");
assertEqual(isLiveDesktopProviderName("MT5"), true, "MT5 alias is visible");
assertEqual(isLiveDesktopProviderName("cTrader"), true, "cTrader remains visible");
assertEqual(isLiveDesktopProviderName("MetaTrader 4"), true, "MT4 is visible");
assertEqual(isLiveDesktopProviderName("MetaTrader4"), true, "MT4 compact spelling is visible");
assertEqual(isLiveDesktopProviderName("MT4"), true, "MT4 alias is visible");
assertEqual(isLiveDesktopProviderName("NinjaTrader"), false, "unreleased providers remain hidden");

console.log("Provider catalogue visibility regression tests passed.");
