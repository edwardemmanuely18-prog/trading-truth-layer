import { apiFetch } from "./api";
import { getWorkspaceNavigationEntitlementsV2 } from "./billing-v2-api";
import {
  normalizeSafeInternalRedirect,
  resolvePostAuthenticationDestination,
  resolveWorkspaceLandingPath,
  type ActiveWorkspaceSummary,
} from "./active-workspace-context";

export type MyWorkspaceAuthorizationV2 = {
  workspace_id: number;
  membership_id: number;
  membership_status: string;
  assignment_id: number;
  assignment_version: number;
  domain_access: Record<string, unknown>;
  elevated_actions: string[][];
  resource_domain_access: Array<Record<string, unknown>>;
  resource_scoped_actions: string[][];
  capabilities: string[];
};

/** Read the authenticated principal's effective V2 authority for one workspace. */
export async function getMyWorkspaceAuthorizationV2(workspaceId: number): Promise<MyWorkspaceAuthorizationV2> {
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    throw new Error("A valid workspace ID is required to establish its active context.");
  }
  const context = await apiFetch<MyWorkspaceAuthorizationV2>(
    `/workspaces/${workspaceId}/authorization/me`,
    { method: "GET", cache: "no-store" },
  );
  if (
    context.workspace_id !== workspaceId ||
    String(context.membership_status || "").toLowerCase() !== "active" ||
    !Number.isSafeInteger(context.assignment_id) ||
    context.assignment_id < 1
  ) {
    throw new Error("The server did not return an active Authorization V2 context for the selected workspace.");
  }
  return context;
}


/**
 * Resolve the first workspace module that this member can actually open.
 * Both snapshots are fetched from actor-scoped, no-store server endpoints.
 * A failed check leads to the neutral access page, never to an assumed module.
 */
export async function getWorkspaceLandingPath(
  workspaceId: number,
  requestedPath?: string | null,
): Promise<string> {
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    throw new Error("A valid workspace ID is required to resolve its landing page.");
  }

  try {
    const [authorization, navigation] = await Promise.all([
      getMyWorkspaceAuthorizationV2(workspaceId),
      getWorkspaceNavigationEntitlementsV2(workspaceId),
    ]);
    if (navigation.workspace_id !== workspaceId) {
      throw new Error("The navigation decision belongs to a different workspace.");
    }
    return resolveWorkspaceLandingPath(
      workspaceId,
      navigation,
      authorization,
      requestedPath,
    );
  } catch {
    return `/workspace/${workspaceId}/access?verification=unavailable`;
  }
}

/**
 * Apply the regular post-auth flow, then replace any default Dashboard target
 * with the actor- and entitlement-checked workspace landing page.
 */
export async function resolvePostAuthenticationDestinationWithAccess(
  workspaces: readonly ActiveWorkspaceSummary[] | null | undefined,
  options?: Parameters<typeof resolvePostAuthenticationDestination>[1],
) {
  const destination = resolvePostAuthenticationDestination(workspaces, options);
  if (destination.reason === "pending_invitation" || destination.reason === "billing_onboarding") {
    return destination;
  }

  const eligible = (Array.isArray(workspaces) ? workspaces : []).filter(
    (item) => Number.isSafeInteger(item.workspace_id) && item.workspace_id > 0,
  );

  let workspaceId = destination.workspaceId;
  let requestedPath: string | null = null;

  if (destination.reason === "explicit_redirect") {
    requestedPath = normalizeSafeInternalRedirect(destination.href);
    const match = requestedPath?.match(/^\\/workspace\\/(\\d+)(?:\\/|$)/);
    const redirectedWorkspaceId = match ? Number(match[1]) : null;
    if (
      redirectedWorkspaceId &&
      eligible.some((item) => item.workspace_id === redirectedWorkspaceId)
    ) {
      workspaceId = redirectedWorkspaceId;
    } else {
      return destination;
    }
  }

  if (workspaceId === null || !eligible.some((item) => item.workspace_id === workspaceId)) {
    return destination;
  }

  const href = await getWorkspaceLandingPath(workspaceId, requestedPath);
  return { ...destination, href, workspaceId };
}
