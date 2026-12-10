import { apiFetch } from "./api";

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
