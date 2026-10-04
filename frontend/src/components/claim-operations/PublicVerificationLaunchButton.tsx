"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

type Props = {
  certificateId: string;
  variant?: "toolbar" | "certificate";
};

export default function PublicVerificationLaunchButton({
  certificateId,
  variant = "toolbar",
}: Props) {
  const router = useRouter();
  const [opening, setOpening] = useState(false);

  const path = `/verify/claim/${encodeURIComponent(certificateId)}`;

  const handleClick = () => {
    if (opening) return;
    setOpening(true);

    // Yield one frame so the operator can see the acknowledgement before
    // Next.js starts the route transition.
    requestAnimationFrame(() => {
      router.push(path);
    });
  };

  const classes =
    variant === "certificate"
      ? "inline-flex items-center justify-center rounded-xl bg-emerald-700 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-800 disabled:cursor-wait disabled:opacity-80"
      : "rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-2.5 text-sm font-semibold text-emerald-900 transition hover:bg-emerald-100 disabled:cursor-wait disabled:opacity-80";

  return (
    <button
      type="button"
      onClick={handleClick}
      disabled={opening}
      aria-busy={opening}
      className={classes}
    >
      {opening ? "Opening Public Verification…" : variant === "certificate" ? "Open Public Verification" : "Public Verification"}
    </button>
  );
}
