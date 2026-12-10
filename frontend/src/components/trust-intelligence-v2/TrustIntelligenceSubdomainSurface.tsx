"use client";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import type { ReactNode } from "react";
import type { TrustIntelligenceSubdomainSlug } from "@/lib/api";
import TrustIntelligenceGraphGallery from "./TrustIntelligenceGraphGallery";
import TrustIntelligenceTI01CrossPillarState from "./TrustIntelligenceTI01CrossPillarState";
import TrustIntelligenceTI02InstitutionalState from "./TrustIntelligenceTI02InstitutionalState";
import TrustIntelligenceTI03CompositionDrivers from "./TrustIntelligenceTI03CompositionDrivers";
import TrustIntelligenceTI04CoverageConfidence from "./TrustIntelligenceTI04CoverageConfidence";
import TrustIntelligenceTI05PillarAnalyticsTrendExplorer from "./TrustIntelligenceTI05PillarAnalyticsTrendExplorer";
import TrustIntelligenceInstitutionalStabilityTrendGraph from "./TrustIntelligenceInstitutionalStabilityTrendGraph";
import TrustIntelligenceTI06MaterialChange from "./TrustIntelligenceTI06MaterialChange";
import TrustIntelligenceTI07Revalidation from "./TrustIntelligenceTI07Revalidation";
import TrustIntelligenceTI08DecisionContext from "./TrustIntelligenceTI08DecisionContext";
import { Field, KeyValueTable, Limitations, MetricCard, SectionCard, StateBadge, TagList } from "./TrustIntelligencePrimitives";
import { asRecord, arrayStrings, titleCase } from "./TrustIntelligenceUtils";
import type { SubdomainPayload } from "./TrustIntelligenceDataBoundary";
type LimitationDetail = { text: string; owner?: string; sourceReference?: string; scope?: string };

function limitationDetails(value: unknown): LimitationDetail[] {
  if (Array.isArray(value)) return value.flatMap((item) => limitationDetails(item));
  if (typeof value === "string") {
    const cleaned = value.trim()
      .replace(/\s*\((?:LIMITED[_ ]OR[_ ]CONDITIONAL|[A-Z][A-Z0-9_ ]{2,})\)(\.)?$/i, "$1")
      .replace(/\s+/g, " ")
      .replace(/[.;\s]+$/, ".")
      .trim();
    return cleaned ? [{ text: cleaned }] : [];
  }
  if (value && typeof value === "object") {
    const row = value as Record<string, unknown>;
    const message = row.message ?? row.description ?? row.reason ?? row.limitation ?? row.label;
    const nested = limitationDetails(message);
    return nested.map((item) => ({
      ...item,
      owner: typeof (row.owner ?? row.source_owner) === "string" ? String(row.owner ?? row.source_owner) : item.owner,
      sourceReference: typeof (row.source_reference ?? row.reference_id) === "string" ? String(row.source_reference ?? row.reference_id) : item.sourceReference,
      scope: typeof row.scope === "string" ? row.scope : item.scope,
    }));
  }
  return value === null || value === undefined || value === "" ? [] : [{ text: String(value).trim() }].filter((item) => Boolean(item.text));
}

