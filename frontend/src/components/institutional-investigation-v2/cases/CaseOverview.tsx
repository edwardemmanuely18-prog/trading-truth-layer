"use client";

import { useState } from "react";
import { formatIISDateTime, formatIISLabel, type IISCaseRecord } from "@/lib/institutional-investigation-v2-api";

const EVENT_PAGE_SIZE = 50;
const sectionCard = "rounded-2xl border border-blue-100 bg-white p-5 shadow-sm sm:p-6";

type Detail = {
  case: IISCaseRecord;
  findings?: Record<string, unknown>[];
  remediations?: Record<string, unknown>[];
  events?: Record<string, unknown>[];
};

function asRecord(value: unknown): Record<string, unknown> {
  if (value && typeof value === "object" && !Array.isArray(value)) return value as Record<string, unknown>;
  if (typeof value === "string" && value.trim()) {
    try {
      const parsed: unknown = JSON.parse(value);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed as Record<string, unknown>;
    } catch {
      return {};
    }
  }
  return {};
}

function scalar(value: unknown, fallback = "Not recorded"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number" || typeof value === "string") return String(value);
  return fallback;
}

function triggerSourceLabel(value: unknown): string {
  const raw = scalar(value);
  if (raw === "Not recorded") return raw;
  if (raw.toUpperCase() === "IIS_INTAKE") return "IIS Intake";
  return formatIISLabel(raw);
}

function DetailField({ label, value, mono = false }: { label: string; value: unknown; mono?: boolean }) {
  return (
    <div className="min-w-0 rounded-xl border border-blue-100 bg-gradient-to-br from-slate-50 via-white to-blue-50/70 p-3">
      <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">{label}</div>
      <div className={`mt-1 break-words text-sm font-medium text-slate-900 ${mono ? "font-mono text-xs" : ""}`}>{scalar(value)}</div>
    </div>
  );
}

function SectionHeading({ eyebrow, title, description, id }: { eyebrow: string; title: string; description?: string; id?: string }) {
  return (
    <div className="flex items-start gap-3">
      <span aria-hidden="true" className="mt-0.5 h-9 w-1 shrink-0 rounded-full bg-gradient-to-b from-blue-800 via-blue-600 to-cyan-500" />
      <div className="min-w-0">
        <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-blue-700">{eyebrow}</div>
        <h3 id={id} className="mt-1 text-base font-semibold text-slate-950">{title}</h3>
        {description ? <p className="mt-1 text-xs leading-5 text-slate-600">{description}</p> : null}
      </div>
    </div>
  );
}

function EventRow({ event }: { event: Record<string, unknown> }) {
  const eventType = event.event_type ?? event.eventType ?? event.type ?? event.name;
  const occurredAt = event.occurred_at ?? event.recorded_at ?? event.created_at ?? event.timestamp;
  const actor = event.actor_id ?? event.actor_user_id;
  const sequence = event.event_sequence ?? event.sequence;
  return (
    <tr className="border-b border-slate-100 transition-colors odd:bg-white even:bg-blue-50/35 hover:bg-blue-50/80 last:border-b-0">
      <td className="whitespace-nowrap px-4 py-3 text-xs font-semibold tabular-nums text-blue-900">{sequence !== null && sequence !== undefined ? String(sequence) : "—"}</td>
      <td className="min-w-[220px] px-4 py-3">
        <div className="text-xs font-semibold text-slate-900">{eventType ? formatIISLabel(eventType) : "Case event"}</div>
      </td>
      <td className="min-w-[190px] whitespace-nowrap px-4 py-3 text-xs text-slate-600">{occurredAt ? formatIISDateTime(String(occurredAt)) : "Timestamp not supplied"}</td>
      <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-600">{actor !== null && actor !== undefined && actor !== "" ? String(actor) : "Not supplied"}</td>
    </tr>
  );
}

