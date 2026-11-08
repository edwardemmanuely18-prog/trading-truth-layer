import { BulletList, DefinitionGrid, KeyValueList, MetricCard, SectionCard, StateBadge, StateTable } from "./Primitives";
import { arrayOfRecords, pick, recordsFrom, stringList, stringValue } from "./data";
import type { TIRecord } from "./types";

export function CrossPillarContent({ data }: { data: TIRecord }) {
  const source = pick(data, "pillars", "pillar_states", "cross_pillar_state");
  const rows = Array.isArray(source) ? arrayOfRecords(source) : recordsFrom(source, "pillars", "pillar_states", "items");

  return (
    <>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <MetricCard label="Pillars represented" value={rows.length} detail="Current lower-pillar records" />
        <MetricCard label="Reconstruction" value={pick(data, "reconstruction_completeness", "reconstruction_state", "completeness")} />
        <MetricCard label="Dependency health" value={pick(data, "dependency_health", "health_state")} />
        <MetricCard label="Freshness" value={pick(data, "freshness_state", "freshness")} />
        <MetricCard label="Coverage" value={pick(data, "coverage_state", "coverage")} />
      </div>
      <SectionCard title="Canonical pillar reconstruction" description="Each row represents governed dependency state consumed by the synthesis layer.">
        <StateTable
          rows={rows}
          columns={[
            { key: "pillar", label: "Pillar" },
            { key: "source_claim_id", label: "Source claim" },
            { key: "source_version", label: "Version" },
            { key: "pillar_posture", label: "Posture", badge: true },
            { key: "lifecycle", label: "Lifecycle" },
            { key: "verification_state", label: "Verification", badge: true },
            { key: "dependency_health", label: "Dependency", badge: true },
            { key: "freshness_state", label: "Freshness", badge: true },
          ]}
        />
      </SectionCard>
      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <SectionCard title="Reconstruction basis" description="The current synthesis input boundary and its completeness.">
          <DefinitionGrid entries={[
            { label: "Snapshot", value: pick(data, "snapshot_id", "composite_snapshot_id") },
            { label: "Projection state", value: pick(data, "projection_state") },
            { label: "Reconstruction status", value: pick(data, "reconstruction_state", "status") },
            { label: "Lower-pillar count", value: rows.length },
          ]} />
        </SectionCard>
        <SectionCard title="Limitations and unresolved dependencies">
          <BulletList items={stringList(pick(data, "limitations", "unresolved_dependencies"))} />
        </SectionCard>
      </div>
    </>
  );
}

export function InstitutionalStateContent({ data }: { data: TIRecord }) {
  const limitations = stringList(pick(data, "limitations", "reliance_limitations"));
  return (
    <>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <MetricCard label="Current state" value={pick(data, "current_state", "state")} />
        <MetricCard label="Previous state" value={pick(data, "previous_state", "prior_state", "historical_state")} />
        <MetricCard label="Confidence" value={pick(data, "confidence")} />
        <MetricCard label="Readiness" value={pick(data, "readiness", "readiness_state")} />
        <MetricCard label="Stability" value={pick(data, "stability", "stability_state")} />
      </div>
      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <SectionCard title="State identity" description="The canonical identity and temporal relationship of the institutional state.">
          <DefinitionGrid entries={[
            { label: "State ID", value: pick(data, "state_id", "identity") },
            { label: "Transition", value: pick(data, "state_transition", "transition") },
            { label: "Trend", value: pick(data, "trend", "trend_state") },
            { label: "Methodology", value: pick(data, "methodology_version", "methodology") },
            { label: "As of", value: pick(data, "observed_at", "generated_at") },
            { label: "Canonical source", value: pick(data, "canonical_basis", "basis") },
          ]} />
        </SectionCard>
        <SectionCard title="Canonical basis" description="The governed dependencies supporting the current state.">
          <KeyValueList value={pick(data, "canonical_basis", "basis", "state_basis")} />
        </SectionCard>
      </div>
      <SectionCard title="Limitations" description="Non-establishment is a first-class output of institutional trust state." className="mt-5">
        <BulletList items={limitations} />
      </SectionCard>
    </>
  );
}

