"use client";

import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import { useMemo } from "react";
import { asRecord, isRecord, titleCase } from "./TrustIntelligenceUtils";
import type { DomainPayload } from "./TrustIntelligenceDataBoundary";

const PILLARS = [
  "IDENTITY",
  "INFRASTRUCTURE",
  "FINANCIAL",
  "TRADING",
  "RISK",
  "GOVERNANCE",
  "DUE_DILIGENCE",
  "TRANSPARENCY",
  "INTEGRITY",
  "COMPLIANCE",
  "REPUTATION",
] as const;

type Cell = {
  value: string;
  tone: "available" | "limited" | "missing" | "stale" | "error" | "neutral" | "unresolved";
  detail?: string;
};

type Row = {
  pillar: string;
  evidence: Cell;
  analytics: Cell;
  verification: Cell;
  history: Cell;
  temporal: Cell;
  materialization: Cell;
};

function normalize(value: unknown): string {
  return String(value ?? "").trim().toUpperCase().replace(/[-\s]+/g, "_");
}

function cellFromState(value: unknown, fallback = "NOT_ESTABLISHED"): Cell {
  const state = normalize(value) || fallback;
  if (["CURRENT", "AVAILABLE", "COMPUTED", "SUPPORTED", "MATERIALIZED", "TRUSTED", "ESTABLISHED", "ASSESSED"].includes(state)) {
    return { value: state.replaceAll("_", " "), tone: "available", detail: `Canonical state: ${state}` };
  }
  if (["LIMITED", "CONDITIONAL", "DEVELOPING", "INSUFFICIENT"].includes(state)) {
    return { value: state.replaceAll("_", " "), tone: "limited", detail: `Canonical state: ${state}` };
  }
  if (["STALE", "OUTDATED"].includes(state)) return { value: state.replaceAll("_", " "), tone: "stale", detail: `Canonical state: ${state}` };
  if (["ERROR", "PROJECTION_ERROR"].includes(state)) return { value: state.replaceAll("_", " "), tone: "error", detail: `Canonical state: ${state}` };
  if (["UNRESOLVED"].includes(state)) return { value: "UNRESOLVED", tone: "unresolved", detail: "A dependency or projection remains unresolved; this is not a pillar posture." };
  if (["NOT_ASSESSED"].includes(state)) return { value: "NOT ASSESSED", tone: "neutral", detail: "A record may be observed without an assessment being supplied." };
  if (["NOT_ESTABLISHED"].includes(state)) return { value: "NOT ESTABLISHED", tone: "neutral", detail: "The determination or status has not been established." };
  if (["NOT_REPORTED"].includes(state)) return { value: "NOT REPORTED", tone: "missing", detail: "The source did not report this field." };
  if (["NOT_SUPPLIED", "MISSING"].includes(state)) return { value: state.replaceAll("_", " "), tone: "missing", detail: "The expected field was not supplied in this projection." };
  if (["UNAVAILABLE"].includes(state)) return { value: "UNAVAILABLE", tone: "missing", detail: "The source reports that this information is unavailable." };
  if (["NOT_APPLICABLE", "N_A"].includes(state)) return { value: "NOT APPLICABLE", tone: "neutral", detail: "This dimension is not applicable to the selected population." };
  if (["NOT_OBSERVED"].includes(state)) return { value: "NOT OBSERVED", tone: "missing", detail: "No observation is present in the selected projection scope." };
  return { value: state.replaceAll("_", " "), tone: "neutral", detail: `Source state: ${state}` };
}

function profileMap(
  data: DomainPayload,
): Record<string, Record<string, unknown>> {
  const direct = isRecord(data.pillar_intelligence)
    ? data.pillar_intelligence
    : {};

  return Object.fromEntries(
    Object.entries(direct).filter(([, value]) => isRecord(value)),
  ) as Record<string, Record<string, unknown>>;
}

