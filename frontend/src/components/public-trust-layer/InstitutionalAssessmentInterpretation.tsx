import Link from "next/link";
import type { TrustIntelligenceDomainResponse } from "@/lib/api";
import { formatPtlDisplayLabel } from "@/lib/public-trust-layer-presentation";

type UnknownRecord = Record<string, unknown>;

function asRecord(value: unknown): UnknownRecord {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value as UnknownRecord
    : {};
}

function scalar(value: unknown): string | null {
  if (typeof value === "string") return value.trim() || null;
  if (typeof value === "number" && Number.isFinite(value)) return String(value);
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return null;
}

function firstValue(record: UnknownRecord, ...keys: string[]): string | null {
  for (const key of keys) {
    const value = scalar(record[key]);
    if (value) return value;
  }
  return null;
}

function safeStringList(...values: unknown[]): string[] {
  const output: string[] = [];
  for (const value of values) {
    if (!Array.isArray(value)) continue;
    for (const item of value) {
      if (typeof item !== "string") continue;
      const normalized = item.trim();
      if (normalized && !output.includes(normalized)) output.push(normalized);
      if (output.length >= 8) return output;
    }
  }
  return output;
}

function display(value: string | null): string {
  return value ? formatPtlDisplayLabel(value) : "Not supplied";
}

function AssessmentDimension({
  label,
  value,
  explanation,
}: {
  label: string;
  value: string | null;
  explanation: string;
}) {
  return (
    <article className="rounded-lg border border-slate-200 bg-white p-3">
      <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-sm font-semibold text-slate-950">{display(value)}</div>
      <p className="mt-1 text-[9px] leading-4 text-slate-500">{explanation}</p>
    </article>
  );
}

