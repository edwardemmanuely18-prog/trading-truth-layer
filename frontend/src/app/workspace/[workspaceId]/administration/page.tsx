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
import WorkspaceAccessNotice from "@/components/WorkspaceAccessNotice";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import { resolveWorkspaceAccessError, type WorkspaceAccessError } from "@/lib/workspace-access-messaging";

const PARTICIPANT_OPTIONS: Array<{ value: IEANParticipantType; label: string }> = [
  { value: "REVIEWER", label: "External Reviewer" },
  { value: "REFERENCE_PROVIDER", label: "Reference Provider" },
  { value: "COUNTERPARTY_REPRESENTATIVE", label: "Counterparty Representative" },
  { value: "EXTERNAL_VALIDATOR", label: "External Validator" },
];

const EVIDENCE_OPTIONS: Array<{ value: IEANEvidenceClass; label: string }> = [
  { value: "REVIEW", label: "Review" },
  { value: "REFERENCE", label: "Reference" },
  { value: "COUNTERPARTY_RECORD", label: "Counterparty Record" },
  { value: "EXTERNAL_VALIDATION", label: "External Validation" },
];

const PARTICIPANT_FOR_EVIDENCE: Record<IEANEvidenceClass, IEANParticipantType> = {
  REVIEW: "REVIEWER",
  REFERENCE: "REFERENCE_PROVIDER",
  COUNTERPARTY_RECORD: "COUNTERPARTY_REPRESENTATIVE",
  EXTERNAL_VALIDATION: "EXTERNAL_VALIDATOR",
};

const TERMINAL_REQUESTS = new Set([
  "REVOKED",
  "EXPIRED",
  "CANCELLED",
  "REGISTERED",
  "FAILED",
  "DECLINED",
]);

const INITIAL_PARTICIPANT_FORM = {
  participant_type: "REVIEWER" as IEANParticipantType,
  display_name: "",
  organization_name: "",
  email: "",
};

const INITIAL_REQUEST_FORM = {
  participant_id: "",
  claim_id: "",
  claim_version: "1",
  evidence_class: "REVIEW" as IEANEvidenceClass,
  purpose: "",
  instructions: "",
  period_start: "",
  period_end: "",
  expires_in_days: "7",
};

const WORKSPACE_DATE_TIME_OPTIONS: Intl.DateTimeFormatOptions = {
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  timeZoneName: "short",
};

function dateTime(value: string | null | undefined, timezone: string, locale: string, dateFormat: string) {
  if (!value) return "—";
  return formatWorkspaceDateTime(value, timezone, WORKSPACE_DATE_TIME_OPTIONS, locale, dateFormat);
}

function timeOfDay(value: number | null, timezone: string, locale: string, dateFormat: string) {
  if (value === null) return "Not refreshed";
  return `Updated ${formatWorkspaceDateTime(new Date(value), timezone, WORKSPACE_DATE_TIME_OPTIONS, locale, dateFormat)}`;
}

