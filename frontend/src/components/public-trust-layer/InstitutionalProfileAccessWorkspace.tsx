"use client";

import { useCallback, useEffect, useMemo, useState, useTransition } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowRight,
  Building2,
  CheckCircle2,
  CircleAlert,
  Database,
  FileSearch,
  Landmark,
  Layers3,
  Layers3,
  LoaderCircle,
  Network,
  RefreshCw,
  ShieldCheck,
  Target,
  Wallet,
} from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import {
  getPTLProfileConfiguration,
  getPTLSubject,
  listPTLEntityDiscoveryCandidates,
  listPTLEntityDiscoveryRuns,
  listPTLRelationships,
  listPTLSubjects,
  type PTLEntityDiscoveryCandidate,
  type PTLEntityDiscoveryRun,
  type PTLProfileConfiguration,
  type PTLRelationship,
  type PTLSubject,
  type PTLSubjectType,
} from "@/lib/public-trust-layer-api";
import { formatPtlDisplayLabel } from "@/lib/public-trust-layer-presentation";

const SUBJECT_TYPES: Array<{ value: "ALL" | PTLSubjectType; label: string }> = [
  { value: "ALL", label: "All subjects" },
  { value: "INSTITUTION", label: "Institutions" },
  { value: "FUND", label: "Funds" },
  { value: "STRATEGY", label: "Strategies" },
  { value: "ACCOUNT", label: "Accounts" },
];

function typeLabel(value: PTLSubjectType): string {
  if (value === "INSTITUTION") return "Institution";
  if (value === "FUND") return "Fund";
  if (value === "STRATEGY") return "Strategy";
  return "Account";
}

function statusClass(status: PTLSubject["profile_status"]): string {
  if (status === "ACTIVE") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (status === "ARCHIVED") return "border-slate-200 bg-slate-100 text-slate-600";
  return "border-amber-200 bg-amber-50 text-amber-800";
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleDateString();
}

function subjectIcon(type: PTLSubjectType) {
  if (type === "INSTITUTION") return <Landmark className="h-4 w-4 text-teal-700" aria-hidden="true" />;
  if (type === "FUND") return <Wallet className="h-4 w-4 text-blue-700" aria-hidden="true" />;
  if (type === "STRATEGY") return <Target className="h-4 w-4 text-amber-700" aria-hidden="true" />;
  return <Database className="h-4 w-4 text-violet-700" aria-hidden="true" />;
}

function SectionFrame({
  number,
  eyebrow,
  title,
  description,
  children,
}: {
  number: string;
  eyebrow: string;
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="mb-4 flex flex-wrap items-start gap-3">
        <span className="inline-flex h-9 min-w-9 items-center justify-center rounded-xl bg-slate-950 px-2 text-sm font-bold text-white">{number}</span>
        <div className="min-w-0 flex-1">
          <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-blue-700">{eyebrow}</div>
          <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">{title}</h2>
          <p className="mt-1 text-xs leading-5 text-slate-500">{description}</p>
        </div>
      </div>
      {children}
    </section>
  );
}

