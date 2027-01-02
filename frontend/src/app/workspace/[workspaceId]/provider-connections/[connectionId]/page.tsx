"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import Navbar from "@/components/Navbar";
import DesktopAgentProviderSelectionPanel, {
    type DesktopAgentProviderSelection,
} from "@/components/provider-connections/DesktopAgentProviderSelectionPanel";
import { decodeProviderConnectionRouteParam } from "@/lib/providerConnectionRoute";
import {
    bindDesktopAgentToProviderConnection,
    deleteProviderConnection,
    downloadDesktopBridge,
    getProviderConnection,
    synchronizeProviderConnection,
    verifyProviderConnection,
    type ProviderConnectionDetail,
} from "@/lib/api";

type Action = "idle" | "verify" | "synchronize" | "delete" | "download_bridge" | "bind_agent";
type Tone = "success" | "warning" | "danger" | "neutral";

function humanize(value: string | null | undefined): string {
    if (!value) return "Not reported";
    return value.trim().replace(/[_-]+/g, " ").replace(/\s+/g, " ").toLowerCase()
        .replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function count(value: number | null | undefined): string {
    return typeof value === "number" && Number.isFinite(value)
        ? new Intl.NumberFormat().format(value)
        : "Not reported";
}

function dateLabel(value: string | null | undefined): string {
    if (!value) return "Not recorded";
    const date = new Date(value);
    return Number.isNaN(date.getTime())
        ? "Not recorded"
        : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

function statusTone(value: string): Tone {
    const normalized = value.trim().toLowerCase();
    if (["connected", "healthy", "verified", "active", "success", "succeeded"].includes(normalized)) return "success";
    if (["synchronizing", "pending", "warning", "waiting_for_bridge", "degraded"].includes(normalized)) return "warning";
    if (["failed", "error", "unhealthy"].includes(normalized)) return "danger";
    return "neutral";
}

function StatusPill({ label, tone = "neutral" }: { label: string; tone?: Tone }) {
    const colors: Record<Tone, string> = {
        success: "border-emerald-200 bg-emerald-50 text-emerald-800",
        warning: "border-amber-200 bg-amber-50 text-amber-800",
        danger: "border-rose-200 bg-rose-50 text-rose-800",
        neutral: "border-slate-200 bg-slate-100 text-slate-600",
    };
    return <span className={"inline-flex rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] " + colors[tone]}>{label}</span>;
}

function MetricCard({ label, value, detail }: { label: string; value: string | number; detail: string }) {
    return (
        <article className="rounded-xl border border-slate-200 border-t-[3px] border-t-blue-600 bg-white p-4">
            <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">{label}</p>
            <p className="mt-2.5 text-[24px] font-semibold leading-none tracking-tight text-slate-950 tabular-nums">{value}</p>
            <p className="mt-2 text-[10px] leading-4 text-slate-500">{detail}</p>
        </article>
    );
}

function DetailRow({ label, value }: { label: string; value: React.ReactNode }) {
    return (
        <div className="flex flex-col gap-1 border-b border-slate-100 py-3 last:border-b-0 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
            <dt className="text-[10px] font-semibold uppercase tracking-[0.09em] text-slate-400">{label}</dt>
            <dd className="min-w-0 break-words text-xs font-medium text-slate-800 sm:text-right">{value}</dd>
        </div>
    );
}

export default function ProviderConnectionDetailPage() {
    const params = useParams<{ workspaceId: string; connectionId: string }>();
    const router = useRouter();
    const workspaceId = Number(params.workspaceId);
    const connectionId = decodeProviderConnectionRouteParam(params.connectionId);

    const [connection, setConnection] = useState<ProviderConnectionDetail | null>(null);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [action, setAction] = useState<Action>("idle");
    const [error, setError] = useState<string | null>(null);
    const [feedback, setFeedback] = useState<{ tone: "success" | "error"; message: string } | null>(null);
    const [agentSelection, setAgentSelection] = useState<DesktopAgentProviderSelection | null>(null);

    const load = useCallback(async (quiet = false) => {
        if (quiet) setRefreshing(true);
        else setLoading(true);
        setError(null);
        // A successful explicit refresh must clear stale action feedback. Action
        // handlers set their new result after the refreshed connection is loaded.
        setFeedback(null);
        try {
            const result = await getProviderConnection(workspaceId, connectionId);
            setConnection(result);
        } catch (caught) {
            setError(caught instanceof Error ? caught.message : "Provider connection details could not be loaded.");
        } finally {
            setLoading(false);
            setRefreshing(false);
        }
    }, [workspaceId, connectionId]);

    useEffect(() => {
        if (!Number.isSafeInteger(workspaceId) || workspaceId < 1 || !connectionId) {
            setError("A valid workspace and provider connection are required.");
            setLoading(false);
            return;
        }
        void load();
    }, [workspaceId, connectionId, load]);

    async function handleVerify() {
        setAction("verify");
        setFeedback(null);
        try {
            const result = await verifyProviderConnection(workspaceId, connectionId);
            await load(true);
            setFeedback({
                tone: result?.verified ? "success" : "error",
                message: result?.verified
                    ? "Provider verification completed successfully."
                    : "Verification completed, but this connection is not verified. Review the provider and bridge state.",
            });
        } catch (caught) {
            setFeedback({ tone: "error", message: caught instanceof Error ? caught.message : "Provider verification could not be completed." });
        } finally {
            setAction("idle");
        }
    }

    async function handleBridgeDownload() {
        if (!connection?.bridge_required || connection.bridge_mode !== "paired_https" || !connection.bridge_download_url) {
            setFeedback({
                tone: "error",
                message: "The paired IBKR bridge download is not available for this connection.",
            });
            return;
        }
        setAction("download_bridge");
        setFeedback(null);
        try {
            const safeName = connection.connection_name
                .replace(/[^a-zA-Z0-9_-]+/g, "_")
                .replace(/^_+|_+$/g, "") || "connection";
            await downloadDesktopBridge(
                workspaceId,
                connectionId,
                connection.bridge_download_url,
                "TTL_IBKR_Bridge_" + safeName + ".zip",
            );
            setFeedback({
                tone: "success",
                message: "The source-based TTL IBKR Bridge pilot was downloaded. Extract it into a private folder on the same computer as IB Gateway or TWS. Review the included PowerShell launcher and follow the setup instructions; 64-bit Python 3.12, the official IBKR TWS API Python source, and internet access are required.",
            });
        } catch (caught) {
            setFeedback({
                tone: "error",
                message: caught instanceof Error
                    ? caught.message
                    : "The TTL IBKR Bridge package could not be downloaded.",
            });
        } finally {
            setAction("idle");
        }
    }

    async function handleSynchronize() {
        if (!connection?.verified) {
            setFeedback({ tone: "error", message: "Verify this connection before requesting synchronization." });
            return;
        }
        setAction("synchronize");
        setFeedback(null);
        try {
            await synchronizeProviderConnection(workspaceId, connectionId);
            await load(true);
            setFeedback({ tone: "success", message: "Synchronization was requested. Refresh the connection to inspect its latest state." });
        } catch (caught) {
            setFeedback({ tone: "error", message: caught instanceof Error ? caught.message : "Synchronization could not be started." });
        } finally {
            setAction("idle");
        }
    }

    async function handleDelete() {
        if (!connection) return;
        if (!window.confirm("Delete \"" + connection.connection_name + "\"? This removes the workspace connection and requests its configured runtime cleanup.")) return;
        setAction("delete");
        setFeedback(null);
        try {
            const result = await deleteProviderConnection(workspaceId, connectionId);
            setFeedback({
                tone: result.cleanup_status === "complete" ? "success" : "error",
                message: result.cleanup_status === "complete"
                    ? "Connection deleted and cleanup completed."
                    : "Connection deleted. Runtime cleanup remains queued for retry.",
            });
            router.push("/workspace/" + workspaceId + "/provider-connections");
        } catch (caught) {
            setFeedback({ tone: "error", message: caught instanceof Error ? caught.message : "Connection deletion could not be completed." });
        } finally {
            setAction("idle");
        }
    }

    async function handleBindDesktopAgent() {
        if (!connection || !agentSelection || action !== "idle") return;
        if (agentSelection.account_selection_required && !agentSelection.account_ref) {
            setFeedback({
                tone: "error",
                message: "Select the exact account reported for this installation before binding it.",
            });
            return;
        }
        const replaceExisting = Boolean(connection.desktop_agent_binding);
        if (replaceExisting && !window.confirm(
            "Replace the existing Windows Agent / installation binding for this Provider Connection? The new selection will become the active discovery binding.",
        )) return;

        setAction("bind_agent");
        setFeedback(null);
        try {
            await bindDesktopAgentToProviderConnection(workspaceId, connectionId, {
                agent_id: agentSelection.agent_id,
                installation_id: agentSelection.installation_id,
                account_ref: agentSelection.account_ref,
                inventory_sha256: agentSelection.inventory_sha256,
                replace_existing: replaceExisting,
            });
            await load(true);
            setAgentSelection(null);
            setFeedback({
                tone: "success",
                message: "The Windows Agent, installation and selected account were bound through Provider Source Context. This records discovery provenance only; provider authentication and verification remain separate.",
            });
        } catch (caught) {
            setFeedback({
                tone: "error",
                message: caught instanceof Error
                    ? caught.message
                    : "The Windows Agent selection could not be bound to this Provider Connection.",
            });
        } finally {
            setAction("idle");
        }
    }

    if (loading) {
        return (
            <div className="min-h-screen bg-slate-50">
                <Navbar />
                <main className="mx-auto max-w-[1440px] px-5 py-6 sm:px-7 lg:px-9">
                    <section className="rounded-xl border border-slate-200 bg-white p-5" role="status" aria-busy="true">
                        <div className="h-4 w-56 animate-pulse rounded bg-slate-100" />
                        <p className="mt-3 text-xs text-slate-500">Loading provider connection details…</p>
                        <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{[0,1,2,3].map((item) => <div key={item} className="h-24 animate-pulse rounded-lg bg-slate-100" />)}</div>
                    </section>
                </main>
            </div>
        );
    }

    if (!connection) {
        return (
            <div className="min-h-screen bg-slate-50">
                <Navbar />
                <main className="mx-auto max-w-[1440px] px-5 py-6 sm:px-7 lg:px-9">
                    <section className="rounded-xl border border-slate-200 bg-white p-5" role="alert">
                        <h1 className="text-sm font-semibold text-slate-950">Provider connection unavailable</h1>
                        <p className="mt-2 text-xs leading-5 text-slate-600">{error || "The requested connection could not be found."}</p>
                        <div className="mt-4 flex flex-wrap gap-2">
                            <button type="button" onClick={() => void load()} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">Retry</button>
                            <button type="button" onClick={() => router.push("/workspace/" + workspaceId + "/provider-connections")} className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800">Back to connections</button>
                        </div>
                    </section>
                </main>
            </div>
        );
    }

    const statistics = connection.statistics;
    const busy = action !== "idle";
    const normalizedProvider = connection.provider.trim().toLowerCase().replace(/[_-]+/g, " ").replace(/\s+/g, " ");
    const supportsWindowsAgentBinding =
        connection.engine.trim().toLowerCase() === "desktop_trading_engine" &&
        ["metatrader 4", "metatrader 5"].includes(normalizedProvider);

    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar />
            <main className="mx-auto max-w-[1440px] px-5 pb-12 pt-6 sm:px-7 lg:px-9">
                <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
                    <div className="grid gap-5 px-5 py-5 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-7">
                        <div>
                            <Link href={"/workspace/" + workspaceId + "/provider-connections"} className="text-[10px] font-semibold text-slate-300 hover:text-white">← Provider Connections</Link>
                            <div className="mt-3 flex flex-wrap items-center gap-2">
                                <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Connection record</span>
                                <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">{humanize(connection.engine)}</span>
                            </div>
                            <h1 className="mt-3 break-words text-2xl font-semibold tracking-tight sm:text-3xl">{connection.connection_name}</h1>
                            <p className="mt-2 text-xs text-slate-300">{humanize(connection.provider)} · {humanize(connection.environment)}</p>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 lg:justify-end">
                            <button type="button" disabled={busy || refreshing} onClick={() => void load(true)} className="rounded-lg border border-white/20 px-3 py-2 text-xs font-semibold text-white hover:bg-white/10 disabled:opacity-50">{refreshing ? "Refreshing…" : "Refresh"}</button>
                            <button type="button" disabled={busy} onClick={() => void handleVerify()} className="rounded-lg border border-blue-300/30 bg-blue-500 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-400 disabled:opacity-50">{action === "verify" ? "Verifying…" : connection.verified ? "Re-verify" : "Verify"}</button>
                            <button type="button" disabled={busy || !connection.verified} title={!connection.verified ? "Verification is required before synchronization." : "Request connection synchronization"} onClick={() => void handleSynchronize()} className="rounded-lg bg-white px-3 py-2 text-xs font-semibold text-slate-950 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50">{action === "synchronize" ? "Synchronizing…" : "Synchronize"}</button>
                        </div>
                    </div>
                    <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.035] sm:grid-cols-4">
                        <HeroMetric label="Connection status" value={humanize(connection.status)} />
                        <HeroMetric label="Health" value={humanize(connection.health)} />
                        <HeroMetric label="Verification" value={connection.verified ? "Verified" : "Not verified"} />
                        <HeroMetric label="Environment" value={humanize(connection.environment)} />
                    </div>
                </header>

                {error ? <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900" role="status">{error}</div> : null}
                {feedback ? (
                    <div className={"mt-4 rounded-xl border p-3 text-xs " + (feedback.tone === "success" ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-rose-200 bg-rose-50 text-rose-800")} role="status">{feedback.message}</div>
                ) : null}

                {supportsWindowsAgentBinding ? (
                    <section className="mt-5 rounded-xl border border-slate-200 bg-white p-5">
                        <div className="flex flex-wrap items-start justify-between gap-3">
                            <div>
                                <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Stage 5 · Windows Agent binding</p>
                                <h2 className="mt-1 text-sm font-semibold text-slate-950">Bind the approved computer and exact terminal</h2>
                                <p className="mt-2 max-w-3xl text-xs leading-5 text-slate-600">
                                    Select an active, approved Agent, the exact {humanize(connection.provider)} installation and (when reported) its exact account. TTL validates the latest inventory digest and stores only opaque references and privacy-minimized discovery metadata in Provider Source Context.
                                </p>
                            </div>
                            <StatusPill
                                label={connection.desktop_agent_binding ? "Discovery bound" : "Not bound"}
                                tone={connection.desktop_agent_binding ? "success" : "warning"}
                            />
                        </div>
                        {connection.desktop_agent_binding ? (
                            <div className="mt-4 grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 sm:grid-cols-2">
                                <div>
                                    <p className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Approved computer</p>
                                    <p className="mt-1 text-xs font-semibold text-slate-900">{connection.desktop_agent_binding.agent.agent_label || "Windows Agent"}</p>
                                    <p className="mt-1 text-[10px] text-slate-500">Bound {dateLabel(connection.desktop_agent_binding.bound_at)}</p>
                                </div>
                                <div>
                                    <p className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Installation</p>
                                    <p className="mt-1 text-xs font-semibold text-slate-900">{connection.desktop_agent_binding.installation.display_name || humanize(connection.provider)}</p>
                                    <p className="mt-1 text-[10px] text-slate-500">
                                        {connection.desktop_agent_binding.account?.account_label || "No provider account reference"}
                                        {" · "}
                                        {humanize(connection.desktop_agent_binding.provider_verification_status)}
                                    </p>
                                </div>
                            </div>
                        ) : null}
                        <div className="mt-4">
                            <DesktopAgentProviderSelectionPanel
                                workspaceId={workspaceId}
                                provider={connection.provider}
                                onSelectionChange={setAgentSelection}
                            />
                        </div>
                        <div className="mt-4 flex flex-wrap items-center gap-3">
                            <button
                                type="button"
                                disabled={
                                    busy ||
                                    !agentSelection ||
                                    (agentSelection.account_selection_required && !agentSelection.account_ref)
                                }
                                onClick={() => void handleBindDesktopAgent()}
                                className="inline-flex min-h-10 items-center justify-center rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                            >
                                {action === "bind_agent"
                                    ? "Binding selection…"
                                    : connection.desktop_agent_binding
                                        ? "Replace Agent binding"
                                        : "Bind selected computer"}
                            </button>
                            <p className="text-[10px] leading-4 text-slate-500">
                                Binding is not provider verification, bridge pairing or evidence acquisition. Verify remains a separate step after the provider-native connection is ready.
                            </p>
                        </div>
                    </section>
                ) : null}

                {connection.bridge_required && connection.bridge_mode === "paired_https" ? (
                    <section className="mt-5 rounded-xl border border-slate-200 bg-white p-5">
                        <div className="flex flex-wrap items-start justify-between gap-3">
                            <div>
                                <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">IBKR paired local bridge</p>
                                <h2 className="mt-1 text-sm font-semibold text-slate-950">Connect IB Gateway or TWS on this computer</h2>
                                <p className="mt-2 max-w-3xl text-xs leading-5 text-slate-600">
                                    This connection uses its own source-based TTL IBKR Bridge. The bridge connects to the local TWS API socket and makes outbound HTTPS requests to TTL.
                                </p>
                            </div>
                            <StatusPill
                                label={"Bridge " + humanize(connection.bridge_pairing_state)}
                                tone={connection.bridge_pairing_state === "paired" ? "success" : "warning"}
                            />
                        </div>
                        <div className="mt-4 grid gap-3 sm:grid-cols-2">
                            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                                <p className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">Local IBKR API port</p>
                                <p className="mt-1 text-sm font-semibold text-slate-900 tabular-nums">{connection.bridge_local_port ?? 4002}</p>
                            </div>
                            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                                <p className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">API client ID</p>
                                <p className="mt-1 text-sm font-semibold text-slate-900 tabular-nums">{connection.bridge_client_id ?? 1}</p>
                            </div>
                        </div>
                        <ol className="mt-4 list-decimal space-y-2 pl-5 text-xs leading-5 text-slate-600">
                            <li>Keep IB Gateway or Trader Workstation open and manually logged in to the matching {humanize(connection.environment)} environment.</li>
                            <li>Enable socket API clients in IB Gateway or TWS settings and confirm the exact API port shown above. Keep the API listener bound to localhost; do not expose it publicly.</li>
                            <li>Download and extract the source package into a private folder on the same Windows computer as IB Gateway or TWS.</li>
                            <li>Install 64-bit Python 3.12 and the official Windows 64-bit IBKR TWS API with its Python component. Keep the TWS API version aligned with IB Gateway/TWS. The Python source is normally under C:\\TWS API [version]\\source\\pythonclient. Internet access is needed for first-time TTL dependencies. Review <span className="font-semibold text-slate-800">Start-TTL-IBKR-Bridge.ps1</span>, open PowerShell in the extracted folder, run <code className="rounded bg-slate-100 px-1 py-0.5 text-[11px]">.\Start-TTL-IBKR-Bridge.ps1</code>, and leave the PowerShell window open.</li>
                            <li>If Windows or an organisation policy blocks the script, do not bypass SmartScreen or change execution policy; stop and use an approved trusted distribution path. Otherwise, return here and select <span className="font-semibold text-slate-800">Verify</span>. TTL verifies only after successful IBKR managed-account discovery.</li>
                            <li>After verification succeeds, select <span className="font-semibold text-slate-800">Synchronize</span> to run the separate Gateway evidence acquisition workflow.</li>
                        </ol>
                        <div className="mt-4 flex flex-wrap items-center gap-2">
                            <button
                                type="button"
                                disabled={busy || !connection.bridge_download_url}
                                onClick={() => void handleBridgeDownload()}
                                className="rounded-lg bg-slate-900 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                            >
                                {action === "download_bridge" ? "Preparing download…" : "Download TTL IBKR Bridge"}
                            </button>
                            <span className="text-[10px] text-slate-500">Keep the downloaded ZIP private. It contains a connection-specific pairing credential.</span>
                        </div>
                    </section>
                ) : null}

                <section className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    <MetricCard label="Synchronization attempts" value={count(statistics.synchronization_count)} detail="Recorded synchronization requests." />
                    <MetricCard label="Successful" value={count(statistics.successful_synchronizations)} detail="Successful synchronization runs." />
                    <MetricCard label="Failed" value={count(statistics.failed_synchronizations)} detail="Failed synchronization runs." />
                    <MetricCard label="Evidence packages" value={count(statistics.evidence_packages)} detail="Packages associated with this connection." />
                </section>

                <section className="mt-7 grid gap-4 lg:grid-cols-2">
                    <div className="rounded-xl border border-slate-200 bg-white p-4">
                        <div className="mb-2">
                            <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Connection identity</p>
                            <h2 className="mt-1 text-sm font-semibold text-slate-950">Persisted connection details</h2>
                        </div>
                        <dl>
                            <DetailRow label="Immutable connection key" value={<span className="font-mono text-[10px]">{connection.id}</span>} />
                            <DetailRow label="Workspace" value={connection.workspace_id} />
                            <DetailRow label="Provider" value={humanize(connection.provider)} />
                            <DetailRow label="Engine" value={humanize(connection.engine)} />
                            <DetailRow label="Environment" value={humanize(connection.environment)} />
                        </dl>
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-white p-4">
                        <div className="mb-2">
                            <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Operational state</p>
                            <h2 className="mt-1 text-sm font-semibold text-slate-950">Current connection state</h2>
                        </div>
                        <dl>
                            <DetailRow label="Connection" value={<StatusPill label={humanize(connection.status)} tone={statusTone(connection.status)} />} />
                            <DetailRow label="Health" value={<StatusPill label={humanize(connection.health)} tone={statusTone(connection.health)} />} />
                            <DetailRow label="Connected" value={<StatusPill label={connection.connected ? "Connected" : "Disconnected"} tone={connection.connected ? "success" : "warning"} />} />
                            <DetailRow label="Verified" value={<StatusPill label={connection.verified ? "Verified" : "Not verified"} tone={connection.verified ? "success" : "warning"} />} />
                            <DetailRow label="Last synchronization" value={dateLabel(statistics.last_synchronization)} />
                        </dl>
                    </div>
                </section>

                <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div>
                            <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Record lifecycle</p>
                            <h2 className="mt-1 text-sm font-semibold text-slate-950">Created and updated</h2>
                        </div>
                        <div className="flex flex-wrap gap-6 text-xs">
                            <div><p className="text-[9px] font-bold uppercase tracking-[0.1em] text-slate-400">Created</p><p className="mt-1 font-medium text-slate-800">{dateLabel(connection.created_at)}</p></div>
                            <div><p className="text-[9px] font-bold uppercase tracking-[0.1em] text-slate-400">Last updated</p><p className="mt-1 font-medium text-slate-800">{dateLabel(connection.updated_at)}</p></div>
                        </div>
                        <button type="button" disabled={busy} onClick={() => void handleDelete()} className="rounded-lg border border-rose-200 px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50">{action === "delete" ? "Deleting…" : "Delete connection"}</button>
                    </div>
                </section>
            </main>
        </div>
    );
}

function HeroMetric({ label, value }: { label: string; value: string }) {
    return (
        <div className="border-r border-white/10 px-4 py-3 last:border-r-0 sm:px-6 sm:py-4">
            <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">{label}</p>
            <p className="mt-1.5 break-words text-sm font-semibold text-white sm:text-base">{value}</p>
        </div>
    );
}
