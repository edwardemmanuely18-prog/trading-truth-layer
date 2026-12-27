"use client";

import Link from "next/link";
import { useState } from "react";
import {
  createDesktopConnection,
  downloadDesktopBridge,
  type DesktopConnectionCreateResponse,
} from "@/lib/api";

type Props = {
  workspaceId: number;
  connectionName: string;
  environment: "demo" | "live";
  synchronizationProfile: string;
  evidenceCategories: string[];
};

export default function MT4EnrollmentDesktopPanel({
  workspaceId,
  connectionName,
  environment,
  synchronizationProfile,
  evidenceCategories,
}: Props) {
  const [created, setCreated] = useState<DesktopConnectionCreateResponse | null>(null);
  const [creating, setCreating] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [downloaded, setDownloaded] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function createConnection() {
    if (creating || created) return;
    setError("");
    setNotice("");

    const normalizedName = connectionName.trim();
    if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
      setError("The current workspace could not be resolved. Refresh the page and try again.");
      return;
    }
    if (!normalizedName) {
      setError("Enter a connection name before creating the MetaTrader 4 connection.");
      return;
    }
    if (!["demo", "live"].includes(environment)) {
      setError("Choose either Demo or Live before creating the MetaTrader 4 connection.");
      return;
    }
    if (!Array.isArray(evidenceCategories) || evidenceCategories.length === 0) {
      setError("Select at least one evidence category before creating the connection.");
      return;
    }

    setCreating(true);
    setNotice("Creating the workspace-scoped MT4 connection and generating its private pairing credential…");
    try {
      const result = await createDesktopConnection(workspaceId, {
        provider: "MetaTrader 4",
        connection_name: normalizedName,
        environment,
        synchronization_profile: synchronizationProfile,
        evidence_categories: [...new Set(evidenceCategories)],
        credentials: {},
      });

      if (!result?.id) {
        throw new Error("TTL did not return a valid Provider Connection ID.");
      }
      if (!result.bridge_required || result.bridge_pairing_state !== "pending" || !result.bridge_download_url) {
        throw new Error(
          "The connection was created, but TTL did not return the expected pending MT4 bridge artifact. Open the saved connection and contact support before attempting verification.",
        );
      }

      setCreated(result);
      setNotice("MT4 Provider Connection created. Download its personalized Expert Advisor and install it in your authenticated MT4 terminal.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The MT4 Provider Connection could not be created.");
      setNotice("");
    } finally {
      setCreating(false);
    }
  }

  async function downloadBridge() {
    if (!created || downloading) return;
    setError("");
    setNotice("Preparing the personalized TTLBridge.mq4 artifact…");
    setDownloading(true);
    try {
      await downloadDesktopBridge(workspaceId, created.id, created.bridge_download_url ?? undefined);
      setDownloaded(true);
      setNotice("Personalized MT4 Expert Advisor download started. Install and attach it to the matching authenticated MT4 terminal.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The MT4 Expert Advisor could not be downloaded.");
      setNotice("");
    } finally {
      setDownloading(false);
    }
  }

  const connectionHref = created
    ? "/workspace/" + encodeURIComponent(String(workspaceId)) + "/provider-connections/" + encodeURIComponent(created.id)
    : "";

  return (
    <section className="space-y-4">
      <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-4 sm:p-5">
        <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-blue-800">Native MT4 bridge · no Windows Agent</p>
        <h2 className="mt-1 text-sm font-semibold text-slate-950">Use your already-authenticated MetaTrader 4 terminal</h2>
        <p className="mt-2 text-xs leading-5 text-slate-700">
          TTL creates a unique, connection-scoped Expert Advisor. Broker login, password and trading session remain entirely inside MT4. No TTL Windows Agent pairing or broker credential entry is involved.
        </p>
      </div>

      {error ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs leading-5 text-rose-900" role="alert">
          {error}
        </div>
      ) : null}
      {notice ? (
        <div className="rounded-lg border border-blue-200 bg-blue-50 p-3 text-xs leading-5 text-blue-900" role="status">
          {notice}
        </div>
      ) : null}

      {!created ? (
        <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
          <h3 className="text-sm font-semibold text-slate-950">Create MT4 Provider Connection</h3>
          <p className="mt-1 text-xs leading-5 text-slate-500">
            This creates the durable connection and generates its one-time, connection-specific EA pairing credential. The credential is embedded in the download and is not returned in the browser response.
          </p>
          <button
            type="button"
            onClick={() => void createConnection()}
            disabled={creating}
            className="mt-4 inline-flex min-h-10 items-center justify-center rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {creating ? "Creating connection…" : "Create MT4 connection"}
          </button>
        </div>
      ) : (
        <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-emerald-700">Connection created</p>
              <h3 className="mt-1 text-sm font-semibold text-slate-950">{created.connection_name}</h3>
              <p className="mt-1 text-[10px] text-slate-500">{created.environment.toUpperCase()} · {created.status.replaceAll("_", " ")}</p>
            </div>
            <span className="rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1 text-[9px] font-bold uppercase text-amber-800">
              Bridge pairing pending
            </span>
          </div>
          <button
            type="button"
            onClick={() => void downloadBridge()}
            disabled={downloading}
            className="mt-4 inline-flex min-h-10 items-center justify-center rounded-lg bg-emerald-700 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {downloading ? "Preparing download…" : downloaded ? "Download EA again" : "Download personalized TTLBridge.mq4"}
          </button>
          <Link href={connectionHref} className="ml-3 inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-300 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">
            Open saved connection
          </Link>
          <p className="mt-3 break-all font-mono text-[9px] text-slate-400">Connection ID: {created.id}</p>
        </div>
      )}

      <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
        <h3 className="text-sm font-semibold text-slate-950">Install and pair the MT4 Expert Advisor</h3>
        <ol className="mt-3 list-decimal space-y-2 pl-5 text-xs leading-5 text-slate-700">
          <li>Download the personalized <strong>TTLBridge.mq4</strong> for this connection.</li>
          <li>Open MetaEditor, compile the EA, and place it under <strong>MQL4/Experts</strong>.</li>
          <li>In MT4, open <strong>Tools → Options → Expert Advisors → Allow WebRequest</strong> and add the HTTPS origin shown in the EA's <strong>BridgeURL</strong> input.</li>
          <li>Attach the EA to a chart in the already-authenticated terminal and leave MT4 running.</li>
          <li>Return to the saved Provider Connection and select <strong>Verify</strong>. After verification passes, request synchronization.</li>
        </ol>
        <p className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-[10px] leading-4 text-slate-500">
          Detection of MT4 or an HTTP health response is not proof of terminal pairing. TTL will only mark the connection verified after the personalized EA authenticates and the provider session checks pass.
        </p>
      </div>
    </section>
  );
}