export function CompositionDriversContent({ data }: { data: TIRecord }) {
  const groups = [
    { title: "Established drivers", keys: ["established_drivers", "established"] },
    { title: "Developing drivers", keys: ["developing_drivers", "developing"] },
    { title: "Limiting drivers", keys: ["limiting_drivers", "limiting"] },
    { title: "Insufficient drivers", keys: ["insufficient_drivers", "insufficient"] },
  ] as const;

  return (
    <>
      <div className="rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4 text-sm leading-6 text-slate-700">
        Institutional composition is represented as governed state and explicit drivers. No unsupported numerical pillar contribution is created in the browser.
      </div>
      <div className="mt-5 grid gap-4 xl:grid-cols-2">
        {groups.map((group) => (
          <SectionCard key={group.title} title={group.title}>
            <BulletList items={stringList(pick(data, ...group.keys))} />
          </SectionCard>
        ))}
      </div>
      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <SectionCard title="Composition layers" description="Canonical composition relationships supplied by the backend.">
          <KeyValueList value={pick(data, "composition_layers", "layers")} />
        </SectionCard>
        <SectionCard title="Freshness and dependency pressure" description="Context that can limit reliance on otherwise established drivers.">
          <KeyValueList value={pick(data, "freshness_pressure", "dependency_pressure")} />
        </SectionCard>
      </div>
    </>
  );
}

export function CoverageConfidenceReadinessContent({ data }: { data: TIRecord }) {
  const coverage = pick(data, "coverage");
  const confidence = pick(data, "confidence", "confidence_dimensions");
  const readiness = pick(data, "readiness", "readiness_state");
  return (
    <>
      <div className="grid gap-3 md:grid-cols-3">
        <MetricCard label="Coverage" value={typeof coverage === "object" && coverage !== null ? pick(coverage, "state", "status", "coverage_state") : coverage} detail="Availability of required information" />
        <MetricCard label="Confidence" value={typeof confidence === "object" && confidence !== null ? pick(confidence, "state", "status") : confidence} detail="Strength of the canonical basis" />
        <MetricCard label="Readiness" value={typeof readiness === "object" && readiness !== null ? pick(readiness, "state", "status") : readiness} detail="Institutional readiness from governed dependencies" />
      </div>
      <div className="mt-5 grid gap-5 xl:grid-cols-3">
        <SectionCard title="Coverage" description="Required, current, stale, missing, unavailable and unresolved information.">
          <KeyValueList value={coverage} />
        </SectionCard>
        <SectionCard title="Confidence" description="Evidence availability, verification availability, freshness and dependency health.">
          <KeyValueList value={confidence} />
        </SectionCard>
        <SectionCard title="Readiness" description="Readiness basis, blockers and limitations.">
          <KeyValueList value={readiness} />
        </SectionCard>
      </div>
      <SectionCard title="Readiness blockers and limitations" className="mt-5">
        <BulletList items={stringList(pick(data, "blockers", "limitations", "readiness_blockers"))} />
      </SectionCard>
    </>
  );
}

export function StabilityTrendContent({ data }: { data: TIRecord }) {
  const observations = recordsFrom(data, "history", "historical_observations", "state_history", "observations");
  return (
    <>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <MetricCard label="Current state" value={pick(data, "current_state", "current")} />
        <MetricCard label="Previous state" value={pick(data, "previous_state", "prior_state", "historical_state")} />
        <MetricCard label="Stability" value={pick(data, "stability", "stability_state")} />
        <MetricCard label="Trend" value={pick(data, "trend", "trend_state")} />
        <MetricCard label="Transition" value={pick(data, "state_transition", "transition")} />
      </div>
      <SectionCard title="Temporal relationship" description="Historical state and current state remain explicitly differentiated.">
        <DefinitionGrid entries={[
          { label: "Change basis", value: pick(data, "change_basis", "basis") },
          { label: "Freshness pressure", value: pick(data, "freshness_pressure") },
          { label: "Temporal context", value: pick(data, "temporal_context") },
          { label: "Material change state", value: pick(data, "material_change_state") },
        ]} />
      </SectionCard>
      <SectionCard title="Historical observations" description="Only canonical observations are displayed. Unsupported history is never synthesized." className="mt-5">
        {observations.length ? (
          <div className="space-y-3">
            {observations.map((item, index) => (
              <div key={index} className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 lg:flex-row lg:items-start lg:justify-between">
                <div>
                  <div className="text-sm font-semibold text-slate-950">{stringValue(item.state ?? item.status ?? item.value)}</div>
                  <div className="mt-1 text-xs text-slate-500">{stringValue(item.timestamp ?? item.observed_at ?? item.effective_at, "Timestamp not supplied")}</div>
                </div>
                <StateBadge value={item.materiality ?? item.change_state} />
              </div>
            ))}
          </div>
        ) : (
          <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">No canonical historical state observations are currently available.</div>
        )}
      </SectionCard>
    </>
  );
}

