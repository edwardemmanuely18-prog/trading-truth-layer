"use client";

type PlanRecord = Record<string, unknown>;

type MaterialityView = {
  level: unknown;
  dimensions: string[];
  basis: string[];
  materialFindings: string[];
  thresholdPolicy: unknown;
  limitations: string[];
};

type Props = {
  materiality: MaterialityView;
  revalidationPlan: PlanRecord[];
  fallbackRevalidation: string[];
  actionablePlan: PlanRecord[];
  fallbackRecommendations: string[];
  formatText: (value: string) => string;
  displayValue: (value: unknown) => string;
  labelize: (value: string) => string;
};

type TriggerDetail = {
  condition: string;
  evaluationState: string;
  resolutionGate: string;
  conditionType: string;
};

function stringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter((item): item is string | number => typeof item === "string" || typeof item === "number")
    .map((item) => String(item).replace(/\s+/g, " ").trim())
    .filter(Boolean);
}

function uniqueFormatted(values: string[], formatText: (value: string) => string): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const raw of values) {
    const formatted = formatText(raw).replace(/\s+/g, " ").trim();
    const key = formatted.toLocaleLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
    if (!key || seen.has(key)) continue;
    seen.add(key);
    result.push(formatted);
  }
  return result;
}

function compactText(value: string, maxLength = 220): string {
  const text = value.replace(/\s+/g, " ").trim();
  if (text.length <= maxLength) return text;
  const firstSentence = text.slice(0, maxLength + 1).search(/[.!?](?:\s|$)/);
  if (firstSentence >= 75) return `${text.slice(0, firstSentence + 1).trim()}…`;
  const boundary = text.slice(0, maxLength).lastIndexOf(" ");
  return `${text.slice(0, boundary > 100 ? boundary : maxLength).trim()}…`;
}

function statusLabel(value: unknown, labelize: (value: string) => string): string {
  const token = String(value ?? "").trim().toUpperCase();
  const known: Record<string, string> = {
    SUPPORTED: "Supported",
    SUPPORTED_WITH_LIMITATIONS: "Supported with limitations",
    PARTIALLY_SUPPORTED: "Partially supported",
    NOT_SUPPORTED: "Not supported",
    CONFLICTED: "Conflicted",
    NOT_ESTABLISHED: "Not established",
    CONFIGURED_CONDITIONS_NOT_OBSERVED: "Configured · not observed",
    CONFIGURED_NOT_OBSERVED: "Configured · not observed",
    CONDITION_CONFIGURED_EVENT_NOT_OBSERVED: "Configured · event not observed",
    MONITORING_STATE_UNKNOWN: "Monitoring state unknown",
    ESTABLISHED: "Established",
  };
  return known[token] ?? (token ? labelize(token) : "Not established");
}

function priorityClass(value: unknown): string {
  const priority = String(value ?? "").toUpperCase();
  return priority === "HIGH" || priority === "CRITICAL"
    ? "border-amber-300 bg-amber-50 text-amber-900"
    : "border-slate-200 bg-slate-50 text-slate-700";
}

