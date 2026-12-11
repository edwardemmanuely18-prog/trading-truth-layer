import { formatIISLabel } from "@/lib/institutional-investigation-v2-api";
import type { IISCaseRecord } from "@/lib/institutional-investigation-v2-api";

function statusTone(status: unknown): string {
  const value = String(status || "").toUpperCase();
  if (value.includes("CLOSED") || value.includes("APPROVED")) return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (value.includes("DECLINED") || value.includes("REJECTED") || value.includes("REVOKED")) return "border-rose-200 bg-rose-50 text-rose-800";
  if (value.includes("PENDING") || value.includes("TRIAGE") || value.includes("REVIEW") || value.includes("NOT_APPROVED")) return "border-amber-200 bg-amber-50 text-amber-800";
  return "border-slate-200 bg-slate-50 text-slate-700";
}

function asRecord(value: unknown): Record<string, unknown> {
  if (value && typeof value === "object" && !Array.isArray(value)) return value as Record<string, unknown>;
  if (typeof value === "string" && value.trim()) {
    try {
      const parsed: unknown = JSON.parse(value);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed as Record<string, unknown>;
    } catch {
      return {};
    }
  }
  return {};
}

function StatusMetric({ label, value }: { label: string; value: unknown }) {
  const shown = value === null || value === undefined || value === "" ? "Not recorded" : formatIISLabel(value);
  return (
    <div className="min-w-0 rounded-xl border border-slate-100 bg-slate-50 p-3">
      <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">{label}</div>
      <div className="mt-1 break-words text-sm font-semibold text-slate-800">{shown}</div>
    </div>
  );
}

export default function CaseStatusPanel({ record }: { record: IISCaseRecord }) {
  const status = record.status || "Not recorded";
  const metadata = asRecord(record.metadata_json ?? record.metadata);
  const authorityStatus = record.authority_status ?? metadata.formal_authority;
  const scopeApproval = metadata.approved_investigative_scope;
  const scopeStatus = typeof scopeApproval === "boolean"
    ? (scopeApproval ? "Approved" : "Not approved")
    : record.current_scope_version !== null && record.current_scope_version !== undefined
      ? `Version ${String(record.current_scope_version)} recorded`
      : "Not recorded";

  return (
    <section aria-label="Case governance status" className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Case lifecycle</div>
          <div className="mt-1 text-lg font-semibold text-slate-950">{formatIISLabel(status)}</div>
        </div>
        <span className={`inline-flex items-center rounded-lg border px-3 py-1.5 text-xs font-semibold ${statusTone(status)}`}>{formatIISLabel(status)}</span>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <StatusMetric label="Preliminary materiality" value={record.materiality} />
        <StatusMetric label="Classification" value={record.case_classification} />
        <StatusMetric label="Case type" value={record.case_type} />
        <StatusMetric label="Formal authority" value={authorityStatus} />
        <StatusMetric label="Investigative scope" value={scopeStatus} />
      </div>
      <p className="mt-3 text-[11px] leading-5 text-slate-500">
        Case creation does not itself authorize investigative activity. Authority approval and an approved investigative scope remain separate governed decisions.
      </p>
    </section>
  );
}
