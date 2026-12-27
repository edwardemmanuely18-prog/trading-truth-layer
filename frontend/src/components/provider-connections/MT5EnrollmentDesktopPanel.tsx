"use client";

import { useCallback, useState } from "react";
import {
  bindDesktopAgentToProviderConnection,
  createDesktopConnection,
  enqueueTTLWindowsAgentMT5Command,
  getTTLWindowsAgentInventory,
  getTTLWindowsAgentMT5CommandStatus,
  type TTLWindowsAgentMT5CommandOperation,
  type TTLWindowsAgentMT5CommandStatus,
} from "@/lib/api";
import DesktopAgentEnrollmentPanel from "@/components/provider-connections/DesktopAgentEnrollmentPanel";
import DesktopAgentProviderSelectionPanel, {
  type DesktopAgentProviderSelection,
} from "@/components/provider-connections/DesktopAgentProviderSelectionPanel";

type Props = {
  workspaceId: number;
  connectionName: string;
  environment: "demo" | "live";
  synchronizationProfile: string;
  evidenceCategories: string[];
};

type CommandResult = NonNullable<TTLWindowsAgentMT5CommandStatus["result"]>;

const MT5_CATEGORIES = new Set([
  "trades", "orders", "deals", "positions", "account", "balance", "equity",
  "margin", "buying_power", "broker", "server", "terminal", "symbols",
  "prices", "history",
]);

function errorMessage(error: unknown): string {
  return error instanceof Error && error.message.trim()
    ? error.message
    : "The MT5 operation could not be completed. Refresh the Agent status and try again.";
}

