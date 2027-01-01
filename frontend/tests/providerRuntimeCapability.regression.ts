import {
  evaluateProviderRuntimeReadiness,
  getProviderRuntimeCapability,
  getProviderRuntimeCapabilityCatalogue,
} from "../src/lib/providerRuntimeCapability";

function assertEqual(actual: unknown, expected: unknown, message: string): void {
  if (actual !== expected) {
    throw new Error(`${message}: expected ${String(expected)}, got ${String(actual)}`);
  }
}

function assert(condition: boolean, message: string): void {
  if (!condition) throw new Error(message);
}

const catalogue = getProviderRuntimeCapabilityCatalogue();
assertEqual(catalogue.providers.length, 28, "capability catalogue covers all canonical providers");
assertEqual(catalogue.transports.length, 5, "capability catalogue covers all Gateway transports");

for (const [provider, engine, providerId] of [
  ["MT4", "desktop_trading", "mt4"],
  ["MetaTrader 5", "desktop_trading", "mt5"],
  ["cTrader", "desktop_trading", "ctrader"],
  ["IBKR Gateway", "gateway", "ibkr"],
  ["SWIFT", "financial", "swift"],
] as const) {
  const readiness = evaluateProviderRuntimeReadiness(provider, engine);
  assertEqual(readiness.provider_id, providerId, `${provider} canonical ID`);
  assertEqual(readiness.readiness_state, "adapter_contract_verified", `${provider} readiness`);
  assertEqual(readiness.connection_test_eligible, true, `${provider} test eligibility`);
  assertEqual(readiness.new_connection_eligible, true, `${provider} create eligibility`);
  assertEqual(readiness.runtime_registered, false, `${provider} runtime remains independently unregistered`);
  assertEqual(readiness.live_provider_connection, "not_verified", `${provider} does not claim live verification`);
  assert(readiness.verification_evidence.length > 0, `${provider} includes evidence references`);
}

const gatewayLegacyAdapters = ["Binance", "Bybit", "Kraken", "TradeStation"];
for (const provider of gatewayLegacyAdapters) {
  const readiness = evaluateProviderRuntimeReadiness(provider, "gateway");
  assertEqual(readiness.readiness_state, "verification_pending", `${provider} is pending verification`);
  assertEqual(readiness.new_connection_eligible, false, `${provider} remains blocked`);
}

const planned = evaluateProviderRuntimeReadiness("CQG", "gateway");
assertEqual(planned.readiness_state, "not_implemented", "planned CQG adapter is absent");
assertEqual(planned.new_connection_eligible, false, "planned provider cannot be newly connected");

const legacyOnly = evaluateProviderRuntimeReadiness("IBKR Desktop", "desktop_trading");
assertEqual(legacyOnly.new_connection_eligible, false, "retired Desktop IBKR identity is not enrollable");

const bankCompatibility = evaluateProviderRuntimeReadiness("Bank", "financial");
assertEqual(bankCompatibility.readiness_state, "compatibility_only", "Bank is explicitly compatibility-only");
assertEqual(bankCompatibility.new_connection_eligible, false, "Bank placeholder is not enrollable");

const fix = evaluateProviderRuntimeReadiness("FIX", "gateway");
assertEqual(fix.identity_kind, "transport", "FIX resolves as transport");
assertEqual(fix.readiness_state, "transport_only", "FIX remains a transport profile");
assertEqual(fix.new_connection_eligible, false, "transport cannot become provider connection");

const unknown = evaluateProviderRuntimeReadiness("Not A Provider", "gateway");
assertEqual(unknown.readiness_state, "unknown", "unknown identity is explicit");
assertEqual(unknown.new_connection_eligible, false, "unknown identity fails closed");

assertEqual(
  getProviderRuntimeCapability("IBKR", "gateway")?.provider_id,
  "ibkr",
  "canonical capability lookup resolves provider aliases",
);
assertEqual(
  getProviderRuntimeCapability("FIX", "gateway"),
  null,
  "transport identities do not resolve to provider capability records",
);

console.log("Provider runtime capability readiness regression tests passed.");
