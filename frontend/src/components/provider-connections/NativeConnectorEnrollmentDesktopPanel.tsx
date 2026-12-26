"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";

type Environment = "demo" | "live";
type BusyAction = "idle" | "creating" | "discovering" | "finalizing" | "syncing";

type NativeAccount = {
  account_ref: string;
  account_name?: string | null;
  account_type?: string | null;
  currency?: string | null;
  status?: string | null;
  environment?: string | null;
  eligible?: boolean;
};

type CommandSummary = {
  command_id: string;
  command_type: string;
  status: string;
  response_summary?: {
    snapshot_id?: string;
    revision?: string;
    accounts?: NativeAccount[];
    ingestion?: {
      status?: string;
      raw_evidence_count?: number;
      registered?: number;
      duplicates?: number;
      published?: number;
      failed?: number;
      registry_receipt_count?: number;
      sync_window?: { start_at?: string; end_at?: string };
    };
    error_code?: string;
    message?: string;
  } | null;
};

type NativeConnector = {
  connector_id: string;
  provider_key: string;
  status: string;
  software_name?: string;
  software_version?: string;
  device_label?: string;
  last_seen_at?: string | null;
  commands: CommandSummary[];
};

type ProviderCatalogItem = {
  provider_key: string;
  availability: string;
  notes?: string;
};

type EnrollmentSnapshot = {
  enrollment_id: string;
  provider_key: string;
  status: string;
  connection_name: string;
  environment: Environment;
  expires_at: string;
  selected_account_ref?: string | null;
  provider_connection_id?: string | null;
  connectors: NativeConnector[];
};

function sleep(milliseconds: number) {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
}

function errorMessage(error: unknown, fallback: string) {
  return error instanceof Error ? error.message : fallback;
}

type Props = {
  workspaceId: number;
  providerKey: string;
  providerLabel: string;
  connectionName: string;
  environment: Environment;
  synchronizationProfile: string;
  evidenceCategories: string[];
};

