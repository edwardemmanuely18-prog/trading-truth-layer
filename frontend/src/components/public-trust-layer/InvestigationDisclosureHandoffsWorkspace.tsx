"use client";

import { type ReactNode, useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Clock3,
  FileText,
  Inbox,
  LockKeyhole,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import {
  getPTLIISHandoff,
  listPTLIISHandoffs,
  type PTLIISHandoffDetail,
  type PTLIISHandoffListItem,
} from "@/lib/public-trust-layer-api";

type Props = { workspaceId: number };

function label(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not supplied";
  return String(value).replaceAll("_", " ");
}

function jsonValue(value: unknown, maxLength = 5000): string {
  if (typeof value === "string") return value.slice(0, maxLength);
  try {
    return JSON.stringify(value, null, 2).slice(0, maxLength);
  } catch {
    return "Value unavailable";
  }
}

function Panel({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{title}</h2>
        {action}
      </div>
      <div className="mt-3">{children}</div>
    </section>
  );
}

function StatePill({ value }: { value: string }) {
  const positive = value === "PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW";
  return (
    <span className={`inline-flex rounded-full border px-2 py-1 text-[9px] font-semibold uppercase tracking-wide ${positive ? "border-amber-300 bg-amber-50 text-amber-900" : "border-slate-300 bg-slate-50 text-slate-700"}`}>
      {label(value)}
    </span>
  );
}

function HandoffCard({ item, selected, onInspect }: { item: PTLIISHandoffListItem; selected: boolean; onInspect: () => void }) {
  const available = item.review_state === "PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW";
  return (
    <article className={`rounded-xl border p-4 ${selected ? "border-slate-700 bg-slate-50" : "border-slate-200 bg-white"}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <FileText className="h-4 w-4 shrink-0 text-slate-500" />
            <h3 className="truncate text-xs font-semibold text-slate-950">{item.report?.title ?? (available ? "Investigation disclosure handoff" : "Disclosure handoff record")}</h3>
          </div>
          <p className="mt-1 text-[10px] text-slate-500">{item.report ? `${label(item.report.report_type)} · Version ${item.report.version_number} · ${label(item.report.disclosure_layer)}` : "Report details withheld because integrity or grant validity was not established."}</p>
        </div>
        <StatePill value={item.review_state} />
      </div>
      <div className="mt-3 grid gap-2 text-[10px] text-slate-600 sm:grid-cols-2">
        <div className="flex items-center gap-2"><Clock3 className="h-3.5 w-3.5 text-slate-400" />Handoff recorded: {item.handoff_recorded_at}</div>
        <div>Approval quorum: {item.approval.quorum_status === "VERIFIED" ? `${item.approval.approved_count ?? 0}/${item.approval.required_approvals ?? 2} verified` : "Not established"}</div>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
        <span className="text-[10px] font-semibold text-slate-500">Publication: NOT PUBLISHED · Publication authorized: {item.publication_authorized ? "Yes" : "No"} · Public URL created: {item.public_url_created ? "Yes" : "No"}</span>
        {available ? (
          <button type="button" onClick={onInspect} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[10px] font-semibold text-slate-800 hover:border-slate-500">
            Inspect redacted preview
          </button>
        ) : (
          <span className="text-[10px] text-slate-500">Report content withheld</span>
        )}
      </div>
    </article>
  );
}

function DetailView({ detail, onBack }: { detail: PTLIISHandoffDetail; onBack: () => void }) {
  return (
    <div className="space-y-5">
      <Panel title="Independent PTL review preview" action={<button type="button" onClick={onBack} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700">Back to inbox</button>}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-slate-950">{detail.report.title}</h2>
            <p className="mt-1 text-[10px] text-slate-500">{label(detail.report.report_type)} · Version {detail.report.version_number} · {label(detail.report.disclosure_layer)}</p>
          </div>
          <StatePill value={detail.review_state} />
        </div>
        <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">IIS approval quorum</div><div className="mt-1 text-sm font-semibold text-slate-900">{detail.approval.approved_count}/{detail.approval.required_approvals}</div></div>
          <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">Handoff recorded</div><div className="mt-1 text-[10px] font-semibold text-slate-900">{detail.handoff_recorded_at}</div></div>
          <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">Grant expiry</div><div className="mt-1 text-[10px] font-semibold text-slate-900">{detail.grant_expires_at}</div></div>
          <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">Disclosure created</div><div className="mt-1 text-[10px] font-semibold text-slate-900">{detail.disclosure_created_at}</div></div>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-2 text-[10px] font-semibold text-slate-600"><span>Publication authorized: {detail.publication_authorized ? "Yes" : "No"}</span><span>·</span><span>Public URL created: {detail.public_url_created ? "Yes" : "No"}</span></div>
        <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50/70 p-3 text-xs leading-5 text-amber-950">
          <LockKeyhole className="mt-0.5 h-4 w-4 shrink-0" />
          <p><strong>Not published.</strong> IIS acceptance and its two-approver grant do not constitute PTL publication approval. This PTL-06 screen is a read-only review preview. It does not grant external access, create a public URL or provide approve, publish, distribute or revoke actions.</p>
        </div>
      </Panel>

      <Panel title="Integrity verification">
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {Object.entries(detail.integrity).map(([key, value]) => (
            <div key={key} className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{label(key)}</div>
              <div className="mt-1 flex items-center gap-1.5 text-[10px] font-semibold text-slate-800"><ShieldCheck className="h-3.5 w-3.5 text-emerald-700" />{String(value)}</div>
            </div>
          ))}
        </div>
      </Panel>

      <Panel title="IIS redacted disclosure projection">
        <div className="grid gap-3 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 p-3">
            <h3 className="text-xs font-semibold text-slate-900">Permitted report metadata</h3>
            <dl className="mt-2 space-y-2">
              {Object.entries(detail.projection.metadata).map(([key, value]) => (
                <div key={key} className="border-b border-slate-100 pb-2 last:border-0">
                  <dt className="text-[9px] font-bold uppercase text-slate-500">{label(key)}</dt>
                  <dd className="mt-1 break-words text-[10px] leading-4 text-slate-800">{typeof value === "object" ? jsonValue(value, 1200) : String(value ?? "Not supplied")}</dd>
                </div>
              ))}
            </dl>
          </div>
          <div className="rounded-xl border border-slate-200 p-3">
            <h3 className="text-xs font-semibold text-slate-900">Permitted source-lineage summary</h3>
            <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-3 text-[10px] leading-4 text-slate-700">{jsonValue(detail.projection.source_lineage, 6000)}</pre>
          </div>
        </div>
        <div className="mt-4 space-y-3">
          <h3 className="text-xs font-semibold text-slate-900">Approved, redacted report sections ({detail.projection.sections.length})</h3>
          {detail.projection.sections.map((section, index) => {
            const title = typeof section.title === "string" ? section.title : typeof section.section_id === "string" ? label(section.section_id) : `Disclosure section ${index + 1}`;
            const body = Object.fromEntries(Object.entries(section).filter(([key]) => !["title", "section_id", "description"].includes(key)));
            return (
              <section key={`${String(section.section_id ?? index)}-${index}`} className="rounded-xl border border-slate-200 p-3">
                <h4 className="text-xs font-semibold text-slate-900">{title}</h4>
                {typeof section.description === "string" ? <p className="mt-1 text-[10px] leading-4 text-slate-600">{section.description}</p> : null}
                <pre className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-3 text-[10px] leading-4 text-slate-700">{jsonValue(body, 10000)}</pre>
              </section>
            );
          })}
        </div>
      </Panel>

      <Panel title="Disclosure limitations">
        <ul className="list-disc space-y-1 pl-4 text-[10px] leading-5 text-slate-600">
          {detail.limitations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}
        </ul>
      </Panel>
    </div>
  );
}

export default function InvestigationDisclosureHandoffsWorkspace({ workspaceId }: Props) {
  const [items, setItems] = useState<PTLIISHandoffListItem[]>([]);
  const [page, setPage] = useState(1);
  const [hasNext, setHasNext] = useState(false);
  const [selected, setSelected] = useState<PTLIISHandoffDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [listError, setListError] = useState<unknown>(null);
  const [detailError, setDetailError] = useState<unknown>(null);

  const loadPage = useCallback(async (targetPage: number) => {
    setLoading(true);
    setListError(null);
    setSelected(null);
    setDetailError(null);
    try {
      const result = await listPTLIISHandoffs(workspaceId, { page: targetPage, pageSize: 25 });
      setItems(result.items);
      setPage(result.page);
      setHasNext(result.has_next);
    } catch (error) {
      setItems([]);
      setListError(error);
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => { void loadPage(1); }, [loadPage]);

  const inspect = async (handoffId: string) => {
    setDetailLoading(true);
    setDetailError(null);
    setSelected(null);
    try {
      setSelected(await getPTLIISHandoff(workspaceId, handoffId));
    } catch (error) {
      setDetailError(error);
    } finally {
      setDetailLoading(false);
    }
  };

  return (
    <main className="mx-auto w-full max-w-[1500px] space-y-6 p-4 md:p-6">
      <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500"><Inbox className="h-4 w-4" /> IIS report disclosure handoff</div>
        <h1 className="mt-2 text-2xl font-semibold tracking-[-0.035em] text-slate-950">Investigation Disclosure Handoffs</h1>
        <p className="mt-2 max-w-5xl text-sm leading-6 text-slate-600">Review accepted, integrity-verified IIS disclosure handoffs and their already-redacted report projections. IIS retains ownership of case findings, conclusions, report governance and source evidence; PTL independently controls any later publication decision.</p>
        <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50/70 px-3 py-3 text-xs leading-5 text-amber-950"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><p><strong>Internal review only — NOT PUBLISHED.</strong> IIS handoff acceptance, two-person approval and an active grant do not publish a report. PTL-06 has no approval, publication, delivery, recipient-grant or revocation action. External access remains disabled.</p></div>
        <p className="mt-3 text-[10px] leading-4 text-slate-500">Access requires both ordinary Public Trust Layer read access and the separate elevated permission PUBLIC_TRUST_LAYER:PUBLISH.</p>
      </header>

      {listError ? <WorkspaceRequestFailureNotice error={listError} areaLabel="IIS disclosure handoff review inbox" /> : null}
      {detailError ? <WorkspaceRequestFailureNotice error={detailError} areaLabel="IIS disclosure handoff detail" /> : null}
      {detailLoading ? <Panel title="Redacted handoff preview"><div className="flex items-center gap-2 text-xs text-slate-500"><RefreshCw className="h-4 w-4 animate-spin" /> Rechecking exact IIS report, disclosure, grant, case-event and hash-chain references…</div></Panel> : null}
      {selected ? <DetailView detail={selected} onBack={() => setSelected(null)} /> : (
        <Panel title="Accepted IIS handoffs" action={<button type="button" onClick={() => void loadPage(page)} disabled={loading} className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-50"><RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} /> Refresh</button>}>
          {loading ? <div className="flex items-center justify-center gap-2 py-10 text-xs text-slate-500"><RefreshCw className="h-4 w-4 animate-spin" /> Loading accepted IIS handoffs…</div> : null}
          {!loading && !listError && items.length === 0 ? <div className="py-10 text-center"><Inbox className="mx-auto h-7 w-7 text-slate-300" /><p className="mt-2 text-xs font-semibold text-slate-700">No accepted IIS handoffs are available for PTL review.</p><p className="mt-1 text-[10px] text-slate-500">Only exact accepted handoffs with the PTL publication-authority recipient and review purpose appear here.</p></div> : null}
          {!loading && items.length ? <div className="space-y-3">{items.map((item) => <HandoffCard key={item.handoff_id} item={item} selected={false} onInspect={() => void inspect(item.handoff_id)} />)}</div> : null}
          <div className="mt-4 flex items-center justify-between border-t border-slate-200 pt-3">
            <span className="text-[10px] text-slate-500">Page {page} · {items.length} review entries</span>
            <div className="flex gap-2">
              <button type="button" onClick={() => void loadPage(Math.max(1, page - 1))} disabled={page <= 1 || loading} className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 disabled:opacity-40"><ChevronLeft className="h-3 w-3" /> Previous</button>
              <button type="button" onClick={() => void loadPage(page + 1)} disabled={!hasNext || loading} className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 disabled:opacity-40">Next <ChevronRight className="h-3 w-3" /></button>
            </div>
          </div>
        </Panel>
      )}
    </main>
  );
}
