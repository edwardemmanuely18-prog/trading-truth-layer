"use client";

import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import {
  DefinitionGrid,
  Limitations,
  MetricCard,
  SectionCard,
  StateBadge,
  TagList,
} from "./TrustIntelligencePrimitives";
import {
  arrayStrings,
  asRecord,
  humanizeKey,
  recordArray,
  stringValue,
  titleCase,
} from "./TrustIntelligenceUtils";
import TrustIntelligenceInstitutionalMonitoringGraphs from "./TrustIntelligenceInstitutionalMonitoringGraphs";

type Props = {
  workspaceId: number;
  data: Record<string, unknown>;
  canonicalState?: Record<string, unknown>;
  graphs?: Record<string, unknown>;
};

function stateValue(
  data: Record<string, unknown>,
  canonical: Record<string, unknown>,
  key: string,
): unknown {
  return data[key] ?? canonical[key];
}

function numberValue(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}


function coverageField(coverage: Record<string, unknown>, key: string): unknown {
  return (
    coverage[key] ??
    coverage[`${key}_count`] ??
    coverage[key.replace(/_count$/, "")]
  );
}

function pillarRows(
  data: Record<string, unknown>,
  canonical: Record<string, unknown>,
): Record<string, unknown>[] {
  const source = recordArray(data.pillar_states);
  if (source.length) return source;
  return recordArray(canonical.pillar_states);
}

function limitingPillars(rows: Record<string, unknown>[]): string[] {
  return rows
    .filter((row) => {
      const posture = String(row.posture ?? row.pillar_posture ?? "").toUpperCase();
      return posture === "LIMITED" || posture === "INSUFFICIENT";
    })
    .map((row) => titleCase(row.pillar))
    .filter(Boolean);
}

function postureCounts(rows: Record<string, unknown>[]): Array<[string, number]> {
  const counts = new Map<string, number>();
  for (const row of rows) {
    const posture = titleCase(row.posture ?? row.pillar_posture, "Not established");
    counts.set(posture, (counts.get(posture) ?? 0) + 1);
  }
  return Array.from(counts.entries()).sort((left, right) => right[1] - left[1]);
}

function cleanSentence(value: unknown): string {
  const raw = stringValue(value, "").trim();
  if (!raw) return "";
  const withoutToken = raw.replace(/\s*\([^)]*\)\.?\s*$/u, "");
  const normalized = withoutToken.replace(/\s+/g, " ").trim();
  if (!normalized) return "";
  return `${normalized.charAt(0).toUpperCase()}${normalized.slice(1).replace(/\.$/u, ".")}`;
}

function cleanLimitations(value: unknown): string[] {
  return arrayStrings(value).map(cleanSentence).filter(Boolean);
}

function truncateIdentifier(value: unknown): string {
  const text = stringValue(value, "Not established");
  if (text.length <= 22) return text;
  return `${text.slice(0, 10)}…${text.slice(-8)}`;
}


function stateRationale(
  state: unknown,
  limiting: string[],
  developingCount: number,
  stateBasis: string[],
): string[] {
  if (limiting.length) {
    return limiting.map(
      (pillar) => `${pillar}: limited or conditional verification posture.`,
    );
  }

  if (String(state ?? "").toUpperCase() === "DEVELOPING" && developingCount > 0) {
    return [`${developingCount} lower-pillar states are currently developing.`];
  }

  return stateBasis.slice(0, 2).map(cleanSentence).filter(Boolean);
}

function methodologyDisplay(value: unknown): string {
  const raw = stringValue(value, "Not established").trim();
  if (!raw) return "Not established";
  const version = raw.match(/(\d+(?:\.\d+)*)\s*$/)?.[1];
  if (version) return `State methodology ${version}`;
  const cleaned = raw
    .replace(/\bTI\b/gi, "")
    .replace(/\bELITE\b/gi, "")
    .replace(/\bV(?:ERSION)?[-_ ]?\d+(?:\.\d+)*\b/gi, "")
    .replace(/[-_]+/g, " ")
    .replace(/\s{2,}/g, " ")
    .trim();
  return cleaned ? titleCase(cleaned) : "Not established";
}

function readableBasis(value: unknown): string {
  const raw = stringValue(value, "").trim();
  if (!raw) return "";
  const normalized = raw
    .replace(/\s+/g, " ")
    .replace(/\bInstitutional Trust Posture\b/gi, "Institutional posture")
    .replace(/\bReliance Remains\b/gi, "reliance remains")
    .replace(/\bConfidence Classification\b/gi, "confidence classification")
    .replace(/\bIs\b/g, "is")
    .replace(/\bOn The\b/gi, "on the")
    .replace(/\bStated Limitations\b/gi, "stated limitations")
    .trim();
  return normalized.charAt(0).toUpperCase() + normalized.slice(1);
}


