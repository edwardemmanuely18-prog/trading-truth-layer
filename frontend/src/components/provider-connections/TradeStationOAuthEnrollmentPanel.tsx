"use client";

import { useState } from "react";
import { apiFetch } from "@/lib/api";

type Props = {
    workspaceId: number;
    createdConnectionId: string | null;
};

type OAuthStartResponse = {
    authorization_url: string;
    status: string;
    expires_at: string;
};

const CONTEXT_KEY = "ttl_tradestation_oauth_context";
const AUTH_ORIGIN = "https://signin.tradestation.com";
const AUTH_PATH = "/authorize";
const CALLBACK_PATH = "/tradestation/oauth/callback";

export default function TradeStationOAuthEnrollmentPanel({
    workspaceId,
    createdConnectionId,
}: Props) {
    const [starting, setStarting] = useState(false);
    const [error, setError] = useState("");

    async function authorize() {
        if (!createdConnectionId || starting) return;
        setStarting(true);
        setError("");
        try {
            const response = await apiFetch<OAuthStartResponse>(
                `/workspaces/${encodeURIComponent(String(workspaceId))}/provider-connections/${encodeURIComponent(createdConnectionId)}/tradestation/oauth/start`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({}),
                    credentials: "include",
                },
            );
            if (!response?.authorization_url) {
                throw new Error("TTL did not return a TradeStation authorization URL.");
            }

            const url = new URL(response.authorization_url);
            if (url.origin !== AUTH_ORIGIN || url.pathname !== AUTH_PATH) {
                throw new Error("TTL returned an unexpected TradeStation authorization destination. Authorization was not started.");
            }
            const state = url.searchParams.get("state");
            const redirectValue = url.searchParams.get("redirect_uri");
            if (!state || !redirectValue) {
                throw new Error("The TradeStation authorization request is missing its state or registered callback.");
            }

            const redirect = new URL(redirectValue);
            const localDevelopmentHttpCallback =
                process.env.NODE_ENV === "development"
                && redirect.protocol === "http:"
                && ["localhost", "127.0.0.1", "[::1]"].includes(redirect.hostname.toLowerCase());
            if (redirect.protocol !== "https:" && !localDevelopmentHttpCallback) {
                throw new Error("TradeStation production callbacks must use HTTPS.");
            }
            if (redirect.origin !== window.location.origin) {
                throw new Error(
                    `This browser is using ${window.location.origin}, but the registered TradeStation callback uses ${redirect.origin}. Configure TRADESTATION_OAUTH_REDIRECT_URI to the exact browser origin and callback.`,
                );
            }
            if (redirect.pathname !== CALLBACK_PATH) {
                throw new Error("The registered TradeStation callback path does not match TTL's OAuth callback page.");
            }

            // Store only one-time CSRF correlation context. No provider token or
            // application secret is returned to or stored by the browser.
            window.sessionStorage.setItem(CONTEXT_KEY, JSON.stringify({
                workspace_id: workspaceId,
                connection_id: createdConnectionId,
                state,
            }));
            window.location.assign(url.toString());
        } catch (err) {
            setError(err instanceof Error ? err.message : "Unable to start TradeStation authorization.");
            setStarting(false);
        }
    }

    return (
        <section className="mt-5 space-y-4 rounded-xl border border-blue-200 bg-blue-50/60 p-5 sm:p-6">
            <header>
                <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-blue-700">Customer OAuth enrollment</p>
                <h2 className="mt-1 text-base font-semibold text-slate-950">Authorize TradeStation</h2>
                <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">
                    TTL uses its managed TradeStation application. You will sign in directly with TradeStation,
                    approve read-only account access, then choose the exact account to connect.
                </p>
            </header>

            <div className="grid gap-3 sm:grid-cols-3">
                <div className="rounded-lg border border-white bg-white p-3">
                    <p className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">Application credentials</p>
                    <p className="mt-1 text-xs font-semibold text-slate-900">Managed by TTL</p>
                </div>
                <div className="rounded-lg border border-white bg-white p-3">
                    <p className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">Refresh token</p>
                    <p className="mt-1 text-xs font-semibold text-slate-900">Encrypted server-side</p>
                </div>
                <div className="rounded-lg border border-white bg-white p-3">
                    <p className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">Requested permissions</p>
                    <p className="mt-1 text-xs font-semibold text-slate-900">Read-only account access</p>
                </div>
            </div>

            {error ? (
                <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-xs leading-5 text-red-800">
                    {error}
                </div>
            ) : null}

            <div className="flex flex-wrap items-center gap-3">
                <button
                    type="button"
                    onClick={() => void authorize()}
                    disabled={!createdConnectionId || starting}
                    className="inline-flex min-h-10 items-center justify-center rounded-lg bg-blue-700 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50"
                >
                    {starting ? "Preparing TradeStation…" : "Authorize with TradeStation"}
                </button>
                {!createdConnectionId ? (
                    <p className="text-xs text-slate-500">Create the Provider Connection first.</p>
                ) : null}
            </div>
            <p className="text-[10px] leading-4 text-slate-500">
                TTL never asks for your TradeStation password, client secret, access token or refresh token.
                The connection remains inactive until authorization and explicit account selection are complete.
            </p>
        </section>
    );
}
