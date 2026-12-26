"use client";

import { useState } from "react";
import { apiFetch } from "@/lib/api";
import {
  clearCTraderOAuthCallbackContext,
  rememberCTraderOAuthCallbackContext,
} from "./ctraderOAuthCallbackContext";

type Environment = "demo" | "live";

type EnrollmentCreateResponse = {
  enrollment_id: string;
  status: string;
  expires_at: string;
};

type OAuthStartResponse = {
  authorization_url: string;
  status: string;
  expires_at: string;
};

type Props = {
  workspaceId: number;
  connectionName: string;
  environment: Environment;
  synchronizationProfile: string;
  evidenceCategories: string[];
};

const CTRADER_AUTH_ORIGIN = "https://id.ctrader.com";
const CTRADER_AUTH_PATH = "/my/settings/openapi/grantingaccess/";
const CALLBACK_PATH = "/ctrader/oauth/callback";

export default function CTraderEnrollmentDesktopPanel({
  workspaceId,
  connectionName,
  environment,
  synchronizationProfile,
  evidenceCategories,
}: Props) {
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  async function startEnrollment() {
    if (starting) return;
    setError("");
    setStatus("");

    const normalizedName = connectionName.trim();
    if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
      setError("The current workspace could not be resolved. Refresh the page and try again.");
      return;
    }
    if (!normalizedName) {
      setError("Enter a Connection Name in Connection Details before starting cTrader authorization.");
      return;
    }
    if (!["demo", "live"].includes(environment)) {
      setError("Choose either Demo or Live in Connection Details before starting cTrader authorization.");
      return;
    }
    if (!Array.isArray(evidenceCategories) || evidenceCategories.length === 0) {
      setError("Select at least one evidence category before starting cTrader authorization.");
      return;
    }

    setStarting(true);
    setStatus("Creating a temporary, workspace-scoped enrollment…");
    let pendingState: string | null = null;

    try {
      const workspacePath = `/workspaces/${encodeURIComponent(String(workspaceId))}/provider-connections`;
      const idempotencyKey = `ctrader-${window.crypto.randomUUID()}`;

      const enrollment = await apiFetch<EnrollmentCreateResponse>(
        `${workspacePath}/enrollments`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "Idempotency-Key": idempotencyKey,
          },
          body: JSON.stringify({
            provider_key: "ctrader",
            connection_name: normalizedName,
            environment,
            synchronization_profile: synchronizationProfile,
            evidence_categories: evidenceCategories,
            metadata: {},
          }),
        },
      );

      if (!enrollment?.enrollment_id) {
        throw new Error("TTL did not return a valid enrollment ID. No authorization was started.");
      }

      setStatus("Enrollment created. Preparing secure Spotware authorization…");
      const enrollmentPath = `${workspacePath}/enrollments/${encodeURIComponent(enrollment.enrollment_id)}`;
      const authorization = await apiFetch<OAuthStartResponse>(
        `${enrollmentPath}/ctrader/oauth/start`,
        { method: "POST" },
      );

      if (!authorization?.authorization_url) {
        throw new Error("TTL did not return a cTrader authorization URL.");
      }

      const authorizationUrl = new URL(authorization.authorization_url);
      if (
        authorizationUrl.origin !== CTRADER_AUTH_ORIGIN
        || !authorizationUrl.pathname.startsWith(CTRADER_AUTH_PATH)
      ) {
        throw new Error("TTL returned an unexpected cTrader authorization destination. Authorization was not started.");
      }

      const state = authorizationUrl.searchParams.get("state");
      const redirectUriValue = authorizationUrl.searchParams.get("redirect_uri");
      if (!state || !redirectUriValue) {
        throw new Error("The cTrader authorization request is missing its signed state or registered callback URI.");
      }

      const redirectUri = new URL(redirectUriValue);
      const loopbackHosts = new Set(["localhost", "127.0.0.1", "::1"]);
      const localDevelopmentHttpCallback =
        process.env.NODE_ENV === "development"
        && redirectUri.protocol === "http:"
        && loopbackHosts.has(redirectUri.hostname.toLowerCase());

      if (redirectUri.protocol !== "https:" && !localDevelopmentHttpCallback) {
        throw new Error("Production cTrader callbacks must use HTTPS. HTTP is permitted only for localhost during local development.");
      }
      if (redirectUri.origin !== window.location.origin || redirectUri.pathname !== CALLBACK_PATH) {
        throw new Error(
          `This TTL page is running at ${window.location.origin}, but Spotware is configured to return to ${redirectUri.origin}${redirectUri.pathname}. The registered callback must use this exact browser origin and ${CALLBACK_PATH}. No authorization was started.`,
        );
      }

      // Store only the signed one-time state and temporary enrollment reference.
      // The callback consumes it by exact state match even if Spotware opens
      // another tab. Provider access/refresh tokens remain server-side.
      pendingState = state;
      rememberCTraderOAuthCallbackContext({
        kind: "enrollment",
        context: {
          workspace_id: workspaceId,
          enrollment_id: enrollment.enrollment_id,
          state,
        },
      });

      setStatus("Redirecting to Spotware. Complete the read-only account authorization there…");
      window.location.assign(authorizationUrl.toString());
    } catch (err) {
      if (pendingState) clearCTraderOAuthCallbackContext(pendingState);
      setError(err instanceof Error ? err.message : "Unable to start cTrader enrollment.");
      setStatus("");
      setStarting(false);
    }
  }

  return (
    <section className="space-y-5 rounded-xl border border-blue-200 bg-blue-50/60 p-6">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-lg font-semibold text-slate-950">cTrader enrollment and authorization</h3>
          <span className="rounded-full border border-blue-200 bg-white px-3 py-1 text-xs font-semibold uppercase tracking-wide text-blue-800">
            Enrollment first
          </span>
        </div>
        <p className="max-w-4xl text-sm leading-6 text-slate-600">
          TTL first creates a temporary enrollment, then redirects you to Spotware for read-only account authorization. After authorization, TTL discovers the permitted accounts and asks you to select the exact account before creating the canonical Provider Connection.
        </p>
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="rounded-lg border border-white bg-white p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Authorization</p>
            <p className="mt-1 text-sm font-medium text-slate-900">Spotware OAuth</p>
          </div>
          <div className="rounded-lg border border-white bg-white p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Permission requested</p>
            <p className="mt-1 text-sm font-medium text-slate-900">Read-only accounts</p>
          </div>
          <div className="rounded-lg border border-white bg-white p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Connection creation</p>
            <p className="mt-1 text-sm font-medium text-slate-900">After account selection</p>
          </div>
        </div>
        <div className="rounded-lg border border-white bg-white p-3 text-sm text-slate-700">
          <div className="flex flex-wrap justify-between gap-2">
            <span className="text-slate-500">Connection</span>
            <strong>{connectionName.trim() || "Enter a connection name above"}</strong>
          </div>
          <div className="mt-2 flex flex-wrap justify-between gap-2">
            <span className="text-slate-500">Environment</span>
            <strong>{environment === "live" ? "Live" : "Demo"}</strong>
          </div>
        </div>
      </header>

      {status ? (
        <p className="rounded-lg border border-blue-200 bg-white p-3 text-sm text-blue-900" role="status">
          {status}
        </p>
      ) : null}
      {error ? (
        <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm leading-6 text-red-800">
          {error}
        </div>
      ) : null}

      <button
        type="button"
        onClick={() => void startEnrollment()}
        disabled={starting}
        className="rounded-lg bg-blue-700 px-5 py-3 text-sm font-semibold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {starting ? "Preparing cTrader authorization…" : "Authorize cTrader and discover accounts"}
      </button>

      <p className="text-xs leading-5 text-slate-500">
        Access and refresh tokens remain encrypted on the TTL backend. The browser stores only temporary enrollment context and the one-time OAuth state. A Provider Connection is not created until you explicitly select an eligible account.
      </p>
    </section>
  );
}
