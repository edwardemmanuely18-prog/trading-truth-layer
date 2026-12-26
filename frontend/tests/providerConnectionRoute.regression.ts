import { decodeProviderConnectionRouteParam } from "../src/lib/providerConnectionRoute";

function assertEqual(actual: string, expected: string, message: string): void {
  if (actual !== expected) {
    throw new Error(`${message}: expected "${expected}", received "${actual}"`);
  }
}

function testEncodedCTraderConnectionIdIsDecodedExactlyOnce(): void {
  const rawId = "1:cTrader:Ctrader Primary";
  const encodedRouteParam = encodeURIComponent(rawId);
  assertEqual(
    decodeProviderConnectionRouteParam(encodedRouteParam),
    rawId,
    "The detail route must restore the raw cTrader connection ID",
  );
}

function testAlreadyDecodedConnectionIdRemainsUnchanged(): void {
  const rawId = "1:cTrader:Ctrader Primary";
  assertEqual(
    decodeProviderConnectionRouteParam(rawId),
    rawId,
    "An already-decoded route parameter must remain unchanged",
  );
}

function testOnlyTheFirstDynamicRouteValueIsUsed(): void {
  assertEqual(
    decodeProviderConnectionRouteParam([
      "1%3AcTrader%3ACtrader%20Primary",
      "ignored",
    ]),
    "1:cTrader:Ctrader Primary",
    "Array-shaped route parameter",
  );
}

function testMalformedPercentEscapeDoesNotCrashThePage(): void {
  const malformed = "1:cTrader:Primary%2";
  assertEqual(
    decodeProviderConnectionRouteParam(malformed),
    malformed,
    "Malformed route input should be returned to normal not-found handling",
  );
}

testEncodedCTraderConnectionIdIsDecodedExactlyOnce();
testAlreadyDecodedConnectionIdRemainsUnchanged();
testOnlyTheFirstDynamicRouteValueIsUsed();
testMalformedPercentEscapeDoesNotCrashThePage();

console.log("Provider connection route-parameter regression tests passed.");
