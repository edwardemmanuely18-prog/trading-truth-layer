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
  options?: { pendingInvite?: boolean; billingOnboarding?: boolean; billingPlan?: string | null; billingInterval?: string | null; redirect?: string | null },
): PostAuthenticationDestination {
  if (options?.pendingInvite) {
    return { href: "/invites/accept", workspaceId: null, reason: "pending_invitation" };
  }

  const eligible = (Array.isArray(workspaces) ? workspaces : []).filter(
    (item) => Number.isSafeInteger(item.workspace_id) && item.workspace_id > 0,
  );

  if (options?.billingOnboarding && eligible.length > 0) {
    const workspaceId = eligible[0].workspace_id;
    const allowedPlans = new Set(["professional", "firm", "institutional"]);
    const allowedIntervals = new Set(["month", "year"]);
    const plan = String(options?.billingPlan ?? "").trim().toLowerCase();
    const interval = String(options?.billingInterval ?? "").trim().toLowerCase();
    const query = new URLSearchParams();
    if (allowedPlans.has(plan)) query.set("plan", plan);
    if (allowedIntervals.has(interval)) query.set("interval", interval);
    const queryString = query.toString();
    return {
      href: `/workspace/${workspaceId}/billing${queryString ? `?${queryString}` : ""}`,
      workspaceId,
      reason: "billing_onboarding",
    };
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