function readableSelectionRule(value: unknown): string {
  const raw = stringValue(value, "").trim();
  if (!raw) return "Not established";
  const labels: Record<string, string> = {
    LIMITING_CONSTRAINT: "A limiting verification condition takes precedence",
    STALE_DEPENDENCY_CONSTRAINT: "A stale dependency takes precedence",
    INSUFFICIENT_PILLAR_POSTURE: "An insufficient verification posture takes precedence",
    BLOCKING_DEPENDENCY_CONDITION: "A blocking dependency condition takes precedence",
    DEVELOPING_PILLAR_POSTURE: "Developing pillar posture",
    ALL_PILLARS_ESTABLISHED: "All required pillars are established",
    SUPPORTED_CURRENT_SYNTHESIS: "Current dependencies are supported without an established-state condition",
  };
  return labels[raw] ?? titleCase(raw);
}

function readablePriority(values: string[]): string {
  return values.length ? values.map((value) => titleCase(value)).join(" → ") : "Not established";
}


function InstitutionalClassificationDictionary({ data }: { data: Record<string, unknown> }) {
  const dictionary = asRecord(data.classification_dictionary);
  const groups = recordArray(dictionary.dimensions);
  return (
    <SectionCard
      title="Institutional classification dictionary"
      description="Canonical classifications and assignment conditions used by the Institutional Trust methodology. Definitions are supplied by the backend rule contract; this reference does not introduce additional scoring."
    >
      {groups.length ? (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          {groups.map((group) => {
            const entries = recordArray(group.entries);
            return (
              <div key={String(group.key)} className="min-w-0 rounded-xl border border-slate-300 bg-white p-3.5">
                <div className="text-xs font-bold text-slate-950">{stringValue(group.label, humanizeKey(group.key))}</div>
                <div className="mt-1 text-[10px] leading-4 text-slate-500">Owner: {stringValue(group.owner, "Not supplied")}</div>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {entries.map((entry) => (
                    <span key={String(entry.value)} className="rounded-md border border-slate-300 bg-slate-50 px-2 py-1 text-[10px] font-semibold text-slate-800">
                      {stringValue(entry.label, titleCase(entry.value))}
                    </span>
                  ))}
                </div>
                <div className="mt-3 space-y-2">
                  {entries.map((entry) => (
                    <details key={`detail-${String(entry.value)}`} className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2">
                      <summary className="cursor-pointer text-[11px] font-semibold text-slate-800">{stringValue(entry.label, titleCase(entry.value))}</summary>
                      <p className="mt-2 text-[11px] leading-5 text-slate-700">{stringValue(entry.definition, "Definition not supplied by the canonical dictionary.")}</p>
                      <div className="mt-2 text-[9px] uppercase tracking-wide text-slate-500">Assignment basis</div>
                      <div className="mt-1 break-words text-[10px] text-slate-700">{humanizeKey(entry.assignment_basis)}</div>
                    </details>
                  ))}
                </div>
                <div className="mt-3 border-t border-slate-200 pt-2 text-[9px] leading-4 text-slate-500">
                  Rule: {stringValue(group.rule_id, "Not supplied")}<br />
                  Version: {stringValue(group.rule_version, stringValue(group.version_status, "Not separately versioned"))}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-300 p-4 text-sm text-slate-600">
          The canonical classification dictionary is not present in this materialized Institutional State projection. No frontend vocabulary is substituted.
        </div>
      )}
      {arrayStrings(dictionary.limitations).length ? (
        <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-600">
          {arrayStrings(dictionary.limitations).map((item) => <div key={item}>• {item}</div>)}
        </div>
      ) : null}
    </SectionCard>
  );
}

export default function TrustIntelligenceTI02InstitutionalState({
  workspaceId,
  data,
  canonicalState = {},
  graphs = {},
}: Props) {
  const presentation = useTIWorkspacePresentation();
  const canonical = asRecord(canonicalState);
  const readiness = asRecord(data.readiness_context ?? canonical.readiness);
  const confidenceDimensions = asRecord(
    data.confidence_dimensions ?? canonical.confidence_dimensions,
  );
  const coverage = asRecord(data.coverage ?? canonical.coverage);
  const dependencyHealth = asRecord(
    data.dependency_health ?? canonical.dependency_health,
  );
  const diligenceDelta = asRecord(
    data.diligence_delta ?? canonical.diligence_delta,
  );
  const temporalContext = asRecord(
    data.temporal_context ?? canonical.temporal_context,
  );
  const stateTransition = asRecord(data.state_transition ?? canonical.state_transition);
  const stateHistoryContext = asRecord(data.state_history_context ?? canonical.state_history_context);
  const formalTemporal = asRecord(data.formal_temporal_revalidation ?? canonical.formal_temporal_revalidation);
  const provenanceManifest = asRecord(data.provenance_manifest ?? canonical.provenance_manifest);
  const confidenceDetermination = asRecord(data.confidence_determination ?? canonical.confidence_determination);
  const readinessRule = asRecord(readiness.rule);
  const readinessInputs = asRecord(readiness.inputs);
  const rows = pillarRows(data, canonical);

  const state = stateValue(data, canonical, "current_state");
  const confidence = stateValue(data, canonical, "confidence");
  const readinessState = stateValue(data, canonical, "readiness");
  const stability = stateValue(data, canonical, "stability");
  const trend = stateValue(data, canonical, "trend");
  const historical = stateValue(data, canonical, "historical_state");
  // Previous state is sourced only from retained canonical history, not the diligence delta.
  const previous = stateValue(data, canonical, "previous_state") ?? null;

  const stateBasis = arrayStrings(
    data.state_basis ?? asRecord(canonical.decision_context).state_basis,
  );
  const stateDetermination = asRecord(
    data.state_determination ?? canonical.state_determination,
  );
  const determinationSelectedState = stateDetermination.selected_state ?? state;
  const determinationRuleCode = stringValue(
    stateDetermination.rule_code,
    "UNRESOLVED",
  );
  const determinationInterpretation = stringValue(
    stateDetermination.interpretation,
    "The canonical state-selection rationale is not currently supplied.",
  );
  const determinationBasis = arrayStrings(stateDetermination.selection_basis);
  const determinationLimiting = arrayStrings(stateDetermination.limiting_pillars);
  const determinationBlocking = arrayStrings(stateDetermination.blocking_pillars);
  const determinationStale = arrayStrings(stateDetermination.stale_pillars);
  const determinationDeveloping = arrayStrings(stateDetermination.developing_pillars);
  const determinationEstablished = arrayStrings(stateDetermination.established_pillars);
  const determinationPriority = arrayStrings(stateDetermination.priority_order);
  const limitations = cleanLimitations(data.limitations ?? canonical.limitations);
  const methodologyVersion = stateValue(data, canonical, "methodology_version");
  const generatedAt =
    stateValue(data, canonical, "generated_at") ?? canonical.generated_at;
  const stateId = stateValue(data, canonical, "state_id");
  const claimId = stateValue(data, canonical, "claim_id");
  const versionNumber = stateValue(data, canonical, "version_number");

  const relianceState = data.reliance_state ?? readinessState;
  const institutionalUse = data.institutional_use ?? "INSTITUTIONAL_REVIEW_CONTEXT";
  const limiting = limitingPillars(rows);
  const postureDistribution = postureCounts(rows);
  const developingCount = postureDistribution.find(
    ([posture]) => posture.toUpperCase() === "DEVELOPING",
  )?.[1] ?? 0;
  const rationale = stateRationale(state, limiting, developingCount, stateBasis);

  const comparisonStatus = stringValue(stateTransition.comparison_status, "NOT_ESTABLISHED").toUpperCase();
  const deltaStatus = stringValue(stateTransition.state, comparisonStatus === "ESTABLISHED" ? "NOT_ESTABLISHED" : comparisonStatus).toUpperCase();
  const changedDimensions = comparisonStatus === "ESTABLISHED" ? arrayStrings(diligenceDelta.changed_dimensions) : [];
  const revalidationState = data.revalidation_state ?? formalTemporal.revalidation_status ?? diligenceDelta.revalidation_state;
  const revalidationReasons = arrayStrings(
    data.contextual_reconsideration_reasons ?? data.revalidation_reasons,
  );
  const formalReasons = arrayStrings(formalTemporal.reasons ?? temporalContext.reasons);
  const inputPillarStates = recordArray(stateDetermination.input_pillar_states);
  const limitingInputRows = inputPillarStates.filter((item) => determinationLimiting.includes(String(item.pillar ?? "").toUpperCase()));

  const dependencyRequired = coverageField(coverage, "required");
  const dependencyCurrent =
    dependencyHealth.healthy_count !== undefined && dependencyRequired !== undefined
      ? `${dependencyHealth.healthy_count} / ${dependencyRequired}`
      : dependencyHealth.all_current === true
        ? "All current"
        : dependencyHealth.all_current === false
          ? "Not all current"
          : dependencyHealth.healthy_count;

  return (
    <div className="space-y-4">
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <MetricCard label="Current state" value={state} />
        <MetricCard label="Confidence" value={confidence} accent="teal" />
        <MetricCard label="Readiness" value={readinessState} accent="teal" />
        <MetricCard label="Stability" value={stability} />
        <MetricCard label="Trend" value={trend} accent="amber" />
      </div>

      <InstitutionalClassificationDictionary data={data} />

      <div className="grid items-start gap-4 xl:grid-cols-[1.3fr_0.95fr]">
        <SectionCard
          title="Current institutional state"
          description="The present governed institutional posture and the basis supporting it."
        >
          <div className="grid gap-3 sm:grid-cols-3">
            <MetricCard label="Current canonical state" value={state} valueClassName="text-[20px]" />
            <MetricCard label="Previous retained state" value={previous ?? "No retained prior state"} />
            <MetricCard label="Historical comparison" value={titleCase(comparisonStatus, "Not established")} />
          </div>
          <div className="mt-3 grid gap-2 sm:grid-cols-3">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="text-[9px] font-semibold uppercase tracking-wider text-slate-500">Current snapshot time</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{stateTransition.current_observed_at ? presentation.formatTimestamp(stateTransition.current_observed_at) : "Not supplied"}</div>
              <div className="mt-1 text-[9px] text-slate-500">{stringValue(stateTransition.current_timestamp_basis, "NOT_SUPPLIED")}</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="text-[9px] font-semibold uppercase tracking-wider text-slate-500">Prior snapshot time</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{stateTransition.previous_observed_at ? presentation.formatTimestamp(stateTransition.previous_observed_at) : "Not supplied"}</div>
              <div className="mt-1 text-[9px] text-slate-500">{stringValue(stateTransition.previous_timestamp_basis, "NOT_SUPPLIED")}</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="text-[9px] font-semibold uppercase tracking-wider text-slate-500">Retained history</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{numberValue(stateHistoryContext.observation_count) ?? "Not supplied"} observation(s)</div>
              <div className="mt-1 text-[9px] text-slate-500">{stringValue(stateHistoryContext.source, "TEMPORAL_TRUST")}</div>
            </div>
          </div>

          <div className="mt-4 grid gap-4 lg:grid-cols-[1.18fr_0.82fr]">
            <div className="rounded-xl border border-cyan-200 bg-cyan-50/40 p-4">
              <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-cyan-900">
                Primary state basis
              </div>
              <div className="mt-3 space-y-2 text-sm leading-6 text-slate-800">
                {rationale.length ? (
                  rationale.map((item) => (
                    <div key={item} className="rounded-lg bg-white/80 px-3 py-2">
                      {item}
                    </div>
                  ))
                ) : (
                  <div className="text-slate-500">
                    No additional state-basis explanation is currently supplied.
                  </div>
                )}
              </div>
              <div className="mt-4 flex flex-wrap gap-2">
                {limiting.map((pillar) => (
                  <span
                    key={pillar}
                    className="rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-900"
                  >
                    Limiting pillar: {pillar}
                  </span>
                ))}
                {developingCount > 0 ? (
                  <span className="rounded-full border border-slate-200 bg-white px-3 py-1 text-xs font-medium text-slate-700">
                    Developing pillars: {developingCount}
                  </span>
                ) : null}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                State composition
              </div>
              <div className="mt-3 space-y-2">
                {postureDistribution.length ? (
                  postureDistribution.map(([posture, count]) => (
                    <div
                      key={posture}
                      className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm"
                    >
                      <span className="text-slate-600">{posture}</span>
                      <span className="font-semibold text-slate-950">{count}</span>
                    </div>
                  ))
                ) : (
                  <div className="text-sm text-slate-500">
                    Lower-pillar posture distribution is not currently supplied.
                  </div>
                )}
              </div>
              <div className="mt-3 text-xs leading-5 text-slate-500">
                Detailed pillar state inspection remains on the Cross-Pillar State surface.
              </div>
            </div>
          </div>

          <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-600">
              State determination
            </div>
            <div className="mt-2">
              <div className="grid gap-2.5 sm:grid-cols-2">
                <MetricCard
                  label="Selected posture"
                  value={determinationSelectedState}
                  valueClassName="text-[18px]"
                />
                <MetricCard
                  label="Selection rule"
                  value={readableSelectionRule(determinationRuleCode)}
                  valueClassName="text-[15px] whitespace-nowrap"
                />
              </div>

              <div className="mt-3 rounded-lg border border-cyan-200 bg-cyan-50/50 p-4">
                <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-cyan-900">
                  How the current posture was selected
                </div>
                <div className="mt-2 text-sm font-semibold leading-6 text-slate-950">
                  {determinationInterpretation}
                </div>
                {determinationBasis.length ? (
                  <div className="mt-3 space-y-1.5 text-xs leading-5 text-slate-700">
                    {determinationBasis.slice(0, 3).map((item) => (
                      <div key={item}>• {cleanSentence(item)}</div>
                    ))}
                  </div>
                ) : null}
              </div>

              <div className="mt-3 grid gap-2.5 lg:grid-cols-[1.6fr_1fr_0.7fr]">
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                    Priority order
                  </div>
                  <div className="mt-1.5 text-sm font-medium leading-5 text-slate-800">
                    {readablePriority(determinationPriority)}
                  </div>
                </div>

                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                    Dependency condition
                  </div>
                  <div className="mt-1.5 text-sm font-semibold text-slate-900">
                    {numberValue(stateDetermination.current_dependency_count) ?? numberValue(coverageField(coverage, "current")) ?? 0}
                    {numberValue(stateDetermination.evaluated_pillar_count) ? ` / ${numberValue(stateDetermination.evaluated_pillar_count)}` : ""} current
                  </div>
                </div>

                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                    Rule version
                  </div>
                  <div className="mt-1.5 text-sm font-semibold text-slate-900">
                    {stringValue(stateDetermination.rule_version, "Not established")}
                  </div>
                </div>
              </div>
            </div>
            <div className="mt-3 flex flex-wrap gap-2 text-xs">
              {determinationBlocking.map((pillar) => (
                <span key={`blocking-${pillar}`} className="rounded-full border border-rose-200 bg-rose-50 px-2.5 py-1 font-medium text-rose-900">
                  Blocking: {titleCase(pillar)}
                </span>
              ))}
              {determinationLimiting.map((pillar) => (
                <span key={`limiting-${pillar}`} className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 font-medium text-amber-900">
                  Limiting: {titleCase(pillar)}
                </span>
              ))}
              {determinationStale.map((pillar) => (
                <span key={`stale-${pillar}`} className="rounded-full border border-rose-200 bg-rose-50 px-2.5 py-1 font-medium text-rose-900">
                  Stale: {titleCase(pillar)}
                </span>
              ))}
              {determinationDeveloping.length ? (
                <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 font-medium text-slate-700">
                  Developing: {determinationDeveloping.length}
                </span>
              ) : null}
              {determinationEstablished.length ? (
                <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 font-medium text-emerald-900">
                  Established: {determinationEstablished.length}
                </span>
              ) : null}
            </div>
            {limitingInputRows.length ? (
              <details className="mt-3 rounded-lg border border-amber-200 bg-amber-50/60 p-3">
                <summary className="cursor-pointer text-xs font-semibold text-amber-950">Inspect limiting pillar source records ({limitingInputRows.length})</summary>
                <div className="mt-3 space-y-2">
                  {limitingInputRows.map((item) => (
                    <div key={`${String(item.pillar)}-${String(item.claim_id)}-${String(item.version_number)}`} className="rounded-lg border border-amber-200 bg-white p-3 text-xs">
                      <div className="font-semibold text-slate-950">{titleCase(item.pillar)} · Claim {stringValue(item.claim_id, "Not supplied")} / Version {stringValue(item.version_number, "Not supplied")}</div>
                      <div className="mt-1 text-slate-700">Constraint: {titleCase(item.state_constraint_type)} · Posture: {titleCase(item.posture)} · Verification: {titleCase(item.verification_state)} · Band: {titleCase(item.verification_band)}</div>
                      <div className="mt-1 break-all text-[10px] text-slate-600">Snapshot: {stringValue(item.snapshot_id, "Not supplied")}</div>
                      <div className="mt-1 text-[10px] text-slate-600">TVS certificate: {stringValue(item.certificate_id, "Not supplied")}</div>
                    </div>
                  ))}
                </div>
                <a href={`/workspace/${workspaceId}/trust-intelligence/cross-pillar-state`} className="mt-3 inline-flex text-xs font-semibold text-cyan-800 underline">Open Cross-Pillar State inspection</a>
              </details>
            ) : null}
          </div>

          <div className="mt-4">
            <DefinitionGrid
              entries={[
                {
                  label: "Generated",
                  value: generatedAt ? presentation.formatTimestamp(generatedAt) : undefined,
                },
                { label: "Canonical claim", value: claimId },
                { label: "Canonical version", value: versionNumber },
                { label: "Workspace", value: workspaceId },
                { label: "State reference", value: truncateIdentifier(stateId), emphasize: true },
              ]}
            />
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <div className="rounded-xl border border-slate-300 bg-slate-50 p-3.5">
                <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                  Methodology version
                </div>
                <div className="mt-1.5 break-words text-sm font-medium leading-5 text-slate-800">
                  {methodologyDisplay(methodologyVersion)}
                </div>
              </div>
              <div className="rounded-xl border border-slate-300 bg-slate-50 p-3.5">
                <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                  Basis
                </div>
                <div className="mt-1.5 break-words text-sm font-medium leading-5 text-slate-800">
                  {stringValue(data.basis ?? canonical.basis, "Not established")}
                </div>
              </div>
            </div>
          </div>
        </SectionCard>

        <SectionCard
          title="Reliance boundary"
          description="This surface supports institutional review context; it is not an investment decision or assurance of future conduct."
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <MetricCard label="Reliance state" value={relianceState} accent="teal" />
            <MetricCard label="Institutional use" value={titleCase(institutionalUse)} />
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                Supported use
              </div>
              <div className="mt-2 text-sm leading-6 text-slate-800">
                Institutional review and diligence context.
              </div>
            </div>
            <div className="min-w-0 rounded-xl border border-amber-200 bg-amber-50 p-4">
              <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-amber-800">
                Unsupported use
              </div>
              <div className="mt-2 text-sm leading-6 text-amber-950">
                Investment recommendation, manager ranking or universal trust scoring.
              </div>
            </div>
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white p-3.5">
              <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                Investment recommendation
              </div>
              <div className="mt-1.5 text-sm font-medium text-slate-800">
                Not provided
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-3.5">
              <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                Universal numeric trust score
              </div>
              <div className="mt-1.5 text-sm font-medium text-slate-800">
                Not used
              </div>
            </div>
          </div>
          <div className="mt-3 rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
              Reliance basis
            </div>
            <TagList title="" items={arrayStrings(data.reliance_basis ?? readiness.basis).map(readableBasis).filter(Boolean)} />
          </div>
        </SectionCard>
      </div>

      <TrustIntelligenceInstitutionalMonitoringGraphs
        graphs={graphs}
        data={data}
        canonical={canonical}
        confidenceDimensions={confidenceDimensions}
        coverage={coverage}
        dependencyHealth={dependencyHealth}
      />

      <div className="grid gap-4 xl:grid-cols-2">
        <SectionCard
          title="Confidence determination"
          description="The confidence label is selected by the canonical Trust Intelligence rule. Availability conditions are inputs, not confidence-quality scores or a weighted composite."
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <StateBadge value={confidence} />
            <span className="text-xs text-slate-500">{stringValue(confidenceDetermination.rule_id, "CANONICAL_TI_CONFIDENCE_SELECTION")} · Version {stringValue(confidenceDetermination.rule_version, "Not supplied")}</span>
          </div>
          <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">Selected rule branch</div>
            <div className="mt-1 text-sm font-semibold text-slate-900">{titleCase(confidenceDetermination.selected_branch, "Not established")}</div>
            <div className="mt-2 text-xs leading-5 text-slate-700">{stringValue(confidenceDetermination.interpretation, "Canonical confidence determination trace not supplied.")}</div>
          </div>
          {recordArray(confidenceDetermination.branch_criteria).length ? (
            <div className="mt-3 space-y-2">
              {recordArray(confidenceDetermination.branch_criteria).map((item, index) => (
                <div key={`${String(item.criterion)}-${index}`} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs">
                  <span className="min-w-0 flex-1 text-slate-700">{stringValue(item.criterion, "Criterion")}</span>
                  <span className="font-semibold text-slate-900">{stringValue(item.observed, "Not supplied")} / {stringValue(item.expected, "Not supplied")}</span>
                  <StateBadge value={item.satisfied === true ? "SATISFIED" : item.satisfied === false ? "NOT SATISFIED" : "NOT ESTABLISHED"} />
                </div>
              ))}
            </div>
          ) : null}
          {arrayStrings(confidenceDetermination.binding_conditions).length ? (
            <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-amber-900">Binding conditions</div>
              {arrayStrings(confidenceDetermination.binding_conditions).map((item) => <div key={item} className="mt-1 text-xs leading-5 text-amber-950">• {item}</div>)}
            </div>
          ) : null}
        </SectionCard>

        <SectionCard
          title="Readiness"
          description="Institutional readiness is a governed synthesis state with explicit basis and limitations."
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <StateBadge value={readiness.state ?? readinessState} />
            <span className="text-xs text-slate-500">Not an investment decision</span>
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <TagList title="Basis" items={readiness.basis} />
            <TagList title="Hard blockers" items={readiness.blockers} />
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="text-[9px] font-semibold uppercase tracking-wider text-slate-500">Purpose status</div>
              <div className="mt-1 text-sm font-semibold text-slate-900">{titleCase(readiness.purpose_status, "Not supplied")}</div>
              <div className="mt-1 text-[10px] text-slate-500">{stringValue(readiness.purpose_status_basis, "Not supplied by readiness contract")}</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="text-[9px] font-semibold uppercase tracking-wider text-slate-500">Hard blocker count</div>
              <div className="mt-1 text-sm font-semibold text-slate-900">{numberValue(readinessInputs.hard_blocker_count) ?? "Not supplied"}</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="text-[9px] font-semibold uppercase tracking-wider text-slate-500">Material limitation count</div>
              <div className="mt-1 text-sm font-semibold text-slate-900">{numberValue(readinessInputs.material_limitation_count) ?? "Not supplied"}</div>
            </div>
          </div>
          <div className="mt-3 rounded-lg border border-slate-200 bg-white p-3 text-xs leading-5 text-slate-700">
            <div className="font-semibold text-slate-900">Readiness rule</div>
            <div>{stringValue(readinessRule.rule_id, "CANONICAL_TI_READINESS_SELECTION")}</div>
            <div>Rule version: {stringValue(readinessRule.rule_version, "Not separately versioned")}</div>
            <div>Methodology: {stringValue(readinessRule.methodology_version, stringValue(methodologyVersion, "Not supplied"))}</div>
            <div className="mt-2">{stringValue(readiness.interpretation, "Canonical readiness interpretation not supplied.")}</div>
          </div>
          <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50/60 p-4">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-amber-800">
              Limitations
            </div>
            <div className="mt-2 text-sm leading-6 text-amber-950">
              {cleanLimitations(readiness.limitations).length
                ? cleanLimitations(readiness.limitations).join(" ")
                : "No readiness-specific limitations are currently supplied."}
            </div>
          </div>
        </SectionCard>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <SectionCard
          title="Coverage and dependency health"
          description="A compact view of dependency completeness; detailed inspection remains on Coverage & Readiness."
        >
          <div className="grid gap-3 sm:grid-cols-4">
            <MetricCard label="Required" value={coverageField(coverage, "required")} />
            <MetricCard label="Current" value={coverageField(coverage, "current")} accent="teal" />
            <MetricCard label="Stale" value={coverageField(coverage, "stale")} />
            <MetricCard label="Unresolved" value={coverageField(coverage, "unresolved")} />
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-3">
            <MetricCard label="Healthy" value={dependencyHealth.healthy_count ?? "Not established"} accent="teal" />
            <MetricCard label="Current" value={dependencyCurrent ?? "Not established"} accent="teal" />
            <MetricCard label="Missing" value={coverageField(coverage, "missing")} />
          </div>
        </SectionCard>

        <SectionCard
          title="State history and change"
          description="The current surface shows only the state relationship needed to understand the present posture. Detailed temporal dynamics belong to Stability & Trend."
        >
          <div className="grid gap-3 sm:grid-cols-3">
            <MetricCard label="Previous state" value={previous} />
            <MetricCard label="Current state" value={stateTransition.current_state ?? state} />
            <MetricCard label="Delta" value={titleCase(deltaStatus, "Not established")} />
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                Changed dimensions
              </div>
              <div className="mt-2 text-sm leading-6 text-slate-800">
                {comparisonStatus === "ESTABLISHED"
                  ? changedDimensions.length ? changedDimensions.map((item) => titleCase(item)).join(" · ") : deltaStatus === "NO_STATE_CHANGE_OBSERVED" ? "Prior and current canonical states match on an established comparison basis." : "Canonical state changed; no improving or deteriorating direction is inferred."
                  : "No comparable prior/current canonical pair is established. A state delta is not asserted."}
              </div>
              <div className="mt-2 text-[10px] text-slate-500">Comparison: {titleCase(comparisonStatus)} · Methodology: {stringValue(stateTransition.previous_methodology_version, "Not supplied")} → {stringValue(stateTransition.current_methodology_version, "Not supplied")}</div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                Revalidation
              </div>
              <div className="mt-2 text-sm leading-6 text-slate-800">
                {titleCase(revalidationState, "Not established")}
              </div>
            </div>
          </div>
          {revalidationReasons.length ? (
            <div className="mt-3 rounded-xl border border-sky-200 bg-sky-50/60 p-4">
              <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-sky-900">Contextual reconsideration signals · not a formal trigger</div>
              <div className="mt-2 flex flex-wrap gap-2">
                {revalidationReasons.map((reason, index) => (
                  <span key={`${reason}-${index}`} className="rounded-full border border-sky-200 bg-white px-3 py-1.5 text-xs font-medium text-sky-900">{cleanSentence(reason)}</span>
                ))}
              </div>
            </div>
          ) : null}
          <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50/60 p-4">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-amber-900">Formal Temporal Trust revalidation determination</div>
            <div className="mt-1 text-sm font-semibold text-amber-950">{titleCase(formalTemporal.revalidation_status ?? revalidationState, "Not established")}</div>
            <div className="mt-1 text-xs text-amber-900">Evaluation: {titleCase(formalTemporal.evaluation_status, "Not established")} · Required supplied: {formalTemporal.revalidation_required_supplied === true ? "Yes" : "No"}</div>
            <div className="mt-1 break-all text-[10px] text-amber-900">Temporal event reference: {stringValue(formalTemporal.last_event_id, "Not supplied")}</div>
            {formalReasons.length ? <div className="mt-2 text-xs leading-5 text-amber-950">{formalReasons.map(cleanSentence).join(" · ")}</div> : null}
            <TagList title="Formal affected pillars" items={arrayStrings(formalTemporal.affected_pillars)} />
          </div>
          {comparisonStatus === "ESTABLISHED" && arrayStrings(diligenceDelta.affected_pillars).length ? (
            <TagList title="Diligence delta affected pillars" items={diligenceDelta.affected_pillars} />
          ) : null}
        </SectionCard>
      </div>

      <SectionCard
        title="Methodology and provenance"
        description="Ownership, methodology and reference metadata used for this institutional state."
      >
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Source</div>
            <div className="mt-1.5 text-sm font-medium text-slate-800">Institutional Trust</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Verification owner</div>
            <div className="mt-1.5 text-sm font-medium text-slate-800">Trading Verification System</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Analytics owner</div>
            <div className="mt-1.5 text-sm font-medium text-slate-800">Domain Analytics System</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Performance owner</div>
            <div className="mt-1.5 text-sm font-medium text-slate-800">Trading Performance System</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Temporal owner</div>
            <div className="mt-1.5 text-sm font-medium text-slate-800">Temporal Trust</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Methodology version</div>
            <div className="mt-1.5 break-words text-sm font-medium text-slate-800">{methodologyDisplay(methodologyVersion)}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Generated</div>
            <div className="mt-1.5 text-sm font-medium text-slate-800">{generatedAt ? presentation.formatTimestamp(generatedAt) : "Not established"}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">State reference</div>
            <div className="mt-1.5 break-all text-sm font-semibold text-slate-900" title={stringValue(stateId, "Not supplied")}>{stringValue(stateId, "Not supplied")}</div>
            {stateId ? <button type="button" className="mt-2 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[10px] font-semibold text-slate-700" onClick={() => { void navigator.clipboard?.writeText(String(stateId)); }}>Copy reference</button> : null}
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Snapshot contract version</div>
            <div className="mt-1.5 break-words text-sm font-medium text-slate-800">{stringValue(provenanceManifest.snapshot_contract_version ?? data.snapshot_contract_version, "Not supplied")}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Projection version</div>
            <div className="mt-1.5 break-words text-sm font-medium text-slate-800">{stringValue(provenanceManifest.projection_version, "Not separately versioned")}</div>
            <div className="mt-1 text-[10px] text-slate-500">Contract: {stringValue(provenanceManifest.projection_contract_version, "Not supplied")}</div>
          </div>
        </div>
        {recordArray(provenanceManifest.limiting_source_references).length ? (
          <details className="mt-3 rounded-xl border border-slate-200 bg-white p-3">
            <summary className="cursor-pointer text-xs font-semibold text-slate-800">Inspect limiting-source lineage ({recordArray(provenanceManifest.limiting_source_references).length})</summary>
            <div className="mt-3 grid gap-2 md:grid-cols-2">
              {recordArray(provenanceManifest.limiting_source_references).map((item) => (
                <div key={`${String(item.pillar)}-${String(item.claim_id)}`} className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                  <div className="font-semibold text-slate-900">{titleCase(item.pillar)}</div>
                  <div className="mt-1 text-slate-700">Claim/version: {stringValue(item.claim_id, "Not supplied")} / {stringValue(item.version_number, "Not supplied")}</div>
                  <div className="mt-1 break-all text-[10px] text-slate-600">Snapshot: {stringValue(item.snapshot_id, "Not supplied")}</div>
                  <div className="mt-1 text-[10px] text-slate-600">TVS certificate: {stringValue(item.certificate_id, "Not supplied")}</div>
                </div>
              ))}
            </div>
          </details>
        ) : null}
      </SectionCard>

      <Limitations items={limitations.map(cleanSentence).filter(Boolean)} />
    </div>
  );
}
