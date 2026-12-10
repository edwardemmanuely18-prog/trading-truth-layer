export default function IEANMetricCard({ label, value, descriptor }: { label: string; value: string | number; descriptor: string }) {
  return <section className="rounded-2xl border border-slate-200 bg-white px-5 py-4 shadow-sm"><div className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">{label}</div><div className="mt-2 text-2xl font-semibold tracking-[-0.03em] text-slate-950">{value}</div><div className="mt-1 text-[11px] leading-5 text-slate-500">{descriptor}</div></section>;
}
