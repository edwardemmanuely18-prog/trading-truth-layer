"use client";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import Navbar from "@/components/Navbar";
import { useWorkspaceTime } from "@/components/WorkspaceTimeProvider";
import { formatWorkspaceDateOnly, formatWorkspaceDateTime } from "@/lib/workspace-time";
import {
  api,
  type IEANEvidenceRequest,
  type IEANParticipant,
  type IEANRequestDetail,
  type IEANSubmission,
} from "@/lib/api";
import IEANControlShell from "@/components/administration-v2/IEANControlShell";
import IEANStatusBadge from "@/components/administration-v2/IEANStatusBadge";

const LIFECYCLE = [
  "DRAFT",
  "AUTHORIZED",
  "ISSUED",
  "ACCEPTED",
  "SUBMITTED",
  "PRESERVED",
  "ASSURED",
  "CANONICALIZATION_PENDING",
  "REGISTERED",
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

function dateOnly(value: string | null | undefined, timezone: string, locale: string, dateFormat: string) {
  if (!value) return "—";
  return formatWorkspaceDateOnly(value, timezone, locale, dateFormat);
}

function label(value: string) {
  return value
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function shortId(value: string, length = 16) {
  if (value.length <= length) return value;
  return `${value.slice(0, length)}…`;
}

type IEANSubmissionRuntimeFields = {
  assurance_state?: string | null;
  content_hash?: string | null;
};

function submissionRuntimeFields(submission: IEANSubmission): IEANSubmissionRuntimeFields {
  return submission as unknown as IEANSubmissionRuntimeFields;
}

function submissionAssuranceState(submission: IEANSubmission): string {
  const runtime = submissionRuntimeFields(submission);
  if (runtime.assurance_state) return runtime.assurance_state;
  const assurance = submission.assurance;
  if (assurance && typeof assurance === "object") {
    const value = assurance.status ?? assurance.state;
    if (typeof value === "string") return value;
  }
  return "NOT_AVAILABLE";
}

function submissionContentHash(submission: IEANSubmission): string | null {
  return submissionRuntimeFields(submission).content_hash ?? submission.raw_payload_hash ?? null;
}

function stageTone(
  stage: "active" | "reached" | "future",
) {
  switch (stage) {
    case "active":
      return "border-slate-950 bg-slate-950 text-white";
    case "reached":
      return "border-teal-200 bg-teal-50 text-teal-800";
    default:
      return "border-slate-200 bg-slate-50 text-slate-700";
  }
}

function evidenceTone(value: string) {
  switch (value) {
    case "REVIEW":
      return "border-indigo-200 bg-indigo-50 text-indigo-800";
    case "REFERENCE":
      return "border-teal-200 bg-teal-50 text-teal-800";
    case "COUNTERPARTY_RECORD":
      return "border-amber-200 bg-amber-50 text-amber-800";
    case "EXTERNAL_VALIDATION":
      return "border-violet-200 bg-violet-50 text-violet-800";
    default:
      return "border-slate-200 bg-slate-50 text-slate-700";
  }
}

function IEANRequestDetailPageContent() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const params = useParams<{ workspaceId: string; requestId: string }>();
  const workspaceId = Number(params.workspaceId);
  const requestId = decodeURIComponent(String(params.requestId ?? ""));

  const [request, setRequest] = useState<IEANEvidenceRequest | null>(null);
  const [participant, setParticipant] = useState<IEANParticipant | null>(null);
  const [submissions, setSubmissions] = useState<IEANSubmission[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [inviteUrl, setInviteUrl] = useState<string | null>(null);
  const [reviewOpen, setReviewOpen] = useState<string | null>(null);
  const [decision, setDecision] = useState("ACCEPTED");
  const [note, setNote] = useState("");

  async function refresh() {
    if (
      !Number.isInteger(workspaceId) ||
      workspaceId <= 0 ||
      !requestId
    ) {
      return;
    }

    try {
      setLoading(true);
      setError(null);

      const detail: IEANRequestDetail = await api.getIEANRequest(
        workspaceId,
        requestId,
      );

      setRequest(detail.request);
      setSubmissions(
        Array.isArray(detail.submissions) ? detail.submissions : [],
      );

      try {
        setParticipant(
          await api.getIEANParticipant(
            workspaceId,
            detail.request.participant_id,
          ),
        );
      } catch {
        setParticipant(null);
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to load evidence request detail.",
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, [workspaceId, requestId]);

  async function invite() {
    try {
      setBusy("invite");
      setError(null);
      setMessage(null);

      const row = await api.issueIEANInvitation(
        workspaceId,
        requestId,
        { send_email: true },
      );

      setInviteUrl(row.invitation_url ?? null);
      setMessage(`Invitation ${row.invitation_id} has been issued.`);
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

  async function revoke() {
    if (!window.confirm(`Revoke request ${requestId}?`)) return;

    try {
      setBusy("revoke");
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

  async function recordReview(submissionId: string) {
    try {
      setBusy(`review:${submissionId}`);
      setError(null);
      setMessage(null);

      await api.reviewIEANSubmission(workspaceId, submissionId, {
        decision,
        note: note.trim() || null,
      });

      setReviewOpen(null);
      setNote("");
      setMessage(`Review decision recorded for ${submissionId}.`);
      await refresh();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to record the submission review.",
      );
    } finally {
      setBusy(null);
    }
  }

  const currentState = String(request?.status ?? "").toUpperCase();

  const currentStage = useMemo(
    () => LIFECYCLE.findIndex((state) => state === currentState),
    [currentState],
  );

  const submissionMetrics = useMemo(() => {
    const assured = submissions.filter((submission) =>
      ["PASSED", "ASSURED", "READY_FOR_CANONICALIZATION", "CANONICALIZED", "REGISTERED"].includes(
        submissionAssuranceState(submission).toUpperCase(),
      ),
    ).length;

    const registered = submissions.filter((submission) =>
      Boolean(submission.canonical_evidence_id),
    ).length;

    const pendingCanonicalization = submissions.filter((submission) =>
      ["PENDING", "CANONICALIZATION_PENDING", "PENDING_UEA"].includes(
        String(submission.canonicalization_state ?? "").toUpperCase(),
      ),
    ).length;

    return { assured, registered, pendingCanonicalization };
  }, [submissions]);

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
        title={
          request ? `Evidence Request ${shortId(request.request_id)}` : "Evidence Request"
        }
        subtitle="Inspect the governed request, participant state, lifecycle progression and canonicalization boundary without conflating IEAN administration with Registry verification."
      >
        {error ? <Notice tone="error">{error}</Notice> : null}
        {message ? <Notice tone="success">{message}</Notice> : null}

        <section className="mb-6 grid gap-4 xl:grid-cols-[1.35fr_0.65fr]">
          <div className="rounded-[24px] border border-slate-200 bg-white p-5 shadow-[0_18px_50px_rgba(15,23,42,0.05)]">
            <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-indigo-600">
              System boundary
            </div>

            <div className="mt-3 grid gap-3 md:grid-cols-3">
              <Boundary
                label="IEAN state"
                value={currentState ? label(currentState) : "Loading"}
                tone="navy"
              />
              <Boundary
                label="UEA boundary"
                value={
                  submissionMetrics.pendingCanonicalization > 0
                    ? "Pending"
                    : "No pending handoff"
                }
                tone="indigo"
              />
              <Boundary
                label="Registry linkage"
                value={`${submissionMetrics.registered}/${submissions.length || 0} linked`}
                tone="teal"
              />
            </div>
          </div>

          <div className="rounded-[24px] border border-slate-900 bg-slate-950 p-5 text-white shadow-[0_18px_50px_rgba(15,23,42,0.16)]">
            <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-700">
              Submission assurance
            </div>
            <div className="mt-2 text-3xl font-semibold tracking-[-0.03em]">
              {submissionMetrics.assured}
            </div>
            <div className="mt-1 text-xs leading-5 text-slate-300">
              submission(s) currently assessed as assurance-ready or beyond
            </div>
          </div>
        </section>

        {inviteUrl ? (
          <section className="mb-6 rounded-[22px] border border-indigo-200 bg-indigo-50/70 p-5">
            <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-indigo-700">
              Invitation material
            </div>
            <h2 className="mt-1 text-lg font-semibold text-slate-950">
              Secure external invitation
            </h2>
            <p className="mt-1 text-xs leading-5 text-slate-700">
              This link is scoped to one request. Share it only through an
              approved institutional communication channel.
            </p>

            <div className="mt-4 flex flex-col gap-2 lg:flex-row">
              <code className="min-w-0 flex-1 overflow-hidden text-ellipsis whitespace-nowrap rounded-xl border border-indigo-100 bg-white px-3 py-2.5 text-xs text-slate-700">
                {inviteUrl}
              </code>

              <button
                type="button"
                onClick={() => void navigator.clipboard?.writeText(inviteUrl)}
                className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-xs font-semibold text-slate-700 hover:border-indigo-300 hover:bg-indigo-50"
              >
                Copy
              </button>

              <Link
                href={inviteUrl}
                target="_blank"
                rel="noreferrer"
                className="rounded-xl bg-slate-950 px-4 py-2.5 text-center text-xs font-semibold text-white hover:bg-slate-900"
              >
                Open portal
              </Link>
            </div>
          </section>
        ) : null}

        {loading && !request ? (
          <div className="rounded-[22px] border border-slate-200 bg-white p-12 text-center text-sm text-slate-700">
            Loading request detail…
          </div>
        ) : null}

        {request ? (
          <>
            <section className="rounded-[24px] border border-slate-200 bg-white p-5 shadow-[0_18px_50px_rgba(15,23,42,0.05)]">
              <div className="flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <IEANStatusBadge value={request.status} />
                    <span
                      className={`rounded-full border px-2.5 py-1.5 text-[10px] font-bold uppercase tracking-[0.11em] ${evidenceTone(
                        request.scope.evidence_class,
                      )}`}
                    >
                      {label(request.scope.evidence_class)}
                    </span>
                  </div>

                  <h2 className="mt-3 text-xl font-semibold tracking-[-0.02em] text-slate-950">
                    Claim #{request.scope.claim_id}
                  </h2>

                  <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-700">
                    {request.purpose}
                  </p>
                </div>

                <div className="flex shrink-0 flex-wrap gap-2">
                  {["AUTHORIZED", "ISSUED"].includes(currentState) ? (
                    <button
                      type="button"
                      disabled={busy !== null}
                      onClick={() => void invite()}
                      className="rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-slate-900 disabled:opacity-50"
                    >
                      {busy === "invite"
                        ? "Issuing…"
                        : "Issue invitation"}
                    </button>
                  ) : null}

                  {!TERMINAL.has(currentState) ? (
                    <button
                      type="button"
                      disabled={busy !== null}
                      onClick={() => void revoke()}
                      className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800 transition hover:bg-rose-100 disabled:opacity-50"
                    >
                      {busy === "revoke" ? "Revoking…" : "Revoke request"}
                    </button>
                  ) : null}
                </div>
              </div>

              <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <Info
                  label="Request ID"
                  value={request.request_id}
                  mono
                />
                <Info
                  label="Participant ID"
                  value={request.participant_id}
                  mono
                />
                <Info
                  label="Created"
                  value={dateTime(request.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                />
                <Info
                  label="Expires"
                  value={dateTime(request.expires_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                />
              </div>

              <div className="mt-6 border-t border-slate-200 pt-5">
                <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-indigo-600">
                  Request lifecycle
                </div>

                <div className="mt-4 grid gap-2 sm:grid-cols-3 lg:grid-cols-5 xl:grid-cols-9">
                  {LIFECYCLE.map((state, index) => {
                    const active = state === currentState;
                    const reached =
                      currentStage >= 0 && index <= currentStage;
                    const tone = active
                      ? "active"
                      : reached
                        ? "reached"
                        : "future";

                    return (
                      <div
                        key={state}
                        className={`rounded-xl border px-2.5 py-2.5 ${stageTone(
                          tone,
                        )}`}
                      >
                        <div className="text-[10px] font-bold uppercase tracking-[0.09em]">
                          {label(state)}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </section>

            <div className="mt-6 grid gap-6 xl:grid-cols-[0.75fr_1.25fr]">
              <section className="rounded-[24px] border border-slate-200 bg-white p-5 shadow-[0_18px_50px_rgba(15,23,42,0.05)]">
                <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-teal-700">
                  External participant
                </div>
                <h3 className="mt-1 text-lg font-semibold text-slate-950">
                  Participation identity
                </h3>

                {participant ? (
                  <div className="mt-4 space-y-3">
                    <Info label="Name" value={participant.name} />
                    <Info
                      label="Organization"
                      value={participant.organization || "—"}
                    />
                    <Info
                      label="Email"
                      value={participant.email}
                    />
                    <div className="grid gap-3 sm:grid-cols-2">
                      <Info
                        label="Type"
                        value={label(participant.participant_type)}
                      />
                      <Info
                        label="Status"
                        value={label(participant.status)}
                      />
                    </div>

                    <div className="rounded-2xl border border-teal-100 bg-teal-50/60 p-4">
                      <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-teal-800">
                        Identity assurance
                      </div>
                      <div className="mt-2 text-sm font-semibold text-slate-950">
                        {label(participant.identity_assurance_state)}
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="mt-4 rounded-xl border border-dashed border-slate-200 p-4 text-sm text-slate-700">
                    Participant metadata is unavailable from the current
                    registry response.
                  </div>
                )}
              </section>

              <section className="rounded-[24px] border border-slate-200 bg-white p-5 shadow-[0_18px_50px_rgba(15,23,42,0.05)]">
                <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-indigo-600">
                  Evidence contract
                </div>
                <h3 className="mt-1 text-lg font-semibold text-slate-950">
                  Bound request scope
                </h3>

                <div className="mt-4 grid gap-3 md:grid-cols-2">
                  <Info
                    label="Evidence class"
                    value={label(request.scope.evidence_class)}
                  />
                  <Info
                    label="Subject reference"
                    value={request.scope.subject_reference || "—"}
                  />
                  <Info
                    label="Period start"
                    value={dateOnly(request.scope.period_start, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                  />
                  <Info
                    label="Period end"
                    value={dateOnly(request.scope.period_end, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                  />
                </div>

                <div className="mt-4 rounded-2xl border border-teal-100 bg-teal-50/50 p-4">
                  <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-teal-800">
                    Scope authority
                  </div>
                  <div className="mt-2 text-sm font-semibold text-slate-950">
                    TTL-generated request envelope
                  </div>
                  <p className="mt-1 text-xs leading-5 text-teal-950/70">
                    The request scope is derived from the governed workspace,
                    claim, version, participant, evidence class and period.
                    Operators do not author canonical scope JSON.
                  </p>
                </div>

                {request.scope.metadata &&
                Object.keys(request.scope.metadata).length > 0 ? (
                  <details className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4">
                    <summary className="cursor-pointer text-[10px] font-bold uppercase tracking-[0.1em] text-slate-800">
                      View system metadata
                    </summary>
                    <pre className="mt-3 max-h-64 overflow-auto rounded-2xl bg-slate-950 p-4 text-xs leading-5 text-slate-200">
                      {JSON.stringify(request.scope.metadata, null, 2)}
                    </pre>
                  </details>
                ) : (
                  <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4">
                    <div className="text-[10px] font-bold uppercase tracking-[0.1em] text-slate-800">
                      System metadata
                    </div>
                    <div className="mt-1 text-xs font-semibold text-slate-900">
                      No metadata snapshot is stored on this request.
                    </div>
                    <div className="mt-1 text-xs leading-5 text-slate-700">
                      The governed scope fields above remain authoritative.
                      New requests use the TTL-generated scope envelope.
                    </div>
                  </div>
                )}

                {request.instructions ? (
                  <div className="mt-4 rounded-2xl border border-amber-100 bg-amber-50 p-4 text-xs leading-5 text-amber-950">
                    <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-amber-700">
                      Participant instructions
                    </div>
                    <div className="mt-1">{request.instructions}</div>
                  </div>
                ) : null}
              </section>
            </div>

            <section className="mt-6 rounded-[24px] border border-slate-200 bg-white p-5 shadow-[0_18px_50px_rgba(15,23,42,0.05)]">
              <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
                <div>
                  <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-violet-700">
                    Submission ledger
                  </div>
                  <h3 className="mt-1 text-lg font-semibold text-slate-950">
                    External evidence submissions
                  </h3>
                </div>

                <span className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-700">
                  {submissions.length} recorded
                </span>
              </div>

              <div className="mt-5 overflow-hidden rounded-2xl border border-slate-200 bg-slate-50/40">
                <div className="max-h-[700px] overflow-y-auto">
                  <table className="w-full text-left">
                    <thead className="sticky top-0 z-20 bg-slate-950 text-white">
                      <tr className="text-[10px] font-bold uppercase tracking-[0.13em]">
                        <th className="px-4 py-3">Submission records</th>
                      </tr>
                    </thead>
                    <tbody>
                      {submissions.map((submission) => {
                        const assuranceStatus = submissionAssuranceState(submission);
                        const canonicalizationState =
                          submission.canonicalization_state || "NOT_REPORTED";
                        const contentHash = submissionContentHash(submission);

                        return (
                          <tr
                            key={submission.submission_id}
                            className="border-b border-slate-200 last:border-0"
                          >
                            <td className="p-3">
                              <article className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
                                <div className="flex flex-col gap-4 border-b border-slate-200 px-4 py-3.5 lg:flex-row lg:items-start lg:justify-between">
                                  <div className="min-w-0">
                                    <div className="flex flex-wrap items-center gap-2">
                                      <IEANStatusBadge
                                        value={submission.status}
                                        compact
                                      />
                                      <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-700">
                                        Assurance: {label(assuranceStatus)}
                                      </span>
                                      <span className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.1em] text-indigo-800">
                                        Canonicalization: {label(canonicalizationState)}
                                      </span>
                                    </div>

                                    <div className="mt-3 truncate font-mono text-xs font-semibold text-slate-950">
                                      {submission.submission_id}
                                    </div>

                                    <div className="mt-1 text-xs font-medium text-slate-700">
                                      Submitted {dateTime(submission.submitted_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)} · Participant {submission.participant_id}
                                    </div>
                                  </div>

                                  <button
                                    type="button"
                                    onClick={() =>
                                      setReviewOpen(
                                        reviewOpen === submission.submission_id
                                          ? null
                                          : submission.submission_id,
                                      )
                                    }
                                    className="shrink-0 rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-[10px] font-semibold text-slate-800 transition hover:border-violet-300 hover:bg-violet-50"
                                  >
                                    {reviewOpen === submission.submission_id
                                      ? "Close review"
                                      : "Record review"}
                                  </button>
                                </div>

                                <div className="grid gap-3 border-b border-slate-200 bg-slate-50/80 px-4 py-3 md:grid-cols-3">
                                  <Info
                                    label="Evidence class"
                                    value={request.scope.evidence_class}
                                  />
                                  <Info
                                    label="Content hash"
                                    value={contentHash || "—"}
                                    mono
                                  />
                                  <Info
                                    label="Canonical evidence ID"
                                    value={
                                      submission.canonical_evidence_id ||
                                      "Pending UEA / Registry"
                                    }
                                    mono
                                  />
                                </div>

                                <div className="grid gap-3 px-4 py-3 md:grid-cols-2">
                                  <Info
                                    label="UEA boundary"
                                    value={
                                      canonicalizationState === "PENDING" ||
                                      canonicalizationState === "CANONICALIZATION_PENDING"
                                        ? "Canonicalization pending"
                                        : "No pending handoff"
                                    }
                                  />
                                  <Info
                                    label="Registry linkage"
                                    value={
                                      submission.canonical_evidence_id
                                        ? "Canonical evidence linked"
                                        : "Awaiting canonical evidence"
                                    }
                                  />
                                </div>

                                {reviewOpen === submission.submission_id ? (
                                  <div className="border-t border-violet-100 bg-violet-50/40 p-4">
                                    <div className="grid gap-3 lg:grid-cols-[220px_1fr_auto] lg:items-end">
                                      <label>
                                        <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-700">
                                          Decision
                                        </span>
                                        <select
                                          value={decision}
                                          onChange={(event) =>
                                            setDecision(event.target.value)
                                          }
                                          className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs font-medium text-slate-800 outline-none focus:border-violet-500 focus:ring-4 focus:ring-violet-100"
                                        >
                                          <option value="ACCEPTED">Accepted</option>
                                          <option value="REJECTED">Rejected</option>
                                          <option value="REQUIRES_REVIEW">
                                            Requires review
                                          </option>
                                        </select>
                                      </label>

                                      <label>
                                        <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-700">
                                          Review note
                                        </span>
                                        <textarea
                                          rows={2}
                                          value={note}
                                          onChange={(event) =>
                                            setNote(event.target.value)
                                          }
                                          placeholder="Record the governance rationale for the submission decision."
                                          className="w-full resize-y rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs font-medium text-slate-800 outline-none focus:border-violet-500 focus:ring-4 focus:ring-violet-100"
                                        />
                                      </label>

                                      <button
                                        type="button"
                                        disabled={
                                          busy !== null &&
                                          busy !==
                                            `review:${submission.submission_id}`
                                        }
                                        onClick={() =>
                                          void recordReview(
                                            submission.submission_id,
                                          )
                                        }
                                        className="rounded-xl bg-violet-700 px-4 py-2.5 text-xs font-semibold text-white hover:bg-violet-800 disabled:opacity-50"
                                      >
                                        {busy ===
                                        `review:${submission.submission_id}`
                                          ? "Saving…"
                                          : "Save review"}
                                      </button>
                                    </div>
                                  </div>
                                ) : null}
                              </article>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>

              {!submissions.length ? (
                <div className="mt-5 rounded-2xl border border-dashed border-slate-200 bg-slate-50 p-10 text-center">
                  <div className="text-sm font-semibold text-slate-700">
                    No external submissions recorded
                  </div>
                  <div className="mt-1 text-xs text-slate-700">
                    The request is still waiting for the next governed
                    transition.
                  </div>
                </div>
              ) : null}
            </section>
          </>
        ) : null}
      </IEANControlShell>
    </>
  );
}

function Boundary({
  label: fieldLabel,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone: "navy" | "indigo" | "teal";
}) {
  const toneClass =
    tone === "navy"
      ? "border-slate-200 bg-slate-50"
      : tone === "indigo"
        ? "border-indigo-100 bg-indigo-50/60"
        : "border-teal-100 bg-teal-50/60";

  return (
    <div className={`rounded-2xl border p-4 ${toneClass}`}>
      <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-900">
        {fieldLabel}
      </div>
      <div className="mt-2 text-sm font-semibold text-slate-950">
        {value}
      </div>
    </div>
  );
}

function Info({
  label: fieldLabel,
  value,
  mono = false,
}: {
  label: string;
  value: string | number;
  mono?: boolean;
}) {
  return (
    <div className="min-w-0 rounded-xl border border-slate-100 bg-slate-50/70 px-3.5 py-3">
      <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-900">
        {fieldLabel}
      </div>
      <div
        className={`mt-1.5 break-words text-sm font-semibold text-slate-950 ${
          mono ? "font-mono text-[11px]" : ""
        }`}
      >
        {value}
      </div>
    </div>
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


export default function IEANRequestDetailPage() {
  return (
    <EntitlementPageGate
      entitlementKey="feature.administration.iean.access"
      featureLabel="IEAN evidence request detail"
    >
      <IEANRequestDetailPageContent />
    </EntitlementPageGate>
  );
}
