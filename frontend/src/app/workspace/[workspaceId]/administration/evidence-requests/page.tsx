"use client";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import Navbar from "@/components/Navbar";
import { useWorkspaceTime } from "@/components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "@/lib/workspace-time";
import {
  api,
  type IEANEvidenceClass,
  type IEANEvidenceRequest,
  type IEANParticipant,
  type IEANParticipantType,
} from "@/lib/api";
import IEANControlShell from "@/components/administration-v2/IEANControlShell";
import IEANMetricCard from "@/components/administration-v2/IEANMetricCard";
import IEANStatusBadge from "@/components/administration-v2/IEANStatusBadge";

const EVIDENCE_OPTIONS: Array<{
  value: IEANEvidenceClass;
  label: string;
  participantType: IEANParticipantType;
}> = [
  { value: "REVIEW", label: "Review", participantType: "REVIEWER" },
  {
    value: "REFERENCE",
    label: "Reference",
    participantType: "REFERENCE_PROVIDER",
  },
  {
    value: "COUNTERPARTY_RECORD",
    label: "Counterparty Record",
    participantType: "COUNTERPARTY_REPRESENTATIVE",
  },
  {
    value: "EXTERNAL_VALIDATION",
    label: "External Validation",
    participantType: "EXTERNAL_VALIDATOR",
  },
];

const STATES = [
  "ALL",
  "AUTHORIZED",
  "ISSUED",
  "ACCEPTED",
  "SUBMITTED",
  "PRESERVED",
  "ASSURED",
  "CANONICALIZATION_PENDING",
  "REGISTERED",
  "DECLINED",
  "FAILED",
  "REVOKED",
  "EXPIRED",
  "CANCELLED",
];

const TERMINAL = new Set([
  "REVOKED",
  "EXPIRED",
  "CANCELLED",
  "REGISTERED",
  "FAILED",
  "DECLINED",
]);

function dateTime(value: string | null | undefined, timezone: string, locale: string, dateFormat: string) {
  if (!value) return "—";
  return formatWorkspaceDateTime(value, timezone, { dateStyle: "medium", timeStyle: "short" }, locale, dateFormat);
}

