"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
    getTTLWindowsAgentInventory,
    getTTLWindowsAgents,
    type TTLWindowsAgentInventoryProvider,
    type TTLWindowsAgentRecord,
} from "@/lib/api";

export type DesktopAgentProviderSelection = {
    agent_id: string;
    agent_label: string;
    agent_last_seen_at: string | null;
    provider_key: string;
    integration_kind: TTLWindowsAgentInventoryProvider["integration_kind"];
    provider_status: TTLWindowsAgentInventoryProvider["status"];
    installation_id: string;
    installation_name: string;
    publisher: string | null;
    display_version: string | null;
    readiness: TTLWindowsAgentInventoryProvider["readiness"];
    account_ref: string | null;
    account_installation_ref: string | null;
    account_label: string | null;
    account_environment: string | null;
    account_selection_required: boolean;
    inventory_sha256: string;
};

type Props = {
    workspaceId: number;
    provider: string;
    onSelectionChange: (selection: DesktopAgentProviderSelection | null) => void;
};

type Notice = { tone: "error" | "warning" | "info"; message: string };

const PROVIDER_KEYS: Record<string, string> = {
    "metatrader 4": "mt4",
    mt4: "mt4",
    "metatrader 5": "mt5",
    mt5: "mt5",
    ctrader: "ctrader",
    "c trader": "ctrader",
    motivewave: "motivewave",
    multicharts: "multicharts",
    "multi charts": "multicharts",
    ninjatrader: "ninjatrader",
    quantower: "quantower",
    "sierra chart": "sierra-chart",
    sierrachart: "sierra-chart",
    tradestation: "tradestation",
    "trade station": "tradestation",
    "trading technologies": "trading-technologies",
    tt: "trading-technologies",
};

const INTEGRATION_COPY: Record<TTLWindowsAgentInventoryProvider["integration_kind"], {
    label: string;
    description: string;
}> = {
    native: {
        label: "Native Windows integration",
        description: "The native provider plugin is the intended session boundary. Current inventory detects the terminal only; it does not attach or authenticate a broker session.",
    },
    ttl_bridge: {
        label: "Existing TTL bridge / AddOn",
        description: "The existing TTL bridge or provider AddOn remains authoritative for authenticated transport and health. Agent discovery does not replace its pairing.",
    },
    oauth: {
        label: "Existing OAuth integration",
        description: "Account authorization remains in TTL's existing provider OAuth flow. Detecting the application does not authorize an account.",
    },
    sdk: {
        label: "Existing SDK integration",
        description: "The existing TTL-managed SDK credential and adapter boundary remains authoritative. API keys and secrets are never collected by the Agent.",
    },
};

function normalizeProvider(value: string): string {
    return value.trim().toLowerCase().replace(/[_-]+/g, " ").replace(/\s+/g, " ");
}

function errorMessage(error: unknown): string {
    return error instanceof Error && error.message.trim()
        ? error.message
        : "The Agent inventory could not be loaded. Check the connection and try again.";
}

function isRecentlySeen(agent: TTLWindowsAgentRecord): boolean {
    if (!agent.last_seen_at) return false;
    const timestamp = Date.parse(agent.last_seen_at);
    return Number.isFinite(timestamp) && Date.now() - timestamp <= 120_000;
}

function formatLastSeen(value: string | null): string {
    if (!value) return "No heartbeat received yet";
    const timestamp = Date.parse(value);
    if (!Number.isFinite(timestamp)) return "Last heartbeat unavailable";
    const seconds = Math.max(0, Math.floor((Date.now() - timestamp) / 1000));
    if (seconds < 60) return "Seen " + seconds + "s ago";
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return "Seen " + minutes + "m ago";
    return "Seen " + Math.floor(minutes / 60) + "h ago";
}

const READINESS_LABELS: Record<string, string> = {
    application_not_detected: "Application not detected",
    application_not_running: "Installed · not running",
    native_session_attachment_required: "Native session attachment pending",
    native_session_consent_required: "Enable MT5 read-only discovery on this Windows computer",
    native_runtime_unavailable: "Native runtime unavailable",
    native_terminal_disconnected: "Terminal is not connected",
    native_account_not_authorized: "Account metadata unavailable",
    native_session_attached: "Native terminal session attached",
    ttl_bridge_pairing_required: "Existing TTL bridge pairing required",
    oauth_authorization_required: "OAuth authorization required",
    oauth_authorization_managed_by_ttl: "Authorize through TTL OAuth workflow",
    sdk_authorization_required: "SDK authorization required",
    sdk_authorization_managed_by_ttl: "SDK credentials managed by TTL",
    local_bridge_healthy: "Local TTL bridge health check passed",
    local_bridge_auth_required: "Local bridge authentication required",
    local_bridge_unavailable: "Local bridge unavailable",
    local_bridge_listener_available: "Local bridge listener reachable · handshake pending",
    dtc_listener_available: "DTC listener reachable · protocol handshake pending",
    dtc_listener_unavailable: "DTC listener not reachable",
};

