"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import IISActionButton from "../shared/IISActionButton";
import {
  institutionalInvestigationV2Api as api,
  makeIISIdempotencyKey,
  type IISCaseApiContext,
} from "@/lib/institutional-investigation-v2-api";

type UnknownRecord = Record<string, unknown>;
type HandoffSignal = {
  signal_id: string;
  signal_type?: string;
  materiality?: string;
  observation?: string;
  boundary?: string;
  evidence_refs?: unknown[];
  analytics_refs?: unknown[];
  reasoning_refs?: unknown[];
  verification_refs?: unknown[];
};
type IntelligenceContext = {
  context_status?: string;
  claim_identity?: UnknownRecord | null;
  claim_intelligence?: UnknownRecord | null;
  handoff_reviews?: Record<string, UnknownRecord>;
  pin_required?: boolean;
  limitations?: unknown[];
};

const SECTION_LABELS: Record<string, string> = {
  key_findings: "Key findings",
  strengths: "Supporting findings",
  evidence_timeline: "Detailed evidence timeline",
  weaknesses_limitations: "Weaknesses and limitations",
  observed_controls: "Observed controls",
  observed_risks: "Observed risks",
  trust_drivers: "Trust drivers",
  revalidation_impact: "Revalidation impact",
  revalidation_triggers: "Revalidation triggers",
  relationship_dependencies: "Relationship dependencies",
};

const REVIEW_DISPOSITIONS = [
  { value: "ACCEPT_FOR_INVESTIGATIVE_REVIEW", label: "Accept for investigative review" },
  { value: "DEFER", label: "Defer" },
  { value: "DISMISS", label: "Dismiss" },
] as const;

function record(value: unknown): UnknownRecord {
  return value && typeof value === "object" && !Array.isArray(value) ? value as UnknownRecord : {};
}

function list(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function text(value: unknown, fallback = "Not supplied"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  return Array.isArray(value) ? `${value.length} item${value.length === 1 ? "" : "s"}` : "Structured record";
}

function label(value: unknown): string {
  return text(value, "Not supplied").replace(/_/g, " ").toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function displaySignalRefs(signal: HandoffSignal): string[] {
  return [
    ...list(signal.evidence_refs),
    ...list(signal.analytics_refs),
    ...list(signal.reasoning_refs),
    ...list(signal.verification_refs),
  ].slice(0, 12).map((item) => typeof item === "string" ? item : text(record(item).reference_id ?? record(item).id ?? item));
}

function SectionCard({ sectionKey, value }: { sectionKey: string; value: unknown }) {
  const section = record(value);
  const items = list(section.items);
  return (
    <details className="rounded-xl border border-slate-200 bg-white" open={sectionKey === "key_findings" || sectionKey === "weaknesses_limitations" || sectionKey === "observed_risks"}>
      <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 px-4 py-3">
        <span className="text-xs font-semibold text-slate-900">{SECTION_LABELS[sectionKey] || label(sectionKey)}</span>
        <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] font-semibold uppercase tracking-wide text-slate-600">
          {text(section.item_count, String(items.length))} · {label(section.state || "Not supplied")}
        </span>
      </summary>
      <div className="space-y-3 border-t border-slate-100 px-4 py-3">
        {section.description ? <p className="text-[11px] leading-5 text-slate-600">{text(section.description)}</p> : null}
        {items.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-2 text-[11px] leading-5 text-slate-500">
            {text(section.empty_state_explanation, "No items were supplied in this exact Claim Intelligence snapshot.")}
          </p>
        ) : (
          <div className="space-y-2">
            {items.slice(0, 20).map((item, index) => {
              const entry = record(item);
              const heading = entry.title ?? entry.name ?? entry.finding_type ?? entry.requirement_name ?? entry.requirement_code ?? entry.code ?? `Item ${index + 1}`;
              const body = entry.text ?? entry.observation ?? entry.summary ?? entry.description ?? entry.statement ?? entry.rationale;
              const state = entry.state ?? entry.status ?? entry.assessment ?? entry.materiality;
              return (
                <div key={`${sectionKey}:${String(entry.finding_id ?? entry.id ?? index)}`} className="rounded-lg border border-slate-200 px-3 py-2.5">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <p className="text-xs font-semibold text-slate-900">{text(heading)}</p>
                    {state !== undefined ? <span className="rounded-md bg-slate-100 px-2 py-1 text-[9px] font-semibold uppercase tracking-wide text-slate-600">{label(state)}</span> : null}
                  </div>
                  {body !== undefined ? <p className="mt-1 whitespace-pre-wrap text-[11px] leading-5 text-slate-600">{text(body)}</p> : null}
                  {entry.limitation || entry.reliance_boundary ? <p className="mt-2 rounded-md bg-amber-50 px-2 py-1.5 text-[10px] leading-4 text-amber-900">{text(entry.limitation ?? entry.reliance_boundary)}</p> : null}
                  {entry.evidence_refs || entry.registry_refs ? <p className="mt-2 break-all font-mono text-[9px] text-slate-400">Evidence references: {text(entry.evidence_refs ?? entry.registry_refs)}</p> : null}
                </div>
              );
            })}
            {items.length > 20 ? <p className="text-[10px] text-slate-500">Showing the first 20 of {items.length} items. The exact source snapshot retains the full section.</p> : null}
          </div>
        )}
        {section.items_truncated ? <p className="text-[10px] text-slate-500">The IIS projection is bounded; additional source items remain in the owning Claim Operations snapshot.</p> : null}
      </div>
    </details>
  );
}

