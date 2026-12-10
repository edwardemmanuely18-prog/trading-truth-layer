"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { apiFetch } from "@/lib/api";

type OAuthCallbackContext = { workspace_id: number; connection_id: string; state: string };
type AuthorizedAccount = {
  account_id: string;
  ctid_trader_account_id: string;
  trader_login: string | null;
  broker_title_short: string | null;
  environment: "demo" | "live" | null;
  eligible: boolean;
};

function CallbackContent() {
  const search = useSearchParams();
  const router = useRouter();
  const started = useRef(false);
  const [status, setStatus] = useState("Completing cTrader authorization…");
  const [error, setError] = useState("");
  const [claims, setClaims] = useState<OAuthCallbackContext | null>(null);
  const [accounts, setAccounts] = useState<AuthorizedAccount[]>([]);
  const [selected, setSelected] = useState("");
  const [selecting, setSelecting] = useState(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const code = search.get("code") || "";
    const returnedState = search.get("state") || "";
    const providerError = search.get("error_description") || search.get("error");
    // Authorization codes are one-minute bearer credentials. Remove all
    // callback query values from browser history immediately, including
    // error/mismatch paths, before any validation or asynchronous request.
    window.history.replaceState({}, document.title, window.location.pathname);
    if (providerError) {
      window.sessionStorage.removeItem("ttl_ctrader_oauth_context");
      setError("cTrader did not complete authorization. Return to the workspace and start authorization again.");
      setStatus("Authorization was not completed.");
      return;
    }
    if (!code) {
      setError("The cTrader callback did not include an authorization code. Start authorization again from the workspace.");
      setStatus("Authorization response incomplete.");
      return;
    }
    let context: OAuthCallbackContext;
    const state = returnedState;
    try {
      const storedRaw = window.sessionStorage.getItem("ttl_ctrader_oauth_context");
      const stored = storedRaw ? JSON.parse(storedRaw) as OAuthCallbackContext : null;
      if (!state) {
        throw new Error("cTrader did not return the OAuth state parameter. TTL cannot securely correlate this authorization response. Start authorization again; contact support if this persists.");
      }
      if (!stored || !stored.workspace_id || !stored.connection_id || !stored.state) {
        throw new Error("The initiating TTL browser session is unavailable. Start cTrader authorization again.");
      }
      if (state !== stored.state) {
        throw new Error("The cTrader callback state does not match the state created by this browser session.");
      }
      context = { workspace_id: Number(stored.workspace_id), connection_id: String(stored.connection_id), state };
      setClaims(context);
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
            body: JSON.stringify({ code, state }),
          }
        );
        setStatus("Authorization received. Retrieving accounts granted to this cTrader ID…");
        const response = await apiFetch<{ accounts: AuthorizedAccount[] }>(
          `/workspaces/${encodeURIComponent(String(context.workspace_id))}/provider-connections/${encodeURIComponent(context.connection_id)}/ctrader/oauth/accounts`,
          { cache: "no-store" }
        );
        const rows = Array.isArray(response.accounts) ? response.accounts : [];
        setAccounts(rows);
        const firstEligible = rows.find((row) => row.eligible);
        if (firstEligible) setSelected(firstEligible.account_id);
        setStatus(rows.some((row) => row.eligible)
          ? "Choose the trading account to bind to this workspace connection."
          : "No account in this connection's environment was granted. Reauthorize the correct demo/live account or create a connection for the other environment.");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Unable to complete cTrader authorization.");
        setStatus("Authorization failed.");
      }
    })();
  }, [search]);

  async function selectAccount() {
    if (!claims || !selected) return;
    setSelecting(true);
    setError("");
    try {
      await apiFetch(
        `/workspaces/${encodeURIComponent(String(claims.workspace_id))}/provider-connections/${encodeURIComponent(claims.connection_id)}/ctrader/oauth/accounts/select`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ctid_trader_account_id: selected }),
        }
      );
      router.replace(`/workspace/${encodeURIComponent(String(claims.workspace_id))}/provider-connections/${encodeURIComponent(claims.connection_id)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to select the cTrader account.");
    } finally {
      setSelecting(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-3xl items-center px-5 py-12">
      <section className="w-full space-y-5 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-slate-500">Trading Truth Layer · Provider authorization</p>
        <h1 className="text-2xl font-semibold text-slate-950">cTrader account authorization</h1>
        <p className="text-sm text-slate-600">{status}</p>
        {error ? <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-800">{error}</div> : null}
        {accounts.length > 0 ? (
          <fieldset className="space-y-3">
            <legend className="text-sm font-semibold text-slate-800">Accounts granted to Trading Truth Layer</legend>
            {accounts.map((account) => (
              <label key={account.account_id} className={`flex cursor-pointer items-start gap-3 rounded-lg border p-3 ${account.eligible ? "border-slate-200" : "border-slate-100 bg-slate-50 opacity-60"}`}>
                <input type="radio" name="ctrader-account" value={account.account_id} disabled={!account.eligible} checked={selected === account.account_id} onChange={() => setSelected(account.account_id)} className="mt-1" />
                <span className="min-w-0 flex-1">
                  <span className="block font-medium text-slate-900">{account.broker_title_short || "cTrader account"} · {account.environment?.toUpperCase() || "Unknown environment"}</span>
                  <span className="mt-1 block text-xs text-slate-500">Trader login: {account.trader_login || "Not supplied"}</span>
                  <span className="mt-1 block break-all font-mono text-xs text-slate-500">cTrader account ID: {account.ctid_trader_account_id}</span>
                  {!account.eligible ? <span className="mt-1 block text-xs text-amber-700">Environment does not match this Provider Connection.</span> : null}
                </span>
              </label>
            ))}
            <button type="button" onClick={() => void selectAccount()} disabled={!selected || selecting} className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">
              {selecting ? "Binding account…" : "Use selected account"}
            </button>
          </fieldset>
        ) : null}
        {!error && accounts.length === 0 && status.includes("No account") ? <p className="text-sm text-slate-600">Return to the Provider Connections cTrader page and reauthorize the account with the correct environment.</p> : null}
        <p className="text-xs text-slate-500">OAuth tokens remain server-side and are encrypted before persistence. This browser page never receives or displays access or refresh tokens.</p>
      </section>
    </main>
  );
}

export default function CTraderOAuthCallbackPage() {
  return <Suspense fallback={<main className="p-8 text-sm text-slate-600">Loading cTrader authorization…</main>}><CallbackContent /></Suspense>;
}
