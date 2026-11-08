"use client";
import { SectionCard } from "./TrustIntelligencePrimitives";
import { asRecord, isRecord, titleCase } from "./TrustIntelligenceUtils";
import type { DomainPayload } from "./TrustIntelligenceDataBoundary";

const PILLARS = ["IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK", "GOVERNANCE", "DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY", "COMPLIANCE", "REPUTATION"] as const;
type Row = Record<string, unknown>;
function distribution(value: unknown): Array<[string, number]> {
  return Object.entries(asRecord(value)).filter(([, count]) => Number(count) > 0).map(([key, count]) => [key, Number(count)] as [string, number]).sort((a, b) => b[1] - a[1]);
}
function Distribution({ title, value, empty }: { title: string; value: unknown; empty: string }) {
  const entries = distribution(value);
  return <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">{title}</div>{entries.length ? <div className="mt-2 flex flex-wrap gap-1.5">{entries.map(([key, count]) => <span key={key} className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[11px] font-medium text-slate-700">{titleCase(key)} · {count.toLocaleString("en-US")}</span>)}</div> : <div className="mt-2 text-[11px] text-slate-500">{empty}</div>}</div>;
}
export default function TrustIntelligencePillarIntelligence({ data }: { data: DomainPayload }) {
  const profiles = isRecord(data.pillar_intelligence) ? data.pillar_intelligence : {};
  const temporalEnvelope = asRecord(data.workspace_temporal_monitoring);
  const temporalDistribution = asRecord(temporalEnvelope.temporal_state_distribution);
  const workspaceTemporalRecordsSupplied = Array.isArray(temporalDistribution.state_records);
  const temporalStateByClaimVersion = new Map<string, Record<string, unknown>>();
  for (const rawState of workspaceTemporalRecordsSupplied ? temporalDistribution.state_records as unknown[] : []) {
    if (!isRecord(rawState) || rawState.claim_id == null || rawState.version_number == null) continue;
    temporalStateByClaimVersion.set(`${String(rawState.claim_id)}:${String(rawState.version_number)}`, rawState);
  }
  const available = PILLARS.filter((pillar) => isRecord(profiles[pillar]));
  if (!available.length) return <SectionCard title="Pillar intelligence" description="Specialist pillar diagnostics; claim and version inventory is shown in the Workspace claim monitoring hierarchy."><div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-5 text-sm text-slate-600">No canonical workspace pillar diagnostic population is currently supplied.</div></SectionCard>;
  return <SectionCard title="Pillar intelligence" description="A diagnostic view of current posture, source-owned analytics, TVS verification and Temporal Trust state. Exhaustive claim-series and version inventory is intentionally reserved for Workspace claim monitoring hierarchy below.">
    <div className="space-y-2.5">
      {available.map((pillar, index) => {
        const profile = asRecord(profiles[pillar]) as Row;
        const stateDistribution = asRecord(profile.state_distribution);
        const verificationDistribution = asRecord(profile.verification_distribution);
        const analytics = asRecord(profile.analytics);
        const temporal = asRecord(profile.temporal);
        const claims = Array.isArray(profile.claims) ? profile.claims.filter(isRecord) : [];
        const currentClaims = claims.filter((claim) => claim.is_latest_version === true);
        const currentStates: Record<string, number> = {};
        const currentVerification: Record<string, number> = {};
        const currentTemporal: Record<string, number> = {};
        let iecInventoryRecords = 0;
        let postureNotSupplied = 0;
        for (const claim of currentClaims) {
          const postureRaw = claim.pillar_posture ?? claim.posture;
          if (postureRaw !== null && postureRaw !== undefined && String(postureRaw).trim() !== "") {
            const posture = String(postureRaw).toUpperCase();
            currentStates[posture] = (currentStates[posture] ?? 0) + 1;
          } else {
            postureNotSupplied += 1;
          }
          const verification = asRecord(claim.verification);
          const band = String(verification.verification_band ?? verification.band ?? "").toUpperCase();
          if (band) currentVerification[band] = (currentVerification[band] ?? 0) + 1;
          const temporalKey = claim.claim_id != null && claim.version_number != null ? `${String(claim.claim_id)}:${String(claim.version_number)}` : "";
          const temporalRow = workspaceTemporalRecordsSupplied
            ? (temporalKey ? temporalStateByClaimVersion.get(temporalKey) : undefined)
            : asRecord(claim.temporal);
          const temporalState = String(temporalRow?.current_state ?? (workspaceTemporalRecordsSupplied ? "NOT_OBSERVED" : "")).toUpperCase();
          if (temporalState) currentTemporal[temporalState] = (currentTemporal[temporalState] ?? 0) + 1;
          const inventory = asRecord(asRecord(claim.analytics).source_metric_inventory);
          const summary = asRecord(inventory.summary);
          iecInventoryRecords += Number(summary.source_metric_records ?? 0);
        }
        const owners = asRecord(analytics.owner_distribution);
        const ownerLabels = Object.entries(owners).filter(([, count]) => Number(count) > 0).map(([owner, count]) => `${owner} ${Number(count).toLocaleString("en-US")}`);
        const currentSignalCount = analytics.total_canonical_signals_current;
        const currentPostureDistribution = distribution(currentStates);
        const currentPostureLabel = currentPostureDistribution.length
          ? currentPostureDistribution.map(([key, count]) => `${titleCase(key)} ${count}`).join(" · ")
          : postureNotSupplied > 0 ? `Posture not supplied for ${postureNotSupplied} current versions` : "No current claim versions";
        const temporalRowsForCurrent = currentClaims.map((claim) => {
          const key = claim.claim_id != null && claim.version_number != null ? `${String(claim.claim_id)}:${String(claim.version_number)}` : "";
          return key ? temporalStateByClaimVersion.get(key) : undefined;
        }).filter((value): value is Record<string, unknown> => Boolean(value));
        const temporalRequired = temporalRowsForCurrent.filter((row) => row.revalidation_required === true).length;
        const temporalNotRequired = temporalRowsForCurrent.filter((row) => row.revalidation_required === false).length;
        const temporalNotEstablished = Math.max(0, currentClaims.length - temporalRequired - temporalNotRequired);
        return <details key={pillar} open={index === 0} className="group overflow-hidden rounded-xl border border-slate-200 bg-white">
          <summary className="cursor-pointer list-none px-4 py-3 [&::-webkit-details-marker]:hidden">
            <div className="grid gap-2 md:grid-cols-[1.1fr_1fr_1fr_1fr] md:items-center">
              <div><div className="text-[13px] font-semibold text-slate-950">{titleCase(pillar)}</div><div className="mt-1 text-[10px] text-slate-500">Current projection · {currentClaims.length.toLocaleString("en-US")} claim versions</div></div>
              <div><div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Current-version posture · {currentClaims.length} records</div><div className="mt-1 text-[11px] font-medium text-slate-800">{currentPostureLabel}</div></div>
              <div><div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Current analytics</div><div className="mt-1 text-[13px] font-semibold text-slate-900">{currentSignalCount == null ? "Not supplied" : Number(currentSignalCount).toLocaleString("en-US")} signals</div><div className="text-[10px] text-slate-500">{ownerLabels.join(" · ") || "Owner distribution not supplied"}</div></div>
              <div><div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">IEC source metric records</div><div className="mt-1 text-[13px] font-semibold text-slate-900">{iecInventoryRecords.toLocaleString("en-US")}</div><div className="text-[10px] text-slate-500">Not independently verified</div></div>
            </div>
            <div className="mt-2 flex items-center justify-between text-[10px] text-slate-500"><span>Expand diagnostic distributions</span><span className="transition-transform group-open:rotate-180">⌄</span></div>
          </summary>
          <div className="grid gap-2 border-t border-slate-100 bg-slate-50/60 p-3 md:grid-cols-2 xl:grid-cols-3">
            <Distribution title="Current posture" value={currentStates} empty={postureNotSupplied > 0 ? `Posture field not supplied for ${postureNotSupplied} current claim/version records.` : "No current posture distribution supplied."} />
            <Distribution title="TVS verification" value={currentVerification} empty="No current TVS verification distribution supplied." />
            <Distribution title="Temporal Trust current state" value={currentTemporal} empty={workspaceTemporalRecordsSupplied ? "No matching current claim/version records in the Temporal Trust ledger." : "Workspace Temporal Trust state records are not supplied."} />
            <Distribution title="All-version posture context" value={stateDistribution} empty="No all-version posture distribution supplied." />
            <Distribution title="All-version TVS context" value={verificationDistribution} empty="No all-version verification distribution supplied." />
            <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">Temporal revalidation · current versions</div><div className="mt-2 grid grid-cols-3 gap-2 text-center"><div className="rounded-md bg-rose-50 px-2 py-2"><div className="text-[9px] uppercase text-rose-700">Required</div><div className="text-sm font-semibold text-rose-900">{workspaceTemporalRecordsSupplied ? temporalRequired : "—"}</div></div><div className="rounded-md bg-emerald-50 px-2 py-2"><div className="text-[9px] uppercase text-emerald-700">Not required</div><div className="text-sm font-semibold text-emerald-900">{workspaceTemporalRecordsSupplied ? temporalNotRequired : "—"}</div></div><div className="rounded-md bg-slate-100 px-2 py-2"><div className="text-[9px] uppercase text-slate-600">Not established</div><div className="text-sm font-semibold text-slate-900">{workspaceTemporalRecordsSupplied ? temporalNotEstablished : "—"}</div></div></div><div className="mt-1 text-[10px] text-slate-500">Source: workspace Temporal Trust claim/version ledger · {String(temporalDistribution.latest_state_updated_at ?? temporal.latest_observed_at ?? "Last update not supplied")}</div></div>
          </div>
        </details>;
      })}
    </div>
    <div className="mt-3 rounded-xl border border-blue-100 bg-blue-50/60 px-4 py-3 text-[11px] leading-5 text-blue-950">This diagnostic surface does not reproduce claim-series totals, version counts, or lineage lists. Those populations are governed by the Workspace claim monitoring hierarchy. Current-version and all-version distributions are explicitly separated.</div>
  </SectionCard>;
}
