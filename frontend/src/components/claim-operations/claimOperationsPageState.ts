import {
  getWorkspaceAccessErrorMessage,
  resolveWorkspaceAccessError,
} from "@/lib/workspace-access-messaging";

export type ClaimOperationsReadFailure = {
  state: "authorization_restricted" | "service_unavailable";
  context: string;
};

/**
 * Recognize only structured service failures and genuine transport failures.
 * Known execution-scope / feature-not-activated responses stay neutral.
 */
export function isNetworkOrServiceFailure(error: unknown): boolean {
  if (!error || (typeof error !== "object" && typeof error !== "function")) {
    return false;
  }

  const record = error as Record<string, unknown>;
  const payload =
    record.payload && typeof record.payload === "object" && !Array.isArray(record.payload)
      ? record.payload as Record<string, unknown>
      : {};
  const code = String(payload.code ?? record.code ?? "").trim().toLowerCase();

  const neutralUnavailableCodes = new Set([
    "sandbox_claim_isolation_not_available",
    "claim_execution_scope_unavailable",
    "entitlements_v2_disabled",
    "usage_metering_v2_disabled",
  ]);
  if (neutralUnavailableCodes.has(code)) return false;

  const recognizedServiceCodes = new Set([
    "upstream_service_error",
    "service_unavailable",
  ]);
  if (recognizedServiceCodes.has(code)) return true;

  const status = Number(record.status);
  if (Number.isInteger(status) && status >= 500 && status <= 599) {
    return true;
  }

  const message = error instanceof Error
    ? error.message
    : typeof record.message === "string"
      ? record.message
      : "";

  return /failed to fetch|fetch failed|network request failed|networkerror|load failed/i.test(message);
}

/**
 * Converts a read-request failure into a shared page presentation only when
 * the source supplies a structured authorization decision or transient
 * network/service evidence. Other failures remain with the page's existing
 * neutral error handling.
 */
export function resolveClaimOperationsReadFailure(
  error: unknown,
  contextLabel: string,
): ClaimOperationsReadFailure | null {
  const accessFailure = resolveWorkspaceAccessError(error);
  if (accessFailure) {
    const message = getWorkspaceAccessErrorMessage(accessFailure);
    return {
      state: "authorization_restricted",
      context: `${message.description} ${message.nextStep}`,
    };
  }

  if (isNetworkOrServiceFailure(error)) {
    return {
      state: "service_unavailable",
      context: `${contextLabel} could not be retrieved.`,
    };
  }

  return null;
}
