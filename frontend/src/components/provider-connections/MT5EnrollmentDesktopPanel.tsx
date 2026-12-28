"use client";

import { useState } from "react";
import {
  createDesktopConnection,
  downloadDesktopBridge,
  verifyProviderConnection,
  synchronizeProviderConnection,
  type DesktopConnectionCreateResponse,
} from "@/lib/api";

type Props = {
  workspaceId: number;
  connectionName: string;
  environment: "demo" | "live";
  synchronizationProfile: string;
  evidenceCategories: string[];
};

export default function MT5EnrollmentDesktopPanel({
  workspaceId,
  connectionName,
  environment,
  synchronizationProfile,
  evidenceCategories,
}: Props) {
  const [created, setCreated] = useState<DesktopConnectionCreateResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [downloaded, setDownloaded] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  async function createConnection() {
    if (busy || created) return;
    setBusy(true); setError(""); setNotice("Creating the MT5 Provider Connection and its private pairing credential…");
    try {
      const result = await createDesktopConnection(workspaceId, {
        provider: "MetaTrader 5",
        connection_name: connectionName.trim(),
        environment,
        synchronization_profile: synchronizationProfile,
        evidence_categories: [...new Set(evidenceCategories)],
        credentials: {},
      });
      if (!result?.id || !result.bridge_required || !result.bridge_download_url || !result.bridge_endpoint) {
        throw new Error("TTL did not return a complete MT5 bridge connection. Refresh the connection list before retrying.");
      }
      setCreated(result);
      setNotice("MT5 connection created. Download its personalized MQL5 Expert Advisor and attach it to the already-authenticated MT5 terminal.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The MT5 connection could not be created.");
      setNotice("");
    } finally { setBusy(false); }
  }

  async function downloadEA() {
    if (!created || busy) return;
    setBusy(true); setError(""); setNotice("Preparing your private TTLBridge.mq5 artifact…");
    try {
      await downloadDesktopBridge(workspaceId, created.id, created.bridge_download_url ?? undefined, "TTLBridge.mq5");
      setDownloaded(true);
      setNotice("Personalized MQL5 Expert Advisor download started. Install it in MetaTrader 5, allow the TTL HTTPS origin in WebRequest, then attach it to the chart.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The MT5 Expert Advisor could not be downloaded.");
      setNotice("");
    } finally { setBusy(false); }
  }

  async function verify() {
    if (!created || busy) return;
    setBusy(true); setError(""); setNotice("Waiting for the MT5 terminal heartbeat and checking account, server and environment binding…");
    try {
      const result = await verifyProviderConnection(workspaceId, created.id);
      if (!result?.verified) throw new Error("The terminal is reachable, but provider verification has not passed. Check the EA journal and account binding.");
      setNotice("MT5 provider verification passed. Evidence acquisition remains a separate operation.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "MT5 verification did not complete.");
      setNotice("");
    } finally { setBusy(false); }
  }

  async function synchronize() {
    if (!created || busy) return;
    setBusy(true); setError(""); setNotice("Running MT5 evidence acquisition through the canonical Desktop/UEA pipeline…");
    try {
      const result = await synchronizeProviderConnection(workspaceId, created.id);
      setNotice(result?.successful === true || result?.succeeded === true
        ? "MT5 synchronization completed successfully. Review the registered evidence and synchronization receipt."
        : "MT5 synchronization was submitted. Refresh the connection and inspect its synchronization receipt before treating it as accepted.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "MT5 evidence synchronization failed.");
      setNotice("");
    } finally { setBusy(false); }
  }

  let origin = "";
  try { origin = created?.bridge_endpoint ? new URL(created.bridge_endpoint).origin : ""; } catch { origin = ""; }

  return (
    <section className="space-y-4">
      <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-4 sm:p-5">
        <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-blue-800">Native MT5 Expert Advisor · no Windows Agent</p>
        <h2 className="mt-1 text-sm font-semibold text-slate-950">Connect your already-authenticated MetaTrader 5 terminal</h2>
        <p className="mt-2 text-xs leading-5 text-slate-700">
          TTL provisions a unique MQL5 Expert Advisor and a connection-scoped HTTPS credential. Broker authentication stays inside MT5. The EA reads terminal and account evidence only; it does not place, modify or close trades.
        </p>
      </div>
      {error ? <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">{error}</div> : null}
      {notice ? <div role="status" className="rounded-lg border border-blue-200 bg-blue-50 p-3 text-xs text-blue-900">{notice}</div> : null}
      {!created ? (
        <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
          <h3 className="text-sm font-semibold text-slate-950">Create MT5 Provider Connection</h3>
          <p className="mt-1 text-xs leading-5 text-slate-500">The pairing token is encrypted at rest and delivered only inside the personalized EA download. It is never returned in the browser response.</p>
          <button type="button" onClick={() => void createConnection()} disabled={busy || !connectionName.trim()} className="mt-4 inline-flex min-h-10 items-center rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">
            {busy ? "Creating…" : "Create MT5 connection"}
          </button>
        </div>
      ) : (
        <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
          <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-emerald-700">Provider Connection created</p>
          <h3 className="mt-1 text-sm font-semibold text-slate-950">{created.connection_name}</h3>
          <p className="mt-1 text-[10px] text-slate-500">{environment.toUpperCase()} · {created.status.replaceAll("_", " ")}</p>
          <button type="button" onClick={() => void downloadEA()} disabled={busy} className="mt-4 inline-flex min-h-10 items-center rounded-lg bg-emerald-700 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">
            {busy ? "Working…" : downloaded ? "Download EA again" : "Download personalized TTLBridge.mq5"}
          </button>
          <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <label htmlFor="mt5-webrequest-origin" className="text-[10px] font-semibold uppercase tracking-wide text-slate-600">MT5 WebRequest allowlist origin</label>
            <input id="mt5-webrequest-origin" readOnly value={origin} onFocus={(event) => event.currentTarget.select()} className="mt-2 min-h-10 w-full rounded-md border border-slate-200 bg-white px-3 py-2 font-mono text-[11px] text-slate-800" />
            <p className="mt-2 text-[10px] leading-4 text-slate-500">In MT5, open Tools → Options → Expert Advisors and allow WebRequest for this HTTPS origin. Attach the downloaded EA to a chart. The pairing secret is not displayed.</p>
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <button type="button" onClick={() => void verify()} disabled={busy} className="min-h-9 rounded-lg border border-slate-300 px-3 text-xs font-semibold text-slate-700 disabled:opacity-50">Verify terminal</button>
            <button type="button" onClick={() => void synchronize()} disabled={busy} className="min-h-9 rounded-lg bg-slate-950 px-3 text-xs font-semibold text-white disabled:opacity-50">Synchronize evidence</button>
          </div>
          <p className="mt-3 text-[10px] leading-4 text-slate-500">Verification confirms connectivity and terminal identity. Production acceptance requires a successful evidence synchronization and inspection of registered records, provenance, deduplication and workspace isolation.</p>
        </div>
      )}
    </section>
  );
}
