"use client";

import Link from "next/link";
import { useState } from "react";
import DesktopAgentConnectionBindingStep from "@/components/provider-connections/DesktopAgentConnectionBindingStep";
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

export default function MT5EnrollmentDesktopPanel({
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
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");
  const [originCopyState, setOriginCopyState] = useState<"idle" | "copied" | "failed">("idle");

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
      setError("Enter a connection name before creating the MetaTrader 5 connection.");
      return;
    }
    if (environment !== "demo" && environment !== "live") {
      setError("Choose either Demo or Live before creating the MetaTrader 5 connection.");
      return;
    }
    if (!Array.isArray(evidenceCategories) || evidenceCategories.length === 0) {
      setError("Select at least one evidence category before creating the connection.");
      return;
    }

    setCreating(true);
    setNotice("Creating the workspace-scoped MT5 connection and generating its private pairing credential…");
    try {
      const result = await createDesktopConnection(workspaceId, {
        provider: "MetaTrader 5",
        connection_name: normalizedName,
        environment,
        synchronization_profile: synchronizationProfile,
        evidence_categories: [...new Set(evidenceCategories)],
        credentials: {},
      });

      if (!result?.id) {
        throw new Error("TTL did not return a valid Provider Connection ID.");
      }
      if (
        !result.bridge_required ||
        !(result.bridge_pairing_state === "pending" || result.bridge_pairing_state === "paired") ||
        !result.bridge_download_url ||
        !result.bridge_endpoint
      ) {
        throw new Error(
          "TTL did not return a usable connection-scoped MT5 bridge artifact. Open the saved connection and contact support before changing or recreating its pairing.",
        );
      }

      setCreated(result);
      setNotice(
        result.bridge_pairing_state === "paired"
          ? "Existing MT5 Provider Connection found and reused. Its pairing identity is preserved. Download the latest personalized Expert Advisor only if you need to replace the installed file."
          : "MT5 Provider Connection created. Download its personalized Expert Advisor and install it in your authenticated MT5 terminal.",
      );
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The MT5 Provider Connection could not be created.");
      setNotice("");
    } finally {
      setCreating(false);
    }
  }

  async function copyBridgeUrl() {
    const bridgeUrl = created?.bridge_endpoint?.trim();
    if (!bridgeUrl) {
      setCopyState("failed");
      setError("TTL did not return the public MT5 BridgeURL. Reopen the saved connection or contact support before configuring WebRequest.");
      return;
    }
    try {
      await navigator.clipboard.writeText(bridgeUrl);
      setCopyState("copied");
      setError("");
    } catch {
      setCopyState("failed");
      setError("Clipboard access was unavailable. Select and copy the BridgeURL from the read-only field below.");
    }
  }

  async function copyWebRequestOrigin() {
    const bridgeUrl = created?.bridge_endpoint?.trim();
    if (!bridgeUrl) {
      setOriginCopyState("failed");
      setError("TTL did not return the public MT5 BridgeURL.");
      return;
    }
    try {
      const origin = new URL(bridgeUrl).origin;
      await navigator.clipboard.writeText(origin);
      setOriginCopyState("copied");
      setError("");
    } catch {
      setOriginCopyState("failed");
      setError("Could not copy the WebRequest origin. Select the origin from the read-only field below.");
    }
  }

  async function downloadBridge() {
    if (!created || downloading) return;
    setError("");
    setNotice("Preparing the personalized TTLBridge.mq5 artifact…");
    setDownloading(true);
    try {
      await downloadDesktopBridge(
        workspaceId,
        created.id,
        created.bridge_download_url ?? undefined,
        "TTLBridge.mq5",
      );
      setDownloaded(true);
      setNotice("Personalized MT5 Expert Advisor download started. Install and attach it to the matching authenticated MT5 terminal.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The MT5 Expert Advisor could not be downloaded.");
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
        <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-blue-800">Native MT5 bridge</p>
        <h2 className="mt-1 text-sm font-semibold text-slate-950">Use your already-authenticated MetaTrader 5 terminal</h2>
        <p className="mt-2 text-xs leading-5 text-slate-700">
          TTL creates a unique, connection-scoped Expert Advisor. Broker login, password and trading session remain entirely inside MT5.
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
          <h3 className="text-sm font-semibold text-slate-950">Create MT5 Provider Connection</h3>
          <p className="mt-1 text-xs leading-5 text-slate-500">
            This creates the durable connection and generates its one-time, connection-scoped MT5 bridge credential. The credential is embedded in the personalized MQL5 download and is not returned in the browser response.
          </p>
          <button
            type="button"
            onClick={() => void createConnection()}
            disabled={creating}
            className="mt-4 inline-flex min-h-10 items-center justify-center rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {creating ? "Creating connection…" : "Create MT5 connection"}
          </button>
        </div>
      ) : (
        <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-emerald-700">
                {created.bridge_pairing_state === "paired" ? "Existing connection reused" : "Connection created"}
              </p>
              <h3 className="mt-1 text-sm font-semibold text-slate-950">{created.connection_name}</h3>
              <p className="mt-1 text-[10px] text-slate-500">{environment.toUpperCase()} · {created.status.replaceAll("_", " ")}</p>
            </div>
            {created.bridge_pairing_state === "paired" ? (
              <span className="rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[9px] font-bold uppercase text-emerald-800">
                Bridge paired
              </span>
            ) : (
              <span className="rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1 text-[9px] font-bold uppercase text-amber-800">
                Bridge pairing pending
              </span>
            )}
          </div>

          <button
            type="button"
            onClick={() => void downloadBridge()}
            disabled={downloading}
            className="mt-4 inline-flex min-h-10 items-center justify-center rounded-lg bg-emerald-700 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {downloading ? "Preparing download…" : downloaded ? "Download EA again" : "Download personalized TTLBridge.mq5"}
          </button>

          {created.bridge_endpoint ? (
            <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label htmlFor="mt5-bridge-url" className="text-[10px] font-semibold uppercase tracking-wide text-slate-600">
                  EA BridgeURL · public HTTPS endpoint
                </label>
                <button
                  type="button"
                  onClick={() => void copyBridgeUrl()}
                  className="inline-flex min-h-8 items-center justify-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 text-[10px] font-semibold text-slate-700 hover:bg-slate-100"
                >
                  {copyState === "copied" ? "Copied" : "Copy BridgeURL"}
                </button>
              </div>
              <input
                id="mt5-bridge-url"
                type="text"
                readOnly
                spellCheck={false}
                value={created.bridge_endpoint}
                onFocus={(event) => event.currentTarget.select()}
                className="mt-2 min-h-10 w-full rounded-md border border-slate-200 bg-white px-3 py-2 font-mono text-[11px] text-slate-800"
                aria-describedby="mt5-bridge-url-help"
              />
              <p id="mt5-bridge-url-help" className="mt-2 text-[10px] leading-4 text-slate-500">
                This full endpoint is already embedded in your personalized EA. The private pairing token is not displayed here.
              </p>
              {copyState === "copied" ? (
                <p className="mt-1 text-[10px] font-medium text-emerald-700" role="status">BridgeURL copied to clipboard.</p>
              ) : null}
              {(() => {
                let origin = "";
                try {
                  origin = new URL(created.bridge_endpoint as string).origin;
                } catch {
                  origin = "";
                }
                return origin ? (
                  <div className="mt-3 border-t border-slate-200 pt-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <label htmlFor="mt5-webrequest-origin" className="text-[10px] font-semibold uppercase tracking-wide text-slate-600">
                        MT5 WebRequest allowlist origin
                      </label>
                      <button
                        type="button"
                        onClick={() => void copyWebRequestOrigin()}
                        className="inline-flex min-h-8 items-center justify-center rounded-md border border-slate-300 bg-white px-3 text-[10px] font-semibold text-slate-700 hover:bg-slate-100"
                      >
                        {originCopyState === "copied" ? "Copied" : "Copy allowlist origin"}
                      </button>
                    </div>
                    <input
                      id="mt5-webrequest-origin"
                      type="text"
                      readOnly
                      spellCheck={false}
                      value={origin}
                      onFocus={(event) => event.currentTarget.select()}
                      className="mt-2 min-h-10 w-full rounded-md border border-slate-200 bg-white px-3 py-2 font-mono text-[11px] text-slate-800"
                    />
                    {originCopyState === "copied" ? (
                      <p className="mt-1 text-[10px] font-medium text-emerald-700" role="status">WebRequest origin copied. Paste this into MT5&apos;s Allow WebRequest list.</p>
                    ) : null}
                  </div>
                ) : null;
              })()}
            </div>
          ) : (
            <p className="mt-3 text-[10px] text-amber-700" role="status">
              The public MT5 BridgeURL was not returned. Reopen this connection or contact support before configuring WebRequest.
            </p>
          )}

          <Link href={connectionHref} className="ml-3 inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-300 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">
            Open saved connection
          </Link>
          <p className="mt-3 break-all font-mono text-[9px] text-slate-400">Connection ID: {created.id}</p>
        </div>
      )}

      <DesktopAgentConnectionBindingStep
        workspaceId={workspaceId}
        provider="MetaTrader 5"
        connectionId={created?.id ?? null}
      />

      <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
        <h3 className="text-sm font-semibold text-slate-950">Install and pair the MT5 Expert Advisor</h3>
        <ol className="mt-3 list-decimal space-y-2 pl-5 text-xs leading-5 text-slate-700">
          <li>Download the personalized <strong>TTLBridge.mq5</strong> for this connection.</li>
          <li>Open MetaEditor, compile the EA, and place it under <strong>MQL5/Experts</strong>.</li>
          <li>In MT5, open <strong>Tools → Options → Expert Advisors → Allow WebRequest</strong> and add the HTTPS origin shown in the EA&apos;s <strong>BridgeURL</strong> input.</li>
          <li>Attach the EA to a chart in the already-authenticated terminal and leave MT5 running.</li>
          <li>Return to the saved Provider Connection and select <strong>Verify</strong>. After verification passes, request synchronization.</li>
        </ol>
        <p className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-[10px] leading-4 text-slate-500">
          Detection of MT5 or an HTTP health response is not proof of terminal pairing. TTL will only mark the connection verified after the personalized EA authenticates and the provider session checks pass.
        </p>
      </div>
    </section>
  );
}
