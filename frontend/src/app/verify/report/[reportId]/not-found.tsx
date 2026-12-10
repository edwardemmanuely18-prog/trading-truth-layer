export default function PublicReportNotFound() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100 px-5 py-12">
      <section className="w-full max-w-xl rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
          TTL · Public Report Registry
        </div>
        <h1 className="mt-3 text-2xl font-semibold text-slate-950">Report not found</h1>
        <p className="mt-3 text-sm leading-6 text-slate-600">
          This report reference is invalid, unpublished, revoked, or unavailable for public verification.
        </p>
      </section>
    </main>
  );
}
