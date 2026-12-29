"use client";

import { FormEvent, useEffect, useState } from "react";
import { AlertCircle, Download, FileCheck2, LoaderCircle, ShieldCheck } from "lucide-react";

type DownloadStatus = "idle" | "loading" | "success" | "error";

function getDownloadFilename(disposition: string | null): string {
  if (!disposition) return "recipient-authorized-ptl-artifact";
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  const quoted = disposition.match(/filename="?([^";]+)"?/i);
  const candidate = encoded?.[1]
    ? decodeURIComponent(encoded[1])
    : quoted?.[1] || "recipient-authorized-ptl-artifact";
  const safe = candidate
    .replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_")
    .replace(/^\.+/, "")
    .slice(0, 180);
  return safe || "recipient-authorized-ptl-artifact";
}

function failureMessage(status: number): string {
  if (status === 404) {
    return "The credentials could not be accepted. They may be incorrect, expired, revoked or already redeemed. Ask the issuer to review the grant. The entered values remain available in this page because no successful redemption was confirmed.";
  }
  if (status === 409) {
    return "The credentials were accepted, but the report or recipient authorization no longer satisfies the required publication checks. The failed download transaction was rolled back; contact the issuer to review the grant.";
  }
  if (status === 429) {
    return "Too many download attempts were made. Wait before trying again or contact the issuer.";
  }
  if (status === 503) {
    return "The credentials may be valid, but AIV2 or private-file retrieval could not be completed safely. The failed transaction was rolled back, so do not repeatedly retry; contact the issuer to inspect the grant.";
  }
  return "The file could not be downloaded. Contact the issuer and quote the time of this attempt.";
}

