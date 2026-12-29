export type ClaimLifecycleAction = "verify" | "publish" | "lock";

export type ClaimLifecycleAuthorization = {
  membership_status: string;
  domain_access: { claim_operations?: string };
  elevated_actions: Array<[string, string]>;
  resource_domain_access: Array<{
    domain: string;
    scope_kind: string;
    resource_kind: string;
    resource_id: string;
    access_level: string;
  }>;
  resource_scoped_actions: Array<[string, string, string, string, string]>;
  capabilities: string[];
};

const REQUIRED_ACTION: Record<ClaimLifecycleAction, string> = {
  verify: "approve",
  publish: "publish",
  lock: "lock",
};

const ACCESS_RANK: Record<string, number> = {
  no_access: 0,
  read_only: 1,
  operating: 2,
};

/**
 * Client-side visibility check for the claim lifecycle controls.
 *
 * This is deliberately fail-closed and mirrors the backend's three independent
 * gates: claims.manage, exact-or-inherited Claim Operations Operating access,
 * and a separately effective elevated action. Backend Authorization V2 remains
 * authoritative; this helper never grants or persists any permission.
 */
export function hasClaimLifecycleAuthorization(
  authorization: ClaimLifecycleAuthorization | null | undefined,
  action: ClaimLifecycleAction,
  claimId: number | string,
): boolean {
  if (!authorization || authorization.membership_status !== "active") return false;
  if (!authorization.capabilities?.includes("claims.manage")) return false;

  const normalizedClaimId = String(claimId).trim();
  if (!normalizedClaimId) return false;

  const exactResource = authorization.resource_domain_access?.find(
    (row) =>
      row.domain === "claim_operations" &&
      row.scope_kind === "claim" &&
      row.resource_kind === "claim" &&
      String(row.resource_id) === normalizedClaimId,
  );
  const effectiveAccess = exactResource
    ? String(exactResource.access_level || "no_access").toLowerCase()
    : String(authorization.domain_access?.claim_operations || "no_access").toLowerCase();

  if ((ACCESS_RANK[effectiveAccess] ?? 0) < ACCESS_RANK.operating) return false;

  const requiredAction = REQUIRED_ACTION[action];
  const workspaceAction = authorization.elevated_actions?.some(
    ([domain, grantedAction]) =>
      domain === "claim_operations" && grantedAction === requiredAction,
  ) ?? false;
  const resourceAction = authorization.resource_scoped_actions?.some(
    ([domain, grantedAction, scopeKind, resourceKind, resourceId]) =>
      domain === "claim_operations" &&
      grantedAction === requiredAction &&
      scopeKind === "claim" &&
      resourceKind === "claim" &&
      String(resourceId) === normalizedClaimId,
  ) ?? false;

  return workspaceAction || resourceAction;
}
