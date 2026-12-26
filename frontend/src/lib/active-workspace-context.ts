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

export type WorkspaceLandingNavigationSnapshot = {
  workspace_id: number;
  enabled: boolean;
  domain_access: Record<string, unknown>;
  pages: Record<string, boolean>;
};

export type WorkspaceLandingAuthorizationSnapshot = {
  workspace_id: number;
  membership_status: string;
  capabilities: string[];
};

type WorkspaceLandingCandidate = {
  path: string;
  domain: string;
  pageKeys: string[];
  pageKeyMode?: "all" | "any";
  requiredCapabilities?: string[];
};

// Keep this list limited to stable, workspace-level module overview routes.
// Resource-specific pages are deliberately excluded because they need their
// own resource-scope and workflow checks after the member enters a module.
const WORKSPACE_LANDING_CANDIDATES: readonly WorkspaceLandingCandidate[] = [
  {
    path: "dashboard",
    domain: "dashboard",
    pageKeys: ["feature.dashboard.analytics.core"],
  },
  {
    path: "public-trust-layer",
    domain: "public_trust_layer",
    pageKeys: [
      "feature.public_trust.page.fund_institution_strategy_profile.access",
      "feature.public_trust.page.public_claims_verification_records.access",
      "feature.public_trust.page.evidence_transparency_provenance.access",
      "feature.public_trust.page.trust_intelligence_disclosure.access",
      "feature.public_trust.page.institutional_reports_certificates_evidence_packages.access",
      "feature.public_trust.page.publication_sharing_disclosure_governance.access",
    ],
    pageKeyMode: "any",
  },
  {
    path: "claim-operations",
    domain: "claim_operations",
    pageKeys: ["feature.claim_operations.page.overview.access"],
  },
  {
    path: "evidence-acquisition",
    domain: "evidence_acquisition",
    pageKeys: ["feature.evidence.acquisition.access"],
    requiredCapabilities: ["evidence.acquisition.read"],
  },
  {
    path: "evidence-explorer",
    domain: "evidence_registry",
    pageKeys: ["feature.evidence.registry.core"],
  },
  {
    path: "institutional-investigation-v2",
    domain: "iis",
    pageKeys: ["feature.iis.access", "feature.iis.page.case_portfolio.access"],
    requiredCapabilities: ["investigation.read"],
  },
  {
    path: "market-environment",
    domain: "market_environment",
    pageKeys: ["feature.market_environment.page.overview.access"],
  },
  {
    path: "trust-intelligence",
    domain: "trust_intelligence",
    pageKeys: [
      "feature.trust_intelligence.page.overview.access",
      "feature.trust_intelligence.core",
    ],
    requiredCapabilities: ["intelligence.read"],
  },
  {
    path: "members",
    domain: "administration",
    pageKeys: ["feature.administration.page.members.access"],
    requiredCapabilities: ["membership.read"],
  },
  {
    path: "roles",
    domain: "administration",
    pageKeys: ["feature.administration.page.roles_permissions.access"],
    requiredCapabilities: ["role.read"],
  },
  {
    path: "billing",
    domain: "administration",
    pageKeys: ["feature.administration.page.billings.access"],
    requiredCapabilities: ["billing.read"],
  },
  {
    path: "administration",
    domain: "administration",
    pageKeys: ["feature.administration.iean.access"],
  },
];

function hasWorkspaceReadAccess(value: unknown): boolean {
  const level = String(value ?? "").trim().toLowerCase();
  return level === "read_only" || level === "operating";
}

function canOpenWorkspaceLandingCandidate(
  candidate: WorkspaceLandingCandidate,
  navigation: WorkspaceLandingNavigationSnapshot,
  authorization: WorkspaceLandingAuthorizationSnapshot,
): boolean {
  if (
    !hasWorkspaceReadAccess(navigation.domain_access?.[candidate.domain]) ||
    (candidate.requiredCapabilities ?? []).some(
      (capability) => !authorization.capabilities.includes(capability),
    )
  ) {
    return false;
  }

  // With Entitlements enabled, the server's navigation projection has
  // already combined actor authorization, exact resource mappings and the
  // current commercial page grants. When explicitly disabled, existing page
  // gates defer to the established domain authorization path. Unknown rollout
  // states fail closed rather than being mistaken for a disabled rollout.
  if (navigation.enabled === false) return true;
  if (navigation.enabled !== true) return false;
  if (candidate.pageKeys.length === 0) return true;
  if (candidate.pageKeyMode === "any") {
    return candidate.pageKeys.some((key) => navigation.pages?.[key] === true);
  }
  return candidate.pageKeys.every((key) => navigation.pages?.[key] === true);
}

/**
 * Select a module overview only when the current member can open that exact
 * workspace page. The requested redirect is a preference, never an authority.
 */
export function resolveWorkspaceLandingPath(
  workspaceId: number,
  navigation: WorkspaceLandingNavigationSnapshot,
  authorization: WorkspaceLandingAuthorizationSnapshot,
  requestedPath?: string | null,
): string {
  const fallback = `/workspace/${workspaceId}/access`;
  if (
    !Number.isSafeInteger(workspaceId) ||
    workspaceId < 1 ||
    navigation.workspace_id !== workspaceId ||
    authorization.workspace_id !== workspaceId ||
    String(authorization.membership_status || "").toLowerCase() !== "active"
  ) {
    return fallback;
  }

  const safeRequestedPath = normalizeSafeInternalRedirect(requestedPath);
  if (safeRequestedPath) {
    try {
      const parsed = new URL(safeRequestedPath, "https://ttl.invalid");
      const normalizedPath = parsed.pathname.replace(/\/+$/, "");
      const requestedCandidate = WORKSPACE_LANDING_CANDIDATES.find(
        (candidate) => normalizedPath === `/workspace/${workspaceId}/${candidate.path}`,
      );
      if (
        requestedCandidate &&
        canOpenWorkspaceLandingCandidate(requestedCandidate, navigation, authorization)
      ) {
        return safeRequestedPath;
      }
    } catch {
      // Ignore malformed navigation preferences and choose a verified default.
    }
  }

  const firstAccessible = WORKSPACE_LANDING_CANDIDATES.find((candidate) =>
    canOpenWorkspaceLandingCandidate(candidate, navigation, authorization),
  );
  return firstAccessible
    ? `/workspace/${workspaceId}/${firstAccessible.path}`
    : fallback;
}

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
