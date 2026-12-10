export default function IEANExternalLoading() {
  return (
    <main className="min-h-screen bg-slate-50 px-4 py-10">
      <div className="mx-auto max-w-5xl overflow-hidden rounded-[30px] border border-slate-200 bg-white shadow-[0_24px_70px_rgba(15,23,42,0.08)]">
        <div className="animate-pulse bg-slate-950 px-6 py-8 sm:px-8">
          <div className="h-2.5 w-40 rounded bg-slate-700" />
          <div className="mt-4 h-8 max-w-xl rounded bg-slate-700" />
          <div className="mt-3 h-4 max-w-3xl rounded bg-slate-800" />
        </div>
        <div className="space-y-4 px-6 py-7 sm:px-8">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {Array.from({ length: 4 }).map((_, index) => (
              <div key={index} className="h-20 animate-pulse rounded-xl bg-slate-100" />
            ))}
          </div>
          <div className="h-32 animate-pulse rounded-2xl bg-slate-100" />
          <div className="h-64 animate-pulse rounded-2xl bg-slate-100" />
        </div>
      </div>
    </main>
  );
}