function label(value: string) {
  return value
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function path(workspaceId: number, requestId?: string) {
  const base = `/workspace/${workspaceId}/administration/evidence-requests`;
  return requestId ? `${base}/${encodeURIComponent(requestId)}` : base;
}

function classTone(value: IEANEvidenceClass) {
  switch (value) {
    case "REVIEW":
      return "border-indigo-200 bg-indigo-50 text-indigo-800";
    case "REFERENCE":
      return "border-teal-200 bg-teal-50 text-teal-800";
    case "COUNTERPARTY_RECORD":
      return "border-amber-200 bg-amber-50 text-amber-800";
    default:
      return "border-violet-200 bg-violet-50 text-violet-800";
  }
}

function IEANEvidenceRequestsPageContent() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  const [requests, setRequests] = useState<IEANEvidenceRequest[]>([]);
  const [participants, setParticipants] = useState<IEANParticipant[]>([]);
  const [status, setStatus] = useState("ALL");
  const [evidenceClass, setEvidenceClass] = useState<
    IEANEvidenceClass | "ALL"
  >("ALL");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [inviteUrl, setInviteUrl] = useState<string | null>(null);
  const [form, setForm] = useState({
    participant_id: "",
    claim_id: "",
    claim_version: "1",
    evidence_class: "REVIEW" as IEANEvidenceClass,
    purpose: "",
    instructions: "",
    period_start: "",
    period_end: "",
    expires_in_days: "7",
  });

  async function refresh() {
    if (!Number.isInteger(workspaceId) || workspaceId <= 0) return;

    try {
      setLoading(true);
      setError(null);

      const [requestRows, participantRows] = await Promise.all([
        api.listIEANRequests(workspaceId),
        api.listIEANParticipants(workspaceId),
      ]);

      setRequests(requestRows);
      setParticipants(participantRows);

      setForm((current) => {
        const selected = EVIDENCE_OPTIONS.find(
          (option) => option.value === current.evidence_class,
        );
        const currentValid = participantRows.some(
          (participant) =>
            participant.participant_id === current.participant_id &&
            participant.status === "ACTIVE" &&
            participant.participant_type === selected?.participantType,
        );

        if (currentValid) return current;

        return {
          ...current,
          participant_id:
            participantRows.find(
              (participant) =>
                participant.status === "ACTIVE" &&
                participant.participant_type === selected?.participantType,
            )?.participant_id ?? "",
        };
      });
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to load the IEAN evidence request queue.",
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, [workspaceId]);

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();

    return requests.filter((request) => {
      const state = String(request.status).toUpperCase();
      const evidence = String(request.scope.evidence_class).toUpperCase();
      const haystack = [
        request.request_id,
        request.participant_id,
        request.scope.claim_id,
        request.scope.claim_version,
        request.scope.evidence_class,
        request.purpose,
        request.instructions,
      ]
        .join(" ")
        .toLowerCase();

      return (
        (status === "ALL" || state === status) &&
        (evidenceClass === "ALL" || evidence === evidenceClass) &&
        (!query || haystack.includes(query))
      );
    });
  }, [requests, status, evidenceClass, search]);

  const eligible = useMemo(() => {
    const selected = EVIDENCE_OPTIONS.find(
      (option) => option.value === form.evidence_class,
    );

    return participants.filter(
      (participant) =>
        participant.status === "ACTIVE" &&
        participant.participant_type === selected?.participantType,
    );
  }, [participants, form.evidence_class]);

  const metrics = useMemo(() => {
    const normalized = requests.map((request) =>
      String(request.status).toUpperCase(),
    );

    const open = normalized.filter((value) => !TERMINAL.has(value)).length;

    const registered = requests.filter((request) =>
      (request.submissions ?? []).some(
        (submission) => Boolean(submission.canonical_evidence_id),
      ),
    ).length;

    const submissions = requests.reduce(
      (total, request) => total + (request.submissions?.length ?? 0),
      0,
    );

    const pending = normalized.filter((value) =>
      [
        "AUTHORIZED",
        "ISSUED",
        "ACCEPTED",
        "SUBMITTED",
        "PRESERVED",
        "ASSURED",
        "CANONICALIZATION_PENDING",
      ].includes(value),
    ).length;

    return { open, registered, submissions, pending };
  }, [requests]);

  async function createRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    const claimId = Number(form.claim_id);
    const claimVersion = Number(form.claim_version);
    const expiry = Number(form.expires_in_days);

    if (!Number.isInteger(claimId) || claimId <= 0) {
      setError("Claim ID must be a positive integer.");
      return;
    }

    if (!Number.isInteger(claimVersion) || claimVersion <= 0) {
      setError("Claim version must be a positive integer.");
      return;
    }

    if (!form.participant_id) {
      setError("Select an eligible external participant.");
      return;
    }

    if (!form.purpose.trim()) {
      setError("Purpose is required.");
      return;
    }

    if (!Number.isInteger(expiry) || expiry < 1 || expiry > 30) {
      setError("Expiration must be between 1 and 30 days.");
      return;
    }

    if (
      form.period_start &&
      form.period_end &&
      form.period_start > form.period_end
    ) {
      setError("Period start cannot be after period end.");
      return;
    }

    try {
      setBusy("create");
      setError(null);
      setMessage(null);

      const row = await api.createIEANRequest(workspaceId, {
        participant_id: form.participant_id,
        claim_id: claimId,
        claim_version: claimVersion,
        evidence_class: form.evidence_class,
        // Scope metadata is intentionally not supplied by the operator.
        // The backend derives the authoritative TTL scope envelope.
        purpose: form.purpose.trim(),
        instructions: form.instructions.trim() || null,
        period_start: form.period_start
          ? `${form.period_start}T00:00:00Z`
          : null,
        period_end: form.period_end
          ? `${form.period_end}T23:59:59Z`
          : null,
        expires_in_days: expiry,
      });

      setMessage(`Request ${row.request_id} has been created.`);
      setForm((current) => ({
        ...current,
        purpose: "",
        instructions: "",
        period_start: "",
        period_end: "",
      }));
      await refresh();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to create the governed evidence request.",
      );
    } finally {
      setBusy(null);
    }
  }

  async function invite(requestId: string) {
    try {
      setBusy(`invite:${requestId}`);
      setError(null);
      setMessage(null);

      const result = await api.issueIEANInvitation(workspaceId, requestId, {
        send_email: true,
      });

      setInviteUrl(result.invitation_url ?? null);
      setMessage(`Invitation ${result.invitation_id} has been issued.`);
      await refresh();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to issue the external invitation.",
      );
    } finally {
      setBusy(null);
    }
  }

  async function revoke(requestId: string) {
    if (!window.confirm(`Revoke request ${requestId}?`)) return;

    try {
      setBusy(`revoke:${requestId}`);
      setError(null);
      setMessage(null);

      await api.revokeIEANRequest(workspaceId, requestId);

      setMessage(`Request ${requestId} has been revoked.`);
      await refresh();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to revoke the evidence request.",
      );
    } finally {
      setBusy(null);
    }
  }

  if (!Number.isInteger(workspaceId) || workspaceId <= 0) {
    return (
      <main className="min-h-screen bg-slate-50 p-6 text-sm text-rose-700">
        A valid workspace identifier is required.
      </main>
    );
  }

  return (
    <>
      <Navbar workspaceId={workspaceId} />

      <IEANControlShell
        workspaceId={workspaceId}
        title="Evidence Request Operations"
        subtitle="Create, issue and govern claim-scoped requests for external evidence. Request state is an IEAN administrative state; canonical evidence remains downstream in UEA and the Evidence Registry."
      >
        {error ? <Notice tone="error">{error}</Notice> : null}
        {message ? <Notice tone="success">{message}</Notice> : null}

        <section className="mb-6 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          <IEANMetricCard
            label="Open requests"
            value={metrics.open}
            descriptor="Requests not in a terminal state"
          />
          <IEANMetricCard
            label="Awaiting action"
            value={metrics.pending}
            descriptor="Requests requiring the next governed transition"
          />
          <IEANMetricCard
            label="Submissions"
            value={metrics.submissions}
            descriptor="Recorded external evidence packages"
          />
          <IEANMetricCard
            label="Registry linked"
            value={metrics.registered}
            descriptor="Requests with a canonical evidence reference"
          />
        </section>

        {inviteUrl ? (
          <section className="mb-6 rounded-[22px] border border-indigo-200 bg-indigo-50/70 p-5">
            <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-indigo-700">
              Invitation material
            </div>
            <div className="mt-1 text-lg font-semibold text-slate-950">
              Scoped external invitation
            </div>
            <p className="mt-1 text-xs leading-5 text-slate-800">
              This link is bound to one governed request. Use an approved
              institutional communication channel when sharing it.
            </p>

            <div className="mt-4 flex flex-col gap-2 lg:flex-row">
              <code className="min-w-0 flex-1 overflow-hidden text-ellipsis whitespace-nowrap rounded-xl border border-indigo-100 bg-white px-3 py-2.5 text-xs text-slate-800">
                {inviteUrl}
              </code>
              <button
                type="button"
                onClick={() => void navigator.clipboard?.writeText(inviteUrl)}
                className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-xs font-semibold text-slate-800 transition hover:border-indigo-300 hover:bg-indigo-50"
              >
                Copy
              </button>
              <Link
                href={inviteUrl}
                target="_blank"
                rel="noreferrer"
                className="rounded-xl bg-slate-950 px-4 py-2.5 text-center text-xs font-semibold text-white transition hover:bg-slate-900"
              >
                Open portal
              </Link>
            </div>
          </section>
        ) : null}

        <div className="grid gap-6 xl:grid-cols-[390px_minmax(0,1fr)]">
          <section className="rounded-[24px] border border-slate-200 bg-white p-5 shadow-[0_18px_50px_rgba(15,23,42,0.05)]">
            <div className="flex items-start justify-between gap-4">
              <div>
                <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-indigo-600">
                  Governed request builder
                </div>
                <h2 className="mt-1 text-lg font-semibold text-slate-950">
                  Create evidence request
                </h2>
                <p className="mt-1 text-xs leading-5 text-slate-800">
                  Define the governed acquisition intent. TTL derives the
                  authoritative request-scope metadata from these fields.
                </p>
              </div>

              <span className="rounded-full border border-teal-100 bg-teal-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.13em] text-teal-700">
                Scope by TTL
              </span>
            </div>

            <form onSubmit={createRequest} className="mt-5 space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <Input
                  label="Claim ID"
                  required
                  type="number"
                  min={1}
                  value={form.claim_id}
                  onChange={(value) =>
                    setForm((current) => ({ ...current, claim_id: value }))
                  }
                />
                <Input
                  label="Claim version"
                  required
                  type="number"
                  min={1}
                  value={form.claim_version}
                  onChange={(value) =>
                    setForm((current) => ({
                      ...current,
                      claim_version: value,
                    }))
                  }
                />
              </div>

              <FieldSelect
                label="Evidence class"
                value={form.evidence_class}
                options={EVIDENCE_OPTIONS}
                onChange={(value) => {
                  const next = value as IEANEvidenceClass;
                  const selected = EVIDENCE_OPTIONS.find(
                    (option) => option.value === next,
                  );

                  setForm((current) => ({
                    ...current,
                    evidence_class: next,
                    participant_id:
                      participants.find(
                        (participant) =>
                          participant.status === "ACTIVE" &&
                          participant.participant_type ===
                            selected?.participantType,
                      )?.participant_id ?? "",
                  }));
                }}
              />

              <FieldSelect
                label="Eligible participant"
                value={form.participant_id}
                options={eligible.map((participant) => ({
                  value: participant.participant_id,
                  label: `${participant.name}${
                    participant.organization
                      ? ` · ${participant.organization}`
                      : ""
                  }`,
                }))}
                placeholder={
                  eligible.length
                    ? undefined
                    : "No active participant for this class"
                }
                onChange={(value) =>
                  setForm((current) => ({
                    ...current,
                    participant_id: value,
                  }))
                }
              />

              <Input
                label="Purpose"
                required
                value={form.purpose}
                onChange={(value) =>
                  setForm((current) => ({ ...current, purpose: value }))
                }
              />

              <TextArea
                label="Instructions"
                rows={4}
                value={form.instructions}
                onChange={(value) =>
                  setForm((current) => ({
                    ...current,
                    instructions: value,
                  }))
                }
              />

              <div className="grid grid-cols-2 gap-3">
                <Input
                  label="Period start"
                  type="date"
                  value={form.period_start}
                  onChange={(value) =>
                    setForm((current) => ({
                      ...current,
                      period_start: value,
                    }))
                  }
                />
                <Input
                  label="Period end"
                  type="date"
                  value={form.period_end}
                  onChange={(value) =>
                    setForm((current) => ({
                      ...current,
                      period_end: value,
                    }))
                  }
                />
              </div>

              <Input
                label="Expiry (days)"
                required
                type="number"
                min={1}
                max={30}
                value={form.expires_in_days}
                onChange={(value) =>
                  setForm((current) => ({
                    ...current,
                    expires_in_days: value,
                  }))
                }
              />

              <div className="rounded-2xl border border-teal-100 bg-teal-50/60 p-4">
                <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-teal-800">
                  System-generated scope
                </div>
                <div className="mt-2 text-xs font-semibold text-slate-900">
                  TTL owns the authoritative scope envelope.
                </div>
                <p className="mt-1 text-xs leading-5 text-teal-950">
                  Claim, version, evidence class, participant, workspace and
                  period are persisted from the governed request fields. The
                  operator does not edit raw scope JSON.
                </p>
              </div>

              <button
                type="submit"
                disabled={busy !== null || !eligible.length}
                className="w-full rounded-xl bg-slate-950 px-4 py-3 text-xs font-semibold text-white shadow-[0_12px_24px_rgba(2,6,23,0.14)] transition hover:bg-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {busy === "create" ? "Creating…" : "Create evidence request"}
              </button>
            </form>
          </section>

          <section className="min-w-0 rounded-[24px] border border-slate-200 bg-white p-5 shadow-[0_18px_50px_rgba(15,23,42,0.05)]">
            <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
              <div>
                <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-teal-700">
                  Governed queue
                </div>
                <h2 className="mt-1 text-lg font-semibold text-slate-950">
                  Evidence requests
                </h2>
                <p className="mt-1 text-xs leading-5 text-slate-800">
                  Sticky headers and compact record composition keep all
                  decision-critical details visible without horizontal scrolling.
                </p>
              </div>

              <div className="grid gap-2 sm:grid-cols-3">
                <input
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Search…"
                  className="rounded-xl border border-slate-300 px-3 py-2.5 text-xs outline-none transition focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100"
                />
                <select
                  value={status}
                  onChange={(event) => setStatus(event.target.value)}
                  className="rounded-xl border border-slate-300 px-3 py-2.5 text-xs outline-none focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100"
                >
                  {STATES.map((state) => (
                    <option key={state} value={state}>
                      {label(state)}
                    </option>
                  ))}
                </select>
                <select
                  value={evidenceClass}
                  onChange={(event) =>
                    setEvidenceClass(
                      event.target.value as IEANEvidenceClass | "ALL",
                    )
                  }
                  className="rounded-xl border border-slate-300 px-3 py-2.5 text-xs outline-none focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100"
                >
                  <option value="ALL">All evidence classes</option>
                  {EVIDENCE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="mt-5 overflow-hidden rounded-2xl border border-slate-200 bg-slate-50/40">
              <div className="max-h-[680px] overflow-y-auto">
                <table className="w-full text-left">
                  <thead className="sticky top-0 z-20 bg-slate-950 text-white">
                    <tr className="text-[10px] font-bold uppercase tracking-[0.13em]">
                      <th className="px-4 py-3">Governed evidence request records</th>
                    </tr>
                  </thead>

                  <tbody>
                    {filtered.map((request) => {
                      const state = String(request.status).toUpperCase();
                      const canInvite =
                        state === "AUTHORIZED" || state === "ISSUED";
                      const canRevoke = !TERMINAL.has(state);
                      const evidence = request.scope.evidence_class;

                      return (
                        <tr key={request.request_id} className="border-b border-slate-200 last:border-0">
                          <td className="p-3">
                            <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
                              <div className="flex flex-col gap-3 border-b border-slate-200 px-4 py-3.5 lg:flex-row lg:items-center lg:justify-between">
                                <div className="min-w-0">
                                  <Link
                                    href={path(workspaceId, request.request_id)}
                                    className="block truncate font-mono text-xs font-semibold text-slate-950 hover:text-indigo-700 hover:underline"
                                    title={request.request_id}
                                  >
                                    {request.request_id}
                                  </Link>
                                  <div className="mt-1 text-xs font-semibold text-slate-800">
                                    Claim #{request.scope.claim_id}
                                  </div>
                                </div>

                                <div className="flex flex-wrap items-center gap-2">
                                  <span
                                    className={`inline-flex rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.1em] ${classTone(
                                      evidence,
                                    )}`}
                                  >
                                    {label(evidence)}
                                  </span>
                                  <IEANStatusBadge value={request.status} compact />
                                </div>
                              </div>

                              <div className="grid gap-3 border-b border-slate-200 bg-slate-50/80 px-4 py-3 md:grid-cols-2 xl:grid-cols-5">
                                <RecordField
                                  label="Participant"
                                  value={request.participant_id}
                                  mono
                                />
                                <RecordField
                                  label="Version"
                                  value={`Version ${request.scope.claim_version}`}
                                />
                                <RecordField
                                  label="Created"
                                  value={dateTime(request.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                                />
                                <RecordField
                                  label="Expiry"
                                  value={dateTime(request.expires_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                                />
                                <RecordField
                                  label="Submissions"
                                  value={`${request.submissions?.length ?? 0}`}
                                  tone="teal"
                                />
                              </div>

                              <div className="flex flex-col gap-3 px-4 py-3.5 lg:flex-row lg:items-center lg:justify-between">
                                <div className="max-w-3xl text-xs font-medium leading-5 text-slate-800">
                                  {request.purpose}
                                </div>

                                <div className="flex shrink-0 flex-wrap justify-end gap-2">
                                  <Link
                                    href={path(workspaceId, request.request_id)}
                                    className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-2 text-[10px] font-semibold text-indigo-900 transition hover:bg-indigo-100"
                                  >
                                    Open
                                  </Link>

                                  {canInvite ? (
                                    <button
                                      type="button"
                                      disabled={busy !== null}
                                      onClick={() =>
                                        void invite(request.request_id)
                                      }
                                      className="rounded-lg bg-slate-950 px-2.5 py-2 text-[10px] font-semibold text-white transition hover:bg-slate-900 disabled:opacity-50"
                                    >
                                      {busy === `invite:${request.request_id}`
                                        ? "…"
                                        : "Invite"}
                                    </button>
                                  ) : null}

                                  {canRevoke ? (
                                    <button
                                      type="button"
                                      disabled={busy !== null}
                                      onClick={() =>
                                        void revoke(request.request_id)
                                      }
                                      className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-2 text-[10px] font-semibold text-rose-900 transition hover:bg-rose-100 disabled:opacity-50"
                                    >
                                      Revoke
                                    </button>
                                  ) : null}
                                </div>
                              </div>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>

                {loading ? (
                  <div className="border-t border-slate-100 px-4 py-12 text-center text-sm font-medium text-slate-800">
                    Loading request queue…
                  </div>
                ) : null}

                {!loading && !filtered.length ? (
                  <div className="border-t border-slate-100 px-4 py-12 text-center">
                    <div className="text-sm font-semibold text-slate-800">
                      No requests match the current filters
                    </div>
                    <div className="mt-1 text-xs font-medium text-slate-800">
                      Adjust the search, state or evidence-class filters.
                    </div>
                  </div>
                ) : null}
              </div>
            </div>
          </section>
        </div>
      </IEANControlShell>
    </>
  );
}

function RecordField({
  label: fieldLabel,
  value,
  mono = false,
  tone = "slate",
}: {
  label: string;
  value: string;
  mono?: boolean;
  tone?: "slate" | "teal";
}) {
  return (
    <div>
      <div className="text-[10px] font-bold uppercase tracking-[0.11em] text-slate-800">
        {fieldLabel}
      </div>
      <div
        className={`mt-1.5 break-words text-xs font-semibold ${
          mono ? "font-mono text-[10px]" : ""
        } ${tone === "teal" ? "text-teal-800" : "text-slate-900"}`}
      >
        {value}
      </div>
    </div>
  );
}

function Input({
  label: fieldLabel,
  value,
  onChange,
  type = "text",
  required = false,
  min,
  max,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: string;
  required?: boolean;
  min?: number;
  max?: number;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.14em] text-slate-800">
        {fieldLabel}
        {required ? " *" : ""}
      </span>
      <input
        required={required}
        type={type}
        min={min}
        max={max}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm outline-none transition focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100"
      />
    </label>
  );
}

function TextArea({
  label: fieldLabel,
  value,
  onChange,
  rows,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  rows: number;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.14em] text-slate-800">
        {fieldLabel}
      </span>
      <textarea
        rows={rows}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="w-full resize-y rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm outline-none transition focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100"
      />
    </label>
  );
}

function FieldSelect({
  label: fieldLabel,
  value,
  options,
  onChange,
  placeholder,
}: {
  label: string;
  value: string;
  options: Array<{
    value: string;
    label: string;
    participantType?: IEANParticipantType;
  }>;
  onChange: (value: string) => void;
  placeholder?: string;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.14em] text-slate-800">
        {fieldLabel}
      </span>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm outline-none transition focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100"
      >
        {placeholder ? <option value="">{placeholder}</option> : null}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function Notice({
  children,
  tone,
}: {
  children: string;
  tone: "error" | "success";
}) {
  return (
    <div
      role="alert"
      className={`mb-4 rounded-2xl border px-4 py-3 text-sm ${
        tone === "error"
          ? "border-rose-200 bg-rose-50 text-rose-800"
          : "border-teal-200 bg-teal-50 text-teal-800"
      }`}
    >
      {children}
    </div>
  );
}


export default function IEANEvidenceRequestsPage() {
  return (
    <EntitlementPageGate
      entitlementKey="feature.administration.iean.access"
      featureLabel="IEAN evidence requests"
    >
      <IEANEvidenceRequestsPageContent />
    </EntitlementPageGate>
  );
}
