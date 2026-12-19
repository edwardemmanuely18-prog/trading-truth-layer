"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import {
  createEventIntelligenceRelationship,
  getEventIntelligenceDetail,
  type EventRelationshipV2,
  type EventSourceObservationV2,
  type CanonicalEventV2,
  type RelationshipCreatePayload,
} from "@/lib/event-intelligence-v2";

function timestamp(value?: string | null): string {
  if (!value) return "Not recorded";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "good" | "warn" }) {
  const style = tone === "good"
    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
    : tone === "warn"
      ? "border-amber-200 bg-amber-50 text-amber-800"
      : "border-slate-200 bg-slate-100 text-slate-700";
  return <span className={"inline-flex rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wide " + style}>{children}</span>;
}

type RelationshipForm = {
  relationship_type: RelationshipCreatePayload["relationship_type"];
  target_owner_domain: string;
  target_object_type: string;
  target_canonical_id: string;
  related_event_id: string;
  basis: RelationshipCreatePayload["basis"];
  relationship_state: RelationshipCreatePayload["relationship_state"];
  supersedes_relationship_id: string;
};

const EMPTY_RELATIONSHIP: RelationshipForm = {
  relationship_type: "SUPPORTED_BY_EVIDENCE",
  target_owner_domain: "EVIDENCE_REGISTRY",
  target_object_type: "CANONICAL_EVIDENCE",
  target_canonical_id: "",
  related_event_id: "",
  basis: "EXACT_CANONICAL_REFERENCE",
  relationship_state: "ACTIVE",
  supersedes_relationship_id: "",
};

