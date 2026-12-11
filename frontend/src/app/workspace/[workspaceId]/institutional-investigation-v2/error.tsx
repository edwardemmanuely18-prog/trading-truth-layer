"use client";

export default function InvestigationCentreRouteError({ reset }: { reset: () => void }) {
  return (
    <main className="mx-auto max-w-3xl px-4 py-10 sm:px-6">
      <section role="alert" className="rounded-2xl border border-rose-200 bg-white p-6 shadow-sm">
        <h2 className="text-base font-semibold text-slate-950">The Investigation Centre could not render this view</h2>
        <p className="mt-2 text-sm leading-6 text-slate-600">The route encountered an unexpected rendering error. No authorization decision is implied by this error.</p>
        <button type="button" onClick={() => reset()} className="mt-4 rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white">Try again</button>
      </section>
    </main>
  );
}
