"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  createEventIdentityAdjudication,
  listEventIdentityAdjudications,
  listEventIdentityCandidates,
  listEventIntelligenceEvents,
  type CanonicalEventV2,
  type EventIdentityAdjudicationV2,
  type EventIdentityCandidateV2,
  type IdentityAdjudicationCreatePayload,
} from "@/lib/event-intelligence-v2";

type DecisionState = IdentityAdjudicationCreatePayload["decision_state"];
type Decision = IdentityAdjudicationCreatePayload["decision"];
type Basis = IdentityAdjudicationCreatePayload["basis"];

function timeLabel(value?: string | null): string {
  if (!value) return "Pending decision";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function stateClass(value: string): string {
  if (value === "APPROVED") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (value === "REJECTED" || value === "REVOKED") return "border-rose-200 bg-rose-50 text-rose-800";
  return "border-amber-200 bg-amber-50 text-amber-800";
}

function eventOptionLabel(event: CanonicalEventV2): string {
  return event.title + " · " + event.event_type + " · " + event.event_id.slice(0, 8);
}

function AdjudicationComposer({
  workspaceId,
  events,
  revisionDraft,
  candidateDraft,
  onCandidatePrepared,
  onCreated,
}: {
  workspaceId: number;
  events: CanonicalEventV2[];
  revisionDraft: EventIdentityAdjudicationV2 | null;
  candidateDraft: EventIdentityCandidateV2 | null;
  onCandidatePrepared: () => void;
  onCreated: () => void;
}) {
  const [leftEventId, setLeftEventId] = useState("");
  const [rightEventId, setRightEventId] = useState("");
  const [decision, setDecision] = useState<Decision>("SAME_OCCURRENCE");
  const [decisionState, setDecisionState] = useState<DecisionState>("PROPOSED");
  const [canonicalEventId, setCanonicalEventId] = useState("");
  const [basis, setBasis] = useState<Basis>("HUMAN_REVIEW");
  const [rationale, setRationale] = useState("");
  const [supersedesId, setSupersedesId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  useEffect(() => {
    if (!revisionDraft) return;
    setLeftEventId(revisionDraft.left_event_id);
    setRightEventId(revisionDraft.right_event_id);
    setDecision(revisionDraft.decision);
    setDecisionState("PROPOSED");
    setCanonicalEventId("");
    setBasis(revisionDraft.basis);
    setRationale("Successor review: " + revisionDraft.rationale);
    setSupersedesId(revisionDraft.adjudication_id);
    setError(null);
    setSuccess(null);
  }, [revisionDraft]);

  useEffect(() => {
    if (!candidateDraft) return;
    setLeftEventId(candidateDraft.left_event_id);
    setRightEventId(candidateDraft.right_event_id);
    setDecision("UNRESOLVED");
    setDecisionState("PROPOSED");
    setCanonicalEventId("");
    setBasis("HUMAN_REVIEW");
    setRationale(
      "Review-only candidate suggested by exact event type, normalized title and matching time fields. " +
      "Validate the original source evidence before making an identity decision.",
    );
    setSupersedesId("");
    setError(null);
    setSuccess(null);
    onCandidatePrepared();
  }, [candidateDraft, onCandidatePrepared]);

  const canonicalOptions = useMemo(
    () => events.filter(event => event.event_id === leftEventId || event.event_id === rightEventId),
    [events, leftEventId, rightEventId],
  );

  useEffect(() => {
    if (decision !== "SAME_OCCURRENCE" || decisionState !== "APPROVED") {
      setCanonicalEventId("");
    } else if (!canonicalOptions.some(item => item.event_id === canonicalEventId)) {
      setCanonicalEventId("");
    }
  }, [decision, decisionState, canonicalOptions, canonicalEventId]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    setSuccess(null);
    try {
      const payload: IdentityAdjudicationCreatePayload = {
        left_event_id: leftEventId,
        right_event_id: rightEventId,
        decision,
        decision_state: decisionState,
        canonical_event_id: decision === "SAME_OCCURRENCE" && decisionState === "APPROVED" ? canonicalEventId : null,
        basis,
        rationale: rationale.trim(),
        supersedes_adjudication_id: supersedesId || null,
      };
      const created = await createEventIdentityAdjudication(workspaceId, payload);
      setSuccess("Adjudication record appended: " + created.adjudication_id);
      setLeftEventId("");
      setRightEventId("");
      setDecision("SAME_OCCURRENCE");
      setDecisionState("PROPOSED");
      setCanonicalEventId("");
      setBasis("HUMAN_REVIEW");
      setRationale("");
      setSupersedesId("");
      onCreated();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The identity adjudication could not be recorded.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section id="adjudication-composer" className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <div>
        <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Governed identity review</div>
        <h2 className="mt-1 text-lg font-semibold text-slate-950">Propose or record an identity decision</h2>
        <p className="mt-1 max-w-4xl text-sm leading-6 text-slate-600">Decisions are append-only. Final decisions record the authenticated reviewer principal and server decision time; the browser cannot supply or impersonate the adjudicator identity.</p>
      </div>
      <form onSubmit={submit} className="mt-5 space-y-4">
        <div className="grid gap-3 md:grid-cols-2">
          <label className="text-xs font-semibold text-slate-700">Left event
            <select required value={leftEventId} onChange={e => setLeftEventId(e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal">
              <option value="">Select first event…</option>
              {events.map(item => <option key={item.event_id} value={item.event_id}>{eventOptionLabel(item)}</option>)}
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-700">Right event
            <select required value={rightEventId} onChange={e => setRightEventId(e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal">
              <option value="">Select second event…</option>
              {events.map(item => <option key={item.event_id} value={item.event_id}>{eventOptionLabel(item)}</option>)}
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-700">Identity decision
            <select value={decision} onChange={e => setDecision(e.target.value as Decision)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal">
              <option value="SAME_OCCURRENCE">Same occurrence</option>
              <option value="DISTINCT_OCCURRENCES">Distinct occurrences</option>
              <option value="UNRESOLVED">Unresolved</option>
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-700">Decision state
            <select value={decisionState} onChange={e => setDecisionState(e.target.value as DecisionState)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal">
              <option value="PROPOSED">Proposed — pending review</option>
              <option value="APPROVED">Approved — final</option>
              <option value="REJECTED">Rejected — final</option>
              <option value="REVOKED">Revoked — final</option>
            </select>
          </label>
          {decision === "SAME_OCCURRENCE" && decisionState === "APPROVED" ? (
            <label className="text-xs font-semibold text-slate-700">Canonical surviving event
              <select required value={canonicalEventId} onChange={e => setCanonicalEventId(e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal">
                <option value="">Choose canonical event…</option>
                {canonicalOptions.map(item => <option key={item.event_id} value={item.event_id}>{eventOptionLabel(item)}</option>)}
              </select>
            </label>
          ) : null}
          <label className="text-xs font-semibold text-slate-700">Decision basis
            <select value={basis} onChange={e => setBasis(e.target.value as Basis)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal">
              <option value="HUMAN_REVIEW">Human review</option>
              <option value="SOURCE_CROSSWALK">Source crosswalk</option>
              <option value="AUTHORITATIVE_REFERENCE">Authoritative reference</option>
              <option value="INDEPENDENT_CORROBORATION">Independent corroboration</option>
            </select>
          </label>
        </div>
        <label className="block text-xs font-semibold text-slate-700">Rationale
          <textarea required minLength={12} maxLength={4000} rows={4} value={rationale} onChange={e => setRationale(e.target.value)} placeholder="Document the evidence and reasoning supporting this identity decision." className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-normal leading-5 text-slate-900" />
        </label>
        {supersedesId ? <p className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-800">This is a successor adjudication to {supersedesId}. The predecessor remains immutable and visible.</p> : null}
        {error ? <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">{error}</p> : null}
        {success ? <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">{success}</p> : null}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
          <p className="max-w-3xl text-[11px] leading-5 text-slate-500">A final decision requires Trust Intelligence Operating access. Proposed decisions remain pending and do not establish canonical identity.</p>
          <div className="flex gap-2">
            {supersedesId ? <button type="button" onClick={() => { setSupersedesId(""); setRationale(""); }} className="min-h-9 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700">Clear successor</button> : null}
            <button type="submit" disabled={submitting || !leftEventId || !rightEventId || leftEventId === rightEventId || (decision === "SAME_OCCURRENCE" && decisionState === "APPROVED" && !canonicalEventId)} className="min-h-9 rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">{submitting ? "Recording decision…" : "Append identity decision"}</button>
          </div>
        </div>
      </form>
    </section>
  );
}

export default function EventIdentityAdjudications({ workspaceId }: { workspaceId: number }) {
  const [events, setEvents] = useState<CanonicalEventV2[]>([]);
  const [items, setItems] = useState<EventIdentityAdjudicationV2[]>([]);
  const [candidates, setCandidates] = useState<EventIdentityCandidateV2[]>([]);
  const [candidateDraft, setCandidateDraft] = useState<EventIdentityCandidateV2 | null>(null);
  const [decisionState, setDecisionState] = useState("");
  const [revisionDraft, setRevisionDraft] = useState<EventIdentityAdjudicationV2 | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [eventResponse, adjudicationResponse, candidateResponse] = await Promise.all([
        listEventIntelligenceEvents(workspaceId, { limit: 200 }),
        listEventIdentityAdjudications(workspaceId, { decisionState: decisionState || undefined, limit: 200 }),
        listEventIdentityCandidates(workspaceId, 100),
      ]);
      setEvents(eventResponse.items);
      setItems(adjudicationResponse.items);
      setCandidates(candidateResponse.items);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Identity adjudications could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, decisionState]);

  useEffect(() => { void refresh(); }, [refresh]);

  const eventLabel = useMemo(() => {
    const index = new Map<string, string>();
    events.forEach(event => index.set(event.event_id, event.title + " · " + event.event_type));
    return index;
  }, [events]);

  return (
    <div className="space-y-5">
      <header>
        <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Governed identity review</div>
        <h2 className="mt-1 text-base font-semibold text-slate-950">Identity adjudications</h2>
        <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-600">Determine whether two source observations refer to the same occurrence, distinct occurrences or remain unresolved. Every decision and successor remains auditable.</p>
      </header>

      <AdjudicationComposer
        workspaceId={workspaceId}
        events={events}
        revisionDraft={revisionDraft}
        candidateDraft={candidateDraft}
        onCandidatePrepared={() => setCandidateDraft(null)}
        onCreated={() => { setRevisionDraft(null); setCandidateDraft(null); void refresh(); }}
      />

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Read-only discovery</div>
            <h2 className="text-base font-semibold text-slate-950">Candidate identity pairs</h2>
            <p className="mt-1 text-xs text-slate-500">Exact source-independent matches awaiting human review. Suggestions never merge or resolve identities.</p>
          </div>
          <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-semibold text-slate-700">{candidates.length} candidates</span>
        </div>
        {loading ? <p className="mt-4 rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">Checking candidate pairs…</p> : null}
        {!loading && !error && candidates.length === 0 ? <p className="mt-4 rounded-lg border border-dashed border-slate-300 px-4 py-6 text-center text-xs text-slate-500">No exact candidate pairs currently require review.</p> : null}
        {!loading && !error && candidates.length > 0 ? (
          <div className="mt-4 space-y-2">
            {candidates.map(candidate => {
              const left = events.find(event => event.event_id === candidate.left_event_id);
              const right = events.find(event => event.event_id === candidate.right_event_id);
              return (
                <article key={candidate.left_event_id + ":" + candidate.right_event_id} className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="text-xs font-semibold text-slate-900">{candidate.title}</div>
                      <div className="mt-1 text-[10px] text-slate-500">{candidate.event_type.replace(/_/g, " ")} · Exact {candidate.time_precision.toLowerCase().replace(/_/g, " ")} match</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => { setCandidateDraft(candidate); const form = document.getElementById("adjudication-composer"); if (form) form.scrollIntoView({ behavior: "smooth", block: "center" }); }}
                      className="min-h-8 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[10px] font-semibold text-slate-800 hover:bg-slate-50"
                    >Prepare proposal</button>
                  </div>
                  <div className="mt-3 grid gap-3 md:grid-cols-2">
                    <div><div className="text-[9px] uppercase tracking-wider text-slate-400">Source A</div><div className="mt-1 text-xs font-medium text-slate-800">{candidate.left_source_owner_domain} / {candidate.left_source_object_type}</div><div className="mt-1 break-all font-mono text-[9px] text-slate-500">{candidate.left_source_canonical_id}</div><div className="text-[9px] text-slate-400">{left?.title || candidate.left_event_id}</div></div>
                    <div><div className="text-[9px] uppercase tracking-wider text-slate-400">Source B</div><div className="mt-1 text-xs font-medium text-slate-800">{candidate.right_source_owner_domain} / {candidate.right_source_object_type}</div><div className="mt-1 break-all font-mono text-[9px] text-slate-500">{candidate.right_source_canonical_id}</div><div className="text-[9px] text-slate-400">{right?.title || candidate.right_event_id}</div></div>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {candidate.match_signals.map(signal => <span key={signal} className="rounded-full border border-slate-200 bg-white px-2 py-1 text-[9px] text-slate-600">{signal.replace(/_/g, " ").toLowerCase()}</span>)}
                    <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-1 text-[9px] font-semibold text-amber-800">Human review required</span>
                  </div>
                </article>
              );
            })}
          </div>
        ) : null}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div><h2 className="text-base font-semibold text-slate-950">Decision register</h2><p className="mt-1 text-xs text-slate-500">Immutable adjudication history for this workspace.</p></div>
          <select aria-label="Filter decision state" value={decisionState} onChange={e => setDecisionState(e.target.value)} className="min-h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-800">
            <option value="">All decision states</option><option value="PROPOSED">Proposed</option><option value="APPROVED">Approved</option><option value="REJECTED">Rejected</option><option value="REVOKED">Revoked</option>
          </select>
        </div>
        {loading ? <p className="mt-5 rounded-lg bg-slate-50 px-4 py-7 text-center text-sm text-slate-500">Loading adjudication history…</p> : null}
        {error ? <p role="alert" className="mt-5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">{error}<button type="button" onClick={() => void refresh()} className="ml-3 font-semibold underline">Retry</button></p> : null}
        {!loading && !error && items.length === 0 ? <div className="mt-5 rounded-xl border border-dashed border-slate-300 px-5 py-9 text-center"><div className="text-sm font-semibold text-slate-800">No identity decisions recorded</div><p className="mt-1 text-xs text-slate-500">Propose a decision when two canonical events require identity review.</p></div> : null}
        {!loading && !error && items.length > 0 ? (
          <div className="mt-4 space-y-3">
            {items.map(item => (
              <article key={item.adjudication_id} className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2"><div className="flex flex-wrap items-center gap-2"><span className="text-xs font-semibold text-slate-900">{item.decision.replace(/_/g, " ")}</span><span className={"rounded-full border px-2.5 py-1 text-[10px] font-semibold " + stateClass(item.decision_state)}>{item.decision_state}</span><span className="text-[10px] text-slate-500">{item.basis.replace(/_/g, " ")}</span></div><button type="button" onClick={() => { setRevisionDraft(item); const form = document.getElementById("adjudication-composer"); if (form) form.scrollIntoView({ behavior: "smooth", block: "center" }); }} className="text-[10px] font-semibold text-blue-800 hover:underline">Review form above</button></div>
                <div className="mt-3 grid gap-3 md:grid-cols-2">
                  <div><div className="text-[9px] uppercase tracking-wider text-slate-400">Left event</div><div className="mt-1 text-xs font-medium text-slate-800">{eventLabel.get(item.left_event_id) || item.left_event_id}</div><div className="mt-1 break-all font-mono text-[9px] text-slate-400">{item.left_event_id}</div></div>
                  <div><div className="text-[9px] uppercase tracking-wider text-slate-400">Right event</div><div className="mt-1 text-xs font-medium text-slate-800">{eventLabel.get(item.right_event_id) || item.right_event_id}</div><div className="mt-1 break-all font-mono text-[9px] text-slate-400">{item.right_event_id}</div></div>
                </div>
                {item.canonical_event_id ? <p className="mt-3 text-xs text-slate-700"><span className="font-semibold">Canonical event:</span> <span className="font-mono text-[10px]">{item.canonical_event_id}</span></p> : null}
                <p className="mt-3 whitespace-pre-wrap text-xs leading-5 text-slate-600">{item.rationale}</p>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-2 text-[10px] text-slate-500">
                  <span>{item.adjudicator_canonical_id ? "Decided by " + item.adjudicator_owner_domain + " / " + item.adjudicator_object_type + " / " + item.adjudicator_canonical_id : "Awaiting authenticated reviewer decision"}</span>
                  <span>{timeLabel(item.decided_at)}</span>
                </div>
                <div className="mt-2 flex flex-wrap items-center justify-between gap-2"><span className="break-all font-mono text-[9px] text-slate-400">{item.adjudication_id}</span><span className="text-[9px] text-slate-400">{item.supersedes_adjudication_id ? "Successor to " + item.supersedes_adjudication_id : "Original decision record"}</span></div>
              </article>
            ))}
          </div>
        ) : null}
      </section>
    </div>
  );
}