function RelationshipComposer({
  workspaceId,
  eventId,
  relationships,
  onCreated,
}: {
  workspaceId: number;
  eventId: string;
  relationships: EventRelationshipV2[];
  onCreated: () => void;
}) {
  const [form, setForm] = useState<RelationshipForm>(EMPTY_RELATIONSHIP);
  const [open, setOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  function set<K extends keyof RelationshipForm>(key: K, value: RelationshipForm[K]) {
    setForm(current => ({ ...current, [key]: value }));
  }

  function startRevision(item: EventRelationshipV2) {
    setForm({
      relationship_type: item.relationship_type as RelationshipCreatePayload["relationship_type"],
      target_owner_domain: item.target_owner_domain,
      target_object_type: item.target_object_type,
      target_canonical_id: item.target_canonical_id,
      related_event_id: item.related_event_id || "",
      basis: item.basis as RelationshipCreatePayload["basis"],
      relationship_state: "ACTIVE",
      supersedes_relationship_id: item.relationship_id,
    });
    setSuccess(null);
    setError(null);
    setOpen(true);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    setSuccess(null);
    try {
      const payload: RelationshipCreatePayload = {
        relationship_type: form.relationship_type,
        target_owner_domain: form.target_owner_domain.trim().toUpperCase(),
        target_object_type: form.target_object_type.trim().toUpperCase(),
        target_canonical_id: form.target_canonical_id.trim(),
        relationship_state: form.relationship_state,
        basis: form.basis,
        supersedes_relationship_id: form.supersedes_relationship_id || null,
        related_event_id: form.relationship_type === "RELATED_TO_EVENT" ? form.related_event_id.trim() : null,
      };
      const created = await createEventIntelligenceRelationship(workspaceId, eventId, payload);
      setSuccess("Relationship record appended: " + created.relationship_id);
      setForm(EMPTY_RELATIONSHIP);
      setOpen(false);
      onCreated();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The relationship could not be recorded.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-950">Governed relationships</h2>
          <p className="mt-1 text-xs text-slate-500">Canonical references linking this event to subjects, claims, evidence, pillars, cases or other events.</p>
        </div>
        <button type="button" onClick={() => { setOpen(value => !value); setError(null); setSuccess(null); }} className="min-h-9 rounded-lg bg-slate-950 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800">{open ? "Close form" : "Add relationship"}</button>
      </div>
      {success ? <p role="status" className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">{success}</p> : null}
      {open ? (
        <form onSubmit={submit} className="mt-4 space-y-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            <label className="text-xs font-semibold text-slate-700">Relationship type
              <select value={form.relationship_type} onChange={e => set("relationship_type", e.target.value as RelationshipForm["relationship_type"])} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal">
                <option value="SUPPORTED_BY_EVIDENCE">Supported by evidence</option>
                <option value="CONTRADICTED_BY_EVIDENCE">Contradicted by evidence</option>
                <option value="CORROBORATED_BY_EVIDENCE">Corroborated by evidence</option>
                <option value="CLAIM_ASSERTS_EVENT">Claim asserts event</option>
                <option value="CLAIM_REFERENCES_EVENT">Claim references event</option>
                <option value="INVOLVES_SUBJECT">Involves subject</option>
                <option value="AFFECTS_SUBJECT">Affects subject</option>
                <option value="CLASSIFIED_UNDER_PILLAR">Classified under pillar</option>
                <option value="EXAMINED_BY_IIS_CASE">Examined by IIS case</option>
                <option value="CONTEXTUALIZED_BY_MARKET">Contextualized by market</option>
                <option value="RELATED_TO_EVENT">Related to event</option>
              </select>
            </label>
            <label className="text-xs font-semibold text-slate-700">Target owner domain
              <input required maxLength={96} value={form.target_owner_domain} onChange={e => set("target_owner_domain", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal" />
            </label>
            <label className="text-xs font-semibold text-slate-700">Target object type
              <input required maxLength={64} value={form.target_object_type} onChange={e => set("target_object_type", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal" />
            </label>
            <label className="text-xs font-semibold text-slate-700 md:col-span-2">Target canonical ID
              <input required maxLength={512} value={form.target_canonical_id} onChange={e => set("target_canonical_id", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal" />
            </label>
            {form.relationship_type === "RELATED_TO_EVENT" ? (
              <label className="text-xs font-semibold text-slate-700">Related event UUID
                <input required value={form.related_event_id} onChange={e => set("related_event_id", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal" />
              </label>
            ) : null}
            <label className="text-xs font-semibold text-slate-700">Relationship basis
              <select value={form.basis} onChange={e => set("basis", e.target.value as RelationshipForm["basis"])} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal">
                <option value="EXACT_CANONICAL_REFERENCE">Exact canonical reference</option>
                <option value="EXACT_CLAIM_SCOPE">Exact claim scope</option>
                <option value="EXACT_SOURCE_LINEAGE">Exact source lineage</option>
                <option value="GOVERNED_ADJUDICATION">Governed adjudication</option>
                <option value="HUMAN_REVIEW">Human review</option>
                <option value="SOURCE_REPORTED_LINK">Source-reported link</option>
              </select>
            </label>
            <label className="text-xs font-semibold text-slate-700">New relationship state
              <select value={form.relationship_state} onChange={e => set("relationship_state", e.target.value as RelationshipForm["relationship_state"])} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal">
                <option value="ACTIVE">Active</option><option value="ENDED">Ended</option><option value="REVOKED">Revoked</option><option value="SUPERSEDED">Superseded</option>
              </select>
            </label>
          </div>
          {form.supersedes_relationship_id ? <p className="text-[11px] text-blue-800">This creates a successor to {form.supersedes_relationship_id}. The predecessor will not be edited.</p> : null}
          {error ? <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">{error}</p> : null}
          <div className="flex flex-wrap justify-end gap-2">
            {form.supersedes_relationship_id ? <button type="button" onClick={() => setForm(EMPTY_RELATIONSHIP)} className="min-h-9 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700">Clear revision</button> : null}
            <button type="submit" disabled={submitting} className="min-h-9 rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white disabled:opacity-60">{submitting ? "Appending…" : "Append relationship"}</button>
          </div>
        </form>
      ) : null}
      {relationships.length === 0 ? <p className="mt-4 rounded-lg border border-dashed border-slate-300 px-4 py-7 text-center text-xs text-slate-500">No canonical relationships have been recorded for this event.</p> : (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-xs">
            <thead className="border-b border-slate-200 text-[9px] uppercase tracking-[0.12em] text-slate-500"><tr><th className="py-2 pr-3">Relationship</th><th className="py-2 pr-3">Target</th><th className="py-2 pr-3">State</th><th className="py-2 pr-3">Basis</th><th className="py-2 pr-3">Effective from</th><th className="py-2">Revision</th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {relationships.map(item => (
                <tr key={item.relationship_id}>
                  <td className="py-3 pr-3 font-semibold text-slate-800">{item.relationship_type.replace(/_/g, " ")}</td>
                  <td className="py-3 pr-3"><div className="font-medium text-slate-800">{item.target_owner_domain} / {item.target_object_type}</div><div className="mt-0.5 max-w-[260px] truncate font-mono text-[10px] text-slate-500">{item.target_canonical_id}</div></td>
                  <td className="py-3 pr-3"><Badge tone={item.relationship_state === "ACTIVE" ? "good" : "neutral"}>{item.relationship_state}</Badge></td>
                  <td className="py-3 pr-3 text-slate-600">{item.basis.replace(/_/g, " ")}</td>
                  <td className="py-3 pr-3 text-slate-600">{timestamp(item.effective_from)}</td>
                  <td className="py-3"><button type="button" onClick={() => startRevision(item)} className="font-semibold text-blue-800 hover:underline">Create successor</button>{item.supersedes_relationship_id ? <div className="mt-1 max-w-[130px] truncate font-mono text-[9px] text-slate-400">Supersedes {item.supersedes_relationship_id}</div> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export default function EventIntelligenceDetail({ workspaceId, eventId }: { workspaceId: number; eventId: string }) {
  const [event, setEvent] = useState<CanonicalEventV2 | null>(null);
  const [observations, setObservations] = useState<EventSourceObservationV2[]>([]);
  const [relationships, setRelationships] = useState<EventRelationshipV2[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const detail = await getEventIntelligenceDetail(workspaceId, eventId);
      setEvent(detail.event);
      setObservations(detail.observations);
      setRelationships(detail.relationships);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Event detail could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, eventId]);

  useEffect(() => { void refresh(); }, [refresh]);

  if (loading) return <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">Loading event identity and lineage…</div>;
  if (error) return <div role="alert" className="rounded-2xl border border-rose-200 bg-white p-6 text-sm text-rose-800">{error}<button type="button" onClick={() => void refresh()} className="ml-3 font-semibold underline">Retry</button></div>;
  if (!event) return <div className="rounded-2xl border border-slate-200 bg-white p-8 text-sm text-slate-600">The requested event is not available in this workspace.</div>;

  const eventTime = event.occurred_at || event.occurrence_date || event.period_start;
  return (
    <div className="space-y-5">
      <header className="space-y-3">
        <Link href={"/workspace/" + String(workspaceId) + "/trust-intelligence/event-intelligence"} className="text-xs font-semibold text-blue-800 hover:underline">← Back to Event Register</Link>
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
          <div className="flex flex-wrap items-center gap-2"><Badge>{event.event_type}</Badge><Badge tone={event.identity_state === "RESOLVED" ? "good" : "warn"}>{event.identity_state}</Badge><Badge>{event.occurrence_status}</Badge></div>
          <h1 className="mt-3 text-2xl font-semibold tracking-tight text-slate-950">{event.title}</h1>
          {event.description ? <p className="mt-2 max-w-5xl text-sm leading-6 text-slate-600">{event.description}</p> : null}
          <div className="mt-5 grid gap-4 border-t border-slate-100 pt-4 sm:grid-cols-2 xl:grid-cols-4">
            <div><div className="text-[9px] font-semibold uppercase tracking-wider text-slate-400">Source identity</div><div className="mt-1 text-xs font-semibold text-slate-800">{event.source_owner_domain} / {event.source_object_type}</div><div className="mt-1 break-all font-mono text-[10px] text-slate-500">{event.source_canonical_id}</div></div>
            <div><div className="text-[9px] font-semibold uppercase tracking-wider text-slate-400">Source event ID</div><div className="mt-1 break-all font-mono text-xs text-slate-700">{event.source_event_id}</div></div>
            <div><div className="text-[9px] font-semibold uppercase tracking-wider text-slate-400">Occurrence time</div><div className="mt-1 text-xs text-slate-700">{timestamp(eventTime)}</div><div className="mt-1 text-[10px] text-slate-500">{event.time_precision.replace(/_/g, " ")}</div></div>
            <div><div className="text-[9px] font-semibold uppercase tracking-wider text-slate-400">Canonical event UUID</div><div className="mt-1 break-all font-mono text-[10px] text-slate-600">{event.event_id}</div></div>
          </div>
        </div>
      </header>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <div className="flex items-center justify-between gap-3"><div><h2 className="text-base font-semibold text-slate-950">Source observation lineage</h2><p className="mt-1 text-xs text-slate-500">Immutable source snapshots and their epistemic and temporal provenance.</p></div><Badge>{observations.length} observations</Badge></div>
        {observations.length === 0 ? <p className="mt-4 rounded-lg border border-dashed border-slate-300 px-4 py-7 text-center text-xs text-slate-500">No source observations are linked to this event.</p> : (
          <div className="mt-4 space-y-3">
            {observations.map(item => (
              <article key={item.observation_id} className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2"><div className="text-xs font-semibold text-slate-900">{item.source_owner_domain} / {item.source_object_type}</div><Badge tone={item.epistemic_status === "OBSERVED_IN_SOURCE" || item.epistemic_status === "CORROBORATED" ? "good" : "warn"}>{item.epistemic_status.replace(/_/g, " ")}</Badge></div>
                <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  <div><div className="text-[9px] uppercase tracking-wider text-slate-400">Source canonical ID</div><div className="mt-1 break-all font-mono text-[10px] text-slate-700">{item.source_canonical_id}</div></div>
                  <div><div className="text-[9px] uppercase tracking-wider text-slate-400">Source event ID</div><div className="mt-1 break-all font-mono text-[10px] text-slate-700">{item.source_event_id}</div></div>
                  <div><div className="text-[9px] uppercase tracking-wider text-slate-400">Source version / snapshot</div><div className="mt-1 text-xs text-slate-700">{item.source_version || "—"} / {item.source_snapshot_id || "—"}</div></div>
                  <div><div className="text-[9px] uppercase tracking-wider text-slate-400">Time precision</div><div className="mt-1 text-xs text-slate-700">{item.time_precision.replace(/_/g, " ")}</div></div>
                  <div><div className="text-[9px] uppercase tracking-wider text-slate-400">Source observed</div><div className="mt-1 text-xs text-slate-700">{timestamp(item.source_observed_at)}</div></div>
                  <div><div className="text-[9px] uppercase tracking-wider text-slate-400">Acquired / ingested</div><div className="mt-1 text-xs text-slate-700">{timestamp(item.acquired_at)} / {timestamp(item.ingested_at)}</div></div>
                  <div className="sm:col-span-2"><div className="text-[9px] uppercase tracking-wider text-slate-400">Source hash</div><div className="mt-1 break-all font-mono text-[10px] text-slate-600">{item.source_hash || "Not supplied"}</div></div>
                </div>
                {item.limitations && item.limitations.length > 0 ? <div className="mt-3 border-t border-slate-200 pt-2 text-[10px] leading-5 text-slate-600"><span className="font-semibold text-slate-700">Limitations:</span> {item.limitations.join("; ")}</div> : null}
              </article>
            ))}
          </div>
        )}
      </section>

      <RelationshipComposer workspaceId={workspaceId} eventId={eventId} relationships={relationships} onCreated={() => { void refresh(); }} />
    </div>
  );
}
