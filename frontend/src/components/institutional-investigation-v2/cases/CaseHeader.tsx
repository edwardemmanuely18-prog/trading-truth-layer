import Link from "next/link";
import { formatIISDateTime } from "@/lib/institutional-investigation-v2-api";
import type { IISCaseRecord } from "@/lib/institutional-investigation-v2-api";

export default function CaseHeader({ workspaceId, record }: { workspaceId: number; record: IISCaseRecord }) {
  return (
    <header className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <Link href={`/workspace/${workspaceId}/institutional-investigation-v2`} className="text-xs font-semibold text-slate-500 underline decoration-slate-300 underline-offset-4 hover:text-slate-900">← Back to case portfolio</Link>
      <div className="mt-4 flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-400">Investigation case</div>
          <h2 className="mt-1 break-words text-2xl font-semibold tracking-tight text-slate-950">{String(record.title || "Untitled investigation")}</h2>
          <p className="mt-2 max-w-4xl whitespace-pre-wrap text-sm leading-6 text-slate-600">{String(record.summary || "No case summary is recorded.")}</p>
        </div>
        <div className="shrink-0 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2">
          <div className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Investigation ID</div>
          <div className="mt-1 max-w-[270px] break-all font-mono text-[11px] text-slate-700">{record.investigation_id}</div>
        </div>
      </div>
      <div className="mt-4 flex flex-wrap gap-x-5 gap-y-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
        <span>Created / detected: <strong className="font-semibold text-slate-700">{formatIISDateTime(record.detected_at)}</strong></span>
        {record.claim_id ? <span>Claim: <strong className="font-semibold text-slate-700">{String(record.claim_id)}{record.version_number ? ` · v${record.version_number}` : ""}</strong></span> : null}
        {record.composite_snapshot_id ? <span>Snapshot: <strong className="font-semibold text-slate-700">{String(record.composite_snapshot_id)}</strong></span> : null}
      </div>
    </header>
  );
}
