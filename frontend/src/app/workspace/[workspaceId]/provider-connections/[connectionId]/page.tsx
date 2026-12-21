"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import Navbar from "@/components/Navbar";
import DesktopAgentProviderSelectionPanel, { type DesktopAgentProviderSelection } from "@/components/provider-connections/DesktopAgentProviderSelectionPanel";
import {
    deleteProviderConnection,
    getProviderConnection,
    synchronizeProviderConnection,
    verifyProviderConnection,
    bindDesktopAgentToProviderConnection,
    type ProviderConnectionDetail,
} from "@/lib/api";

type Action = "idle" | "verify" | "synchronize" | "delete";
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
    const connectionId = String(params.connectionId || "");

    const [connection, setConnection] = useState<ProviderConnectionDetail | null>(null);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [action, setAction] = useState<Action>("idle");
    const [error, setError] = useState<string | null>(null);
    const [feedback, setFeedback] = useState<{ tone: "success" | "error"; message: string } | null>(null);
    const [agentSelection, setAgentSelection] = useState<DesktopAgentProviderSelection | null>(null);
    const [bindingBusy, setBindingBusy] = useState(false);

    const load = useCallback(async (quiet = false) => {
        if (quiet) setRefreshing(true);
        else setLoading(true);
        setError(null);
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
            setFeedback({
                tone: result?.verified ? "success" : "error",
                message: result?.verified
                    ? "Provider verification completed successfully."
                    : "Verification completed, but this connection is not verified. Review the provider and bridge state.",
            });
            await load(true);
        } catch (caught) {
            setFeedback({ tone: "error", message: caught instanceof Error ? caught.message : "Provider verification could not be completed." });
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
            setFeedback({ tone: "success", message: "Synchronization was requested. Refresh the connection to inspect its latest state." });
            await load(true);
        } catch (caught) {
            setFeedback({ tone: "error", message: caught instanceof Error ? caught.message : "Synchronization could not be started." });
        } finally {
            setAction("idle");
        }
    }

    async function handleBindAgent() {
        if (!connection || !agentSelection) {
            setFeedback({ tone: "error", message: "Select an approved computer, installation and account before binding." });
            return;
        }
        if (agentSelection.account_selection_required && !agentSelection.account_ref) {
            setFeedback({ tone: "error", message: "This installation reports multiple or available accounts. Select the exact account before binding." });
            return;
        }
        const accountEnvironment = String(agentSelection.account_environment || "").toLowerCase();
        const connectionEnvironment = String(connection.environment || "").toLowerCase();
        const compatibleEnvironments: Record<string, string[]> = {
            demo: ["demo", "sandbox", "paper"],
            live: ["live"],
            contest: ["contest"],
        };
        if (
            compatibleEnvironments[accountEnvironment]
            && !compatibleEnvironments[accountEnvironment].includes(connectionEnvironment)
        ) {
            setFeedback({ tone: "error", message: "The selected account environment does not match this Provider Connection. Choose the matching connection or account." });
            return;
        }
        const existingBinding = connection.desktop_agent_binding;
        if (existingBinding && !window.confirm(
            "This Provider Connection already has a Windows Agent binding. Replace its selected computer, installation or account with the new selection?"
        )) return;

        setBindingBusy(true);
        setFeedback(null);
        try {
            await bindDesktopAgentToProviderConnection(workspaceId, connectionId, {
                agent_id: agentSelection.agent_id,
                installation_id: agentSelection.installation_id,
                account_ref: agentSelection.account_ref,
                inventory_sha256: agentSelection.inventory_sha256,
                replace_existing: Boolean(existingBinding),
            });
            setAgentSelection(null);
            await load(true);
            setFeedback({
                tone: "success",
                message: "Windows Agent discovery is now bound to this Provider Connection. Provider authentication and verification remain separate.",
            });
        } catch (caught) {
            setFeedback({
                tone: "error",
                message: caught instanceof Error ? caught.message : "The Windows Agent selection could not be bound. Refresh the Agent inventory and try again.",
            });
        } finally {
            setBindingBusy(false);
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
    const busy = action !== "idle" || bindingBusy;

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

                {connection.engine.toLowerCase() === "desktop_trading_engine"
                    && !["tradestation", "trade station", "trade_station"].includes(String(connection.provider || "").trim().toLowerCase()) ? (
                    <section className="mt-6 rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
                        <div className="flex flex-wrap items-start justify-between gap-3">
                            <div>
                                <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">TTL Windows Agent</p>
                                <h2 className="mt-1 text-sm font-semibold text-slate-950">Computer and trading account binding</h2>
                                <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">
                                    Bind an existing approved computer to this connection. This preserves the current Provider Connection and does not create a duplicate, log in to the broker, or start terminal commands.
                                </p>
                            </div>
                            {connection.desktop_agent_binding ? (
                                <StatusPill label="Discovery bound" tone="success" />
                            ) : (
                                <StatusPill label="Not bound" tone="warning" />
                            )}
                        </div>
                        {connection.desktop_agent_binding ? (
                            <div className="mt-3 grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 sm:grid-cols-3">
                                <div>
                                    <p className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Approved computer</p>
                                    <p className="mt-1 text-xs font-semibold text-slate-800">{connection.desktop_agent_binding.agent.agent_label || connection.desktop_agent_binding.agent.agent_id}</p>
                                </div>
                                <div>
                                    <p className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Installation</p>
                                    <p className="mt-1 text-xs font-semibold text-slate-800">{connection.desktop_agent_binding.installation.display_name || connection.desktop_agent_binding.provider_key}</p>
                                </div>
                                <div>
                                    <p className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Account</p>
                                    <p className="mt-1 text-xs font-semibold text-slate-800">{connection.desktop_agent_binding.account?.account_label || "No account was reported by this installation"}</p>
                                </div>
                                <div>
                                    <p className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Bound at</p>
                                    <p className="mt-1 text-xs text-slate-700">{dateLabel(connection.desktop_agent_binding.bound_at)}</p>
                                </div>
                                <div>
                                    <p className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Provider verification</p>
                                    <p className="mt-1 text-xs font-semibold text-amber-800">Not verified by Agent discovery</p>
                                </div>
                                <div>
                                    <p className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Agent heartbeat</p>
                                    <p className="mt-1 text-xs text-slate-700">{dateLabel(connection.desktop_agent_binding.agent.last_seen_at)}</p>
                                </div>
                            </div>
                        ) : (
                            <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] leading-5 text-amber-900">
                                No computer is bound yet. Existing connection settings and credentials remain unchanged until you explicitly save a selection below.
                            </p>
                        )}
                        <div className="mt-4">
                            <DesktopAgentProviderSelectionPanel
                                workspaceId={workspaceId}
                                provider={connection.provider}
                                onSelectionChange={setAgentSelection}
                            />
                        </div>
                        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                            <p className="max-w-2xl text-[10px] leading-5 text-slate-500">
                                Saving records the opaque Agent, installation and account references in PSC. The existing engine adapter remains responsible for provider authorization, verification and evidence acquisition.
                            </p>
                            <button
                                type="button"
                                disabled={bindingBusy || !agentSelection || busy}
                                onClick={() => void handleBindAgent()}
                                className="min-h-10 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                            >
                                {bindingBusy ? "Saving binding…" : connection.desktop_agent_binding ? "Replace Agent binding" : "Bind Agent to this connection"}
                            </button>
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
                            <DetailRow label="Connection ID" value={<span className="font-mono text-[10px]">{connection.id}</span>} />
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
