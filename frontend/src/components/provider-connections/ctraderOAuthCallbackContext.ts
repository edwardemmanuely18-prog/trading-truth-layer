export type LegacyCTraderOAuthCallbackContext = {
  workspace_id: number;
  connection_id: string;
  state: string;
};

export type EnrollmentCTraderOAuthCallbackContext = {
  workspace_id: number;
  enrollment_id: string;
  state: string;
};

export type CTraderOAuthCallbackContext =
  | { kind: "legacy"; context: LegacyCTraderOAuthCallbackContext }
  | { kind: "enrollment"; context: EnrollmentCTraderOAuthCallbackContext };

type StoredContext = {
  version: 1;
  expires_at: number;
  kind: CTraderOAuthCallbackContext["kind"];
  context: CTraderOAuthCallbackContext["context"];
};

const CALLBACK_CONTEXT_TTL_MS = 10 * 60 * 1000;
const LOCAL_STORAGE_PREFIX = "ttl_ctrader_oauth_callback_context:";
const SESSION_STORAGE_KEYS = {
  legacy: "ttl_ctrader_oauth_context",
  enrollment: "ttl_ctrader_enrollment_oauth_context",
} as const;

function getBrowserStorage(kind: "localStorage" | "sessionStorage"): Storage | null {
  try {
    if (typeof window === "undefined") return null;
    return window[kind];
  } catch {
    return null;
  }
}

function isValidContext(
  kind: CTraderOAuthCallbackContext["kind"],
  value: unknown,
  expectedState: string,
): value is LegacyCTraderOAuthCallbackContext | EnrollmentCTraderOAuthCallbackContext {
  if (!value || typeof value !== "object") return false;
  const context = value as Record<string, unknown>;
  if (
    typeof context.state !== "string"
    || !context.state
    || context.state !== expectedState
    || !Number.isSafeInteger(Number(context.workspace_id))
    || Number(context.workspace_id) <= 0
  ) {
    return false;
  }
  if (kind === "legacy") {
    return typeof context.connection_id === "string" && context.connection_id.length > 0;
  }
  return typeof context.enrollment_id === "string" && context.enrollment_id.length > 0;
}

function readStoredContext(
  raw: string,
  expectedState: string,
  allowLegacySessionRecord: boolean,
): CTraderOAuthCallbackContext | null {
  try {
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    const kind = parsed.kind;
    if (kind === "legacy" || kind === "enrollment") {
      if (parsed.version !== 1) return null;
      const expiresAt = Number(parsed.expires_at);
      if (!Number.isFinite(expiresAt) || expiresAt <= Date.now()) return null;
      if (!isValidContext(kind, parsed.context, expectedState)) return null;
      return { kind, context: parsed.context } as CTraderOAuthCallbackContext;
    }

    // Backward compatibility for an authorization already in progress when
    // this build is deployed: the previous release stored the context object
    // directly in sessionStorage without an envelope or expiry timestamp.
    if (allowLegacySessionRecord) {
      if (isValidContext("enrollment", parsed, expectedState)) {
        return { kind: "enrollment", context: parsed as EnrollmentCTraderOAuthCallbackContext };
      }
      if (isValidContext("legacy", parsed, expectedState)) {
        return { kind: "legacy", context: parsed as LegacyCTraderOAuthCallbackContext };
      }
    }
  } catch {
    return null;
  }
  return null;
}

function pruneExpiredLocalContexts(storage: Storage): void {
  const now = Date.now();
  const expiredKeys: string[] = [];
  try {
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index);
      if (!key || !key.startsWith(LOCAL_STORAGE_PREFIX)) continue;
      const raw = storage.getItem(key);
      if (!raw) {
        expiredKeys.push(key);
        continue;
      }
      try {
        const parsed = JSON.parse(raw) as { expires_at?: unknown };
        const expiresAt = Number(parsed.expires_at);
        if (!Number.isFinite(expiresAt) || expiresAt <= now) expiredKeys.push(key);
      } catch {
        expiredKeys.push(key);
      }
    }
    expiredKeys.forEach((key) => storage.removeItem(key));
  } catch {
    // Storage is best-effort; the tab-scoped copy remains available.
  }
}