export default function InstitutionalProfileAccessWorkspace({ workspaceId }: { workspaceId: number }) {
  const [subjects, setSubjects] = useState<PTLSubject[]>([]);
  const [selectedSubjectId, setSelectedSubjectId] = useState<string | null>(null);
  const [filterType, setFilterType] = useState<"ALL" | PTLSubjectType>("ALL");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [relationships, setRelationships] = useState<PTLRelationship[]>([]);
  const [configuration, setConfiguration] = useState<PTLProfileConfiguration | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<unknown>(null);
  const [discoveryRuns, setDiscoveryRuns] = useState<PTLEntityDiscoveryRun[]>([]);
  const [discoveryCandidates, setDiscoveryCandidates] = useState<PTLEntityDiscoveryCandidate[]>([]);
  const [discoveryTotal, setDiscoveryTotal] = useState<number | null>(null);
  const [discoveryLoading, setDiscoveryLoading] = useState(false);
  const [discoveryError, setDiscoveryError] = useState<unknown>(null);
  const [openingSubjectId, setOpeningSubjectId] = useState<string | null>(null);
  const [isNavigationPending, startNavigation] = useTransition();
  const router = useRouter();

  const refreshSubjects = useCallback(async (preferredId?: string | null) => {
    setRefreshing(true);
    setLoadError(null);
    try {
      const result = await listPTLSubjects(workspaceId);
      const scoped = result.items.filter((item) => item.workspace_id === workspaceId);
      setSubjects(scoped);
      setSelectedSubjectId((current) => {
        if (preferredId && scoped.some((item) => item.subject_id === preferredId)) return preferredId;
        if (current && scoped.some((item) => item.subject_id === current)) return current;
        return scoped.find((item) => item.profile_status === "ACTIVE")?.subject_id ?? scoped[0]?.subject_id ?? null;
      });
    } catch (failure) {
      setLoadError(failure);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void refreshSubjects(null);
  }, [refreshSubjects]);

  const selectedSubject = useMemo(
    () => subjects.find((subject) => subject.subject_id === selectedSubjectId) ?? null,
    [subjects, selectedSubjectId],
  );

  const filteredSubjects = useMemo(
    () => filterType === "ALL" ? subjects : subjects.filter((subject) => subject.subject_type === filterType),
    [subjects, filterType],
  );

  const subjectCounts = useMemo(() => ({
    institution: subjects.filter((subject) => subject.subject_type === "INSTITUTION").length,
    fund: subjects.filter((subject) => subject.subject_type === "FUND").length,
    strategy: subjects.filter((subject) => subject.subject_type === "STRATEGY").length,
    account: subjects.filter((subject) => subject.subject_type === "ACCOUNT").length,
  }), [subjects]);

  useEffect(() => {
    if (!selectedSubject) {
      setRelationships([]);
      setConfiguration(null);
      setDetailLoading(false);
      setDiscoveryLoading(false);
      setDetailError(null);
      setDiscoveryRuns([]);
      setDiscoveryCandidates([]);
      setDiscoveryTotal(null);
      setDiscoveryError(null);
      return;
    }

    let current = true;
    setDetailLoading(true);
    setDetailError(null);
    setDiscoveryError(null);
    setDiscoveryRuns([]);
    setDiscoveryCandidates([]);
    setDiscoveryTotal(null);
    setDiscoveryLoading(selectedSubject.subject_type === "INSTITUTION" && Boolean(selectedSubject.iec_institutional_profile_id));

    Promise.all([
      selectedSubject.subject_type === "ACCOUNT"
        ? Promise.resolve({ items: [] as PTLRelationship[] })
        : listPTLRelationships(workspaceId, selectedSubject.subject_id),
      getPTLProfileConfiguration(workspaceId, selectedSubject.subject_id),
      selectedSubject.subject_type === "ACCOUNT" && !selectedSubject.account_identity
        ? getPTLSubject(workspaceId, selectedSubject.subject_id)
        : Promise.resolve(null),
    ]).then(([relationResult, configResult, accountDetail]) => {
      if (!current) return;
      setRelationships(relationResult.items);
      setConfiguration(configResult);
      if (accountDetail?.account_identity) {
        setSubjects((items) => items.map((item) => (
          item.subject_id === selectedSubject.subject_id
            ? { ...item, account_identity: accountDetail.account_identity }
            : item
        )));
      }
    }).catch((failure) => {
      if (current) setDetailError(failure);
    }).finally(() => {
      if (current) setDetailLoading(false);
    });

    if (selectedSubject.subject_type === "INSTITUTION" && selectedSubject.iec_institutional_profile_id) {
      Promise.all([
        listPTLEntityDiscoveryRuns(workspaceId, selectedSubject.subject_id, 1, 5),
        listPTLEntityDiscoveryCandidates(workspaceId, selectedSubject.subject_id, { page: 1, page_size: 5 }),
      ]).then(([runResult, candidateResult]) => {
        if (!current) return;
        setDiscoveryRuns(runResult.items);
        setDiscoveryCandidates(candidateResult.items);
        setDiscoveryTotal(candidateResult.total);
      }).catch((failure) => {
        if (current) setDiscoveryError(failure);
      }).finally(() => {
        if (current) setDiscoveryLoading(false);
      });
    }

    return () => { current = false; };
  }, [workspaceId, selectedSubject]);

  const activeRelationships = relationships.filter((relationship) => relationship.status === "ACTIVE");

  const openSelectedProfile = useCallback(() => {
    if (!selectedSubject || selectedSubject.profile_status !== "ACTIVE" || openingSubjectId) return;
    const destination = `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access/${encodeURIComponent(selectedSubject.subject_id)}`;
    setOpeningSubjectId(selectedSubject.subject_id);
    startNavigation(() => router.push(destination));
  }, [openingSubjectId, router, selectedSubject, workspaceId]);

  return (
    <div className="space-y-6">
      <header className="overflow-hidden rounded-2xl bg-gradient-to-r from-slate-950 via-blue-950 to-slate-900 px-5 py-6 text-white shadow-sm sm:px-7">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-3xl">
            <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.18em] text-blue-200">
              <ShieldCheck className="h-4 w-4" /> Public Trust Layer · Institutional Profile Access
            </div>
            <h1 className="mt-3 text-2xl font-semibold tracking-tight sm:text-3xl">Institutional Profile Access</h1>
            <p className="mt-2 max-w-2xl text-sm leading-6 text-blue-100/90">
              Select an existing institution, fund, strategy or account profile to inspect its governed identity and open its internal presentation.
            </p>
          </div>
          <Link href={`/workspace/${workspaceId}/public-trust-layer/fund-institution-strategy-profile`} className="inline-flex items-center gap-2 rounded-xl border border-white/25 bg-white/10 px-3 py-2 text-xs font-semibold text-white hover:bg-white/15">
            <ArrowRight className="h-3.5 w-3.5 rotate-180" /> Profile Foundation
          </Link>
        </div>
        <div className="mt-5 flex flex-wrap items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-blue-100">
          <span className="rounded-full border border-white/20 bg-white/10 px-3 py-1.5">Workspace {workspaceId}</span>
          <span className="rounded-full border border-white/20 bg-white/10 px-3 py-1.5">Internal profile access</span>
          <span className="rounded-full border border-emerald-300/30 bg-emerald-400/10 px-3 py-1.5 text-emerald-100">No public disclosure</span>
        </div>
      </header>

      {loadError ? <WorkspaceRequestFailureNotice error={loadError} areaLabel="institutional profile subjects" onRetry={() => void refreshSubjects(selectedSubjectId)} /> : null}

      <SectionFrame
        number="01"
        eyebrow="Subject architecture"
        title="Four distinct subjects. Shared governed infrastructure."
        description="Institution, fund, strategy and account identities remain separate PTL subject records. Account identity is anchored to Institutional Source Topology; BrokerAccount reconciliation is not inferred."
      >
        <div className="grid gap-3 md:grid-cols-4">
          <article className="rounded-xl border border-slate-200 border-l-4 border-l-teal-600 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-900"><Landmark className="h-4 w-4 text-teal-700" /> Institution</div>
              <span className="text-2xl font-semibold tabular-nums text-slate-950">{loading ? "—" : subjectCounts.institution}</span>
            </div>
            <p className="mt-2 text-xs leading-5 text-slate-500">Identity, ownership, leadership and governance context.</p>
          </article>
          <article className="rounded-xl border border-slate-200 border-l-4 border-l-blue-600 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-900"><Building2 className="h-4 w-4 text-blue-700" /> Fund</div>
              <span className="text-2xl font-semibold tabular-nums text-slate-950">{loading ? "—" : subjectCounts.fund}</span>
            </div>
            <p className="mt-2 text-xs leading-5 text-slate-500">Vehicle structure, investment operations and fund context.</p>
          </article>
          <article className="rounded-xl border border-slate-200 border-l-4 border-l-violet-600 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-900"><Database className="h-4 w-4 text-violet-700" /> Account</div>
              <span className="text-2xl font-semibold tabular-nums text-slate-950">{loading ? "—" : subjectCounts.account}</span>
            </div>
            <p className="mt-2 text-xs leading-5 text-slate-500">Canonical workspace identity, provider context and authoritative source bindings.</p>
          </article>
          <article className="rounded-xl border border-slate-200 border-l-4 border-l-amber-500 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-900"><Target className="h-4 w-4 text-amber-700" /> Strategy</div>
              <span className="text-2xl font-semibold tabular-nums text-slate-950">{loading ? "—" : subjectCounts.strategy}</span>
            </div>
            <p className="mt-2 text-xs leading-5 text-slate-500">Mandate, investment thesis, process and risk framework.</p>
          </article>
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-950 px-4 py-3 text-white">
          <div>
            <p className="text-xs font-semibold">Shared governed evidence and claim infrastructure</p>
            <p className="mt-1 text-[11px] leading-5 text-slate-300">Canonical claims, evidence, Trust Intelligence assessments and market context remain owned by their respective TTL domains.</p>
          </div>
          <ShieldCheck className="h-5 w-5 shrink-0 text-slate-300" aria-hidden="true" />
        </div>
      </SectionFrame>

      <SectionFrame
        number="02"
        eyebrow="Review framework"
        title="Profile review depth"
        description="Three complementary inspection lenses can inform a profile. They are not completion states, scores, verification outcomes or a substitute for authoritative domain assessments."
      >
        <div className="grid gap-3 md:grid-cols-3">
          <article className="rounded-xl border border-slate-200 border-t-4 border-t-teal-600 bg-white p-4">
            <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-teal-700">01 · Screening</div>
            <h3 className="mt-2 text-sm font-semibold text-slate-950">Understand the subject</h3>
            <p className="mt-1 text-xs leading-5 text-slate-600">Establish identity, scope and declared characteristics.</p>
          </article>
          <article className="rounded-xl border border-slate-200 border-t-4 border-t-blue-600 bg-white p-4">
            <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-blue-700">02 · Evidence assessment</div>
            <h3 className="mt-2 text-sm font-semibold text-slate-950">Understand what supports the profile</h3>
            <p className="mt-1 text-xs leading-5 text-slate-600">Consider supporting records, provenance and limitations.</p>
          </article>
          <article className="rounded-xl border border-slate-200 border-t-4 border-t-amber-500 bg-white p-4">
            <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-amber-700">03 · Deeper due diligence</div>
            <h3 className="mt-2 text-sm font-semibold text-slate-950">Investigate the details</h3>
            <p className="mt-1 text-xs leading-5 text-slate-600">Examine governance, operations, dependencies and material context.</p>
          </article>
        </div>
        <p className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-[11px] leading-5 text-slate-600">Profile preparation does not establish that any review has been completed. Assessment outcomes must be supplied by their authoritative TTL domains.</p>
      </SectionFrame>

      <SectionFrame
        number="03"
        eyebrow="Subject directory and source discovery"
        title="Profile subjects and entity discovery workspace"
        description="Browse existing PTL subject records, inspect their current governed context and open an eligible active subject in its institutional presentation."
      >
        <div className="grid min-w-0 gap-4 xl:grid-cols-[minmax(280px,0.82fr)_minmax(0,1.7fr)]">
          <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
            <div className="flex items-center justify-between gap-2 px-1 pb-3">
              <div>
                <h3 className="text-sm font-semibold text-slate-950">Profile subjects</h3>
                <p className="mt-1 text-[11px] text-slate-500">Existing workspace subject records.</p>
              </div>
              <button type="button" onClick={() => void refreshSubjects(selectedSubjectId)} disabled={refreshing} aria-label="Refresh profile subjects" className="rounded-lg border border-slate-300 bg-white p-2 text-slate-600 hover:bg-slate-100 disabled:opacity-50">
                <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
              </button>
            </div>
            <div className="mb-3 flex flex-wrap gap-1.5" role="group" aria-label="Filter profile subjects by type">
              {SUBJECT_TYPES.map((option) => (
                <button key={option.value} type="button" onClick={() => setFilterType(option.value)} aria-pressed={filterType === option.value} className={`rounded-full border px-2.5 py-1.5 text-[10px] font-semibold transition ${filterType === option.value ? "border-slate-900 bg-slate-950 text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100"}`}>
                  {option.label}
                </button>
              ))}
            </div>
            {loading ? (
              <div className="flex items-center gap-2 px-2 py-8 text-xs text-slate-500"><LoaderCircle className="h-4 w-4 animate-spin" /> Loading profile subjects…</div>
            ) : filteredSubjects.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-300 bg-white px-4 py-8 text-center">
                <CircleAlert className="mx-auto h-5 w-5 text-slate-400" />
                <p className="mt-2 text-xs font-semibold text-slate-800">No matching profile subjects</p>
                <p className="mt-1 text-[11px] leading-5 text-slate-500">Create or authorize the relevant subject in Profile Foundation first.</p>
              </div>
            ) : (
              <div className="max-h-[34rem] space-y-2 overflow-y-auto pr-1">
                {filteredSubjects.map((subject) => (
                  <button key={subject.subject_id} type="button" onClick={() => setSelectedSubjectId(subject.subject_id)} aria-pressed={selectedSubjectId === subject.subject_id} className={`w-full rounded-xl border p-3 text-left transition ${selectedSubjectId === subject.subject_id ? "border-slate-900 bg-white shadow-sm ring-1 ring-slate-900/5" : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"}`}>
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex min-w-0 items-start gap-2">
                        <span className="mt-0.5 rounded-lg bg-slate-100 p-2">{subjectIcon(subject.subject_type)}</span>
                        <div className="min-w-0">
                          <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-500">{typeLabel(subject.subject_type)} · {formatPtlDisplayLabel(subject.profile_status)}</div>
                          <div className="mt-1 break-words text-sm font-semibold text-slate-950 [overflow-wrap:anywhere]">{subject.display_name}</div>
                          <div className="mt-1 text-[10px] text-slate-500">Version {subject.version}{subject.iec_institutional_profile_id ? " · IEC identity linked" : ""}</div>
                        </div>
                      </div>
                      <span className={`shrink-0 rounded-full border px-2 py-1 text-[9px] font-bold uppercase tracking-wide ${statusClass(subject.profile_status)}`}>{subject.profile_status}</span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="min-w-0 space-y-4">
            {selectedSubject ? (
              <>
                <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                  <div className="flex flex-wrap items-start justify-between gap-3 bg-gradient-to-r from-slate-950 to-blue-950 px-4 py-4 text-white">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.15em] text-blue-200">{subjectIcon(selectedSubject.subject_type)} {typeLabel(selectedSubject.subject_type)} profile subject</div>
                      <h3 className="mt-2 break-words text-lg font-semibold [overflow-wrap:anywhere]">{selectedSubject.display_name}</h3>
                      <p className="mt-1 text-[11px] text-blue-100">{selectedSubject.legal_name || "Legal name not declared"} · Profile version {selectedSubject.version}</p>
                    </div>
                    <span className={`rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide ${selectedSubject.profile_status === "ACTIVE" ? "border-emerald-300/30 bg-emerald-400/10 text-emerald-100" : "border-white/20 bg-white/10 text-white"}`}>{formatPtlDisplayLabel(selectedSubject.profile_status)}</span>
                  </div>
                  <div className="grid gap-3 p-4 sm:grid-cols-2 xl:grid-cols-4">
                    <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Subject type</div><div className="mt-1 text-xs font-semibold text-slate-900">{typeLabel(selectedSubject.subject_type)}</div></div>
                    {selectedSubject.subject_type === "ACCOUNT" ? (
                      <>
                        <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Provider</div><div className="mt-1 break-words text-xs font-semibold text-slate-900">{selectedSubject.account_identity?.provider_name ?? "Not available"}</div></div>
                        <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Environment</div><div className="mt-1 text-xs font-semibold text-slate-900">{formatPtlDisplayLabel(selectedSubject.account_identity?.environment ?? "UNKNOWN")}</div></div>
                        <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Identity state</div><div className="mt-1 text-xs font-semibold text-slate-900">{formatPtlDisplayLabel(selectedSubject.account_identity?.identity_state ?? "NOT AVAILABLE")}</div></div>
                      </>
                    ) : (
                      <>
                        <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Jurisdiction</div><div className="mt-1 break-words text-xs font-semibold text-slate-900">{selectedSubject.jurisdiction || "Not declared"}</div></div>
                        <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">IEC association</div><div className="mt-1 text-xs font-semibold text-slate-900">{selectedSubject.iec_institutional_profile_id ? "Identity linked" : "Not linked"}</div></div>
                        <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Active relationships</div><div className="mt-1 text-xs font-semibold tabular-nums text-slate-900">{detailLoading ? "—" : activeRelationships.length}</div></div>
                      </>
                    )}
                  </div>
                  {selectedSubject.subject_type === "ACCOUNT" ? (
                    <div className="grid gap-3 border-t border-slate-100 p-4 sm:grid-cols-2 xl:grid-cols-4">
                      <div><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Provider account reference</div><div className="mt-1 font-mono text-xs font-semibold text-slate-900">{selectedSubject.account_identity?.provider_account_id_masked ?? "Not available"}</div></div>
                      <div><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Platform / currency</div><div className="mt-1 text-xs font-semibold text-slate-900">{selectedSubject.account_identity?.platform ?? "Not declared"} / {selectedSubject.account_identity?.currency ?? "Not declared"}</div></div>
                      <div><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Active authoritative bindings</div><div className="mt-1 text-xs font-semibold tabular-nums text-slate-900">{selectedSubject.account_identity?.active_authoritative_binding_count ?? "—"}</div></div>
                      <div><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Broker account reconciliation</div><div className="mt-1 text-xs font-semibold text-slate-900">Not established</div></div>
                    </div>
                  ) : null}
                  <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-4 py-3">
                    <p className="max-w-xl text-[10px] leading-5 text-slate-500">Opening a profile is an internal viewing action. It does not activate, verify, approve, publish or grant external access to the subject.</p>
                    {selectedSubject.profile_status === "ACTIVE" && selectedSubject.subject_type !== "ACCOUNT" ? (
                      <Link
                        href={`/workspace/${workspaceId}/public-trust-layer/institutional-profile-access/${encodeURIComponent(selectedSubject.subject_id)}/pillars`}
                        className="inline-flex items-center gap-2 rounded-xl border border-blue-200 bg-blue-50 px-3 py-2.5 text-[10px] font-semibold text-blue-800 hover:bg-blue-100"
                      >
                        <Layers3 className="h-3.5 w-3.5" aria-hidden="true" /> Twelve pillar profiles
                      </Link>
                    ) : null}
                    {selectedSubject.profile_status === "ACTIVE" && selectedSubject.subject_type !== "ACCOUNT" ? (
                      <Link
                        href={`/workspace/${workspaceId}/public-trust-layer/institutional-profile-access/${encodeURIComponent(selectedSubject.subject_id)}/pillars`}
                        className="inline-flex items-center gap-2 rounded-xl border border-blue-200 bg-blue-50 px-3 py-2.5 text-[10px] font-semibold text-blue-800 hover:bg-blue-100"
                      >
                        <Layers3 className="h-3.5 w-3.5" aria-hidden="true" /> Twelve pillar profiles
                      </Link>
                    ) : null}
                    {selectedSubject.profile_status === "ACTIVE" ? (
                      <button
                        type="button"
                        onClick={openSelectedProfile}
                        disabled={Boolean(openingSubjectId) || isNavigationPending}
                        aria-live="polite"
                        className="inline-flex items-center gap-2 rounded-xl bg-blue-700 px-4 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-blue-800 disabled:cursor-wait disabled:opacity-70"
                      >
                        {openingSubjectId === selectedSubject.subject_id || isNavigationPending ? (
                          <><LoaderCircle className="h-3.5 w-3.5 animate-spin" /> Opening {typeLabel(selectedSubject.subject_type)} Profile...</>
                        ) : (
                          <>Open {typeLabel(selectedSubject.subject_type)} Profile <ArrowRight className="h-3.5 w-3.5" /></>
                        )}
                      </button>
                    ) : (
                      <span className="inline-flex max-w-xs items-center gap-2 rounded-xl border border-slate-200 bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-500" title="Activate the subject in Profile Foundation before opening its presentation.">
                        <ShieldCheck className="h-3.5 w-3.5 shrink-0" /> Complete setup and activate in Profile Foundation
                      </span>
                    )}
                  </div>
                </div>

                {detailError ? <WorkspaceRequestFailureNotice error={detailError} areaLabel="selected profile context" onRetry={() => void refreshSubjects(selectedSubject.subject_id)} /> : null}

                <div className="grid gap-4 lg:grid-cols-2">
                  {selectedSubject.subject_type !== "ACCOUNT" ? (
                  <section className="rounded-xl border border-slate-200 bg-white p-4">
                    <div className="flex items-center gap-2"><Network className="h-4 w-4 text-blue-700" /><h4 className="text-xs font-semibold text-slate-900">Subject relationships</h4></div>
                    {detailLoading ? <p className="mt-3 text-[11px] text-slate-500">Loading governed relationships…</p> : activeRelationships.length === 0 ? <p className="mt-3 text-[11px] leading-5 text-slate-500">No active relationships are recorded for this subject.</p> : (
                      <div className="mt-3 space-y-2">
                        {activeRelationships.slice(0, 5).map((relationship) => {
                          const source = subjects.find((item) => item.subject_id === relationship.source_subject_id);
                          const target = subjects.find((item) => item.subject_id === relationship.target_subject_id);
                          return (
                            <div key={relationship.relationship_id} className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2">
                              <div className="break-words text-[11px] font-semibold text-slate-800">{source?.display_name ?? "Subject"} <ArrowRight className="mx-1 inline h-3 w-3 text-slate-400" /> {target?.display_name ?? "Subject"}</div>
                              <div className="mt-1 text-[10px] text-slate-500">{formatPtlDisplayLabel(relationship.relationship_type)} · From {formatDate(relationship.effective_from)}</div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                    <Link href={`/workspace/${workspaceId}/public-trust-layer/fund-institution-strategy-profile`} className="mt-3 inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:underline">Manage relationships in Profile Foundation <ArrowRight className="h-3 w-3" /></Link>
                  </section>
                  ) : null}

                  <section className="rounded-xl border border-slate-200 bg-white p-4">
                    <div className="flex items-center gap-2"><FileSearch className="h-4 w-4 text-blue-700" /><h4 className="text-xs font-semibold text-slate-900">{selectedSubject.subject_type === "ACCOUNT" ? "Account source topology" : "Entity discovery context"}</h4></div>
                    {selectedSubject.subject_type === "ACCOUNT" ? (
                      <div className="mt-3 space-y-2 text-[11px] leading-5 text-slate-600">
                        <p>Account identity and source bindings are read from Institutional Source Topology. PTL does not infer parent institutions, merge broker account identifiers, or expose connection credentials.</p>
                        <p>{selectedSubject.account_identity?.active_provider_connection_count ?? 0} active provider-connection bindings · {selectedSubject.account_identity?.active_provider_source_context_count ?? 0} active provider-source-context bindings.</p>
                        <p>Native provider/server reconciliation with BrokerAccount remains unestablished.</p>
                      </div>
                    ) : selectedSubject.subject_type !== "INSTITUTION" ? (
                      <p className="mt-3 text-[11px] leading-5 text-slate-500">Fund and strategy candidates are discovered from an IEC-linked institution subject. Select the governing institution to inspect its discovery context.</p>
                    ) : !selectedSubject.iec_institutional_profile_id ? (
                      <p className="mt-3 text-[11px] leading-5 text-slate-500">No IEC identity is linked to this institution subject. Link an existing IEC institutional identity in Profile Foundation to make its read-only registry discovery context available.</p>
                    ) : discoveryLoading ? (
                      <div className="mt-3 flex items-center gap-2 text-[11px] text-slate-500"><LoaderCircle className="h-3.5 w-3.5 animate-spin" /> Loading institution-scoped discovery…</div>
                    ) : discoveryError ? (
                      <WorkspaceRequestFailureNotice error={discoveryError} areaLabel="institution entity discovery context" onRetry={() => void refreshSubjects(selectedSubject.subject_id)} />
                    ) : (
                      <>
                        <div className="mt-3 grid grid-cols-3 gap-2">
                          <div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Candidates</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{discoveryTotal ?? 0}</div></div>
                          <div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Recent runs</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{discoveryRuns.length}</div></div>
                          <div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Recent conflicts</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{discoveryRuns[0]?.conflict_count ?? "—"}</div></div>
                        </div>
                        {discoveryCandidates.length > 0 ? (
                          <div className="mt-3 space-y-1.5">
                            {discoveryCandidates.slice(0, 3).map((candidate) => (
                              <div key={candidate.candidate_id} className="flex items-start justify-between gap-2 rounded-lg border border-slate-100 px-2.5 py-2">
                                <div className="min-w-0"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{formatPtlDisplayLabel(candidate.entity_kind)}</div><div className="mt-0.5 break-words text-[10px] font-semibold text-slate-800">{candidate.candidate_display_name || candidate.candidate_legal_name || "Unnamed candidate"}</div></div>
                                <span className="shrink-0 text-[9px] text-slate-500">{formatPtlDisplayLabel(candidate.candidate_status)}</span>
                              </div>
                            ))}
                          </div>
                        ) : <p className="mt-2 text-[10px] leading-5 text-slate-500">No discovery candidates are currently returned for this institution.</p>}
                      </>
                    )}
                    {selectedSubject.subject_type === "INSTITUTION" ? (
                      <Link href={`/workspace/${workspaceId}/public-trust-layer/fund-institution-strategy-profile`} className="mt-3 inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:underline">Open discovery management <ArrowRight className="h-3 w-3" /></Link>
                    ) : null}
                  </section>
                </div>

                <section className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="flex items-center justify-between gap-3">
                    <div><h4 className="text-xs font-semibold text-slate-900">Configured profile sections</h4><p className="mt-1 text-[10px] text-slate-500">Configuration reflects the internal draft structure, not completed disclosure content.</p></div>
                    <span className="text-[10px] font-semibold text-slate-500">{configuration ? `${configuration.included_sections.length} selected` : "—"}</span>
                  </div>
                  {detailLoading ? <p className="mt-3 text-[11px] text-slate-500">Loading profile configuration…</p> : configuration?.included_sections.length ? (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {configuration.section_order.filter((section) => configuration.included_sections.includes(section)).map((section) => <span key={section} className="inline-flex items-center gap-1 rounded-full border border-blue-100 bg-blue-50 px-2.5 py-1.5 text-[10px] font-medium text-blue-800"><CheckCircle2 className="h-3 w-3" /> {formatPtlDisplayLabel(section)}</span>)}
                    </div>
                  ) : <p className="mt-3 text-[11px] text-slate-500">No profile sections are selected in the current configuration, or configuration is unavailable.</p>}
                </section>
              </>
            ) : (
              <div className="flex min-h-80 flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-slate-50 px-5 text-center">
                <CircleAlert className="h-7 w-7 text-slate-400" />
                <h3 className="mt-3 text-sm font-semibold text-slate-900">Select a profile subject</h3>
                <p className="mt-1 max-w-sm text-xs leading-5 text-slate-500">Choose an existing institution, fund, strategy or account to inspect its profile context and access eligibility.</p>
              </div>
            )}
          </div>
        </div>
      </SectionFrame>

      <footer className="rounded-xl border border-blue-200 bg-blue-50/60 px-4 py-3 text-[11px] leading-5 text-blue-950">
        <div className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" /><p>Profile Access is an internal presentation entry point. PTL account identity is anchored to Institutional Source Topology; BrokerAccount reconciliation, evidence discovery, active lifecycle state, Trust Intelligence assessment and public publication remain separate governance facts.</p></div>
      </footer>
    </div>
  );
}
