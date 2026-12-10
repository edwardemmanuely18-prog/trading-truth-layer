import type { ReactNode } from "react";
import Link from "next/link";
import CaseHeader from "./CaseHeader";
import CaseStatusPanel from "./CaseStatusPanel";
import type { IISCaseRecord } from "@/lib/institutional-investigation-v2-api";

type ActiveCaseModule = "overview" | "scope-plan" | "governance-access" | "evidence-coordination" | "temporal-reconstruction" | "investigative-analysis" | "findings-conclusions" | "recommendations-actions" | "reporting-closure";

export default function CaseWorkspaceShell({
  workspaceId,
  record,
  activeModule = "overview",
  children,
}: {
  workspaceId: number;
  record: IISCaseRecord;
  activeModule?: ActiveCaseModule;
  children: ReactNode;
}) {
  return (
    <div className="space-y-5" data-active-module={activeModule} data-layout="full-width">
      {activeModule === "overview" ? (
        <>
          <CaseHeader workspaceId={workspaceId} record={record} />
          <CaseStatusPanel record={record} />
        </>
      ) : (
        <section
          aria-label="Current investigation context"
          data-iis-case-context="operational-section"
          className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="min-w-0">
            <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Current investigation</div>
            <div className="mt-1 break-words text-sm font-semibold text-slate-950">{String(record.title || "Untitled investigation")}</div>
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-slate-500">
              <span>Workspace #{workspaceId}</span>
              <span className="break-all font-mono">{String(record.investigation_id || "Case reference unavailable")}</span>
              <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-semibold">Classification: {String(record.case_classification || "Not recorded").replace(/_/g, " ")}</span>
            </div>
          </div>
          <Link
            href={`/workspace/${workspaceId}/institutional-investigation-v2/cases/${encodeURIComponent(String(record.investigation_id || ""))}`}
            className="inline-flex min-h-9 shrink-0 items-center justify-center rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-400 hover:bg-slate-50"
          >
            Case overview
          </Link>
        </section>
      )}

      <section
        aria-label="Case governance boundary"
        className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
      >
        <div className="flex min-w-0 items-start gap-3">
          <span aria-hidden="true" className="mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-xs font-bold text-slate-700">i</span>
          <div className="min-w-0">
            <div className="text-xs font-semibold text-slate-900">Case-level access remains mandatory</div>
            <p className="mt-0.5 max-w-5xl text-xs leading-5 text-slate-600">
              Every case operation remains subject to the active IIS assignment, permitted action, classification clearance, subject/claim boundary, conflict status and supplied access purpose. Workspace membership alone does not grant case access.
            </p>
          </div>
        </div>
        <Link
          href={`/workspace/${workspaceId}/institutional-investigation-v2`}
          className="inline-flex min-h-9 shrink-0 items-center justify-center rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-400 hover:bg-slate-100"
        >
          Return to portfolio
        </Link>
      </section>

      <div className="min-w-0 w-full">{children}</div>
    </div>
  );
}
