"use client";

import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { ArrowUpRight } from "lucide-react";

type Props = {
  /** Existing Claim Operations callers may continue supplying the certificate. */
  certificateId?: string;
  /** PTL directory supplies the authoritative verification_path from its API. */
  href?: string | null;
  variant?: "toolbar" | "certificate" | "canonical";
};

type LaunchState = "idle" | "opening" | "failed";

function resolveVerificationPath(href?: string | null, certificateId?: string): string | null {
  const candidate = href?.trim() || (certificateId?.trim()
    ? `/verify/claim/${encodeURIComponent(certificateId.trim())}`
    : "");
  if (!candidate || !/^\/verify\/claim\/[^/?#]+$/.test(candidate)) return null;
  if (candidate.startsWith("//") || candidate.includes("\\") || /[\r\n]/.test(candidate)) return null;
  return candidate;
}

export default function PublicVerificationLaunchButton({
  certificateId,
  href,
  variant = "toolbar",
}: Props) {
  const router = useRouter();
  const [state, setState] = useState<LaunchState>("idle");
  const statusId = useId();
  const path = resolveVerificationPath(href, certificateId);

  const handleClick = () => {
    if (state === "opening") return;
    if (!path) {
      setState("failed");
      return;
    }
    setState("opening");

    // Allow one paint so the immediate acknowledgement is visible and
    // announced before the route transition begins.
    window.requestAnimationFrame(() => {
      window.setTimeout(() => {
        try {
          router.push(path);
        } catch {
          setState("failed");
        }
      }, 180);
    });
  };

  const classes = variant === "certificate"
    ? "inline-flex items-center justify-center gap-2 rounded-xl bg-emerald-700 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-800 disabled:cursor-wait disabled:opacity-80"
    : variant === "canonical"
      ? "inline-flex shrink-0 items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 transition hover:bg-slate-100 disabled:cursor-wait disabled:opacity-70"
      : "inline-flex items-center justify-center gap-2 rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-2.5 text-sm font-semibold text-emerald-900 transition hover:bg-emerald-100 disabled:cursor-wait disabled:opacity-80";

  const idleLabel = variant === "canonical"
    ? "Open canonical verification"
    : variant === "certificate"
      ? "Open Public Verification"
      : "Public Verification";

  const statusMessage = !path
    ? "Canonical verification route unavailable."
    : state === "opening"
      ? "Opening the canonical TVS verification record in this tab…"
      : state === "failed"
        ? "The verification route could not be opened. Check the link and try again."
        : "";

  return (
    <span className="inline-flex flex-col items-start gap-1">
      <button
        type="button"
        onClick={handleClick}
        disabled={state === "opening" || !path}
        aria-busy={state === "opening"}
        aria-describedby={statusMessage ? statusId : undefined}
        className={classes}
      >
        {state === "opening"
          ? "Opening canonical verification…"
          : state === "failed"
            ? "Retry canonical verification"
            : idleLabel}
        {state !== "opening" ? <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" /> : null}
      </button>
      <span
        id={statusId}
        role="status"
        aria-live="polite"
        className={state === "failed" || !path ? "text-[11px] text-rose-700" : "text-[11px] text-slate-600"}
      >
        {statusMessage}
      </span>
    </span>
  );
}
