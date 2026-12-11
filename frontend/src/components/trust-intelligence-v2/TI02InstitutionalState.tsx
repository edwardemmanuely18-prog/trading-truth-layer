"use client";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import type { TrustIntelligenceSubdomainSlug } from "@/lib/api";
import TrustIntelligenceGraphGallery from "./TrustIntelligenceGraphGallery";
import { DefinitionGrid, Limitations, MetricCard, SectionCard, StateBadge, TagList } from "./TrustIntelligencePrimitives";
import { asRecord, arrayStrings, humanizeKey, recordArray, stringValue, titleCase } from "./TrustIntelligenceUtils";
type Props = {
  workspaceId: number;
  data: Record<string, unknown>;
  canonicalState?: Record<string, unknown>;
  graphs?: Record<string, unknown>;
};
function stateValue(data: Record<string, unknown>, canonical: Record<string, unknown>, key: string): unknown {
  return data[key] ?? canonical[key];
}
function dimensionValue(dimensions: Record<string, unknown>, key: string): string {
  return titleCase(dimensions[key], "Not established");
}
function coverageField(coverage: Record<string, unknown>, key: string): unknown {
  return coverage[key] ?? coverage[key.replace(/_count$/, "")];
}
function pillarRows(data: Record<string, unknown>, canonical: Record<string, unknown>) {
  const source = recordArray(data.pillar_states);
  if (source.length) return source;
  return recordArray(canonical.pillar_states);
}
function selectedGraphs(graphs: Record<string, unknown>): Record<string, unknown> {
  const keys = [
    "institutional_trust_state_timeline",
    "capital_allocation_readiness_state_graph",
    "confidence_evidence_quality_graph",
  ];
  return Object.fromEntries(keys.filter((key) => graphs[key]).map((key) => [key, graphs[key]]));
}
export default function TrustIntelligenceTI02InstitutionalState({ workspaceId, data, canonicalState = {}, graphs = {} }: Props) {
  const presentation = useTIWorkspacePresentation();
  const canonical = asRecord(canonicalState);
  const readiness = asRecord(data.readiness_context ?? canonical.readiness);
  const confidenceDimensions = asRecord(data.confidence_dimensions ?? canonical.confidence_dimensions);
  const coverage = asRecord(data.coverage ?? canonical.coverage);
  const dependencyHealth = asRecord(data.dependency_health ?? canonical.dependency_health);
  const diligenceDelta = asRecord(data.diligence_delta ?? canonical.diligence_delta);
  const rows = pillarRows(data, canonical);
  const state = stateValue(data, canonical, "current_state");
  const confidence = stateValue(data, canonical, "confidence");
  const readinessState = stateValue(data, canonical, "readiness");
  const stability = stateValue(data, canonical, "stability");
  const trend = stateValue(data, canonical, "trend");
  const historical = stateValue(data, canonical, "historical_state");
  const previous = stateValue(data, canonical, "previous_state") ?? diligenceDelta.prior_state;
  const stateBasis = arrayStrings(data.state_basis ?? asRecord(canonical.decision_context).state_basis);
  const drivers = arrayStrings(data.primary_drivers ?? asRecord(canonical.decision_context).primary_drivers);
  const limitations = data.limitations ?? canonical.limitations;
  const methodologyVersion = stateValue(data, canonical, "methodology_version");
  const generatedAt = stateValue(data, canonical, "generated_at") ?? canonical.generated_at;
  const stateId = stateValue(data, canonical, "state_id");
  const claimId = stateValue(data, canonical, "claim_id");
  const versionNumber = stateValue(data, canonical, "version_number");
  const selectedGraphData = selectedGraphs(graphs);
  const relianceState = data.reliance_state ?? readinessState;
  return (
    <div className="space-y-5">
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <MetricCard label="Current state" value={state} />
        <MetricCard label="Confidence" value={confidence} accent="teal" />
        <MetricCard label="Readiness" value={readinessState} accent="teal" />
        <MetricCard label="Stability" value={stability} />
        <MetricCard label="Trend" value={trend} accent="amber" />
      </div>
      <div className="grid gap-5 xl:grid-cols-[1.35fr_0.95fr]">
        <SectionCard title="Current institutional state" description="The present governed Institutional Trust state and its canonical identity.">
          <DefinitionGrid entries={[
            { label: "State", value: state, emphasize: true },
            { label: "Previous state", value: previous },
            { label: "Historical state", value: historical },
            { label: "State basis", value: stateBasis.join(" · ") },
            { label: "Generated", value: generatedAt ? presentation.formatTimestamp(generatedAt) : undefined },
            { label: "State reference", value: stateId, emphasize: true },
            { label: "Workspace", value: workspaceId },
            { label: "Canonical claim", value: claimId },
            { label: "Canonical version", value: versionNumber },
            { label: "Methodology", value: methodologyVersion },
          ]} />
          <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
            <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Current state explanation</div>
            <div className="mt-2 text-sm leading-6 text-slate-700">
              {drivers.length ? drivers.map((driver, index) => <div key={`${driver}-${index}`}>{titleCase(driver)}</div>) : "The canonical projection does not supply additional state drivers."}
            </div>
          </div>
        </SectionCard>
        <SectionCard title="Reliance boundary" description="This domain explains institutional condition; it does not make an investment decision.">
          <DefinitionGrid entries={[
            { label: "Reliance state", value: relianceState, emphasize: true },
            { label: "Institutional use", value: data.institutional_use },
            { label: "Investment recommendation", value: data.investment_recommendation === false ? "Not provided" : data.investment_recommendation },
            { label: "Universal numeric trust score", value: data.universal_numeric_trust_score === false ? "Not used" : data.universal_numeric_trust_score },
            { label: "Reliance basis", value: arrayStrings(data.reliance_basis ?? readiness.basis).join(" · ") },
            { label: "Revalidation state", value: data.revalidation_state },
          ]} />
        </SectionCard>
      </div>
      <div className="grid gap-5 xl:grid-cols-2">
        <SectionCard title="Confidence dimensions" description="Explicit evidence and dependency dimensions; no composite score is calculated in the browser.">
          <div className="grid gap-3 sm:grid-cols-2">
            {["evidence_availability", "verification_availability", "freshness", "cross_pillar_completeness", "dependency_health"].map((key) => (
              <div key={key} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">{humanizeKey(key)}</div>
                <div className="mt-1 text-sm font-semibold text-slate-900">{dimensionValue(confidenceDimensions, key)}</div>
              </div>
            ))}
          </div>
        </SectionCard>
        <SectionCard title="Readiness basis" description="The current institutional reliance state and its canonical basis.">
          <div className="space-y-3">
            <div><StateBadge value={readiness.state ?? readinessState} /></div>
            <TagList title="Basis" items={readiness.basis} />
            <TagList title="Blockers" items={readiness.blockers} />
          </div>
        </SectionCard>
      </div>
      <div className="grid gap-5 xl:grid-cols-2">
        <SectionCard title="Coverage summary" description="Institutional-state coverage consequence from the eleven-pillar canonical dependency set.">
          <DefinitionGrid entries={[
            { label: "Required", value: coverageField(coverage, "required") },
            { label: "Selected", value: coverageField(coverage, "selected") },
            { label: "Current", value: coverageField(coverage, "current") },
            { label: "Stale", value: coverageField(coverage, "stale") },
            { label: "Missing", value: coverageField(coverage, "missing") },
            { label: "Unavailable", value: coverageField(coverage, "unavailable") },
            { label: "Projection errors", value: coverageField(coverage, "projection_error") },
            { label: "Unresolved", value: coverageField(coverage, "unresolved") },
          ]} />
        </SectionCard>
        <SectionCard title="Dependency health" description="Bounded dependency condition supporting the present institutional state.">
          <DefinitionGrid entries={Object.entries(dependencyHealth).slice(0, 10).map(([key, value]) => ({ label: humanizeKey(key), value }))} />
        </SectionCard>
      </div>
      <SectionCard title="State basis across lower pillars" description="Direct view of the eleven lower-pillar states that form the canonical institutional basis.">
        <div className="overflow-x-auto rounded-xl border border-slate-200">
          <table className="min-w-full text-left text-xs">
            <thead className="bg-slate-50 text-[9px] uppercase tracking-[0.12em] text-slate-500">
              <tr><th className="px-3 py-3">Pillar</th><th className="px-3 py-3">Posture</th><th className="px-3 py-3">Lifecycle</th><th className="px-3 py-3">Verification</th><th className="px-3 py-3">Freshness</th><th className="px-3 py-3">Dependency</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((row, index) => (
                <tr key={`${String(row.pillar ?? index)}`} className="align-top">
                  <td className="px-3 py-3 font-semibold text-slate-900">{titleCase(row.pillar)}</td>
                  <td className="px-3 py-3"><StateBadge value={row.posture ?? row.pillar_posture} /></td>
                  <td className="px-3 py-3">{titleCase(row.lifecycle)}</td>
                  <td className="px-3 py-3">{titleCase(row.verification_state)}{row.verification_band ? ` · ${titleCase(row.verification_band)}` : ""}</td>
                  <td className="px-3 py-3">{titleCase(row.freshness_state ?? row.snapshot_state)}</td>
                  <td className="px-3 py-3">{titleCase(row.dependency_state ?? row.dependency_health)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </SectionCard>
      {selectedGraphData && Object.keys(selectedGraphData).length ? (
        <TrustIntelligenceGraphGallery graphs={selectedGraphData} title="Institutional state history" />
      ) : null}
      <div className="grid gap-5 xl:grid-cols-2">
        <SectionCard title="Change and revalidation context" description="Current state changes are presented only where canonical temporal context is available.">
          <DefinitionGrid entries={[
            { label: "Delta status", value: diligenceDelta.status },
            { label: "Prior state", value: diligenceDelta.prior_state },
            { label: "Current state", value: diligenceDelta.current_state },
            { label: "Changed dimensions", value: arrayStrings(diligenceDelta.changed_dimensions).map((item) => titleCase(item)).join(" · ") },
            { label: "Revalidation state", value: data.revalidation_state },
          ]} />
          <TagList title="Affected pillars" items={data.affected_pillars ?? diligenceDelta.affected_pillars} />
        </SectionCard>
        <SectionCard title="Methodology and provenance" description="Canonical ownership and methodology metadata used for this institutional state.">
          <DefinitionGrid entries={[
            { label: "Source", value: "Institutional Trust" },
            { label: "Verification owner", value: "TVS" },
            { label: "Analytics owner", value: "DAS" },
            { label: "Performance owner", value: "TPS" },
            { label: "Temporal owner", value: "Temporal Trust" },
            { label: "Methodology", value: methodologyVersion },
            { label: "Basis", value: data.basis ?? canonical.basis },
          ]} />
        </SectionCard>
      </div>
      <Limitations items={limitations} />
    </div>
  );
}
