import { LoaderCircle, ShieldCheck } from "lucide-react";

export default function InstitutionalProfileLoading() {
  return (
    <main className="min-h-[60vh] bg-slate-50 px-4 py-8 sm:px-6" aria-live="polite" aria-busy="true">
      <div className="mx-auto w-full max-w-[1600px] space-y-5">
        <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">
          <ShieldCheck className="h-4 w-4" /> Public Trust Layer / Institutional Intelligence Profile
        </div>
        <section className="overflow-hidden rounded-2xl bg-gradient-to-br from-slate-950 via-blue-950 to-[#063b70] p-6 text-white shadow-md sm:p-8">
          <div className="flex items-center gap-3 text-sm font-semibold">
            <LoaderCircle className="h-5 w-5 animate-spin text-cyan-300" />
            Opening institutional profile...
          </div>
          <div className="mt-5 h-8 w-2/3 animate-pulse rounded-lg bg-white/15" />
          <div className="mt-3 h-4 w-1/2 animate-pulse rounded bg-white/10" />
        </section>
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 8 }).map((_, index) => (
            <div key={index} className="h-28 animate-pulse rounded-xl border border-slate-200 bg-white" />
          ))}
        </div>
      </div>
    </main>
  );
}
