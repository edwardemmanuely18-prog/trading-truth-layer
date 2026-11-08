import { MetricCard, SectionCard, StateBadge, StateTable, DefinitionGrid, BulletList, KeyValueList } from "./Primitives";
import { arrayOfRecords, pick, recordsFrom, stringList, stringValue } from "./data";
import GraphGallery from "./GraphGallery";

export function OverviewSections({ data }: { data: Record<string, unknown> }) {
  const state = pick(data, "state", "institutional_state", "canonical_state");
  const pillarState = pick(data, "cross_pillar_state", "pillar_state", "pillars");
  const pillars = Array.isArray(pillarState)
    ? arrayOfRecords(pillarState)
    : recordsFrom(pillarState, "pillars", "pillar_states", "items");

  const limitations = stringList(pick(data, "limitations", "reliance_limitations"));
  const graphs = pick(data, "graphs");
  const metadata = pick(data, "metadata");

  return (
    <>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <MetricCard label="Current state" value={pick(state, "current_state", "current", "state")} />
        <MetricCard label="Confidence" value={pick(state, "confidence", "confidence_state")} />
        <MetricCard label="Readiness" value={pick(state, "readiness", "readiness_state")} />
        <MetricCard label="Stability" value={pick(state, "stability", "stability_state")} />
        <MetricCard label="Trend" value={pick(state, "trend", "trend_state")} />
      </div>

      <div className="mt-6 grid gap-5 xl:grid-cols-[1.55fr_0.95fr]">
        <SectionCard
          title="Institutional posture"
          description="The overview presents the current canonical state and does not create a browser-derived score."
        >
          <DefinitionGrid
            entries={[
              { label: "State identity", value: pick(state, "state_id", "identity") },
              { label: "Previous state", value: pick(state, "previous_state", "prior_state", "historical_state") },
              { label: "State transition", value: pick(state, "state_transition", "transition") },
              { label: "Canonical basis", value: pick(state, "canonical_basis", "basis", "state_basis") },
              { label: "Methodology", value: pick(data, "methodology_version", "methodology") },
              { label: "Dependency health", value: pick(data, "dependency_health") },
            ]}
          />
        </SectionCard>

        <SectionCard
          title="Institutional limitations"
          description="Explicit non-establishment and reliance boundaries remain visible."
        >
          <BulletList items={limitations} />
        </SectionCard>
      </div>

      <SectionCard
        title="Cross-pillar posture"
        description="Eleven lower pillars remain authoritative in their own domains; Trust Intelligence presents their governed state."
        className="mt-5"
      >
        <StateTable
          rows={pillars}
          columns={[
            { key: "pillar", label: "Pillar" },
            { key: "pillar_posture", label: "Posture", badge: true },
            { key: "lifecycle", label: "Lifecycle" },
            { key: "verification_state", label: "Verification", badge: true },
            { key: "verification_band", label: "Verification band" },
            { key: "dependency_health", label: "Dependency", badge: true },
            { key: "freshness_state", label: "Freshness", badge: true },
          ]}
        />
      </SectionCard>

      <div className="mt-5">
        <GraphGallery graphs={graphs} title="Institutional analytical views" />
      </div>

      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <SectionCard title="Temporal context" description="Historical state and temporal signals are displayed only when canonical observations exist.">
          <KeyValueList value={pick(data, "temporal_context", "temporal")}/>
        </SectionCard>
        <SectionCard title="Canonical metadata" description="Ownership, source and methodology remain visible for institutional inspection.">
          <KeyValueList value={metadata}/>
        </SectionCard>
      </div>
    </>
  );
}
