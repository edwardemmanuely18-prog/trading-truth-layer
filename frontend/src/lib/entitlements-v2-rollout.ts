export type EntitlementsV2RolloutStatus = {
  workspace_id: number;
  enabled: boolean;
};

/**
 * Validate the server-owned Entitlements V2 rollout response.
 * A missing or mismatched value is an error, never an implicit disabled state.
 */
export function parseEntitlementsV2RolloutStatus(
  payload: unknown,
  expectedWorkspaceId: number,
): boolean {
  if (!payload || typeof payload !== "object") {
    throw new Error("Entitlements V2 rollout status response is invalid.");
  }

  const value = payload as Record<string, unknown>;
  if (
    value.workspace_id !== expectedWorkspaceId ||
    typeof value.enabled !== "boolean"
  ) {
    throw new Error("Entitlements V2 rollout status does not match the active workspace.");
  }

  return value.enabled;
}
