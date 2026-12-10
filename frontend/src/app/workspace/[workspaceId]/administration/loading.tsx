export default function AdministrationIEANLoading() {
  return (
    <main className="min-h-screen bg-slate-50 text-slate-950">
      <div className="mx-auto w-full max-w-[1540px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
        <div className="overflow-hidden rounded-[28px] border border-slate-200 bg-white shadow-sm">
          <div className="animate-pulse px-6 py-8 sm:px-8">
            <div className="h-2.5 w-40 rounded bg-slate-200" />
            <div className="mt-4 h-8 max-w-xl rounded bg-slate-200" />
            <div className="mt-3 h-4 max-w-3xl rounded bg-slate-100" />
            <div className="mt-6 flex gap-2">
              <div className="h-9 w-28 rounded-xl bg-slate-100" />
              <div className="h-9 w-28 rounded-xl bg-slate-100" />
              <div className="h-9 w-36 rounded-xl bg-slate-100" />
            </div>
          </div>
        </div>
        <div className="mt-6 grid gap-4 md:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <div key={index} className="h-28 animate-pulse rounded-2xl border border-slate-200 bg-white" />
          ))}
        </div>
        <div className="mt-6 h-72 animate-pulse rounded-[24px] border border-slate-200 bg-white" />
      </div>
    </main>
  );
}