export function MaterialChangeContent({ data }: { data: TIRecord }) {
  const observations = recordsFrom(data, "observations", "events", "trust_events", "items");
  return (
    <>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Materiality" value={pick(data, "materiality", "materiality_state")} />
        <MetricCard label="Observation state" value={pick(data, "observation_state", "status")} />
        <MetricCard label="Affected pillars" value={pick(data, "affected_pillar_count", "affected_count")} />
        <MetricCard label="Revalidation" value={pick(data, "revalidation_required", "revalidation_state")} />
      </div>
      <SectionCard title="Observed trust events" description="Observations originate in the governed temporal substrate." className="mt-5">
        <StateTable
          rows={observations}
          columns={[
            { key: "event_type", label: "Event" },
            { key: "affected_pillar", label: "Affected pillar" },
            { key: "materiality", label: "Materiality", badge: true },
            { key: "observed_at", label: "Observed" },
            { key: "effective_at", label: "Effective" },
            { key: "revalidation_required", label: "Revalidation", badge: true },
          ]}
        />
      </SectionCard>
      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <SectionCard title="Impact context">
          <KeyValueList value={pick(data, "impact_context", "impact", "change_basis")} />
        </SectionCard>
        <SectionCard title="Scope affected">
          <BulletList items={stringList(pick(data, "affected_pillars", "affected_dependencies", "scope"))} />
        </SectionCard>
      </div>
    </>
  );
}

export function RevalidationContent({ data }: { data: TIRecord }) {
  const requests = recordsFrom(data, "open_requests", "requests", "revalidation_requests", "items");
  return (
    <>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Required" value={pick(data, "revalidation_required", "required")} />
        <MetricCard label="Trigger" value={pick(data, "trigger_family", "trigger")}/>
        <MetricCard label="Minimum scope" value={pick(data, "minimum_scope", "revalidation_scope", "scope")}/>
        <MetricCard label="Materiality" value={pick(data, "materiality", "materiality_state")}/>
      </div>
      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <SectionCard title="Trigger rationale" description="Temporal Trust remains authoritative for trigger classification and affected scope.">
          <KeyValueList value={pick(data, "rationale", "trigger_context", "basis")} />
        </SectionCard>
        <SectionCard title="Historical impact">
          <KeyValueList value={pick(data, "historical_state_impact", "history_impact")} />
        </SectionCard>
      </div>
      <SectionCard title="Open revalidation requests" className="mt-5">
        <StateTable
          rows={requests}
          columns={[
            { key: "request_id", label: "Request" },
            { key: "status", label: "Status", badge: true },
            { key: "trigger_family", label: "Trigger" },
            { key: "scope", label: "Scope" },
            { key: "priority", label: "Priority", badge: true },
            { key: "created_at", label: "Created" },
          ]}
        />
      </SectionCard>
    </>
  );
}

export function DecisionContextContent({ data }: { data: TIRecord }) {
  return (
    <>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <MetricCard label="Current state" value={pick(data, "current_state", "current")}/>
        <MetricCard label="Prior state" value={pick(data, "prior_state", "previous_state")}/>
        <MetricCard label="Delta" value={pick(data, "diligence_delta", "delta")}/>
        <MetricCard label="Confidence change" value={pick(data, "confidence_change")}/>
        <MetricCard label="Reliance context" value={pick(data, "reliance_context", "institutional_reliance_context")}/>
      </div>
      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <SectionCard title="Changed dimensions" description="The current state is contextualized against its prior governed state.">
          <BulletList items={stringList(pick(data, "changed_dimensions", "changes"))} />
        </SectionCard>
        <SectionCard title="Primary drivers">
          <BulletList items={stringList(pick(data, "primary_drivers", "drivers"))} />
        </SectionCard>
      </div>
      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <SectionCard title="Institutional reliance context" description="What the current canonical state can support, and its explicit boundaries.">
          <KeyValueList value={pick(data, "institutional_reliance_context", "reliance_context")} />
        </SectionCard>
        <SectionCard title="Limitations">
          <BulletList items={stringList(pick(data, "limitations", "reliance_limitations"))} />
        </SectionCard>
      </div>
    </>
  );
}
