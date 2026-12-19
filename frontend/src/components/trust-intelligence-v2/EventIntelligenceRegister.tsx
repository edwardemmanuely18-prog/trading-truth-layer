"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import EventIntelligenceDetail from "./EventIntelligenceDetail";
import {
  createEventIntelligenceEvent,
  listEventIntelligenceEvents,
  type CanonicalEventV2,
  type EventCreatePayload,
  type EventEpistemicStatus,
  type EventOccurrenceStatus,
  type EventTimePrecision,
} from "@/lib/event-intelligence-v2";

function displayTime(value?: string | null): string {
  if (!value) return "Not recorded";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : parsed.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function stateTone(value: string): string {
  const normalized = value.toUpperCase();
  if (normalized === "RESOLVED" || normalized === "OBSERVED") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (normalized === "DISPUTED" || normalized === "CONFLICTED" || normalized === "UNRESOLVED") return "border-amber-200 bg-amber-50 text-amber-800";
  return "border-slate-200 bg-slate-100 text-slate-700";
}

type FormState = {
  event_type: string;
  title: string;
  description: string;
  occurrence_status: EventOccurrenceStatus;
  identity_state: "RESOLVED" | "CANDIDATE" | "DISPUTED";
  source_owner_domain: string;
  source_object_type: string;
  source_canonical_id: string;
  source_event_id: string;
  time_precision: EventTimePrecision;
  occurred_at: string;
  occurrence_date: string;
  period_start: string;
  period_end: string;
  source_timezone: string;
  epistemic_status: EventEpistemicStatus;
};

const INITIAL_FORM: FormState = {
  event_type: "MATERIAL_CHANGE",
  title: "",
  description: "",
  occurrence_status: "OBSERVED",
  identity_state: "RESOLVED",
  source_owner_domain: "SOURCE_SYSTEM",
  source_object_type: "EVENT",
  source_canonical_id: "",
  source_event_id: "",
  time_precision: "UNKNOWN",
  occurred_at: "",
  occurrence_date: "",
  period_start: "",
  period_end: "",
  source_timezone: "",
  epistemic_status: "OBSERVED_IN_SOURCE",
};

function localDateTimeToUtc(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

function buildPayload(form: FormState): EventCreatePayload {
  return {
    event_type: form.event_type.trim().toUpperCase(),
    title: form.title.trim(),
    description: form.description.trim() || null,
    occurrence_status: form.occurrence_status,
    identity_state: form.identity_state,
    source_owner_domain: form.source_owner_domain.trim().toUpperCase(),
    source_object_type: form.source_object_type.trim().toUpperCase(),
    source_canonical_id: form.source_canonical_id.trim(),
    source_event_id: form.source_event_id.trim(),
    time_precision: form.time_precision,
    occurred_at: form.time_precision === "INSTANT" ? localDateTimeToUtc(form.occurred_at) : null,
    occurrence_date: form.time_precision === "DATE_ONLY" ? form.occurrence_date || null : null,
    period_start: form.time_precision === "INTERVAL" ? localDateTimeToUtc(form.period_start) : null,
    period_end: form.time_precision === "INTERVAL" ? localDateTimeToUtc(form.period_end) : null,
    source_timezone: form.source_timezone.trim() || Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
    epistemic_status: form.epistemic_status,
  };
}

function EventCreatePanel({
  workspaceId,
  onCreated,
}: {
  workspaceId: number;
  onCreated: () => void;
}) {
  const [form, setForm] = useState<FormState>(INITIAL_FORM);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  function update<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm(current => ({ ...current, [key]: value }));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    setSuccess(null);
    try {
      const payload = buildPayload(form);
      const result = await createEventIntelligenceEvent(
        workspaceId,
        payload,
        "event-intelligence-" + crypto.randomUUID(),
      );
      setSuccess(
        (result.event_created ? "Canonical event created." : "Existing canonical event reused.") +
        " " +
        (result.observation_created ? "Source observation recorded." : "Existing source observation reused."),
      );
      setForm(INITIAL_FORM);
      onCreated();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The event could not be recorded.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">Evidence ingestion</div>
          <h2 className="mt-1 text-lg font-semibold text-slate-950">Record a source event</h2>
          <p className="mt-1 max-w-3xl text-sm leading-6 text-slate-600">
            Register a source-native event identity and preserve the source observation as a separate record. Repeated submissions with the same source identity and idempotency key are safely reused.
          </p>
        </div>
        <span className="rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-[10px] font-semibold uppercase tracking-wide text-blue-800">Append-only</span>
      </div>

      <form onSubmit={submit} className="mt-5 space-y-5">
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          <label className="block text-xs font-semibold text-slate-700">
            Event type
            <input required maxLength={96} value={form.event_type} onChange={e => update("event_type", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 px-3 text-sm font-normal text-slate-900" />
          </label>
          <label className="block text-xs font-semibold text-slate-700 md:col-span-2">
            Canonical event title
            <input required maxLength={512} value={form.title} onChange={e => update("title", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 px-3 text-sm font-normal text-slate-900" />
          </label>
          <label className="block text-xs font-semibold text-slate-700">
            Source owner domain
            <input required maxLength={96} value={form.source_owner_domain} onChange={e => update("source_owner_domain", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 px-3 text-sm font-normal text-slate-900" />
          </label>
          <label className="block text-xs font-semibold text-slate-700">
            Source object type
            <input required maxLength={64} value={form.source_object_type} onChange={e => update("source_object_type", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 px-3 text-sm font-normal text-slate-900" />
          </label>
          <label className="block text-xs font-semibold text-slate-700">
            Source canonical ID
            <input required maxLength={512} value={form.source_canonical_id} onChange={e => update("source_canonical_id", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 px-3 text-sm font-normal text-slate-900" />
          </label>
          <label className="block text-xs font-semibold text-slate-700">
            Source event ID
            <input required maxLength={512} value={form.source_event_id} onChange={e => update("source_event_id", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 px-3 text-sm font-normal text-slate-900" />
          </label>
          <label className="block text-xs font-semibold text-slate-700">
            Occurrence status
            <select value={form.occurrence_status} onChange={e => update("occurrence_status", e.target.value as EventOccurrenceStatus)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal text-slate-900">
              <option value="OBSERVED">Observed</option><option value="REPORTED">Reported</option><option value="ASSERTED">Asserted</option><option value="INFERRED">Inferred</option><option value="UNRESOLVED">Unresolved</option>
            </select>
          </label>
          <label className="block text-xs font-semibold text-slate-700">
            Identity state
            <select value={form.identity_state} onChange={e => update("identity_state", e.target.value as FormState["identity_state"])} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal text-slate-900">
              <option value="RESOLVED">Resolved</option><option value="CANDIDATE">Candidate</option><option value="DISPUTED">Disputed</option>
            </select>
          </label>
          <label className="block text-xs font-semibold text-slate-700">
            Source epistemic status
            <select value={form.epistemic_status} onChange={e => update("epistemic_status", e.target.value as EventEpistemicStatus)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal text-slate-900">
              <option value="OBSERVED_IN_SOURCE">Observed in source</option><option value="REPORTED_BY_SOURCE">Reported by source</option><option value="CORROBORATED">Corroborated</option><option value="CONFLICTED">Conflicted</option><option value="NOT_ESTABLISHED">Not established</option>
            </select>
          </label>
          <label className="block text-xs font-semibold text-slate-700">
            Time precision
            <select value={form.time_precision} onChange={e => update("time_precision", e.target.value as EventTimePrecision)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal text-slate-900">
              <option value="UNKNOWN">Unknown / not supplied</option><option value="INSTANT">Exact instant</option><option value="DATE_ONLY">Date only</option><option value="INTERVAL">Time interval</option>
            </select>
          </label>
          {form.time_precision === "INSTANT" ? (
            <label className="block text-xs font-semibold text-slate-700">
              Occurred at (local input, stored in UTC)
              <input type="datetime-local" required value={form.occurred_at} onChange={e => update("occurred_at", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 px-3 text-sm font-normal text-slate-900" />
            </label>
          ) : null}
          {form.time_precision === "DATE_ONLY" ? (
            <label className="block text-xs font-semibold text-slate-700">
              Occurrence date
              <input type="date" required value={form.occurrence_date} onChange={e => update("occurrence_date", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 px-3 text-sm font-normal text-slate-900" />
            </label>
          ) : null}
          {form.time_precision === "INTERVAL" ? (
            <>
              <label className="block text-xs font-semibold text-slate-700">
                Interval start
                <input type="datetime-local" required value={form.period_start} onChange={e => update("period_start", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 px-3 text-sm font-normal text-slate-900" />
              </label>
              <label className="block text-xs font-semibold text-slate-700">
                Interval end
                <input type="datetime-local" required value={form.period_end} onChange={e => update("period_end", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 px-3 text-sm font-normal text-slate-900" />
              </label>
            </>
          ) : null}
          <label className="block text-xs font-semibold text-slate-700">
            Source timezone (IANA; browser timezone if blank)
            <input maxLength={128} placeholder="Africa/Dar_es_Salaam" value={form.source_timezone} onChange={e => update("source_timezone", e.target.value)} className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-300 px-3 text-sm font-normal text-slate-900" />
          </label>
        </div>
        <label className="block text-xs font-semibold text-slate-700">
          Event description / source context
          <textarea rows={3} maxLength={4000} value={form.description} onChange={e => update("description", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-normal text-slate-900" />
        </label>
        {error ? <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">{error}</p> : null}
        {success ? <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{success}</p> : null}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
          <p className="max-w-2xl text-[11px] leading-5 text-slate-500">Event identity is source-native and exact. This form does not infer event identity from fuzzy title or timestamp matching.</p>
          <button type="submit" disabled={submitting} className="min-h-10 rounded-lg bg-slate-950 px-5 py-2 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-wait disabled:opacity-60">
            {submitting ? "Recording source event…" : "Record source event"}
          </button>
        </div>
      </form>
    </section>
  );
}

function EventRow({ event, selected, onSelect }: { event: CanonicalEventV2; selected: boolean; onSelect: (eventId: string) => void }) {
  const timeValue = event.occurred_at || event.occurrence_date || event.period_start;
  return (
    <button type="button" onClick={() => onSelect(event.event_id)} aria-pressed={selected}
      className={`block w-full rounded-xl border p-4 text-left transition ${selected ? "border-cyan-500 bg-cyan-50/70 shadow-sm ring-1 ring-cyan-100" : "border-slate-200 bg-white hover:border-slate-400 hover:shadow-sm"}`}>
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{event.event_type}</span>
            <span className={"rounded-full border px-2 py-0.5 text-[10px] font-semibold " + stateTone(event.identity_state)}>{event.identity_state.replace(/_/g, " ")}</span>
            <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-semibold text-slate-600">{event.occurrence_status}</span>
          </div>
          <h3 className="mt-2 truncate text-sm font-semibold text-slate-950">{event.title}</h3>
          <p className="mt-1 truncate text-xs text-slate-500">{event.source_owner_domain} / {event.source_object_type} · {event.source_event_id}</p>
        </div>
        <div className="flex shrink-0 items-center justify-between gap-4 lg:justify-end">
          <div className="text-left lg:text-right">
            <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-400">Occurrence time</div>
            <div className="mt-1 text-xs font-medium text-slate-700">{displayTime(timeValue)}</div>
            <div className="mt-1 text-[10px] text-slate-400">{event.time_precision.replace(/_/g, " ")}</div>
          </div>
          <span aria-hidden="true" className="text-slate-400">Inspect</span>
        </div>
      </div>
    </button>
  );
}

export default function EventIntelligenceRegister({ workspaceId }: { workspaceId: number }) {
  const [events, setEvents] = useState<CanonicalEventV2[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [identityFilter, setIdentityFilter] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await listEventIntelligenceEvents(workspaceId, { limit: 200 });
      setEvents(result.items);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Event register could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => { void refresh(); }, [refresh]);

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();
    return events.filter(event => {
      const stateMatches = !identityFilter || event.identity_state === identityFilter;
      const queryMatches = !query || [
        event.title, event.event_type, event.source_owner_domain,
        event.source_object_type, event.source_canonical_id, event.source_event_id,
      ].some(value => String(value ?? "").toLowerCase().includes(query));
      return stateMatches && queryMatches;
    });
  }, [events, search, identityFilter]);

  const counts = useMemo(() => ({
    total: events.length,
    resolved: events.filter(item => item.identity_state === "RESOLVED").length,
    candidate: events.filter(item => item.identity_state === "CANDIDATE").length,
    disputed: events.filter(item => item.identity_state === "DISPUTED").length,
  }), [events]);

  return (
    <div className="space-y-5">
      <header className="flex flex-col gap-4 xl:flex-row xl:items-end xl:justify-between">
        <div className="max-w-4xl">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">Canonical source identity</div>
          <h2 className="mt-1 text-lg font-semibold tracking-[-0.02em] text-slate-950">Source event register</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">Workspace-scoped source identities, immutable observations and governed event lineage. Select a record below to inspect its source evidence and relationships.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => setShowCreate(value => !value)} className="min-h-9 rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800">{showCreate ? "Close form" : "Record source event"}</button>
        </div>
      </header>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[
          ["Canonical events", counts.total],
          ["Resolved identities", counts.resolved],
          ["Candidate identities", counts.candidate],
          ["Disputed identities", counts.disputed],
        ].map(([label, value]) => (
          <div key={String(label)} className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
            <div className="text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">{label}</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums text-slate-950">{value}</div>
          </div>
        ))}
      </div>

      {showCreate ? <EventCreatePanel workspaceId={workspaceId} onCreated={() => { void refresh(); }} /> : null}

      <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <h2 className="text-base font-semibold text-slate-950">Event records</h2>
            <p className="mt-1 text-xs text-slate-500">Showing up to 200 records from the selected workspace.</p>
          </div>
          <div className="grid gap-2 sm:grid-cols-2 lg:w-[560px]">
            <input aria-label="Search event records" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search title, source or event ID" className="min-h-10 rounded-lg border border-slate-300 px-3 text-sm text-slate-900" />
            <select aria-label="Filter by identity state" value={identityFilter} onChange={e => setIdentityFilter(e.target.value)} className="min-h-10 rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900">
              <option value="">All identity states</option><option value="RESOLVED">Resolved</option><option value="CANDIDATE">Candidate</option><option value="DISPUTED">Disputed</option>
            </select>
          </div>
        </div>
        {loading ? <div className="mt-5 rounded-xl bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">Loading canonical events…</div> : null}
        {error ? <div role="alert" className="mt-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}<button type="button" onClick={() => void refresh()} className="ml-3 font-semibold underline">Retry</button></div> : null}
        {!loading && !error && filtered.length === 0 ? <div className="mt-5 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-5 py-10 text-center"><div className="text-sm font-semibold text-slate-800">No matching event records</div><p className="mt-1 text-xs text-slate-500">{events.length === 0 ? "Record a source event to establish the first canonical event in this workspace." : "Change the search or identity-state filter."}</p></div> : null}
        {!loading && !error && filtered.length > 0 ? <div className="mt-4 space-y-2">{filtered.map(event => <EventRow key={event.event_id} event={event} selected={selectedEventId === event.event_id} onSelect={setSelectedEventId} />)}</div> : null}
      </section>
      {selectedEventId ? (
        <section className="rounded-2xl border border-cyan-200 bg-white p-4 shadow-sm sm:p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-950">Canonical event detail and source lineage</h3>
            <button type="button" onClick={() => setSelectedEventId(null)} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">Close detail</button>
          </div>
          <EventIntelligenceDetail workspaceId={workspaceId} eventId={selectedEventId} />
        </section>
      ) : null}
    </div>
  );
}
