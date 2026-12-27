import { apiFetch } from "./api";

export type TTLStaffCapability = {
  code: string;
  description: string;
  sensitive: boolean;
  active: boolean;
};

export type TTLStaffGrant = {
  grant_id: string;
  user_id: number;
  capability_code: string;
  capability_description: string;
  grant_status: string;
  effective_status: string;
  requested_by_user_id: number;
  approved_by_user_id: number | null;
  decided_by_user_id: number | null;
  decided_at: string | null;
  decision_reason: string | null;
  reason: string;
  effective_from: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  revoked_by_user_id: number | null;
  revocation_reason: string | null;
  row_version: number;
  created_at: string | null;
};

export type TTLMyStaffAccess = {
  capabilities: TTLStaffCapability[];
  grants: TTLStaffGrant[];
};

export type TTLStaffAccessReview = {
  review_mode: "MANAGER" | "BOOTSTRAP";
  requests: TTLStaffGrant[];
};

const ROOT = "/platform/feedback/v1/access";

export const getMyTTLStaffAccess = () =>
  apiFetch<TTLMyStaffAccess>(ROOT + "/me", { method: "GET", cache: "no-store" });

export const requestTTLStaffAccess = (payload: {
  capability_code: string;
  reason: string;
}) =>
  apiFetch<TTLStaffGrant>(ROOT + "/requests", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const getTTLStaffAccessRequests = (status = "PENDING") =>
  apiFetch<TTLStaffAccessReview>(
    ROOT + "/requests?status=" + encodeURIComponent(status),
    { method: "GET", cache: "no-store" },
  );

export const decideTTLStaffAccessRequest = (
  grantId: string,
  payload: {
    decision: "APPROVE" | "REJECT";
    decision_reason: string;
    expires_in_days: number | null;
  },
) =>
  apiFetch<TTLStaffGrant>(
    ROOT + "/requests/" + encodeURIComponent(grantId) + "/decision",
    { method: "POST", body: JSON.stringify(payload) },
  );

export const revokeTTLStaffAccessGrant = (
  grantId: string,
  payload: { revocation_reason: string },
) =>
  apiFetch<TTLStaffGrant>(
    ROOT + "/grants/" + encodeURIComponent(grantId) + "/revoke",
    { method: "POST", body: JSON.stringify(payload) },
  );