function pause(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

export default function MT5EnrollmentDesktopPanel({
  workspaceId,
  connectionName,
  environment,
  synchronizationProfile,
  evidenceCategories,
}: Props) {
  const [selection, setSelection] = useState<DesktopAgentProviderSelection | null>(null);
  const [verifiedResult, setVerifiedResult] = useState<CommandResult | null>(null);
  const [connectionId, setConnectionId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [stage, setStage] = useState<"idle" | "verified" | "created" | "synchronized">("idle");
  const [notice, setNotice] = useState<{ tone: "success" | "error" | "warning"; message: string } | null>(null);
  const [ingestion, setIngestion] = useState<NonNullable<CommandResult["ingestion_summary"]> | null>(null);

  const handleSelectionChange = useCallback((value: DesktopAgentProviderSelection | null) => {
    setSelection(value);
    setVerifiedResult(null);
    if (!connectionId) setStage("idle");
    setNotice(null);
  }, [connectionId]);


  const categories = [...new Set(evidenceCategories)].filter((value) => MT5_CATEGORIES.has(value));

  async function refreshSelection(): Promise<DesktopAgentProviderSelection> {
    if (!selection || selection.provider_key !== "mt5") {
      throw new Error("Pair an approved Windows Agent and select the exact MetaTrader 5 installation and account.");
    }
    if (!selection.account_ref || !selection.account_selection_required) {
      throw new Error("Select the exact MT5 account reported by the Windows Agent. Ambiguous account selection is not accepted.");
    }
    if (!categories.length) {
      throw new Error("Select at least one supported MT5 evidence category.");
    }
    const latest = await getTTLWindowsAgentInventory(workspaceId, selection.agent_id);
    if (!latest.available || !latest.inventory || !latest.inventory_sha256 || !/^[0-9a-f]{64}$/.test(latest.inventory_sha256)) {
      throw new Error("The approved Windows Agent has no current, integrity-checked inventory. Keep it online and refresh the inventory.");
    }
    const provider = latest.inventory.providers.find((item) => item.provider_key === "mt5");
    const installation = provider?.installations.find((item) => item.installation_id === selection.installation_id);
    const account = provider?.accounts?.find(
      (item) => item.account_ref === selection.account_ref && item.installation_ref === selection.installation_id,
    );
    if (!provider || !installation || !account) {
      throw new Error("The selected MT5 installation or account is no longer present in the latest inventory. Select it again.");
    }
    if (provider.status !== "running" || provider.readiness?.status !== "native_session_attached" || account.connection_state !== "connected") {
      throw new Error("The selected MT5 terminal is not ready. Open that exact terminal, enable local read-only discovery consent, then refresh the Agent inventory.");
    }
    if (account.environment !== environment) {
      throw new Error("The selected MT5 account environment does not match the connection's Demo/Live setting.");
    }
    const refreshed: DesktopAgentProviderSelection = {
      ...selection,
      provider_status: provider.status,
      readiness: provider.readiness,
      inventory_sha256: latest.inventory_sha256,
      account_label: account.account_label,
      account_environment: account.environment,
    };
    setSelection(refreshed);
    return refreshed;
  }

  async function runCommand(
    operation: TTLWindowsAgentMT5CommandOperation,
    targetConnectionId?: string,
  ): Promise<CommandResult> {
    const current = await refreshSelection();
    const receipt = await enqueueTTLWindowsAgentMT5Command(
      workspaceId,
      current.agent_id,
      operation,
      {
        installation_id: current.installation_id,
        account_ref: current.account_ref as string,
        inventory_sha256: current.inventory_sha256,
        environment,
        evidence_categories: categories,
        history_days: 30,
        ...(targetConnectionId ? { provider_connection_id: targetConnectionId } : {}),
      },
    );
    const deadline = Date.now() + (operation === "acquire" ? 180_000 : 90_000);
    while (Date.now() < deadline) {
      const status = await getTTLWindowsAgentMT5CommandStatus(workspaceId, current.agent_id, receipt.command_id);
      if (status.status === "completed") {
        const result = status.result;
        if (
          !result?.success
          || result.verified !== true
          || result.operation !== operation
          || result.environment !== environment
        ) {
          throw new Error(status.error_code || "The Windows Agent did not confirm the requested MT5 operation.");
        }
        if (result.account_ref !== current.account_ref) {
          throw new Error("The MT5 command result account does not match the selected account.");
        }
        if (operation === "acquire") {
          const summary = result.ingestion_summary;
          if (!summary || summary.failed !== 0 || summary.registered + summary.duplicates !== summary.raw_evidence_count) {
            throw new Error("The MT5 Agent returned data but TTL did not confirm complete Evidence Registry registration.");
          }
        }
        return result;
      }
      if (status.status === "failed" || status.status === "expired") {
        throw new Error(status.error_code || `The MT5 ${operation} command ${status.status}.`);
      }
      await pause(2_000);
    }
    throw new Error(`The MT5 ${operation} command did not finish before the safety timeout. Its command record remains auditable; refresh status before retrying.`);
  }

  async function verifySession(): Promise<void> {
    if (busy) return;
    if (!connectionName.trim()) {
      setNotice({ tone: "error", message: "Enter a connection name before verifying the MT5 session." });
      return;
    }
    setBusy(true);
    setNotice({ tone: "warning", message: "Checking the selected Agent, running terminal, account and read-only session..." });
    try {
      const result = await runCommand("verify");
      setVerifiedResult(result);
      setStage((previous) => previous === "created" ? "created" : "verified");
      setNotice({
        tone: "success",
        message: `MT5 session verified for ${result.account_label || "the selected masked account"}. The terminal, local consent, account and environment checks passed.`,
      });
    } catch (error) {
      setVerifiedResult(null);
      setStage((previous) => previous === "created" || previous === "synchronized" ? previous : "idle");
      setNotice({ tone: "error", message: errorMessage(error) });
    } finally {
      setBusy(false);
    }
  }

  async function createAndAcquire(): Promise<void> {
    if (busy) return;
    let createdConnectionId: string | null = null;
    if (connectionId) {
      await synchronizeExisting();
      return;
    }
    if (!connectionName.trim()) {
      setNotice({ tone: "error", message: "Enter a connection name before creating the MT5 Provider Connection." });
      return;
    }
    if (!verifiedResult || stage !== "verified") {
      setNotice({ tone: "error", message: "Verify the selected MT5 terminal session before creating the connection." });
      return;
    }
    setBusy(true);
    setNotice({ tone: "warning", message: "Rechecking the live MT5 session before creating the Provider Connection..." });
    try {
      const verification = await runCommand("verify");
      setVerifiedResult(verification);
      // Refresh once more after verification so the binding is based on the
      // latest Agent inventory digest, not a pre-verification snapshot.
      const current = await refreshSelection();
      setNotice({ tone: "warning", message: "Creating the workspace-scoped MT5 Provider Connection and binding its selected terminal account..." });
      const created = await createDesktopConnection(workspaceId, {
        provider: "MetaTrader 5",
        connection_name: connectionName.trim(),
        environment,
        synchronization_profile: synchronizationProfile,
        evidence_categories: categories,
        credentials: {},
      });
      if (!created?.id) throw new Error("TTL did not return a valid Provider Connection ID.");
      createdConnectionId = created.id;
      setConnectionId(created.id);
      setStage("created");
      await bindDesktopAgentToProviderConnection(workspaceId, created.id, {
        agent_id: current.agent_id,
        installation_id: current.installation_id,
        account_ref: current.account_ref,
        inventory_sha256: current.inventory_sha256,
      });
      setNotice({ tone: "warning", message: "Agent binding is saved. Acquiring the selected MT5 evidence and registering it in the Evidence Registry..." });
      const result = await runCommand("acquire", created.id);
      const summary = result.ingestion_summary;
      if (!summary) throw new Error("The MT5 synchronization completed without an Evidence Registry receipt.");
      setIngestion(summary);
      setStage("synchronized");
      setNotice({
        tone: "success",
        message: `MT5 initial synchronization succeeded: ${summary.registered} registered, ${summary.duplicates} duplicates, 0 failed.`,
      });
    } catch (error) {
      setNotice({
        tone: "error",
        message: `${errorMessage(error)}${connectionId || createdConnectionId ? " The Provider Connection remains recorded; use Retry initial synchronization after correcting the Agent/session issue." : ""}`,
      });
    } finally {
      setBusy(false);
    }
  }

  async function synchronizeExisting(): Promise<void> {
    if (busy || !connectionId) return;
    setBusy(true);
    setNotice({ tone: "warning", message: "Rechecking the MT5 session and requesting a fresh evidence synchronization..." });
    try {
      const verification = await runCommand("verify");
      setVerifiedResult(verification);
      const result = await runCommand("acquire", connectionId);
      const summary = result.ingestion_summary;
      if (!summary) throw new Error("The MT5 synchronization completed without an Evidence Registry receipt.");
      setIngestion(summary);
      setStage("synchronized");
      setNotice({
        tone: "success",
        message: `MT5 synchronization succeeded: ${summary.registered} registered, ${summary.duplicates} duplicates, 0 failed.`,
      });
    } catch (error) {
      setNotice({ tone: "error", message: errorMessage(error) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-5">
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">MT5 native Windows Agent</p>
        <h2 className="mt-1 text-base font-semibold text-slate-950">Pair a computer and select its running terminal</h2>
        <p className="mt-2 text-xs leading-5 text-slate-600">
          TTL attaches to the already-running MetaTrader 5 terminal through explicit local read-only consent. The Agent does not receive broker passwords or place, modify or close trades.
        </p>
        <div className="mt-4">
          <DesktopAgentEnrollmentPanel workspaceId={workspaceId} />
        </div>
      </div>

      <DesktopAgentProviderSelectionPanel
        workspaceId={workspaceId}
        provider="MetaTrader 5"
        onSelectionChange={handleSelectionChange}
      />

      {selection ? (
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Selected account</p>
          <div className="mt-2 grid gap-2 text-xs sm:grid-cols-2">
            <p><span className="text-slate-500">Computer:</span> <strong>{selection.agent_label}</strong></p>
            <p><span className="text-slate-500">Terminal:</span> <strong>{selection.installation_name}</strong></p>
            <p><span className="text-slate-500">Account:</span> <strong>{selection.account_label || "Not selected"}</strong></p>
            <p><span className="text-slate-500">Environment:</span> <strong>{selection.account_environment || "Unknown"}</strong></p>
          </div>
          <button
            type="button"
            onClick={verifySession}
            disabled={busy || !connectionName.trim() || !selection.account_ref}
            className="mt-4 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-xs font-semibold text-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy ? "Working..." : "Verify MT5 terminal session"}
          </button>
          {verifiedResult ? (
            <p className="mt-3 text-xs text-emerald-700" role="status">
              Verified: {verifiedResult.account_label || selection.account_label || "selected MT5 account"}{verifiedResult.terminal_version ? ` · terminal ${verifiedResult.terminal_version}` : ""}.
            </p>
          ) : null}
        </div>
      ) : null}

      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Initial acquisition</p>
        <h2 className="mt-1 text-base font-semibold text-slate-950">Create the connection and register evidence</h2>
        <p className="mt-2 text-xs leading-5 text-slate-600">
          The first synchronization uses the exact selected account and the selected MT5 evidence scope. Repeated evidence is deduplicated; only committed registry receipts count as successful.
        </p>
        {notice ? (
          <div className={"mt-4 rounded-lg border p-3 text-xs leading-5 " + (notice.tone === "success" ? "border-emerald-200 bg-emerald-50 text-emerald-900" : notice.tone === "warning" ? "border-amber-200 bg-amber-50 text-amber-900" : "border-rose-200 bg-rose-50 text-rose-900")} role="status">
            {notice.message}
          </div>
        ) : null}
        {connectionId ? (
          <p className="mt-4 text-xs text-slate-600">Provider Connection ID: <code>{connectionId}</code></p>
        ) : null}
        {ingestion ? (
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] text-slate-500">Received</p><p className="text-lg font-semibold">{ingestion.raw_evidence_count}</p></div>
            <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] text-slate-500">Registered</p><p className="text-lg font-semibold">{ingestion.registered}</p></div>
            <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] text-slate-500">Duplicates</p><p className="text-lg font-semibold">{ingestion.duplicates}</p></div>
            <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] text-slate-500">Failed</p><p className="text-lg font-semibold">{ingestion.failed}</p></div>
          </div>
        ) : null}
        <button
          type="button"
          onClick={createAndAcquire}
          disabled={busy || !selection || !connectionName.trim() || !categories.length || (!connectionId && stage !== "verified")}
          className="mt-4 rounded-lg bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busy ? "Processing MT5..." : connectionId ? "Retry initial synchronization" : "Create connection and synchronize"}
        </button>
        {stage === "synchronized" ? (
          <p className="mt-3 text-xs font-semibold text-emerald-700" role="status">
            The MT5 initial synchronization has completed successfully. Provider Connection and Evidence Registry lineage are recorded.
          </p>
        ) : null}
      </div>
    </section>
  );
}
