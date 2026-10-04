const POSITIVE = new Set(["ACTIVE", "PASSED", "ASSURED", "REGISTERED", "ACCEPTED", "CAPACITY_CONFIRMED", "STRONG"]);
const NEGATIVE = new Set(["FAILED", "ASSURANCE_FAILED", "OUT_OF_SCOPE", "REVOKED", "EXPIRED", "DECLINED", "CANCELLED", "DISABLED", "SUSPENDED", "WITHDRAWN"]);
const ATTENTION = new Set(["AUTHORIZED", "ISSUED", "SUBMITTED", "PRESERVED", "CANONICALIZATION_PENDING", "READY_FOR_CANONICALIZATION", "STARTED", "NOT_ASSESSED", "UNVERIFIED", "CONTACT_CONFIRMED", "ORGANIZATION_ASSOCIATED"]);

export default function IEANStatusBadge({ value, compact = false }: { value: unknown; compact?: boolean }) {
  const status = String(value ?? "UNKNOWN").trim().toUpperCase() || "UNKNOWN";
  const tone = POSITIVE.has(status) ? "border-emerald-200 bg-emerald-50 text-emerald-700" : NEGATIVE.has(status) ? "border-rose-200 bg-rose-50 text-rose-700" : ATTENTION.has(status) ? "border-amber-200 bg-amber-50 text-amber-700" : "border-slate-200 bg-slate-50 text-slate-600";
  return <span className={`inline-flex items-center gap-1.5 rounded-full border font-bold uppercase tracking-[0.11em] ${compact ? "px-2 py-1 text-[8px]" : "px-2.5 py-1.5 text-[9px]"} ${tone}`}><span className="h-1.5 w-1.5 rounded-full bg-current opacity-70" />{status.replaceAll("_", " ")}</span>;
}
