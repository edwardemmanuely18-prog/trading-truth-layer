"use client";

import { type FormEvent, type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertCircle,
  History,
  LockKeyhole,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import {
  getPTLClaimTrustIntelligenceDisclosure,
  listPTLPublicClaims,
  type PTLPublicClaimRecord,
  type PTLTrustIntelligenceDisclosure,
} from "@/lib/public-trust-layer-api";

type Props = { workspaceId: number };

function label(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not established";
  return String(value).replaceAll("_", " ");
}

function dateLabel(value: string | null | undefined): string {
  if (!value) return "Not supplied";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function Panel({ title, children, action, bodyClassName }: { title: string; children: ReactNode; action?: ReactNode; bodyClassName?: string }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{title}</h2>
        {action}
      </div>
      <div className={`mt-3 ${bodyClassName ?? ""}`}>{children}</div>
    </section>
  );
}

function Value({ name, value, detail }: { name: string; value: unknown; detail?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
      <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">{name}</div>
      <div className="mt-1 text-sm font-semibold text-slate-950">{label(value)}</div>
      {detail ? <div className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</div> : null}
    </div>
  );
}

function PillarRow({ item }: { item: PTLTrustIntelligenceDisclosure["pillar_states"][number] }) {
  return (
    <article className="rounded-xl border border-slate-200 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold text-slate-900">{label(item.pillar)}</h3>
        <span className="rounded-full border border-slate-300 bg-slate-50 px-2 py-1 text-[10px] font-semibold text-slate-700">{label(item.posture)}</span>
      </div>
      <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {([
          ["Snapshot", item.snapshot_state],
          ["Dependency", item.dependency_health],
          ["Analytics", item.analytics_state],
          ["Freshness", item.freshness_state],
          ["Coverage", item.coverage_state],
          ["Revalidation", item.revalidation_state],
        ] as const).map(([name, value]) => (
          <div key={name} className="text-[10px] text-slate-600"><span className="font-semibold text-slate-500">{name}:</span> {label(value)}</div>
        ))}
      </div>
      {item.limitations.length ? (
        <ul className="mt-2 list-disc space-y-1 pl-4 text-[10px] leading-4 text-slate-500">
          {item.limitations.map((text, index) => <li key={`${index}-${text}`}>{text}</li>)}
        </ul>
      ) : null}
    </article>
  );
}

export default function TrustIntelligenceDisclosureWorkspace({ workspaceId }: Props) {
  const [claims, setClaims] = useState<PTLPublicClaimRecord[]>([]);
  const [searchInput, setSearchInput] = useState("");
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [hasNext, setHasNext] = useState(false);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [projection, setProjection] = useState<PTLTrustIntelligenceDisclosure | null>(null);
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
      const result = await getPTLClaimTrustIntelligenceDisclosure(workspaceId, claimId, version);
      setProjection(result);
    } catch (failure) {
      setProjectionError(failure);
    } finally {
      setLoadingProjection(false);
    }
  }, [workspaceId]);

  useEffect(() => { void loadClaims(""); }, [loadClaims]);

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
    <main className="mx-auto w-full max-w-[1500px] space-y-6 p-4 md:p-6">
      <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
          <ShieldCheck className="h-4 w-4" /> Canonical assessment presentation
        </div>
        <h1 className="mt-2 text-2xl font-semibold tracking-[-0.035em] text-slate-950">Trust Intelligence Disclosure</h1>
        <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">
          Review the exact Trust Intelligence assessment associated with a locked, public Claim Operations version. TI remains the assessment authority; this workspace presents selected canonical states, methodology, coverage and history without recalculating them.
        </p>
        <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/70 px-3 py-3 text-xs leading-5 text-amber-950">
          <LockKeyhole className="mt-0.5 h-4 w-4 shrink-0" />
          <p><strong>Internal preview only.</strong> No Trust Intelligence disclosure approval, audience grant, PTL publication snapshot or external access is created here. Scores, bands, confidence dimensions and unapproved signals are withheld pending publication governance.</p>
        </div>
      </header>

      <div className="grid gap-5 xl:grid-cols-[minmax(320px,0.85fr)_minmax(0,1.6fr)]">
        <Panel title="Locked public claim versions" action={<span className="text-[10px] text-slate-500">Workspace scope</span>}>
          <form onSubmit={submitSearch} className="flex gap-2">
            <div className="relative min-w-0 flex-1">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input value={searchInput} onChange={(event) => setSearchInput(event.target.value)} placeholder="Search claims" className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-9 pr-3 text-xs outline-none focus:border-slate-500" />
            </div>
            <button type="submit" className="rounded-xl border border-slate-300 bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-700">Search</button>
          </form>
          <p className="mt-2 text-[10px] leading-4 text-slate-500">All locked, public Claim Operations versions remain visible. A Trust Intelligence assessment is presented only when its materialized workspace, claim and version identity matches this exact claim version; otherwise its availability remains not established.</p>
          {claimsError ? <div className="mt-3"><WorkspaceRequestFailureNotice error={claimsError} areaLabel="Trust Intelligence claim directory" /></div> : null}
          {loadingClaims ? <p className="py-8 text-center text-xs text-slate-500">Loading canonical claim records…</p> : null}
          {!loadingClaims && !claimsError && claims.length === 0 ? <p className="py-8 text-center text-xs text-slate-500">No locked, public Claim Operations claim versions were found in this workspace.</p> : null}
          <div
            role="region"
            aria-label="Locked public claim versions"
            tabIndex={0}
            className="mt-3 max-h-[65vh] min-h-48 overflow-y-auto overscroll-contain rounded-xl pr-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500"
          >
            <div className="space-y-2">
              {claims.map((claim) => {
                const key = `${claim.claim.claim_id}:${claim.claim.version}`;
                const selected = key === selectedKey;
                return (
                  <button key={key} type="button" onClick={() => selectClaim(claim)} className={`w-full rounded-xl border p-3 text-left transition ${selected ? "border-slate-700 bg-slate-100" : "border-slate-200 bg-white hover:border-slate-400"}`}>
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate text-xs font-semibold text-slate-950">{claim.claim.name ?? `Claim ${claim.claim.claim_number ?? claim.claim.claim_id}`}</div>
                        <div className="mt-1 text-[10px] text-slate-500">{label(claim.claim.claim_type)} · Version {claim.claim.version}</div>
                      </div>
                      <span className="shrink-0 rounded-full border border-slate-300 px-2 py-1 text-[9px] font-semibold text-slate-600">LOCKED · PUBLIC</span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
          {hasNext && nextCursor ? (
            <button type="button" disabled={loadingMore} onClick={() => void loadClaims(searchInput.trim(), nextCursor, true)} className="mt-3 w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50">
              {loadingMore ? "Loading…" : "Load more claims"}
            </button>
          ) : null}
        </Panel>

        <div className="space-y-5">
          {!selectedClaim ? (
            <Panel title="Assessment preview">
              <div className="flex min-h-48 flex-col items-center justify-center text-center">
                <Activity className="h-8 w-8 text-slate-300" />
                <p className="mt-3 text-sm font-semibold text-slate-700">Select a claim version</p>
                <p className="mt-1 max-w-lg text-xs leading-5 text-slate-500">The system will load the already-materialized Trust Intelligence projection for that exact workspace, claim and version.</p>
              </div>
            </Panel>
          ) : null}
          {loadingProjection ? <Panel title="Assessment preview"><p className="py-10 text-center text-xs text-slate-500">Loading the canonical Trust Intelligence snapshot…</p></Panel> : null}
          {projectionError ? <Panel title="Assessment preview" action={<button type="button" onClick={retrySelected} className="inline-flex items-center gap-1 text-[10px] font-semibold text-slate-700"><RefreshCw className="h-3 w-3" /> Retry</button>}><WorkspaceRequestFailureNotice error={projectionError} areaLabel="Trust Intelligence disclosure preview" /></Panel> : null}
          {projection && !loadingProjection ? <>
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{projection.claim.name ?? `Claim ${projection.claim.claim_number ?? projection.claim.claim_id}`}</div>
                  <h2 className="mt-1 text-lg font-semibold text-slate-950">Trust assessment preview</h2>
                  <p className="mt-1 text-[11px] text-slate-500">Claim {projection.claim.claim_id} · Version {projection.claim.version_number} · {label(projection.claim.claim_type)}</p>
                </div>
                <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-3 py-1.5 text-[10px] font-bold text-amber-900"><LockKeyhole className="h-3 w-3" /> INTERNAL PREVIEW ONLY</span>
              </div>
              <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <Value name="Assessment availability" value={projection.assessment.availability} />
                <Value name="Institutional state" value={projection.assessment.state} />
                <Value name="Confidence classification" value={projection.assessment.confidence} />
                <Value name="Readiness" value={projection.assessment.readiness} />
                <Value name="Stability" value={projection.assessment.stability} />
                <Value name="Trend" value={projection.assessment.trend} />
              </div>
              {projection.assessment.availability === "NOT_AVAILABLE" ? (
                <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-3 text-xs leading-5 text-amber-950"><AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />The canonical Trust Intelligence assessment is not available for this exact claim version. PTL has not substituted or reconstructed one.</div>
              ) : null}
              <p className="mt-3 text-[11px] leading-5 text-slate-500">{projection.limitations_notice}</p>
            </section>

            <Panel title="Assessment provenance and scope">
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <Value name="Assessment owner" value={projection.assessment.owner} />
                <Value name="Generated at" value={dateLabel(projection.assessment.generated_at)} />
                <Value name="Methodology version" value={projection.assessment.methodology_version} />
                <Value name="Snapshot contract" value={projection.assessment.snapshot_contract_version} />
                <Value name="Canonical basis" value={projection.assessment.basis} />
                <Value name="Historical state" value={projection.assessment.historical_state} />
                <Value name="Claim lifecycle" value={`${projection.claim.lifecycle} / ${projection.claim.visibility}`} />
                <Value name="Profile subject link" value={projection.claim.subject_link_status} />
                <Value name="Claim scope" value={projection.scope.subject_period_scope} />
              </div>
            </Panel>

            <Panel title="Coverage and readiness context">
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <Value name="Coverage assessment" value={projection.coverage.assessment_state} />
                <Value name="Evaluation" value={projection.coverage.evaluation_status} />
                <Value name="Required pillars" value={projection.coverage.required_pillar_count} />
                <Value name="Current pillars" value={projection.coverage.current_pillar_count} />
                <Value name="Selected pillars" value={projection.coverage.selected_pillar_count} />
                <Value name="Represented pillars" value={projection.coverage.represented_pillar_count} />
                <Value name="Stale pillars" value={projection.coverage.stale_pillar_count} />
                <Value name="Missing pillars" value={projection.coverage.missing_pillar_count} />
              </div>
              <p className="mt-3 text-[11px] leading-5 text-slate-500">{projection.coverage.interpretation}</p>
            </Panel>

            <Panel title="Canonical pillar states" action={<span className="text-[10px] text-slate-500">{projection.pillar_states.length} states</span>} bodyClassName="max-h-[65vh] overflow-y-auto overscroll-contain rounded-xl pr-2 focus-within:outline focus-within:outline-1 focus-within:outline-slate-200">
              {projection.pillar_states.length ? <div className="grid gap-3 md:grid-cols-2">{projection.pillar_states.map((item) => <PillarRow key={item.pillar} item={item} />)}</div> : <p className="text-xs text-slate-500">No canonical pillar-state rows are available for this snapshot.</p>}
            </Panel>

            <Panel title="Historical assessment and material change">
              <div className="grid gap-3 sm:grid-cols-2">
                <Value name="Retained history" value={projection.history.status} detail={`Authority: ${label(projection.history.authority)}`} />
                <Value name="History records" value={projection.history.items.length} detail={projection.history.truncated ? "History list is bounded." : "No additional records omitted by this view."} />
                <Value name="Material change" value={projection.material_change.status} />
                <Value name="Prior state" value={projection.material_change.prior_state} />
                <Value name="Current state" value={projection.material_change.current_state} />
                <Value name="Revalidation" value={projection.material_change.revalidation_state} />
              </div>
              {projection.history.items.length ? (
                <div role="region" aria-label="Historical assessment records" tabIndex={0} className="mt-4 max-h-[42vh] overflow-y-auto overscroll-contain rounded-xl pr-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500">
                  <div className="space-y-2">
                    {projection.history.items.map((item, index) => (
                      <div key={`${item.state}-${item.generated_at ?? index}`} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2">
                        <div className="flex items-center gap-2 text-xs font-semibold text-slate-800"><History className="h-3.5 w-3.5 text-slate-500" />{label(item.state)}</div>
                        <div className="text-[10px] text-slate-500">{dateLabel(item.generated_at)} · {label(item.timestamp_basis)}</div>
                      </div>
                    ))}
                  </div>
                </div>
              ) : projection.history.limitation ? <p className="mt-3 text-[11px] text-slate-500">{projection.history.limitation}</p> : null}
              {projection.material_change.changed_dimensions.length ? <p className="mt-3 text-[11px] text-slate-600">Changed dimensions: {projection.material_change.changed_dimensions.map(label).join(", ")}</p> : null}
              {projection.material_change.affected_pillars.length ? <p className="mt-1 text-[11px] text-slate-600">Affected pillars: {projection.material_change.affected_pillars.map(label).join(", ")}</p> : null}
            </Panel>

            <Panel title="Temporal context and limitations">
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <Value name="Temporal state" value={projection.temporal_context.state} />
                <Value name="Revalidation required" value={projection.temporal_context.revalidation_required === null ? "Not supplied" : projection.temporal_context.revalidation_required ? "Yes" : "No"} />
                <Value name="Stale since" value={dateLabel(projection.temporal_context.stale_since)} />
                <Value name="Temporal authority" value={projection.temporal_context.authority} />
              </div>
              {projection.limitations.length ? <ul className="mt-4 list-disc space-y-1 pl-5 text-[11px] leading-5 text-slate-600">{projection.limitations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul> : <p className="mt-3 text-xs text-slate-500">No additional canonical limitations were supplied.</p>}
            </Panel>

            <Panel title="Disclosure and authorization boundary">
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <Value name="Disclosure status" value={projection.disclosure.status} />
                <Value name="Approval" value={projection.disclosure.approval_status} />
                <Value name="External access" value={projection.disclosure.external_access_enabled ? "Enabled" : "Disabled"} />
                <Value name="Publication snapshot" value={projection.disclosure.publication_snapshot_created ? "Created" : "Not created"} />
                <Value name="Signals" value={projection.signals.status} />
                <Value name="Scores and bands" value={projection.score_and_band_disclosure.status} />
              </div>
              <div className="mt-3 flex items-start gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-3 text-[11px] leading-5 text-slate-700"><ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />No approval or audience authorization is inferred from the claim&apos;s existing LOCKED/PUBLIC state. The TI assessment remains internal until a separate governed disclosure decision exists.</div>
            </Panel>
          </> : null}
        </div>
      </div>
    </main>
  );
}
