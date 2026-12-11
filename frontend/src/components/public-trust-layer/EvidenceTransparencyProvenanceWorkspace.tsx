"use client";

import { type FormEvent, type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import Navbar from "@/components/Navbar";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import {
  FileSearch,
  Fingerprint,
  GitBranch,
  Info,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Database,
  ChevronDown,
} from "lucide-react";
import {
  getPTLClaimEvidenceTransparency,
  listPTLPublicClaims,
  type PTLClaimEvidenceTransparency,
  type PTLPublicClaimRecord,
} from "@/lib/public-trust-layer-api";

type Props = { workspaceId: number };

function display(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not supplied";
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "Not supplied";
  return String(value).replaceAll("_", " ");
}

function dateDisplay(value: string | null | undefined): string {
  if (!value) return "Not supplied";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function ratioDisplay(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "Not supplied";
  return `${(value * 100).toFixed(1)}%`;
}

function Panel({
  title,
  children,
  collapsible = false,
  defaultOpen = true,
  summaryText,
}: {
  title: string;
  children: ReactNode;
  collapsible?: boolean;
  defaultOpen?: boolean;
  summaryText?: string;
}) {
  if (collapsible) {
    return (
      <details open={defaultOpen} className="group rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 [&::-webkit-details-marker]:hidden">
          <span role="heading" aria-level={2} className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{title}</span>
          <span className="flex min-w-0 items-center gap-3">
            {summaryText ? <span className="max-w-[52vw] truncate text-right text-[10px] text-slate-500 md:max-w-sm">{summaryText}</span> : null}
            <ChevronDown aria-hidden="true" className="h-4 w-4 shrink-0 text-slate-500 transition-transform group-open:rotate-180" />
          </span>
        </summary>
        <div className="mt-3">{children}</div>
      </details>
    );
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{title}</h2>
      <div className="mt-3">{children}</div>
    </section>
  );
}

function Metric({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
      <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-lg font-semibold text-slate-950">{value}</div>
      {detail ? <div className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</div> : null}
    </div>
  );
}

function EvidenceRecord({ item, index }: { item: PTLClaimEvidenceTransparency["evidence_relationships"]["items"][number]; index: number }) {
  return (
    <details className="group rounded-xl border border-slate-200 bg-white">
      <summary className="flex cursor-pointer list-none items-start justify-between gap-3 p-4 [&::-webkit-details-marker]:hidden">
        <span className="block min-w-0">
          <span className="block text-[10px] font-bold uppercase tracking-wide text-slate-500">Evidence record {index + 1}</span>
          <span role="heading" aria-level={3} className="mt-1 block text-sm font-semibold text-slate-950">{display(item.evidence_type)}</span>
          <span className="mt-1 block text-[11px] text-slate-600">Registry lifecycle: {display(item.registry_lifecycle)} · Evidence version: {display(item.registry_evidence_version)}</span>
        </span>
        <span className="flex shrink-0 items-center gap-2">
          <span className="rounded-full border border-slate-300 bg-slate-50 px-2.5 py-1 text-[10px] font-semibold text-slate-700">{display(item.relationship.type)}</span>
          <ChevronDown aria-hidden="true" className="h-4 w-4 text-slate-500 transition-transform group-open:rotate-180" />
        </span>
      </summary>
      <div className="border-t border-slate-100 p-4">
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          <div>
            <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Source attribution</div>
            <div className="mt-1 text-xs font-semibold text-slate-900">{item.source.provider_name ?? "Provider not identified"}</div>
            <div className="mt-0.5 text-xs text-slate-600">Platform: {item.source.provider_platform ?? "Not supplied"}</div>
            <div className="mt-1 text-[10px] text-slate-500">Source context: {display(item.source.status)}</div>
            <div className="mt-1 text-[10px] text-slate-500">Provider Source Context: {display(item.source.provider_source_context_detail)}</div>
          </div>
          <div>
            <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Acquisition and lineage</div>
            <div className="mt-1 text-xs text-slate-700">Engines: {item.provenance.acquisition_engines.length ? item.provenance.acquisition_engines.join(", ") : "Not recorded"}</div>
            <div className="mt-1 text-xs text-slate-700">Methods: {item.provenance.acquisition_methods.length ? item.provenance.acquisition_methods.join(", ") : "Not recorded"}</div>
            <div className="mt-1 text-xs text-slate-700">Transformation: {item.provenance.transformation_status.replaceAll("_", " ")}</div>
            {Object.entries(item.provenance.transformation).map(([key, value]) => (
              <div key={key} className="mt-0.5 text-[10px] text-slate-500">{key.replaceAll("_", " ")}: {display(value)}</div>
            ))}
            <div className="mt-1 text-[10px] text-slate-500">Provenance received: {dateDisplay(item.provenance.provenance_received_at)}</div>
            <div className="text-[10px] text-slate-500">Source observed: {dateDisplay(item.provenance.source_observed_at)}</div>
          </div>
          <div>
            <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Integrity and version</div>
            <div className="mt-1 flex items-center gap-1.5 text-xs text-slate-800"><Fingerprint className="h-3.5 w-3.5" />{item.integrity.fingerprint_prefix ? `${item.integrity.algorithm} · ${item.integrity.fingerprint_prefix}…` : "Integrity reference unavailable"}</div>
            <p className="mt-1 text-[10px] leading-4 text-slate-500">{item.integrity.semantic_limit}</p>
            <div className="mt-2 text-[10px] text-slate-500">Registry registered: {dateDisplay(item.timestamps.registry_registered_at)}</div>
            <div className="mt-1 text-[10px] text-slate-500">History: {display(item.version_history.supersession_chain_status)}</div>
          </div>
        </div>
        <div className="mt-3 rounded-lg border border-blue-100 bg-blue-50/60 px-3 py-2 text-[11px] leading-5 text-blue-950">
          {item.relationship.interpretation}
        </div>
      </div>
    </details>
  );
}

export default function EvidenceTransparencyProvenanceWorkspace({ workspaceId }: Props) {
  const [claims, setClaims] = useState<PTLPublicClaimRecord[]>([]);
  const [searchInput, setSearchInput] = useState("");
  const [activeSearch, setActiveSearch] = useState("");
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [hasNext, setHasNext] = useState(false);
  const [claimTotal, setClaimTotal] = useState(0);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [projection, setProjection] = useState<PTLClaimEvidenceTransparency | null>(null);
  const [loadingClaims, setLoadingClaims] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadingProjection, setLoadingProjection] = useState(false);
  const [claimsError, setClaimsError] = useState<unknown>(null);
  const [projectionError, setProjectionError] = useState<unknown>(null);

  const selectedClaim = useMemo(
    () => claims.find((claim) => `${claim.claim.claim_id}:${claim.claim.version}` === selectedKey) ?? null,
    [claims, selectedKey],
  );

  const loadClaims = useCallback(async (search: string, cursor?: string | null, append = false) => {
    if (append) setLoadingMore(true);
    else setLoadingClaims(true);
    setClaimsError(null);
    try {
      const result = await listPTLPublicClaims(workspaceId, {
        search,
        pageSize: 50,
        sort: "NEWEST",
        cursor: cursor ?? null,
      });
      setClaims((current) => append ? [...current, ...result.items] : result.items);
      setNextCursor(result.next_cursor);
      setHasNext(result.has_next);
      setClaimTotal(result.total);
      setActiveSearch(search);
      if (!append && result.items.length === 0) {
        setSelectedKey(null);
        setProjection(null);
      }
    } catch (failure) {
      setClaimsError(failure);
      if (!append) setClaims([]);
    } finally {
      setLoadingClaims(false);
      setLoadingMore(false);
    }
  }, [workspaceId]);

  const loadProjection = useCallback(async (claimId: number, version: number) => {
    setLoadingProjection(true);
    setProjectionError(null);
    setProjection(null);
    try {
      const result = await getPTLClaimEvidenceTransparency(workspaceId, claimId, version);
      setProjection(result);
    } catch (failure) {
      setProjectionError(failure);
    } finally {
      setLoadingProjection(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void loadClaims("");
  }, [loadClaims]);

  const submitSearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSelectedKey(null);
    setProjection(null);
    void loadClaims(searchInput.trim());
  };

  const selectClaim = (claim: PTLPublicClaimRecord) => {
    const key = `${claim.claim.claim_id}:${claim.claim.version}`;
    setSelectedKey(key);
    void loadProjection(claim.claim.claim_id, claim.claim.version);
  };

  const retrySelected = () => {
    if (selectedClaim) void loadProjection(selectedClaim.claim.claim_id, selectedClaim.claim.version);
  };

  return (
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={workspaceId} />
      <main className="mx-auto w-full max-w-[1500px] space-y-6 p-4 md:p-6">
        <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
            <GitBranch className="h-4 w-4" /> Evidence origin, coverage and limitations
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-[-0.035em] text-slate-950">Evidence Transparency & Provenance</h1>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">
            Inspect the evidence context recorded for an exact locked, public Claim Operations version. Canonical source evidence and its identifiers remain in Evidence Registry; this view presents a bounded disclosure projection.
          </p>
          <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/70 px-3 py-3 text-xs leading-5 text-amber-950">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
            <p>This is a workspace-internal Level 1 summary preview only. It is not approved for external disclosure, does not expose raw evidence, and does not activate authorized or restricted source inspection.</p>
          </div>
        </header>

        <div className="grid gap-5 xl:grid-cols-[minmax(320px,0.85fr)_minmax(0,1.7fr)]">
          <section className="space-y-4">
            <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-semibold text-slate-950">Eligible claim versions</h2>
                  <p className="mt-1 text-[11px] text-slate-500">Canonical Claim Operations records marked LOCKED and PUBLIC</p>
                </div>
                <button type="button" onClick={() => void loadClaims(activeSearch)} disabled={loadingClaims} className="rounded-lg border border-slate-300 p-2 text-slate-700 hover:bg-slate-50 disabled:opacity-50" aria-label="Refresh claims">
                  <RefreshCw className={`h-4 w-4 ${loadingClaims ? "animate-spin" : ""}`} />
                </button>
              </div>
              <form onSubmit={submitSearch} className="mt-4 flex gap-2">
                <label className="sr-only" htmlFor="ptl03-claim-search">Search claims</label>
                <input id="ptl03-claim-search" value={searchInput} onChange={(event) => setSearchInput(event.target.value)} placeholder="Search claim name or number" className="min-w-0 flex-1 rounded-xl border border-slate-300 px-3 py-2 text-xs text-slate-900 outline-none focus:border-slate-500" />
                <button type="submit" className="inline-flex items-center gap-1.5 rounded-xl border border-slate-800 bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-700">
                  <Search className="h-3.5 w-3.5" /> Search
                </button>
              </form>
            </div>

            {claimsError ? <WorkspaceRequestFailureNotice error={claimsError} areaLabel="canonical public claim versions" onRetry={() => void loadClaims(activeSearch)} /> : null}
            <div
              role="region"
              aria-label="Eligible claim versions list"
              tabIndex={0}
              className="space-y-2 xl:max-h-[calc(200vh-44rem)] xl:overflow-y-auto xl:overscroll-contain xl:pr-2"
            >
              <div className="sticky top-0 z-10 flex justify-between rounded-lg border border-slate-200 bg-slate-50/95 px-3 py-2 text-[10px] text-slate-500 shadow-sm backdrop-blur">
                <span>{claims.length} loaded</span><span>{claimTotal} matching versions</span>
              </div>
              {loadingClaims ? <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs text-slate-500">Loading canonical claim versions…</div> : null}
              {!loadingClaims && claims.length === 0 && !claimsError ? <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs text-slate-500">No LOCKED/PUBLIC claim versions are currently available for this workspace.</div> : null}
              {claims.map((claim) => {
                const key = `${claim.claim.claim_id}:${claim.claim.version}`;
                const active = selectedKey === key;
                return (
                  <button key={key} type="button" onClick={() => selectClaim(claim)} className={`w-full rounded-xl border p-4 text-left transition ${active ? "border-slate-700 bg-slate-100 shadow-sm" : "border-slate-200 bg-white hover:border-slate-400"}`}>
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">{display(claim.claim.claim_type)} · Claim #{claim.claim.claim_number ?? claim.claim.claim_id} · v{claim.claim.version}</div>
                        <div className="mt-1 truncate text-sm font-semibold text-slate-950">{claim.claim.name ?? "Untitled claim"}</div>
                        {claim.claim.institutional_question ? <div className="mt-1 line-clamp-2 text-[11px] leading-5 text-slate-600">{claim.claim.institutional_question}</div> : null}
                      </div>
                      <FileSearch className="mt-1 h-4 w-4 shrink-0 text-slate-500" />
                    </div>
                    <div className="mt-3 flex flex-wrap gap-2 text-[10px]">
                      <span className="rounded-full border border-slate-300 bg-white px-2 py-1 text-slate-700">{claim.claim_lifecycle.status}</span>
                      <span className="rounded-full border border-slate-300 bg-white px-2 py-1 text-slate-600">TVS: {display(claim.verification.state)}</span>
                    </div>
                  </button>
                );
              })}
              {hasNext && nextCursor ? (
                <button type="button" onClick={() => void loadClaims(activeSearch, nextCursor, true)} disabled={loadingMore} className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                  {loadingMore ? "Loading…" : "Load more claim versions"}
                </button>
              ) : null}
            </div>
          </section>

          <section className="min-w-0 space-y-4">
            {projectionError ? <WorkspaceRequestFailureNotice error={projectionError} areaLabel="canonical evidence transparency context" onRetry={retrySelected} /> : null}
            {loadingProjection ? <div className="rounded-2xl border border-slate-200 bg-white p-8 text-sm text-slate-500">Resolving the exact claim-version snapshot and canonical Registry references…</div> : null}
            {!loadingProjection && !projection && !projectionError ? (
              <div className="flex min-h-[280px] flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center">
                <FileSearch className="h-8 w-8 text-slate-400" />
                <h2 className="mt-3 text-sm font-semibold text-slate-900">Select a claim version</h2>
                <p className="mt-1 max-w-md text-xs leading-5 text-slate-500">The evidence summary will be assembled from the exact Claim Operations snapshot and workspace-scoped Evidence Registry records.</p>
              </div>
            ) : null}

            {projection ? (
              <>
                <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">{projection.claim.claim_type} · Claim #{projection.claim.claim_number ?? projection.claim.claim_id} · Version {projection.claim.version}</div>
                      <h2 className="mt-1 text-lg font-semibold text-slate-950">{projection.claim.name ?? "Untitled canonical claim"}</h2>
                      <p className="mt-1 text-[11px] text-slate-500">Snapshot: {projection.canonical_snapshot.snapshot_id ?? "Not supplied"} · Generated: {dateDisplay(projection.canonical_snapshot.generated_at)}</p>
                    </div>
                    <span className="rounded-full border border-amber-300 bg-amber-50 px-3 py-1.5 text-[10px] font-bold uppercase tracking-wide text-amber-900">Internal preview only</span>
                  </div>
                  <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    <Metric label="UCS references" value={String(projection.source_context.evidence_reference_candidates)} detail={`${projection.source_context.references_scanned} scanned`} />
                    <Metric label="Registry matched" value={String(projection.source_context.canonical_registry_records_matched)} detail={`${projection.source_context.records_projected} summarized`} />
                    <Metric label="Archived / withheld" value={String(projection.source_context.archived_records_withheld)} />
                    <Metric label="Resolution" value={display(projection.source_context.resolution_state)} detail={`${projection.source_context.unscanned_reference_candidates} unscanned by bound`} />
                  </div>
                </div>

                <div className="grid gap-4 lg:grid-cols-2">
                  <Panel
                    title="Observed evidence interval"
                    collapsible
                    defaultOpen={false}
                    summaryText={`${projection.observed_evidence_scope.evidence_types.length} evidence types · ${dateDisplay(projection.observed_evidence_scope.period.period_start)} – ${dateDisplay(projection.observed_evidence_scope.period.period_end)}`}
                  >
                    <div className="text-sm font-semibold text-slate-950">{dateDisplay(projection.observed_evidence_scope.period.period_start)} – {dateDisplay(projection.observed_evidence_scope.period.period_end)}</div>
                    <p className="mt-1 text-[10px] text-slate-500">This is the observed evidence period in the UCS snapshot, not the full declared claim scope.</p>
                    <div className="mt-3 min-h-[18rem] max-h-72 overflow-y-auto overscroll-contain rounded-lg border border-slate-200 bg-slate-50 p-2" role="region" aria-label="Observed evidence types" tabIndex={0}>
                      <div className="sticky top-0 z-10 -mx-1 -mt-1 mb-2 bg-slate-50/95 px-1 py-1 text-[10px] font-semibold text-slate-500 backdrop-blur">Evidence types · {projection.observed_evidence_scope.evidence_types.length}</div>
                      <div className="flex flex-wrap gap-2">
                        {projection.observed_evidence_scope.evidence_types.map((item) => <span key={item} className="rounded-full border border-slate-200 bg-white px-2 py-1 text-[10px] text-slate-700">{item}</span>)}
                        {!projection.observed_evidence_scope.evidence_types.length ? <span className="text-xs text-slate-500">No evidence types supplied.</span> : null}
                      </div>
                    </div>
                    <div className="mt-3 text-[11px] text-slate-600">UCS reported evidence records: {display(projection.observed_evidence_scope.evidence_count_reported_by_ucs)} · Sources: {display(projection.observed_evidence_scope.source_count_reported_by_ucs)}</div>
                    <div className="mt-1 text-[10px] text-slate-500">UCS scope resolution: {display(projection.observed_evidence_scope.resolution_status_reported_by_ucs)} · Generated: {dateDisplay(projection.observed_evidence_scope.generated_at)}</div>
                  </Panel>
                  <Panel
                    title="Coverage and freshness"
                    collapsible
                    defaultOpen={false}
                    summaryText={`${display(projection.coverage.assessment_state)} · ${display(projection.freshness.status)}`}
                  >
                    <div className="text-sm font-semibold text-slate-950">{display(projection.coverage.assessment_state)}</div>
                    <p className="mt-1 text-[10px] leading-4 text-slate-500">Authority: {display(projection.coverage.authority)} · Basis: {display(projection.coverage.basis)}</p>
                    <div className="mt-3 grid grid-cols-2 gap-2 text-[11px] text-slate-700">
                      <div>Coverage ratio: <strong>{ratioDisplay(projection.coverage.coverage_ratio)}</strong></div>
                      <div>Required ratio: <strong>{ratioDisplay(projection.coverage.required_evidence_coverage_ratio)}</strong></div>
                      <div>Eligible objects: <strong>{ratioDisplay(projection.coverage.eligible_object_coverage_ratio)}</strong></div>
                      <div>Eligible classes: <strong>{ratioDisplay(projection.coverage.eligible_evidence_class_coverage_ratio)}</strong></div>
                    </div>
                    <div className="mt-3 border-t border-slate-100 pt-3 text-[11px] text-slate-600">Freshness: {display(projection.freshness.status)}</div>
                    <div className="mt-1 text-[10px] text-slate-500">Latest Registry registration: {dateDisplay(projection.freshness.last_registry_registered_at)}</div>
                    <p className="mt-2 text-[10px] leading-4 text-slate-500">Ratios are copied from the canonical UCS snapshot where present; PTL does not turn record counts into a coverage classification or claim-sufficiency decision.</p>
                  </Panel>
                </div>

                <Panel
                  title="Evidence provenance and integrity register"
                  collapsible
                  defaultOpen={false}
                  summaryText={`${projection.evidence_relationships.items.length} projected records · details withheld until expanded`}
                >
                  {projection.evidence_relationships.items.length ? (
                    <div
                      role="region"
                      aria-label="Evidence provenance and integrity records"
                      tabIndex={0}
                      className="max-h-[140vh] min-h-[440px] space-y-3 overflow-y-auto overscroll-contain rounded-xl border border-slate-200 bg-slate-50/60 p-3 pr-2"
                    >
                      <div className="sticky top-0 z-10 -mx-1 -mt-1 flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white/95 px-3 py-2 text-[10px] text-slate-500 shadow-sm backdrop-blur">
                        <span className="font-semibold uppercase tracking-wide">Registry evidence records</span>
                        <span>{projection.evidence_relationships.items.length} records · select a record to inspect</span>
                      </div>
                      {projection.evidence_relationships.items.map((item, index) => <EvidenceRecord key={`${item.evidence_type}-${index}`} item={item} index={index} />)}
                    </div>
                  ) : (
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs text-slate-600">No eligible canonical Registry records could be projected from the exact observed-scope references. This does not establish that evidence is absent.</div>
                  )}
                </Panel>

                <Panel
                  title="Disclosure boundaries and limitations"
                  collapsible
                  defaultOpen={false}
                  summaryText="Internal preview · external access disabled"
                >
                  <div className="grid gap-3 md:grid-cols-2">
                    <div className="flex gap-2 text-xs leading-5 text-slate-700"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-slate-600" /><span>Canonical Registry IDs, provider-native identifiers, broker/account identifiers, synchronization IDs and raw payloads are withheld.</span></div>
                    <div className="flex gap-2 text-xs leading-5 text-slate-700"><Info className="mt-0.5 h-4 w-4 shrink-0 text-slate-600" /><span>Observed-scope membership is not a causal, proof or “supports” relationship.</span></div>
                    <div className="flex gap-2 text-xs leading-5 text-slate-700"><Fingerprint className="mt-0.5 h-4 w-4 shrink-0 text-slate-600" /><span>Hashes support integrity checking of a defined content representation; they do not establish truth, completeness or issuer authenticity.</span></div>
                    <div className="flex gap-2 text-xs leading-5 text-slate-700"><Database className="mt-0.5 h-4 w-4 shrink-0 text-slate-600" /><span>Registry evidence version numbers are shown. No predecessor/successor chain is claimed unless the canonical Registry owner supplies one.</span></div>
                  </div>
                  <ul className="mt-4 list-disc space-y-1 pl-5 text-[11px] leading-5 text-slate-600">
                    {projection.limitations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}
                  </ul>
                  <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/60 px-3 py-3 text-[11px] leading-5 text-amber-950">
                    <strong>Publication state:</strong> PTL publication not created. External access disabled. Level 2 authorized evidence inspection and Level 3 restricted source inspection remain unavailable until appropriate publication, resource, purpose and grant controls are implemented.
                  </div>
                </Panel>
              </>
            ) : null}
          </section>
        </div>
      </main>
    </div>
  );
}
