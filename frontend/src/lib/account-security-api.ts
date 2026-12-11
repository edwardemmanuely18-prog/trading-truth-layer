import { browserFetch } from "./api";

export type BrowserSession = {
  id: number;
  is_current: boolean;
  created_at: string | null;
  last_seen_at: string | null;
  idle_expires_at: string | null;
  absolute_expires_at: string | null;
  mfa_verified_at: string | null;
  ip_address_masked: string | null;
  user_agent: string | null;
};

export type AccountSecurityEvent = {
  id: number;
  event_type: string;
  created_at: string;
};

export type StepUpChallenge = {
  challenge_token: string;
  expires_in_seconds: number;
  totp_available: boolean;
  passkey_available: boolean;
};

export type WebAuthnChallenge = {
  challenge_token: string;
  public_key: Record<string, unknown>;
};

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers || {});
  if (init?.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await browserFetch(path, {
    ...init,
    headers,
    cache: "no-store",
  });

  const raw = await response.text();
  let payload: Record<string, unknown> = {};
  try {
    payload = raw ? (JSON.parse(raw) as Record<string, unknown>) : {};
  } catch {
    payload = { message: raw };
  }

  if (!response.ok) {
    const detail = payload.detail;
    const message =
      typeof detail === "string"
        ? detail
        : typeof payload.message === "string"
          ? payload.message
          : `Account security request failed (${response.status}).`;
    throw new Error(message);
  }

  return payload as T;
}

export const accountSecurityApi = {
  listSessions: () =>
    requestJson<{ sessions: BrowserSession[]; truncated: boolean }>("/auth/sessions"),

  revokeSession: (sessionId: number) =>
    requestJson<{ status: string; session_id: number }>(`/auth/sessions/${sessionId}`, {
      method: "DELETE",
    }),

  revokeOtherSessions: () =>
    requestJson<{ status: string; revoked_count: number }>("/auth/sessions/revoke-others", {
      method: "POST",
      body: "{}",
    }),

  listEvents: () =>
    requestJson<{ events: AccountSecurityEvent[] }>("/auth/security-events"),

  issueStepUpChallenge: () =>
    requestJson<StepUpChallenge>("/auth/mfa/step-up/challenge", {
      method: "POST",
      body: "{}",
    }),

  verifyStepUpTotp: (challengeToken: string, code: string) =>
    requestJson<{ status: string; mfa_verified_at: string; method: string }>(
      "/auth/mfa/step-up/verify",
      {
        method: "POST",
        body: JSON.stringify({ challenge_token: challengeToken, code }),
      },
    ),

  getStepUpPasskeyOptions: (challengeToken: string) =>
    requestJson<WebAuthnChallenge>("/auth/mfa/step-up/passkey/options", {
      method: "POST",
      body: JSON.stringify({ challenge_token: challengeToken }),
    }),

  verifyStepUpPasskey: (
    challengeToken: string,
    parentChallengeToken: string,
    credential: Record<string, unknown>,
  ) =>
    requestJson<{ status: string; mfa_verified_at: string; method: string }>(
      "/auth/mfa/step-up/passkey/verify",
      {
        method: "POST",
        body: JSON.stringify({
          challenge_token: challengeToken,
          parent_challenge_token: parentChallengeToken,
          credential,
        }),
      },
    ),
};