export default function PTLRecipientFileDownloadClient() {
  const [recipientFileToken, setRecipientFileToken] = useState("");
  const [recipientReference, setRecipientReference] = useState("");
  const [status, setStatus] = useState<DownloadStatus>("idle");
  const [message, setMessage] = useState(
    "Enter the one-time file token and the exact recipient reference supplied by the issuer."
  );

  useEffect(() => {
    if (typeof window === "undefined" || !window.opener) return;
    const params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    const nonce = params.get("ptl_handoff");
    if (!nonce || !/^[a-f0-9]{32}$/.test(nonce)) return;

    const opener = window.opener;
    let received = false;
    // Remove the non-secret handshake nonce from the address/history immediately.
    window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);

    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin || event.source !== opener || !event.data || received) return;
      const data = event.data as {
        type?: unknown;
        nonce?: unknown;
        recipient_file_token?: unknown;
        recipient_reference?: unknown;
      };
      if (data.type !== "TTL_PTL_RECIPIENT_FILE_HANDOFF" || data.nonce !== nonce) return;

      const token = typeof data.recipient_file_token === "string" ? data.recipient_file_token : "";
      const reference = typeof data.recipient_reference === "string" ? data.recipient_reference.trim().toUpperCase() : "";
      if (!/^[A-Za-z0-9_-]{40,256}$/.test(token) || !/^PTLR-[A-F0-9]{24}$/.test(reference)) {
        opener.postMessage({ type: "TTL_PTL_RECIPIENT_FILE_HANDOFF_REJECTED", nonce }, window.location.origin);
        return;
      }

      received = true;
      setRecipientFileToken(token);
      setRecipientReference(reference);
      setStatus("idle");
      setMessage("Credentials received through a verified same-origin handoff. Confirm the recipient details, then click Download authorized file.");
      opener.postMessage({ type: "TTL_PTL_RECIPIENT_FILE_HANDOFF_ACCEPTED", nonce }, window.location.origin);
      window.removeEventListener("message", onMessage);
      window.opener = null;
    };

    window.addEventListener("message", onMessage);
    opener.postMessage({ type: "TTL_PTL_RECIPIENT_FILE_HANDOFF_READY", nonce }, window.location.origin);
    const timeoutId = window.setTimeout(() => window.removeEventListener("message", onMessage), 20_000);
    return () => {
      window.clearTimeout(timeoutId);
      window.removeEventListener("message", onMessage);
    };
  }, []);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (status === "loading") return;

    const token = recipientFileToken.trim();
    const reference = recipientReference.trim().toUpperCase();
    if (!token || !reference) {
      setStatus("error");
      setMessage("Both the recipient file token and recipient reference are required.");
      return;
    }

    // Keep the credentials in component memory until the outcome is known.
    // They remain out of URLs, cookies and persistent browser storage.
    setStatus("loading");
    setMessage("Validating recipient credentials and retrieving the authorized file…");

    try {
      const response = await fetch("/api/public-trust-layer/recipient-file", {
        method: "GET",
        cache: "no-store",
        credentials: "same-origin",
        redirect: "error",
        referrerPolicy: "no-referrer",
        headers: {
          "X-PTL-Recipient-File-Token": token,
          "X-PTL-Recipient-Reference": reference,
          "Accept": "application/pdf, application/zip, application/octet-stream",
        },
      });

      if (!response.ok) {
        setStatus("error");
        setMessage(
          response.status === 404
            ? `${failureMessage(response.status)} The fields remain populated in this page so the issuer can verify the exact issued credential; no successful redemption was recorded.`
            : failureMessage(response.status),
        );
        return;
      }

      const file = await response.blob();
      if (!file.size) {
        setRecipientFileToken("");
        setRecipientReference("");
        setStatus("error");
        setMessage("The authorized file response was empty. The credentials have been cleared because the server may have completed redemption. Contact the issuer before requesting another grant.");
        return;
      }

      const filename = getDownloadFilename(response.headers.get("Content-Disposition"));
      const objectUrl = URL.createObjectURL(file);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = filename;
      anchor.rel = "noopener";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);

      setRecipientFileToken("");
      setRecipientReference("");
      setStatus("success");
      setMessage("The authorized file was returned and the one-time grant was redeemed. The credential fields have been cleared.");
    } catch {
      setRecipientFileToken("");
      setRecipientReference("");
      setStatus("error");
      setMessage("The browser could not confirm the download response. The credentials have been cleared because the one-time grant may have been redeemed. Contact the issuer to check the access register.");
    }
  }

  return (
    <main className="min-h-screen bg-slate-50 px-4 py-10 text-slate-950">
      <section className="mx-auto w-full max-w-2xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
          <ShieldCheck className="h-4 w-4" />
          Public Trust Layer · Recipient access
        </div>
        <h1 className="mt-3 text-2xl font-semibold tracking-tight">Download an authorized report</h1>
        <p className="mt-3 text-sm leading-6 text-slate-600">
          This page retrieves only the exact private artifact authorized for your registered recipient identity. Your credentials are submitted in request headers and are not added to the page address.
        </p>

        <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs leading-5 text-slate-600">
          <div className="flex items-center gap-2 font-semibold text-slate-800">
            <FileCheck2 className="h-4 w-4" />
            One-time, recipient-bound access
          </div>
          <p className="mt-2">
            The issuer must provide both values through the agreed secure channel. The grant is time-limited, bound to one exact artifact version and can be redeemed only once.
          </p>
        </div>

        <form className="mt-6 space-y-4" onSubmit={submit} autoComplete="off">
          <div>
            <label htmlFor="ptl-recipient-file-token" className="block text-xs font-semibold text-slate-700">
              One-time recipient file token
            </label>
            <input
              id="ptl-recipient-file-token"
              name="ptl-recipient-file-token"
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={recipientFileToken}
              onChange={(event) => setRecipientFileToken(event.target.value)}
              disabled={status === "loading"}
              className="mt-2 h-11 w-full rounded-lg border border-slate-300 bg-white px-3 font-mono text-xs text-slate-900 outline-none focus:border-slate-600 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100"
              placeholder="Paste the one-time token"
              required
            />
          </div>

          <div>
            <label htmlFor="ptl-recipient-reference" className="block text-xs font-semibold text-slate-700">
              Registered recipient reference
            </label>
            <input
              id="ptl-recipient-reference"
              name="ptl-recipient-reference"
              type="text"
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              value={recipientReference}
              onChange={(event) => setRecipientReference(event.target.value.toUpperCase())}
              disabled={status === "loading"}
              className="mt-2 h-11 w-full rounded-lg border border-slate-300 bg-white px-3 font-mono text-xs text-slate-900 outline-none focus:border-slate-600 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100"
              placeholder="PTLR-…"
              required
            />
          </div>

          <button
            type="submit"
            disabled={status === "loading" || !recipientFileToken.trim() || !recipientReference.trim()}
            className="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-lg bg-slate-950 px-4 py-3 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {status === "loading" ? (
              <><LoaderCircle className="h-4 w-4 animate-spin" /> Validating and downloading…</>
            ) : (
              <><Download className="h-4 w-4" /> Download authorized file</>
            )}
          </button>
        </form>

        <div
          role={status === "error" ? "alert" : "status"}
          aria-live="polite"
          className={`mt-5 flex items-start gap-2 rounded-xl border p-3 text-xs leading-5 ${
            status === "error"
              ? "border-rose-200 bg-rose-50 text-rose-900"
              : status === "success"
                ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                : "border-slate-200 bg-slate-50 text-slate-700"
          }`}
        >
          {status === "error" ? <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> : status === "success" ? <FileCheck2 className="mt-0.5 h-4 w-4 shrink-0" /> : <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />}
          <span>{message}</span>
        </div>

        <p className="mt-5 text-[10px] leading-5 text-slate-500">
          For your security, do not forward the token or enter it on any other website. This page does not store the submitted credentials in browser storage.
        </p>
      </section>
    </main>
  );
}
