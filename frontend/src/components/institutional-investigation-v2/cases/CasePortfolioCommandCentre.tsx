"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useIISAccessPurpose } from "../domain/IISDomainShell";
import {
  institutionalInvestigationV2Api,
  formatIISDateTime,
  formatIISLabel,
  type IISCaseRecord,
} from "@/lib/institutional-investigation-v2-api";
import {
  classifyIISFailure,
  getIISFailureMessage,
  IISAccessDeniedState,
  IISAccessPurposeRequiredState,
  IISAuthenticationState,
  IISEmptyState,
  IISErrorState,
  IISLoadingState,
  IISNotFoundState,
} from "../shared/IISStates";
import IISRegisterTable, { type IISRegisterColumn } from "../shared/IISRegisterTable";
import IISActionButton from "../shared/IISActionButton";

function caseStatusTone(status: unknown): string {
  const value = String(status || "").toUpperCase();
  if (value.includes("CLOSED") || value.includes("APPROVED")) return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (value.includes("DECLINED") || value.includes("REJECTED")) return "border-rose-200 bg-rose-50 text-rose-800";
  if (value.includes("PENDING") || value.includes("REVIEW") || value.includes("AUTHORITY")) return "border-amber-200 bg-amber-50 text-amber-800";
  return "border-blue-200 bg-blue-50 text-blue-800";
}

