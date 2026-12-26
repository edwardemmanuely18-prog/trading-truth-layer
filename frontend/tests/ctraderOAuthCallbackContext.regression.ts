import {
  clearCTraderOAuthCallbackContext,
  consumeCTraderOAuthCallbackContext,
  rememberCTraderOAuthCallbackContext,
} from "../src/components/provider-connections/ctraderOAuthCallbackContext";

class MemoryStorage {
  private readonly values = new Map<string, string>();

  get length(): number {
    return this.values.size;
  }

  clear(): void {
    this.values.clear();
  }

  getItem(key: string): string | null {
    return this.values.has(key) ? this.values.get(key)! : null;
  }

  key(index: number): string | null {
    return [...this.values.keys()][index] ?? null;
  }

  removeItem(key: string): void {
    this.values.delete(key);
  }

  setItem(key: string, value: string): void {
    this.values.set(key, String(value));
  }

  entries(): Array<[string, string]> {
    return [...this.values.entries()];
  }
}

const sharedLocalStorage = new MemoryStorage();
let currentSessionStorage = new MemoryStorage();

Object.defineProperty(globalThis, "window", {
  configurable: true,
  value: {
    get localStorage() {
      return sharedLocalStorage;
    },
    get sessionStorage() {
      return currentSessionStorage;
    },
  },
});

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

function assertEqual<T>(actual: T, expected: T, message: string): void {
  if (actual !== expected) {
    throw new Error(`${message}: expected ${String(expected)}, received ${String(actual)}`);
  }
}

function resetStorage(): void {
  sharedLocalStorage.clear();
  currentSessionStorage = new MemoryStorage();
}

function findContextKey(state: string): string {
  const key = sharedLocalStorage.entries().find(([candidate]) =>
    candidate.endsWith(encodeURIComponent(state)),
  )?.[0];
  assert(key, "Expected a state-keyed localStorage context to be saved.");
  return key;
}

function testSameTabLegacyReauthorizationIsConsumedFromSessionStorage(): void {
  resetStorage();
  rememberCTraderOAuthCallbackContext({
    kind: "legacy",
    context: {
      workspace_id: 17,
      connection_id: "17:cTrader:Primary",
      state: "signed-legacy-state",
    },
  });

  const localKey = findContextKey("signed-legacy-state");
  const consumed = consumeCTraderOAuthCallbackContext("signed-legacy-state");
  assert(consumed?.kind === "legacy", "Expected the legacy callback context.");
  assertEqual(consumed.context.connection_id, "17:cTrader:Primary", "Legacy connection identity");
  assertEqual(
    currentSessionStorage.getItem("ttl_ctrader_oauth_context"),
    null,
    "Same-tab session context must be consumed",
  );
  assertEqual(sharedLocalStorage.getItem(localKey), null, "Local fallback must be removed after consumption");
}

function testCallbackInAnotherTabRecoversEnrollmentByExactState(): void {
  resetStorage();
  rememberCTraderOAuthCallbackContext({
    kind: "enrollment",
    context: {
      workspace_id: 23,
      enrollment_id: "enrollment-23",
      state: "signed-enrollment-state",
    },
  });

  // Simulate a provider returning into a new tab: sessionStorage is new,
  // while same-origin localStorage remains shared.
  currentSessionStorage = new MemoryStorage();
  const localKey = findContextKey("signed-enrollment-state");
  const consumed = consumeCTraderOAuthCallbackContext("signed-enrollment-state");
  assert(consumed?.kind === "enrollment", "Expected cross-tab enrollment recovery.");
  assertEqual(consumed.context.enrollment_id, "enrollment-23", "Enrollment identity");
  assertEqual(sharedLocalStorage.getItem(localKey), null, "Cross-tab fallback must be consumed once");
}

function testWrongStateCannotConsumeAnotherAuthorizationContext(): void {
  resetStorage();
  rememberCTraderOAuthCallbackContext({
    kind: "legacy",
    context: {
      workspace_id: 31,
      connection_id: "31:cTrader:Protected",
      state: "correct-state",
    },
  });

  currentSessionStorage = new MemoryStorage();
  assertEqual(consumeCTraderOAuthCallbackContext("attacker-state"), null, "Mismatched state must not resolve");
  assert(sharedLocalStorage.getItem(findContextKey("correct-state")) !== null, "Mismatched callback must not consume the valid context");

  const valid = consumeCTraderOAuthCallbackContext("correct-state");
  assert(valid?.kind === "legacy", "The matching callback must still be able to consume the context");
  assertEqual(valid.context.connection_id, "31:cTrader:Protected", "Exact state routing");
}

function testExpiredContextIsRejectedAndRemoved(): void {
  resetStorage();
  rememberCTraderOAuthCallbackContext({
    kind: "legacy",
    context: {
      workspace_id: 41,
      connection_id: "41:cTrader:Expired",
      state: "expired-state",
    },
  });

  const key = findContextKey("expired-state");
  const parsed = JSON.parse(sharedLocalStorage.getItem(key) || "{}") as { expires_at: number };
  sharedLocalStorage.setItem(key, JSON.stringify({ ...parsed, expires_at: Date.now() - 1 }));
  currentSessionStorage = new MemoryStorage();

  assertEqual(consumeCTraderOAuthCallbackContext("expired-state"), null, "Expired state must not be accepted");
  assertEqual(sharedLocalStorage.getItem(key), null, "Expired state record must be deleted");
}

function testLegacySessionRecordSurvivesDeploymentDuringAnInFlightAuthorization(): void {
  resetStorage();
  currentSessionStorage.setItem("ttl_ctrader_enrollment_oauth_context", JSON.stringify({
    workspace_id: 51,
    enrollment_id: "in-flight-enrollment",
    state: "pre-deployment-state",
  }));

  const consumed = consumeCTraderOAuthCallbackContext("pre-deployment-state");
  assert(consumed?.kind === "enrollment", "Old sessionStorage records must remain compatible during rollout");
  assertEqual(consumed.context.enrollment_id, "in-flight-enrollment", "In-flight enrollment identity");
}

function testCleanupDoesNotRemoveAnotherTabStateKey(): void {
  resetStorage();
  rememberCTraderOAuthCallbackContext({
    kind: "legacy",
    context: { workspace_id: 61, connection_id: "61:cTrader:One", state: "state-one" },
  });
  rememberCTraderOAuthCallbackContext({
    kind: "legacy",
    context: { workspace_id: 62, connection_id: "62:cTrader:Two", state: "state-two" },
  });

  clearCTraderOAuthCallbackContext("state-one");
  assert(sharedLocalStorage.getItem(findContextKey("state-two")) !== null, "Cleaning one callback must preserve another state");
  assertEqual(consumeCTraderOAuthCallbackContext("state-one"), null, "Cleaned state must no longer be recoverable");
  assertEqual(consumeCTraderOAuthCallbackContext("state-two")?.kind, "legacy", "Other callback remains recoverable");
}

testSameTabLegacyReauthorizationIsConsumedFromSessionStorage();
testCallbackInAnotherTabRecoversEnrollmentByExactState();
testWrongStateCannotConsumeAnotherAuthorizationContext();
testExpiredContextIsRejectedAndRemoved();
testLegacySessionRecordSurvivesDeploymentDuringAnInFlightAuthorization();
testCleanupDoesNotRemoveAnotherTabStateKey();

console.log("cTrader OAuth callback-context regression tests passed.");