function Readiness({ status }: { status: string }) {
    const positive = status === "local_bridge_healthy" || status === "native_session_attached";
    const warning = status === "application_not_detected" || status === "application_not_running" || status.endsWith("_unavailable");
    const style = positive
        ? "border-emerald-200 bg-emerald-50 text-emerald-800"
        : warning
            ? "border-amber-200 bg-amber-50 text-amber-900"
            : "border-blue-200 bg-blue-50 text-blue-900";
    return (
        <span className={"inline-flex max-w-full rounded-md border px-2 py-1 text-[9px] font-semibold leading-4 " + style}>
            {READINESS_LABELS[status] ?? status.replaceAll("_", " ")}
        </span>
    );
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

export default function DesktopAgentProviderSelectionPanel({
    workspaceId,
    provider,
    onSelectionChange,
}: Props) {
    const providerKey = PROVIDER_KEYS[normalizeProvider(provider)] ?? "";
    const [agents, setAgents] = useState<TTLWindowsAgentRecord[]>([]);
    const [selectedAgentId, setSelectedAgentId] = useState("");
    const [providerInventory, setProviderInventory] = useState<TTLWindowsAgentInventoryProvider | null>(null);
    const [inventoryDiscoveredAt, setInventoryDiscoveredAt] = useState<string | null>(null);
    const [inventorySha256, setInventorySha256] = useState<string | null>(null);
    const [selectedInstallationId, setSelectedInstallationId] = useState("");
    const [selectedAccountRef, setSelectedAccountRef] = useState("");
    const [loadingAgents, setLoadingAgents] = useState(true);
    const [loadingInventory, setLoadingInventory] = useState(false);
    const [notice, setNotice] = useState<Notice | null>(null);

    const selectedAgent = useMemo(
        () => agents.find((agent) => agent.agent_id === selectedAgentId) ?? null,
        [agents, selectedAgentId],
    );
    const selectedInstallation = useMemo(
        () => providerInventory?.installations.find((installation) => installation.installation_id === selectedInstallationId) ?? null,
        [providerInventory, selectedInstallationId],
    );
    const providerAccounts = (providerInventory?.accounts ?? []).filter((account) => Boolean(selectedInstallationId) && account.installation_ref === selectedInstallationId);
    const selectedAccount = providerAccounts.find((account) => account.account_ref === selectedAccountRef) ?? null;

    const refreshAgents = useCallback(async () => {
        setLoadingAgents(true);
        setNotice(null);
        try {
            const result = await getTTLWindowsAgents(workspaceId);
            const activeAgents = (result.agents ?? []).filter((agent) => agent.agent_status === "active");
            setAgents(activeAgents);
            setSelectedAgentId((current) => {
                if (current && activeAgents.some((agent) => agent.agent_id === current)) return current;
                return activeAgents[0]?.agent_id ?? "";
            });
            if (!activeAgents.length) {
                setProviderInventory(null);
                setInventorySha256(null);
                setSelectedInstallationId("");
                setSelectedAccountRef("");
                onSelectionChange(null);
                setNotice({
                    tone: "warning",
                    message: "No approved Windows Agent is registered in this workspace yet. Complete the device approval step above, then refresh this list.",
                });
            }
        } catch (error) {
            setNotice({ tone: "error", message: errorMessage(error) });
        } finally {
            setLoadingAgents(false);
        }
    }, [workspaceId, onSelectionChange]);

    const refreshInventory = useCallback(async (agentId: string) => {
        if (!agentId || !providerKey) return;
        setLoadingInventory(true);
        setNotice(null);
        setProviderInventory(null);
        setInventoryDiscoveredAt(null);
        setInventorySha256(null);
        setSelectedInstallationId("");
        setSelectedAccountRef("");
        onSelectionChange(null);
        try {
            const result = await getTTLWindowsAgentInventory(workspaceId, agentId);
            if (!result.available || !result.inventory) {
                setNotice({
                    tone: "warning",
                    message: "This computer is approved, but it has not uploaded its first inventory snapshot. Keep the Agent running and refresh again.",
                });
                return;
            }
            if (!result.inventory_sha256 || !/^[0-9a-f]{64}$/.test(result.inventory_sha256)) {
                setNotice({ tone: "error", message: "The Agent snapshot has no valid integrity hash. Refresh the Agent inventory before creating the connection." });
                return;
            }
            setInventorySha256(result.inventory_sha256);
            setInventoryDiscoveredAt(result.inventory.discovered_at);
            const discovered = result.inventory.providers.find((item) => item.provider_key === providerKey) ?? null;
            setProviderInventory(discovered);
            if (!discovered || discovered.installations.length === 0) {
                setNotice({
                    tone: "warning",
                    message: "The selected computer has not reported an installation of " + provider + ". Start the terminal or install it, then refresh the Agent inventory.",
                });
                return;
            }
            setNotice({
                tone: "info",
                message: "Select the exact installation that this Provider Connection should target. Local paths and process identifiers remain on the Windows computer.",
            });
        } catch (error) {
            setNotice({ tone: "error", message: errorMessage(error) });
        } finally {
            setLoadingInventory(false);
        }
    }, [workspaceId, providerKey, provider, onSelectionChange]);

    useEffect(() => {
        setProviderInventory(null);
        setSelectedInstallationId("");
        setSelectedAccountRef("");
        onSelectionChange(null);
        void refreshAgents();
    }, [workspaceId, providerKey, refreshAgents, onSelectionChange]);

    useEffect(() => {
        if (selectedAgentId) void refreshInventory(selectedAgentId);
        else {
            setProviderInventory(null);
            setSelectedInstallationId("");
            setSelectedAccountRef("");
            onSelectionChange(null);
        }
    }, [selectedAgentId, refreshInventory, onSelectionChange]);

    useEffect(() => {
        if (!selectedAgent || !providerInventory || !selectedInstallation || !inventorySha256) {
            onSelectionChange(null);
            return;
        }
        onSelectionChange({
            agent_id: selectedAgent.agent_id,
            agent_label: selectedAgent.agent_label,
            agent_last_seen_at: selectedAgent.last_seen_at,
            provider_key: providerInventory.provider_key,
            integration_kind: providerInventory.integration_kind,
            provider_status: providerInventory.status,
            readiness: providerInventory.readiness ?? null,
            installation_id: selectedInstallation.installation_id,
            installation_name: selectedInstallation.display_name,
            publisher: selectedInstallation.publisher,
            display_version: selectedInstallation.display_version,
            account_ref: selectedAccount?.account_ref ?? null,
            account_installation_ref: selectedAccount?.installation_ref ?? null,
            account_label: selectedAccount?.account_label ?? null,
            account_environment: selectedAccount?.environment ?? null,
            account_selection_required: providerAccounts.length > 0,
            inventory_sha256: inventorySha256,
        });
    }, [selectedAgent, providerInventory, selectedInstallation, selectedAccount, providerAccounts.length, inventorySha256, onSelectionChange]);

    const integration = providerInventory
        ? INTEGRATION_COPY[providerInventory.integration_kind]
        : null;
    const selectedAgentOnline = selectedAgent ? isRecentlySeen(selectedAgent) : false;

    if (!providerKey) {
        const isInteractiveBrokers = normalizeProvider(provider) === "interactive brokers";
        return (
            <section className="mt-5 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:p-5">
                <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-500">Windows Agent compatibility</p>
                <h2 className="mt-1 text-sm font-semibold text-slate-950">{provider} is not selected through Windows Desktop Agent discovery</h2>
                <p className="mt-2 text-xs leading-5 text-slate-600">
                    {isInteractiveBrokers
                        ? "Interactive Brokers is handled by TTL's Gateway Engine workflow. Its account authorization and connection binding must use the existing Gateway provider setup, not the Windows Desktop Agent catalogue."
                        : "This provider is outside the current ten-provider Windows Desktop Agent catalogue. Continue with its existing provider-specific connection and authorization workflow."}
                </p>
                <p className="mt-2 text-[10px] leading-5 text-slate-500">
                    No Agent installation or account selection will be attached from this panel. The canonical Provider Connection remains unchanged.
                </p>
            </section>
        );
    }
    const noticeStyle = {
        error: "border-rose-200 bg-rose-50 text-rose-900",
        warning: "border-amber-200 bg-amber-50 text-amber-900",
        info: "border-blue-200 bg-blue-50 text-blue-900",
    };

    return (
        <section className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                    <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-500">Stage 5 · Windows Agent binding</p>
                    <h2 className="mt-1 text-base font-semibold text-slate-950">Inspect the approved computer and {provider} installation</h2>
                    <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">
                        Select an approved computer, then choose the exact installation and account that this Provider Connection should refer to. TTL validates the latest Agent snapshot before storing the selection. This does not log in to the broker, issue terminal commands, or verify the provider connection.
                    </p>
                </div>
                <div className="flex flex-wrap gap-2">
                    <button
                        type="button"
                        onClick={() => void refreshAgents()}
                        disabled={loadingAgents || loadingInventory}
                        className="min-h-9 rounded-lg border border-slate-300 bg-white px-3 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                    >
                        {loadingAgents ? "Loading computers…" : "Reload approved computers"}
                    </button>
                    <button
                        type="button"
                        onClick={() => void refreshInventory(selectedAgentId)}
                        disabled={!selectedAgentId || loadingAgents || loadingInventory}
                        className="min-h-9 rounded-lg border border-blue-300 bg-blue-50 px-3 text-[10px] font-semibold text-blue-900 hover:bg-blue-100 disabled:opacity-50"
                    >
                        {loadingInventory ? "Loading Agent snapshot…" : "Reload latest Agent snapshot"}
                    </button>
                </div>
            </div>

            <div className="mt-4 grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
                <div>
                    <label htmlFor="ttl-agent-target-device" className="mb-1.5 block text-xs font-semibold text-slate-700">Approved trading computer</label>
                    <select
                        id="ttl-agent-target-device"
                        value={selectedAgentId}
                        onChange={(event) => setSelectedAgentId(event.target.value)}
                        disabled={loadingAgents || agents.length === 0}
                        className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100 disabled:bg-slate-100"
                    >
                        <option value="">{loadingAgents ? "Loading approved computers…" : "Select an approved computer"}</option>
                        {agents.map((agent) => (
                            <option key={agent.agent_id} value={agent.agent_id}>
                                {agent.agent_label} · {isRecentlySeen(agent) ? "online" : "not recently seen"}
                            </option>
                        ))}
                    </select>
                    {selectedAgent ? (
                        <p className={"mt-2 text-[10px] font-medium " + (selectedAgentOnline ? "text-emerald-700" : "text-amber-700")}>
                            {formatLastSeen(selectedAgent.last_seen_at)}
                            {selectedAgent.last_runtime_state ? " · Agent " + selectedAgent.last_runtime_state : ""}
                        </p>
                    ) : (
                        <p className="mt-2 text-[10px] leading-4 text-slate-500">Only approved, non-revoked workspace computers are listed.</p>
                    )}
                </div>
                <div>
                    <label className="mb-1.5 block text-xs font-semibold text-slate-700">Detected {provider} integration</label>
                    <div className="flex min-h-11 items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3">
                        <span className="text-xs font-semibold text-slate-800">{integration?.label ?? "Waiting for Agent inventory"}</span>
                        {providerInventory ? <Status value={providerInventory.status} /> : null}
                    </div>
                    {providerInventory ? (
                        <>
                            {inventoryDiscoveredAt ? (
                                <p className="mt-2 text-[9px] leading-4 text-slate-500">
                                    Agent scan snapshot: {new Date(inventoryDiscoveredAt).toLocaleString()}
                                </p>
                            ) : null}
                            <p className="mt-2 text-[10px] leading-4 text-slate-500">
                                {providerInventory.installation_count} installation{providerInventory.installation_count === 1 ? "" : "s"} · {providerInventory.running_instance_count} running instance{providerInventory.running_instance_count === 1 ? "" : "s"}
                            </p>
                            {providerInventory.readiness?.status ? (
                                <div className="mt-2">
                                    <Readiness status={providerInventory.readiness.status} />
                                    <p className="mt-1 text-[9px] leading-4 text-slate-500">
                                        Checked {new Date(providerInventory.readiness.checked_at).toLocaleString()} · {providerInventory.readiness.reason_code.replaceAll("_", " ")}
                                    </p>
                                </div>
                            ) : null}
                        </>
                    ) : (
                        <p className="mt-2 text-[10px] leading-4 text-slate-500">Inventory is scoped to the selected approved computer.</p>
                    )}
                </div>
            </div>

            {notice ? (
                <div className={"mt-3 rounded-lg border p-3 text-[10px] leading-5 " + noticeStyle[notice.tone]} role="status">
                    {notice.message}
                </div>
            ) : null}

            {loadingInventory ? (
                <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs text-slate-600" role="status">
                    Loading {provider} installation inventory…
                </div>
            ) : null}

            {providerInventory?.installations.length ? (
                <div className="mt-4">
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                        <p className="text-xs font-semibold text-slate-800">Preview a detected installation</p>
                        <span className="text-[9px] text-slate-500">Installation ID is opaque and workspace-scoped</span>
                    </div>
                    <div className="grid gap-2 md:grid-cols-2">
                        {providerInventory.installations.map((installation, index) => {
                            const selected = selectedInstallationId === installation.installation_id;
                            return (
                                <button
                                    key={installation.installation_id}
                                    type="button"
                                    aria-pressed={selected}
                                    onClick={() => { setSelectedInstallationId(installation.installation_id); setSelectedAccountRef(""); }}
                                    className={"min-w-0 rounded-lg border p-3 text-left transition " + (
                                        selected
                                            ? "border-blue-500 bg-blue-50 ring-2 ring-blue-100"
                                            : "border-slate-200 bg-white hover:border-slate-400"
                                    )}
                                >
                                    <div className="flex items-center justify-between gap-2">
                                        <span className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Installation {index + 1}</span>
                                        <span className={"h-3 w-3 rounded-full border " + (selected ? "border-blue-600 bg-blue-600" : "border-slate-300 bg-white")} />
                                    </div>
                                    <p className="mt-2 break-words text-xs font-semibold text-slate-900">{installation.display_name}</p>
                                    <p className="mt-1 text-[10px] text-slate-500">
                                        {[installation.publisher, installation.display_version].filter(Boolean).join(" · ") || "Publisher/version not reported"}
                                    </p>
                                </button>
                            );
                        })}
                    </div>
                </div>
            ) : null}

            {providerAccounts.length ? (
                <div className="mt-4 rounded-lg border border-slate-200 p-3">
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                        <p className="text-xs font-semibold text-slate-800">Provider-native account preview</p>
                        <span className="text-[9px] text-slate-500">{providerAccounts.length} reported account{providerAccounts.length === 1 ? "" : "s"}</span>
                    </div>
                    <div className="grid gap-2 md:grid-cols-2">
                        {providerAccounts.map((account) => {
                            const selected = account.account_ref === selectedAccountRef;
                            return (
                                <button
                                    key={account.account_ref}
                                    type="button"
                                    aria-pressed={selected}
                                    onClick={() => setSelectedAccountRef(selected ? "" : account.account_ref)}
                                    className={"min-w-0 rounded-lg border p-3 text-left " + (
                                        selected
                                            ? "border-blue-500 bg-blue-50 ring-2 ring-blue-100"
                                            : "border-slate-200 bg-white hover:border-slate-400"
                                    )}
                                >
                                    <div className="flex flex-wrap items-center justify-between gap-2">
                                        <span className="text-xs font-semibold text-slate-900">{account.account_label}</span>
                                        <span className="text-[9px] font-bold uppercase text-slate-500">{account.environment}</span>
                                    </div>
                                    <p className="mt-1 text-[10px] text-slate-600">
                                        {[account.broker_name, account.server_name, account.currency].filter(Boolean).join(" · ") || "Provider metadata not reported"}
                                    </p>
                                    <p className="mt-1 text-[9px] text-slate-500">Session: {account.connection_state.replaceAll("_", " ")}</p>
                                </button>
                            );
                        })}
                    </div>
                    {selectedAccount ? (
                        <p className="mt-2 text-[10px] leading-4 text-blue-800">
                            Selected account: {selectedAccount.account_label}. Its opaque reference will be stored with the Provider Connection; raw account identifiers remain on the Windows computer.
                        </p>
                    ) : (
                        <p className="mt-2 text-[10px] leading-4 text-slate-500">
                            No account selected. Choose one account before binding this installation to a Provider Connection.
                        </p>
                    )}
                    {providerAccounts.length > 0 && !selectedAccount ? (
                        <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] font-medium text-amber-900" role="status">
                            Account selection is required. TTL will not bind an installation while its reported accounts remain ambiguous.
                        </p>
                    ) : null}
                </div>
            ) : null}

            {integration ? (
                <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <p className="text-[10px] font-semibold text-slate-800">{integration.label}</p>
                    <p className="mt-1 text-[10px] leading-5 text-slate-600">{integration.description}</p>
                </div>
            ) : null}

            <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50/70 p-3 text-[10px] leading-5 text-amber-900">
                <strong>Readiness boundary:</strong> application detection and a local listener/HTTP health response are not proof of an authenticated broker session, authorized account, verified provider identity, or completed Provider Connection. Bridge-specific status names indicate exactly which check was performed; they do not imply a DTC protocol handshake or provider account authentication.
            </div>
        </section>
    );
}