function triggerDetailsFor(
  item: PlanRecord,
  formatText: (value: string) => string,
): TriggerDetail[] {
  const rawDetails = Array.isArray(item.trigger_details)
    ? item.trigger_details.filter((entry): entry is PlanRecord => Boolean(entry) && typeof entry === "object" && !Array.isArray(entry))
    : [];
  const candidates: TriggerDetail[] = rawDetails.length
    ? rawDetails.map((detail) => ({
        condition: typeof detail.condition === "string" ? formatText(detail.condition) : "Condition not supplied",
        evaluationState: String(detail.evaluation_state ?? item.trigger_state ?? "CONFIGURED_CONDITIONS_NOT_OBSERVED"),
        resolutionGate: typeof detail.resolution_gate === "string" ? formatText(detail.resolution_gate) : "",
        conditionType: String(detail.condition_type ?? ""),
      }))
    : stringList(item.trigger_conditions).map((condition) => ({
        condition: formatText(condition),
        evaluationState: String(item.trigger_state ?? "CONFIGURED_CONDITIONS_NOT_OBSERVED"),
        resolutionGate: "",
        conditionType: "",
      }));
  const seen = new Set<string>();
  return candidates.filter((entry) => {
    const key = entry.condition.toLocaleLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
    if (!key || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function CardHeader({ eyebrow, title, description, count }: {
  eyebrow: string;
  title: string;
  description: string;
  count?: string;
}) {
  return (
    <div className="flex min-w-0 items-start justify-between gap-3">
      <div className="min-w-0">
        <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">{eyebrow}</div>
        <h3 className="mt-2 text-base font-semibold tracking-tight text-slate-950">{title}</h3>
        <p className="mt-1 text-xs leading-5 text-slate-600">{description}</p>
      </div>
      {count ? <span className="shrink-0 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-600">{count}</span> : null}
    </div>
  );
}

export default function CILMaterialityRevalidationPanel({
  materiality,
  revalidationPlan,
  fallbackRevalidation,
  actionablePlan,
  fallbackRecommendations,
  formatText,
  displayValue,
  labelize,
}: Props) {
  const dimensions = uniqueFormatted(materiality.dimensions, (value) => labelize(value));
  const basis = uniqueFormatted(materiality.basis, formatText);
  const findings = uniqueFormatted(materiality.materialFindings, (value) => labelize(value));
  const materialityLimitations = uniqueFormatted(materiality.limitations, formatText);
  const totalTriggers = revalidationPlan.reduce((total, item) => total + triggerDetailsFor(item, formatText).length, 0);
  const levelRaw = String(materiality.level ?? "NOT_ESTABLISHED");
  const level = statusLabel(levelRaw, labelize);
  const levelToken = levelRaw.toUpperCase();
  const levelTone = levelToken === "HIGH" || levelToken === "CRITICAL"
    ? "border-amber-300 bg-amber-50 text-amber-900"
    : levelToken === "LOW" || levelToken === "MINOR"
      ? "border-emerald-200 bg-emerald-50 text-emerald-900"
      : "border-indigo-200 bg-indigo-50 text-indigo-950";

  return (
    <section className="grid min-w-0 items-start gap-4 xl:grid-cols-[minmax(13rem,0.78fr)_minmax(0,1.25fr)_minmax(0,1.25fr)]" data-testid="cil-materiality-revalidation-panel">
      <article className="min-w-0 self-start rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
        <CardHeader
          eyebrow="Materiality posture"
          title="Current materiality"
          description="The configured posture and dimensions requiring attention."
          count={dimensions.length ? `${dimensions.length} dimensions` : undefined}
        />
        <div className={`mt-4 rounded-xl border p-4 ${levelTone}`}>
          <div className="text-[10px] font-semibold uppercase tracking-[0.12em] opacity-75">Materiality level</div>
          <div className="mt-1 break-words text-2xl font-semibold tracking-tight">{level}</div>
        </div>
        <div className="mt-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Decision dimensions</div>
          {dimensions.length ? (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {dimensions.map((dimension) => <span key={dimension} className="rounded-md border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-medium text-indigo-900">{dimension}</span>)}
            </div>
          ) : <p className="mt-2 text-xs leading-5 text-slate-500">No materiality dimensions were supplied in this projection.</p>}
        </div>
        {materialityLimitations.length ? (
          <details className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 p-3">
            <summary className="cursor-pointer list-none text-xs font-semibold text-amber-950">Materiality limitations ({materialityLimitations.length})</summary>
            <ul className="mt-2 list-disc space-y-1 pl-4 text-xs leading-5 text-amber-950">{materialityLimitations.map((entry) => <li key={entry}>{entry}</li>)}</ul>
          </details>
        ) : null}
        {basis.length || findings.length || materiality.thresholdPolicy != null ? (
          <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
            <summary className="cursor-pointer list-none text-xs font-semibold text-slate-700">Materiality basis and policy</summary>
            <div className="mt-3 space-y-3">
              {materiality.thresholdPolicy != null && String(materiality.thresholdPolicy).trim() ? <div><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Threshold policy</div><div className="mt-1 text-xs leading-5 text-slate-800">{displayValue(materiality.thresholdPolicy)}</div></div> : null}
              {basis.length ? <div><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Materiality basis</div><ul className="mt-1 list-disc space-y-1 pl-4 text-xs leading-5 text-slate-700">{basis.map((entry) => <li key={entry}>{entry}</li>)}</ul></div> : null}
              {findings.length ? <div><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Material finding categories</div><div className="mt-1 flex flex-wrap gap-1.5">{findings.map((entry) => <span key={entry} className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] text-slate-700">{entry}</span>)}</div></div> : null}
            </div>
          </details>
        ) : null}
        <p className="mt-4 border-t border-slate-100 pt-3 text-[11px] leading-5 text-slate-500">Materiality is a prioritisation signal; it is not, by itself, a verification result.</p>
      </article>

      <article className="min-w-0 self-start rounded-2xl border border-amber-200 bg-amber-50/70 p-4 shadow-sm">
        <CardHeader
          eyebrow="Revalidation implications"
          title="What would require reassessment?"
          description="Configured conditions are shown separately from observed events."
          count={revalidationPlan.length ? `${revalidationPlan.length} dimensions` : `${fallbackRevalidation.length} items`}
        />
        {revalidationPlan.length ? (
          <div className="mt-4 space-y-2.5">
            {revalidationPlan.map((item, index) => {
              const title = displayValue(item.title ?? item.affected_dimension ?? "Decision dimension") || "Decision dimension";
              const priority = String(item.priority ?? "STANDARD");
              const assessment = statusLabel(item.current_assessment, labelize);
              const reasonRaw = typeof item.reason === "string" ? formatText(item.reason) : "Current assessment has a recorded limitation.";
              const conditions = triggerDetailsFor(item, formatText);
              const missing = uniqueFormatted(
                stringList(item.missing_observed_evidence_classes ?? item.missing_evidence_classes),
                (value) => labelize(value),
              );
              const limits = uniqueFormatted(stringList(item.limitations), formatText);
              return (
                <article key={String(item.id ?? `${title}-${index}`)} className="min-w-0 rounded-xl border border-amber-200 bg-white p-3">
                  <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
                    <h4 className="min-w-0 break-words text-sm font-semibold text-slate-950">{title}</h4>
                    <div className="flex shrink-0 flex-wrap gap-1.5">
                      <span className={`rounded-md border px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.09em] ${priorityClass(priority)}`}>{labelize(priority)}</span>
                      <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] font-medium text-slate-700">{assessment}</span>
                    </div>
                  </div>
                  {reasonRaw ? <p className="mt-2 break-words text-xs leading-5 text-slate-700">{compactText(reasonRaw, 210)}</p> : null}
                  {missing.length ? (
                    <div className="mt-3">
                      <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-amber-800">Evidence gaps ({missing.length})</div>
                      <div className="mt-1.5 flex flex-wrap gap-1.5">{missing.slice(0, 5).map((entry) => <span key={entry} className="rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[10px] font-medium text-amber-950">{entry}</span>)}{missing.length > 5 ? <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] text-slate-600">+{missing.length - 5} more</span> : null}</div>
                    </div>
                  ) : null}
                  <details className="mt-3 rounded-lg border border-slate-200 bg-slate-50/80 px-3 py-2">
                    <summary className="cursor-pointer list-none text-xs font-semibold text-slate-700">Full rationale and reassessment conditions <span className="font-normal text-slate-500">· {conditions.length}</span></summary>
                    {reasonRaw ? <div className="mt-3"><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Full rationale</div><p className="mt-1 break-words text-xs leading-5 text-slate-700">{reasonRaw}</p></div> : null}
                    {limits.length ? <div className="mt-3"><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Recorded limitations</div><ul className="mt-1 list-disc space-y-1 pl-4 text-xs leading-5 text-slate-700">{limits.map((entry) => <li key={entry}>{entry}</li>)}</ul></div> : null}
                    {conditions.length ? <div className="mt-3 space-y-2">{conditions.map((condition, conditionIndex) => <div key={`${condition.condition}-${conditionIndex}`} className="rounded-lg border border-slate-200 bg-white p-2.5"><div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0 flex-1"><div className="text-[9px] font-semibold uppercase tracking-[0.1em] text-slate-500">{condition.conditionType ? labelize(condition.conditionType) : "Reassessment condition"}</div><p className="mt-1 break-words text-xs leading-5 text-slate-800">{condition.condition}</p></div><span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] text-slate-600">{statusLabel(condition.evaluationState, labelize)}</span></div>{condition.resolutionGate ? <p className="mt-2 break-words text-[11px] leading-5 text-slate-600"><span className="font-semibold">Resolution gate:</span> {condition.resolutionGate}</p> : null}</div>)}</div> : <p className="mt-3 text-xs text-slate-500">No condition-level detail was supplied.</p>}
                    <p className="mt-3 text-[10px] leading-4 text-amber-800">Configured conditions do not establish that a trigger event occurred.</p>
                  </details>
                </article>
              );
            })}
          </div>
        ) : fallbackRevalidation.length ? (
          <div className="mt-4 space-y-2">{fallbackRevalidation.map((item, index) => <details key={`${item}-${index}`} className="rounded-xl border border-amber-200 bg-white p-3"><summary className="cursor-pointer list-none text-xs font-medium leading-5 text-amber-950">{compactText(formatText(item), 210)}</summary><p className="mt-2 text-xs leading-5 text-slate-700">{formatText(item)}</p></details>)}</div>
        ) : <div className="mt-4 rounded-xl border border-amber-200 bg-white p-4 text-xs leading-5 text-slate-600">No revalidation implication was supplied in this projection.</div>}
        {revalidationPlan.length ? <div className="mt-3 border-t border-amber-200 pt-3 text-[10px] leading-4 text-amber-900">{totalTriggers} configured condition entries across {revalidationPlan.length} dimensions. Conditions guide reassessment; they are not proof of an event.</div> : null}
      </article>

      <article className="min-w-0 self-start rounded-2xl border border-blue-200 bg-blue-50/70 p-4 shadow-sm">
        <CardHeader
          eyebrow="Next action"
          title="Recommended actions"
          description="Dimension-specific steps to address the current gaps."
          count={actionablePlan.length ? `${actionablePlan.length} actions` : `${fallbackRecommendations.length} items`}
        />
        {actionablePlan.length ? (
          <div className="mt-4 space-y-2.5">
            {actionablePlan.map((item, index) => {
              const title = displayValue(item.title ?? item.affected_dimension ?? "Decision dimension") || "Decision dimension";
              const priority = String(item.priority ?? "STANDARD");
              const action = typeof item.required_action === "string" ? formatText(item.required_action) : "Review the affected dimension and its evidence basis.";
              const basisRaw = String(item.basis ?? "").trim().toUpperCase();
              const basisText = !basisRaw ? "Current materialized assessment" : basisRaw === "DIMENSION_SPECIFIC_EVIDENCE_ELIGIBILITY_ANALYTICS_AND_VERIFICATION_STATE" ? "Dimension-specific evidence eligibility, analytics and verification state" : displayValue(item.basis);
              const missing = uniqueFormatted(stringList(item.missing_evidence_classes ?? item.missing_observed_evidence_classes), (value) => labelize(value));
              return (
                <article key={String(item.id ?? `action-${index}`)} className="min-w-0 rounded-xl border border-blue-200 bg-white p-3">
                  <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
                    <h4 className="min-w-0 break-words text-sm font-semibold text-slate-950">{title}</h4>
                    <span className={`shrink-0 rounded-md border px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.09em] ${priorityClass(priority)}`}>{labelize(priority)}</span>
                  </div>
                  <p className="mt-2 break-words text-xs leading-5 text-slate-700">{compactText(action, 220)}</p>
                  {missing.length ? <div className="mt-2 flex flex-wrap gap-1.5">{missing.slice(0, 4).map((entry) => <span key={entry} className="rounded-md border border-blue-100 bg-blue-50 px-2 py-1 text-[10px] text-blue-950">{entry}</span>)}{missing.length > 4 ? <span className="text-[10px] text-slate-500">+{missing.length - 4} more</span> : null}</div> : null}
                  <details className="mt-3 rounded-lg border border-slate-200 bg-slate-50/80 px-3 py-2">
                    <summary className="cursor-pointer list-none text-xs font-semibold text-slate-700">Full action and basis</summary>
                    <p className="mt-2 break-words text-xs leading-5 text-slate-700">{action}</p>
                    <div className="mt-3 rounded-lg border border-slate-200 bg-white p-2.5"><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Decision basis</div><p className="mt-1 break-words text-xs leading-5 text-slate-700">{basisText}</p></div>
                    {missing.length ? <div className="mt-3"><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Evidence classes to address</div><div className="mt-1 flex flex-wrap gap-1.5">{missing.map((entry) => <span key={entry} className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] text-slate-700">{entry}</span>)}</div></div> : null}
                    {(item.claim_id != null || item.version_number != null || item.snapshot_id != null) ? <div className="mt-3 grid gap-2 sm:grid-cols-2">{([ ["Claim ID", item.claim_id], ["Claim version", item.version_number], ["Snapshot ID", item.snapshot_id] ] as Array<[string, unknown]>).filter(([, value]) => value != null).map(([label, value]) => <div key={label} className="min-w-0 rounded-lg border border-slate-200 bg-white p-2"><div className="text-[9px] font-semibold uppercase tracking-[0.1em] text-slate-500">{label}</div><div className="mt-1 break-all text-[10px] leading-4 text-slate-700">{String(value)}</div></div>)}</div> : null}
                  </details>
                </article>
              );
            })}
          </div>
        ) : fallbackRecommendations.length ? (
          <div className="mt-4 space-y-2">{fallbackRecommendations.map((item, index) => <details key={`${item}-${index}`} className="rounded-xl border border-blue-200 bg-white p-3"><summary className="cursor-pointer list-none text-xs font-medium leading-5 text-blue-950">{compactText(formatText(item), 210)}</summary><p className="mt-2 text-xs leading-5 text-slate-700">{formatText(item)}</p></details>)}</div>
        ) : <div className="mt-4 rounded-xl border border-blue-200 bg-white p-4 text-xs leading-5 text-slate-600">No additional recommendation was supplied in this projection.</div>}
        <div className="mt-3 border-t border-blue-200 pt-3 text-[10px] leading-4 text-blue-900">Recommendations are not executed by this panel and do not rewrite the historical snapshot.</div>
      </article>
    </section>
  );
}
