"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  institutionalInvestigationV2Api,
  formatIISDateTime,
  formatIISLabel,
  type IISIntakeRecord,
} from "@/lib/institutional-investigation-v2-api";
import { classifyIISFailure, getIISFailureMessage, IISAccessDeniedState, IISAuthenticationState, IISErrorState, IISLoadingState, IISNotFoundState } from "../shared/IISStates";
import TriageAssessment from "./TriageAssessment";
import IISRegisterTable, { type IISRegisterColumn } from "../shared/IISRegisterTable";
import IISActionButton from "../shared/IISActionButton";

function lifecycleTone(status: unknown): string {
  const value = String(status || "").toUpperCase();
  if (value.includes("ACCEPTED") || value.includes("APPROVED") || value.includes("COMPLETED")) return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (value.includes("DECLINED") || value.includes("REJECTED")) return "border-rose-200 bg-rose-50 text-rose-800";
  if (value.includes("DEFERRED") || value.includes("PENDING") || value.includes("TRIAGE")) return "border-amber-200 bg-amber-50 text-amber-800";
  return "border-slate-200 bg-slate-100 text-slate-700";
}

export default function IntakeRegister({ workspaceId, refreshKey = 0 }: { workspaceId: number; refreshKey?: number }) {
  const [intakes, setIntakes] = useState<IISIntakeRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [expandedIntakeId, setExpandedIntakeId] = useState<string | null>(null);
  const [createdCases, setCreatedCases] = useState<Record<string, string>>({});
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");

  const load = useCallback(async (preserveVisibleRegister = false) => {
    if (preserveVisibleRegister) setRefreshing(true);
    else setLoading(true);
    setError(null);
    try {
      const response = await institutionalInvestigationV2Api.listIntakes(workspaceId, 200);
      setIntakes(Array.isArray(response.intakes) ? response.intakes : []);
    } catch (loadError) {
      setError(loadError);
    } finally {
      if (preserveVisibleRegister) setRefreshing(false);
      else setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    // The parent increments this non-negative revision after creating a new intake.
    if (!Number.isFinite(refreshKey) || refreshKey < 0) return;
    void load();
  }, [load, refreshKey]);

  const statusCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const intake of intakes) {
      const status = String(intake.intake_status || "UNSPECIFIED").toUpperCase();
      counts.set(status, (counts.get(status) || 0) + 1);
    }
    return counts;
  }, [intakes]);

  const visibleIntakes = useMemo(() => {
    const query = search.trim().toLowerCase();
    return intakes.filter((intake) => {
      const status = String(intake.intake_status || "").toUpperCase();
      if (statusFilter !== "ALL" && status !== statusFilter) return false;
      if (!query) return true;
      const subject = (intake.subject_reference_json && typeof intake.subject_reference_json === "object")
        ? intake.subject_reference_json as Record<string, unknown>
        : {};
      const sourceContext = (intake.iec_source_context_json && typeof intake.iec_source_context_json === "object")
        ? intake.iec_source_context_json as Record<string, unknown>
        : {};
      const parentNames = Array.isArray(sourceContext.selected_parent_connections)
        ? sourceContext.selected_parent_connections.map((item) => {
          if (!item || typeof item !== "object") return "";
          return String((item as Record<string, unknown>).system_name || "");
        })
        : [];
      return [
        intake.title, intake.summary, intake.intake_id, intake.case_type, intake.claim_id,
        intake.subject_resolution_status, subject.type, subject.id, subject.reported_label,
        ...parentNames,
      ].some((value) => String(value ?? "").toLowerCase().includes(query));
    });
  }, [intakes, search, statusFilter]);

  const columns = useMemo<IISRegisterColumn<IISIntakeRecord>[]>(() => [
    {
      key: "matter",
      label: "Matter / intake reference",
      className: "min-w-[300px] max-w-[440px]",
      render: (intake) => {
        const subject = (intake.subject_reference_json && typeof intake.subject_reference_json === "object")
          ? intake.subject_reference_json as Record<string, unknown>
          : {};
        const resolutionStatus = String(intake.subject_resolution_status || "RESOLVED").toUpperCase();
        const subjectLabel = String(subject.reported_label || subject.id || "Subject not recorded");
        return (
          <div className="min-w-0">
            <div className="font-semibold text-slate-950">{String(intake.title || "Untitled intake")}</div>
            <div className="mt-1 line-clamp-2 text-[11px] leading-5 text-slate-500">{String(intake.summary || "No summary recorded.")}</div>
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[10px] text-slate-600">
              <span className="font-semibold">{formatIISLabel(subject.type)}:</span>
              <span className="break-all">{subjectLabel}</span>
              <span className={`inline-flex rounded border px-1.5 py-0.5 text-[8px] font-bold tracking-wide ${resolutionStatus === "PENDING" ? "border-amber-200 bg-amber-50 text-amber-800" : "border-emerald-200 bg-emerald-50 text-emerald-800"}`}>
                {resolutionStatus === "PENDING" ? "CANONICAL ID PENDING" : "CANONICAL ID RESOLVED"}
              </span>
            </div>
            <div className="mt-1 font-mono text-[9px] text-slate-400">{String(intake.intake_id || "—")}</div>
          </div>
        );
      },
    },
    {
      key: "lifecycle",
      label: "Lifecycle",
      className: "min-w-[140px]",
      render: (intake) => <span className={`inline-flex rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-wide ${lifecycleTone(intake.intake_status)}`}>{formatIISLabel(intake.intake_status)}</span>,
    },
    {
      key: "type",
      label: "Type",
      className: "min-w-[145px]",
      render: (intake) => <span className="font-medium text-slate-700">{formatIISLabel(intake.case_type)}</span>,
    },
    {
      key: "materiality",
      label: "Materiality",
      className: "min-w-[125px]",
      render: (intake) => <span className="font-medium text-slate-700">{formatIISLabel(intake.preliminary_materiality)}</span>,
    },
    {
      key: "classification",
      label: "Classification",
      className: "min-w-[135px]",
      render: (intake) => <span className="font-medium text-slate-700">{formatIISLabel(intake.classification)}</span>,
    },
    {
      key: "received",
      label: "Received · EAT",
      className: "min-w-[175px]",
      render: (intake) => <time dateTime={typeof intake.created_at === "string" ? intake.created_at : undefined} className="whitespace-nowrap tabular-nums text-[11px] text-slate-600">{formatIISDateTime(intake.created_at)}</time>,
    },
    {
      key: "action",
      label: "Action",
      className: "min-w-[170px]",
      render: (intake) => {
        const intakeId = String(intake.intake_id || "");
        const status = String(intake.intake_status || "").toUpperCase();
        const caseId = createdCases[intakeId] || String(intake.investigation_id || "");
        if (caseId) {
          return <Link href={`/workspace/${workspaceId}/institutional-investigation-v2/cases/${encodeURIComponent(caseId)}`} className="inline-flex min-h-9 items-center justify-center rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white shadow-sm transition hover:bg-slate-800">Open created case <span aria-hidden="true" className="ml-1">→</span></Link>;
        }
        if (status === "UNDER_TRIAGE") {
          return <button type="button" onClick={() => setExpandedIntakeId((current) => current === intakeId ? null : intakeId)} className="inline-flex min-h-9 items-center justify-center rounded-lg border border-slate-300 bg-white px-3 py-2 text-[10px] font-semibold text-slate-800 transition hover:border-slate-400 hover:bg-slate-50">{expandedIntakeId === intakeId ? "Close assessment" : "Assess intake"}</button>;
        }
        return <span className="text-[10px] font-medium text-slate-500">Triage recorded</span>;
      },
    },
  ], [workspaceId, createdCases, expandedIntakeId]);

  if (loading) return <IISLoadingState label="Loading intake register" />;
  if (error) {
    const kind = classifyIISFailure(error);
    if (kind === "access_denied") return <IISAccessDeniedState title="IIS intake access denied" description="Your workspace Authorization capability does not permit intake-register access." error={error} />;
    if (kind === "authentication") return <IISAuthenticationState />;
    if (kind === "not_found") return <IISNotFoundState title="Intake register unavailable" />;
    return <IISErrorState message={getIISFailureMessage(error)} onRetry={() => load()} />;
  }

  const awaitingTriage = intakes.filter((item) => String(item.intake_status || "").toUpperCase() === "UNDER_TRIAGE").length;
  const formalCases = intakes.filter((item) => Boolean(createdCases[String(item.intake_id || "")] || item.investigation_id)).length;

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-200 bg-gradient-to-r from-slate-950 via-slate-900 to-slate-800 px-5 py-5 text-white sm:px-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-400">IIS-01 · Operational register</div>
            <h2 className="mt-1 text-lg font-semibold tracking-tight">Intake & triage register</h2>
            <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-300">Workspace-level matters awaiting or completing triage. A formal case exists only after an authorized acceptance decision.</p>
          </div>
          <IISActionButton type="button" pending={refreshing} pendingLabel="Refreshing register…" disabled={loading || refreshing} onClick={() => { void load(true); }} className="inline-flex min-h-9 items-center justify-center rounded-lg border border-white/20 bg-white/10 px-3 py-2 text-xs font-semibold text-white transition hover:bg-white/15">Refresh register</IISActionButton>
        </div>
        <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {[
            { label: "Loaded intakes", value: intakes.length, note: "Latest returned result set" },
            { label: "Awaiting triage", value: awaitingTriage, note: "Require a governed decision" },
            { label: "Canonical IDs pending", value: intakes.filter((item) => String(item.subject_resolution_status || "RESOLVED").toUpperCase() === "PENDING").length, note: "Cannot be accepted for authority" },
            { label: "Formal cases created", value: formalCases, note: "Accepted for authority" },
          ].map((item) => <div key={item.label} className="rounded-xl border border-white/10 bg-white/[0.06] px-4 py-3">
            <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">{item.label}</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums text-white">{item.value.toLocaleString()}</div>
            <div className="mt-1 text-[10px] text-slate-400">{item.note}</div>
          </div>)}
        </div>
      </div>

      <div className="space-y-4 p-4 sm:p-5">
        <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_240px]">
          <label className="block text-xs font-semibold text-slate-700">
            Search returned matters
            <input value={search} onChange={(event) => setSearch(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm font-normal text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200" placeholder="Title, intake ID, subject, source API or claim" />
          </label>
          <label className="block text-xs font-semibold text-slate-700">
            Lifecycle status
            <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm font-normal text-slate-800 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200">
              <option value="ALL">All returned statuses</option>
              {[...statusCounts.keys()].sort().map((status) => <option key={status} value={status}>{formatIISLabel(status)}</option>)}
            </select>
          </label>
        </div>

        <IISRegisterTable
          key={`${search}:${statusFilter}`}
          rows={visibleIntakes}
          columns={columns}
          rowKey={(item) => String(item.intake_id || `${item.title}-${item.created_at}`)}
          caption="Authorized intake result set"
          emptyText={intakes.length ? "No intake records match the current search and status filters." : "No intake records were returned for this workspace. Creating an intake begins UNDER_TRIAGE; it does not open a case automatically."}
          loadedScopeNote="The current intake API returns at most the latest 200 records; page navigation covers this returned set."
        />

        {expandedIntakeId ? (() => {
          const intake = intakes.find((item) => String(item.intake_id || "") === expandedIntakeId);
          if (!intake || String(intake.intake_status || "").toUpperCase() !== "UNDER_TRIAGE") return null;
          return <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div><div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">Triage decision workspace</div><h3 className="mt-1 text-sm font-semibold text-slate-900">{String(intake.title || "Untitled intake")}</h3></div>
              <span className="rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[9px] font-bold uppercase tracking-wide text-amber-800">Under triage</span>
            </div>
            {String(intake.subject_resolution_status || "RESOLVED").toUpperCase() === "PENDING" ? (
              <div role="status" className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-[11px] leading-5 text-amber-900">
                <strong>Canonical subject resolution is pending.</strong> This reported subject is retained without a canonical ID. It may be deferred or declined during triage, but the backend will reject acceptance for authority until the owning TTL domain supplies and verifies the canonical identifier.
              </div>
            ) : null}
            <TriageAssessment workspaceId={workspaceId} intake={intake} onCompleted={(caseId) => {
              if (caseId) setCreatedCases((current) => ({ ...current, [expandedIntakeId]: caseId }));
              setExpandedIntakeId(null);
              void load();
            }} />
          </div>;
        })() : null}
      </div>
    </section>
  );
}
