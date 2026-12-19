export const PENDING_INVITE_SESSION_KEY = "ttl_pending_invite_token";
export const POST_AUTH_REDIRECT_SESSION_KEY = "ttl_post_auth_redirect";

export type ActiveWorkspaceSummary = {
  workspace_id: number;
  workspace_name?: string | null;
  workspace_role?: string | null;
};

export type PostAuthenticationDestination = {
  href: string;
  workspaceId: number | null;
  reason: "pending_invitation" | "billing_onboarding" | "explicit_redirect" | "single_workspace" | "workspace_selection" | "no_workspace";
};

export type SessionStorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export type BillingPlanKey = "professional" | "firm" | "institutional";
export type BillingIntervalKey = "month" | "year";

export type BillingWorkspaceResolution = {
  workspaceId: number | null;
  reason: "active_workspace" | "single_workspace" | "workspace_selection" | "no_workspace";
};

/** Resolve a billing destination from verified memberships and the user's last active workspace preference. */
export function resolveBillingWorkspace(
  workspaces: readonly ActiveWorkspaceSummary[] | null | undefined,
  preferredWorkspaceId: number | null | undefined,
): BillingWorkspaceResolution {
  const eligible = (Array.isArray(workspaces) ? workspaces : []).filter(
    (item) => Number.isSafeInteger(item.workspace_id) && item.workspace_id > 0,
  );
  if (
    Number.isSafeInteger(preferredWorkspaceId) &&
    Number(preferredWorkspaceId) > 0 &&
    eligible.some((item) => item.workspace_id === preferredWorkspaceId)
  ) {
    return { workspaceId: Number(preferredWorkspaceId), reason: "active_workspace" };
  }
  if (eligible.length === 1) {
    return { workspaceId: eligible[0].workspace_id, reason: "single_workspace" };
  }
  if (eligible.length > 1) {
    return { workspaceId: null, reason: "workspace_selection" };
  }
  return { workspaceId: null, reason: "no_workspace" };
}

export function normalizeBillingPlanKey(value: string | null | undefined): BillingPlanKey | null {
  const normalized = String(value ?? "").trim().toLowerCase();
  return normalized === "professional" || normalized === "firm" || normalized === "institutional"
    ? normalized
    : null;
}

export function normalizeBillingInterval(value: string | null | undefined): BillingIntervalKey | null {
  const normalized = String(value ?? "").trim().toLowerCase();
  return normalized === "month" || normalized === "year" ? normalized : null;
}

/** Accept same-origin application paths only; this is navigation hygiene, not authorization. */
export function normalizeSafeInternalRedirect(value: string | null | undefined): string | null {
  const candidate = String(value ?? "").trim();
  if (!candidate || !candidate.startsWith("/") || candidate.startsWith("//")) return null;
  if (candidate.includes("\\") || /[\u0000-\u001f\u007f]/.test(candidate) || /%5c/i.test(candidate)) return null;

  try {
    const parsed = new URL(candidate, "https://ttl.invalid");
    if (parsed.origin !== "https://ttl.invalid") return null;
    if (parsed.pathname.startsWith("/invite/")) return "/invites/accept";
    return `${parsed.pathname}${parsed.search}${parsed.hash}`;
  } catch {
    return null;
  }
}

export function storePostAuthRedirect(storage: SessionStorageLike, value: string | null | undefined): void {
  const safe = normalizeSafeInternalRedirect(value);
  if (safe) storage.setItem(POST_AUTH_REDIRECT_SESSION_KEY, safe);
  else storage.removeItem(POST_AUTH_REDIRECT_SESSION_KEY);
}

export function readPostAuthRedirect(storage: SessionStorageLike): string | null {
  return normalizeSafeInternalRedirect(storage.getItem(POST_AUTH_REDIRECT_SESSION_KEY));
}

export function clearPostAuthRedirect(storage: SessionStorageLike): void {
  storage.removeItem(POST_AUTH_REDIRECT_SESSION_KEY);
}

export function resolvePostAuthenticationDestination(
  workspaces: readonly ActiveWorkspaceSummary[] | null | undefined,
  options?: { pendingInvite?: boolean; billingOnboarding?: boolean; billingPlan?: string | null; billingInterval?: string | null; preferredWorkspaceId?: number | null; redirect?: string | null },
): PostAuthenticationDestination {
  if (options?.pendingInvite) {
    return { href: "/invites/accept", workspaceId: null, reason: "pending_invitation" };
  }

  const eligible = (Array.isArray(workspaces) ? workspaces : []).filter(
    (item) => Number.isSafeInteger(item.workspace_id) && item.workspace_id > 0,
  );

  if (options?.billingOnboarding && eligible.length > 0) {
    const workspace = resolveBillingWorkspace(eligible, options?.preferredWorkspaceId);
    const plan = normalizeBillingPlanKey(options?.billingPlan);
    const interval = normalizeBillingInterval(options?.billingInterval);
    const query = new URLSearchParams();
    if (plan) query.set("plan", plan);
    if (interval) query.set("interval", interval);
    if (workspace.workspaceId !== null) {
      const queryString = query.toString();
      return {
        href: `/workspace/${workspace.workspaceId}/billing${queryString ? `?${queryString}` : ""}`,
        workspaceId: workspace.workspaceId,
        reason: "billing_onboarding",
      };
    }
    if (workspace.reason === "workspace_selection") {
      if (plan) query.set("billing_plan", plan);
      if (interval) query.set("billing_interval", interval);
      return {
        href: `/workspaces/select${query.size ? `?${query.toString()}` : ""}`,
        workspaceId: null,
        reason: "workspace_selection",
      };
    }
  }

  const redirect = normalizeSafeInternalRedirect(options?.redirect);
  if (redirect) {
    return { href: redirect, workspaceId: null, reason: "explicit_redirect" };
  }

  if (eligible.length === 1) {
    const workspaceId = eligible[0].workspace_id;
    return {
      href: `/workspace/${workspaceId}/dashboard`,
      workspaceId,
      reason: "single_workspace",
    };
  }
  if (eligible.length > 1) {
    return { href: "/workspaces/select", workspaceId: null, reason: "workspace_selection" };
  }
  return { href: "/", workspaceId: null, reason: "no_workspace" };
}

/** Display label only. This never grants or determines permissions. */
export function formatWorkspaceRelationship(role: string | null | undefined): string {
  const value = String(role ?? "").trim().replace(/[_-]+/g, " ").toLowerCase();
  if (!value) return "Not specified";
  return value.replace(/\b\w/g, (character) => character.toUpperCase());
}
