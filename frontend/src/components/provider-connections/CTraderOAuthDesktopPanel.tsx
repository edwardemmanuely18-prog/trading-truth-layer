"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { apiFetch } from "@/lib/api";
import {
    clearCTraderOAuthCallbackContext,
    rememberCTraderOAuthCallbackContext,
} from "./ctraderOAuthCallbackContext";

type ProviderConnectionRow = {
    id: string;
    provider: string;
    connection_name: string;
    engine: string;
    environment: "demo" | "live" | string;
    status: string;
    connected?: boolean;
    verified?: boolean;
};

type OAuthStartResponse = {
    authorization_url: string;
    status: string;
    expires_at: string;
};

type Props = {
    workspaceId: number;
    createdConnectionId: string | null;
};

const CTRADER_AUTH_ORIGIN = "https://id.ctrader.com";
const CTRADER_AUTH_PATH = "/my/settings/openapi/grantingaccess/";

function isCTraderConnection(row: ProviderConnectionRow): boolean {
    const provider = String(row.provider || "").trim().toLowerCase();
    const engine = String(row.engine || "").trim().toLowerCase();
    return ["ctrader", "c trader"].includes(provider)
        && ["desktop_trading_engine", "desktop_engine"].includes(engine);
}

function connectionStatus(row: ProviderConnectionRow): string {
    const parts = [String(row.environment || "unknown").toUpperCase()];
    parts.push(row.connected ? "Connected" : String(row.status || "Pending"));
    parts.push(row.verified ? "Verified" : "Not verified");
    return parts.join(" · ");
}

