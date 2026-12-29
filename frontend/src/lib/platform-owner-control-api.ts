import { apiFetch } from "./api";

export type PlatformOwnerAccess = {
  authorized: boolean;
  owner_user_id: number;
  owner_workspace_id: number;
  authority: string;
  authentication: string;
  access_mode: "read_only";
};

export type PlatformOwnerWorkspaceSummary = {
  membership_id: number;
  workspace_id: number;
  workspace_name: string;
  is_internal: boolean;
  membership_status: "active" | "suspended" | "revoked";
  joined_at_utc: string | null;
  access_profile: string | null;
  plan_key: string;
  plan_label: string;
  plan_source: "subscription" | "workspace_baseline";
  subscription_status: string | null;
  billing_account_status: string | null;
  billing_interval: "month" | "year" | null;
  currency: string | null;
  amount_minor: number | null;
  current_period_start_utc: string | null;
  current_period_end_utc: string | null;
  cancel_at_period_end: boolean | null;
  past_due_since_utc: string | null;
  grace_period_ends_at_utc: string | null;
};

export type PlatformOwnerUserRow = {
  user_id: number;
  name: string;
  email: string;
  email_verified: boolean;
  created_at_utc: string | null;
  workspace_count: number;
  active_membership_count: number;
  workspaces: PlatformOwnerWorkspaceSummary[];
};

export type PlatformOwnerWorkspaceRow = {
  workspace_id: number;
  workspace_name: string;
  is_internal: boolean;
  legacy_billing_status: string;
  founder_user_id: number | null;
  founder_name: string | null;
  founder_email: string | null;
  member_count: number;
  active_member_count: number;
  plan_key: string;
  plan_label: string;
  plan_source: "subscription" | "workspace_baseline";
  subscription_status: string | null;
  billing_account_status: string | null;
  billing_interval: "month" | "year" | null;
  currency: string | null;
  amount_minor: number | null;
  current_period_start_utc: string | null;
  current_period_end_utc: string | null;
  cancel_at_period_end: boolean | null;
  past_due_since_utc: string | null;
  grace_period_ends_at_utc: string | null;
  created_at_utc: string | null;
};

export type PlatformOwnerSubscriptionRow = {
  subscription_id: string;
  account_label: string;
  account_type: string;
  account_status: string;
  subscription_status: string;
  plan_key: string;
  plan_label: string;
  plan_version: number;
  billing_interval: "month" | "year" | null;
  currency: string | null;
  amount_minor: number | null;
  workspace_count: number;
  workspaces: Array<{ workspace_id: number; workspace_name: string }>;
  current_period_start_utc: string | null;
  current_period_end_utc: string | null;
  cancel_at_period_end: boolean;
  past_due_since_utc: string | null;
  grace_period_ends_at_utc: string | null;
};

export type PlatformOwnerPagination = {
  total: number;
  limit: number;
  offset: number;
  next_offset: number | null;
};

const ROOT = "/platform/owner/v1";

function queryString(params: Record<string, string | number | boolean | null | undefined>) {
  const values = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && String(value).length > 0) {
      values.set(key, String(value));
    }
  }
  return values.toString();
}

export const getPlatformOwnerAccess = () =>
  apiFetch<PlatformOwnerAccess>(ROOT + "/access", { method: "GET", cache: "no-store" });

export const getPlatformOwnerOverview = () =>
  apiFetch<{
    generated_at_utc: string;
    metrics: Record<string, number>;
    subscription_mix: Array<{ plan_key: string; plan_label: string; subscription_status: string; subscription_count: number }>;
    recent_users: Array<{ id: number; name: string; email: string; email_verified: boolean; created_at_utc: string | null }>;
    read_only: true;
  }>(ROOT + "/overview", { method: "GET", cache: "no-store" });

export const listPlatformOwnerUsers = (params: {
  q?: string;
  email_verified?: boolean | null;
  membership_status?: string;
  plan_key?: string;
  limit?: number;
  offset?: number;
}) =>
  apiFetch<{ users: PlatformOwnerUserRow[]; pagination: PlatformOwnerPagination; read_only: true }>(
    ROOT + "/users?" + queryString(params),
    { method: "GET", cache: "no-store" },
  );

export const getPlatformOwnerUser = (userId: number) =>
  apiFetch<{
    user: { user_id: number; name: string; email: string; email_verified: boolean; created_at_utc: string | null };
    memberships: PlatformOwnerWorkspaceSummary[];
    read_only: true;
  }>(ROOT + "/users/" + encodeURIComponent(String(userId)), { method: "GET", cache: "no-store" });

export const listPlatformOwnerWorkspaces = (params: {
  q?: string;
  plan_key?: string;
  limit?: number;
  offset?: number;
}) =>
  apiFetch<{ workspaces: PlatformOwnerWorkspaceRow[]; pagination: PlatformOwnerPagination; read_only: true }>(
    ROOT + "/workspaces?" + queryString(params),
    { method: "GET", cache: "no-store" },
  );

export const listPlatformOwnerSubscriptions = (params: {
  q?: string;
  plan_key?: string;
  subscription_status?: string;
  billing_interval?: string;
  limit?: number;
  offset?: number;
}) =>
  apiFetch<{ subscriptions: PlatformOwnerSubscriptionRow[]; pagination: PlatformOwnerPagination; read_only: true }>(
    ROOT + "/subscriptions?" + queryString(params),
    { method: "GET", cache: "no-store" },
  );

export type PlatformOwnerAuditEventRow = {
  id: number;
  event_type: "PLATFORM_OWNER_DIRECTORY_READ";
  entity_type: "platform_owner_resource";
  entity_id: string;
  actor_id: string | null;
  metadata: Record<string, unknown>;
  created_at_utc: string;
};

export const listPlatformOwnerAuditEvents = (params: {
  resource?: string;
  limit?: number;
  offset?: number;
}) =>
  apiFetch<{
    events: PlatformOwnerAuditEventRow[];
    pagination: PlatformOwnerPagination;
    read_only: true;
  }>(
    ROOT + "/audit?" + queryString(params),
    { method: "GET", cache: "no-store" },
  );
