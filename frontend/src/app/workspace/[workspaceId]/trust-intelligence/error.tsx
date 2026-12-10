"use client";

export default function TrustIntelligenceError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="mx-auto w-full max-w-[1680px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6">
        <div className="text-sm font-semibold text-rose-950">Trust Intelligence surface error</div>
        <p className="mt-2 text-sm leading-6 text-rose-800">{error.message || "The institutional Trust Intelligence surface encountered an unexpected error."}</p>
        <button type="button" onClick={reset} className="mt-4 rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800">
          Retry
        </button>
      </div>
    </div>
  );
}