export default function NativeConnectorEnrollmentDesktopPanel({
  workspaceId,
  providerKey,
  providerLabel,
  connectionName,
  environment,
  synchronizationProfile,
  evidenceCategories,
}: Props) {
  const workspacePath = useMemo(
    () => "/workspaces/" + encodeURIComponent(String(workspaceId)) + "/provider-connections",
    [workspaceId],
  );
  const storageKey = useMemo(
    () => "ttl_native_enrollment_" + workspaceId + "_" + providerKey,
    [workspaceId, providerKey],
  );

  const [enrollmentId, setEnrollmentId] = useState("");
  const [enrollment, setEnrollment] = useState<EnrollmentSnapshot | null>(null);
  const [selectedAccountRef, setSelectedAccountRef] = useState("");
  const [connectionId, setConnectionId] = useState("");
  const [historyDays, setHistoryDays] = useState(30);
  const [busyAction, setBusyAction] = useState<BusyAction>("idle");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [lastIngestion, setLastIngestion] = useState<Record<string, unknown> | null>(null);
  const [catalogChecked, setCatalogChecked] = useState(false);
  const [providerAvailability, setProviderAvailability] = useState("unknown");
  const [providerAvailabilityNotes, setProviderAvailabilityNotes] = useState("Checking the provider enrollment capability…");
  const [catalogError, setCatalogError] = useState("");

  useEffect(() => {
    let active = true;
    async function checkProviderCatalog() {
      try {
        const result = await apiFetch<{ providers: ProviderCatalogItem[] }>(
          workspacePath + "/enrollments/catalog",
          { cache: "no-store" },
        );
        const descriptor = (result.providers ?? []).find((item) => item.provider_key === providerKey);
        if (!descriptor) {
          if (!active) return;
          setProviderAvailability("not_registered");
          setProviderAvailabilityNotes("This provider is not registered in the enrollment catalog.");
          setCatalogError("");
          setCatalogChecked(true);
          return;
        }
        if (!active) return;
        setProviderAvailability(descriptor.availability);
        setProviderAvailabilityNotes(descriptor.notes || "Provider-specific acceptance is still required.");
        setCatalogError("");
        setCatalogChecked(true);
      } catch (err) {
        if (!active) return;
        setProviderAvailability("unavailable");
        setProviderAvailabilityNotes("The backend enrollment capability is disabled or unavailable for this deployment.");
        setCatalogError(errorMessage(err, "Unable to check provider enrollment readiness."));
        setCatalogChecked(true);
      }
    }
    void checkProviderCatalog();
    return () => { active = false; };
  }, [providerKey, workspacePath]);

  const enrollmentCanStart = catalogChecked && providerAvailability === "available";
  const refreshEnrollment = useCallback(async () => {
    if (!enrollmentId) throw new Error("Create an enrollment before refreshing its status.");
    const latest = await apiFetch<EnrollmentSnapshot>(
      workspacePath + "/enrollments/" + encodeURIComponent(enrollmentId),
      { cache: "no-store" },
    );
    setEnrollment(latest);
    if (latest.provider_connection_id) setConnectionId(latest.provider_connection_id);
    if (latest.selected_account_ref) setSelectedAccountRef(latest.selected_account_ref);
    return latest;
  }, [enrollmentId, workspacePath]);

  useEffect(() => {
    try {
      const raw = window.sessionStorage.getItem(storageKey);
      if (!raw) return;
      const saved = JSON.parse(raw) as { enrollment_id?: string; provider_connection_id?: string };
      if (saved.enrollment_id) setEnrollmentId(saved.enrollment_id);
      if (saved.provider_connection_id) setConnectionId(saved.provider_connection_id);
    } catch {
      window.sessionStorage.removeItem(storageKey);
    }
  }, [storageKey]);

  useEffect(() => {
    if (!enrollmentId) return;
    let active = true;
    const poll = async () => {
      try {
        const latest = await apiFetch<EnrollmentSnapshot>(
          workspacePath + "/enrollments/" + encodeURIComponent(enrollmentId),
          { cache: "no-store" },
        );
        if (!active) return;
        setEnrollment(latest);
        if (latest.provider_connection_id) setConnectionId(latest.provider_connection_id);
        if (latest.selected_account_ref) setSelectedAccountRef(latest.selected_account_ref);
      } catch {
        // An explicit refresh action surfaces any current API error.
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 4000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [enrollmentId, workspacePath]);

  const connectors = enrollment?.connectors ?? [];
  const connector = [...connectors].reverse().find((item) =>
    ["paired", "connected", "degraded", "disconnected"].includes(item.status),
  ) ?? connectors[connectors.length - 1] ?? null;
  const commands = connector?.commands ?? [];
  const discoveryCommand = commands.find((item) =>
    item.command_type === "discover_accounts" && item.status === "completed",
  ) ?? null;
  const discovery = discoveryCommand?.response_summary ?? null;
  const accounts = discovery?.accounts ?? [];
  const chosenAccount = accounts.find((item) => item.account_ref === selectedAccountRef) ?? null;
  const acceptedSync = commands.some((item) => {
    if (!["synchronize_history", "synchronize_incremental"].includes(item.command_type)) return false;
    const status = item.response_summary?.ingestion?.status;
    return item.status === "completed" && ["completed", "completed_empty"].includes(String(status));
  });
  const syncCommandTypes = ["synchronize_history", "synchronize_incremental"];
  const pendingIngestionCommand = commands.find((item) => {
    if (!syncCommandTypes.includes(item.command_type) || item.status !== "completed") return false;
    const ingestionStatus = String(item.response_summary?.ingestion?.status ?? "");
    return !["completed", "completed_empty"].includes(ingestionStatus);
  }) ?? null;
  const pendingSync = commands.some((item) => {
    if (!syncCommandTypes.includes(item.command_type)) return false;
    if (["queued", "claimed"].includes(item.status)) return true;
    if (item.status === "completed") {
      const ingestionStatus = String(item.response_summary?.ingestion?.status ?? "");
      return !["completed", "completed_empty"].includes(ingestionStatus);
    }
    return false;
  });
  const canDiscover = Boolean(connector && ["paired", "connected", "degraded"].includes(connector.status));
  const isFinalized = enrollment?.status === "completed" && Boolean(connectionId || enrollment.provider_connection_id);

  async function waitForCommand(commandId: string, timeoutMs = 300_000): Promise<CommandSummary> {
    const attempts = Math.max(1, Math.ceil(timeoutMs / 2_000));
    for (let attempt = 0; attempt < attempts; attempt += 1) {
      const latest = await refreshEnrollment();
      const found = latest.connectors
        .flatMap((item) => item.commands ?? [])
        .find((item) => item.command_id === commandId);
      if (!found) {
        await sleep(2000);
        continue;
      }
      if (["completed", "failed", "cancelled", "expired"].includes(found.status)) return found;
      await sleep(2000);
    }
    throw new Error("The native Agent command is still pending. Keep the Windows Agent online and refresh the enrollment status.");
  }

  async function handleCreateEnrollment() {
    if (busyAction !== "idle") return;
    setError("");
    setNotice("");
    if (!enrollmentCanStart) {
      setError(providerAvailabilityNotes);
      return;
    }
    if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0 || !connectionName.trim()) {
      setError("Enter a connection name and select a valid workspace before starting enrollment.");
      return;
    }
    if (!["demo", "live"].includes(environment)) {
      setError("Choose Demo or Live in Connection Details.");
      return;
    }
    if (evidenceCategories.length === 0) {
      setError("Select at least one evidence category before starting enrollment.");
      return;
    }
    setBusyAction("creating");
    setNotice("Creating a temporary workspace-scoped native provider enrollment…");
    try {
      const result = await apiFetch<EnrollmentSnapshot>(workspacePath + "/enrollments", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": "native-" + window.crypto.randomUUID(),
        },
        body: JSON.stringify({
          provider_key: providerKey,
          connection_name: connectionName.trim(),
          environment,
          synchronization_profile: synchronizationProfile,
          evidence_categories: evidenceCategories,
          metadata: {},
        }),
      });
      if (!result?.enrollment_id) throw new Error("TTL did not return a valid native enrollment ID.");
      setEnrollmentId(result.enrollment_id);
      setEnrollment(result);
      window.sessionStorage.setItem(storageKey, JSON.stringify({ enrollment_id: result.enrollment_id }));
      setNotice("Enrollment created. Keep the approved Windows Agent online, with local read-only provider discovery enabled. The Agent will register and pair this enrollment.");
    } catch (err) {
      setError(errorMessage(err, "Unable to create the native provider enrollment."));
      setNotice("");
    } finally {
      setBusyAction("idle");
    }
  }

  async function handleRefresh() {
    setError("");
    try {
      await refreshEnrollment();
      setNotice("Enrollment and connector status refreshed.");
    } catch (err) {
      setError(errorMessage(err, "Unable to refresh native enrollment status."));
    }
  }

  async function handleDiscoverAccounts() {
    if (!enrollmentId || !connector || !canDiscover || busyAction !== "idle") return;
    setBusyAction("discovering");
    setError("");
    setNotice("Requesting a fresh account-discovery snapshot from the paired Windows Agent…");
    try {
      const queued = await apiFetch<{ command_id: string }>(
        workspacePath + "/enrollments/" + encodeURIComponent(enrollmentId) + "/connectors/" + encodeURIComponent(connector.connector_id) + "/commands",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            command_type: "discover_accounts",
            idempotency_key: "discover-" + window.crypto.randomUUID(),
            payload: { environment, include_inactive: false },
            ttl_seconds: 300,
          }),
        },
      );
      const completed = await waitForCommand(queued.command_id);
      if (completed.status !== "completed") {
        throw new Error(completed.response_summary?.message || completed.response_summary?.error_code || ("Account discovery ended with status " + completed.status + "."));
      }
      const accountCount = completed.response_summary?.accounts?.length ?? 0;
      if (accountCount === 0) throw new Error("The Agent did not return any eligible accounts. Check the local terminal session and refresh discovery.");
      setSelectedAccountRef("");
      setNotice("Account discovery completed. " + accountCount + " account(s) are available for explicit workspace selection.");
    } catch (err) {
      setError(errorMessage(err, "Unable to discover native provider accounts."));
      setNotice("");
    } finally {
      setBusyAction("idle");
    }
  }

  async function handleSelectAndFinalize() {
    if (!enrollmentId || !connector || !discoveryCommand || !discovery?.snapshot_id || !discovery.revision || !chosenAccount?.eligible || busyAction !== "idle") return;
    setBusyAction("finalizing");
    setError("");
    setNotice("Saving your explicit account choice and finalizing the canonical Provider Connection…");
    try {
      await apiFetch(
        workspacePath + "/enrollments/" + encodeURIComponent(enrollmentId) + "/accounts/select",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            snapshot_id: discovery.snapshot_id,
            revision: discovery.revision,
            account_ref: chosenAccount.account_ref,
          }),
        },
      );
      const finalized = await apiFetch<{ provider_connection_id: string }>(
        workspacePath + "/enrollments/" + encodeURIComponent(enrollmentId) + "/finalize",
        { method: "POST" },
      );
      if (!finalized?.provider_connection_id) throw new Error("TTL did not return the finalized Provider Connection reference.");
      setConnectionId(finalized.provider_connection_id);
      window.sessionStorage.setItem(storageKey, JSON.stringify({
        enrollment_id: enrollmentId,
        provider_connection_id: finalized.provider_connection_id,
      }));
      await refreshEnrollment();
      setNotice("Native provider enrollment finalized. The canonical Provider Connection is now bound to the exact account you selected.");
    } catch (err) {
      setError(errorMessage(err, "Unable to finalize this native provider enrollment."));
      setNotice("");
    } finally {
      setBusyAction("idle");
    }
  }

  async function ingestCompletedCommand(commandId: string) {
    if (!enrollmentId || !connector || !connectionId) {
      throw new Error("The finalized enrollment, connector and canonical connection are required for evidence ingestion.");
    }
    const ingestion = await apiFetch<Record<string, unknown>>(
      workspacePath + "/" + encodeURIComponent(connectionId) + "/synchronize",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          enrollment_id: enrollmentId,
          connector_id: connector.connector_id,
          command_id: commandId,
        }),
      },
    );
    setLastIngestion(ingestion);
    const ingestionStatus = String(ingestion.status || "");
    if (!["completed", "completed_empty"].includes(ingestionStatus)) {
      throw new Error("Evidence ingestion did not complete successfully (status: " + (ingestionStatus || "unknown") + ").");
    }
    await refreshEnrollment();
    setNotice("Evidence ingestion accepted: " + String(ingestion.registered ?? 0) + " registered, " + String(ingestion.duplicates ?? 0) + " duplicate(s), " + String(ingestion.raw_evidence_count ?? 0) + " raw evidence record(s).");
    return ingestion;
  }

  async function handleRetryIngestion(commandId: string) {
    if (busyAction !== "idle" || !commandId) return;
    setBusyAction("syncing");
    setError("");
    setNotice("Retrying governed ingestion of the already-completed Agent batch. No new provider acquisition will be queued…");
    try {
      await ingestCompletedCommand(commandId);
    } catch (err) {
      setError(errorMessage(err, "Unable to retry Evidence Registry ingestion."));
      setNotice("");
    } finally {
      setBusyAction("idle");
    }
  }

  async function handleSynchronize(incremental: boolean) {
    if (!enrollmentId || !connector || !isFinalized || !enrollment?.selected_account_ref || !connectionId || busyAction !== "idle") return;
    if (incremental && !acceptedSync) return;
    if (pendingSync) return;
    setBusyAction("syncing");
    setError("");
    setNotice(incremental
      ? "Queueing incremental acquisition from the last fully accepted Evidence Registry checkpoint…"
      : "Queueing the initial " + historyDays + "-day historical acquisition from the selected account…");
    try {
      const queued = await apiFetch<{ command_id: string }>(
        workspacePath + "/enrollments/" + encodeURIComponent(enrollmentId) + "/connectors/" + encodeURIComponent(connector.connector_id) + "/commands",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            command_type: incremental ? "synchronize_incremental" : "synchronize_history",
            idempotency_key: (incremental ? "incremental-" : "history-") + window.crypto.randomUUID(),
            account_ref: enrollment.selected_account_ref,
            payload: {
              evidence_categories: evidenceCategories,
              history_days: historyDays,
            },
            ttl_seconds: 900,
          }),
        },
      );
      const completed = await waitForCommand(queued.command_id, 900_000);
      if (completed.status !== "completed") {
        throw new Error(completed.response_summary?.message || completed.response_summary?.error_code || ("Native synchronization ended with status " + completed.status + "."));
      }
      setNotice("The Agent completed acquisition. TTL is validating the account binding and ingesting the batch through the Universal Evidence Adapter and Evidence Registry…");
      await ingestCompletedCommand(queued.command_id);
    } catch (err) {
      setError(errorMessage(err, "Unable to complete native synchronization and evidence ingestion."));
      setNotice("");
    } finally {
      setBusyAction("idle");
    }
  }

  return (
    <section className="space-y-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-lg font-semibold text-slate-950">{providerLabel} enrollment and native connector</h3>
          <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-semibold uppercase tracking-wide text-slate-700">Enrollment first</span>
        </div>
        <p className="max-w-4xl text-sm leading-6 text-slate-600">
          TTL creates a temporary enrollment. Your approved Windows Agent pairs using its enrollment-specific device identity, discovers provider accounts locally, and returns only opaque account references. You then select the exact account before TTL creates the canonical Provider Connection.
        </p>
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
          <div className="flex flex-wrap justify-between gap-2"><span className="text-slate-500">Connection</span><strong>{connectionName.trim() || "Enter a connection name above"}</strong></div>
          <div className="mt-2 flex flex-wrap justify-between gap-2"><span className="text-slate-500">Environment</span><strong>{environment === "live" ? "Live" : "Demo"}</strong></div>
          <div className="mt-2 flex flex-wrap justify-between gap-2"><span className="text-slate-500">Agent pairing</span><strong>{connector?.status ?? "Waiting for Agent"}</strong></div>
        </div>
      </header>

      {notice ? <p className="rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-blue-900" role="status">{notice}</p> : null}
      {error ? <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm leading-6 text-red-800">{error}</div> : null}

      {!enrollmentId || ["expired", "cancelled", "failed"].includes(enrollment?.status ?? "") ? (
        <div className="space-y-3">
          {!enrollmentCanStart ? (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm leading-6 text-amber-950" role="status">
              <p className="font-semibold">Native enrollment is not enabled for this provider yet</p>
              <p className="mt-1">{providerAvailabilityNotes}</p>
              {!catalogChecked ? <p className="mt-1 text-xs">Checking the backend provider catalog…</p> : null}
              {catalogError ? <p className="mt-1 text-xs">Catalog check: {catalogError}</p> : null}
            </div>
          ) : null}
          <button type="button" onClick={() => void handleCreateEnrollment()} disabled={busyAction !== "idle" || !enrollmentCanStart} className="rounded-lg bg-slate-900 px-5 py-3 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50">
            {busyAction === "creating" ? "Creating enrollment…" : "Start native provider enrollment"}
          </button>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 p-3">
            <div className="min-w-0">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Enrollment status</p>
              <p className="mt-1 break-all text-sm font-semibold text-slate-900">{enrollment?.status ?? "Loading"} · {enrollmentId}</p>
              <p className="mt-1 text-xs text-slate-500">Expires {enrollment?.expires_at ? new Date(enrollment.expires_at).toLocaleString() : "when its TTL elapses"}</p>
            </div>
            <button type="button" onClick={() => void handleRefresh()} className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium hover:bg-slate-50">Refresh status</button>
          </div>

          {connector ? (
            <div className="rounded-lg border border-slate-200 p-3 text-sm">
              <p className="font-semibold text-slate-900">Paired Windows Agent</p>
              <p className="mt-1 text-slate-600">{connector.device_label || connector.software_name || "Native connector"} · {connector.software_version || "version not reported"}</p>
              <p className="mt-1 text-xs text-slate-500">Connector status: {connector.status}. Last heartbeat: {connector.last_seen_at ? new Date(connector.last_seen_at).toLocaleString() : "not yet reported"}.</p>
            </div>
          ) : (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm leading-6 text-amber-950">
              Waiting for the Windows Agent to discover this enrollment and complete its one-time connector pairing. Keep the Agent online and ensure local read-only provider discovery is enabled on that computer.
            </div>
          )}

          {canDiscover && !isFinalized ? (
            <button type="button" onClick={() => void handleDiscoverAccounts()} disabled={busyAction !== "idle"} className="rounded-lg bg-blue-700 px-5 py-3 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
              {busyAction === "discovering" ? "Discovering accounts…" : discoveryCommand ? "Refresh account discovery" : "Discover provider accounts"}
            </button>
          ) : null}

          {discoveryCommand ? (
            <div className="space-y-3 rounded-lg border border-slate-200 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-semibold text-slate-900">Discovered accounts</p>
                <span className="text-xs text-slate-500">{accounts.length} account(s) · snapshot {discovery?.revision?.slice(0, 12) || "pending"}</span>
              </div>
              {accounts.length === 0 ? <p className="text-sm text-slate-600">No account snapshot is available yet. Refresh status or request discovery again.</p> : (
                <div className="space-y-2">
                  {accounts.map((account) => (
                    <label key={account.account_ref} className={selectedAccountRef === account.account_ref ? "flex cursor-pointer items-start gap-3 rounded-lg border border-blue-400 bg-blue-50 p-3" : "flex cursor-pointer items-start gap-3 rounded-lg border border-slate-200 bg-white p-3 " + (!account.eligible ? "opacity-60" : "")}>
                      <input type="radio" name={"native-account-" + enrollmentId} checked={selectedAccountRef === account.account_ref} disabled={!account.eligible || busyAction !== "idle" || isFinalized} onChange={() => setSelectedAccountRef(account.account_ref)} className="mt-1" />
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-semibold text-slate-900">{account.account_name || "Unnamed account"} · {account.environment || environment}</span>
                        <span className="mt-1 block text-xs text-slate-600">{account.account_type || "Account type unknown"}{account.currency ? " · " + account.currency : ""}{account.status ? " · " + account.status : ""}</span>
                        <span className="mt-1 block text-xs text-slate-500">{account.eligible ? "Eligible for explicit selection" : "Not eligible for connection finalization"}</span>
                      </span>
                    </label>
                  ))}
                </div>
              )}
              {chosenAccount && !isFinalized ? (
                <button type="button" onClick={() => void handleSelectAndFinalize()} disabled={busyAction !== "idle"} className="rounded-lg bg-slate-900 px-5 py-3 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-50">
                  {busyAction === "finalizing" ? "Finalizing connection…" : "Select " + (chosenAccount.account_name || "account") + " and finalize"}
                </button>
              ) : null}
            </div>
          ) : null}

          {isFinalized ? (
            <div className="space-y-3 rounded-lg border border-emerald-200 bg-emerald-50 p-3">
              <p className="font-semibold text-emerald-950">Canonical Provider Connection finalized</p>
              <p className="break-all text-xs text-emerald-900">Connection ID: {connectionId || enrollment?.provider_connection_id}</p>
              <p className="text-sm text-emerald-900">The connection is bound to the account you selected. Historical and incremental data is accepted only after the connector command completes and the UEA/Evidence Registry ingestion succeeds.</p>
              <div className="flex flex-wrap items-center gap-3">
                <label className="text-sm text-emerald-950">Initial history window
                  <select value={historyDays} onChange={(event) => setHistoryDays(Number(event.target.value))} disabled={busyAction !== "idle" || acceptedSync} className="ml-2 rounded-md border border-emerald-300 bg-white px-2 py-1">
                    {[7, 14, 30, 60, 90].map((days) => <option key={days} value={days}>{days} days</option>)}
                  </select>
                </label>
              </div>
              {!acceptedSync ? (
                <button type="button" onClick={() => void handleSynchronize(false)} disabled={busyAction !== "idle" || pendingSync} className="rounded-lg bg-emerald-800 px-5 py-3 text-sm font-semibold text-white hover:bg-emerald-900 disabled:opacity-50">
                  {busyAction === "syncing" ? "Acquiring and ingesting…" : "Run initial historical acquisition"}
                </button>
              ) : (
                <button type="button" onClick={() => void handleSynchronize(true)} disabled={busyAction !== "idle" || pendingSync} className="rounded-lg bg-emerald-800 px-5 py-3 text-sm font-semibold text-white hover:bg-emerald-900 disabled:opacity-50">
                  {busyAction === "syncing" ? "Acquiring and ingesting…" : "Run incremental synchronization"}
                </button>
              )}
              {pendingSync ? <p className="text-xs text-amber-800">A synchronization command is queued, claimed, or has completed but is not yet accepted by the Evidence Registry. Do not start another batch until ingestion succeeds.</p> : null}
              {pendingIngestionCommand ? (
                <div className="rounded-md border border-amber-300 bg-amber-50 p-3">
                  <p className="text-sm font-semibold text-amber-950">Acquisition completed; evidence ingestion needs attention</p>
                  <p className="mt-1 text-xs text-amber-900">Retry ingestion of command {pendingIngestionCommand.command_id}. This reuses the saved Agent response and does not request another provider acquisition.</p>
                  <button
                    type="button"
                    onClick={() => void handleRetryIngestion(pendingIngestionCommand.command_id)}
                    disabled={busyAction !== "idle"}
                    className="mt-3 rounded-lg border border-amber-400 bg-white px-4 py-2 text-sm font-semibold text-amber-950 hover:bg-amber-100 disabled:opacity-50"
                  >
                    {busyAction === "syncing" ? "Retrying ingestion…" : "Retry Evidence Registry ingestion"}
                  </button>
                </div>
              ) : null}
              {lastIngestion ? <p className="text-sm text-emerald-900">Latest ingestion: {String(lastIngestion.status)} · {String(lastIngestion.raw_evidence_count ?? 0)} raw record(s) · {String(lastIngestion.registry_receipt_count ?? 0)} registry receipt(s).</p> : null}
              {commands.filter((item) => ["synchronize_history", "synchronize_incremental"].includes(item.command_type)).slice(0, 3).map((item) => (
                <div key={item.command_id} className="rounded-md border border-emerald-200 bg-white/80 p-2 text-xs text-emerald-950">
                  <div className="font-semibold">{item.command_type} · {item.status}</div>
                  {item.response_summary?.ingestion ? <div>Ingestion: {item.response_summary.ingestion.status} · {item.response_summary.ingestion.registry_receipt_count ?? 0} receipt(s)</div> : null}
                </div>
              ))}
            </div>
          ) : null}
        </div>
      )}

      <p className="text-xs leading-5 text-slate-500">
        The browser receives only enrollment status, connector status and opaque account references. Connector private keys and bearer credentials stay on the Windows computer; provider account identifiers are encrypted on the TTL backend. Production enablement and live-domain acceptance remain separate release gates.
      </p>
    </section>
  );
}
