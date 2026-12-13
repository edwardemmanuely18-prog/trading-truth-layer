"use client";

import Link from "next/link";
import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";

import Navbar from "@/components/Navbar";
import {
    createTTLWindowsAgentPairingCode,
    getTTLWindowsAgents,
    revokeTTLWindowsAgent,
    type TTLWindowsAgentPairingCode,
    type TTLWindowsAgentRecord,
} from "@/lib/api";

type Notice = { tone: "success" | "error" | "warning"; message: string };

function formatDate(value: string | null | undefined): string {
    if (!value) return "Not reported";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "Not recorded";
    return new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
    }).format(date);
}

function getErrorMessage(error: unknown): string {
    if (error instanceof Error && error.message.trim()) return error.message;
    return "The request could not be completed. Refresh the page and try again.";
}

function agentStatus(agent: TTLWindowsAgentRecord): {
    label: string;
    tone: "success" | "warning" | "danger" | "neutral";
} {
    if (agent.agent_status === "revoked") return { label: "Revoked", tone: "danger" };
    if (!agent.last_seen_at) return { label: "Awaiting heartbeat", tone: "neutral" };
    const lastSeen = new Date(agent.last_seen_at).getTime();
    const age = Date.now() - lastSeen;
    if (!Number.isFinite(lastSeen) || age > 90_000) {
        return { label: "Offline / stale", tone: "warning" };
    }
    if (agent.last_runtime_state === "degraded") {
        return { label: "Degraded", tone: "warning" };
    }
    return { label: "Online", tone: "success" };
}

function StatusPill({ agent }: { agent: TTLWindowsAgentRecord }) {
    const status = agentStatus(agent);
    const styles = {
        success: "border-emerald-200 bg-emerald-50 text-emerald-800",
        warning: "border-amber-200 bg-amber-50 text-amber-800",
        danger: "border-rose-200 bg-rose-50 text-rose-800",
        neutral: "border-slate-200 bg-slate-100 text-slate-600",
    };
    return (
        <span className={"inline-flex rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] " + styles[status.tone]}>
            {status.label}
        </span>
    );
}

function NoticeBanner({ notice }: { notice: Notice }) {
    const styles = {
        success: "border-emerald-200 bg-emerald-50 text-emerald-900",
        error: "border-rose-200 bg-rose-50 text-rose-900",
        warning: "border-amber-200 bg-amber-50 text-amber-900",
    };
    return (
        <div className={"rounded-lg border p-3 text-xs leading-5 " + styles[notice.tone]} role="status">
            {notice.message}
        </div>
    );
}