export default function CaseOverview({ detail }: { detail: Detail }) {
  const [eventPage, setEventPage] = useState(0);
  const record = detail.case;
  const subject = asRecord(record.subject_reference_json ?? record.subject_reference);
  const metadata = asRecord(record.metadata_json ?? record.metadata);
  const evidenceLimitations = Array.isArray(metadata.evidence_limitations) ? metadata.evidence_limitations : [];
  const initialQuestions = Array.isArray(metadata.initial_questions) ? metadata.initial_questions : [];
  const events = detail.events ?? [];
  const hasSubject = Object.keys(subject).length > 0;
  const hasMetadata = Object.keys(metadata).length > 0;
  const totalEventPages = Math.max(1, Math.ceil(events.length / EVENT_PAGE_SIZE));
  const currentEventPage = Math.min(eventPage, totalEventPages - 1);
  const firstEventIndex = currentEventPage * EVENT_PAGE_SIZE;
  const visibleEvents = events.slice(firstEventIndex, firstEventIndex + EVENT_PAGE_SIZE);
  const firstVisibleEvent = events.length > 0 ? firstEventIndex + 1 : 0;
  const lastVisibleEvent = Math.min(firstEventIndex + visibleEvents.length, events.length);

  return (
    <div className="min-w-0 space-y-5">
      <section
        aria-labelledby="iis-overview-authority-lifecycle-heading"
        data-iis-case-lifecycle="required-path"
        className={sectionCard}
      >
        <SectionHeading
          id="iis-overview-authority-lifecycle-heading"
          eyebrow="Required case progression"
          title="From case registration to governed investigation"
          description="The positive-path lifecycle separates case registration, authority and scope approval, and controlled investigative activity. Each decision remains independently governed."
        />
        <ol className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <li className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">Stage 01</div>
            <h4 className="mt-1 text-xs font-semibold text-slate-950">Case registered</h4>
            <p className="mt-1 text-[11px] leading-5 text-slate-600">A case record is established from an accepted matter. Registration records the investigation; it does not authorize investigative activity.</p>
          </li>
          <li className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">Stage 02</div>
            <h4 className="mt-1 text-xs font-semibold text-slate-950">Mandate and scope prepared</h4>
            <p className="mt-1 text-[11px] leading-5 text-slate-600">Authority Planning records the authority basis, jurisdiction, permitted activities, limitations and bounded investigative scope.</p>
          </li>
          <li className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">Stage 03</div>
            <h4 className="mt-1 text-xs font-semibold text-slate-950">Independent approval</h4>
            <p className="mt-1 text-[11px] leading-5 text-slate-600">An eligible independent approver reviews the initial authority package and scope. Draft creation is not approval.</p>
          </li>
          <li className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">Stage 04</div>
            <h4 className="mt-1 text-xs font-semibold text-slate-950">Governed execution</h4>
            <p className="mt-1 text-[11px] leading-5 text-slate-600">After required authorization and scope approval, eligible case assignments enable only permitted actions, subject to clearance, conflict and separation-of-duties controls.</p>
          </li>
        </ol>
        <p className="mt-3 rounded-lg border border-blue-100 bg-blue-50/60 px-3 py-2 text-[11px] leading-5 text-blue-950">The current case, authority and scope indicators below show the state returned by IIS. This lifecycle guide describes the required sequence; it does not grant access or replace server-side authorization.</p>
      </section>

      <section className={sectionCard}>
        <SectionHeading
          eyebrow="Case overview"
          title="Investigation basis and current record"
          description="This view presents the canonical case record returned by IIS. Case status does not establish authority approval, a finding, causation or a verification verdict."
        />
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          <DetailField label="Trigger source" value={triggerSourceLabel(record.trigger_source)} />
          <DetailField label="Detected at" value={record.detected_at ? formatIISDateTime(record.detected_at) : null} />
          <DetailField label="Last updated" value={record.updated_at ? formatIISDateTime(record.updated_at) : null} />
          <DetailField label="Claim ID" value={record.claim_id} mono />
          <DetailField label="Claim version" value={record.version_number} />
          <DetailField label="Composite snapshot" value={record.composite_snapshot_id} mono />
          <DetailField label="Correlation ID" value={record.correlation_id} mono />
          <DetailField label="Case purpose" value={record.case_purpose} />
          <DetailField label="Initiated by" value={record.initiated_by_user_id ?? record.actor_id} />
        </div>
      </section>

      <section className={sectionCard}>
        <SectionHeading
          eyebrow="Subject and investigative context"
          title="Canonical subject reference"
          description="The subject identifier remains owned by its source domain. IIS retains the reference and reported label without creating a substitute identifier."
        />
        {hasSubject ? (
          <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            <DetailField label="Subject type" value={subject.type} />
            <DetailField label="Canonical subject ID" value={subject.id} mono />
            <DetailField label="Reported subject label" value={subject.reported_label ?? subject.label} />
          </div>
        ) : (
          <div className="mt-4 rounded-xl border border-dashed border-blue-200 bg-blue-50/40 px-4 py-5 text-xs text-slate-600">No canonical subject reference was returned with this case record.</div>
        )}
      </section>

      <section className={sectionCard}>
        <SectionHeading eyebrow="Origin and intake context" title="Referral provenance and screening context" />
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          <DetailField label="Origin intake ID" value={metadata.origin_intake_id} mono />
          <DetailField label="Origin referral ID" value={metadata.origin_referral_id} mono />
          <DetailField label="Referral reason" value={metadata.referral_reason_code ? formatIISLabel(metadata.referral_reason_code) : null} />
          <DetailField label="Evidence limitations recorded" value={evidenceLimitations.length} />
          <DetailField label="Initial screening questions" value={initialQuestions.length} />
          <DetailField label="Scope approved at creation" value={typeof metadata.approved_investigative_scope === "boolean" ? (metadata.approved_investigative_scope ? "Yes" : "No") : null} />
        </div>
        {evidenceLimitations.length > 0 ? (
          <div className="mt-4">
            <div className="text-xs font-semibold text-slate-800">Recorded evidence limitations</div>
            <div className="mt-2 flex flex-wrap gap-2">
              {evidenceLimitations.map((item, index) => (
                <span key={`${String(item)}-${index}`} className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] font-medium text-amber-800">{formatIISLabel(item)}</span>
              ))}
            </div>
          </div>
        ) : null}
        {typeof metadata.triage_rationale === "string" && metadata.triage_rationale.trim() ? (
          <div className="mt-4 rounded-xl border border-blue-100 border-l-4 border-l-blue-700 bg-gradient-to-r from-blue-50/80 to-slate-50 p-4">
            <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-blue-800">Triage rationale</div>
            <p className="mt-2 whitespace-pre-wrap text-xs leading-5 text-slate-700">{metadata.triage_rationale}</p>
          </div>
        ) : null}
      </section>

      <section className={sectionCard}>
        <SectionHeading
          eyebrow="Canonical case detail"
          title="Existing linked records"
          description="These are records returned within this authorized case read. New IIS findings and actions remain governed by their dedicated workflows."
        />
        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          <div className="rounded-xl border border-blue-100 border-t-2 border-t-blue-800 bg-gradient-to-br from-white to-blue-50/70 p-4">
            <div className="text-2xl font-semibold tabular-nums text-blue-950">{detail.findings?.length ?? 0}</div>
            <div className="mt-1 text-xs font-medium text-slate-700">Pre-existing linked findings</div>
          </div>
          <div className="rounded-xl border border-blue-100 border-t-2 border-t-cyan-600 bg-gradient-to-br from-white to-cyan-50/60 p-4">
            <div className="text-2xl font-semibold tabular-nums text-cyan-950">{detail.remediations?.length ?? 0}</div>
            <div className="mt-1 text-xs font-medium text-slate-700">Pre-existing remediation records</div>
          </div>
          <div className="rounded-xl border border-blue-100 border-t-2 border-t-slate-800 bg-gradient-to-br from-white to-slate-100 p-4">
            <div className="text-2xl font-semibold tabular-nums text-slate-950">{events.length}</div>
            <div className="mt-1 text-xs font-medium text-slate-700">Case events returned</div>
          </div>
        </div>
      </section>

      <section className={sectionCard}>
        <SectionHeading
          eyebrow="Case history"
          title="Recorded case activity"
          description="Event entries are displayed as returned by the IIS case-detail API; no additional events are inferred. The register shows up to 50 rows per page."
        />
        {events.length > 0 ? (
          <div className="mt-4 overflow-hidden rounded-xl border border-blue-100">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-blue-100 bg-gradient-to-r from-slate-950 via-blue-950 to-slate-900 px-4 py-3 text-white">
              <div>
                <div className="text-xs font-semibold">Case event register</div>
                <div className="mt-0.5 text-[10px] text-blue-100">Chronological records returned by IIS</div>
              </div>
              <span className="rounded-md border border-white/20 bg-white/10 px-2.5 py-1 text-[10px] font-semibold text-white">50 rows per page</span>
            </div>
            <div className="max-h-[34rem] overflow-auto" role="region" aria-label="Recorded case activity table" tabIndex={0}>
              <table className="w-full min-w-[760px] border-separate border-spacing-0 text-left">
                <caption className="sr-only">Recorded case activity, with 50 events displayed per page.</caption>
                <thead>
                  <tr>
                    <th scope="col" className="sticky top-0 z-10 w-24 border-b border-blue-800 bg-slate-950 px-4 py-3 text-[10px] font-bold uppercase tracking-[0.12em] text-blue-100">Sequence</th>
                    <th scope="col" className="sticky top-0 z-10 border-b border-blue-800 bg-slate-950 px-4 py-3 text-[10px] font-bold uppercase tracking-[0.12em] text-blue-100">Event</th>
                    <th scope="col" className="sticky top-0 z-10 border-b border-blue-800 bg-slate-950 px-4 py-3 text-[10px] font-bold uppercase tracking-[0.12em] text-blue-100">Recorded at</th>
                    <th scope="col" className="sticky top-0 z-10 border-b border-blue-800 bg-slate-950 px-4 py-3 text-[10px] font-bold uppercase tracking-[0.12em] text-blue-100">Actor reference</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleEvents.map((event, index) => (
                    <EventRow key={String(event.event_id ?? event.event_sequence ?? event.sequence ?? `event-${firstEventIndex + index}`)} event={event} />
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-blue-100 bg-slate-50 px-4 py-3">
              <p className="text-[11px] tabular-nums text-slate-600">
                Showing <span className="font-semibold text-slate-900">{firstVisibleEvent}-{lastVisibleEvent}</span> of <span className="font-semibold text-slate-900">{events.length}</span> events
              </p>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setEventPage(Math.max(0, currentEventPage - 1))}
                  disabled={currentEventPage === 0}
                  className="inline-flex min-h-9 items-center justify-center rounded-lg border border-blue-200 bg-white px-3 py-2 text-xs font-semibold text-blue-900 transition hover:bg-blue-50 disabled:cursor-not-allowed disabled:opacity-40"
                  aria-label="Previous activity page"
                >Previous</button>
                <span className="min-w-[5.5rem] text-center text-[11px] font-semibold tabular-nums text-slate-700">Page {currentEventPage + 1} of {totalEventPages}</span>
                <button
                  type="button"
                  onClick={() => setEventPage(Math.min(totalEventPages - 1, currentEventPage + 1))}
                  disabled={currentEventPage >= totalEventPages - 1}
                  className="inline-flex min-h-9 items-center justify-center rounded-lg border border-blue-200 bg-white px-3 py-2 text-xs font-semibold text-blue-900 transition hover:bg-blue-50 disabled:cursor-not-allowed disabled:opacity-40"
                  aria-label="Next activity page"
                >Next</button>
              </div>
            </div>
          </div>
        ) : (
          <div className="mt-4 rounded-xl border border-dashed border-blue-200 bg-blue-50/40 px-4 py-5 text-xs text-slate-600">No case events were returned for this record.</div>
        )}
      </section>

      <details className="rounded-xl border border-blue-100 bg-white px-4 py-3 shadow-sm">
        <summary className="cursor-pointer text-xs font-semibold text-blue-900">Technical record payload (JSON)</summary>
        <p className="mt-2 text-[11px] leading-5 text-slate-500">For technical inspection only. The structured fields above remain the primary case presentation.</p>
        <div className="mt-3 grid gap-3 lg:grid-cols-2">
          <div className="min-w-0">
            <div className="text-[10px] font-bold uppercase tracking-wide text-blue-700">Subject reference</div>
            <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-slate-950 p-3 text-[10px] leading-4 text-slate-100">{hasSubject ? JSON.stringify(subject, null, 2) : "Not supplied"}</pre>
          </div>
          <div className="min-w-0">
            <div className="text-[10px] font-bold uppercase tracking-wide text-blue-700">Case metadata</div>
            <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-slate-950 p-3 text-[10px] leading-4 text-slate-100">{hasMetadata ? JSON.stringify(metadata, null, 2) : "Not supplied"}</pre>
          </div>
        </div>
      </details>
    </div>
  );
}