function distributionCell(distribution: Record<string, unknown>, dimension: string, owner: string, scope: string): Cell {
  const entries = Object.entries(distribution).filter(([, value]) => Number(value) > 0).sort((a, b) => Number(b[1]) - Number(a[1]));
  if (!entries.length) return {
    ...cellFromState("NOT_ESTABLISHED"),
    detail: `${dimension} has no populated source distribution in ${scope}. Owner: ${owner}.`,
  };
  const compact = entries.length === 1
    ? `${titleCase(entries[0][0]).toUpperCase()} · ${Number(entries[0][1]).toLocaleString("en-US")}`
    : `${entries.length} STATES · ${entries.reduce((sum, [, count]) => sum + Number(count), 0).toLocaleString("en-US")} RECORDS`;
  return {
    value: compact,
    tone: entries.some(([state]) => ["UNAVAILABLE", "NOT_ESTABLISHED", "NOT_REPORTED", "NOT_ASSESSED"].includes(normalize(state))) ? "neutral" : "available",
    detail: `${dimension} distribution: ${entries.map(([state, count]) => `${state}=${count}`).join(", ")}. Scope: ${scope}. Owner: ${owner}.`,
  };
}

function rowsFromData(data: DomainPayload, formatTimestamp: (value: unknown, fallback?: string) => string): Row[] {
  const profiles = profileMap(data);
  const temporalEnvelope = asRecord(data.workspace_temporal_monitoring);
  const temporalDistribution = asRecord(temporalEnvelope.temporal_state_distribution);
  const temporalStateRecordsSupplied = Array.isArray(temporalDistribution.state_records);
  const temporalStateByClaimVersion = new Map<string, Record<string, unknown>>();
  for (const rawState of temporalStateRecordsSupplied ? temporalDistribution.state_records as unknown[] : []) {
    if (!isRecord(rawState) || rawState.claim_id == null || rawState.version_number == null) continue;
    temporalStateByClaimVersion.set(`${String(rawState.claim_id)}:${String(rawState.version_number)}`, rawState);
  }
  return PILLARS.map((pillar): Row => {
    const profile = asRecord(profiles[pillar]);
    const aggregateAnalytics = asRecord(profile.analytics);
    const claimsSupplied = Array.isArray(profile.claims);
    const claims = claimsSupplied ? (profile.claims as unknown[]).filter(isRecord) : [];
    const currentClaims = claims.filter((claim) => claim.is_latest_version === true);
    const historicalVersions = claims.filter((claim) => claim.is_latest_version === false).length;
    const currentScope = `${currentClaims.length} current claim/version records; ${historicalVersions} historical versions excluded`;

    // Evidence Registry / Claim Intelligence owns evidence quality, registered
    // populations and requirement coverage. Never derive this from TPS/DAS.
    const evidenceQualityCounts: Record<string, number> = {};
    let evidenceSuppliedVersions = 0;
    let registeredSuppliedVersions = 0;
    let registeredTotal = 0;
    let mappedSuppliedVersions = 0;
    let mappedTotal = 0;
    let eligibleSuppliedVersions = 0;
    let eligibleTotal = 0;
    let requiredSuppliedVersions = 0;
    let requiredTotal = 0;
    let matchedSuppliedVersions = 0;
    let matchedTotal = 0;
    for (const claim of currentClaims) {
      const evidence = asRecord(claim.evidence);
      const supplied = evidence.evidence_population_supplied === true ||
        evidence.evidence_quality_supplied === true || evidence.registered_objects_supplied === true ||
        evidence.mapped_objects_supplied === true || evidence.eligible_objects_supplied === true ||
        evidence.required_coverage_supplied === true || evidence.evidence_type_counts_supplied === true;
      if (supplied) evidenceSuppliedVersions += 1;
      if (evidence.evidence_quality_supplied === true) {
        const quality = normalize(evidence.evidence_quality || "NOT_ESTABLISHED");
        evidenceQualityCounts[quality] = (evidenceQualityCounts[quality] ?? 0) + 1;
      }
      if (evidence.registered_objects_supplied === true && Number.isFinite(Number(evidence.registered_objects))) {
        registeredSuppliedVersions += 1;
        registeredTotal += Number(evidence.registered_objects);
      }
      if (evidence.mapped_objects_supplied === true && Number.isFinite(Number(evidence.mapped_objects))) {
        mappedSuppliedVersions += 1;
        mappedTotal += Number(evidence.mapped_objects);
      }
      if (evidence.eligible_objects_supplied === true && Number.isFinite(Number(evidence.eligible_objects))) {
        eligibleSuppliedVersions += 1;
        eligibleTotal += Number(evidence.eligible_objects);
      }
      if (evidence.required_requirement_count_supplied === true && Number.isFinite(Number(evidence.required_requirement_count))) {
        requiredSuppliedVersions += 1;
        requiredTotal += Number(evidence.required_requirement_count);
      }
      if (evidence.matched_required_requirement_count_supplied === true && Number.isFinite(Number(evidence.matched_required_requirement_count))) {
        matchedSuppliedVersions += 1;
        matchedTotal += Number(evidence.matched_required_requirement_count);
      }
    }
    const evidenceParts: string[] = [];
    const qualityEntries = Object.entries(evidenceQualityCounts);
    if (qualityEntries.length === 1) evidenceParts.push(`${titleCase(qualityEntries[0][0]).toUpperCase()} QUALITY`);
    else if (qualityEntries.length > 1) evidenceParts.push(`${qualityEntries.length} QUALITY STATES`);
    if (registeredSuppliedVersions > 0) evidenceParts.push(`${registeredTotal.toLocaleString("en-US")} REGISTERED`);
    if (eligibleSuppliedVersions > 0) evidenceParts.push(`${eligibleTotal.toLocaleString("en-US")} ELIGIBLE`);
    if (requiredSuppliedVersions > 0 && matchedSuppliedVersions > 0) evidenceParts.push(`${matchedTotal.toLocaleString("en-US")}/${requiredTotal.toLocaleString("en-US")} REQUIREMENTS`);
    const evidenceCell: Cell = evidenceSuppliedVersions > 0
      ? {
          value: evidenceParts.join(" · ") || `${evidenceSuppliedVersions} VERSIONS REPORTED`,
          tone: qualityEntries.some(([state]) => ["LIMITED", "INSUFFICIENT", "NOT_ESTABLISHED"].includes(state)) ? "limited" : "available",
          detail: `Evidence Registry / Claim Intelligence source posture. Quality distribution: ${qualityEntries.map(([state, count]) => `${state}=${count}`).join(", ") || "not separately classified"}. Registered objects: ${registeredSuppliedVersions > 0 ? `${registeredTotal} across ${registeredSuppliedVersions} of ${currentClaims.length} current versions` : "not supplied"}. Mapped objects: ${mappedSuppliedVersions > 0 ? `${mappedTotal} across ${mappedSuppliedVersions} current versions` : "not supplied"}. Eligible objects: ${eligibleSuppliedVersions > 0 ? `${eligibleTotal} across ${eligibleSuppliedVersions} current versions` : "not supplied"}. Required coverage counts: ${requiredSuppliedVersions > 0 && matchedSuppliedVersions > 0 ? `${matchedTotal} matched of ${requiredTotal} required` : "not supplied"}. Scope: ${currentScope}.`,
        }
      : cellFromState(currentClaims.length > 0 ? "NOT_REPORTED" : "NOT_ESTABLISHED");

    // Workspace aggregate supplies current-version counts. A legitimate zero is
    // retained only when the current claim population is explicitly present.
    const signalCountRaw = aggregateAnalytics.total_canonical_signals_current
      ?? aggregateAnalytics.total_canonical_signals
      ?? aggregateAnalytics.signal_count;
    const signalCount = signalCountRaw === null || signalCountRaw === undefined || signalCountRaw === "" ? Number.NaN : Number(signalCountRaw);
    const analyticsCell: Cell = Number.isFinite(signalCount)
      ? {
          value: `${signalCount.toLocaleString("en-US")} OBSERVATIONS`,
          tone: signalCount > 0 ? "available" : "neutral",
          detail: `Canonical specialist observations attached to current claim versions. Owner distribution: ${Object.entries(asRecord(aggregateAnalytics.owner_distribution)).map(([owner, count]) => `${owner}=${count}`).join(", ") || "not supplied"}. Scope: ${currentScope}. IEC source-reported records are displayed separately and excluded from this TPS/DAS computed population.`,
        }
      : aggregateAnalytics.available === false
        ? cellFromState("UNAVAILABLE")
        : cellFromState("NOT_ESTABLISHED");

    const currentVerification: Record<string, number> = {};
    const currentTemporal: Record<string, number> = {};
    let temporalLedgerMatches = 0;
    for (const claim of currentClaims) {
      const verification = asRecord(claim.verification);
      const band = verification.band ?? verification.verification_band ?? verification.state;
      if (band !== null && band !== undefined && band !== "") {
        const key = normalize(band);
        currentVerification[key] = (currentVerification[key] ?? 0) + 1;
      }
      let temporalState: unknown = null;
      if (temporalStateRecordsSupplied) {
        const stateRecord = temporalStateByClaimVersion.get(`${String(claim.claim_id)}:${String(claim.version_number)}`);
        if (stateRecord) {
          temporalState = stateRecord.current_state;
          temporalLedgerMatches += 1;
        }
      } else {
        // Compatibility path for older API envelopes that predate workspace
        // Temporal Trust row lineage. New envelopes always prefer the ledger.
        temporalState = asRecord(claim.temporal).current_state;
      }
      if (temporalState !== null && temporalState !== undefined && temporalState !== "") {
        const key = normalize(temporalState);
        currentTemporal[key] = (currentTemporal[key] ?? 0) + 1;
      }
    }
    const verificationCell = distributionCell(currentVerification, "TVS verification band/state", "TVS", currentScope);
    const temporalCell: Cell = temporalStateRecordsSupplied
      ? temporalLedgerMatches > 0
        ? {
            ...distributionCell(currentTemporal, "Workspace claim temporal state", "Temporal Trust canonical ledger", currentScope),
            detail: `${Object.entries(currentTemporal).map(([state, count]) => `${state}=${count}`).join(", ")}. Matched ${temporalLedgerMatches} of ${currentClaims.length} current claim/version records to explicit Temporal Trust state rows. Unmatched claims are not assigned an inferred state.`,
          }
        : cellFromState(currentClaims.length > 0 ? "NOT_OBSERVED" : "NOT_REPORTED")
      : distributionCell(currentTemporal, "Claim temporal context", "Claim Operations compatibility projection", currentScope);

    const historicalCell: Cell = historicalVersions > 0
      ? { value: `${historicalVersions.toLocaleString("en-US")} HISTORICAL`, tone: "available", detail: `Historical canonical versions in this workspace pillar population. Current: ${currentClaims.length}.` }
      : claimsSupplied && currentClaims.length > 0
        ? { value: "CURRENT ONLY", tone: "neutral", detail: "A current version is represented; no prior version is included in this projection scope. This is not a missing-history error." }
        : cellFromState(claimsSupplied ? "NOT_REPORTED" : "NOT_ESTABLISHED");

    const materializedTimes = claims.map((claim) => claim.snapshot_generated_at ?? claim.materialized_at)
      .filter((value) => typeof value === "string" || typeof value === "number")
      .map((value) => ({ value: value as string | number, time: typeof value === "number" ? (value < 10_000_000_000 ? value * 1000 : value) : Date.parse(value as string) }))
      .filter((item) => Number.isFinite(item.time))
      .sort((a, b) => b.time - a.time);
    const lastMaterialized = materializedTimes[0]?.value;
    const materializationCell: Cell = lastMaterialized != null
      ? { value: formatTimestamp(lastMaterialized, "Date not recorded"), tone: "available", detail: `Last supplied claim projection materialization. Scope: ${currentScope}.` }
      : cellFromState("NOT_REPORTED");

    return {
      pillar,
      evidence: evidenceCell,
      analytics: analyticsCell,
      verification: verificationCell,
      history: historicalCell,
      temporal: temporalCell,
      materialization: materializationCell,
    };
  });
}

