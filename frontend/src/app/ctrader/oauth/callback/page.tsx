"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { apiFetch } from "@/lib/api";

type LegacyOAuthCallbackContext = {
  workspace_id: number;
  connection_id: string;
  state: string;
};

type EnrollmentOAuthCallbackContext = {
  workspace_id: number;
  enrollment_id: string;
  state: string;
};

type AuthorizedAccount = {
  account_id: string;
  ctid_trader_account_id: string;
  trader_login: string | null;
  broker_title_short: string | null;
  environment: "demo" | "live" | null;
  eligible: boolean;
};

type EnrollmentAccount = {
  account_ref: string;
  account_name: string | null;
  account_type: string | null;
  currency: string | null;
  status: string | null;
  environment: string | null;
  eligible: boolean;
};

type EnrollmentDiscoverySnapshot = {
  snapshot_id: string;
  revision: string;
  observed_at: string;
  expires_at: string;
  accounts: EnrollmentAccount[];
};

function CallbackContent() {
  const search = useSearchParams();
  const router = useRouter();
  const started = useRef(false);
  const [status, setStatus] = useState("Completing cTrader authorization…");
  const [error, setError] = useState("");
  const [legacyClaims, setLegacyClaims] = useState<LegacyOAuthCallbackContext | null>(null);
  const [enrollmentClaims, setEnrollmentClaims] = useState<EnrollmentOAuthCallbackContext | null>(null);
  const [accounts, setAccounts] = useState<AuthorizedAccount[]>([]);
  const [snapshot, setSnapshot] = useState<EnrollmentDiscoverySnapshot | null>(null);
  const [selected, setSelected] = useState("");
  const [accountSelectionSaved, setAccountSelectionSaved] = useState(false);
  const [selecting, setSelecting] = useState(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;

    const code = search.get("code") || "";
    const returnedState = search.get("state") || "";
    const providerError = search.get("error_description") || search.get("error");

    // Authorization codes are one-minute bearer credentials. Remove callback
    // query values from browser history immediately, including error paths.
    window.history.replaceState({}, document.title, window.location.pathname);

    if (providerError) {
      window.sessionStorage.removeItem("ttl_ctrader_oauth_context");
      window.sessionStorage.removeItem("ttl_ctrader_enrollment_oauth_context");
      setError("cTrader did not complete authorization. Return to the workspace and start authorization again.");
      setStatus("Authorization was not completed.");
      return;
    }

    if (!code) {
      setError("The cTrader callback did not include an authorization code. Start authorization again from the workspace.");
      setStatus("Authorization response incomplete.");
      return;
    }

    // New connections use an enrollment-scoped callback. Existing saved
    // connections retain the legacy connection-scoped reauthorization path.
    const enrollmentRaw = window.sessionStorage.getItem("ttl_ctrader_enrollment_oauth_context");
    if (enrollmentRaw) {
      let context: EnrollmentOAuthCallbackContext;
      try {
        const stored = JSON.parse(enrollmentRaw) as Partial<EnrollmentOAuthCallbackContext>;
        if (
          !Number.isSafeInteger(Number(stored.workspace_id))
          || Number(stored.workspace_id) <= 0
          || typeof stored.enrollment_id !== "string"
          || !stored.enrollment_id
          || typeof stored.state !== "string"
          || !stored.state
        ) {
          throw new Error("The initiating TTL enrollment session is incomplete. Start cTrader enrollment again.");
        }
        if (!returnedState || returnedState !== stored.state) {
          throw new Error("The cTrader callback state does not match the enrollment started by this browser session.");
        }
        context = {
          workspace_id: Number(stored.workspace_id),
          enrollment_id: stored.enrollment_id,
          state: returnedState,
        };
        setEnrollmentClaims(context);
        window.sessionStorage.removeItem("ttl_ctrader_enrollment_oauth_context");
      } catch (err) {
        window.sessionStorage.removeItem("ttl_ctrader_enrollment_oauth_context");
        setError(err instanceof Error ? err.message : "The cTrader enrollment state is invalid.");
        setStatus("Authorization could not be validated.");
        return;
      }

      void (async () => {
        try {
          const workspacePath = `/workspaces/${encodeURIComponent(String(context.workspace_id))}/provider-connections`;
          const enrollmentPath = `${workspacePath}/enrollments/${encodeURIComponent(context.enrollment_id)}`;

          await apiFetch(
            `${enrollmentPath}/ctrader/oauth/complete`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ code, state: context.state }),
            },
          );

          setStatus("Authorization received. Discovering the accounts granted to this cTrader identity…");
          const discovered = await apiFetch<EnrollmentDiscoverySnapshot>(
            `${enrollmentPath}/ctrader/accounts/discover`,
            { method: "POST", cache: "no-store" },
          );

          if (
            !discovered
            || typeof discovered.snapshot_id !== "string"
            || typeof discovered.revision !== "string"
            || !Array.isArray(discovered.accounts)
          ) {
            throw new Error("TTL returned an incomplete cTrader account-discovery snapshot. Refresh the enrollment and try again.");
          }

          setSnapshot(discovered);
          const hasEligibleAccount = discovered.accounts.some((account) => account.eligible);
          if (hasEligibleAccount) {
            // Require deliberate selection; do not silently choose the first account.
            setSelected("");
            setStatus("Select the exact demo or live account to bind to this new Provider Connection.");
          } else {
            setStatus("No account matches the selected environment. Return to the workspace, correct the environment, and start a new enrollment.");
          }
        } catch (err) {
          setError(err instanceof Error ? err.message : "Unable to complete cTrader enrollment authorization.");
          setStatus("Enrollment authorization failed.");
        }
      })();
      return;
    }

    let context: LegacyOAuthCallbackContext;
    try {
      const storedRaw = window.sessionStorage.getItem("ttl_ctrader_oauth_context");
      const stored = storedRaw ? JSON.parse(storedRaw) as Partial<LegacyOAuthCallbackContext> : null;
      if (!returnedState) {
        throw new Error("cTrader did not return the OAuth state parameter. TTL cannot securely correlate this authorization response. Start authorization again.");
      }
      if (
        !stored
        || !Number.isSafeInteger(Number(stored.workspace_id))
        || Number(stored.workspace_id) <= 0
        || typeof stored.connection_id !== "string"
        || !stored.connection_id
        || typeof stored.state !== "string"
        || !stored.state
      ) {
        throw new Error("The initiating TTL browser session is unavailable. Start cTrader reauthorization again.");
      }
      if (returnedState !== stored.state) {
        throw new Error("The cTrader callback state does not match the state created by this browser session.");
      }
      context = {
        workspace_id: Number(stored.workspace_id),
        connection_id: stored.connection_id,
        state: returnedState,
      };
      setLegacyClaims(context);
      window.sessionStorage.removeItem("ttl_ctrader_oauth_context");
    } catch (err) {
      window.sessionStorage.removeItem("ttl_ctrader_oauth_context");
      setError(err instanceof Error ? err.message : "The authorization state is invalid.");
      setStatus("Authorization could not be validated.");
      return;
    }

    void (async () => {
      try {
        await apiFetch(
          `/workspaces/${encodeURIComponent(String(context.workspace_id))}/provider-connections/${encodeURIComponent(context.connection_id)}/ctrader/oauth/complete`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ code, state: context.state }),
          },
        );

        setStatus("Authorization received. Retrieving accounts granted to this cTrader ID…");
        const response = await apiFetch<{ accounts: AuthorizedAccount[] }>(
          `/workspaces/${encodeURIComponent(String(context.workspace_id))}/provider-connections/${encodeURIComponent(context.connection_id)}/ctrader/oauth/accounts`,
          { cache: "no-store" },
        );

        const rows = Array.isArray(response.accounts) ? response.accounts : [];
        setAccounts(rows);
        const firstEligible = rows.find((row) => row.eligible);
        if (firstEligible) setSelected(firstEligible.account_id);
        setStatus(rows.some((row) => row.eligible)
          ? "Choose the trading account to bind to this saved Provider Connection."
          : "No account in this connection's environment was granted. Reauthorize the correct demo/live account or use a new connection for the other environment.");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Unable to complete cTrader reauthorization.");
        setStatus("Reauthorization failed.");
      }
    })();
  }, [search]);

  async function selectAccount() {
    setSelecting(true);
    setError("");

    try {
      if (enrollmentClaims && snapshot) {
        const workspacePath = `/workspaces/${encodeURIComponent(String(enrollmentClaims.workspace_id))}/provider-connections`;
        const enrollmentPath = `${workspacePath}/enrollments/${encodeURIComponent(enrollmentClaims.enrollment_id)}`;

        if (!accountSelectionSaved) {
          await apiFetch(
            `${enrollmentPath}/ctrader/accounts/select`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                snapshot_id: snapshot.snapshot_id,
                revision: snapshot.revision,
                account_ref: selected,
              }),
            },
          );
          setAccountSelectionSaved(true);
        }

        setStatus("Account selected. Creating the canonical Provider Connection…");
        const finalized = await apiFetch<{ provider_connection_id?: string }>(
          `${enrollmentPath}/finalize`,
          { method: "POST" },
        );
        const connectionId = String(finalized?.provider_connection_id || "").trim();
        if (!connectionId) {
          throw new Error("The cTrader enrollment was selected, but TTL did not return the canonical Provider Connection ID. Refresh the workspace before retrying.");
        }
        router.replace(
          `/workspace/${encodeURIComponent(String(enrollmentClaims.workspace_id))}/provider-connections/${encodeURIComponent(connectionId)}`,
        );
        return;
      }

      if (!legacyClaims || !selected) return;
      await apiFetch(
        `/workspaces/${encodeURIComponent(String(legacyClaims.workspace_id))}/provider-connections/${encodeURIComponent(legacyClaims.connection_id)}/ctrader/oauth/accounts/select`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ctid_trader_account_id: selected }),
        },
      );
      router.replace(
        `/workspace/${encodeURIComponent(String(legacyClaims.workspace_id))}/provider-connections/${encodeURIComponent(legacyClaims.connection_id)}`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to select the cTrader account.");
      setStatus("Account selection could not be completed.");
    } finally {
      setSelecting(false);
    }
  }

  const enrollmentAccounts = snapshot?.accounts ?? [];
  const hasSelectableAccounts = enrollmentClaims
    ? enrollmentAccounts.some((account) => account.eligible)
    : accounts.some((account) => account.eligible);

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-3xl items-center px-5 py-12">
      <section className="w-full space-y-5 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-slate-500">Trading Truth Layer · Provider authorization</p>
        <h1 className="text-2xl font-semibold text-slate-950">
          {enrollmentClaims ? "Complete cTrader enrollment" : "cTrader account authorization"}
        </h1>
        <p className="text-sm text-slate-600">{status}</p>
        {error ? (
          <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-800">
            {error}
          </div>
        ) : null}

        {enrollmentClaims && enrollmentAccounts.length > 0 ? (
          <fieldset className="space-y-3">
            <legend className="text-sm font-semibold text-slate-800">Accounts granted to Trading Truth Layer</legend>
            {enrollmentAccounts.map((account) => (
              <label
                key={account.account_ref}
                className={`flex cursor-pointer items-start gap-3 rounded-lg border p-3 ${account.eligible ? "border-slate-200" : "border-slate-100 bg-slate-50 opacity-60"}`}
              >
                <input
                  type="radio"
                  name="ctrader-enrollment-account"
                  value={account.account_ref}
                  disabled={!account.eligible || selecting || accountSelectionSaved}
                  checked={selected === account.account_ref}
                  onChange={() => {
                    setSelected(account.account_ref);
                    setAccountSelectionSaved(false);
                  }}
                  className="mt-1"
                />
                <span className="min-w-0 flex-1">
                  <span className="block font-medium text-slate-900">
                    {account.account_name || "cTrader account"} · {String(account.environment || "Unknown environment").toUpperCase()}
                  </span>
                  <span className="mt-1 block text-xs text-slate-500">
                    {account.account_type || "Trading account"}
                    {account.currency ? ` · ${account.currency}` : ""}
                    {account.status ? ` · ${account.status}` : ""}
                  </span>
                  {!account.eligible ? (
                    <span className="mt-1 block text-xs text-amber-700">
                      This account does not match the environment selected in Connection Details.
                    </span>
                  ) : null}
                </span>
              </label>
            ))}
          </fieldset>
        ) : null}

        {accounts.length > 0 && !enrollmentClaims ? (
          <fieldset className="space-y-3">
            <legend className="text-sm font-semibold text-slate-800">Accounts granted to Trading Truth Layer</legend>
            {accounts.map((account) => (
              <label
                key={account.account_id}
                className={`flex cursor-pointer items-start gap-3 rounded-lg border p-3 ${account.eligible ? "border-slate-200" : "border-slate-100 bg-slate-50 opacity-60"}`}
              >
                <input
                  type="radio"
                  name="ctrader-account"
                  value={account.account_id}
                  disabled={!account.eligible || selecting}
                  checked={selected === account.account_id}
                  onChange={() => setSelected(account.account_id)}
                  className="mt-1"
                />
                <span className="min-w-0 flex-1">
                  <span className="block font-medium text-slate-900">
                    {account.broker_title_short || "cTrader account"} · {account.environment?.toUpperCase() || "Unknown environment"}
                  </span>
                  <span className="mt-1 block text-xs text-slate-500">
                    Trader login: {account.trader_login || "Not supplied"}
                  </span>
                  <span className="mt-1 block break-all font-mono text-xs text-slate-500">
                    cTrader account ID: {account.ctid_trader_account_id}
                  </span>
                  {!account.eligible ? (
                    <span className="mt-1 block text-xs text-amber-700">
                      Environment does not match this Provider Connection.
                    </span>
                  ) : null}
                </span>
              </label>
            ))}
          </fieldset>
        ) : null}

        {hasSelectableAccounts ? (
          <button
            type="button"
            onClick={() => void selectAccount()}
            disabled={!selected || selecting}
            className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50"
          >
            {selecting
              ? enrollmentClaims ? "Creating Provider Connection…" : "Binding account…"
              : enrollmentClaims
                ? accountSelectionSaved ? "Retry connection creation" : "Select account and create connection"
                : "Use selected account"}
          </button>
        ) : null}

        {!error && enrollmentClaims && snapshot && !hasSelectableAccounts ? (
          <p className="text-sm text-slate-600">
            Return to the Provider Connections setup page and start a new enrollment with the matching environment.
          </p>
        ) : null}

        <p className="text-xs text-slate-500">
          OAuth tokens remain server-side and are encrypted before persistence. This browser page never receives or displays access or refresh tokens. New connections are created only after explicit account selection.
        </p>
      </section>
    </main>
  );
}

export default function CTraderOAuthCallbackPage() {
  return (
    <Suspense fallback={<main className="p-8 text-sm text-slate-600">Loading cTrader authorization…</main>}>
      <CallbackContent />
    </Suspense>
  );
}