/**
 * Store only the signed, one-time OAuth state and the minimum routing context.
 * sessionStorage preserves the existing same-tab behavior; localStorage is a
 * short-lived, state-keyed fallback when the provider callback opens in a
 * separate tab or browsing context on the same origin. No provider tokens are
 * stored here.
 */
export function rememberCTraderOAuthCallbackContext(
  value: CTraderOAuthCallbackContext,
): void {
  if (!isValidContext(value.kind, value.context, value.context.state)) {
    throw new Error("The cTrader callback context is incomplete.");
  }

  const stored: StoredContext = {
    version: 1,
    expires_at: Date.now() + CALLBACK_CONTEXT_TTL_MS,
    kind: value.kind,
    context: value.context,
  };
  const serialized = JSON.stringify(stored);
  const sessionStorage = getBrowserStorage("sessionStorage");
  const localStorage = getBrowserStorage("localStorage");
  let saved = false;

  try {
    sessionStorage?.setItem(SESSION_STORAGE_KEYS[value.kind], serialized);
    saved = Boolean(sessionStorage);
  } catch {
    // Continue with the cross-tab fallback.
  }

  try {
    if (localStorage) {
      pruneExpiredLocalContexts(localStorage);
      localStorage.setItem(
        LOCAL_STORAGE_PREFIX + encodeURIComponent(value.context.state),
        serialized,
      );
      saved = true;
    }
  } catch {
    // The tab-scoped copy can still complete the standard redirect flow.
  }

  if (!saved) {
    throw new Error("This browser could not preserve the temporary cTrader authorization context. Enable site storage and try again.");
  }
}

/**
 * Consume only the record that matches the exact state returned by Spotware.
 * A callback from another tab cannot select or overwrite a different pending
 * connection/enrollment context.
 */
export function consumeCTraderOAuthCallbackContext(
  returnedState: string,
): CTraderOAuthCallbackContext | null {
  if (!returnedState) return null;

  const sessionStorage = getBrowserStorage("sessionStorage");
  const localStorage = getBrowserStorage("localStorage");
  const localKey = LOCAL_STORAGE_PREFIX + encodeURIComponent(returnedState);
  let matched: CTraderOAuthCallbackContext | null = null;

  for (const kind of ["enrollment", "legacy"] as const) {
    try {
      const raw = sessionStorage?.getItem(SESSION_STORAGE_KEYS[kind]);
      if (!raw) continue;
      const candidate = readStoredContext(raw, returnedState, true);
      if (candidate?.kind === kind) {
        matched = candidate;
        sessionStorage?.removeItem(SESSION_STORAGE_KEYS[kind]);
        break;
      }
    } catch {
      // Try the state-keyed same-origin copy.
    }
  }

  try {
    const raw = localStorage?.getItem(localKey);
    if (!matched && raw) {
      matched = readStoredContext(raw, returnedState, false);
    }
  } catch {
    // The session copy, when available, has already been checked.
  } finally {
    try {
      localStorage?.removeItem(localKey);
    } catch {
      // Expiry pruning will remove an inaccessible stale entry later.
    }
  }

  return matched;
}

/** Clear only the context for the returned OAuth state, not another tab's flow. */
export function clearCTraderOAuthCallbackContext(returnedState?: string): void {
  const sessionStorage = getBrowserStorage("sessionStorage");
  const localStorage = getBrowserStorage("localStorage");

  if (returnedState) {
    try {
      localStorage?.removeItem(LOCAL_STORAGE_PREFIX + encodeURIComponent(returnedState));
    } catch {
      // Best-effort cleanup.
    }
  }

  for (const kind of ["legacy", "enrollment"] as const) {
    try {
      const raw = sessionStorage?.getItem(SESSION_STORAGE_KEYS[kind]);
      if (!raw) continue;
      if (!returnedState || readStoredContext(raw, returnedState, true)?.kind === kind) {
        sessionStorage?.removeItem(SESSION_STORAGE_KEYS[kind]);
      }
    } catch {
      // Best-effort cleanup.
    }
  }
}