function CellView({ cell }: { cell: Cell }) {
  const tone = {
    available: "border-emerald-200 bg-emerald-50 text-emerald-800",
    limited: "border-amber-200 bg-amber-50 text-amber-800",
    missing: "border-slate-200 bg-slate-50 text-slate-500",
    stale: "border-orange-200 bg-orange-50 text-orange-800",
    error: "border-rose-200 bg-rose-50 text-rose-800",
    neutral: "border-slate-200 bg-white text-slate-700",
    unresolved: "border-amber-300 bg-amber-50 text-amber-800",
  }[cell.tone];

  return (
    <div
      className={`rounded-md border px-2 py-1.5 text-center text-[11px] font-semibold uppercase tracking-[0.05em] leading-4 ${tone}`}
      title={cell.detail}
    >
      {cell.value}
    </div>
  );
}

export default function TrustIntelligenceAnalyticalCoverageMatrix({
  data,
}: {
  data: DomainPayload;
}) {
  const presentation = useTIWorkspacePresentation();
  const rows = useMemo(() => rowsFromData(data, presentation.formatTimestamp), [data, presentation.formatTimestamp]);

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-[0_14px_34px_-28px_rgba(15,23,42,0.45)] sm:p-6">
      <div className="border-b border-slate-100 pb-4">
        <div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-500">
          Institutional coverage topology
        </div>

        <h2 className="mt-1 text-sm font-semibold text-slate-950">
          Analytical coverage & readiness matrix
        </h2>

        <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">
          Coverage remains multidimensional. Each cell retains its source status and selected projection scope; Not Reported, Not Observed, Not Assessed, Not Established, Unavailable, Zero and Not Applicable are not interchangeable. Distribution values are current-version scoped unless explicitly labelled otherwise.
          Missingness is not interpreted as negative truth.
        </p>
      </div>

      <div className="mt-5 overflow-x-auto rounded-xl border border-slate-200">
        <table className="w-full min-w-[1120px] table-fixed text-left text-xs">
          <colgroup>
            <col className="w-[18%]" />
            <col className="w-[13%]" />
            <col className="w-[13%]" />
            <col className="w-[13%]" />
            <col className="w-[13%]" />
            <col className="w-[13%]" />
            <col className="w-[17%]" />
          </colgroup>
          <thead className="bg-slate-50">
            <tr>
              {["Pillar", "Evidence", "Analytics", "Verification", "History", "Temporal", "Last materialized"].map((label) => (
                <th
                  key={label}
                  className="px-3 py-3 text-[11px] font-semibold uppercase tracking-[0.10em] text-slate-700"
                >
                  {label}
                </th>
              ))}
            </tr>
          </thead>

          <tbody className="divide-y divide-slate-100">
            {rows.map((row) => (
              <tr
                key={row.pillar}
                className="align-middle hover:bg-slate-50/60"
              >
                <td className="px-3 py-3 font-semibold text-slate-900">
                  {titleCase(row.pillar)}
                </td>
                <td className="px-3 py-3">
                  <CellView cell={row.evidence} />
                </td>
                <td className="px-3 py-3">
                  <CellView cell={row.analytics} />
                </td>
                <td className="px-3 py-3">
                  <CellView cell={row.verification} />
                </td>
                <td className="px-3 py-3">
                  <CellView cell={row.history} />
                </td>
                <td className="px-3 py-3">
                  <CellView cell={row.temporal} />
                </td>
                <td className="px-3 py-3">
                  <div className="rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-center text-[9px] font-semibold tracking-[0.03em] text-emerald-800" title={row.materialization.detail}>
                    {row.materialization.value}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="mt-4 flex flex-wrap gap-2 text-[9px] uppercase tracking-[0.08em] text-slate-500">
        <span className="rounded-md border border-emerald-200 bg-emerald-50 px-2 py-1 text-emerald-800">
          Available
        </span>
        <span className="rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-amber-800">
          Limited / attention
        </span>
        <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-slate-500">
          Not observed
        </span>
        <span className="rounded-md border border-orange-200 bg-orange-50 px-2 py-1 text-orange-800">
          Stale
        </span>
        <span className="rounded-md border border-rose-200 bg-rose-50 px-2 py-1 text-rose-800">
          Projection error
        </span>
      </div>
    </section>
  );
}