export default function CasePortfolioCommandCentre({ workspaceId }: { workspaceId: number }) {
  const { accessPurpose } = useIISAccessPurpose();
  const [cases, setCases] = useState<IISCaseRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");

  const load = useCallback(async (preserveVisibleResults = false) => {
    if (accessPurpose.trim().length < 8) {
      setCases([]);
      setHasLoaded(false);
      setError(null);
      return;
    }
    if (!preserveVisibleResults) {
      setCases([]);
      setHasLoaded(false);
    }
    setLoading(true);
    setError(null);
    try {
      const response = await institutionalInvestigationV2Api.listCases(workspaceId, accessPurpose, { limit: 200 });
      setCases(Array.isArray(response.investigations) ? response.investigations : []);
      setHasLoaded(true);
    } catch (loadError) {
      setError(loadError);
      setHasLoaded(true);
    } finally {
      setLoading(false);
    }
  }, [workspaceId, accessPurpose]);

  useEffect(() => { void load(); }, [load]);

  const statusCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of cases) {
      const status = String(item.status || "UNSPECIFIED").toUpperCase();
      counts.set(status, (counts.get(status) || 0) + 1);
    }
    return counts;
  }, [cases]);

  const visibleCases = useMemo(() => {
    const query = search.trim().toLowerCase();
    return cases.filter((item) => {
      const status = String(item.status || "").toUpperCase();
      if (statusFilter !== "ALL" && status !== statusFilter) return false;
      if (!query) return true;
      return [item.title, item.summary, item.investigation_id, item.claim_id, item.case_type]
        .some((value) => String(value ?? "").toLowerCase().includes(query));
    });
  }, [cases, search, statusFilter]);

  const columns = useMemo<IISRegisterColumn<IISCaseRecord>[]>(() => [
    {
      key: "case",
      label: "Investigation / case reference",
      className: "min-w-[320px] max-w-[460px]",
      render: (item) => <div className="min-w-0">
        <div className="font-semibold text-slate-950">{String(item.title || "Untitled investigation")}</div>
        <div className="mt-1 line-clamp-2 text-[11px] leading-5 text-slate-500">{String(item.summary || "No summary recorded.")}</div>
        {item.claim_id ? <div className="mt-1.5 text-[10px] text-slate-500">Claim {String(item.claim_id)}{item.version_number ? ` · Version ${item.version_number}` : ""}</div> : null}
        <div className="mt-1 font-mono text-[9px] text-slate-400">{String(item.investigation_id)}</div>
      </div>,
    },
    {
      key: "status",
      label: "Lifecycle status",
      className: "min-w-[145px]",
      render: (item) => <span className={`inline-flex rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-wide ${caseStatusTone(item.status)}`}>{formatIISLabel(item.status)}</span>,
    },
    { key: "type", label: "Type", className: "min-w-[145px]", render: (item) => <span className="font-medium text-slate-700">{formatIISLabel(item.case_type)}</span> },
    { key: "materiality", label: "Materiality", className: "min-w-[125px]", render: (item) => <span className="font-medium text-slate-700">{formatIISLabel(item.materiality)}</span> },
    { key: "classification", label: "Classification", className: "min-w-[140px]", render: (item) => <span className="font-medium text-slate-700">{formatIISLabel(item.case_classification)}</span> },
    { key: "opened", label: "Opened · EAT", className: "min-w-[175px]", render: (item) => <time dateTime={typeof item.detected_at === "string" ? item.detected_at : undefined} className="whitespace-nowrap tabular-nums text-[11px] text-slate-600">{formatIISDateTime(item.detected_at)}</time> },
    {
      key: "action",
      label: "Action",
      className: "min-w-[135px]",
      render: (item) => <Link href={`/workspace/${workspaceId}/institutional-investigation-v2/cases/${encodeURIComponent(String(item.investigation_id))}`} className="inline-flex min-h-9 items-center justify-center rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white shadow-sm transition hover:bg-slate-800">Open case <span aria-hidden="true" className="ml-1">→</span></Link>,
    },
  ], [workspaceId]);

  if (accessPurpose.trim().length < 8 && !loading) return <IISAccessPurposeRequiredState />;
  if (loading && !hasLoaded) return <IISLoadingState label="Loading cases visible to your current assignment" />;
  if (error) {
    const kind = classifyIISFailure(error);
    if (kind === "access_denied") return <IISAccessDeniedState title="Case portfolio access denied" description="The case-list request was denied. Workspace capability and mandatory case-level policy are both enforced before case records are returned." error={error} />;
    if (kind === "authentication") return <IISAuthenticationState />;
    if (kind === "not_found") return <IISNotFoundState title="Case portfolio unavailable" />;
    return <IISErrorState message={getIISFailureMessage(error)} onRetry={() => load(true)} />;
  }

  const authorizationPending = cases.filter((item) => String(item.status || "").toUpperCase() === "AUTHORIZATION_PENDING").length;
  const activeCases = cases.filter((item) => /ACTIVE|INVESTIGATION|ANALYSIS|REVIEW/.test(String(item.status || "").toUpperCase())).length;
  const closedCases = cases.filter((item) => /CLOSED/.test(String(item.status || "").toUpperCase())).length;

  return (
    <div className="space-y-5">
      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="bg-gradient-to-r from-slate-950 via-slate-900 to-slate-800 px-5 py-5 text-white sm:px-6">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
            <div>
              <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-400">IIS · Case portfolio / command centre</div>
              <h2 className="mt-1 text-xl font-semibold tracking-tight">Authorized investigation cases</h2>
              <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-300">Only cases returned within your current assignment, clearance, subject/claim boundary, conflict state and access purpose are shown. Counts describe this returned result set, not all workspace cases.</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <IISActionButton type="button" pending={loading && hasLoaded} pendingLabel="Refreshing case register…" disabled={loading} onClick={() => { void load(true); }} className="inline-flex min-h-9 items-center justify-center rounded-lg border border-white/20 bg-white/10 px-3 py-2 text-xs font-semibold text-white transition hover:bg-white/15">Refresh register</IISActionButton>
              <Link href={`/workspace/${workspaceId}/institutional-investigation-v2/intake`} className="inline-flex min-h-9 items-center justify-center rounded-lg bg-white px-3 py-2 text-xs font-semibold text-slate-950 transition hover:bg-slate-100">New intake</Link>
            </div>
          </div>
          <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[
              { label: "Visible cases", value: cases.length, note: "Loaded, accessible records" },
              { label: "Authorization pending", value: authorizationPending, note: "Awaiting authority decision" },
              { label: "Active / under review", value: activeCases, note: "Within the returned set" },
              { label: "Closed investigations", value: closedCases, note: "Historically retained" },
            ].map((item) => <div key={item.label} className="rounded-xl border border-white/10 bg-white/[0.06] px-4 py-3">
              <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">{item.label}</div>
              <div className="mt-1 text-2xl font-semibold tabular-nums text-white">{item.value.toLocaleString()}</div>
              <div className="mt-1 text-[10px] text-slate-400">{item.note}</div>
            </div>)}
          </div>
        </div>

        <div className="space-y-4 p-4 sm:p-5">
          <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_250px]">
            <label className="block text-xs font-semibold text-slate-700">
              Search authorized cases
              <input value={search} onChange={(event) => setSearch(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm font-normal text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200" placeholder="Case title, ID, claim or type" />
            </label>
            <label className="block text-xs font-semibold text-slate-700">
              Lifecycle status
              <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm font-normal text-slate-800 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200">
                <option value="ALL">All returned statuses</option>
                {[...statusCounts.keys()].sort().map((status) => <option key={status} value={status}>{formatIISLabel(status)}</option>)}
              </select>
            </label>
          </div>
          {visibleCases.length === 0 ? (
            <IISEmptyState title={cases.length ? "No cases match these filters" : "No accessible cases in this result"} description={cases.length ? "Change the local search or status filter to see other cases in the loaded set." : "No case was returned within your current authorized scope. This does not prove that the workspace contains no other cases."} action={cases.length ? <button type="button" onClick={() => { setSearch(""); setStatusFilter("ALL"); }} className="rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700">Clear filters</button> : undefined} />
          ) : (
            <IISRegisterTable
              key={`${search}:${statusFilter}`}
              rows={visibleCases}
              columns={columns}
              rowKey={(item) => String(item.investigation_id)}
              caption="Authorized case result set"
              emptyText="No cases were returned within the current authorization and case-access scope."
              loadedScopeNote="The current case API returns at most 200 accessible cases; page navigation covers this returned set."
            />
          )}
        </div>
      </section>
    </div>
  );
}