export default function CTraderOAuthDesktopPanel({
    workspaceId,
    createdConnectionId,
}: Props) {
    const [connections, setConnections] = useState<ProviderConnectionRow[]>([]);
    const [loading, setLoading] = useState(true);
    const [startingId, setStartingId] = useState<string | null>(null);
    const [error, setError] = useState("");

    const loadConnections = useCallback(async () => {
        if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
            setError("The current workspace could not be resolved.");
            setLoading(false);
            return;
        }
        setLoading(true);
        setError("");
        try {
            const rows = await apiFetch<ProviderConnectionRow[]>(
                `/workspaces/${encodeURIComponent(String(workspaceId))}/provider-connections/connections`,
                { cache: "no-store" },
            );
            setConnections(Array.isArray(rows) ? rows.filter(isCTraderConnection) : []);
        } catch (err) {
            setError(err instanceof Error ? err.message : "Unable to load cTrader connections.");
        } finally {
            setLoading(false);
        }
    }, [workspaceId]);

    useEffect(() => {
        void loadConnections();
    }, [loadConnections, createdConnectionId]);

    const sortedConnections = useMemo(
        () => [...connections].sort((a, b) => a.connection_name.localeCompare(b.connection_name)),
        [connections],
    );

    async function authorize(connection: ProviderConnectionRow) {
        if (startingId) return;
        setStartingId(connection.id);
        setError("");
        let pendingState: string | null = null;
        try {
            const response = await apiFetch<OAuthStartResponse>(
                `/workspaces/${encodeURIComponent(String(workspaceId))}/provider-connections/${encodeURIComponent(connection.id)}/ctrader/oauth/start`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({}),
                },
            );

            if (!response?.authorization_url) {
                throw new Error("TTL did not return a cTrader authorization URL.");
            }

            const authorizationUrl = new URL(response.authorization_url);
            if (
                authorizationUrl.origin !== CTRADER_AUTH_ORIGIN
                || !authorizationUrl.pathname.startsWith(CTRADER_AUTH_PATH)
            ) {
                throw new Error("TTL returned an unexpected cTrader authorization destination. Authorization was not started.");
            }

            const signedState = authorizationUrl.searchParams.get("state");
            const redirectUriValue = authorizationUrl.searchParams.get("redirect_uri");
            if (!signedState) {
                throw new Error("TTL did not return the signed cTrader authorization state.");
            }
            if (!redirectUriValue) {
                throw new Error("The cTrader authorization request has no registered callback URI.");
            }

            const redirectUri = new URL(redirectUriValue);
            const loopbackHosts = new Set(["localhost", "127.0.0.1", "::1"]);
            const localDevelopmentHttpCallback =
                process.env.NODE_ENV === "development"
                && redirectUri.protocol === "http:"
                && loopbackHosts.has(redirectUri.hostname.toLowerCase());
            if (redirectUri.protocol !== "https:" && !localDevelopmentHttpCallback) {
                throw new Error("Production cTrader callbacks must use HTTPS. HTTP callbacks are permitted only for localhost/loopback during local development.");
            }
            if (redirectUri.origin !== window.location.origin) {
                throw new Error(
                    `This browser is using ${window.location.origin}, but the registered cTrader callback uses ${redirectUri.origin}. The OAuth callback must use the same browser origin so the one-time state and callback cookie remain available. In local development, configure CTRADER_OAUTH_REDIRECT_URI to this exact localhost origin plus /ctrader/oauth/callback and register that exact URI with Spotware.`,
                );
            }
            if (redirectUri.pathname !== "/ctrader/oauth/callback") {
                throw new Error("The registered cTrader callback path does not match TTL's OAuth callback page.");
            }

            // Store only the signed one-time state and minimum connection context.
            // A short-lived same-origin fallback supports callbacks opened by
            // Spotware in a different tab; no provider tokens enter browser storage.
            pendingState = signedState;
            rememberCTraderOAuthCallbackContext({
                kind: "legacy",
                context: {
                    workspace_id: workspaceId,
                    connection_id: connection.id,
                    state: signedState,
                },
            });
            window.location.assign(authorizationUrl.toString());
        } catch (err) {
            if (pendingState) clearCTraderOAuthCallbackContext(pendingState);
            setError(err instanceof Error ? err.message : "Unable to start cTrader authorization.");
            setStartingId(null);
        }
    }

    return (
        <section className="space-y-5 rounded-xl border border-blue-200 bg-blue-50/60 p-6">
            <header className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-3">
                    <h3 className="text-lg font-semibold text-slate-950">Workspace cTrader authorizations</h3>
                    <button
                        type="button"
                        onClick={() => void loadConnections()}
                        disabled={loading || startingId !== null}
                        className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 disabled:opacity-50"
                    >
                        Refresh
                    </button>
                </div>
                <p className="max-w-4xl text-sm leading-6 text-slate-600">
                    Create the connection using the shared Connection Details above. Then authorize each connection separately. Each authorization is bound to the current workspace member and one selected demo or live account.
                </p>
                <div className="grid gap-3 sm:grid-cols-3">
                    <div className="rounded-lg border border-white bg-white p-3">
                        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Application credentials</p>
                        <p className="mt-1 text-sm font-medium text-slate-900">Managed by TTL</p>
                    </div>
                    <div className="rounded-lg border border-white bg-white p-3">
                        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">OAuth token storage</p>
                        <p className="mt-1 text-sm font-medium text-slate-900">Encrypted server-side</p>
                    </div>
                    <div className="rounded-lg border border-white bg-white p-3">
                        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Permission requested</p>
                        <p className="mt-1 text-sm font-medium text-slate-900">Read-only account access</p>
                    </div>
                </div>
            </header>

            {createdConnectionId ? (
                <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
                    The connection was created. Select its Authorize action below to continue with Spotware.
                </div>
            ) : null}
            {error ? (
                <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm leading-6 text-red-800">
                    {error}
                </div>
            ) : null}
            {loading ? (
                <p className="py-4 text-sm text-slate-500">Loading workspace cTrader connections…</p>
            ) : sortedConnections.length === 0 ? (
                <div className="rounded-lg border border-dashed border-slate-300 bg-white p-5 text-sm leading-6 text-slate-600">
                    No cTrader connections exist in this workspace yet. Complete the Connection Name and Environment fields above, then select <strong>Create cTrader Connection</strong> below.
                </div>
            ) : (
                <div className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
                    {sortedConnections.map((connection) => (
                        <div key={connection.id} className="flex flex-wrap items-center justify-between gap-4 p-4">
                            <div className="min-w-0">
                                <p className="font-semibold text-slate-900">{connection.connection_name}</p>
                                <p className="mt-1 text-xs text-slate-500">{connectionStatus(connection)}</p>
                                <p className="mt-1 break-all text-xs text-slate-400">{connection.id}</p>
                                {createdConnectionId === connection.id ? (
                                    <p className="mt-1 text-xs font-semibold text-emerald-700">Created in this session</p>
                                ) : null}
                            </div>
                            <div className="flex flex-wrap items-center gap-2">
                                <Link
                                    href={`/workspace/${encodeURIComponent(String(workspaceId))}/provider-connections/${encodeURIComponent(connection.id)}`}
                                    className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                                >
                                    Details
                                </Link>
                                <button
                                    type="button"
                                    onClick={() => void authorize(connection)}
                                    disabled={startingId !== null || loading}
                                    className="rounded-lg bg-blue-700 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50"
                                >
                                    {startingId === connection.id ? "Preparing authorization…" : "Authorize cTrader"}
                                </button>
                            </div>
                        </div>
                    ))}
                </div>
            )}

            <p className="text-xs leading-5 text-slate-500">
                Access tokens and refresh tokens are never entered, returned to the browser, or displayed here. Account discovery and explicit account selection take place after the provider callback.
            </p>
        </section>
    );
}
