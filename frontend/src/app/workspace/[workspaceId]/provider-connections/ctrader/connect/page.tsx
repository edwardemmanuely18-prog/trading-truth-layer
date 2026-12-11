"use client";

import { useEffect } from "react";
import { useParams, useRouter } from "next/navigation";

/**
 * Compatibility redirect for previously bookmarked cTrader connect URLs.
 * The canonical customer workflow is the shared Desktop Provider Connection
 * page with provider=cTrader; do not maintain a second connection-entry UI.
 */
export default function CTraderConnectRedirectPage() {
    const params = useParams<{ workspaceId: string }>();
    const router = useRouter();
    const workspaceId = String(params.workspaceId || "");

    useEffect(() => {
        if (!workspaceId) return;
        router.replace(
            `/workspace/${encodeURIComponent(workspaceId)}/provider-connections/desktop/new?provider=cTrader`,
        );
    }, [router, workspaceId]);

    return (
        <main className="flex min-h-screen items-center justify-center bg-slate-50 px-6">
            <p className="text-sm text-slate-600">Opening the shared Desktop Provider Connection page…</p>
        </main>
    );
}
