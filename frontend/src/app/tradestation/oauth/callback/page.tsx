"use client";

import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { apiFetch } from "@/lib/api";

type OAuthContext = {
    workspace_id: number;
    connection_id: string;
    state: string;
    authorization_complete?: boolean;
};

type TradeStationAccount = {
    account_id: string;
    account_name: string | null;
    account_type: string | null;
    currency: string | null;
    status: string | null;
    environment: string;
    eligible: boolean;
};

const CONTEXT_KEY = "ttl_tradestation_oauth_context";

function CallbackContent() {
    const search = useSearchParams();
    const router = useRouter();
    const started = useRef(false);
    const [context, setContext] = useState<OAuthContext | null>(null);
    const [accounts, setAccounts] = useState<TradeStationAccount[]>([]);
    const [selectedAccountId, setSelectedAccountId] = useState("");
    const [status, setStatus] = useState("Completing TradeStation authorization…");
    const [error, setError] = useState("");
    const [selecting, setSelecting] = useState(false);
    const [authorizationComplete, setAuthorizationComplete] = useState(false);
    const [loadingAccounts, setLoadingAccounts] = useState(false);

    const loadAuthorizedAccounts = useCallback(async (target: OAuthContext) => {
        setLoadingAccounts(true);
        setError("");
        const base = `/workspaces/${encodeURIComponent(String(target.workspace_id))}/provider-connections/${encodeURIComponent(target.connection_id)}/tradestation/oauth`;
        try {
            const response = await apiFetch<{ accounts: TradeStationAccount[] }>(
                `${base}/accounts`,
                { cache: "no-store", credentials: "include" },
            );
            const rows = Array.isArray(response.accounts) ? response.accounts : [];
            setAccounts(rows);
            setStatus(rows.length
                ? "Select the exact TradeStation account to bind to this Provider Connection."
                : "TradeStation returned no accounts for this identity. You can retry discovery or reauthorize the intended customer account.");
        } catch (err) {
            setStatus("TradeStation authorization is saved, but account discovery could not finish.");
            setError(err instanceof Error ? err.message : "Unable to retrieve TradeStation accounts.");
        } finally {
            setLoadingAccounts(false);
        }
    }, []);

    async function retryAccountDiscovery() {
        if (!context || !authorizationComplete || loadingAccounts) return;
        await loadAuthorizedAccounts(context);
    }

    useEffect(() => {
        if (started.current) return;
        started.current = true;

        const code = search.get("code") || "";
        const returnedState = search.get("state") || "";
        const providerError = search.get("error_description") || search.get("error");

        // Strip OAuth query values before any API request or error rendering.
        window.history.replaceState({}, document.title, window.location.pathname);

        if (providerError) {
            window.sessionStorage.removeItem(CONTEXT_KEY);
            setStatus("TradeStation authorization was not completed.");
            setError("TradeStation declined or cancelled the authorization. Return to Provider Connections and retry.");
            return;
        }
        if (!code || !returnedState) {
            try {
                const raw = window.sessionStorage.getItem(CONTEXT_KEY);
                const parsed = raw ? JSON.parse(raw) as OAuthContext : null;
                if (
                    parsed?.authorization_complete === true
                    && Number.isSafeInteger(Number(parsed.workspace_id))
                    && parsed.connection_id
                    && parsed.state
                ) {
                    const resumed: OAuthContext = {
                        workspace_id: Number(parsed.workspace_id),
                        connection_id: String(parsed.connection_id),
                        state: String(parsed.state),
                        authorization_complete: true,
                    };
                    setContext(resumed);
                    setAuthorizationComplete(true);
                    setStatus("TradeStation authorization was already completed. Resuming account discovery…");
                    void loadAuthorizedAccounts(resumed);
                    return;
                }
            } catch {
                // Invalid or stale session-storage state is cleared below.
            }
            window.sessionStorage.removeItem(CONTEXT_KEY);
            setStatus("The authorization response is incomplete.");
            setError("TradeStation did not return both an authorization code and state. Start authorization again from TTL.");
            return;
        }

        let stored: OAuthContext;
        try {
            const raw = window.sessionStorage.getItem(CONTEXT_KEY);
            const parsed = raw ? JSON.parse(raw) as OAuthContext : null;
            if (
                !parsed
                || !Number.isSafeInteger(Number(parsed.workspace_id))
                || !parsed.connection_id
                || !parsed.state
                || parsed.state !== returnedState
            ) {
                throw new Error("The TradeStation callback does not match the authorization initiated in this browser session.");
            }
            stored = {
                workspace_id: Number(parsed.workspace_id),
                connection_id: String(parsed.connection_id),
                state: returnedState,
            };
            setContext(stored);
        } catch (err) {
            window.sessionStorage.removeItem(CONTEXT_KEY);
            setStatus("The authorization response could not be validated.");
            setError(err instanceof Error ? err.message : "The TradeStation authorization state is invalid.");
            return;
        }

        void (async () => {
            const base = `/workspaces/${encodeURIComponent(String(stored.workspace_id))}/provider-connections/${encodeURIComponent(stored.connection_id)}/tradestation/oauth`;
            try {
                await apiFetch(
                    `${base}/complete`,
                    {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ code, state: returnedState }),
                        credentials: "include",
                    },
                );
                const completedContext: OAuthContext = {
                    ...stored,
                    authorization_complete: true,
                };
                window.sessionStorage.setItem(CONTEXT_KEY, JSON.stringify(completedContext));
                setContext(completedContext);
                setAuthorizationComplete(true);
                setStatus("TradeStation authorization is complete. Retrieving accounts granted to this identity…");
                await loadAuthorizedAccounts(completedContext);
            } catch (err) {
                window.sessionStorage.removeItem(CONTEXT_KEY);
                setStatus("TradeStation authorization could not be completed.");
                setError(err instanceof Error ? err.message : "Unable to complete TradeStation authorization.");
            }
        })();
    }, [search, loadAuthorizedAccounts]);

    async function bindSelectedAccount() {
        if (!context || !selectedAccountId || selecting) return;
        setSelecting(true);
        setError("");
        try {
            await apiFetch(
                `/workspaces/${encodeURIComponent(String(context.workspace_id))}/provider-connections/${encodeURIComponent(context.connection_id)}/tradestation/oauth/accounts/select`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ account_id: selectedAccountId }),
                    credentials: "include",
                },
            );
            window.sessionStorage.removeItem(CONTEXT_KEY);
            router.replace(
                `/workspace/${encodeURIComponent(String(context.workspace_id))}/provider-connections/${encodeURIComponent(context.connection_id)}`,
            );
        } catch (err) {
            setError(err instanceof Error ? err.message : "Unable to bind the selected TradeStation account.");
        } finally {
            setSelecting(false);
        }
    }

    return (
        <main className="mx-auto flex min-h-screen w-full max-w-3xl items-center px-5 py-12">
            <section className="w-full space-y-5 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
                <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-500">Trading Truth Layer · Provider authorization</p>
                <h1 className="text-xl font-semibold text-slate-950">TradeStation account selection</h1>
                <p className="text-sm leading-6 text-slate-600">{status}</p>

                {error ? (
                    <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm leading-5 text-red-800">
                        {error}
                    </div>
                ) : null}

                {authorizationComplete && accounts.length === 0 ? (
                    <button
                        type="button"
                        onClick={() => void retryAccountDiscovery()}
                        disabled={loadingAccounts}
                        className="inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                        {loadingAccounts ? "Retrieving permitted accounts…" : "Retry account discovery"}
                    </button>
                ) : null}

                {accounts.length > 0 ? (
                    <fieldset className="space-y-3">
                        <legend className="text-sm font-semibold text-slate-800">Accounts available to this TradeStation identity</legend>
                        {accounts.map((account) => (
                            <label
                                key={account.account_id}
                                className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-200 p-3 transition hover:border-blue-300"
                            >
                                <input
                                    type="radio"
                                    name="tradestation-account"
                                    value={account.account_id}
                                    checked={selectedAccountId === account.account_id}
                                    onChange={() => setSelectedAccountId(account.account_id)}
                                    className="mt-1"
                                />
                                <span className="min-w-0 flex-1">
                                    <span className="block text-sm font-semibold text-slate-900">
                                        {account.account_name || "TradeStation account"}
                                    </span>
                                    <span className="mt-1 block text-xs text-slate-600">
                                        {account.account_type || "Account type not reported"} · {account.currency || "Currency not reported"} · {String(account.environment || "unknown").toUpperCase()}
                                    </span>
                                    <span className="mt-1 block break-all font-mono text-xs text-slate-500">{account.account_id}</span>
                                    {account.status ? <span className="mt-1 block text-xs text-slate-500">Provider status: {account.status}</span> : null}
                                </span>
                            </label>
                        ))}
                        <button
                            type="button"
                            onClick={() => void bindSelectedAccount()}
                            disabled={!selectedAccountId || selecting}
                            className="inline-flex min-h-10 items-center justify-center rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            {selecting ? "Binding account…" : "Bind selected account"}
                        </button>
                    </fieldset>
                ) : null}

                <p className="text-xs leading-5 text-slate-500">
                    Account selection is explicit; TTL does not select the first account automatically.
                    Refresh credentials remain encrypted server-side. This page never receives or displays OAuth tokens.
                </p>
            </section>
        </main>
    );
}

export default function TradeStationOAuthCallbackPage() {
    return (
        <Suspense fallback={<main className="p-8 text-sm text-slate-600">Loading TradeStation authorization…</main>}>
            <CallbackContent />
        </Suspense>
    );
}