function evidenceLabel(value: string) {
  return value
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function administrationPath(workspaceId: number, child = "") {
  return `/workspace/${workspaceId}/administration${child}`;
}

function AdministrationIEANControlCenterContent() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  const [participants, setParticipants] = useState<IEANParticipant[]>([]);
  const [requests, setRequests] = useState<IEANEvidenceRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [requestFailures, setRequestFailures] = useState<Array<{ area: string; error: unknown; fallback: string }>>([]);
  const [accessFailure, setAccessFailure] = useState<WorkspaceAccessError | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [inviteUrl, setInviteUrl] = useState<string | null>(null);
  const [participantForm, setParticipantForm] = useState(INITIAL_PARTICIPANT_FORM);
  const [requestForm, setRequestForm] = useState(INITIAL_REQUEST_FORM);
  const [manualRefreshing, setManualRefreshing] = useState(false);
  const [lastRefreshedAt, setLastRefreshedAt] = useState<number | null>(null);

  const eligibleParticipants = useMemo(() => {
    const expected = PARTICIPANT_FOR_EVIDENCE[requestForm.evidence_class];
    return participants
      .filter((participant) => participant.status === "ACTIVE" && participant.participant_type === expected)
      .sort((left, right) => left.name.localeCompare(right.name));
  }, [participants, requestForm.evidence_class]);

  const metrics = useMemo(() => {
    const normalized = requests.map((request) => String(request.status).toUpperCase());
    const openRequests = normalized.filter((status) => !TERMINAL_REQUESTS.has(status)).length;
    const submissions = requests.reduce((total, request) => total + (request.submissions?.length ?? 0), 0);
    const registryLinked = requests.reduce(
      (total, request) =>
        total +
        (request.submissions ?? []).filter(
          (submission) => Boolean(submission.canonical_evidence_id) || String(submission.canonicalization_state).toUpperCase() === "REGISTERED",
        ).length,
      0,
    );
    const awaitingAction = normalized.filter((status) =>
      ["AUTHORIZED", "ISSUED", "ACCEPTED", "SUBMITTED", "PRESERVED", "ASSURED", "CANONICALIZATION_PENDING"].includes(status),
    ).length;

    return { openRequests, submissions, registryLinked, awaitingAction };
  }, [requests]);

  function applyFailure(failure: unknown, fallback: string) {
    const access = resolveWorkspaceAccessError(failure);
    setAccessFailure(access);
    setError(null);
    setRequestFailures(access ? [] : [{ area: "IEAN control center", error: failure, fallback }]);
  }

  async function refresh(): Promise<boolean> {
    if (!Number.isInteger(workspaceId) || workspaceId <= 0) return false;

    try {
      setLoading(true);
      setError(null);
      setRequestFailures([]);
      setAccessFailure(null);
      const [participantResult, requestResult] = await Promise.allSettled([
        api.listIEANParticipants(workspaceId),
        api.listIEANRequests(workspaceId),
      ]);
      const failures: Array<{ area: string; error: unknown; fallback: string }> = [];
      const accessFailures: WorkspaceAccessError[] = [];
      let participantRows: IEANParticipant[] | null = null;

      if (participantResult.status === "fulfilled") {
        participantRows = participantResult.value;
        setParticipants(participantRows);
      } else {
        const access = resolveWorkspaceAccessError(participantResult.reason);
        if (access) accessFailures.push(access);
        else failures.push({ area: "External participants", error: participantResult.reason, fallback: "Participant information could not be loaded." });
      }

      if (requestResult.status === "fulfilled") {
        setRequests(requestResult.value);
      } else {
        const access = resolveWorkspaceAccessError(requestResult.reason);
        if (access) accessFailures.push(access);
        else failures.push({ area: "Evidence requests", error: requestResult.reason, fallback: "Evidence requests could not be loaded." });
      }

      if (participantRows !== null) {
        const loadedParticipants = participantRows;
        setRequestForm((current) => {
          const expected = PARTICIPANT_FOR_EVIDENCE[current.evidence_class];
          const currentValid = loadedParticipants.some(
            (participant) =>
              participant.participant_id === current.participant_id &&
              participant.status === "ACTIVE" &&
              participant.participant_type === expected,
          );
          if (currentValid) return current;
          return {
            ...current,
            participant_id:
              loadedParticipants.find(
                (participant) =>
                  participant.status === "ACTIVE" &&
                  participant.participant_type === expected,
              )?.participant_id ?? "",
          };
        });
      }

      setAccessFailure(accessFailures[0] ?? null);
      setRequestFailures(failures);
      return failures.length === 0 && accessFailures.length === 0;
    } catch (err) {
      applyFailure(err, "Unable to load IEAN control state.");
      return false;
    } finally {
      setLoading(false);
      setLastRefreshedAt(Date.now());
    }
  }

  async function manualRefresh() {
    if (manualRefreshing) return;
    try {
      setManualRefreshing(true);
      setMessage(null);
      const refreshed = await refresh();
      if (refreshed) setMessage("IEAN control state refreshed.");
    } finally {
      setManualRefreshing(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, [workspaceId]);

  async function createParticipant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const displayName = participantForm.display_name.trim();
    const email = participantForm.email.trim();

    if (!displayName) return setError("Participant name is required.");
    if (!email) return setError("Participant email is required.");

    try {
      setSaving("participant");
      setError(null);
      setRequestFailures([]);
      setAccessFailure(null);
      setMessage(null);
      const row = await api.createIEANParticipant(workspaceId, {
        participant_type: participantForm.participant_type,
        display_name: displayName,
        organization_name: participantForm.organization_name.trim() || null,
        email,
      });
      setMessage(`Participant ${row.name} has been registered.`);
      setParticipantForm({ ...INITIAL_PARTICIPANT_FORM });
      setRequestForm((current) => ({ ...current, participant_id: row.participant_id }));
      await refresh();
    } catch (err) {
      applyFailure(err, "Unable to register the external participant.");
    } finally {
      setSaving(null);
    }
  }

  async function createRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const claimId = Number(requestForm.claim_id);
    const claimVersion = Number(requestForm.claim_version);
    const expiresInDays = Number(requestForm.expires_in_days);

    if (!Number.isInteger(claimId) || claimId <= 0) return setError("Claim ID must be a positive integer.");
    if (!Number.isInteger(claimVersion) || claimVersion <= 0) return setError("Claim version must be a positive integer.");
    if (!requestForm.participant_id) return setError("Select an active participant for this evidence class.");
    if (!requestForm.purpose.trim()) return setError("Request purpose is required.");
    if (!Number.isInteger(expiresInDays) || expiresInDays < 1 || expiresInDays > 30) {
      return setError("Expiration must be between 1 and 30 days.");
    }

    try {
      setSaving("request");
      setError(null);
      setRequestFailures([]);
      setAccessFailure(null);
      setMessage(null);
      const row = await api.createIEANRequest(workspaceId, {
        participant_id: requestForm.participant_id,
        claim_id: claimId,
        claim_version: claimVersion,
        evidence_class: requestForm.evidence_class,
        purpose: requestForm.purpose.trim(),
        instructions: requestForm.instructions.trim() || null,
        period_start: requestForm.period_start ? `${requestForm.period_start}T00:00:00Z` : null,
        period_end: requestForm.period_end ? `${requestForm.period_end}T23:59:59Z` : null,
        expires_in_days: expiresInDays,
      });
      setMessage(`Request ${row.request_id} has been created.`);
      setRequestForm((current) => ({
        ...current,
        purpose: "",
        instructions: "",
        period_start: "",
        period_end: "",
      }));
      await refresh();
    } catch (err) {
      applyFailure(err, "Unable to create the evidence request.");
    } finally {
      setSaving(null);
    }
  }

  async function invite(requestId: string) {
    try {
      setSaving(`invite:${requestId}`);
      setError(null);
      setRequestFailures([]);
      setAccessFailure(null);
      setMessage(null);
      const result = await api.issueIEANInvitation(workspaceId, requestId, { send_email: true });
      setInviteUrl(result.invitation_url ?? null);
      setMessage(`Invitation ${result.invitation_id} has been issued.`);
      await refresh();
    } catch (err) {
      applyFailure(err, "Unable to issue the external invitation.");
    } finally {
      setSaving(null);
    }
  }

  async function revoke(requestId: string) {
    if (!window.confirm(`Revoke IEAN request ${requestId}? Active invitations for this request will also be revoked.`)) return;
    try {
      setSaving(`revoke:${requestId}`);
      setError(null);
      setRequestFailures([]);
      setAccessFailure(null);
      setMessage(null);
      await api.revokeIEANRequest(workspaceId, requestId);
      setMessage(`Request ${requestId} has been revoked.`);
      await refresh();
    } catch (err) {
      applyFailure(err, "Unable to revoke the evidence request.");
    } finally {
      setSaving(null);
    }
  }

  if (!Number.isInteger(workspaceId) || workspaceId <= 0) {
    return <div className="p-6 text-sm text-rose-700">A valid workspace identifier is required.</div>;
  }

  return (
    <>
      <Navbar workspaceId={workspaceId} />
      <IEANControlShell
        workspaceId={workspaceId}
      title="Institutional Evidence Attestation Network"
      subtitle="Govern external evidence participation without creating workspace memberships. IEAN controls acquisition and participation; UEA canonicalizes; the Evidence Registry owns canonical evidence."
    >
      {accessFailure ? <div className="mb-4"><WorkspaceAccessNotice failure={accessFailure} title="IEAN access is restricted" compact /></div> : null}
      {requestFailures.map((failure, index) => (
        <div key={`${failure.area}:${index}`} className="mb-4">
          <WorkspaceRequestFailureNotice
            error={failure.error}
            areaLabel={failure.area}
            fallbackMessage={failure.fallback}
            onRetry={() => void manualRefresh()}
          />
        </div>
      ))}
      {error ? <Notice tone="error">{error}</Notice> : null}
      {message ? <Notice tone="success">{message}</Notice> : null}

      <section className="mb-6 grid gap-4 lg:grid-cols-[1.45fr_0.55fr]">
        <div className="rounded-[24px] border border-slate-200 bg-white p-5 shadow-[0_14px_40px_rgba(15,23,42,0.05)]">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-700">
              Acquisition boundary
            </span>
            <span className="rounded-full border border-blue-200 bg-blue-50 px-2.5 py-1 text-[11px] font-bold uppercase tracking-[0.16em] text-blue-800">
              IEAN
            </span>
          </div>
          <h2 className="mt-3 text-lg font-semibold tracking-[-0.01em]">Governed external evidence participation</h2>
          <p className="mt-1 max-w-4xl text-[13px] leading-6 text-slate-800">
            IEAN controls who may participate, what evidence is requested and when the request expires.
            UEA remains the canonicalization boundary; the Evidence Registry remains the canonical evidence boundary.
          </p>
          <div className="mt-3 inline-flex items-center rounded-full border border-slate-300 bg-slate-50 px-3 py-1.5 text-[11px] font-semibold text-slate-800">
            Canonical system timestamps are displayed in UTC.
          </div>
        </div>
        <div className="rounded-[24px] border border-slate-200 bg-slate-950 p-5 text-white shadow-[0_18px_42px_rgba(15,23,42,0.14)]">
          <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-200">Operating posture</div>
          <div className="mt-2 text-xl font-semibold">{metrics.awaitingAction}</div>
          <div className="mt-1 text-xs leading-6 text-slate-100">requests currently requiring an operational transition</div>
        </div>
      </section>

      {inviteUrl ? (
        <section className="mb-6 rounded-2xl border border-blue-200 bg-blue-50/70 p-5">
          <div className="text-[11px] font-bold uppercase tracking-[0.16em] text-blue-800">Invitation material</div>
          <div className="mt-2 text-sm font-semibold">Scoped participant invitation</div>
          <p className="mt-1 text-[13px] leading-6 text-blue-950">Use the link only for the intended evidence request and external participant.</p>
          <div className="mt-3 flex flex-col gap-2 md:flex-row">
            <code className="min-w-0 flex-1 overflow-x-auto rounded-xl border border-blue-100 bg-white px-3 py-2.5 text-xs">{inviteUrl}</code>
            <button type="button" onClick={() => void navigator.clipboard?.writeText(inviteUrl)} className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-xs font-semibold">Copy</button>
            <Link href={inviteUrl} target="_blank" rel="noreferrer" className="rounded-xl bg-slate-950 px-4 py-2.5 text-center text-xs font-semibold text-white">Open portal</Link>
          </div>
        </section>
      ) : null}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <IEANMetricCard label="Participants" value={participants.length} descriptor="Registered external actors" />
        <IEANMetricCard label="Open requests" value={metrics.openRequests} descriptor="Non-terminal IEAN requests" />
        <IEANMetricCard label="Submissions" value={metrics.submissions} descriptor="Recorded external submissions" />
        <IEANMetricCard label="Registry-linked" value={metrics.registryLinked} descriptor="Submissions with canonical identity" />
      </div>

      <section className="mt-6 rounded-[24px] border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <div className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-800">Participant register</div>
            <h2 className="mt-1 text-lg font-semibold">External participants</h2>
            <p className="mt-1 max-w-3xl text-[13px] leading-6 text-slate-800">Identity, participant type and operational status are held separately from internal membership and from evidence assurance.</p>
          </div>
          <Link href={administrationPath(workspaceId, "/participants")} className="rounded-xl border border-slate-300 px-3.5 py-2.5 text-[11px] font-semibold hover:bg-slate-50">Open registry</Link>
        </div>
        <div className="mt-5 max-h-[360px] overflow-auto rounded-2xl border border-slate-200">
          <table className="min-w-[860px] w-full table-fixed text-left">
            <colgroup>
              <col className="w-[28%]" />
              <col className="w-[18%]" />
              <col className="w-[24%]" />
              <col className="w-[18%]" />
              <col className="w-[12%]" />
            </colgroup>
            <thead className="sticky top-0 z-10 bg-slate-950">
              <tr className="border-b border-slate-800 text-[11px] font-bold uppercase tracking-[0.12em] text-white">
                <th className="px-3 py-3">Participant</th><th className="px-3 py-3">Type</th><th className="px-3 py-3">Organization</th><th className="px-3 py-3">Assurance</th><th className="px-3 py-3">Status</th>
              </tr>
            </thead>
            <tbody>
              {participants.slice(0, 8).map((participant) => (
                <tr key={participant.participant_id} className="border-b border-slate-100 align-top last:border-0">
                  <td className="px-3 py-4"><div className="text-[14px] font-semibold text-slate-950">{participant.name}</div><div className="mt-1 text-xs font-medium text-slate-700">{participant.email}</div></td>
                  <td className="px-3 py-4 text-[13px] font-medium text-slate-800">{evidenceLabel(participant.participant_type)}</td>
                  <td className="px-3 py-4 text-[13px] font-medium text-slate-800">{participant.organization || "—"}</td>
                  <td className="px-3 py-4"><ReadableStatusBadge value={participant.identity_assurance_state} /></td>
                  <td className="px-3 py-4"><ReadableStatusBadge value={participant.status} /></td>
                </tr>
              ))}
              {!participants.length && !loading ? <tr><td colSpan={5} className="px-4 py-10 text-center text-sm font-medium text-slate-800">No external participants are registered.</td></tr> : null}
            </tbody>
          </table>
        </div>
      </section>

      <div className="mt-6 grid gap-6 xl:grid-cols-[390px_minmax(0,1fr)]">
        <section className="rounded-[24px] border border-slate-200 bg-white p-5 shadow-sm">
          <div className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-800">Participant onboarding</div>
          <h2 className="mt-1 text-lg font-semibold">Register external actor</h2>
          <form onSubmit={createParticipant} className="mt-5 space-y-4">
            <Select label="Participant type" value={participantForm.participant_type} options={PARTICIPANT_OPTIONS} onChange={(value) => setParticipantForm((current) => ({ ...current, participant_type: value as IEANParticipantType }))} />
            <Input label="Name" required placeholder="e.g. Aurum Reviewer" value={participantForm.display_name} onChange={(value) => setParticipantForm((current) => ({ ...current, display_name: value }))} />
            <Input label="Organization" placeholder="e.g. Independent Review Desk" value={participantForm.organization_name} onChange={(value) => setParticipantForm((current) => ({ ...current, organization_name: value }))} />
            <Input label="Email" required type="email" placeholder="e.g. reviewer@example.com" value={participantForm.email} onChange={(value) => setParticipantForm((current) => ({ ...current, email: value }))} />
            <button type="submit" disabled={saving !== null} className="w-full rounded-xl bg-slate-950 px-4 py-3 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50">{saving === "participant" ? "Registering…" : "Register participant"}</button>
          </form>
          <div className="mt-4 rounded-xl border border-blue-100 bg-blue-50/70 px-3.5 py-3 text-xs leading-6 text-blue-950">Participant identity assurance is an administrative state. It does not establish the substantive truth of evidence later submitted.</div>
        </section>

        <section className="rounded-[24px] border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between"><div><div className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-800">Evidence acquisition</div><h2 className="mt-1 text-lg font-semibold">Create governed request</h2></div><Link href={administrationPath(workspaceId, "/evidence-requests")} className="text-[11px] font-semibold text-slate-700 hover:text-slate-950">Open queue →</Link></div>
          <form onSubmit={createRequest} className="mt-5 space-y-4">
            <div className="grid gap-4 sm:grid-cols-3"><Input label="Claim ID" required type="number" min={1} placeholder="e.g. 46" value={requestForm.claim_id} onChange={(value) => setRequestForm((current) => ({ ...current, claim_id: value }))} /><Input label="Claim version" required type="number" min={1} placeholder="e.g. 1" value={requestForm.claim_version} onChange={(value) => setRequestForm((current) => ({ ...current, claim_version: value }))} /><Input label="Expiry (days)" required type="number" min={1} max={30} placeholder="e.g. 7" value={requestForm.expires_in_days} onChange={(value) => setRequestForm((current) => ({ ...current, expires_in_days: value }))} /></div>
            <div className="grid gap-4 sm:grid-cols-2"><Select label="Evidence class" value={requestForm.evidence_class} options={EVIDENCE_OPTIONS} onChange={(value) => { const evidenceClass = value as IEANEvidenceClass; const expected = PARTICIPANT_FOR_EVIDENCE[evidenceClass]; setRequestForm((current) => ({ ...current, evidence_class: evidenceClass, participant_id: participants.find((participant) => participant.status === "ACTIVE" && participant.participant_type === expected)?.participant_id ?? "" })); }} /><Select label="Eligible participant" value={requestForm.participant_id} options={eligibleParticipants.map((participant) => ({ value: participant.participant_id, label: `${participant.name}${participant.organization ? ` · ${participant.organization}` : ""}` }))} placeholder={eligibleParticipants.length ? undefined : "No active participant for this class"} onChange={(value) => setRequestForm((current) => ({ ...current, participant_id: value }))} /></div>
            <Input label="Purpose" required placeholder="e.g. Obtain an independently attributable external review for this claim." value={requestForm.purpose} onChange={(value) => setRequestForm((current) => ({ ...current, purpose: value }))} />
            <TextArea label="Instructions" rows={4} placeholder="Describe the evidence contribution, relevant period, factual basis, and independence requirements." value={requestForm.instructions} onChange={(value) => setRequestForm((current) => ({ ...current, instructions: value }))} />
            <div className="grid gap-4 sm:grid-cols-2"><Input label="Period start" type="date" value={requestForm.period_start} onChange={(value) => setRequestForm((current) => ({ ...current, period_start: value }))} /><Input label="Period end" type="date" value={requestForm.period_end} onChange={(value) => setRequestForm((current) => ({ ...current, period_end: value }))} /></div>
            <div className="rounded-2xl border border-teal-200 bg-teal-50/70 p-4">
              <div className="text-[11px] font-bold uppercase tracking-[0.14em] text-teal-950">System-generated scope</div>
              <div className="mt-2 text-sm font-semibold text-slate-950">TTL owns the authoritative request envelope.</div>
              <p className="mt-1 text-xs leading-5 text-teal-950">Scope metadata is generated by TTL from the governed workspace, claim, claim version, participant, evidence class and period. Operators do not author canonical scope metadata.</p>
              <div className="mt-3 rounded-xl border border-teal-200 bg-white/80 px-3 py-2.5 text-xs font-medium leading-5 text-teal-950">
                <span className="font-bold">System-generated:</span> subject reference, scope contract and canonical request metadata are derived after the claim is validated.
              </div>
              <div className="mt-4 grid gap-3 sm:grid-cols-3">
                <PreviewField label="Workspace" value={`#${workspaceId}`} />
                <PreviewField label="Claim" value={requestForm.claim_id ? `#${requestForm.claim_id}` : "Awaiting claim"} />
                <PreviewField label="Claim version" value={requestForm.claim_version || "Awaiting version"} />
                <PreviewField label="Evidence class" value={evidenceLabel(requestForm.evidence_class)} />
                <PreviewField label="Participant" value={requestForm.participant_id || "Awaiting participant"} mono />
                <PreviewField label="Period" value={requestForm.period_start || requestForm.period_end ? `${requestForm.period_start || "Open"} → ${requestForm.period_end || "Open"}` : "Not specified"} />
                <PreviewField
                  label="Subject reference"
                  value={
                    requestForm.claim_id
                      ? "TTL-generated after canonical claim validation"
                      : "Awaiting claim"
                  }
                />
              </div>
            </div>
            <button type="submit" disabled={saving !== null || !eligibleParticipants.length} className="w-full rounded-xl bg-slate-950 px-4 py-3 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50">{saving === "request" ? "Creating…" : "Create evidence request"}</button>
          </form>
        </section>
      </div>

      <section className="mt-6 rounded-[24px] border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between"><div><div className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-800">Operating queue</div><h2 className="mt-1 text-lg font-semibold">Recent evidence requests</h2></div><div className="flex items-center gap-3"><span className="text-xs font-semibold uppercase tracking-[0.1em] text-slate-800">{metrics.awaitingAction} awaiting action</span><span className="hidden text-xs font-medium text-slate-600 sm:inline">{timeOfDay(lastRefreshedAt, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</span><button type="button" onClick={() => void manualRefresh()} disabled={manualRefreshing || loading} className="rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-xs font-semibold text-slate-800 transition hover:border-indigo-300 hover:bg-indigo-50 disabled:cursor-not-allowed disabled:opacity-50">{manualRefreshing ? "Refreshing…" : "Refresh"}</button></div></div>
        <div className="mt-5 overflow-auto rounded-2xl border border-slate-200">
          <table className="min-w-[1040px] w-full table-fixed text-left">
            <colgroup>
              <col className="w-[27%]" />
              <col className="w-[8%]" />
              <col className="w-[12%]" />
              <col className="w-[18%]" />
              <col className="w-[14%]" />
              <col className="w-[12%]" />
              <col className="w-[9%]" />
            </colgroup>
            <thead className="sticky top-0 z-10 bg-slate-950">
              <tr className="border-b border-slate-800 text-[11px] font-bold uppercase tracking-[0.12em] text-white">
                <th className="px-4 py-3">Request</th>
                <th className="px-4 py-3">Claim</th>
                <th className="px-4 py-3">Evidence</th>
                <th className="px-4 py-3">Participant</th>
                <th className="px-4 py-3">State</th>
                <th className="px-4 py-3">Expiry</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {requests.slice(0, 12).map((request) => {
                const state = String(request.status).toUpperCase();
                const canInvite = state === "AUTHORIZED" || state === "ISSUED";
                const canRevoke = !TERMINAL_REQUESTS.has(state);
                return (
                  <tr
                    key={request.request_id}
                    className="border-b border-slate-100 align-top last:border-0 hover:bg-slate-50/80"
                  >
                    <td className="px-4 py-4 align-top">
                      <Link
                        href={administrationPath(
                          workspaceId,
                          `/evidence-requests/${encodeURIComponent(request.request_id)}`,
                        )}
                        title={request.request_id}
                        className="block max-w-full truncate text-xs font-semibold text-slate-950 hover:underline"
                      >
                        {request.request_id}
                      </Link>
                      <div className="mt-1 text-xs font-medium text-slate-700">
                        {dateTime(request.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                      </div>
                    </td>
                    <td className="px-4 py-4 text-[13px] font-semibold text-slate-950">
                      #{request.scope.claim_id}
                    </td>
                    <td className="px-4 py-4 text-sm font-medium text-slate-800">
                      {evidenceLabel(request.scope.evidence_class)}
                    </td>
                    <td className="px-4 py-4 font-mono text-[11px] font-semibold leading-5 text-slate-900 break-words">
                      {request.participant_id}
                    </td>
                    <td className="px-4 py-4">
                      <ReadableStatusBadge value={request.status} />
                      <div className="mt-1.5 text-xs font-medium text-slate-700">
                        {request.submissions?.length ?? 0} submission(s)
                      </div>
                    </td>
                    <td className="px-4 py-4 text-sm font-medium text-slate-800">
                      {dateTime(request.expires_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                    </td>
                    <td className="px-4 py-4">
                      <div className="flex justify-end gap-2">
                        <Link
                          href={administrationPath(
                            workspaceId,
                            `/evidence-requests/${encodeURIComponent(request.request_id)}`,
                          )}
                          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-900 hover:bg-slate-50"
                        >
                          Detail
                        </Link>
                        {canInvite ? (
                          <button
                            type="button"
                            disabled={saving !== null}
                            onClick={() => void invite(request.request_id)}
                            className="rounded-lg bg-slate-950 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                          >
                            {saving === `invite:${request.request_id}` ? "…" : "Invite"}
                          </button>
                        ) : null}
                        {canRevoke ? (
                          <button
                            type="button"
                            disabled={saving !== null}
                            onClick={() => void revoke(request.request_id)}
                            className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                          >
                            Revoke
                          </button>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {loading && !requests.length ? (
            <div className="py-10 text-center text-sm font-medium text-slate-700">
              Loading IEAN control state…
            </div>
          ) : null}
          {!loading && !requests.length ? (
            <div className="py-10 text-center text-sm font-medium text-slate-800">
              No governed evidence requests have been recorded.
            </div>
          ) : null}
        </div>
      </section>
    </IEANControlShell>
    </>
  );
}

function ReadableStatusBadge({ value }: { value: string }) {
  const normalized = String(value ?? "").toUpperCase();

  const tone =
    normalized === "ACTIVE" ||
    normalized === "REGISTERED" ||
    normalized === "PASSED"
      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
      : normalized === "SUSPENDED" ||
          normalized === "AUTHORIZED" ||
          normalized === "ISSUED" ||
          normalized === "ACCEPTED" ||
          normalized === "SUBMITTED" ||
          normalized === "ASSURED" ||
          normalized === "CANONICALIZATION_PENDING"
        ? "border-amber-200 bg-amber-50 text-amber-800"
        : normalized === "DISABLED" ||
            normalized === "REVOKED" ||
            normalized === "EXPIRED" ||
            normalized === "FAILED" ||
            normalized === "CANCELLED" ||
            normalized === "DECLINED"
          ? "border-rose-200 bg-rose-50 text-rose-800"
          : "border-slate-300 bg-slate-100 text-slate-800";

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-bold uppercase tracking-[0.1em] ${tone}`}
    >
      <span className="mr-1.5 h-1.5 w-1.5 rounded-full bg-current" />
      {evidenceLabel(normalized)}
    </span>
  );
}

function PreviewField({
  label: fieldLabel,
  value,
  mono = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div className="min-w-0">
      <div className="text-[10px] font-bold uppercase tracking-[0.11em] text-slate-900">{fieldLabel}</div>
      <div className={`mt-1.5 break-words text-sm font-semibold text-slate-950 ${mono ? "font-mono text-[11px]" : ""}`}>{value}</div>
    </div>
  );
}

function Input({ label, value, onChange, type = "text", required = false, min, max, placeholder }: { label: string; value: string; onChange: (value: string) => void; type?: string; required?: boolean; min?: number; max?: number; placeholder?: string }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[11px] font-bold uppercase tracking-[0.14em] text-slate-800">
        {label}{required ? " *" : ""}
      </span>
      <input
        required={required}
        min={min}
        max={max}
        type={type}
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm font-medium text-slate-950 placeholder:text-slate-400 outline-none transition focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
      />
    </label>
  );
}
function TextArea({ label, value, onChange, rows, mono = false, placeholder }: { label: string; value: string; onChange: (value: string) => void; rows: number; mono?: boolean; placeholder?: string }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[11px] font-bold uppercase tracking-[0.14em] text-slate-800">
        {label}
      </span>
      <textarea
        rows={rows}
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className={`w-full resize-y rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm font-medium text-slate-950 placeholder:text-slate-400 outline-none transition focus:border-slate-500 focus:ring-2 focus:ring-slate-200 ${mono ? "font-mono text-[12px]" : ""}`}
      />
    </label>
  );
}
function Select({ label, value, options, onChange, placeholder }: { label: string; value: string; options: Array<{ value: string; label: string }>; onChange: (value: string) => void; placeholder?: string }) {
  return <label className="block"><span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.14em] text-slate-600">{label}</span><select value={value} onChange={(event) => onChange(event.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm outline-none transition focus:border-slate-500 focus:ring-2 focus:ring-slate-200">{placeholder ? <option value="">{placeholder}</option> : null}{options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>;
}
function Notice({ children, tone }: { children: string; tone: "error" | "success" }) {
  return <div role="alert" className={`mb-4 rounded-2xl border px-4 py-3 text-sm ${tone === "error" ? "border-rose-200 bg-rose-50 text-rose-800" : "border-emerald-200 bg-emerald-50 text-emerald-800"}`}>{children}</div>;
}


export default function AdministrationIEANControlCenter() {
  return (
    <EntitlementPageGate
      entitlementKey="feature.administration.iean.access"
      featureLabel="IEAN control center"
    >
      <AdministrationIEANControlCenterContent />
    </EntitlementPageGate>
  );
}