export default function InstitutionalAssessmentInterpretation({
  workspaceId,
  claimId,
  versionNumber,
  projection,
}: {
  workspaceId: number;
  claimId: number;
  versionNumber: number;
  projection: TrustIntelligenceDomainResponse;
}) {
  const canonicalState = asRecord(projection.canonical_state);
  const state = asRecord(projection.state);
  const metadata = asRecord(projection.metadata);
  const subdomains = asRecord(projection.subdomains);

  const coverageSubdomain = asRecord(subdomains["coverage-confidence-readiness"]);
  const coverage = Object.keys(asRecord(canonicalState.coverage)).length
    ? asRecord(canonicalState.coverage)
    : asRecord(coverageSubdomain.coverage);

  const currentDependencies = scalar(coverage.current);
  const requiredDependencies = scalar(coverage.required);
  const historicalState = firstValue(state, "historical")
    ?? firstValue(canonicalState, "historical_state");
  const currentState = firstValue(state, "current")
    ?? firstValue(canonicalState, "current_state", "state");
  const confidence = firstValue(state, "confidence")
    ?? firstValue(canonicalState, "confidence");
  const readiness = firstValue(state, "readiness")
    ?? firstValue(asRecord(canonicalState.readiness), "state", "status")
    ?? firstValue(canonicalState, "readiness");
  const stability = firstValue(state, "stability")
    ?? firstValue(canonicalState, "stability");
  const trend = firstValue(state, "trend")
    ?? firstValue(canonicalState, "trend");

  const materialChange = asRecord(subdomains["material-change"]);
  const materialEventCount = scalar(materialChange.material_event_count);
  const revalidation = asRecord(subdomains.revalidation);
  const revalidationStatus = firstValue(revalidation, "state", "status");

  const limitations = safeStringList(
    projection.limitations,
    canonicalState.limitations,
    asRecord(canonicalState.readiness).limitations,
  );

  const sourceId = firstValue(metadata, "snapshot_id", "composite_snapshot_id")
    ?? scalar(projection.composite_snapshot_id);
  const stateId = firstValue(state, "state_id")
    ?? firstValue(canonicalState, "state_id");
  const sourceSystem = firstValue(metadata, "source");
  const owner = firstValue(metadata, "owner");
  const verificationOwner = firstValue(metadata, "verification_owner");
  const analyticsOwner = firstValue(metadata, "analytics_owner");
  const performanceOwner = firstValue(metadata, "performance_owner");
  const temporalOwner = firstValue(metadata, "temporal_owner");
  const methodologyVersion = firstValue(metadata, "methodology_version")
    ?? firstValue(canonicalState, "methodology_version");
  const contractVersion = firstValue(metadata, "snapshot_contract_version")
    ?? firstValue(canonicalState, "snapshot_contract_version");
  const projectionVersion = firstValue(metadata, "projection_version")
    ?? scalar(projection["projection_version"]);
  const generatedAt = firstValue(metadata, "generated_at")
    ?? scalar(projection["generated_at"]);
  const projectionMode = firstValue(metadata, "profile_projection");
  const sourceMetadataRows: Array<[string, string | null]> = [
    ["Source system", sourceSystem],
    ["Assessment owner", owner],
    ["Verification owner", verificationOwner],
    ["Analytics owner", analyticsOwner],
    ["Performance owner", performanceOwner],
    ["Temporal owner", temporalOwner],
    ["Methodology version", methodologyVersion],
    ["Snapshot contract", contractVersion],
    ["Projection version", projectionVersion],
    ["Projection mode", projectionMode],
    ["Generated at", generatedAt],
    ["Canonical state reference", stateId],
  ];

  return (
    <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4" aria-labelledby="institutional-assessment-interpretation">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 id="institutional-assessment-interpretation" className="text-xs font-semibold text-slate-900">
            Institutional assessment — interpretation and source traceability
          </h3>
          <p className="mt-1 text-[9px] leading-4 text-slate-500">
            Exact mapped P12 claim record {claimId} · version {versionNumber}
          </p>
        </div>
        <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] font-semibold uppercase tracking-wide text-slate-600">
          Internal diligence context
        </span>
      </div>

      <p className="mt-3 text-[10px] leading-5 text-slate-600">
        This assessment is the canonical Trust Intelligence projection for the exact workspace, claim and version shown above.
        PTL selects the P12 claim from the institution-scoped claim projection, which matches canonical claims to the institution's
        registered IEC source-connection set. This is not a blanket verification of every institutional representation or all nine
        profile sections.
      </p>

      <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
        <AssessmentDimension
          label="Current state"
          value={currentState}
          explanation="Trust Intelligence's source-owned state for this exact P12 claim version."
        />
        <AssessmentDimension
          label="Confidence"
          value={confidence}
          explanation="A separate canonical confidence classification; it does not replace the state or readiness fields."
        />
        <AssessmentDimension
          label="Readiness"
          value={readiness}
          explanation="Trust Intelligence's readiness classification. It is not PTL publication approval."
        />
        <AssessmentDimension
          label="Stability"
          value={stability}
          explanation="The canonical stability field. It remains distinct from the trend field."
        />
        <AssessmentDimension
          label="Trend"
          value={trend}
          explanation="The canonical trend classification, not a performance return."
        />
        <AssessmentDimension
          label="Historical state"
          value={historicalState}
          explanation="A source-provided historical state value, not a complete chronological event history."
        />
      </div>

      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        <article className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <h4 className="text-[10px] font-semibold text-slate-900">Dependency coverage</h4>
          {currentDependencies !== null && requiredDependencies !== null ? (
            <div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">
              {currentDependencies} / {requiredDependencies}
              <span className="ml-2 text-[9px] font-medium text-slate-500">required TI dependencies current</span>
            </div>
          ) : (
            <p className="mt-1 text-[10px] text-slate-500">Dependency coverage was not supplied in this bounded profile projection.</p>
          )}
          <p className="mt-2 text-[9px] leading-4 text-slate-600">
            This count applies to the canonical Trust Intelligence assessment dependencies. It is not a completeness measure
            for the nine PTL institutional sections, nor proof that every underlying representation is independently substantiated.
          </p>
        </article>

        <article className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <h4 className="text-[10px] font-semibold text-slate-900">Historical and revalidation context</h4>
          <div className="mt-2 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-[9px] text-slate-500">Material events in bounded summary</span>
              <span className="text-[10px] font-semibold text-slate-900">
                {materialEventCount ?? "Not included"}
              </span>
            </div>
            <p className="text-[9px] leading-4 text-slate-600">
              A zero event count is limited to the source's assessed scope and does not establish that no material events occurred elsewhere or outside that scope.
            </p>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-2">
              <span className="text-[9px] text-slate-500">Revalidation</span>
              <span className="text-[10px] font-semibold text-slate-900">{display(revalidationStatus)}</span>
            </div>
            <p className="text-[9px] leading-4 text-slate-600">
              Temporal Trust owns revalidation. NOT ESTABLISHED must not be interpreted as a successful or failed revalidation event.
            </p>
          </div>
        </article>
      </div>

      <article className="mt-3 rounded-lg border border-slate-200 bg-white p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-[10px] font-semibold text-slate-900">Canonical source and methodology</h4>
          <span className="text-[8px] text-slate-500">Read-only source metadata</span>
        </div>
        <dl className="mt-2 grid gap-x-4 gap-y-2 sm:grid-cols-2 xl:grid-cols-3">
          {sourceMetadataRows.filter(([, value]) => value !== null).map(([label, value]) => (
            <div key={label} className="min-w-0">
              <dt className="text-[8px] font-bold uppercase tracking-wide text-slate-500">{label}</dt>
              <dd className="mt-0.5 break-words text-[9px] text-slate-800">{value ?? "Not supplied"}</dd>
            </div>
          ))}
        </dl>
        {sourceId ? (
          <div className="mt-2 border-t border-slate-100 pt-2">
            <div className="text-[8px] font-bold uppercase tracking-wide text-slate-500">Exact snapshot reference</div>
            <div className="mt-0.5 break-all font-mono text-[9px] text-slate-700">{sourceId}</div>
          </div>
        ) : null}
      </article>

      <article className="mt-3 rounded-lg border border-amber-200 bg-amber-50/60 p-3">
        <h4 className="text-[10px] font-semibold text-amber-950">Source-reported limitations</h4>
        {limitations.length ? (
          <ul className="mt-2 list-disc space-y-1 pl-4 text-[9px] leading-4 text-amber-900">
            {limitations.map((limitation, index) => <li key={`${index}-${limitation}`}>{limitation}</li>)}
          </ul>
        ) : (
          <p className="mt-1 text-[9px] leading-4 text-amber-900">
            No limitation entries were returned in this bounded profile projection. This does not establish that no limitations exist in the detailed canonical assessment.
          </p>
        )}
      </article>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-[9px] leading-4 text-slate-500">
          The profile does not calculate or revise TI fields. Full governed detail remains in Trust Intelligence and Claim Operations.
          External disclosure remains subject to separate PTL publication approval and audience controls.
        </p>
        <div className="flex flex-wrap gap-3">
          <Link href={`/workspace/${workspaceId}/trust-intelligence`} className="inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:underline">
            Open Trust Intelligence <span aria-hidden="true">→</span>
          </Link>
          <Link href={`/workspace/${workspaceId}/public-trust-layer/public-claims-verification-records`} className="inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:underline">
            Open PTL-02 claim records <span aria-hidden="true">→</span>
          </Link>
        </div>
      </div>
    </section>
  );
}
