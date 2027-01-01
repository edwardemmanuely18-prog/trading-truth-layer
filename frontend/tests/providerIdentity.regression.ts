import {
  getCanonicalTargetProviders,
  getProviderEngineFromIdentity,
  getLegacyCompatibilityProviders,
  normalizeCanonicalEngineId,
  normalizeIdentityKey,
  resolveProviderIdentity,
} from "../src/lib/providerIdentity";

function assertEqual(actual: unknown, expected: unknown, message: string): void {
  if (actual !== expected) {
    throw new Error(`${message}: expected ${String(expected)}, got ${String(actual)}`);
  }
}

function providerId(value: ReturnType<typeof resolveProviderIdentity>): string | null {
  return value?.kind === "provider" ? value.provider_id : null;
}

function assertThrows(
  run: () => unknown,
  expectedName: string,
  message: string,
): void {
  try {
    run();
  } catch (error) {
    if (error instanceof Error && error.name === expectedName) return;
    throw new Error(`${message}: unexpected error ${String(error)}`);
  }
  throw new Error(`${message}: expected an exception`);
}

assertEqual(normalizeIdentityKey("SS&C Geneva"), "sscgeneva", "provider aliases normalize consistently");
assertEqual(normalizeCanonicalEngineId("desktop_trading_engine"), "desktop_trading", "legacy Desktop engine ID normalizes");
assertEqual(normalizeCanonicalEngineId("gateway_engine"), "gateway", "Gateway engine alias normalizes");
assertEqual(normalizeCanonicalEngineId("unknown_engine"), null, "unknown engine remains unresolved");

const expected: Record<string, string[]> = {
  desktop_trading: ["mt4", "mt5", "ctrader", "ninjatrader"],
  gateway: ["ibkr", "match_trader", "dxtrade", "rithmic", "cqg", "trading_technologies"],
  financial: ["addepar", "fundcount", "simcorp_one", "ss_c_geneva", "bloomberg_aim"],
};
for (const [engine, ids] of Object.entries(expected)) {
  const actual = getCanonicalTargetProviders(engine as "desktop_trading" | "gateway" | "financial")
    .map((item) => item.provider_id)
    .sort();
  assertEqual(JSON.stringify(actual), JSON.stringify([...ids].sort()), `${engine} exact target provider set`);
}

assertEqual(getProviderEngineFromIdentity("MT4"), "desktop_engine", "MT4 maps to Desktop");
assertEqual(getProviderEngineFromIdentity("IBKR Gateway", "gateway"), "gateway", "IBKR canonical Gateway resolution uses explicit engine context");
assertEqual(getProviderEngineFromIdentity("IBKR", "gateway"), "gateway", "plain IBKR resolves to canonical Gateway ownership with context");
assertThrows(
  () => getProviderEngineFromIdentity("IBKR"),
  "AmbiguousProviderIdentityError",
  "IBKR alias shared with a legacy Desktop record requires engine context",
);
assertEqual(getProviderEngineFromIdentity("IBKR Desktop", "desktop_engine"), "desktop_engine", "legacy IBKR Desktop records remain resolvable with engine context");
assertThrows(
  () => getProviderEngineFromIdentity("IBKR Desktop"),
  "AmbiguousProviderIdentityError",
  "legacy IBKR Desktop alias requires the persisted engine",
);
assertEqual(getProviderEngineFromIdentity("Trading Technologies", "gateway"), "gateway", "TT canonical owner is Gateway");
assertEqual(getProviderEngineFromIdentity("Trading Technologies", "desktop_engine"), "desktop_engine", "legacy TT desktop records remain resolvable with engine context");
assertEqual(resolveProviderIdentity("FIX")?.kind, "transport", "FIX is a transport, not a provider");
assertEqual(providerId(resolveProviderIdentity("Trading Technologies", "gateway")), "trading_technologies", "canonical TT identity belongs to Gateway");
assertEqual(providerId(resolveProviderIdentity("Trading Technologies", "desktop_engine")), "trading_technologies_desktop_legacy", "legacy TT Desktop identity is retained");
assertThrows(
  () => getProviderEngineFromIdentity("Trading Technologies"),
  "AmbiguousProviderIdentityError",
  "TT legacy Desktop alias must require persisted engine context",
);

assertThrows(
  () => getProviderEngineFromIdentity("TradeStation"),
  "AmbiguousProviderIdentityError",
  "ambiguous TradeStation must require an engine hint",
);
assertEqual(getProviderEngineFromIdentity("TradeStation", "desktop_engine"), "desktop_engine", "Desktop TradeStation legacy records retain owner context");
assertEqual(getProviderEngineFromIdentity("TradeStation", "gateway"), "gateway", "Gateway TradeStation legacy records retain owner context");
assertThrows(
  () => getProviderEngineFromIdentity("unregistered provider"),
  "UnknownProviderIdentityError",
  "unknown providers fail closed rather than defaulting to Desktop",
);

assertEqual(
  getLegacyCompatibilityProviders("desktop_trading").some((item) => item.provider_id === "trading_technologies_desktop_legacy"),
  true,
  "legacy TT Desktop identity remains available for compatibility",
);

console.log("Canonical provider identity regression tests passed.");
