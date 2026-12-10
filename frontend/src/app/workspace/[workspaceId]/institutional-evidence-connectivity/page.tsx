"use client";

import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import Navbar from "../../../../components/Navbar";
import { useWorkspaceTime } from "../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../../../lib/workspace-time";
import {
  institutionalEvidenceConnectivityApi,
  type InstitutionalProfile,
  type IECProviderConnection,
} from "../../../../lib/api";

const panel = "rounded-2xl border border-slate-200 bg-white shadow-sm";
const inputClass = "mt-1.5 w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-sky-500 focus:ring-2 focus:ring-sky-100";
const buttonPrimary = "inline-flex items-center justify-center rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50";
const buttonSecondary = "inline-flex items-center justify-center rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50";

function formatDate(value: string | null | undefined, timezone: string, locale: string, dateFormat: string) {
  if (!value) return "Not recorded";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : formatWorkspaceDateTime(date, timezone, { dateStyle: "medium" }, locale, dateFormat);
}

export default function InstitutionalEvidenceConnectivityPage() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const params = useParams<{ workspaceId: string }>();
  const router = useRouter();
  const workspaceId = Number(params.workspaceId);
  const [profiles, setProfiles] = useState<InstitutionalProfile[]>([]);
  const [connections, setConnections] = useState<IECProviderConnection[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [legalName, setLegalName] = useState("");
  const [institutionType, setInstitutionType] = useState("ASSET_MANAGER");
  const [jurisdiction, setJurisdiction] = useState("");
  const [operatingModel, setOperatingModel] = useState("");

  const load = useCallback(async (quiet = false) => {
    if (!Number.isInteger(workspaceId) || workspaceId <= 0) {
      setError("The workspace URL does not contain a valid workspace identifier.");
      setLoading(false);
      return;
    }
    if (quiet) setRefreshing(true); else setLoading(true);
    setError(null);
    try {
      const [profileResponse, providerConnections] = await Promise.all([
        institutionalEvidenceConnectivityApi.listProfiles(workspaceId),
        institutionalEvidenceConnectivityApi.listProviderConnections(workspaceId),
      ]);
      setProfiles(profileResponse.profiles ?? []);
      setConnections(providerConnections ?? []);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to load institutional connectivity data.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [workspaceId]);

  useEffect(() => { void load(); }, [load]);

  const pscConnections = useMemo(
    () => connections.filter((connection) => Boolean(connection.provider_source_context_id)),
    [connections],
  );

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!legalName.trim()) return;
    setSaving(true);
    setError(null);
    try {
      const created = await institutionalEvidenceConnectivityApi.createProfile(workspaceId, {
        legal_name: legalName.trim(),
        institution_type: institutionType,
        jurisdiction: jurisdiction.trim() || undefined,
        operating_model: operatingModel.trim() || undefined,
      });
      router.push(`/workspace/${workspaceId}/institutional-evidence-connectivity/${encodeURIComponent(created.institutional_profile_id)}`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to create the institutional profile.");
    } finally {
      setSaving(false);
    }
  }

  const connectedCount = connections.filter((item) => item.connected).length;
  const verifiedCount = connections.filter((item) => item.verified).length;
  const connectionsWithoutPsc = connections.filter((item) => !item.provider_source_context_id).length;
  const disconnectedCount = connections.filter((item) => !item.connected).length;
  const unverifiedCount = connections.filter((item) => !item.verified).length;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <Navbar />
      <main className="mx-auto max-w-[1440px] px-4 py-7 sm:px-6 lg:px-8 lg:py-9">
        <section className="mb-5 overflow-hidden rounded-2xl border border-slate-800 bg-[#0b1220] text-white shadow-lg shadow-slate-900/10" aria-labelledby="iec-page-title">
          <div className="grid gap-6 p-6 sm:p-7 lg:grid-cols-[minmax(0,1fr)_330px] lg:items-center">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2 text-[10px] font-bold uppercase tracking-[0.2em] text-slate-400"><span className="inline-flex h-7 items-center rounded-md border border-cyan-400/30 bg-cyan-300/10 px-2.5 text-cyan-200">IEC</span><span>Institutional controls</span><span className="text-slate-600">/</span><span>Source governance</span></div>
              <h1 id="iec-page-title" className="mt-4 text-3xl font-semibold tracking-tight text-white sm:text-4xl">Institutional connectivity</h1>
              <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-300">Control canonical source identity, institution-owned system interfaces and read-only authorization boundaries before a claim-scoped evidence route is considered.</p>
              <div className="mt-5 flex flex-wrap gap-x-5 gap-y-2 border-t border-white/10 pt-4 text-[11px] text-slate-400"><span><span className="mr-2 uppercase tracking-wider text-slate-500">Workspace</span><span className="font-mono text-slate-200">#{workspaceId}</span></span><span><span className="mr-2 uppercase tracking-wider text-slate-500">Institution records</span><span className="font-mono text-slate-200">{loading ? "—" : profiles.length}</span></span><span><span className="mr-2 uppercase tracking-wider text-slate-500">PSC-backed connections</span><span className="font-mono text-slate-200">{loading ? "—" : pscConnections.length}</span></span></div>
            </div>
            <aside className="rounded-xl border border-white/10 bg-white/[0.04] p-4 sm:p-5">
              <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-400">Execution authority</div>
              <div className="mt-3 flex items-center gap-2"><span className="h-2 w-2 rounded-full bg-amber-400" /><span className="text-sm font-semibold text-white">Governance plane only</span></div>
              <p className="mt-2 text-xs leading-5 text-slate-400">General acquisition is disabled here. Registration, health, capability discovery, authorization, Registry registration and claim sufficiency remain distinct states.</p>
              <div className="mt-4 grid grid-cols-2 gap-2"><Link href={`/workspace/${workspaceId}/evidence-acquisition`} className="inline-flex items-center justify-center rounded-lg border border-white/15 px-3 py-2.5 text-xs font-semibold text-slate-200 transition hover:bg-white/10">Acquisition overview</Link><button type="button" onClick={() => void load(true)} disabled={loading || refreshing} className="inline-flex items-center justify-center rounded-lg border border-white/15 px-3 py-2.5 text-xs font-semibold text-slate-200 transition hover:bg-white/10 disabled:opacity-50">{refreshing ? "Refreshing…" : "Refresh data"}</button></div>
              <button type="button" onClick={() => setFormOpen((open) => !open)} className="mt-2 inline-flex w-full items-center justify-center rounded-lg bg-white px-3 py-2.5 text-xs font-bold text-slate-950 transition hover:bg-cyan-50">{formOpen ? "Close registration" : "+ Register institution"}</button>
            </aside>
          </div>
        </section>

        <div className="mb-6 flex flex-col gap-3 rounded-xl border border-amber-200 border-l-4 border-l-amber-500 bg-amber-50/80 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-w-0 items-start gap-3"><span className="mt-0.5 inline-flex h-7 shrink-0 items-center rounded-md border border-amber-300 bg-white px-2 text-[10px] font-extrabold uppercase tracking-wider text-amber-800">Policy</span><div><div className="flex flex-wrap items-center gap-2"><h2 className="text-sm font-semibold text-amber-950">Acquisition execution disabled</h2><span className="text-[10px] font-bold uppercase tracking-wider text-amber-800">No evidence is written from this page</span></div><p className="mt-1 text-xs leading-5 text-amber-900/80">IEC manages institutional identity, source mapping and authorization metadata. The backend remains authoritative for every guarded execution decision.</p></div></div>
          <Link href={`/workspace/${workspaceId}/provider-connections`} className="shrink-0 text-xs font-bold text-amber-950 underline decoration-amber-400 underline-offset-4 hover:text-amber-700">Manage provider connections →</Link>
        </div>

        {error && (
          <div role="alert" className="mb-6 flex flex-wrap items-start justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            <div><div className="font-semibold">Request could not be completed</div><div className="mt-1 break-words">{error}</div></div>
            <button type="button" onClick={() => void load(true)} className="font-semibold underline underline-offset-2">Retry</button>
          </div>
        )}

        <section className="mb-2 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm" aria-label="Workspace connectivity metrics">
          <div className="grid grid-cols-2 divide-x divide-y divide-slate-200 sm:grid-cols-4 sm:divide-y-0">
            <div className="p-4 sm:px-5 sm:py-4"><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">Institution profiles</div><div className="mt-2 text-3xl font-semibold tracking-tight text-slate-950 tabular-nums">{loading ? "—" : profiles.length}</div><div className="mt-1 text-[11px] text-slate-500">Registered legal identities</div></div>
            <div className="p-4 sm:px-5 sm:py-4"><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">PSC-backed connections</div><div className="mt-2 text-3xl font-semibold tracking-tight text-slate-950 tabular-nums">{loading ? "—" : pscConnections.length}</div><div className="mt-1 text-[11px] text-slate-500">Canonical provider identities</div></div>
            <div className="p-4 sm:px-5 sm:py-4"><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">Connected</div><div className="mt-2 text-3xl font-semibold tracking-tight text-slate-950 tabular-nums">{loading ? "—" : connectedCount}<span className="ml-1 text-sm font-medium text-slate-400">/ {loading ? "—" : connections.length}</span></div><div className="mt-1 text-[11px] text-slate-500">Provider-reported state</div></div>
            <div className="p-4 sm:px-5 sm:py-4"><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">Verified connections</div><div className="mt-2 text-3xl font-semibold tracking-tight text-slate-950 tabular-nums">{loading ? "—" : verifiedCount}<span className="ml-1 text-sm font-medium text-slate-400">/ {loading ? "—" : connections.length}</span></div><div className="mt-1 text-[11px] text-slate-500">Not a claim verdict</div></div>
          </div>
        </section>

        {formOpen && (
          <section className={`${panel} mt-6 p-5 sm:p-6`}>
            <div className="mb-5 flex items-start justify-between gap-4">
              <div><div className="text-[10px] font-bold uppercase tracking-[0.18em] text-sky-700">New control-plane record</div><h2 className="mt-1 text-xl font-semibold">Register an institution</h2><p className="mt-1 text-sm text-slate-500">This creates the institutional profile only. Provider sources are attached separately from existing PSC-backed connections.</p></div>
              <span className="rounded-lg border border-slate-200 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider text-slate-500">No acquisition</span>
            </div>
            <form onSubmit={handleCreate} className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
              <label className="text-xs font-semibold text-slate-700 md:col-span-2">Legal / registered name<input className={inputClass} value={legalName} onChange={(event) => setLegalName(event.target.value)} placeholder="e.g. Example Capital Management Ltd" required maxLength={512} /></label>
              <label className="text-xs font-semibold text-slate-700">Institution type<select className={inputClass} value={institutionType} onChange={(event) => setInstitutionType(event.target.value)}><option value="ASSET_MANAGER">Asset manager</option><option value="HEDGE_FUND">Hedge fund</option><option value="PROP_TRADING_FIRM">Prop trading firm</option><option value="BROKER_DEALER">Broker / dealer</option><option value="FAMILY_OFFICE">Family office</option><option value="PENSION_FUND">Pension fund</option><option value="CUSTODIAN">Custodian</option><option value="OTHER">Other institutional operator</option></select></label>
              <label className="text-xs font-semibold text-slate-700">Jurisdiction<input className={inputClass} value={jurisdiction} onChange={(event) => setJurisdiction(event.target.value)} placeholder="e.g. Tanzania" maxLength={128} /></label>
              <label className="text-xs font-semibold text-slate-700 md:col-span-2">Operating model<input className={inputClass} value={operatingModel} onChange={(event) => setOperatingModel(event.target.value)} placeholder="e.g. Proprietary, external capital, multi-manager" maxLength={128} /></label>
              <div className="flex items-end gap-2 md:col-span-2 xl:col-span-2"><button type="submit" disabled={saving || !legalName.trim()} className={buttonPrimary}>{saving ? "Creating profile…" : "Create institutional profile"}</button><button type="button" onClick={() => setFormOpen(false)} className={buttonSecondary}>Cancel</button></div>
            </form>
          </section>
        )}

        <section className="mt-8">
          <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
            <div><div className="text-[10px] font-bold uppercase tracking-[0.18em] text-cyan-800">Institution register</div><h2 className="mt-1 text-xl font-semibold tracking-tight text-slate-950">Registered institutions</h2><p className="mt-1 text-sm text-slate-500">Identity records are listed here. Source topology, connection diagnostics and grants are inspected within each profile.</p></div>
            <div className="text-xs font-medium text-slate-500">{loading ? "Loading register…" : `${profiles.length} profile${profiles.length === 1 ? "" : "s"}`} <span className="mx-1 text-slate-300">/</span> Workspace #{workspaceId}</div>
          </div>
          {loading ? (
            <div className={`${panel} overflow-hidden`}><div className="divide-y divide-slate-100">{[0, 1, 2].map((row) => <div key={row} className="flex items-center gap-4 p-5"><div className="h-10 w-10 animate-pulse rounded-lg bg-slate-100" /><div className="flex-1"><div className="h-4 w-1/3 animate-pulse rounded bg-slate-100" /><div className="mt-2 h-3 w-1/2 animate-pulse rounded bg-slate-50" /></div></div>)}</div></div>
          ) : profiles.length === 0 ? (
            <div className={`${panel} p-10 text-center`}><div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-lg font-semibold text-slate-500">IEC</div><h3 className="mt-4 text-base font-semibold text-slate-950">No institutional identity records</h3><p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-slate-500">Register the legal institution first. Attach provider sources only after their canonical Provider Source Context (PSC) identities exist.</p><button type="button" onClick={() => setFormOpen(true)} className={`${buttonPrimary} mt-5`}>Register first institution</button></div>
          ) : (
            <div className={`${panel} overflow-hidden`}><div className="overflow-x-auto"><table className="w-full min-w-[850px] border-collapse text-left">
              <thead className="border-b border-slate-200 bg-slate-50/90"><tr><th scope="col" className="px-5 py-3 text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Institution / identity</th><th scope="col" className="px-4 py-3 text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Institution type</th><th scope="col" className="px-4 py-3 text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Jurisdiction</th><th scope="col" className="px-4 py-3 text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Created</th><th scope="col" className="px-5 py-3 text-right text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Action</th></tr></thead>
              <tbody className="divide-y divide-slate-100">{profiles.map((profile) => <tr key={profile.institutional_profile_id} className="group transition hover:bg-slate-50/80">
                <td className="px-5 py-4"><div className="flex min-w-0 items-center gap-3"><div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-slate-100 text-xs font-bold text-slate-700">{profile.legal_name.split(/\s+/).slice(0, 2).map((part) => part.charAt(0)).join("").toUpperCase()}</div><div className="min-w-0"><div className="max-w-[340px] truncate text-sm font-semibold text-slate-950">{profile.legal_name}</div><div className="mt-1 max-w-[340px] truncate font-mono text-[10px] text-slate-400">{profile.institutional_profile_id}</div></div></div></td>
                <td className="px-4 py-4"><span className="inline-flex rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] font-bold uppercase tracking-wide text-slate-600">{profile.institution_type.replace(/_/g, " ")}</span></td><td className="px-4 py-4 text-sm text-slate-600">{profile.jurisdiction || "Not specified"}</td><td className="px-4 py-4 text-sm tabular-nums text-slate-600">{formatDate(profile.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</td>
                <td className="px-5 py-4 text-right"><Link href={`/workspace/${workspaceId}/institutional-evidence-connectivity/${encodeURIComponent(profile.institutional_profile_id)}`} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-bold text-slate-800 transition group-hover:border-slate-400 hover:bg-slate-950 hover:text-white">Inspect profile <span aria-hidden="true">↗</span></Link></td>
              </tr>)}</tbody>
            </table></div><div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3 text-[10px] text-slate-500"><span>Source truth: persisted institutional profile records</span><span>Topology and grants are not inferred at directory level</span></div></div>
          )}
        </section>

        <section className="mt-8 grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]" aria-label="Operational queues">
          <div className={`${panel} overflow-hidden`}><div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-5 py-4"><div><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-cyan-800">Operator queue</div><h2 className="mt-1 text-base font-semibold text-slate-950">Provider connection exceptions</h2><p className="mt-1 text-xs leading-5 text-slate-500">Workspace-scoped triage indicators; these do not measure evidence quality or claim sufficiency.</p></div><Link href={`/workspace/${workspaceId}/provider-connections`} className="text-xs font-bold text-slate-700 underline decoration-slate-300 underline-offset-4 hover:text-sky-800">Open connections →</Link></div>
            <div className="divide-y divide-slate-100">
              <div className="grid grid-cols-[70px_minmax(0,1fr)_auto] items-center gap-3 px-5 py-3"><div className={`text-2xl font-semibold tabular-nums ${connectionsWithoutPsc ? "text-amber-700" : "text-slate-900"}`}>{loading ? "—" : connectionsWithoutPsc}</div><div><div className="text-sm font-semibold text-slate-800">Missing canonical PSC identity</div><div className="mt-0.5 text-xs text-slate-500">Cannot be attached to the institutional topology as a canonical source node.</div></div><span className={`rounded-md px-2 py-1 text-[9px] font-bold uppercase tracking-wider ${connectionsWithoutPsc ? "bg-amber-50 text-amber-800" : "bg-emerald-50 text-emerald-700"}`}>{loading ? "Loading" : connectionsWithoutPsc ? "Review" : "Clear"}</span></div>
              <div className="grid grid-cols-[70px_minmax(0,1fr)_auto] items-center gap-3 px-5 py-3"><div className={`text-2xl font-semibold tabular-nums ${disconnectedCount ? "text-amber-700" : "text-slate-900"}`}>{loading ? "—" : disconnectedCount}</div><div><div className="text-sm font-semibold text-slate-800">Disconnected provider connections</div><div className="mt-0.5 text-xs text-slate-500">Connection state is separate from verification, capability discovery and evidence registration.</div></div><span className={`rounded-md px-2 py-1 text-[9px] font-bold uppercase tracking-wider ${disconnectedCount ? "bg-amber-50 text-amber-800" : "bg-emerald-50 text-emerald-700"}`}>{loading ? "Loading" : disconnectedCount ? "Review" : "Clear"}</span></div>
              <div className="grid grid-cols-[70px_minmax(0,1fr)_auto] items-center gap-3 px-5 py-3"><div className={`text-2xl font-semibold tabular-nums ${unverifiedCount ? "text-amber-700" : "text-slate-900"}`}>{loading ? "—" : unverifiedCount}</div><div><div className="text-sm font-semibold text-slate-800">Connections not marked verified</div><div className="mt-0.5 text-xs text-slate-500">Provider-reported verification status; not a claim verification result.</div></div><span className={`rounded-md px-2 py-1 text-[9px] font-bold uppercase tracking-wider ${unverifiedCount ? "bg-amber-50 text-amber-800" : "bg-emerald-50 text-emerald-700"}`}>{loading ? "Loading" : unverifiedCount ? "Review" : "Clear"}</span></div>
            </div>
          </div>
          <aside className="overflow-hidden rounded-2xl border border-slate-800 bg-[#0b1220] p-5 text-white shadow-sm"><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Execution boundary</div><div className="mt-3 flex items-center gap-2"><span className="h-2 w-2 rounded-full bg-amber-400" /><span className="text-sm font-semibold">General acquisition disabled</span></div><p className="mt-2 text-xs leading-5 text-slate-400">The separately gated synthetic validation console is not a production route and does not remove backend readiness guards.</p>{process.env.NEXT_PUBLIC_TTL_IEC_STAGING_TEST_CONSOLE === "true" && <Link href={`/workspace/${workspaceId}/institutional-evidence-connectivity/staging-test`} className="mt-4 inline-flex rounded-lg border border-white/15 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-white/10">Open staging validation →</Link>}<div className="mt-5 border-t border-white/10 pt-4 text-[10px] leading-5 text-slate-500">Control principle: authorization ≠ registration ≠ sufficiency.</div></aside>
        </section>
      </main>
    </div>
  );
}