export default function ClaimIntelligenceContextPanel({ context }: { context: IISCaseApiContext }) {
  const [data, setData] = useState<IntelligenceContext | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pinRationale, setPinRationale] = useState("");
  const [reviewRationales, setReviewRationales] = useState<Record<string, string>>({});
  const [reloadKey, setReloadKey] = useState(0);

  const { workspaceId, investigationId, accessPurpose } = context;

  const reload = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const response = await api.getClaimIntelligenceContext({ workspaceId, investigationId, accessPurpose });
      setData(response as IntelligenceContext);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Claim Intelligence context could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, investigationId, accessPurpose]);

  useEffect(() => { void reload(); }, [reload, reloadKey]);

  const intelligence = record(data?.claim_intelligence);
  const identity = record(data?.claim_identity);
  const sections = record(intelligence.sections);
  const signals = useMemo(() => list(intelligence.iis_handoff_signals) as HandoffSignal[], [intelligence.iis_handoff_signals]);
  const reviews = record(data?.handoff_reviews);
  const profile = record(intelligence.profile);
  const questions = record(intelligence.questions);
  const requirements = list(intelligence.requirement_assessments);
  const contextStatus = String(data?.context_status || "LOADING").toUpperCase();
  const identityDetails: Array<{ name: string; value: unknown }> = [
    { name: "Claim ID", value: identity.claim_id },
    { name: "Claim version", value: identity.claim_version },
    { name: "UCS composite snapshot", value: identity.composite_snapshot_id },
    { name: "Context state", value: contextStatus },
  ];

  async function pinSnapshot() {
    if (pinRationale.trim().length < 16) {
      setError("Snapshot pin rationale must contain at least 16 characters.");
      return;
    }
    setBusy("pin"); setError(""); setNotice("");
    try {
      await api.pinClaimIntelligenceSnapshot(context, { rationale: pinRationale.trim() });
      setNotice("The exact Claim Intelligence snapshot has been pinned to the case event ledger.");
      setPinRationale("");
      setReloadKey((value) => value + 1);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The exact Claim Intelligence snapshot could not be pinned.");
    } finally { setBusy(""); }
  }

  async function reviewSignal(signal: HandoffSignal, disposition: string) {
    const rationale = String(reviewRationales[signal.signal_id] || "").trim();
    if (rationale.length < 16) {
      setError("Each signal review requires a rationale of at least 16 characters.");
      return;
    }
    setBusy(signal.signal_id); setError(""); setNotice("");
    try {
      await api.reviewClaimIntelligenceSignal(context, {
        signal_id: signal.signal_id,
        disposition,
        rationale,
        idempotency_key: makeIISIdempotencyKey(`claim-intelligence-${disposition.toLowerCase()}`),
      });
      setNotice(`Signal ${signal.signal_id} recorded as ${label(disposition)}. No IIS finding, question or evidence acquisition request was created automatically.`);
      setReviewRationales((current) => ({ ...current, [signal.signal_id]: "" }));
      setReloadKey((value) => value + 1);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The handoff signal review could not be recorded.");
    } finally { setBusy(""); }
  }

  return (
    <section className="mb-6 rounded-2xl border border-indigo-200 bg-white shadow-sm" aria-labelledby="iis-claim-intelligence-heading">
      <div className="rounded-t-2xl border-b border-indigo-100 bg-gradient-to-r from-slate-950 to-indigo-950 px-5 py-4 text-white">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[9px] font-bold uppercase tracking-[0.18em] text-indigo-200">Claim Operations · Governed intelligence handoff</div>
            <h2 id="iis-claim-intelligence-heading" className="mt-1 text-base font-semibold">Claim Intelligence Context</h2>
            <p className="mt-1 max-w-3xl text-[11px] leading-5 text-slate-300">IIS consumes the exact Claim Operations assessment as investigative context. It does not recalculate claim analytics, acquire source evidence or convert claim findings into IIS findings.</p>
          </div>
          <IISActionButton type="button" pending={loading} pendingLabel="Refreshing context…" onClick={() => setReloadKey((value) => value + 1)} disabled={Boolean(busy)} className="rounded-lg border border-white/20 px-3 py-2 text-[10px] font-semibold text-white hover:bg-white/10 disabled:opacity-50">Refresh context</IISActionButton>
        </div>
      </div>

      <div className="space-y-4 p-4 sm:p-5">
        {error ? <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">{error}</div> : null}
        {notice ? <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">{notice}</div> : null}
        {loading && !data ? <p className="text-xs text-slate-500">Loading exact Claim Operations snapshot…</p> : null}

        {!loading && contextStatus === "NO_CANONICAL_CLAIM_LINK" ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 text-xs leading-5 text-slate-600">This investigation is not linked to an exact canonical Claim Library version and UCS composite snapshot. Claim Intelligence is not inferred from a subject label.</div>
        ) : null}
        {!loading && contextStatus === "EXACT_SNAPSHOT_UNAVAILABLE" ? (
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-900">The exact case-linked Claim Intelligence snapshot is unavailable. IIS did not substitute a newer claim version or snapshot. {list(data?.limitations).map((item) => text(item)).join(" ")}</div>
        ) : null}

        {data?.claim_identity ? (
          <div className="grid gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 sm:grid-cols-4">
            {identityDetails.map(({ name, value }) => (
              <div key={name} className="min-w-0"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{name}</div><div className="mt-1 break-all text-[11px] font-semibold text-slate-900">{text(value)}</div></div>
            ))}
          </div>
        ) : null}

        {data?.claim_intelligence ? (
          <>
            <div className="grid gap-2 sm:grid-cols-3">
              <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Claim type / profile</div><div className="mt-1 text-xs font-semibold text-slate-900">{text(profile.claim_type)} · {text(profile.profile_id)}</div><div className="mt-1 text-[10px] text-slate-500">Alignment: {label(profile.alignment_state)}</div></div>
              <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Applicable requirements assessed</div><div className="mt-1 text-xl font-semibold tabular-nums text-slate-900">{requirements.length}</div><div className="mt-1 text-[10px] text-slate-500">Requirement assessments in this snapshot</div></div>
              <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Bounded IIS signals</div><div className="mt-1 text-xl font-semibold tabular-nums text-slate-900">{signals.length}</div><div className="mt-1 text-[10px] text-slate-500">HANDOFF_ONLY · explicit review required</div></div>
            </div>

            <div className="rounded-xl border border-blue-100 bg-blue-50/60 p-3">
              <div className="text-[9px] font-bold uppercase tracking-wide text-blue-800">Effective decision question</div>
              <p className="mt-1 text-xs leading-5 text-slate-800">{text(questions.effective_decision_question, text(questions.canonical_question))}</p>
              <div className="mt-2 flex flex-wrap gap-2 text-[9px] text-blue-900"><span className="rounded-md bg-white px-2 py-1">Question alignment: {label(questions.alignment_state)}</span><span className="rounded-md bg-white px-2 py-1">Effective question: {label(questions.effective_question_state)}</span></div>
            </div>

            <details className="rounded-xl border border-slate-200 bg-white">
              <summary className="flex cursor-pointer items-center justify-between gap-2 px-4 py-3 text-xs font-semibold text-slate-900">
                <span>Requirement assessments</span>
                <span className="rounded-full bg-slate-100 px-2 py-1 text-[9px] font-semibold text-slate-600">{requirements.length} assessed · exact snapshot</span>
              </summary>
              <div className="space-y-2 border-t border-slate-100 p-3">
                {requirements.length === 0 ? <p className="text-[11px] text-slate-500">No requirement assessments were supplied by this exact Claim Intelligence snapshot.</p> : requirements.map((item, index) => {
                  const requirement = record(item);
                  const coverage = record(requirement.evidence_coverage);
                  return (
                    <div key={String(requirement.requirement_id ?? index)} className="rounded-lg border border-slate-200 p-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div><div className="text-xs font-semibold text-slate-900">{text(requirement.title ?? requirement.requirement_id, `Requirement ${index + 1}`)}</div><div className="mt-1 text-[9px] font-mono text-slate-400">{text(requirement.requirement_id)}</div></div>
                        <span className="rounded-md bg-slate-100 px-2 py-1 text-[9px] font-semibold uppercase tracking-wide text-slate-700">{label(requirement.assessment_state ?? requirement.evidence_state)}</span>
                      </div>
                      {requirement.description ? <p className="mt-2 text-[10px] leading-5 text-slate-600">{text(requirement.description)}</p> : null}
                      <div className="mt-2 flex flex-wrap gap-2 text-[9px] text-slate-600">
                        <span className="rounded-md bg-slate-50 px-2 py-1">Evidence state: {label(requirement.evidence_state)}</span>
                        <span className="rounded-md bg-slate-50 px-2 py-1">Decision impact: {label(requirement.decision_impact)}</span>
                        {coverage.expected_class_count !== undefined ? <span className="rounded-md bg-slate-50 px-2 py-1">Expected classes: {text(coverage.expected_class_count)}</span> : null}
                        {coverage.observed_expected_class_count !== undefined ? <span className="rounded-md bg-slate-50 px-2 py-1">Observed: {text(coverage.observed_expected_class_count)}</span> : null}
                        {coverage.eligible_expected_class_count !== undefined ? <span className="rounded-md bg-slate-50 px-2 py-1">Eligible: {text(coverage.eligible_expected_class_count)}</span> : null}
                      </div>
                      {requirement.evidence_state_qualification ? <p className="mt-2 rounded-md bg-amber-50 px-2 py-1.5 text-[10px] leading-4 text-amber-900">{text(requirement.evidence_state_qualification)}</p> : null}
                    </div>
                  );
                })}
                {intelligence.requirement_assessments_truncated ? <p className="text-[10px] text-slate-500">This IIS projection is bounded; the exact Claim Operations snapshot retains the full requirement assessment set.</p> : null}
              </div>
            </details>

            {contextStatus === "AVAILABLE_NOT_PINNED" || data.pin_required ? (
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3">
                <div className="text-xs font-semibold text-amber-950">Pin the exact Claim Intelligence snapshot</div>
                <p className="mt-1 text-[11px] leading-5 text-amber-900">Before any handoff signal can be reviewed, IIS must preserve the exact snapshot receipt in the existing hash-linked case event ledger. This does not copy raw evidence.</p>
                <label className="mt-3 block text-[10px] font-semibold text-amber-950">Pin rationale (16–4,000 characters)
                  <textarea value={pinRationale} onChange={(event) => setPinRationale(event.target.value)} rows={2} maxLength={4000} className="mt-1 w-full rounded-lg border border-amber-300 bg-white px-3 py-2 text-xs text-slate-900 outline-none focus:ring-2 focus:ring-amber-400" placeholder="Explain why this exact claim version and snapshot are being preserved for this investigation." />
                </label>
                <IISActionButton type="button" pending={busy === "pin"} pendingLabel="Pinning snapshot…" onClick={() => void pinSnapshot()} disabled={Boolean(busy) || pinRationale.trim().length < 16} className="mt-2 rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40">Pin exact snapshot</IISActionButton>
              </div>
            ) : contextStatus === "PINNED_HISTORICAL_RECEIPT" ? (
              <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-[11px] text-emerald-900">Exact Claim Intelligence snapshot is pinned in the case event ledger. The original receipt remains available even if Claim Operations later materializes another snapshot.</div>
            ) : null}

            <div className="grid gap-2 lg:grid-cols-2">
              {Object.keys(SECTION_LABELS).map((key) => <SectionCard key={key} sectionKey={key} value={sections[key]} />)}
            </div>

            <details className="rounded-xl border border-slate-200 bg-white">
              <summary className="flex cursor-pointer items-center justify-between gap-2 px-4 py-3 text-xs font-semibold text-slate-900">
                <span>Claim Operations follow-up actions</span>
                <span className="rounded-full bg-slate-100 px-2 py-1 text-[9px] font-semibold text-slate-600">{list(intelligence.follow_up_actions).length} candidate(s)</span>
              </summary>
              <div className="space-y-2 border-t border-slate-100 p-3">
                {list(intelligence.follow_up_actions).length === 0 ? <p className="text-[11px] text-slate-500">No follow-up action candidates were supplied by this exact snapshot.</p> : list(intelligence.follow_up_actions).map((item, index) => {
                  const action = record(item);
                  return <div key={String(action.item_id ?? action.action_id ?? index)} className="rounded-lg border border-slate-200 p-3"><div className="flex flex-wrap items-start justify-between gap-2"><div className="text-xs font-semibold text-slate-900">{text(action.title ?? action.action_type, `Action candidate ${index + 1}`)}</div><span className="rounded-md bg-amber-50 px-2 py-1 text-[9px] font-semibold uppercase text-amber-800">{label(action.status ?? action.readiness_state ?? "Requires review")}</span></div><p className="mt-1 text-[10px] leading-5 text-slate-600">{text(action.text ?? action.observation ?? action.description ?? action.rationale)}</p>{action.requirement_ids ? <p className="mt-2 break-all font-mono text-[9px] text-slate-400">Requirement references: {text(action.requirement_ids)}</p> : null}</div>;
                })}
                {intelligence.follow_up_actions_truncated ? <p className="text-[10px] text-slate-500">Additional action candidates remain in Claim Operations.</p> : null}
                <p className="text-[10px] leading-5 text-slate-500">These are Claim Operations candidates. They are not assigned IIS actions or execution-ready evidence requests until an authorized IIS workflow reviews and creates them.</p>
              </div>
            </details>

            <div className="rounded-xl border border-slate-200 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Bounded IIS handoff signals</h3><span className="rounded-full bg-slate-100 px-2 py-1 text-[9px] font-semibold text-slate-600">{signals.length} signal(s)</span></div>
              <p className="mt-1 text-[10px] leading-5 text-slate-500">Signals are investigative candidates only. Reviewing a signal does not create an IIS question, finding, conclusion or evidence acquisition request automatically.</p>
              {signals.length === 0 ? <p className="mt-3 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-[11px] text-slate-500">No bounded IIS handoff signal was materialized in this exact Claim Intelligence snapshot.</p> : (
                <div className="mt-3 space-y-3">
                  {signals.map((signal) => {
                    const review = record(reviews[signal.signal_id]);
                    const refs = displaySignalRefs(signal);
                    const canReview = contextStatus === "PINNED_HISTORICAL_RECEIPT";
                    return (
                      <div key={signal.signal_id} className="rounded-xl border border-slate-200 p-3">
                        <div className="flex flex-wrap items-start justify-between gap-2"><div><div className="text-[9px] font-mono text-slate-400">{signal.signal_id}</div><h4 className="mt-1 text-xs font-semibold text-slate-900">{label(signal.signal_type)}</h4></div><span className="rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[9px] font-bold uppercase tracking-wide text-amber-800">{label(signal.materiality)}</span></div>
                        <p className="mt-2 whitespace-pre-wrap text-[11px] leading-5 text-slate-700">{text(signal.observation)}</p>
                        {refs.length ? <div className="mt-2 break-all rounded-lg bg-slate-50 px-2 py-2 text-[9px] text-slate-500">Source references: {refs.join(" · ")}</div> : <div className="mt-2 text-[10px] text-slate-500">No exact object-level reference was supplied with this signal. Treat it as an analytical lead, not a verified evidence object.</div>}
                        {review.disposition ? <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 p-2 text-[10px] text-emerald-900">Previously reviewed: <strong>{label(review.disposition)}</strong> · {text(review.rationale, "Rationale not available")}</div> : null}
                        {canReview ? (
                          <div className="mt-3 space-y-2">
                            <label className="block text-[10px] font-semibold text-slate-700">Review rationale (minimum 16 characters)
                              <textarea value={reviewRationales[signal.signal_id] || ""} onChange={(event) => setReviewRationales((current) => ({ ...current, [signal.signal_id]: event.target.value }))} rows={2} maxLength={4000} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900 outline-none focus:ring-2 focus:ring-indigo-400" placeholder="Explain why this signal is relevant, deferred or outside the present investigation." />
                            </label>
                            <div className="flex flex-wrap gap-2">
                              {REVIEW_DISPOSITIONS.map((item) => <IISActionButton key={item.value} type="button" pending={busy === signal.signal_id} pendingLabel="Recording review…" onClick={() => void reviewSignal(signal, item.value)} disabled={Boolean(busy) || (reviewRationales[signal.signal_id] || "").trim().length < 16} className={`rounded-lg border px-3 py-2 text-[9px] font-semibold disabled:cursor-not-allowed disabled:opacity-40 ${item.value === "ACCEPT_FOR_INVESTIGATIVE_REVIEW" ? "border-indigo-700 bg-indigo-700 text-white" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}>{item.label}</IISActionButton>)}
                            </div>
                          </div>
                        ) : <p className="mt-2 text-[10px] text-amber-800">Pin the exact snapshot before reviewing this signal.</p>}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </>
        ) : null}

        {list(data?.limitations).length > 0 ? <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Integration boundaries and limitations</div><ul className="mt-2 list-disc space-y-1 pl-4 text-[10px] leading-5 text-slate-600">{list(data?.limitations).map((item, index) => <li key={index}>{text(item)}</li>)}</ul></div> : null}
      </div>
    </section>
  );
}
