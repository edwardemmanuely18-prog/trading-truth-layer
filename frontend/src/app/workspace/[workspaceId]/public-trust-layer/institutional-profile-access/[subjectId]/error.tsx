"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { AlertTriangle, ArrowLeft, RefreshCw, ShieldCheck } from "lucide-react";

export default function InstitutionalProfileError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  const accessHref = Number.isSafeInteger(workspaceId) && workspaceId > 0
    ? `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access`
    : "/workspaces/select";

  return (
    <main className="flex min-h-[60vh] items-center justify-center bg-slate-50 px-4 py-10" role="alert">
      <section className="w-full max-w-xl rounded-2xl border border-rose-200 bg-white p-6 shadow-sm sm:p-8">
        <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">
          <ShieldCheck className="h-4 w-4" /> Public Trust Layer / Institutional Intelligence Profile
        </div>
        <AlertTriangle className="mt-6 h-8 w-8 text-rose-600" />
        <h1 className="mt-3 text-xl font-semibold text-slate-950">Institutional profile could not be opened</h1>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          The profile presentation did not finish loading. No subject lifecycle, verification, approval or publication state was changed.
        </p>
        <div className="mt-6 flex flex-wrap gap-2">
          <button type="button" onClick={reset} className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-800">
            <RefreshCw className="h-3.5 w-3.5" /> Retry profile
          </button>
          <Link href={accessHref} className="inline-flex items-center gap-2 rounded-xl border border-slate-300 px-4 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Profile Access
          </Link>
        </div>
      </section>
    </main>
  );
}