export default function WindowsAgentControlPlaneClient({
    apiBaseUrl,
}: {
    apiBaseUrl: string | null;
}) {
    const params = useParams<{ workspaceId: string }>();
    const workspaceId = Number(params.workspaceId);

    const [agents, setAgents] = useState<TTLWindowsAgentRecord[]>([]);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [createLoading, setCreateLoading] = useState(false);
    const [label, setLabel] = useState("TTL Windows Agent — Workstation");
    const [pairingCode, setPairingCode] = useState<TTLWindowsAgentPairingCode | null>(null);
    const [notice, setNotice] = useState<Notice | null>(null);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [revokeTarget, setRevokeTarget] = useState<TTLWindowsAgentRecord | null>(null);
    const [revokeReason, setRevokeReason] = useState("Device retired by workspace administrator");
    const [revokeLoading, setRevokeLoading] = useState(false);
    const [copied, setCopied] = useState<"code" | "command" | null>(null);

    const backendOrigin = useMemo(
        () => String(apiBaseUrl || "").trim().replace(/\/+$/, ""),
        [apiBaseUrl],
    );
    const pairCommand = backendOrigin
        ? "TTLWindowsAgentCLI.exe pair --api-base-url " + backendOrigin
        : "";

    const activeCount = agents.filter((agent) => agent.agent_status === "active").length;
    const revokedCount = agents.filter((agent) => agent.agent_status === "revoked").length;
    const onlineCount = agents.filter((agent) => {
        if (agent.agent_status !== "active" || !agent.last_seen_at) return false;
        const age = Date.now() - new Date(agent.last_seen_at).getTime();
        return Number.isFinite(age) && age >= 0 && age <= 90_000;
    }).length;

    const loadAgents = useCallback(async (quiet = false) => {
        if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
            setLoadError("A valid workspace could not be identified.");
            setLoading(false);
            return;
        }
        if (quiet) setRefreshing(true);
        else setLoading(true);
        setLoadError(null);
        try {
            const result = await getTTLWindowsAgents(workspaceId);
            setAgents(Array.isArray(result.agents) ? result.agents : []);
        } catch (error) {
            setLoadError(getErrorMessage(error));
        } finally {
            setLoading(false);
            setRefreshing(false);
        }
    }, [workspaceId]);

    useEffect(() => {
        void loadAgents();
    }, [loadAgents]);

    async function handleCreatePairingCode(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const normalizedLabel = label.trim();
        if (normalizedLabel.length < 1 || normalizedLabel.length > 80) {
            setNotice({ tone: "error", message: "Use an installation label between 1 and 80 characters." });
            return;
        }
        setCreateLoading(true);
        setPairingCode(null);
        setNotice(null);
        setCopied(null);
        try {
            const result = await createTTLWindowsAgentPairingCode(workspaceId, normalizedLabel);
            setPairingCode(result);
            setNotice({
                tone: "success",
                message: "A one-time pairing code was created. Copy it now; the raw code is not stored in the workspace register and cannot be retrieved later.",
            });
            await loadAgents(true);
        } catch (error) {
            setNotice({ tone: "error", message: getErrorMessage(error) });
        } finally {
            setCreateLoading(false);
        }
    }

    async function copyText(value: string, kind: "code" | "command") {
        try {
            await navigator.clipboard.writeText(value);
            setCopied(kind);
            setNotice({
                tone: "success",
                message: kind === "code" ? "The one-time pairing code was copied." : "The pairing command was copied.",
            });
        } catch {
            setCopied(null);
            setNotice({
                tone: "error",
                message: "Clipboard access was unavailable. Select the text and copy it directly.",
            });
        }
    }

    async function handleRevoke() {
        if (!revokeTarget) return;
        const reason = revokeReason.trim();
        if (reason.length < 10 || reason.length > 500) {
            setNotice({ tone: "error", message: "Enter a revocation reason between 10 and 500 characters." });
            return;
        }
        setRevokeLoading(true);
        setNotice(null);
        try {
            const result = await revokeTTLWindowsAgent(workspaceId, revokeTarget.agent_id, reason);
            setRevokeTarget(null);
            setNotice({
                tone: result.revoked ? "success" : "warning",
                message: result.revoked
                    ? revokeTarget.agent_label + " was revoked. Its next cloud authentication attempt will be rejected."
                    : "No device state changed. Refresh the register and verify whether this Agent is still active.",
            });
            await loadAgents(true);
        } catch (error) {
            setNotice({ tone: "error", message: getErrorMessage(error) });
        } finally {
            setRevokeLoading(false);
        }
    }

    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar workspaceId={workspaceId} />
            <main className="mx-auto max-w-[1440px] px-5 pb-12 pt-6 sm:px-7 lg:px-9">
                <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
                    <div className="grid gap-5 px-5 py-5 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-7">
                        <div>
                            <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Provider Connections / Device Runtime</p>
                            <h1 className="mt-3 text-2xl font-semibold tracking-tight sm:text-3xl">TTL Windows Agent</h1>
                            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                                Pair and manage the customer-side Windows runtime used to discover supported Desktop trading applications.
                                Each installation receives a separate, workspace-scoped and revocable device identity.
                            </p>
                            <p className="mt-3 text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-400">Workspace / {workspaceId}</p>
                        </div>
                        <Link
                            href={"/workspace/" + workspaceId + "/provider-connections"}
                            className="inline-flex min-h-10 items-center justify-center rounded-lg border border-white/20 px-4 py-2 text-xs font-semibold text-slate-100 hover:bg-white/10"
                        >
                            Back to Provider Connections
                        </Link>
                    </div>
                </header>

                <section className="mt-5 grid gap-3 sm:grid-cols-3">
                    <article className="rounded-xl border border-slate-200 bg-white p-4">
                        <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">Paired installations</p>
                        <p className="mt-2 text-2xl font-semibold tabular-nums text-slate-950">{agents.length}</p>
                        <p className="mt-1 text-[10px] leading-4 text-slate-500">All device identities registered in this workspace.</p>
                    </article>
                    <article className="rounded-xl border border-slate-200 bg-white p-4">
                        <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">Active devices</p>
                        <p className="mt-2 text-2xl font-semibold tabular-nums text-slate-950">{activeCount}</p>
                        <p className="mt-1 text-[10px] leading-4 text-slate-500">Active means not revoked; it does not mean the Agent is online.</p>
                    </article>
                    <article className="rounded-xl border border-slate-200 bg-white p-4">
                        <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">Online now</p>
                        <p className="mt-2 text-2xl font-semibold tabular-nums text-slate-950">{onlineCount}</p>
                        <p className="mt-1 text-[10px] leading-4 text-slate-500">Last heartbeat received within ninety seconds. {revokedCount} revoked.</p>
                    </article>
                </section>

                <section className="mt-5 rounded-xl border border-slate-200 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-6">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                            <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Secure enrollment</p>
                            <h2 className="mt-1 text-base font-semibold text-slate-950">Pair a Windows installation</h2>
                            <p className="mt-1 max-w-2xl text-xs leading-5 text-slate-500">
                                Generate a short-lived code for one Windows installation. The Agent generates its signing key locally and protects the private key and device token using Windows DPAPI for the current Windows user.
                            </p>
                        </div>
                        <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] text-slate-600">10-minute code · single use</span>
                    </div>

                    <form onSubmit={handleCreatePairingCode} className="mt-5 grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
                        <div>
                            <label htmlFor="ttl-agent-label" className="mb-1.5 block text-xs font-semibold text-slate-700">Installation label</label>
                            <input
                                id="ttl-agent-label"
                                value={label}
                                onChange={(event) => setLabel(event.target.value)}
                                maxLength={80}
                                required
                                className="min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                                placeholder="e.g. Trading desk — Workstation 01"
                            />
                        </div>
                        <button
                            type="submit"
                            disabled={createLoading || !backendOrigin}
                            className="inline-flex min-h-10 items-center justify-center rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            {createLoading ? "Creating code…" : "Generate pairing code"}
                        </button>
                    </form>

                    {!backendOrigin ? (
                        <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
                            The backend origin is not configured for this deployment. Pairing-code creation is disabled until the server-side backend URL is available.
                        </p>
                    ) : null}

                    {pairingCode ? (
                        <div className="mt-5 rounded-xl border border-blue-200 bg-blue-50/60 p-4">
                            <div className="flex flex-wrap items-start justify-between gap-3">
                                <div>
                                    <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-800">One-time pairing code</p>
                                    <p className="mt-1 text-xs text-slate-600">Give this code to the person pairing the named Windows installation. It cannot be retrieved after leaving this page or generating another code.</p>
                                </div>
                                <span className="text-[10px] font-semibold text-blue-900">Expires {formatDate(pairingCode.expires_at)}</span>
                            </div>
                            <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                                <input
                                    aria-label="One-time pairing code"
                                    readOnly
                                    value={pairingCode.pairing_code}
                                    onFocus={(event) => event.currentTarget.select()}
                                    className="min-h-11 min-w-0 flex-1 rounded-lg border border-blue-200 bg-white px-3 font-mono text-sm font-semibold tracking-wide text-slate-950"
                                />
                                <button
                                    type="button"
                                    onClick={() => void copyText(pairingCode.pairing_code, "code")}
                                    className="min-h-11 rounded-lg border border-blue-300 bg-white px-4 text-xs font-semibold text-blue-900 hover:bg-blue-100"
                                >
                                    {copied === "code" ? "Copied" : "Copy code"}
                                </button>
                            </div>
                            <div className="mt-4 rounded-lg border border-blue-100 bg-white p-3">
                                <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">On the Windows computer</p>
                                <p className="mt-1 text-xs leading-5 text-slate-600">Open PowerShell in the folder containing the console companion and run:</p>
                                <code className="mt-2 block overflow-x-auto rounded-md bg-slate-950 px-3 py-2 text-[11px] leading-5 text-slate-100">{pairCommand}</code>
                                <button
                                    type="button"
                                    onClick={() => void copyText(pairCommand, "command")}
                                    className="mt-2 min-h-9 rounded-lg border border-slate-300 bg-white px-3 text-[10px] font-semibold text-slate-700 hover:bg-slate-50"
                                >
                                    {copied === "command" ? "Command copied" : "Copy command"}
                                </button>
                                <ol className="mt-3 list-decimal space-y-1 pl-4 text-[11px] leading-5 text-slate-600">
                                    <li>When prompted, paste the one-time code. Input is hidden while typing.</li>
                                    <li>After pairing succeeds, start <code className="font-semibold text-slate-800">TTLWindowsAgent.exe</code> to launch the tray runtime.</li>
                                    <li>Return here and refresh the paired-device register to see its first heartbeat.</li>
                                </ol>
                            </div>
                            <p className="mt-3 text-[10px] leading-4 text-blue-900">
                                Security: the pairing code is single-use. The private key never leaves the Windows computer; TTL stores only its public key and a hash of the revocable device token.
                            </p>
                        </div>
                    ) : null}
                </section>

                <section className="mt-6 rounded-xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-4 sm:px-6">
                        <div>
                            <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Workspace device register</p>
                            <h2 className="mt-1 text-base font-semibold text-slate-950">Paired Windows installations</h2>
                            <p className="mt-1 text-xs text-slate-500">This register is workspace-wide, not limited to the current user's device.</p>
                        </div>
                        <button
                            type="button"
                            onClick={() => void loadAgents(true)}
                            disabled={refreshing}
                            className="min-h-9 rounded-lg border border-slate-300 bg-white px-3 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                        >
                            {refreshing ? "Refreshing…" : "Refresh devices"}
                        </button>
                    </div>

                    {notice ? <div className="mx-5 mt-4 sm:mx-6"><NoticeBanner notice={notice} /></div> : null}
                    {loadError ? (
                        <div className="m-5 rounded-lg border border-rose-200 bg-rose-50 p-4 sm:m-6" role="alert">
                            <p className="text-xs font-semibold text-rose-900">Agent register could not be loaded</p>
                            <p className="mt-1 text-xs leading-5 text-rose-800">{loadError}</p>
                            <p className="mt-2 text-[10px] leading-4 text-rose-800">
                                If the Stage 3 database contract has not been installed, these endpoints return a contract-not-installed response. This page does not apply database changes.
                            </p>
                            <button type="button" onClick={() => void loadAgents()} className="mt-3 min-h-9 rounded-lg border border-rose-300 bg-white px-3 text-[10px] font-semibold text-rose-800">Retry</button>
                        </div>
                    ) : loading ? (
                        <div className="p-6 text-xs text-slate-500" role="status" aria-busy="true">Loading the workspace Agent register…</div>
                    ) : agents.length === 0 ? (
                        <div className="p-7 text-center">
                            <p className="text-sm font-semibold text-slate-800">No Windows Agents have been paired</p>
                            <p className="mt-1 text-xs text-slate-500">Generate a one-time pairing code above to enroll the first installation.</p>
                        </div>
                    ) : (
                        <div className="divide-y divide-slate-100">
                            {agents.map((agent) => (
                                <article key={agent.agent_id} className="grid gap-4 px-5 py-4 sm:px-6 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_auto] lg:items-center">
                                    <div className="min-w-0">
                                        <div className="flex flex-wrap items-center gap-2">
                                            <h3 className="truncate text-sm font-semibold text-slate-950">{agent.agent_label}</h3>
                                            <StatusPill agent={agent} />
                                        </div>
                                        <p className="mt-1 break-all font-mono text-[9px] text-slate-400">{agent.agent_id}</p>
                                        <p className="mt-1 text-[10px] text-slate-500">{agent.platform.toUpperCase()} · Version {agent.agent_version} · Paired {formatDate(agent.paired_at)}</p>
                                    </div>
                                    <div className="grid grid-cols-2 gap-2 text-[10px]">
                                        <div className="rounded-lg bg-slate-50 px-3 py-2">
                                            <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">Last heartbeat</p>
                                            <p className="mt-1 font-semibold text-slate-700">{formatDate(agent.last_seen_at)}</p>
                                        </div>
                                        <div className="rounded-lg bg-slate-50 px-3 py-2">
                                            <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">Installed / running</p>
                                            <p className="mt-1 font-semibold tabular-nums text-slate-700">{agent.last_installed_provider_count ?? "—"} / {agent.last_running_provider_count ?? "—"} of 10</p>
                                        </div>
                                    </div>
                                    <div className="flex items-center justify-start gap-2 lg:justify-end">
                                        {agent.agent_status === "active" ? (
                                            <button
                                                type="button"
                                                onClick={() => {
                                                    setRevokeTarget(agent);
                                                    setRevokeReason("Device retired by workspace administrator");
                                                }}
                                                className="min-h-9 rounded-lg border border-rose-200 bg-white px-3 text-[10px] font-semibold text-rose-800 hover:bg-rose-50"
                                            >
                                                Revoke device
                                            </button>
                                        ) : (
                                            <span className="text-[10px] text-slate-400">Revoked {formatDate(agent.revoked_at)}</span>
                                        )}
                                    </div>
                                </article>
                            ))}
                        </div>
                    )}
                </section>

                {revokeTarget ? (
                    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-950/50 p-4" role="dialog" aria-modal="true" aria-labelledby="revoke-agent-title">
                        <section className="w-full max-w-lg rounded-xl border border-slate-200 bg-white p-5 shadow-2xl">
                            <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-rose-700">Device access control</p>
                            <h2 id="revoke-agent-title" className="mt-1 text-lg font-semibold text-slate-950">Revoke {revokeTarget.agent_label}?</h2>
                            <p className="mt-2 text-xs leading-5 text-slate-600">
                                The device token will no longer authenticate. The Windows Agent will stop reconnecting when the revocation is observed. This does not delete provider connections or trading evidence.
                            </p>
                            <label htmlFor="ttl-agent-revoke-reason" className="mb-1.5 mt-4 block text-xs font-semibold text-slate-700">Reason for revocation</label>
                            <textarea
                                id="ttl-agent-revoke-reason"
                                value={revokeReason}
                                onChange={(event) => setRevokeReason(event.target.value)}
                                maxLength={500}
                                rows={3}
                                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 outline-none focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
                            />
                            <div className="mt-4 flex flex-wrap justify-end gap-2">
                                <button type="button" onClick={() => setRevokeTarget(null)} disabled={revokeLoading} className="min-h-9 rounded-lg border border-slate-300 bg-white px-4 text-xs font-semibold text-slate-700 hover:bg-slate-50">Cancel</button>
                                <button type="button" onClick={() => void handleRevoke()} disabled={revokeLoading || revokeReason.trim().length < 10} className="min-h-9 rounded-lg bg-rose-700 px-4 text-xs font-semibold text-white hover:bg-rose-800 disabled:opacity-50">{revokeLoading ? "Revoking…" : "Confirm revoke"}</button>
                            </div>
                        </section>
                    </div>
                ) : null}

                <section className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-4">
                    <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-amber-900">Release boundary</p>
                    <p className="mt-1 text-xs leading-5 text-amber-900">
                        The available Windows package is an internal test artifact, not a signed customer installer. Customer rollout still requires a signed Windows release package and the approved Stage 3 database installation.
                    </p>
                </section>
            </main>
        </div>
    );
}
