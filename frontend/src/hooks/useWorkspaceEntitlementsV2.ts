"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, browserFetch } from "@/lib/api";
import { getPageAccessDecision } from "@/lib/billing-v2-api";
import type { PageAccessDecisionV2 } from "@/lib/billing-v2-contracts";
import { parseEntitlementsV2RolloutStatus } from "@/lib/entitlements-v2-rollout";

type EntitlementState = "loading" | "ready" | "disabled" | "denied" | "error";

type RolloutStatusCacheEntry = {
  expiresAt: number;
  promise: Promise<boolean>;
};

type EntitlementSnapshot = {
  requestKey: string;
  decision: PageAccessDecisionV2 | null;
  state: EntitlementState;
  error: string | null;
  errorCode: string | null;
};

// The parent IIS gate and its page-specific child gate mount together. Share
// the server-authenticated rollout handshake so they do not duplicate it.
const rolloutStatusCache = new Map<number, RolloutStatusCacheEntry>();
const ROLLOUT_STATUS_CACHE_MS = 2_000;

function getEntitlementsV2Enabled(workspaceId: number): Promise<boolean> {
  const now = Date.now();
  const cached = rolloutStatusCache.get(workspaceId);
  if (cached && cached.expiresAt > now) return cached.promise;

  const promise = (async () => {
    const response = await browserFetch(
      `/api/entitlements/v2/workspaces/${workspaceId}/rollout-status`,
      { method: "GET", cache: "no-store" },
    );

    if (!response.ok) {
      const body = await response.text().catch(() => "");
      throw new Error(
        `Unable to verify Entitlements V2 rollout status (HTTP ${response.status}).${body ? ` ${body}` : ""}`,
      );
    }

    const payload: unknown = await response.json();
    return parseEntitlementsV2RolloutStatus(payload, workspaceId);
  })();

  const entry: RolloutStatusCacheEntry = {
    expiresAt: now + ROLLOUT_STATUS_CACHE_MS,
    promise,
  };
  rolloutStatusCache.set(workspaceId, entry);
  void promise.catch(() => {
    if (rolloutStatusCache.get(workspaceId) === entry) {
      rolloutStatusCache.delete(workspaceId);
    }
  });
  return promise;
}

export function useWorkspacePageAccessV2(workspaceId: number, entitlementKey: string) {
  const [snapshot, setSnapshot] = useState<EntitlementSnapshot>({
    requestKey: "",
    decision: null,
    state: "loading",
    error: null,
    errorCode: null,
  });
  const [revision, setRevision] = useState(0);
  const refresh = useCallback(() => setRevision((current) => current + 1), []);
  const requestKey = JSON.stringify([workspaceId, entitlementKey, revision]);

  useEffect(() => {
    let active = true;

    void (async () => {
      // Defer state transitions out of the synchronous effect body. A key
      // mismatch already renders the new request as loading immediately.
      await Promise.resolve();

      if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
        if (active) {
          setSnapshot({
            requestKey,
            decision: null,
            state: "error",
            error: "A valid workspace could not be resolved.",
            errorCode: null,
          });
        }
        return;
      }

      try {
        const enabled = await getEntitlementsV2Enabled(workspaceId);
        if (!active) return;

        // Rollout disabled: retain the existing Authorization V2 / domain
        // authorization path and do not request a commercial page decision.
        if (!enabled) {
          setSnapshot({ requestKey, decision: null, state: "disabled", error: null, errorCode: null });
          return;
        }

        const result = await getPageAccessDecision(workspaceId, entitlementKey);
        if (!active) return;
        setSnapshot({ requestKey, decision: result, state: "ready", error: null, errorCode: null });
      } catch (reason: unknown) {
        if (!active) return;
        // Compatibility for a flag transition between the status handshake
        // and the decision request, or a rolling backend deployment.
        const disabled = reason instanceof ApiError &&
          reason.status === 503 &&
          reason.payload?.code === "entitlements_v2_disabled";
        const authorizationDenied = reason instanceof ApiError && reason.status === 403;
        setSnapshot({
          requestKey,
          decision: null,
          state: disabled ? "disabled" : authorizationDenied ? "denied" : "error",
          error: disabled
            ? null
            : reason instanceof Error
              ? reason.message
              : "Unable to verify workspace entitlements.",
          errorCode: reason instanceof ApiError ? reason.payload?.code ?? null : null,
        });
      }
    })();

    return () => { active = false; };
  }, [workspaceId, entitlementKey, revision, requestKey]);

  const currentSnapshot = snapshot.requestKey === requestKey
    ? snapshot
    : { requestKey, decision: null, state: "loading" as const, error: null, errorCode: null };

  return {
    decision: currentSnapshot.decision,
    state: currentSnapshot.state,
    error: currentSnapshot.error,
    errorCode: currentSnapshot.errorCode,
    refresh,
  };
}