function uniqueLimitationDetails(...values: unknown[]): LimitationDetail[] {
  const entries = values.flatMap((value) => limitationDetails(value));
  const seen = new Set<string>();
  return entries.filter((entry) => {
    const key = entry.text.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
    if (!key || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function requireWorkspaceId(workspaceId: number | undefined): number {
  if (workspaceId === undefined || workspaceId === null) {
    throw new Error("Workspace ID is required for this subdomain presentation.");
  }
  return workspaceId;
}
function subdomainData(payload: SubdomainPayload): Record<string, unknown> {
  const nested = asRecord(payload.subdomain);
  if (Object.keys(nested).length) return nested;
  const data = asRecord(payload.data);
  if (Object.keys(data).length) return data;
  return payload;
}
function stabilityTrend(data: Record<string, unknown>, formatTimestamp: (value: unknown, fallback?: string) => string) {
  const stability = asRecord(data.stability);
  const trend = asRecord(data.trend);
  const transition = asRecord(data.state_transition ?? data.transition);
  const previousState = data.previous_state ?? transition.previous_state ?? trend.prior_state ?? stability.prior_state;
  const currentState = data.current_state ?? transition.current_state ?? trend.current_state ?? stability.current_state;
  const transitionState = String(transition.state ?? "NOT_ESTABLISHED").toUpperCase();
  const trendState = trend.trend ?? "NOT_ESTABLISHED";
  const consolidatedLimitationDetails = uniqueLimitationDetails(data.limitations, trend.limitations, transition.limitations);
  const consolidatedLimitations = consolidatedLimitationDetails.map((item) => item.text);
  const historyDepth = stability.retained_history_record_count ?? stability.history_depth;
  const retainedStateObservations = stability.retained_state_observation_count ?? stability.observed_state_count;
  const comparisonObservationCount = stability.comparison_observation_count;
  const includesCurrentSnapshotInStreak = stability.current_state_streak_includes_current_snapshot;
  const distinctStateCount = stability.distinct_state_count;
  const transitionCount = stability.state_transition_count;
  const stateStreak = stability.current_state_streak;
  const persistencePercent = typeof stability.adjacent_state_persistence_percent === "number" && Number.isFinite(stability.adjacent_state_persistence_percent)
    ? `${stability.adjacent_state_persistence_percent.toFixed(2).replace(/\.00$/, "")}%`
    : "Not established";
  const dependencyCurrencyPressure = Array.isArray(stability.dependency_currency_pressure)
    ? arrayStrings(stability.dependency_currency_pressure).map((value) => titleCase(value)).join(" · ")
    : "Not established";
  const sourceFreshnessStatus = String(stability.source_freshness_status ?? "NOT_ESTABLISHED");
  const sourceFreshnessPressure = Array.isArray(stability.source_freshness_pressure)
    ? arrayStrings(stability.source_freshness_pressure).map((value) => titleCase(value)).join(" · ")
    : "Not established";
  const stabilityInterpretation = stability.state === "STABLE"
    ? "The retained, comparable state observations show no observed transition across the evaluated history. Stability describes persistence, not the strength or quality of the state."
    : stability.state === "STATE_CHANGED"
      ? "At least one canonical state transition is present in the comparable retained history. Review the transition register for the current prior-to-current relationship."
      : "Temporal comparability is not established, so the page does not infer persistence from repeated labels alone.";
  const trendInterpretation = trend.interpretation ?? (
    trendState === "STABLE"
      ? "No directional state change observed across comparable, chronologically ordered observations."
      : "Trend direction is not established from the available canonical comparison basis."
  );
  return (
    <>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <MetricCard label="Previous state" value={previousState} accent="blue" />
        <MetricCard label="Current state" value={currentState} accent="teal" />
        <MetricCard label="Stability" value={stability.state} accent={String(stability.state ?? "").toUpperCase() === "STABLE" ? "teal" : String(stability.state ?? "").toUpperCase() === "STATE_CHANGED" ? "amber" : "slate"} />
        <MetricCard label="Institutional state trend" value={trendState} accent={String(trendState).toUpperCase() === "STABLE" ? "cyan" : String(trendState).toUpperCase() === "STATE_CHANGED" ? "amber" : "blue"} />
        <MetricCard label="State transition" value={transitionState} accent={transitionState === "NO_STATE_CHANGE_OBSERVED" ? "teal" : transitionState === "STATE_CHANGED" ? "amber" : "blue"} />
      </div>

      <details className="mt-5 rounded-2xl border border-cyan-200 bg-gradient-to-br from-white to-cyan-50/60 p-4 shadow-sm md:p-5">
        <summary className="cursor-pointer text-sm font-semibold text-cyan-950">State legend · what each determination means</summary>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {[ ["Stable · stability", "The governed state persisted across the comparable retained observations that were evaluated. It does not mean the state is favourable or strong."], ["Stable · trend", "The canonical trend determination reports no directional state change across the supported comparison basis."], ["State changed", "The prior and current canonical states differ across a valid comparison. A state change alone does not mean improvement or deterioration."], ["No state change observed", "The prior and current canonical states match and the temporal comparison basis is established."], ["Not established", "The required observations, chronology, lineage or source determination is missing or insufficient. It is not equivalent to a negative finding."], ["Revalidation required / not required", "Temporal Trust owns the formal revalidation decision. TI-05 displays that decision and does not infer it from state labels alone."] ].map(([label, description]) => <div key={label} className="rounded-xl border border-cyan-100 bg-white/90 p-3 shadow-[0_6px_18px_-18px_rgba(8,145,178,0.8)]"><div className="text-xs font-semibold uppercase tracking-wide text-cyan-950">{label}</div><p className="mt-1 text-xs leading-5 text-slate-600">{description}</p></div>)}
        </div>
      </details>

      <details className="rounded-2xl border border-blue-200 bg-gradient-to-br from-white via-white to-blue-50/70 p-4 shadow-sm md:p-5">
        <summary className="cursor-pointer text-sm font-semibold text-blue-950">Determination methodology · scope and controls</summary>
        <div className="mt-4 grid gap-3 lg:grid-cols-3">
          <div className="rounded-xl border border-cyan-200 bg-cyan-50/70 p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-cyan-950">State stability</div>
            <p className="mt-2 text-sm leading-6 text-slate-600">The current implementation counts transitions across retained canonical institutional states. Full-history statistics require timezone-aware timestamps, unique observation times, a consistent methodology version and a current observation later than the retained history. A stable label describes observed state persistence, not trust quality or numeric volatility.</p>
          </div>
          <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-blue-950">Institutional state trend</div>
            <p className="mt-2 text-sm leading-6 text-slate-600">The current path compares prior and current canonical states. Equal states can establish no observed directional state change; a different categorical state establishes a transition, not improvement or deterioration. The current backend has no separate governed directional-trend input, so direction remains not established when categorical states differ.</p>
          </div>
          <div className="rounded-xl border border-teal-200 bg-teal-50/70 p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-teal-950">Metric trends</div>
            <p className="mt-2 text-sm leading-6 text-slate-600">The explorer below visualizes native TPS/DAS observations and checks comparison eligibility. It does not calculate a metric slope, volatility statistic or institutional state direction. Those require an explicitly owned, versioned methodology rather than an inferred label.</p>
          </div>
        </div>
        <div className="mt-4 flex flex-wrap gap-2 border-t border-blue-100 pt-3 text-xs text-slate-600">
          <span className="rounded-full border border-cyan-200 bg-white px-3 py-1.5">Canonical state owner · <strong className="font-semibold text-cyan-950">Trust Intelligence</strong></span>
          <span className="rounded-full border border-blue-200 bg-white px-3 py-1.5">Formal temporal revalidation owner · <strong className="font-semibold text-blue-950">Temporal Trust</strong></span>
        </div>
      </details>

      <section className="mt-5 rounded-2xl border border-cyan-200 border-t-4 border-t-cyan-600 bg-white p-5 shadow-[0_14px_34px_-30px_rgba(8,145,178,0.5)] md:p-6">
        <div className="max-w-4xl">
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-cyan-700">01 · State persistence & stability</div>
          <h2 className="mt-2 text-lg font-semibold text-slate-950">Has the governed trust state persisted?</h2>
          <p className="mt-2 text-sm leading-6 text-slate-600">Persistence is assessed from retained, chronologically ordered canonical observations. Stability does not mean that a Limited state is favourable or strong.</p>
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <MetricCard label="Stability determination" value={stability.state} />
          <MetricCard label="Retained history records" value={historyDepth} />
          <MetricCard label="Distinct observed states" value={distinctStateCount} />
          <MetricCard label="Observed transitions" value={transitionCount} />
          <MetricCard label="Current-state streak · observations" value={stateStreak} />
        </div>
        <div className="mt-3 rounded-xl border border-cyan-100 bg-cyan-50/50 px-4 py-3 text-xs leading-5 text-slate-700">
          {comparisonObservationCount !== null && comparisonObservationCount !== undefined
            ? `${retainedStateObservations ?? "Not established"} retained state observations plus the current snapshot produce ${comparisonObservationCount} comparison observations. `
            : "The complete comparison-observation population is not established. "}
          {includesCurrentSnapshotInStreak === true
            ? "The current-state streak includes the current snapshot."
            : includesCurrentSnapshotInStreak === false
              ? "The current-state streak excludes the current snapshot."
              : "Whether the current snapshot is included in the streak is not established."}
          {stability.adjacent_state_comparison_count !== null && stability.adjacent_state_comparison_count !== undefined
            ? ` ${stability.adjacent_state_comparison_count} adjacent comparisons were evaluated.`
            : " Adjacent comparison count is not established."}
        </div>
        <div className="mt-4 grid gap-4 xl:grid-cols-2">
          <div className="rounded-xl border border-cyan-100 bg-gradient-to-br from-slate-50 to-cyan-50/70 p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-cyan-900">Interpretation</div>
            <p className="mt-2 text-sm leading-6 text-slate-800">{stabilityInterpretation}</p>
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              <Field label="Temporal coverage" value={stability.temporal_coverage} />
              <Field label="Comparison basis" value={stability.comparison_status} />
              <Field label="First/last observation span" value={stability.temporal_span ?? "Not established"} detail={stability.first_observed_at && stability.last_observed_at ? `${formatTimestamp(stability.first_observed_at)} — ${formatTimestamp(stability.last_observed_at)}` : undefined} />
              <Field label="Adjacent-state persistence" value={persistencePercent} detail={stability.adjacent_state_comparison_count !== undefined && stability.adjacent_state_comparison_count !== null ? `${stability.adjacent_state_comparison_count} adjacent pairs inspected; descriptive frequency, not a trust score.` : "Requires a comparable, chronologically valid history."} />
              <Field label="Last observed transition" value={stability.latest_transition_at ? formatTimestamp(stability.latest_transition_at) : stability.temporal_coverage === "ESTABLISHED" ? "No transition in evaluated history" : "Not established"} />
              <Field label="Current state streak began" value={stability.current_state_streak_started_at ? formatTimestamp(stability.current_state_streak_started_at) : "Not established"} />
              <Field label="Dependency snapshot currency pressure" value={dependencyCurrencyPressure || (Array.isArray(stability.dependency_currency_pressure) ? "None established" : "Not established")} />
              <Field label="Source freshness status" value={sourceFreshnessStatus} detail={`${sourceFreshnessPressure}. ${String(stability.source_freshness_basis ?? "Source-owned freshness evaluation not supplied.")}`} />
            </div>
          </div>
          <div className="rounded-xl border border-cyan-100 bg-white p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-cyan-900">Observation comparison</div>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <Field label="Prior state" value={previousState} detail={formatTimestamp(stability.prior_observed_at, "Prior observation time not supplied")} />
              <Field label="Current state" value={currentState} detail={formatTimestamp(stability.current_observed_at, "Current observation time not supplied")} />
            </div>
            <p className="mt-3 text-sm leading-6 text-slate-600">A streak is expressed as consecutive observations, not elapsed time. A duration is shown only when the canonical temporal basis supports it.</p>
          </div>
        </div>
      </section>

      <section className="mt-5 rounded-2xl border border-blue-200 border-t-4 border-t-blue-600 bg-white p-5 shadow-[0_14px_34px_-30px_rgba(37,99,235,0.45)] md:p-6">
        <div className="max-w-4xl">
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-cyan-700">02 · Institutional state trend</div>
          <h2 className="mt-2 text-lg font-semibold text-slate-950">What direction, if any, is established in the governed state sequence?</h2>
          <p className="mt-2 text-sm leading-6 text-slate-600">This is a categorical institutional-state determination, not the statistical trend of a TPS/DAS metric. Direction must come from a governed determination; state labels are not ranked to invent improving or deteriorating direction.</p>
        </div>
        <div className="mt-4 grid gap-4 xl:grid-cols-[0.8fr_1.2fr]">
          <div className="rounded-xl border border-amber-300 bg-gradient-to-br from-amber-50 to-orange-50/70 p-5 shadow-[0_12px_26px_-24px_rgba(217,119,6,0.65)]">
            <div className="text-xs font-semibold uppercase tracking-wide text-amber-800">Canonical institutional state trend</div>
            <div className="mt-2 text-2xl font-semibold text-slate-950">{titleCase(trendState)}</div>
            <p className="mt-2 text-sm leading-6 text-slate-700">{String(trendInterpretation)}</p>
          </div>
          <div className="rounded-xl border border-blue-100 bg-gradient-to-br from-white to-blue-50/40 p-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Prior state" value={trend.prior_state ?? previousState} detail={formatTimestamp(trend.prior_observed_at, "Timestamp not supplied")} />
              <Field label="Current state" value={trend.current_state ?? currentState} detail={formatTimestamp(trend.current_observed_at, "Timestamp not supplied")} />
              <Field label="Comparison status" value={trend.comparison_status} />
              <Field label="Observation basis" value={trend.basis} />
            </div>
          </div>
        </div>
      </section>

      <section className="mt-5 rounded-2xl border border-teal-200 border-t-4 border-t-teal-600 bg-white p-5 shadow-[0_14px_34px_-30px_rgba(13,148,136,0.45)] md:p-6">
        <div className="max-w-4xl">
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-cyan-700">03 · State transition register</div>
          <h2 className="mt-2 text-lg font-semibold text-slate-950">What changed between the prior and current observations?</h2>
          <p className="mt-2 text-sm leading-6 text-slate-600">Transitions are presented only when a valid chronological comparison is established. A transition is not itself a claim that the state improved or deteriorated.</p>
        </div>
        <div className={`mt-4 rounded-xl border-l-4 border p-4 shadow-sm ${transitionState === "STATE_CHANGED" ? "border-amber-300 border-l-amber-500 bg-amber-50" : transitionState === "NO_STATE_CHANGE_OBSERVED" ? "border-emerald-300 border-l-emerald-600 bg-gradient-to-r from-emerald-50 to-teal-50/50" : "border-blue-200 border-l-blue-600 bg-blue-50/60"}`}>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Transition result</div>
              <div className="mt-1 text-lg font-semibold text-slate-950">{transitionState === "NO_STATE_CHANGE_OBSERVED" ? "No state change observed" : transitionState === "STATE_CHANGED" ? "State changed" : "State transition not established"}</div>
            </div>
            <StateBadge value={transitionState} />
          </div>
          <p className="mt-2 text-sm leading-6 text-slate-700">{String(transition.reason ?? (transitionState === "NO_STATE_CHANGE_OBSERVED" ? "The canonical prior and current states match across an established temporal basis." : transitionState === "STATE_CHANGED" ? "The canonical prior and current states differ. Direction is not inferred from categorical ordering." : "The page does not have a valid, comparable prior/current state pair."))}</p>
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Field label="Previous state" value={transition.previous_state ?? previousState} detail={formatTimestamp(transition.previous_observed_at, "Prior timestamp not supplied")} />
          <Field label="Resulting state" value={transition.current_state ?? currentState} detail={formatTimestamp(transition.current_observed_at, "Current timestamp not supplied")} />
          <Field label="Event / trigger reference" value={transition.event_reference} />
          <Field label="Temporal revalidation" value={transition.revalidation_state ?? data.revalidation_state} />
        </div>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <Field label="Affected pillars" value={arrayStrings(transition.affected_pillars).map((value) => titleCase(value)).join(" · ") || "Not established"} />
          <Field label="Transition basis" value={transition.basis} />
        </div>
      </section>

      <div className="mt-5 grid gap-4 rounded-2xl border border-blue-100 bg-gradient-to-r from-slate-50 to-blue-50/40 p-3 xl:grid-cols-2">
        <Field label="Temporal context" value={data.temporal_context} />
        <Field label="Revalidation state" value={data.revalidation_state} />
      </div>
      {consolidatedLimitations.length ? <section className="mt-5 rounded-2xl border border-amber-200 bg-amber-50 p-5 md:p-6" aria-labelledby="ti05-consolidated-limitations"><div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-amber-800">Reliance limitations · consolidated</div><h2 id="ti05-consolidated-limitations" className="mt-2 text-base font-semibold text-amber-950">Canonical limitations affecting interpretation</h2><ul className="mt-3 space-y-2 text-sm leading-6 text-amber-950">{consolidatedLimitationDetails.map((item, index) => <li key={`ti05-limitation-${index}`} className="rounded-lg border border-amber-200/70 bg-white/60 px-3 py-2"><div>{item.text}</div>{item.owner || item.scope || item.sourceReference ? <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-amber-900">{item.owner ? <span>Owner: {item.owner}</span> : null}{item.scope ? <span>Scope: {item.scope}</span> : null}{item.sourceReference ? <span>Source: {item.sourceReference}</span> : null}</div> : null}</li>)}</ul><p className="mt-3 text-xs leading-5 text-amber-900">Each unique limitation is shown once. Source ownership and formal revalidation determinations remain with their canonical services; missing owner metadata is not inferred.</p></section> : null}
    </>
  );
}

export default function TrustIntelligenceSubdomainSurface({
  workspaceId,
  slug,
  payload,
  revalidationPageIndex = 0,
  onRevalidationPageChange,
}: {
  workspaceId?: number;
  slug: TrustIntelligenceSubdomainSlug;
  payload: SubdomainPayload;
  revalidationPageIndex?: number;
  onRevalidationPageChange?: (nextPage: number) => void;
}) {
  const presentation = useTIWorkspacePresentation();
  const data = subdomainData(payload);
  const graphs = {
    ...asRecord(data.graphs),
    ...asRecord(payload.graphs),
  };
  // TI-05 owns the institutional stability timeline. Do not render unrelated
  // cross-pillar dependency, composition or driver graphs on this surface.
  const galleryGraphs = slug === "stability-trend"
    ? (graphs.trust_stability_timeline ? { trust_stability_timeline: graphs.trust_stability_timeline } : {})
    : graphs;
  let content: ReactNode = null;
  switch (slug) {
    case "cross-pillar-state":
      content = (
        <TrustIntelligenceTI01CrossPillarState
          workspaceId={requireWorkspaceId(workspaceId)}
          data={data}
          canonicalState={asRecord(payload.canonical_state)}
          graphs={graphs}
        />
      );
      break;
    case "institutional-state":
      content = (
        <TrustIntelligenceTI02InstitutionalState
          workspaceId={requireWorkspaceId(workspaceId)}
          data={data}
          canonicalState={asRecord(payload.canonical_state)}
          graphs={graphs}
        />
      );
      break;
    case "composition-drivers":
      content = (
        <TrustIntelligenceTI03CompositionDrivers
          workspaceId={requireWorkspaceId(workspaceId)}
          payload={payload as unknown as Record<string, unknown>}
          analytics={asRecord(payload.data)}
          eliteAnalytics={asRecord(payload.elite_analytics)}
          methodologyVersion={data.methodology_version}
        />
      );
      break;
    case "coverage-confidence-readiness":
      content = (
        <TrustIntelligenceTI04CoverageConfidence
          data={data}
          graphs={graphs}
          methodologyVersion={data.methodology_version}
        />
      );
      break;
    case "stability-trend":
      content = (
        <>
          {stabilityTrend(data, presentation.formatTimestamp)}
          <TrustIntelligenceInstitutionalStabilityTrendGraph graph={asRecord(graphs.trust_stability_timeline)} />
          <TrustIntelligenceTI05PillarAnalyticsTrendExplorer workspaceId={requireWorkspaceId(workspaceId)} />
        </>
      );
      break;
    case "material-change":
      content = (
        <TrustIntelligenceTI06MaterialChange
          workspaceId={requireWorkspaceId(workspaceId)}
          payload={payload as unknown as Record<string, unknown>}
        />
      );
      break;
    case "revalidation":
      content = (
        <TrustIntelligenceTI07Revalidation
          workspaceId={requireWorkspaceId(workspaceId)}
          data={data}
          graphs={graphs}
          payload={payload as unknown as Record<string, unknown>}
          pageIndex={revalidationPageIndex}
          onPageChange={onRevalidationPageChange}
        />
      );
      break;
    case "decision-context":
      content = (
        <TrustIntelligenceTI08DecisionContext
          data={data}
          graphs={graphs}
          canonicalState={asRecord(payload.canonical_state)}
          eliteAnalytics={asRecord(payload.elite_analytics)}
          decisionContextSupport={asRecord(payload.decision_context_support)}
          metadata={asRecord(payload.metadata)}
          temporalContext={asRecord(payload.temporal_context)}
          workspaceId={payload.workspace_id}
          claimId={payload.claim_id}
          versionNumber={payload.version_number}
        />
      );
      break;
    default:
      content = <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-5 py-8 text-center text-sm text-slate-500">This Trust Intelligence subdomain does not currently expose a dedicated presentation.</div>;
  }
  return (
    <div className={(slug === "stability-trend" || slug === "material-change") ? "relative space-y-5 rounded-3xl border border-cyan-200/80 bg-gradient-to-b from-slate-50 via-white to-blue-50/35 p-3 shadow-[0_22px_60px_-48px_rgba(8,145,178,0.55)] sm:p-4 md:p-5" : "space-y-5"}>
      {content}
      {slug !== "cross-pillar-state" && slug !== "institutional-state" && slug !== "composition-drivers" && slug !== "coverage-confidence-readiness" && slug !== "stability-trend" && slug !== "material-change" && slug !== "revalidation" && slug !== "decision-context" && Object.keys(galleryGraphs).length ? (
        <TrustIntelligenceGraphGallery graphs={galleryGraphs} title="Institutional analytical views" />
      ) : null}
    </div>
  );
}
