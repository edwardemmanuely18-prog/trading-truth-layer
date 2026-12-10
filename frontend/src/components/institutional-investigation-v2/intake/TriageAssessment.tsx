"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import {
  institutionalInvestigationV2Api,
  makeIISIdempotencyKey,
  formatIISLabel,
  type IISIntakeRecord,
} from "@/lib/institutional-investigation-v2-api";
import { classifyIISFailure, getIISFailureMessage, IISAccessDeniedState, IISAuthenticationState } from "../shared/IISStates";
import IISActionButton from "../shared/IISActionButton";

export default function TriageAssessment({
  workspaceId,
  intake,
  onCompleted,
}: {
  workspaceId: number;
  intake: IISIntakeRecord;
  onCompleted: (caseId?: string) => void;
}) {
  const intakeId = String(intake.intake_id || "");
  const [disposition, setDisposition] = useState<"ACCEPTED_FOR_AUTHORITY" | "DECLINED" | "DEFERRED">("ACCEPTED_FOR_AUTHORITY");
  const [materiality, setMateriality] = useState<"MATERIAL" | "NON_MATERIAL" | "UNKNOWN" | "NOT_ASSESSED">("UNKNOWN");
  const [rationale, setRationale] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [caseId, setCaseId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [idempotencyKey] = useState(() => makeIISIdempotencyKey(`triage-${intakeId}`));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (rationale.trim().length < 12) {
      setError(new Error("Triage rationale must contain at least 12 characters."));
      return;
    }
    if (disposition === "ACCEPTED_FOR_AUTHORITY" && materiality === "NOT_ASSESSED") {
      setError(new Error("A preliminary materiality assessment is required to accept an intake."));
      return;
    }
    setSubmitting(true);
    try {
      const result = await institutionalInvestigationV2Api.triageIntake(
        workspaceId,
        intakeId,
        { disposition, preliminary_materiality: materiality, rationale: rationale.trim() },
        idempotencyKey,
      );
      const createdCaseId = String(result.case?.investigation_id || "");
      setCaseId(createdCaseId);
      onCompleted(createdCaseId || undefined);
    } catch (submitError) {
      setError(submitError);
    } finally {
      setSubmitting(false);
    }
  }

  if (caseId) {
    return (
      <div role="status" className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 p-4">
        <div className="text-sm font-semibold text-emerald-950">Intake accepted for authority</div>
        <p className="mt-1 text-xs leading-5 text-emerald-900">A case was created in AUTHORIZATION_PENDING. Formal investigative authority remains a separate governance decision.</p>
        <Link href={`/workspace/${workspaceId}/institutional-investigation-v2/cases/${encodeURIComponent(caseId)}`} className="mt-2 inline-flex text-xs font-semibold text-emerald-900 underline underline-offset-4">Open case workspace →</Link>
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-400">Triage assessment</div>
          <div className="mt-1 text-sm font-semibold text-slate-900">{String(intake.title || "Untitled intake")}</div>
        </div>
        <span className="rounded-lg border border-amber-200 bg-amber-50 px-2 py-1 text-[10px] font-semibold text-amber-800">{formatIISLabel(intake.intake_status)}</span>
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="block text-xs font-semibold text-slate-700">
          Disposition
          <select className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm font-medium text-slate-800" value={disposition} onChange={(event) => setDisposition(event.target.value as typeof disposition)}>
            <option value="ACCEPTED_FOR_AUTHORITY">Accept for authority assessment</option>
            <option value="DEFERRED">Defer</option>
            <option value="DECLINED">Decline</option>
          </select>
        </label>
        <label className="block text-xs font-semibold text-slate-700">
          Preliminary materiality
          <select className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm font-medium text-slate-800" value={materiality} onChange={(event) => setMateriality(event.target.value as typeof materiality)}>
            <option value="MATERIAL">Material</option>
            <option value="NON_MATERIAL">Non-material</option>
            <option value="UNKNOWN">Unknown</option>
            <option value="NOT_ASSESSED">Not assessed</option>
          </select>
        </label>
      </div>
      <label className="mt-3 block text-xs font-semibold text-slate-700">
        Triage rationale
        <textarea className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm leading-5 text-slate-800 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200" rows={3} value={rationale} onChange={(event) => setRationale(event.target.value)} minLength={12} maxLength={10000} required placeholder="Explain the disposition, preliminary materiality and basis. Separate established information from unresolved questions." />
      </label>
      {error && classifyIISFailure(error) === "access_denied" ? (
        <div className="mt-3"><IISAccessDeniedState title="Triage decision not authorized" description="Your current Authorization capability does not permit triage for this intake." error={error} /></div>
      ) : error && classifyIISFailure(error) === "authentication" ? (
        <div className="mt-3"><IISAuthenticationState /></div>
      ) : error ? (
        <p role="alert" className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">{getIISFailureMessage(error)}</p>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-lg text-[10px] leading-5 text-slate-500">The triage action is idempotent. Accepting creates a case and initial case-lead assignment; it does not approve the formal mandate.</p>
        <IISActionButton type="submit" pending={submitting} pendingLabel="Recording triage…" className="inline-flex min-h-9 items-center justify-center rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-60">Record triage</IISActionButton>
      </div>
    </form>
  );
}
