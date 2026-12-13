"use client";

import { useState } from "react";
import {
    approveTTLWindowsAgentDeviceAuthorization,
    getTTLWindowsAgentInventory,
    lookupTTLWindowsAgentDeviceAuthorization,
    type TTLWindowsAgentDeviceAuthorization,
    type TTLWindowsAgentInventoryProvider,
} from "@/lib/api";

type Notice = { tone: "success" | "error" | "warning" | "info"; message: string };

function errorMessage(error: unknown): string {
    return error instanceof Error && error.message.trim()
        ? error.message
        : "The request could not be completed. Check your connection and try again.";
}

function Status({ value }: { value: string }) {
    const normalized = value.toLowerCase();
    const style = normalized === "running"
        ? "border-emerald-200 bg-emerald-50 text-emerald-800"
        : normalized === "installed"
            ? "border-blue-200 bg-blue-50 text-blue-800"
            : "border-slate-200 bg-slate-100 text-slate-600";
    return (
        <span className={"inline-flex rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-wide " + style}>
            {value.replaceAll("_", " ")}
        </span>
    );
}

export default function DesktopAgentEnrollmentPanel({ workspaceId }: { workspaceId: number }) {
    const [userCode, setUserCode] = useState("");
    const [authorization, setAuthorization] = useState<TTLWindowsAgentDeviceAuthorization | null>(null);
    const [agentId, setAgentId] = useState<string | null>(null);
    const [agentLabel, setAgentLabel] = useState<string | null>(null);
    const [inventory, setInventory] = useState<TTLWindowsAgentInventoryProvider[] | null>(null);
    const [lookupLoading, setLookupLoading] = useState(false);
    const [approveLoading, setApproveLoading] = useState(false);
    const [inventoryLoading, setInventoryLoading] = useState(false);
    const [notice, setNotice] = useState<Notice | null>(null);

    async function lookup() {
        const normalized = userCode.trim().toUpperCase();
        if (!normalized) {
            setNotice({ tone: "error", message: "Enter the 10-character code shown by the TTL Windows Agent." });
            return;
        }
        setLookupLoading(true);
        setAuthorization(null);
        setAgentId(null);
        setAgentLabel(null);
        setInventory(null);
        setNotice(null);
        try {
            const result = await lookupTTLWindowsAgentDeviceAuthorization(workspaceId, normalized);
            setAuthorization(result);
            setNotice({
                tone: "info",
                message: "Review the computer details below. Approve only when you recognize this device and initiated the request.",
            });
        } catch (error) {
            setNotice({ tone: "error", message: errorMessage(error) });
        } finally {
            setLookupLoading(false);
        }
    }

    async function approve() {
        if (!authorization) return;
        setApproveLoading(true);
        setNotice(null);
        try {
            const result = await approveTTLWindowsAgentDeviceAuthorization(workspaceId, userCode.trim().toUpperCase());
            setAgentId(result.agent_id);
            setAgentLabel(result.agent_label);
            setAuthorization(null);
            setNotice({
                tone: "success",
                message: "Computer approved. Its Windows Agent will connect automatically. Once its first discovery scan is complete, refresh the inventory below.",
            });
        } catch (error) {
            setNotice({ tone: "error", message: errorMessage(error) });
        } finally {
            setApproveLoading(false);
        }
    }

    async function refreshInventory() {
        if (!agentId) return;
        setInventoryLoading(true);
        setNotice(null);
        try {
            const result = await getTTLWindowsAgentInventory(workspaceId, agentId);
            if (!result.available || !result.inventory) {
                setNotice({
                    tone: "warning",
                    message: "The Agent is approved, but its first inventory snapshot has not arrived yet. Keep the Windows Agent running and refresh again.",
                });
                return;
            }
            setInventory(result.inventory.providers);
            setNotice({
                tone: "success",
                message: "Desktop application inventory received. Provider-specific terminal selection and connection binding are handled by the subsequent lifecycle integration stage.",
            });
        } catch (error) {
            setNotice({ tone: "error", message: errorMessage(error) });
        } finally {
            setInventoryLoading(false);
        }
    }

    const noticeStyle = {
        success: "border-emerald-200 bg-emerald-50 text-emerald-900",
        error: "border-rose-200 bg-rose-50 text-rose-900",
        warning: "border-amber-200 bg-amber-50 text-amber-900",
        info: "border-blue-200 bg-blue-50 text-blue-900",
    };

    return (
        <section className="mt-8 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                    <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-500">Windows Agent · Self-service setup</p>
                    <h2 className="mt-1 text-base font-semibold text-slate-950">Connect a trading computer</h2>
                    <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">
                        Start TTL Windows Agent on your computer. Enter the short activation code shown by the Agent, review the device, and approve it here. No PowerShell or command-line steps are required.
                    </p>
                </div>
                <span className="rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[9px] font-bold uppercase tracking-wide text-slate-600">
                    10-minute · single use
                </span>
            </div>

            <div className="mt-4 grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
                <div>
                    <label htmlFor="ttl-agent-user-code" className="mb-1.5 block text-xs font-semibold text-slate-700">Activation code from your Windows Agent</label>
                    <input
                        id="ttl-agent-user-code"
                        value={userCode}
                        onChange={(event) => setUserCode(event.target.value.toUpperCase().replace(/[^A-Z0-9 -]/g, "").slice(0, 16))}
                        placeholder="ABCDE – FGHJK"
                        autoComplete="off"
                        spellCheck={false}
                        maxLength={16}
                        disabled={approveLoading}
                        className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 font-mono text-base font-semibold tracking-[0.12em] text-slate-950 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    />
                </div>
                <button
                    type="button"
                    onClick={() => void lookup()}
                    disabled={lookupLoading || approveLoading || userCode.trim().length < 10}
                    className="min-h-11 rounded-lg bg-slate-950 px-5 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                >
                    {lookupLoading ? "Checking code…" : "Review device"}
                </button>
            </div>

            {notice ? (
                <div className={"mt-3 rounded-lg border p-3 text-xs leading-5 " + noticeStyle[notice.tone]} role="status">
                    {notice.message}
                </div>
            ) : null}

            {authorization ? (
                <div className="mt-4 rounded-lg border border-blue-200 bg-white p-4">
                    <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-800">Device awaiting approval</p>
                    <h3 className="mt-1 text-sm font-semibold text-slate-950">{authorization.agent_label}</h3>
                    <div className="mt-3 grid gap-2 sm:grid-cols-3">
                        <div className="rounded-md bg-slate-50 p-3">
                            <p className="text-[8px] font-bold uppercase text-slate-500">Platform</p>
                            <p className="mt-1 text-xs font-semibold text-slate-800">Windows</p>
                        </div>
                        <div className="rounded-md bg-slate-50 p-3">
                            <p className="text-[8px] font-bold uppercase text-slate-500">Agent version</p>
                            <p className="mt-1 text-xs font-semibold text-slate-800">{authorization.agent_version}</p>
                        </div>
                        <div className="rounded-md bg-slate-50 p-3">
                            <p className="text-[8px] font-bold uppercase text-slate-500">Signing key fingerprint</p>
                            <p className="mt-1 break-all font-mono text-[10px] font-semibold text-slate-800">{authorization.public_key_fingerprint}</p>
                        </div>
                    </div>
                    <p className="mt-3 text-[10px] leading-4 text-slate-600">
                        This authorizes the Windows computer for this workspace. It does not authenticate a broker account, place trades, or create a provider connection.
                    </p>
                    <div className="mt-4 flex flex-wrap justify-end gap-2">
                        <button
                            type="button"
                            onClick={() => {
                                setAuthorization(null);
                                setNotice({ tone: "info", message: "No approval was sent. The one-time device request will expire automatically." });
                            }}
                            disabled={approveLoading}
                            className="min-h-9 rounded-lg border border-slate-300 bg-white px-4 text-xs font-semibold text-slate-700"
                        >
                            Not now
                        </button>
                        <button
                            type="button"
                            onClick={() => void approve()}
                            disabled={approveLoading}
                            className="min-h-9 rounded-lg bg-emerald-700 px-4 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
                        >
                            {approveLoading ? "Approving…" : "Approve this computer"}
                        </button>
                    </div>
                </div>
            ) : null}

            {agentId ? (
                <div className="mt-4 rounded-lg border border-emerald-200 bg-white p-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                            <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-emerald-800">Computer approved</p>
                            <h3 className="mt-1 text-sm font-semibold text-slate-950">{agentLabel || "TTL Windows Agent"}</h3>
                            <p className="mt-1 break-all font-mono text-[9px] text-slate-500">{agentId}</p>
                        </div>
                        <button
                            type="button"
                            onClick={() => void refreshInventory()}
                            disabled={inventoryLoading}
                            className="min-h-9 rounded-lg border border-emerald-300 bg-emerald-50 px-3 text-[10px] font-semibold text-emerald-900 disabled:opacity-50"
                        >
                            {inventoryLoading ? "Refreshing…" : "Refresh discovered apps"}
                        </button>
                    </div>
                    {inventory ? (
                        <div className="mt-4 space-y-2">
                            {inventory.map((provider) => (
                                <article key={provider.provider_key} className="rounded-lg border border-slate-200 p-3">
                                    <div className="flex flex-wrap items-center justify-between gap-2">
                                        <div>
                                            <h4 className="text-xs font-semibold text-slate-900">{provider.display_name}</h4>
                                            <p className="mt-0.5 text-[9px] text-slate-500">
                                                {provider.installation_count} installation{provider.installation_count === 1 ? "" : "s"} · {provider.running_instance_count} running instance{provider.running_instance_count === 1 ? "" : "s"}
                                            </p>
                                        </div>
                                        <Status value={provider.status} />
                                    </div>
                                    {provider.installations.length ? (
                                        <div className="mt-3 space-y-2">
                                            {provider.installations.map((installation) => (
                                                <div key={installation.installation_id} className="rounded-md border border-slate-100 bg-slate-50 p-2.5">
                                                    <p className="truncate text-[10px] font-semibold text-slate-800">{installation.display_name}</p>
                                                    <p className="mt-0.5 truncate text-[9px] text-slate-500">
                                                        {[installation.publisher, installation.display_version].filter(Boolean).join(" · ") || "Version or publisher not reported"}
                                                    </p>
                                                </div>
                                            ))}
                                        </div>
                                    ) : (
                                        <p className="mt-2 text-[9px] text-slate-500">No installation was detected on this computer.</p>
                                    )}
                                </article>
                            ))}
                        </div>
                    ) : (
                        <p className="mt-3 text-[10px] leading-4 text-slate-500">
                            The Agent performs local discovery after startup. Refresh the inventory after its first scan.
                        </p>
                    )}
                </div>
            ) : null}

            <p className="mt-3 text-[9px] leading-4 text-slate-500">
                Security: the Agent generates its private key and device token on this computer. TTL stores only the public signing key and a one-way token hash. Inventory excludes local filesystem paths, process IDs, broker credentials and account identifiers.
            </p>
        </section>
    );
}
