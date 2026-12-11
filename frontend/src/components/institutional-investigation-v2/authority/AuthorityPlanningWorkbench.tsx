"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  formatIISDateTime, formatIISLabel, makeIISIdempotencyKey,
  institutionalInvestigationV2Api, type IISCaseApiContext,
  type IISCaseRecord, type IISRecordPayload,
} from "@/lib/institutional-investigation-v2-api";
import { IISEmptyState, IISLoadingState, IISErrorState, classifyIISFailure, IISAccessDeniedState, IISAuthenticationState } from "../shared/IISStates";
import IISRegisterTable, { type IISRegisterColumn } from "../shared/IISRegisterTable";
import IISActionButton from "../shared/IISActionButton";
import AssessmentCriteriaWorkbench from "./AssessmentCriteriaWorkbench";
import { DERIVED_ARTIFACT_TYPE_GROUPS } from "../shared/derivedArtifactTypes";
import { normalizeIISNarrativeText, normalizeIISQuestionItems } from "@/lib/iis-text-integrity";
import { useAuth } from "@/components/AuthProvider";

type AnyRecord = Record<string, unknown>;
type ProcedureDraft = { title: string; method: string; permittedActivity: string; questionIds: string[] | null; hypothesisIds: string[] | null; evidenceNeeds: string; expectedOutput: string; ownerAssignmentId: string; dueAt: string; dependencies: string[]; supportedArtifactTypes: string[] };
type MilestoneDraft = { title: string; description: string; ownerAssignmentId: string; dueAt: string; acceptanceCriteria: string; dependencies: string[] };
function dateTimeLocalAfter(days: number): string {
  const date = new Date(Date.now() + days * 24 * 60 * 60 * 1000);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 16);
}
function toDateTimeLocal(value: unknown): string {
  const date = value ? new Date(String(value)) : null;
  if (!date || Number.isNaN(date.getTime())) return dateTimeLocalAfter(7);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 16);
}
function newProcedureDraft(): ProcedureDraft {
  return { title: "", method: "", permittedActivity: "", questionIds: null, hypothesisIds: null, evidenceNeeds: "", expectedOutput: "", ownerAssignmentId: "", dueAt: dateTimeLocalAfter(7), dependencies: [], supportedArtifactTypes: [] };
}
function newMilestoneDraft(): MilestoneDraft {
  return { title: "", description: "", ownerAssignmentId: "", dueAt: dateTimeLocalAfter(7), acceptanceCriteria: "", dependencies: [] };
}
function assignmentIsActive(item: IISRecordPayload): boolean {
  if (item.revoked_at) return false;
  const now = Date.now();
  const effective = item.effective_at ? new Date(String(item.effective_at)).getTime() : Number.NEGATIVE_INFINITY;
  const expires = item.expires_at ? new Date(String(item.expires_at)).getTime() : Number.POSITIVE_INFINITY;
  return effective <= now && expires > now;
}
const card = "rounded-2xl border border-[#D8E4F0] bg-white p-5 shadow-[0_8px_28px_rgba(15,39,71,0.06)]";
const label = "mb-1 block text-xs font-semibold text-[#18324E]";
const input = "w-full rounded-xl border border-[#C9D7E6] bg-white px-3 py-2.5 text-sm text-[#122B45] outline-none transition focus:border-[#1677A8] focus:ring-2 focus:ring-[#D7EEF8]";
const button = "inline-flex min-h-10 items-center justify-center rounded-xl bg-[#102B49] px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-[#17476C] disabled:cursor-not-allowed disabled:opacity-50";
const secondary = "inline-flex min-h-9 items-center justify-center rounded-lg border border-[#C8D8E8] bg-white px-3 py-2 text-xs font-semibold text-[#183B5B] transition hover:border-[#7FB8D6] hover:bg-[#F0F8FC] disabled:opacity-50";
function lines(value: string): string[] { return value.split(/\r?\n/).map((v) => v.trim()).filter(Boolean); }
function stringList(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(String).map((item) => item.trim()).filter(Boolean);
  if (typeof value === "string" && value.trim()) {
    try { const parsed: unknown = JSON.parse(value); if (Array.isArray(parsed)) return parsed.map(String).map((item) => item.trim()).filter(Boolean); } catch { return lines(value); }
  }
  return [];
}
function toggleLine(value: string, current: string, setter: (value: string) => void) {
  const selected = new Set(lines(current));
  if (selected.has(value)) selected.delete(value); else selected.add(value);
  setter(Array.from(selected).join("\n"));
}
function iso(value: string): string { const d = new Date(value); if (!value || Number.isNaN(d.getTime())) throw new Error("Enter a valid date and time."); return d.toISOString(); }
function readObject(value: unknown): AnyRecord { if (value && typeof value === "object" && !Array.isArray(value)) return value as AnyRecord; if (typeof value === "string") { try { const parsed = JSON.parse(value); if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed as AnyRecord; } catch { /* handled by empty state below */ } } return {}; }
function textValue(value: unknown, fallback = ""): string { return value === null || value === undefined ? fallback : String(value); }
function showError(error: unknown): string { return error instanceof Error ? error.message : "The operation could not be completed. Retry or inspect the backend response."; }
function isDateTimeField(fieldName: string): boolean {
  const normalized = fieldName.replace(/([a-z0-9])([A-Z])/g, "$1_$2").toLowerCase();
  return /(?:^|_)(?:at|date|datetime|timestamp|from|to|start|end|until)$/.test(normalized);
}
function detailValueClass(fieldName: string): string {
  const normalized = fieldName.replace(/([a-z0-9])([A-Z])/g, "$1_$2").toLowerCase();
  return /(?:^|_)(?:id|hash|reference|key|token)$/.test(normalized)
    ? "break-all font-mono text-xs text-[#183B5B]"
    : "whitespace-pre-wrap break-words text-sm leading-6 text-[#18324E]";
}
function RecordDetailValue({ value, fieldName = "" }: { value: unknown; fieldName?: string }) {
  if (value === null || value === undefined || value === "") {
    return <span className="text-sm italic text-[#71869A]">Not recorded</span>;
  }
  if (Array.isArray(value)) {
    if (!value.length) return <span className="text-sm italic text-[#71869A]">No entries</span>;
    return <ul className="list-disc space-y-1 pl-5 text-sm leading-6 text-[#18324E]">
      {value.map((item, index) => <li key={`${fieldName}-${index}`}><RecordDetailValue value={item} fieldName={fieldName} /></li>)}
    </ul>;
  }
  if (value && typeof value === "object") {
    return <dl className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2">
      {Object.entries(value as AnyRecord).map(([key, nested]) => (
        <div key={key} className="min-w-0 rounded-lg border border-[#E3ECF4] bg-white/80 p-3">
          <dt className="mb-1 text-xs font-semibold uppercase tracking-[0.08em] text-[#52718D]">{formatIISLabel(key)}</dt>
          <dd className="min-w-0"><RecordDetailValue value={nested} fieldName={key} /></dd>
        </div>
      ))}
    </dl>;
  }
  if (typeof value === "string") {
    if (fieldName.toLowerCase().endsWith("_json")) {
      let parsedJson: unknown = null;
      let hasParsedJsonObject = false;
      try {
        const candidate: unknown = JSON.parse(value);
        if (candidate !== null && typeof candidate === "object") {
          parsedJson = candidate;
          hasParsedJsonObject = true;
        }
      } catch {
        // Preserve non-JSON source text as entered by the record owner.
      }
      if (hasParsedJsonObject) {
        return <RecordDetailValue value={parsedJson} fieldName={fieldName} />;
      }
    }
    if (isDateTimeField(fieldName) && !Number.isNaN(new Date(value).getTime())) {
      return <time dateTime={value} className="text-sm font-medium leading-6 text-[#18324E]">{formatIISDateTime(value)}</time>;
    }
    if (/^[A-Z0-9]+(?:_[A-Z0-9]+)+$/.test(value)) return <span className="text-sm leading-6 text-[#18324E]">{formatIISLabel(value)}</span>;
    return <span className={detailValueClass(fieldName)}>{value}</span>;
  }
  return <span className="text-sm leading-6 text-[#18324E]">{String(value)}</span>;
}
function SectionTitle({ eyebrow, title, description }: { eyebrow: string; title: string; description?: string }) {
  return <div className="mb-4 border-l-[3px] border-[#1683B5] pl-3"><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-[#17658D]">{eyebrow}</div><h3 className="mt-1 text-base font-semibold text-[#102B49]">{title}</h3>{description ? <p className="mt-1 max-w-4xl text-xs leading-5 text-[#526B82]">{description}</p> : null}</div>;
}
function Field({ label: fieldLabel, value, onChange, type = "text", placeholder, required = false, rows }: { label: string; value: string; onChange: (value: string) => void; type?: string; placeholder?: string; required?: boolean; rows?: number }) {
  return <label className="block"><span className={label}>{fieldLabel}{required ? " *" : ""}</span>{rows ? <textarea rows={rows} required={required} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} className={`${input} min-h-[7rem] resize-y leading-6`} /> : <input type={type} required={required} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} className={input} />}</label>;
}
function ScopeQuestionEditor({ questions, onChange, disabled = false }: { questions: string[]; onChange: (questions: string[]) => void; disabled?: boolean }) {
  const updateQuestion = (index: number, value: string) => onChange(questions.map((question, itemIndex) => itemIndex === index ? value : question));
  const removeQuestion = (index: number) => onChange(questions.length <= 1 ? [""] : questions.filter((_, itemIndex) => itemIndex !== index));
  return <fieldset className="space-y-3 rounded-xl border border-[#D8E4F0] bg-[#FBFDFF] p-3">
    <legend className="px-1 text-xs font-semibold text-[#18324E]">Investigation questions *</legend>
    <p className="text-[11px] leading-5 text-[#607991]">Each card is one separately stored question (maximum 50). Keep the complete question in one card. Paragraph breaks inside a card remain part of that question and do not create additional records.</p>
    {questions.map((question, index) => <div key={`scope-question-${index}`} className="rounded-lg border border-[#E1EAF2] bg-white p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <label htmlFor={`scope-question-${index}`} className="text-xs font-semibold text-[#183B5B]">Question {index + 1}</label>
        <button type="button" onClick={() => removeQuestion(index)} disabled={disabled || questions.length <= 1} className="text-[11px] font-semibold text-rose-700 underline decoration-rose-200 underline-offset-2 disabled:cursor-not-allowed disabled:opacity-40">Remove question</button>
      </div>
      <textarea id={`scope-question-${index}`} rows={3} maxLength={2_000} value={question} onChange={(event) => updateQuestion(index, event.target.value)} disabled={disabled} required={index === 0} placeholder="Enter the complete question. Use a paragraph break only when it belongs inside this question." className={`${input} min-h-[6.5rem] resize-y leading-6`} />
    </div>)}
    <button type="button" onClick={() => onChange([...questions, ""])} disabled={disabled || questions.length >= 50} className={secondary}>+ Add question</button>
  </fieldset>;
}
function StateNotice({ message, success = false, pending = false }: { message: string; success?: boolean; pending?: boolean }) {
  if (!message) return null;
  const tone = success
    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
    : pending
      ? "border-sky-200 bg-sky-50 text-sky-900"
      : "border-rose-200 bg-rose-50 text-rose-800";
  return <div role="status" aria-live="polite" aria-busy={pending || undefined} className={`rounded-xl border px-3 py-2 text-xs leading-5 ${tone}`}>{pending ? <span className="mr-2 inline-block h-3 w-3 animate-spin rounded-full border-2 border-current/30 border-t-current align-[-2px]" aria-hidden="true" /> : null}{message}</div>;
}
function RecordList({ title, records, empty }: { title: string; records: AnyRecord[]; empty: string }) {
  const [expandedRowKey, setExpandedRowKey] = useState<string | null>(null);
  const rows = records.map((record, index) => ({
    ...record,
    __rowKey: String(record.assignment_id || record.conflict_id || record.question_id || record.hypothesis_id || record.workplan_id || record.mandate_id || record.scope_version_id || record.jurisdiction_assessment_id || record.decision_id || index),
    __source: record,
  }));
  const selectedRow = rows.find((row) => String(row.__rowKey) === expandedRowKey) || null;
  const selectedSource = selectedRow ? ((selectedRow.__source || selectedRow) as AnyRecord) : null;
  const detailPanelId = `iis-record-details-${title.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  const columns: IISRegisterColumn<AnyRecord>[] = [
    {
      key: "identity",
      label: "Record / reference",
      className: "min-w-[260px] max-w-[390px]",
      render: (row) => <div className="min-w-0"><div className="text-sm font-semibold text-slate-900">{String(row.title || row.name || row.question_code || row.hypothesis_code || (row.role ? formatIISLabel(row.role) : row.conflict_type ? formatIISLabel(row.conflict_type) : null) || (row.version_number ? `Version ${row.version_number}` : row.mandate_version ? `Mandate v${row.mandate_version}` : "Record"))}</div><div className="mt-1 break-all font-mono text-xs text-slate-500">{String(row.assignment_id || row.conflict_id || row.question_id || row.hypothesis_id || row.workplan_id || row.mandate_id || row.scope_version_id || row.jurisdiction_assessment_id || row.decision_id || "—")}</div></div>,
    },
    {
      key: "status",
      label: "Status",
      className: "min-w-[130px]",
      render: (row) => <span className="inline-flex rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold uppercase tracking-wide text-slate-700">{formatIISLabel(textValue(row.status || row.conflict_status || row.record_status || row.hypothesis_state || row.decision || "RECORDED"))}</span>,
    },
    {
      key: "context",
      label: "Scope / context",
      className: "min-w-[190px]",
      render: (row) => {
        const context = row.objective || row.jurisdiction_code || (row.question_id ? `Question ${row.question_id}` : row.principal_id ? `Principal ${row.principal_id}` : "—");
        return <div className="space-y-1 text-sm leading-5 text-slate-700">{row.version_number || row.mandate_version ? <div>Version: <strong>{String(row.version_number || row.mandate_version)}</strong></div> : null}<div className="line-clamp-2">{String(context)}</div></div>;
      },
    },
    {
      key: "recorded",
      label: "Recorded · EAT",
      className: "min-w-[190px]",
      render: (row) => <span className="whitespace-nowrap tabular-nums text-xs leading-5 text-slate-700">{formatIISDateTime(row.created_at || row.declared_at || row.assigned_at || row.submitted_at || row.decided_at || row.assessed_at)}</span>,
    },
    {
      key: "detail",
      label: "Record detail",
      className: "min-w-[145px]",
      align: "right",
      render: (row) => {
        const rowKey = String(row.__rowKey);
        const expanded = expandedRowKey === rowKey;
        return <button type="button" aria-expanded={expanded} aria-controls={expanded ? detailPanelId : undefined} onClick={() => setExpandedRowKey(expanded ? null : rowKey)} className={`inline-flex min-h-9 min-w-[124px] items-center justify-center rounded-lg border px-3 py-2 text-xs font-semibold transition ${expanded ? "border-[#17658D] bg-[#EAF5FB] text-[#123B5B]" : "border-[#C8D8E8] bg-white text-[#244B6A] hover:bg-[#F0F8FC]"}`}>{expanded ? "Hide details" : "View details"}</button>;
      },
    },
  ];
  const detailEntries = selectedSource ? Object.entries(selectedSource).filter(([key]) => !key.startsWith("__")) : [];
  return <section className={card}>
    <SectionTitle eyebrow="Register" title={title} />
    <IISRegisterTable rows={rows} columns={columns} rowKey={(row) => String(row.__rowKey)} caption={title} emptyText={empty} minWidthClass="min-w-[980px]" loadedScopeNote="50 per page within the returned authorized case result." density="comfortable" />
    {selectedSource ? <section id={detailPanelId} aria-label={`${title} record details`} className="mt-4 w-full overflow-hidden rounded-2xl border border-[#BFD6E8] bg-[#F4F9FD] shadow-[0_8px_24px_rgba(15,39,71,0.06)]">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#D5E4F0] bg-[#EAF3FA] px-5 py-4">
        <div className="min-w-0"><div className="text-xs font-bold uppercase tracking-[0.14em] text-[#17658D]">Expanded record detail</div><h4 className="mt-1 break-words text-base font-semibold text-[#102B49]">{String(selectedSource.title || selectedSource.name || selectedSource.question_code || selectedSource.hypothesis_code || (selectedSource.version_number ? `Version ${selectedSource.version_number}` : selectedSource.mandate_version ? `Mandate v${selectedSource.mandate_version}` : title))}</h4></div>
        <button type="button" onClick={() => setExpandedRowKey(null)} className="inline-flex min-h-9 items-center justify-center rounded-lg border border-[#B8CDDF] bg-white px-3 py-2 text-xs font-semibold text-[#244B6A] hover:bg-[#F8FBFE]">Close details</button>
      </div>
      <dl className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 xl:grid-cols-3 xl:p-5">
        {detailEntries.map(([key, value]) => {
          const wide = /(?:payload|rationale|purpose|description|activities|limitations|objectives|questions|basis|reason|criteria|explanation)/i.test(key);
          return <div key={key} className={`min-w-0 rounded-xl border border-[#DCE7F1] bg-white p-4 ${wide ? "sm:col-span-2 xl:col-span-3" : ""}`}>
            <dt className="mb-1.5 text-xs font-bold uppercase tracking-[0.09em] text-[#52718D]">{formatIISLabel(key)}</dt>
            <dd className="min-w-0"><RecordDetailValue value={value} fieldName={key} /></dd>
          </div>;
        })}
      </dl>
    </section> : null}
  </section>;
}

export default function AuthorityPlanningWorkbench({ context, record, onCaseRefresh }: { context: IISCaseApiContext; record: IISCaseRecord; onCaseRefresh: () => void }) {
  const { sessionRevision } = useAuth();
  const apiContext = useMemo<IISCaseApiContext>(() => ({
    workspaceId: context.workspaceId,
    investigationId: context.investigationId,
    accessPurpose: context.accessPurpose,
  }), [context.workspaceId, context.investigationId, context.accessPurpose, sessionRevision]);
  const [bundle, setBundle] = useState<{case: IISCaseRecord; mandates: IISRecordPayload[]; scope_versions: IISRecordPayload[]; jurisdiction_assessments: IISRecordPayload[]; decisions: IISRecordPayload[]; authority_approvers: IISRecordPayload[]; eligible_authority_approvers?: IISRecordPayload[]; designated_approver?: IISRecordPayload | null; decision_actor?: IISRecordPayload | null} | null>(null);
  const [planning, setPlanning] = useState<{
    questions: IISRecordPayload[];
    hypotheses: IISRecordPayload[];
    workplans: IISRecordPayload[];
    current_scope_version?: number | null;
    current_workplan_version?: number | null;
    current_approved_workplan?: AnyRecord | null;
    assessment_criteria_available?: boolean;
    assessment_criteria_revisions?: IISRecordPayload[];
    actor_workplan_eligibility?: { can_submit: boolean; can_review: boolean; can_approve: boolean; can_create_successor?: boolean };
  } | null>(null);
  const [eligibilitySessionRevision, setEligibilitySessionRevision] = useState<number | null>(null);
  const [assignments, setAssignments] = useState<IISRecordPayload[]>([]);
  const [planningLoadError, setPlanningLoadError] = useState<unknown>(null);
  const [assignmentLoadError, setAssignmentLoadError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState("");
  const [success, setSuccess] = useState(false);
  const [busy, setBusy] = useState(false);
  const [busyActionKey, setBusyActionKey] = useState<string | null>(null);
  const workplanSubmitInFlightRef = useRef<Set<number>>(new Set());
  const loadSequenceRef = useRef(0);
  const [scopeDecisionPending, setScopeDecisionPending] = useState<{ version: number; decision: "APPROVE" | "REJECT" } | null>(null);
  const [scopeDecisionFeedback, setScopeDecisionFeedback] = useState<{ version: number; message: string; tone: "pending" | "success" | "warning" | "error" } | null>(null);
  const [revokingAssignmentId, setRevokingAssignmentId] = useState<string | null>(null);
  const [revocationReason, setRevocationReason] = useState("");
  const [designatedApproverAssignmentId, setDesignatedApproverAssignmentId] = useState("");
  const [designationReason, setDesignationReason] = useState("");

  const authorityStatus = textValue(bundle?.case.authority_status || record.authority_status || "PENDING").toUpperCase();
  const latestMandate = bundle?.mandates?.[0] || null;
  const latestScope = bundle?.scope_versions?.[0] || null;
  const authorityApprovers = (bundle?.authority_approvers || []) as AnyRecord[];
  const activeAuthorityApprovers = authorityApprovers.filter((item) => String(item.assignment_status || "").toUpperCase() === "ACTIVE");
  const eligibleAuthorityApprovers = (bundle?.eligible_authority_approvers || []) as AnyRecord[];
  const eligibleAuthorityApproverIds = useMemo(() => {
    const candidates = bundle?.eligible_authority_approvers || [];
    return candidates
      .map((item) => String(item.assignment_id || ""))
      .filter(Boolean);
  }, [bundle]);
  const currentDesignationId = textValue(bundle?.designated_approver?.assignment_id);
  const hasActiveAuthorityApprover = eligibleAuthorityApprovers.length > 0;
  const designatedApprover = readObject(bundle?.designated_approver);
  const decisionActor = readObject(bundle?.decision_actor);
  const decisionActorAssignment = readObject(decisionActor.matching_assignment);
  const decisionActorEligible = decisionActor.eligible_for_decision === true;
  const mandateVersion = Number(latestMandate?.mandate_version || 0);
  const scopeVersion = Number(latestScope?.version_number || 0);
  const approvedScopeRow = bundle?.scope_versions?.find((item) => String(item.status).toUpperCase() === "APPROVED") || null;
  const activeScope = readObject(approvedScopeRow?.scope_payload_json);
  const currentScopeVersionId = String(approvedScopeRow?.scope_version_id || "");
  const approvedScopeQuestionTexts = useMemo(
    () => Array.isArray(activeScope.questions) ? activeScope.questions.map((item) => String(item).trim()).filter(Boolean) : [],
    [activeScope.questions]
  );
  const approvedScopeQuestionSet = useMemo(
    () => new Set(approvedScopeQuestionTexts),
    [approvedScopeQuestionTexts]
  );
  const currentScopeQuestions = useMemo(() => (planning?.questions || []).filter((item) =>
    String(item.scope_version_id || "") === currentScopeVersionId
      && String(item.record_status || "ACTIVE").toUpperCase() === "ACTIVE"
      && approvedScopeQuestionSet.has(String(item.question_text || "").trim())
  ), [planning, currentScopeVersionId, approvedScopeQuestionSet]);
  const currentScopeHypotheses = useMemo(() => (planning?.hypotheses || []).filter((item) =>
    String(item.scope_version_id || "") === currentScopeVersionId
  ), [planning, currentScopeVersionId]);
  const activeScopeHypotheses = useMemo(() => currentScopeHypotheses.filter((item) =>
    ["PROPOSED", "UNDER_EXAMINATION"].includes(String(item.hypothesis_state || "PROPOSED").toUpperCase())
  ), [currentScopeHypotheses]);
  const activeOperationalAssignments = useMemo(() => assignments.filter((item) =>
    assignmentIsActive(item) && ["CASE_LEAD", "CASE_MANAGER", "INVESTIGATOR"].includes(String(item.role || "").toUpperCase())
  ), [assignments]);
  const activeWorkplanReviewerAssignments = useMemo(() => assignments.filter((item) =>
    assignmentIsActive(item) && ["REVIEWER", "WORKPLAN_REVIEWER"].includes(String(item.role || "").toUpperCase())
  ), [assignments]);
  const activeWorkplanApproverAssignments = useMemo(() => assignments.filter((item) =>
    assignmentIsActive(item) && String(item.role || "").toUpperCase() === "APPROVER"
  ), [assignments]);
  const actorEligibilityIsCurrent = eligibilitySessionRevision === sessionRevision;
  const actorCanSubmitWorkplans = actorEligibilityIsCurrent && planning?.actor_workplan_eligibility?.can_submit === true;
  const actorCanReviewWorkplans = actorEligibilityIsCurrent && planning?.actor_workplan_eligibility?.can_review === true;
  const actorCanApproveWorkplans = actorEligibilityIsCurrent && planning?.actor_workplan_eligibility?.can_approve === true;
  const materializedQuestionTexts = new Set(currentScopeQuestions.map((item) => String(item.question_text || "").trim()));
  const missingApprovedScopeQuestions = approvedScopeQuestionTexts.filter((item) => !materializedQuestionTexts.has(item));

  const load = useCallback(async (): Promise<boolean> => {
    const requestSequence = ++loadSequenceRef.current;
    const isCurrentRequest = () => loadSequenceRef.current === requestSequence;

    setLoading(true);
    setError(null);
    setEligibilitySessionRevision(null);
    try {
      const authority = await institutionalInvestigationV2Api.getAuthorityBundle(apiContext);
      if (!isCurrentRequest()) return false;
      setBundle(authority);

      const auth = String(authority.case.authority_status || "PENDING").toUpperCase();
      if (auth === "AUTHORIZED") {
        // These endpoints have distinct Authorization V2 capabilities. A user
        // allowed to inspect authority/scope must not lose that entire page
        // because their role cannot read planning or assignment registers.
        const [planResult, assignmentResult] = await Promise.allSettled([
          institutionalInvestigationV2Api.getPlanningBundle(apiContext),
          institutionalInvestigationV2Api.listAssignments(apiContext),
        ]);
        if (!isCurrentRequest()) return false;

        if (planResult.status === "fulfilled") {
          setPlanning(planResult.value);
          setPlanningLoadError(null);
          setEligibilitySessionRevision(sessionRevision);
        } else {
          setPlanning(null);
          setPlanningLoadError(planResult.reason);
          setEligibilitySessionRevision(null);
        }

        if (assignmentResult.status === "fulfilled") {
          setAssignments(assignmentResult.value.assignments || []);
          setAssignmentLoadError(null);
        } else {
          setAssignments([]);
          setAssignmentLoadError(assignmentResult.reason);
        }
      } else {
        setPlanning(null);
        setEligibilitySessionRevision(null);
        setAssignments([]);
        setPlanningLoadError(null);
        setAssignmentLoadError(null);
      }
      return true;
    } catch (loadError) {
      if (isCurrentRequest()) setError(loadError);
      return false;
    } finally {
      if (isCurrentRequest()) setLoading(false);
    }
  }, [apiContext, sessionRevision]);

  useEffect(() => {
    void load();
    return () => {
      // Prevent an older actor/session response from committing after the
      // authenticated principal or IIS request context has changed.
      loadSequenceRef.current += 1;
    };
  }, [load]);
  useEffect(() => {
    if (currentDesignationId && eligibleAuthorityApproverIds.includes(currentDesignationId)) {
      setDesignatedApproverAssignmentId(currentDesignationId);
    } else if (eligibleAuthorityApproverIds.length === 1) {
      setDesignatedApproverAssignmentId(eligibleAuthorityApproverIds[0]);
    } else {
      // With multiple eligible approvers and no current designation, require an explicit choice.
      // Do not depend on the selection state: a manager's manual selection must not be overwritten.
      setDesignatedApproverAssignmentId("");
    }
  }, [currentDesignationId, eligibleAuthorityApproverIds]);
  useEffect(() => {
    const approvedRow = approvedScopeRow;
    if (!approvedRow) return;
    const saved = readObject(approvedRow.scope_payload_json);
    const windowValue = readObject(saved.time_window);
    const toLocalInput = (value: unknown) => {
      if (typeof value !== "string" || !value) return "";
      const date = new Date(value);
      if (Number.isNaN(date.getTime())) return "";
      const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
      return local.toISOString().slice(0, 16);
    };
    setScopeObjective(textValue(saved.objective));
    setScopeQuestions(Array.isArray(saved.questions) ? saved.questions.map((item) => String(item)) : [""]);
    setScopeJurisdictions(Array.isArray(saved.jurisdictions) ? saved.jurisdictions.map(String).join("\n") : "");
    setScopeStart(toLocalInput(windowValue.start_at));
    setScopeEnd(toLocalInput(windowValue.end_at));
    setMatterTypes(Array.isArray(saved.included_matter_types) ? saved.included_matter_types.map(String).join("\n") : "");
    setScopeActivities(Array.isArray(saved.permitted_activities) ? saved.permitted_activities.map(String).join("\n") : "");
    setScopeExcluded(Array.isArray(saved.excluded_matters) ? saved.excluded_matters.map(String).join("\n") : "");
    setScopeLimitations(Array.isArray(saved.limitations) ? saved.limitations.map(String).join("\n") : "");
    setScopeBasis(textValue(saved.basis));
    setPlanTitle((current) => current || `Initial Workplan — Scope Version ${String(approvedRow.version_number || "1")}`);
    setPlanRationale((current) => current || `Operationalize the approved investigative scope for this case while preserving its approved subject, jurisdiction, period and permitted-activity boundaries. Scope objective: ${String(saved.objective || "").trim()}`);
  }, [approvedScopeRow]);
  useEffect(() => {
    if (!currentScopeQuestions.length) return;
    setSelectedWorkplanQuestionIds((current) => current.length ? current.filter((id) => currentScopeQuestions.some((question) => String(question.question_id) === id)) : currentScopeQuestions.map((question) => String(question.question_id)));
  }, [currentScopeQuestions]);
  useEffect(() => {
    setQuestionId((current) => current && currentScopeQuestions.some((question) => String(question.question_id) === current) ? current : "");
    setSelectedWorkplanHypothesisIds((current) => current.filter((id) => currentScopeHypotheses.some((hypothesis) => String(hypothesis.hypothesis_id) === id)));
  }, [currentScopeQuestions, currentScopeHypotheses]);
  const refresh = async (): Promise<boolean> => {
    // Re-read the authoritative IIS bundle before asking the outer case loader
    // to refresh its case-level projection. This avoids racing two reloads and
    // unmounting this workbench before its authority state has been reconciled.
    const refreshed = await load();
    if (refreshed) onCaseRefresh();
    return refreshed;
  };

  // Initial authority package fields.
  const [mandateTitle, setMandateTitle] = useState("");
  const [authorityType, setAuthorityType] = useState("INTERNAL_GOVERNANCE");
  const [authorityReference, setAuthorityReference] = useState("");
  const [authorityIssuer, setAuthorityIssuer] = useState("");
  const [issuedAt, setIssuedAt] = useState("");
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [effectiveTo, setEffectiveTo] = useState("");
  const [authorityPurpose, setAuthorityPurpose] = useState("");
  const [permittedActivities, setPermittedActivities] = useState("");
  const [mandateLimitations, setMandateLimitations] = useState("");
  const [mandateObjectives, setMandateObjectives] = useState("");
  const [jurisdictions, setJurisdictions] = useState<Array<{code:string;name:string;determination:string;rationale:string;basisType:string;reference:string;issuer:string;useMandateBasis:boolean}>>([{code:"",name:"",determination:"UNDETERMINED",rationale:"",basisType:"INTERNAL_GOVERNANCE",reference:"",issuer:"",useMandateBasis:true}]);

  // Shared initial-scope/amendment editor.
  const subject = useMemo(() => readObject(record.subject_reference_json || record.subject_reference), [record.subject_reference_json, record.subject_reference]);
  const [scopeObjective, setScopeObjective] = useState("");
  const [scopeQuestions, setScopeQuestions] = useState<string[]>([""]);
  const [scopeJurisdictions, setScopeJurisdictions] = useState("");
  const [scopeStart, setScopeStart] = useState("");
  const [scopeEnd, setScopeEnd] = useState("");
  const [matterTypes, setMatterTypes] = useState("");
  const [scopeActivities, setScopeActivities] = useState("");
  const [scopeExcluded, setScopeExcluded] = useState("");
  const [scopeLimitations, setScopeLimitations] = useState("");
  const [scopeBasis, setScopeBasis] = useState("");
  const [amendmentReason, setAmendmentReason] = useState("");

  const [approverUserId, setApproverUserId] = useState("");
  const [approverReason, setApproverReason] = useState("");
  const [approverAuthorizationAssignmentId, setApproverAuthorizationAssignmentId] = useState<string | null>(null);
  const [approverAuthorizationReason, setApproverAuthorizationReason] = useState("");
  const [decisionRationale, setDecisionRationale] = useState("");

  // Planning inputs expose substantive decisions only. IDs, codes and JSON are generated by TTL.
  const [questionId, setQuestionId] = useState("");
  const [hypothesisTitle, setHypothesisTitle] = useState("");
  const [hypothesisText, setHypothesisText] = useState("");
  const [alternativeExplanation, setAlternativeExplanation] = useState("");
  const [testability, setTestability] = useState("TESTABLE");
  const [planTitle, setPlanTitle] = useState("");
  const [planRationale, setPlanRationale] = useState("");
  const [planAssumptions, setPlanAssumptions] = useState("");
  const [planExclusions, setPlanExclusions] = useState("");
  const [amendmentBaseVersion, setAmendmentBaseVersion] = useState<number | null>(null);
  const [amendmentBaseMaxVersion, setAmendmentBaseMaxVersion] = useState<number | null>(null);
  const [selectedWorkplanQuestionIds, setSelectedWorkplanQuestionIds] = useState<string[]>([]);
  const [hypothesisMode, setHypothesisMode] = useState<"REQUIRED" | "NOT_REQUIRED">("NOT_REQUIRED");
  const [hypothesisRationale, setHypothesisRationale] = useState("");
  const [selectedWorkplanHypothesisIds, setSelectedWorkplanHypothesisIds] = useState<string[]>([]);
  const [procedureDrafts, setProcedureDrafts] = useState<ProcedureDraft[]>([newProcedureDraft()]);
  const [milestoneDrafts, setMilestoneDrafts] = useState<MilestoneDraft[]>([newMilestoneDraft()]);
  const [workplanDecisionRationale, setWorkplanDecisionRationale] = useState("");

  function scopePayload() {
    const objective = normalizeIISNarrativeText(scopeObjective);
    const questions = normalizeIISQuestionItems(scopeQuestions);
    const scopeBasisText = normalizeIISNarrativeText(scopeBasis);
    const codes = lines(scopeJurisdictions).map((v) => v.toUpperCase());
    const claimReference = record.claim_id !== null && record.claim_id !== undefined ? {
      claim_id: Number(record.claim_id), version_number: Number(record.version_number),
      composite_snapshot_id: String(record.composite_snapshot_id || ""),
    } : null;
    const mandateRow = bundle?.mandates?.find((item) => Number(item.mandate_version) === Number(bundle.case.current_mandate_version)) || bundle?.mandates?.[0];
    const mandatePayload = readObject(mandateRow?.mandate_payload_json);
    const mandateActivityOptions = authorityStatus === "AUTHORIZED"
      ? stringList(mandateRow?.permitted_activities_json ?? mandatePayload.permitted_activities)
      : lines(permittedActivities);
    const eligibleJurisdictions = authorityStatus === "AUTHORIZED"
      ? (bundle?.jurisdiction_assessments || []).filter((item) => String(item.determination).toUpperCase() === "IN_SCOPE").map((item) => String(item.jurisdiction_code || "").toUpperCase())
      : jurisdictions.filter((item) => item.determination === "IN_SCOPE").map((item) => item.code.trim().toUpperCase());
    const selectedActivities = lines(scopeActivities);
    if (objective.length < 20 || objective.length > 4_000) throw new Error("The scope objective must contain between 20 and 4,000 characters.");
    if (scopeQuestions.some((question) => !normalizeIISNarrativeText(question))) throw new Error("Complete or remove every blank investigation-question card before saving the scope.");
    if (!questions.length || questions.length > 50 || questions.some((question) => question.length < 10 || question.length > 2_000)) throw new Error("Enter between 1 and 50 investigation questions, each containing between 10 and 2,000 characters.");
    const normalizedQuestionKeys = questions.map((question) => question.replace(/\s+/g, " ").toLocaleLowerCase());
    if (new Set(normalizedQuestionKeys).size !== normalizedQuestionKeys.length) throw new Error("Each investigation question must be unique. Combine or remove duplicate question cards.");
    if (!codes.length) throw new Error("Select at least one jurisdiction assessed as In Scope.");
    if (new Set(codes).size !== codes.length) throw new Error("A jurisdiction may be selected only once in the scope.");
    if (codes.some((code) => !eligibleJurisdictions.includes(code))) throw new Error("Scope can include only jurisdictions assessed as In Scope.");
    if (!selectedActivities.length || selectedActivities.some((activity) => activity.length < 2)) throw new Error("Select at least one valid permitted activity from the mandate.");
    if (new Set(selectedActivities).size !== selectedActivities.length) throw new Error("A permitted activity may be selected only once.");
    if (selectedActivities.some((activity) => !mandateActivityOptions.includes(activity))) throw new Error("Every scope activity must be within the current mandate.");
    if (scopeBasisText.length < 12 || scopeBasisText.length > 4_000) throw new Error("The scope boundary rationale must contain between 12 and 4,000 characters.");
    const includedMatterTypes = lines(matterTypes);
    const caseMatterType = textValue(record.case_type).trim();
    if (!includedMatterTypes.length && caseMatterType) includedMatterTypes.push(caseMatterType);
    if (!includedMatterTypes.length) throw new Error("This case has no recorded matter type. Add at least one matter type under Optional scope details.");
    if (includedMatterTypes.some((item) => item.length < 2)) throw new Error("Each included matter type must contain at least two characters.");
    return {
      objective, questions,
      included_subjects: [{ ...subject, type: String(subject.type || "").toUpperCase(), id: String(subject.id || "") }],
      claim_reference: claimReference, jurisdictions: codes,
      time_window: (() => { const startAt = iso(scopeStart); const endAt = iso(scopeEnd); if (new Date(endAt).getTime() <= new Date(startAt).getTime()) throw new Error("The scope period end must be later than its start."); return { start_at: startAt, end_at: endAt }; })(),
      included_matter_types: Array.from(new Set([...(record.case_type ? [String(record.case_type)] : []), ...includedMatterTypes])), permitted_activities: selectedActivities,
      excluded_matters: lines(scopeExcluded), limitations: lines(scopeLimitations), basis: scopeBasisText,
    };
  }
  function validateJurisdictions() {
    if (!subject.type || !subject.id) throw new Error("The canonical case record does not expose a valid primary subject reference (type and ID). Review the case record before creating authority scope.");
    if (record.claim_id !== null && record.claim_id !== undefined && (!record.version_number || !record.composite_snapshot_id)) throw new Error("The case-linked claim snapshot is incomplete; IIS requires the exact claim, version and composite snapshot reference.");
    if (!authorityReference.trim() || !authorityIssuer.trim()) throw new Error("Enter the authority instrument reference and issuing body before assessing jurisdictions.");
    if (!jurisdictions.length) throw new Error("Add at least one jurisdiction assessment.");
    const codes = jurisdictions.map((item) => item.code.trim().toUpperCase());
    if (codes.some((code) => !/^[A-Z0-9][A-Z0-9._-]{1,31}$/.test(code))) throw new Error("Each jurisdiction needs a valid code of at least two characters.");
    if (new Set(codes).size !== codes.length) throw new Error("Each jurisdiction code must be unique within this authority package.");
    if (jurisdictions.some((item) => !item.name.trim() || !item.rationale.trim())) throw new Error("Complete the jurisdiction name and assessment rationale for every jurisdiction.");
    if (jurisdictions.some((item) => !item.useMandateBasis && (!item.reference.trim() || !item.issuer.trim()))) throw new Error("A jurisdiction using a separate basis needs its own reference ID and issuer.");
    const inScope = jurisdictions.filter((item) => item.determination === "IN_SCOPE").map((item) => item.code.trim().toUpperCase()).filter(Boolean);
    const selected = lines(scopeJurisdictions).map((value) => value.toUpperCase());
    if (!inScope.length) throw new Error("At least one jurisdiction must be explicitly determined In Scope.");
    if (!selected.length) throw new Error("Select at least one In Scope jurisdiction for the initial investigation scope.");
    if (selected.some((code) => !inScope.includes(code))) throw new Error("Every jurisdiction included in scope must have an In Scope assessment.");
    return jurisdictions.map((item) => ({
      jurisdiction_code: item.code.trim().toUpperCase(), jurisdiction_name: item.name.trim(), determination: item.determination,
      rationale: item.rationale.trim(), basis_reference: {
        type: item.useMandateBasis ? authorityType : item.basisType,
        reference_id: item.useMandateBasis ? authorityReference.trim() : item.reference.trim(),
        issuer: item.useMandateBasis ? authorityIssuer.trim() : item.issuer.trim(),
      },
    }));
  }
  async function runAction(
    action: () => Promise<unknown>,
    done: string,
    actionKey = "general-operation",
    pendingLabel = "Processing IIS request…",
  ): Promise<boolean> {
    if (busy) return false;
    setBusy(true); setBusyActionKey(actionKey); setNotice(pendingLabel); setSuccess(false);
    try {
      await action();
      setNotice(done); setSuccess(true);
      const refreshed = await refresh();
      if (!refreshed) {
        setNotice(`${done} The server accepted the action, but the latest authority register could not be reloaded. Do not repeat the decision; use the page retry control to reconcile the recorded status.`);
        setSuccess(false);
      }
      return true;
    } catch (e) {
      setNotice(showError(e)); setSuccess(false);
      return false;
    } finally {
      setBusy(false);
      setBusyActionKey(null);
    }
  }

  async function reconcileWorkplanSubmission(version: number, requestAccepted: boolean, originalError?: unknown): Promise<boolean> {
    try {
      // Read the persisted lifecycle from the server. In particular, a 409 may
      // mean the first POST committed and a stale client attempted it again.
      const latest = await institutionalInvestigationV2Api.getPlanningBundle(apiContext);
      setPlanning(latest);
      setPlanningLoadError(null);
      const persisted = (latest.workplans || []).find((item) => Number(item.version_number) === version);
      const status = String(persisted?.status || "").toUpperCase();

      if (persisted && status && status !== "DRAFT") {
        if (requestAccepted && status === "SUBMITTED") {
          setNotice(`Workplan v${version} submitted. The register now reflects SUBMITTED; the next step is independent review.`);
        } else if (!requestAccepted && status === "SUBMITTED") {
          setNotice(`Workplan v${version} was already submitted. The server register has been refreshed; no further submission is required.`);
        } else {
          setNotice(`Workplan v${version} has already advanced to ${formatIISLabel(status)}. The server register has been refreshed; no duplicate submission was made.`);
        }
        setSuccess(true);
        onCaseRefresh();
        return true;
      }

      setNotice(originalError ? showError(originalError) : `The submission response was received, but Workplan v${version} remains ${status || "in an unknown state"}. Review the register before taking another action.`);
      setSuccess(false);
      onCaseRefresh();
      return false;
    } catch (refreshError) {
      setPlanningLoadError(refreshError);
      const original = originalError ? ` Original response: ${showError(originalError)}.` : "";
      setNotice(`The submission outcome could not be reconciled because the latest workplan register could not be retrieved. Do not submit again until the register is refreshed.${original} Refresh error: ${showError(refreshError)}`);
      setSuccess(false);
      return false;
    }
  }

  async function submitWorkplanVersion(version: number): Promise<boolean> {
    // A ref provides a synchronous in-flight guard; React state alone can be
    // updated after two rapid click events have already entered the handler.
    if (busy || workplanSubmitInFlightRef.current.size > 0) return false;
    workplanSubmitInFlightRef.current.add(version);
    const actionKey = `workplan:${version}:submit`;
    setBusy(true);
    setBusyActionKey(actionKey);
    setNotice(`Submitting workplan v${version}…`);
    setSuccess(false);
    try {
      await institutionalInvestigationV2Api.submitWorkplan(apiContext, version);
      return await reconcileWorkplanSubmission(version, true);
    } catch (submitError) {
      // Any error is reconciled against the persisted server state. This
      // handles a committed POST whose response was lost, as well as 409
      // duplicate attempts, without weakening the backend lifecycle guard.
      return await reconcileWorkplanSubmission(version, false, submitError);
    } finally {
      workplanSubmitInFlightRef.current.delete(version);
      setBusy(false);
      setBusyActionKey(null);
    }
  }

  function applyScopeDecisionResult(response: unknown, requestedVersion: number) {
    const payload = readObject(response);
    const decision = readObject(payload.scope_decision);
    const decidedVersion = Number(decision.version_number);
    const status = textValue(decision.status).toUpperCase();
    if (decidedVersion !== requestedVersion || !["APPROVED", "REJECTED"].includes(status)) return;

    // The decision endpoint returns the committed lifecycle status. Reflect it
    // immediately, then runAction performs a fresh server read for full detail.
    setBundle((current) => {
      if (!current) return current;
      const nextCase = decision.current_scope_version === null || decision.current_scope_version === undefined
        ? current.case
        : { ...current.case, current_scope_version: Number(decision.current_scope_version) };
      return {
        ...current,
        case: nextCase,
        scope_versions: current.scope_versions.map((scope) => {
          if (Number(scope.version_number) === requestedVersion) return { ...scope, status };
          if (status === "APPROVED" && String(scope.status || "").toUpperCase() === "APPROVED") {
            return { ...scope, status: "SUPERSEDED" };
          }
          return scope;
        }),
      };
    });
  }

  async function decideScopeVersion(version: number, decision: "APPROVE" | "REJECT") {
    const response = await institutionalInvestigationV2Api.decideScopeAmendment(apiContext, version, {
      decision,
      rationale: decisionRationale,
    });
    applyScopeDecisionResult(response, version);
    return response;
  }

  async function runScopeDecision(version: number, decision: "APPROVE" | "REJECT"): Promise<boolean> {
    // A dedicated in-flight guard prevents duplicate scope decisions while the
    // server mutation and ordered authority/case refresh are still running.
    if (busy || scopeDecisionPending) return false;
    const verb = decision === "APPROVE" ? "Approving" : "Rejecting";
    const completed = decision === "APPROVE"
      ? `Scope Version ${version} approved; effective scope pointer updated.`
      : `Scope Version ${version} rejected; prior approved scope remains effective.`;

    setScopeDecisionPending({ version, decision });
    setScopeDecisionFeedback({ version, message: `${verb} version ${version}…`, tone: "pending" });
    setBusy(true);
    setBusyActionKey(`scope-decision:${version}:${decision}`);
    setNotice(`${verb} Scope Version ${version}…`);
    setSuccess(false);
    try {
      await decideScopeVersion(version, decision);
      setNotice(completed);
      setSuccess(true);
      setScopeDecisionFeedback({ version, message: `${completed} Refreshing the scope register…`, tone: "pending" });

      // Preserve the proven refresh ordering: reload the authority bundle first,
      // then refresh the outer case projection. Do not replace this with a
      // fire-and-forget refresh or a client-only status assumption.
      const refreshed = await refresh();
      if (!refreshed) {
        const message = `${completed} The server accepted the action, but the latest authority register could not be reloaded. Do not repeat the decision; use the page retry control to reconcile the recorded status.`;
        setNotice(message);
        setSuccess(false);
        setScopeDecisionFeedback({ version, message, tone: "warning" });
      } else {
        setScopeDecisionFeedback({ version, message: `${completed} Scope register refreshed.`, tone: "success" });
      }
      return true;
    } catch (error) {
      const message = showError(error);
      setNotice(message);
      setSuccess(false);
      setScopeDecisionFeedback({
        version,
        message: `${decision === "APPROVE" ? "Approval" : "Rejection"} of scope version ${version} failed: ${message}`,
        tone: "error",
      });
      return false;
    } finally {
      setBusy(false);
      setBusyActionKey(null);
      setScopeDecisionPending(null);
    }
  }

  async function assignAuthorityApprover(event: FormEvent) {
    event.preventDefault();
    const approverId = Number(approverUserId);
    if (!Number.isSafeInteger(approverId) || approverId <= 0) {
      setNotice("Enter a valid positive internal user ID.");
      setSuccess(false);
      return;
    }
    let assignment: IISRecordPayload | null = null;
    const completed = await runAction(async () => {
      const response = await institutionalInvestigationV2Api.assignAuthorityApprover(apiContext, {
        approver_user_id: approverId,
        assignment_reason: approverReason,
      });
      assignment = response.authority_approver_assignment;
    }, "The server accepted the approver assignment. The register is refreshing from persisted case records.", "assign-authority-approver", "Assigning independent approver…");
    if (completed) {
      setApproverUserId("");
      setApproverReason("");
      const assignmentId = assignment ? String((assignment as AnyRecord).assignment_id || "") : "";
      setNotice(assignmentId
        ? `Approver ${approverId} assignment confirmed: ${assignmentId}. The persistent register has been refreshed.`
        : `Approver ${approverId} assignment accepted. The persistent register has been refreshed.`);
      setSuccess(true);
    }
  }

  async function reconcileAuthorityApproverAuthorization(assignmentId: string) {
    const reason = approverAuthorizationReason.trim();
    if (reason.length < 16 || reason.length > 2000) {
      setNotice("Authorization reconciliation reason must contain between 16 and 2,000 characters.");
      setSuccess(false);
      return;
    }
    const completed = await runAction(async () => {
      await institutionalInvestigationV2Api.reconcileAuthorityApproverAuthorization(apiContext, assignmentId, { reason });
    }, "The existing Approver assignment now has the required investigation-scoped decision grants. The authorization register has been refreshed.", "reconcile-approver-grants", "Reconciling case-scoped decision grants…");
    if (completed) {
      setApproverAuthorizationAssignmentId(null);
      setApproverAuthorizationReason("");
    }
  }

  async function revokeAuthorityApprover(assignmentId: string) {
    const reason = revocationReason.trim();
    if (reason.length < 16 || reason.length > 2000) {
      setNotice("Revocation reason must contain between 16 and 2,000 characters.");
      setSuccess(false);
      return;
    }
    const completed = await runAction(async () => {
      await institutionalInvestigationV2Api.revokeAuthorityApprover(apiContext, assignmentId, {
        revocation_reason: reason,
      });
    }, "Approver assignment revoked. The original assignment and revocation event remain in the case record.", `revoke-approver:${assignmentId}`, "Revoking approver assignment…");
    if (completed) {
      setRevokingAssignmentId(null);
      setRevocationReason("");
    }
  }

  async function submitInitialAuthorityPackage() {
    if (!designatedApproverAssignmentId) throw new Error("Select one eligible approver for this authority package.");
    if (designationReason.trim().length < 16 || designationReason.trim().length > 2000) {
      throw new Error("Designation reason must contain between 16 and 2,000 characters.");
    }
    await institutionalInvestigationV2Api.submitAuthorityPackage(apiContext, {
      mandate_version: mandateVersion,
      scope_version: scopeVersion,
      designated_approver_assignment_id: designatedApproverAssignmentId,
      designation_reason: designationReason.trim(),
    });
    setDesignationReason("");
  }

  async function designateOrReassignSubmittedApprover() {
    if (!designatedApproverAssignmentId) throw new Error("Select one eligible approver from the register.");
    if (designationReason.trim().length < 16 || designationReason.trim().length > 2000) {
      throw new Error("Designation or reassignment reason must contain between 16 and 2,000 characters.");
    }
    await institutionalInvestigationV2Api.designateAuthorityApprover(apiContext, {
      mandate_version: mandateVersion,
      scope_version: scopeVersion,
      assignment_id: designatedApproverAssignmentId,
      designation_reason: designationReason.trim(),
    });
    setDesignationReason("");
  }

  async function createInitialPackage(event: FormEvent) {
    event.preventDefault();
    await runAction(async () => {
      if (mandateTitle.trim().length < 5) throw new Error("The mandate title must contain at least 5 characters.");
      if (authorityPurpose.trim().length < 12) throw new Error("The mandate purpose must contain at least 12 characters.");
      const activityItems = lines(permittedActivities);
      if (!activityItems.length || activityItems.some((item) => item.length < 2)) throw new Error("Enter at least one permitted activity, each containing at least two characters.");
      if (effectiveTo && new Date(effectiveTo).getTime() <= new Date(effectiveFrom).getTime()) throw new Error("The authority effective-to date must be later than effective-from.");
      const assessments = validateJurisdictions();
      const scope = scopePayload();
      await institutionalInvestigationV2Api.createAuthorityPackage(apiContext, {
        mandate: {
          title: mandateTitle.trim(), authority_type: authorityType,
          authority_basis: { type: authorityType, reference_id: authorityReference.trim(), issuer: authorityIssuer.trim(), issued_at: iso(issuedAt), effective_from: iso(effectiveFrom), effective_to: effectiveTo ? iso(effectiveTo) : null },
          purpose: authorityPurpose.trim(), permitted_activities: lines(permittedActivities), limitations: lines(mandateLimitations), objectives: lines(mandateObjectives),
        }, jurisdiction_assessments: assessments, scope,
        idempotency_key: makeIISIdempotencyKey("authority-package-create"),
      });
    }, "Initial mandate and scope draft created. It is not yet approved or authority to investigate.", "create-authority-draft", "Creating authority and scope draft…");
  }

  async function createAmendment(event: FormEvent) {
    event.preventDefault();
    await runAction(async () => {
      const scope = scopePayload();
      await institutionalInvestigationV2Api.createScopeAmendment(apiContext, { scope, change_reason: amendmentReason.trim(), idempotency_key: makeIISIdempotencyKey("scope-amendment-create") });
    }, "New immutable scope version drafted. The existing approved scope remains effective until independent approval.", "create-scope-amendment", "Creating scope amendment draft…");
  }

  async function materializeApprovedScopeQuestions() {
    let created = 0;
    const completed = await runAction(async () => {
      const response = await institutionalInvestigationV2Api.materializeScopeQuestions(apiContext);
      created = Number(readObject(response.materialization).created_count || 0);
    }, "Approved-scope question materialization completed. The register is refreshing from persisted records.", "materialize-scope-questions", "Materializing approved questions…");
    if (completed) {
      setNotice(created
        ? `TTL created ${created} missing approved-scope question record(s).`
        : "All approved-scope questions were already materialized. No duplicate records were created.");
      setSuccess(true);
    }
  }

  async function createHypothesis(event: FormEvent) {
    event.preventDefault();
    const created = await runAction(async () => {
      if (!questionId) throw new Error("Select an active question from the approved-scope question register.");
      await institutionalInvestigationV2Api.createHypothesis(apiContext, {
        question_id: questionId, title: hypothesisTitle, hypothesis_text: hypothesisText,
        alternative_explanation: alternativeExplanation, assumptions: [], testability,
        idempotency_key: makeIISIdempotencyKey("hypothesis-create"),
      });
    }, "Hypothesis recorded as PROPOSED. TTL generated its reference and linked it to the selected approved-scope question.", "create-hypothesis", "Recording hypothesis…");
    if (created) { setHypothesisTitle(""); setHypothesisText(""); setAlternativeExplanation(""); setQuestionId(""); }
  }

  function updateProcedure(index: number, patch: Partial<ProcedureDraft>) {
    setProcedureDrafts((current) => current.map((item, itemIndex) => itemIndex === index ? { ...item, ...patch } : item));
  }
  function updateWorkplanQuestions(values: string[]) {
    setSelectedWorkplanQuestionIds(values);
    const allowedHypotheses = new Set(activeScopeHypotheses
      .filter((hypothesis) => values.includes(String(hypothesis.question_id)))
      .map((hypothesis) => String(hypothesis.hypothesis_id)));
    setSelectedWorkplanHypothesisIds((current) => current.filter((id) => allowedHypotheses.has(id)));
    setProcedureDrafts((current) => current.map((procedure) => ({
      ...procedure,
      questionIds: procedure.questionIds === null ? null : procedure.questionIds.filter((id) => values.includes(id)),
      hypothesisIds: procedure.hypothesisIds === null ? null : procedure.hypothesisIds.filter((id) => allowedHypotheses.has(id)),
    })));
  }
  function updateProcedureQuestions(index: number, values: string[]) {
    const allowedHypotheses = new Set(activeScopeHypotheses
      .filter((hypothesis) => values.includes(String(hypothesis.question_id)))
      .map((hypothesis) => String(hypothesis.hypothesis_id)));
    setProcedureDrafts((current) => current.map((item, itemIndex) => itemIndex === index ? {
      ...item,
      questionIds: values,
      hypothesisIds: item.hypothesisIds === null ? null : item.hypothesisIds.filter((id) => allowedHypotheses.has(id)),
    } : item));
  }
  function updateMilestone(index: number, patch: Partial<MilestoneDraft>) {
    setMilestoneDrafts((current) => current.map((item, itemIndex) => itemIndex === index ? { ...item, ...patch } : item));
  }
  function removeProcedure(index: number) {
    const removedOrdinal = index + 1;
    setProcedureDrafts((current) => current.filter((_, itemIndex) => itemIndex !== index).map((item) => ({
      ...item,
      dependencies: item.dependencies.flatMap((code) => {
        const match = /^PRO-(\d+)$/.exec(code);
        if (!match) return [code];
        const ordinal = Number(match[1]);
        if (ordinal === removedOrdinal) return [];
        return [ordinal > removedOrdinal ? `PRO-${String(ordinal - 1).padStart(3, "0")}` : code];
      }),
    })));
  }
  function removeMilestone(index: number) {
    const removedOrdinal = index + 1;
    setMilestoneDrafts((current) => current.filter((_, itemIndex) => itemIndex !== index).map((item) => ({
      ...item,
      dependencies: item.dependencies.flatMap((code) => {
        const match = /^MS-(\d+)$/.exec(code);
        if (!match) return [code];
        const ordinal = Number(match[1]);
        if (ordinal === removedOrdinal) return [];
        return [ordinal > removedOrdinal ? `MS-${String(ordinal - 1).padStart(3, "0")}` : code];
      }),
    })));
  }
  function toggleSelected(values: string[], value: string): string[] {
    return values.includes(value) ? values.filter((item) => item !== value) : [...values, value];
  }

  function startSuccessorWorkplanAmendment() {
    const current = planning?.current_approved_workplan;
    const seed = current && typeof current === "object" ? (current as AnyRecord).amendment_seed : null;
    if (!current || !seed || typeof seed !== "object") {
      setNotice("The current approved workplan cannot be loaded as a successor amendment. Refresh planning records or confirm case update authority.");
      setSuccess(false);
      return;
    }
    const source = seed as AnyRecord;
    const nextQuestions = stringList(source.question_ids).filter((id) => currentScopeQuestions.some((question) => String(question.question_id) === id));
    const nextHypotheses = stringList(source.hypothesis_ids).filter((id) => activeScopeHypotheses.some((hypothesis) => String(hypothesis.hypothesis_id) === id));
    const rawProcedures = Array.isArray(source.procedures) ? source.procedures : [];
    const rawMilestones = Array.isArray(source.milestones) ? source.milestones : [];
    if (!nextQuestions.length || !rawProcedures.length || !rawMilestones.length) {
      setNotice("The current approved workplan seed is incomplete for a successor amendment. No partial amendment was loaded.");
      setSuccess(false);
      return;
    }
    const mappedProcedures: ProcedureDraft[] = rawProcedures.map((raw) => {
      const item = readObject(raw);
      return {
        title: textValue(item.title), method: textValue(item.method),
        permittedActivity: textValue(item.permitted_activity),
        questionIds: stringList(item.question_ids), hypothesisIds: stringList(item.hypothesis_ids),
        evidenceNeeds: stringList(item.evidence_needs).join("\n"),
        expectedOutput: textValue(item.expected_output), ownerAssignmentId: textValue(item.owner_assignment_id),
        dueAt: toDateTimeLocal(item.due_at), dependencies: stringList(item.dependencies),
        supportedArtifactTypes: stringList(item.supported_artifact_types),
      };
    });
    const mappedMilestones: MilestoneDraft[] = rawMilestones.map((raw) => {
      const item = readObject(raw);
      return {
        title: textValue(item.title), description: textValue(item.description),
        ownerAssignmentId: textValue(item.owner_assignment_id), dueAt: toDateTimeLocal(item.due_at),
        acceptanceCriteria: stringList(item.acceptance_criteria).join("\n"),
        dependencies: stringList(item.dependencies),
      };
    });
    const version = Number((current as AnyRecord).version_number);
    const existingVersions = (planning?.workplans || []).map((item) => Number(item.version_number)).filter((value) => Number.isInteger(value) && value > 0);
    const maxVersion = Math.max(version, ...existingVersions);
    if (!Number.isInteger(version) || version < 1 || !Number.isInteger(maxVersion) || maxVersion < version) {
      setNotice("The current approved workplan version is invalid. Refresh before starting an amendment.");
      setSuccess(false);
      return;
    }
    setPlanTitle(textValue(source.title));
    setPlanRationale("");
    setPlanAssumptions(stringList(source.assumptions).join("\n"));
    setPlanExclusions(stringList(source.exclusions).join("\n"));
    setSelectedWorkplanQuestionIds(nextQuestions);
    setSelectedWorkplanHypothesisIds(nextHypotheses);
    const mode = textValue(source.hypothesis_mode, nextHypotheses.length ? "REQUIRED" : "NOT_REQUIRED").toUpperCase();
    setHypothesisMode(mode === "REQUIRED" && nextHypotheses.length ? "REQUIRED" : "NOT_REQUIRED");
    setHypothesisRationale(textValue(source.hypothesis_rationale));
    setProcedureDrafts(mappedProcedures);
    setMilestoneDrafts(mappedMilestones);
    setAmendmentBaseVersion(version);
    setAmendmentBaseMaxVersion(maxVersion);
    setPlanRationale("");
    setNotice(`Successor amendment prepared from approved workplan v${version}. TTL will create the next sequence version (v${maxVersion + 1}); the approved v${version} remains effective until independent review and approval.`);
    setSuccess(true);
  }

  async function createPlan(event: FormEvent) {
    event.preventDefault();
    await runAction(async () => {
      if (amendmentBaseVersion !== null && Number(planning?.current_workplan_version) !== amendmentBaseVersion) {
        throw new Error("The approved workplan changed after this successor amendment was prepared. Refresh planning records and start a new amendment from the current approved version.");
      }
      if (amendmentBaseMaxVersion !== null) {
        const latestSequenceVersion = Math.max(amendmentBaseVersion || 0, ...(planning?.workplans || []).map((item) => Number(item.version_number)).filter((value) => Number.isInteger(value) && value > 0));
        if (latestSequenceVersion !== amendmentBaseMaxVersion) throw new Error("A workplan version was added after this successor amendment was prepared. Refresh planning records and review the existing draft before creating another successor.");
      }
      const objectives = [String(activeScope.objective || "").trim()].filter(Boolean);
      const questionIds = selectedWorkplanQuestionIds.filter((id) => currentScopeQuestions.some((question) => String(question.question_id) === id));
      const hypothesisIds = hypothesisMode === "REQUIRED"
        ? selectedWorkplanHypothesisIds.filter((id) => activeScopeHypotheses.some((hypothesis) => String(hypothesis.hypothesis_id) === id))
        : [];
      if (!objectives.length) throw new Error("The approved scope objective is unavailable. Reload the approved scope before creating a workplan.");
      if (!questionIds.length) throw new Error("Select at least one question from the current approved scope.");
      if (hypothesisMode === "REQUIRED" && !hypothesisIds.length) throw new Error("Select at least one active hypothesis or choose No hypothesis required.");
      if (hypothesisMode === "NOT_REQUIRED" && hypothesisRationale.trim().length < 16) throw new Error("Explain why a hypothesis is not required (at least 16 characters).");
      if (!procedureDrafts.length || !milestoneDrafts.length) throw new Error("A workplan requires at least one procedure and one milestone.");

      const procedures = procedureDrafts.map((item, index) => {
        const linkedQuestions = (item.questionIds ?? questionIds).filter((id) => questionIds.includes(id));
        const linkedHypotheses = hypothesisMode === "REQUIRED" ? (item.hypothesisIds ?? hypothesisIds).filter((id) => hypothesisIds.includes(id)) : [];
        if (!item.title.trim() || item.title.trim().length < 5) throw new Error(`Procedure ${index + 1}: enter a title of at least 5 characters.`);
        if (item.method.trim().length < 12) throw new Error(`Procedure ${index + 1}: method must contain at least 12 characters.`);
        if (!linkedQuestions.length) throw new Error(`Procedure ${index + 1}: link at least one selected approved-scope question.`);
        if (item.expectedOutput.trim().length < 8) throw new Error(`Procedure ${index + 1}: expected output must contain at least 8 characters.`);
        if (!item.ownerAssignmentId) throw new Error(`Procedure ${index + 1}: select an active operational owner.`);
        return {
          title: item.title.trim(), method: item.method.trim(), permitted_activity: item.permittedActivity, question_ids: linkedQuestions,
          hypothesis_ids: linkedHypotheses, evidence_needs: lines(item.evidenceNeeds),
          expected_output: item.expectedOutput.trim(), owner_assignment_id: item.ownerAssignmentId,
          due_at: iso(item.dueAt), dependencies: item.dependencies, sequence: index + 1,
          supported_artifact_types: item.supportedArtifactTypes,
        };
      });
      const milestones = milestoneDrafts.map((item, index) => {
        const acceptanceCriteria = lines(item.acceptanceCriteria);
        if (!item.title.trim() || item.title.trim().length < 5) throw new Error(`Milestone ${index + 1}: enter a title of at least 5 characters.`);
        if (item.description.trim().length < 8) throw new Error(`Milestone ${index + 1}: description must contain at least 8 characters.`);
        if (!item.ownerAssignmentId) throw new Error(`Milestone ${index + 1}: select an active operational owner.`);
        if (!acceptanceCriteria.length) throw new Error(`Milestone ${index + 1}: add at least one acceptance criterion.`);
        return {
          title: item.title.trim(), description: item.description.trim(),
          owner_assignment_id: item.ownerAssignmentId, due_at: iso(item.dueAt),
          acceptance_criteria: acceptanceCriteria, dependencies: item.dependencies, sequence: index + 1,
        };
      });
      await institutionalInvestigationV2Api.createWorkplan(apiContext, {
        title: planTitle, rationale: planRationale, objectives, assumptions: lines(planAssumptions), exclusions: lines(planExclusions),
        question_ids: questionIds, hypothesis_ids: hypothesisIds,
        hypothesis_mode: hypothesisMode,
        hypothesis_rationale: hypothesisMode === "NOT_REQUIRED" ? hypothesisRationale.trim() : "",
        procedures, milestones, idempotency_key: makeIISIdempotencyKey("workplan-create"),
      });
    }, amendmentBaseVersion !== null ? `Successor workplan draft created from v${amendmentBaseVersion}. The prior approved version remains effective until independent review and approval.` : "Immutable workplan draft created. TTL generated all record references and structured the procedures and milestones. It must pass submission, independent review and independent approval.", "create-workplan", "Creating workplan draft…");
  }

  if (loading) return <IISLoadingState label="Loading authority, scope and planning records" />;
  if (error) {
    const kind = classifyIISFailure(error);
    if (kind === "access_denied") return <IISAccessDeniedState title="Authority and planning access denied" error={error} />;
    if (kind === "authentication") return <IISAuthenticationState />;
    return (
      <IISErrorState
        message={showError(error)}
        onRetry={async () => {
          await load();
        }}
      />
    );
  }
  if (!bundle) {
    return (
      <IISErrorState
        message="Authority bundle is unavailable."
        onRetry={async () => {
          await load();
        }}
      />
    );
  }

  const approved = authorityStatus === "AUTHORIZED";
  const currentMandate = bundle.mandates.find((m) => Number(m.mandate_version) === Number(bundle.case.current_mandate_version)) || latestMandate;
  const availableInScope = bundle.jurisdiction_assessments.filter((j) => String(j.determination).toUpperCase() === "IN_SCOPE");

  return <div className="space-y-5">
    <section className="overflow-hidden rounded-2xl border border-[#D5E3EF] bg-white shadow-[0_8px_28px_rgba(15,39,71,0.06)]">
      <div className="bg-gradient-to-r from-[#102B49] via-[#17476C] to-[#087EAA] px-5 py-4 text-white"><div className="text-[10px] font-bold uppercase tracking-[0.18em] text-[#A9DDF0]">Institutional Investigation Centre · IIS-02</div><h2 className="mt-1 text-lg font-semibold">Authority, Scope &amp; Planning</h2><p className="mt-1 max-w-3xl text-xs leading-5 text-slate-200">Establish the authority basis, assess jurisdiction and define a bounded scope before investigative activity can be authorized.</p></div>
      <div className="p-5">
      <SectionTitle eyebrow="Authority governance" title="Authority, mandate, jurisdiction and investigation scope" description="This workflow records the asserted authority basis and its provenance. It does not issue a legal opinion or independently determine legal validity." />
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="rounded-xl border border-[#DCE7F1] bg-[#F3F8FC] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Case status</div><div className="mt-1 text-sm font-semibold text-slate-800">{formatIISLabel(record.status || "Not recorded")}</div></div>
        <div className="rounded-xl border border-[#DCE7F1] bg-[#F3F8FC] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Authority status</div><div className="mt-1 text-sm font-semibold text-slate-800">{formatIISLabel(authorityStatus)}</div></div>
        <div className="rounded-xl border border-[#DCE7F1] bg-[#F3F8FC] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Effective scope version</div><div className="mt-1 text-sm font-semibold text-slate-800">{bundle.case.current_scope_version || "None"}</div></div>
      </div>
      {!approved ? <div className="mt-4 space-y-4">
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">The case remains <strong>Authorization Pending</strong> until an independent approver approves the initial authority package and scope. Intake acceptance and draft creation do not authorize investigative work.</div>
        {(!latestMandate || authorityStatus === "REJECTED") ? <form onSubmit={createInitialPackage} className="space-y-5 rounded-2xl border border-[#D7E4F0] bg-white p-5 shadow-[0_8px_28px_rgba(15,39,71,0.05)]">
          <div className="rounded-xl bg-[#102B49] px-4 py-3 text-white">
            <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-[#9ED8F0]">Step 1 · Authority basis</div>
            <div className="mt-1 text-base font-semibold">Create initial authority package</div>
            <p className="mt-1 text-xs leading-5 text-slate-200">Record the instrument that authorizes this review, who issued it and the period it covers. IIS records the assertion and provenance; it does not determine legal validity.</p>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            <Field label="Mandate title" value={mandateTitle} onChange={setMandateTitle} required placeholder="e.g. Internal reporting discrepancy review" />
            <label className="block"><span className={label}>Authority type *</span><select className={input} value={authorityType} onChange={(e) => { setAuthorityType(e.target.value); setJurisdictions((rows) => rows.map((row) => ({...row,basisType:e.target.value}))); }}><option value="INTERNAL_GOVERNANCE">{formatIISLabel("INTERNAL_GOVERNANCE")}</option><option value="BOARD_RESOLUTION">{formatIISLabel("BOARD_RESOLUTION")}</option><option value="DELEGATED_AUTHORITY">{formatIISLabel("DELEGATED_AUTHORITY")}</option><option value="CONTRACTUAL">{formatIISLabel("CONTRACTUAL")}</option><option value="REGULATORY">{formatIISLabel("REGULATORY")}</option><option value="STATUTORY">{formatIISLabel("STATUTORY")}</option><option value="OTHER">Other</option></select></label>
            <Field label="Authority reference ID" value={authorityReference} onChange={setAuthorityReference} required placeholder="Reference printed on the resolution or instrument" />
            <Field label="Issuing authority" value={authorityIssuer} onChange={setAuthorityIssuer} required placeholder="Board, committee, regulator or delegated office" />
            <Field label="Issue date and time (local)" type="datetime-local" value={issuedAt} onChange={setIssuedAt} required />
            <Field label="Effective from (local)" type="datetime-local" value={effectiveFrom} onChange={setEffectiveFrom} required />
            <Field label="Effective until (optional)" type="datetime-local" value={effectiveTo} onChange={setEffectiveTo} />
          </div>
          <Field label="Mandate purpose" value={authorityPurpose} onChange={setAuthorityPurpose} rows={4} required placeholder="Why is this review being authorized?" />
          <Field label="Permitted activities (one per line)" value={permittedActivities} onChange={setPermittedActivities} rows={3} required placeholder="Review internal records
Interview assigned personnel" />
          <details className="rounded-xl border border-[#DCE7F1] bg-[#F7FAFD] p-3">
            <summary className="cursor-pointer text-xs font-semibold text-[#244B6A]">Optional mandate details — limitations and objectives</summary>
            <div className="mt-3 grid gap-3 md:grid-cols-2"><Field label="Mandate limitations (one per line)" value={mandateLimitations} onChange={setMandateLimitations} rows={3} /><Field label="Mandate objectives (one per line)" value={mandateObjectives} onChange={setMandateObjectives} rows={3} /></div>
          </details>

          <section className="space-y-3 rounded-xl border border-[#DCE7F1] p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div><div className="text-[10px] font-bold uppercase tracking-[0.15em] text-[#17658D]">Step 2 · Jurisdiction</div><h4 className="mt-1 text-sm font-semibold text-[#102B49]">Jurisdiction assessments</h4><p className="mt-1 max-w-3xl text-xs leading-5 text-[#5C7288]">Assess each jurisdiction once. By default, the mandate reference and issuing authority above are reused as the jurisdiction basis; provide a separate basis only where the source instrument differs.</p></div>
              <button type="button" className={secondary} onClick={() => setJurisdictions((rows) => [...rows, {code:"",name:"",determination:"UNDETERMINED",rationale:"",basisType:authorityType,reference:"",issuer:authorityIssuer,useMandateBasis:true}])}>Add jurisdiction</button>
            </div>
            <div className="space-y-3">{jurisdictions.map((item, index) => <div key={index} className="rounded-xl border border-[#E1EAF2] bg-[#FBFDFF] p-3">
              <div className="mb-3 flex items-center justify-between"><span className="text-xs font-semibold text-[#244B6A]">Jurisdiction {index + 1}</span>{jurisdictions.length > 1 ? <button type="button" className="text-xs font-medium text-rose-700 underline" onClick={() => setJurisdictions((rows) => rows.filter((_, rowIndex) => rowIndex !== index))}>Remove</button> : null}</div>
              <div className="grid gap-3 md:grid-cols-3">
                <Field label="Jurisdiction code" value={item.code} onChange={(value) => { const nextCode = value.toUpperCase(); const oldCode = item.code.trim().toUpperCase(); setJurisdictions((rows) => rows.map((row, rowIndex) => rowIndex === index ? {...row,code:nextCode} : row)); if (oldCode && lines(scopeJurisdictions).includes(oldCode)) setScopeJurisdictions(lines(scopeJurisdictions).filter((code) => code !== oldCode).join("\n")); }} required placeholder="e.g. TZ" />
                <Field label="Jurisdiction name" value={item.name} onChange={(value) => setJurisdictions((rows) => rows.map((row, rowIndex) => rowIndex === index ? {...row,name:value} : row))} required placeholder="Country, state or legal territory" />
                <label className="block"><span className={label}>Assessment</span><select className={input} value={item.determination} onChange={(e) => { const nextDetermination = e.target.value; setJurisdictions((rows) => rows.map((row, rowIndex) => rowIndex === index ? {...row,determination:nextDetermination} : row)); if (nextDetermination !== "IN_SCOPE" && item.code.trim()) setScopeJurisdictions(lines(scopeJurisdictions).filter((code) => code !== item.code.trim().toUpperCase()).join("\n")); }}><option value="IN_SCOPE">In Scope</option><option value="OUT_OF_SCOPE">Out of Scope</option><option value="REQUIRES_EXTERNAL_AUTHORITY">Requires External Authority</option><option value="UNDETERMINED">Undetermined</option></select></label>
                <div className="md:col-span-3"><Field label="Why does the authority extend to this jurisdiction?" value={item.rationale} onChange={(value) => setJurisdictions((rows) => rows.map((row, rowIndex) => rowIndex === index ? {...row,rationale:value} : row))} rows={2} required placeholder="Explain the jurisdictional connection and any boundary or limitation." /></div>
              </div>
              <label className="mt-3 flex items-start gap-2 text-xs text-[#455F78]"><input type="checkbox" checked={item.useMandateBasis} onChange={(e) => setJurisdictions((rows) => rows.map((row, rowIndex) => rowIndex === index ? {...row,useMandateBasis:e.target.checked} : row))} className="mt-0.5 accent-[#1677A8]" /><span>Use the mandate authority reference above as this jurisdiction&apos;s basis</span></label>
              {!item.useMandateBasis ? <div className="mt-3 grid gap-3 rounded-lg border border-amber-200 bg-amber-50/70 p-3 md:grid-cols-3"><label className="block"><span className={label}>Separate basis type</span><select className={input} value={item.basisType} onChange={(e) => setJurisdictions((rows) => rows.map((row, rowIndex) => rowIndex === index ? {...row,basisType:e.target.value} : row))}><option value="INTERNAL_GOVERNANCE">Internal Governance</option><option value="BOARD_RESOLUTION">Board Resolution</option><option value="DELEGATED_AUTHORITY">Delegated Authority</option><option value="CONTRACTUAL">Contractual</option><option value="REGULATORY">Regulatory</option><option value="STATUTORY">Statutory</option><option value="OTHER">Other</option></select></label><Field label="Separate reference ID" value={item.reference} onChange={(value) => setJurisdictions((rows) => rows.map((row, rowIndex) => rowIndex === index ? {...row,reference:value} : row))} required /><Field label="Separate issuer" value={item.issuer} onChange={(value) => setJurisdictions((rows) => rows.map((row, rowIndex) => rowIndex === index ? {...row,issuer:value} : row))} required /></div> : null}
            </div>)}</div>
          </section>

          <section className="space-y-4 rounded-xl border border-[#DCE7F1] p-4">
            <div><div className="text-[10px] font-bold uppercase tracking-[0.15em] text-[#17658D]">Step 3 · Initial scope</div><h4 className="mt-1 text-sm font-semibold text-[#102B49]">Define the investigation boundary</h4><p className="mt-1 text-xs leading-5 text-[#5C7288]">The case subject and claim snapshot are bound automatically. Select only jurisdictions assessed In Scope and activities already permitted by this mandate.</p></div>
            <Field label="Scope objective" value={scopeObjective} onChange={setScopeObjective} rows={4} required placeholder="What is this investigation expected to establish?" />
            <ScopeQuestionEditor questions={scopeQuestions} onChange={setScopeQuestions} disabled={busy} />
            <div className="grid gap-3 md:grid-cols-2">
              <fieldset className="rounded-xl border border-[#E1EAF2] p-3"><legend className="px-1 text-xs font-semibold text-[#18324E]">Jurisdictions included in scope *</legend><div className="space-y-2">{jurisdictions.filter((item) => item.determination === "IN_SCOPE" && item.code.trim()).length ? jurisdictions.filter((item) => item.determination === "IN_SCOPE" && item.code.trim()).map((item, index) => <label key={`${item.code}-${index}`} className="flex items-start gap-2 text-xs text-[#425B73]"><input type="checkbox" checked={lines(scopeJurisdictions).includes(item.code.trim().toUpperCase())} onChange={() => toggleLine(item.code.trim().toUpperCase(), scopeJurisdictions, setScopeJurisdictions)} className="mt-0.5 accent-[#1677A8]" /><span><strong>{item.code.toUpperCase()}</strong> — {item.name}</span></label>) : <p className="text-xs text-amber-800">Add and assess at least one jurisdiction as In Scope above.</p>}</div></fieldset>
              <fieldset className="rounded-xl border border-[#E1EAF2] p-3"><legend className="px-1 text-xs font-semibold text-[#18324E]">Permitted scope activities *</legend><div className="space-y-2">{lines(permittedActivities).length ? lines(permittedActivities).map((activity, index) => <label key={`${activity}-${index}`} className="flex items-start gap-2 text-xs text-[#425B73]"><input type="checkbox" checked={lines(scopeActivities).includes(activity)} onChange={() => toggleLine(activity, scopeActivities, setScopeActivities)} className="mt-0.5 accent-[#1677A8]" /><span>{activity}</span></label>) : <p className="text-xs text-amber-800">Enter mandate-permitted activities above first.</p>}</div></fieldset>
            </div>
            <div className="grid gap-3 md:grid-cols-2"><Field label="Period start (local time)" type="datetime-local" value={scopeStart} onChange={setScopeStart} required /><Field label="Period end (local time)" type="datetime-local" value={scopeEnd} onChange={setScopeEnd} required /></div>
            <Field label="Scope boundary rationale" value={scopeBasis} onChange={setScopeBasis} rows={4} required placeholder="Explain why the selected period, jurisdictions and activities are proportionate to the mandate." />
            <details className="rounded-xl border border-[#E1EAF2] bg-[#F7FAFD] p-3"><summary className="cursor-pointer text-xs font-semibold text-[#244B6A]">Optional scope details — matter types, exclusions and limitations</summary><div className="mt-3 grid gap-3 md:grid-cols-2"><Field label={textValue(record.case_type).trim() ? "Additional matter types (optional)" : "Matter types (required because the case has no recorded type)"} value={matterTypes} onChange={setMatterTypes} rows={2} placeholder="Leave blank to use the case matter type when one is recorded" /><Field label="Excluded matters (one per line)" value={scopeExcluded} onChange={setScopeExcluded} rows={2} /><Field label="Scope limitations (one per line)" value={scopeLimitations} onChange={setScopeLimitations} rows={2} /></div></details>
            <div className="rounded-xl border border-[#D5E6F1] bg-[#F0F8FC] p-3 text-xs leading-5 text-[#355670]">Primary subject bound to this case: <strong>{formatIISLabel(String(subject.type || "Type missing"))} / {String(subject.id || "ID missing")}</strong>{record.claim_id ? ` · Claim ${record.claim_id}, version ${record.version_number}, snapshot ${record.composite_snapshot_id || "missing"}` : " · Non-claim-linked case"}. The exact case reference is inserted automatically and cannot be substituted here.</div>
          </section>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#DCE7F1] pt-4"><p className="max-w-2xl text-xs leading-5 text-[#657B90]">Creating this draft does not approve authority or permit investigative work. An independent approver must decide the package.</p><IISActionButton pending={busyActionKey === "create-authority-draft"} pendingLabel="Creating authority and scope draft…" disabled={busy} className={button} type="submit">Create authority and scope draft</IISActionButton></div>
        </form> : <div className="space-y-3">
          <div className="text-sm font-semibold text-slate-900">Authority package status: {formatIISLabel(authorityStatus)}</div>
          <RecordList title="Mandate versions" records={bundle.mandates as AnyRecord[]} empty="No mandate version is recorded." />
          <RecordList title="Scope versions" records={bundle.scope_versions as AnyRecord[]} empty="No scope version is recorded." />
          <RecordList title="Jurisdiction assessments" records={bundle.jurisdiction_assessments as AnyRecord[]} empty="No jurisdiction assessments are recorded." />
          <RecordList title="Authority decision history" records={bundle.decisions as AnyRecord[]} empty="No authority decision has been recorded." />
        </div>}
        {latestMandate ? <div className="space-y-3">
          {authorityStatus !== "AUTHORIZED" ? <form className="rounded-2xl border border-[#D8E4F0] bg-white p-5 shadow-[0_8px_28px_rgba(15,39,71,0.04)]" onSubmit={assignAuthorityApprover}>
            <SectionTitle eyebrow="Independent decision control" title="Assign independent authority approver" description="The server verifies an active workspace member with IIS Read Only base access, separation of duties, case clearance and conflict restrictions. Assignment-linked decision grants are issued within this investigation only." />
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Internal user ID" value={approverUserId} onChange={setApproverUserId} type="number" required />
              <Field label="Assignment reason" value={approverReason} onChange={setApproverReason} rows={2} required />
            </div>
            <IISActionButton pending={busyActionKey === "assign-authority-approver"} pendingLabel="Assigning approver…" disabled={busy} className={`${button} mt-3`} type="submit">Assign approver</IISActionButton>
          </form> : null}

          <section className="rounded-2xl border border-[#D8E4F0] bg-white p-5 shadow-[0_8px_28px_rgba(15,39,71,0.04)]">
            <SectionTitle eyebrow="Persisted case assignments" title="Independent authority approver register" description="These records are retrieved from the IIS case-access ledger. After case authorization, this register remains available for a Case Manager with MANAGE_CASE authority to reconcile missing investigation-scoped decision grants. The appointed approver cannot self-issue decision capabilities. The backend revalidates the exact assignment, membership, clearance, conflict and separation-of-duties controls." />
            {authorityApprovers.length ? <div className="overflow-x-auto rounded-xl border border-[#DCE7F1]">
              <table className="w-full min-w-[1050px] border-collapse text-left text-sm">
                <thead className="bg-[#EFF5FA] text-[11px] uppercase tracking-[0.08em] text-[#4C6680]">
                  <tr>
                    <th className="px-4 py-3">Appointed approver</th>
                    <th className="px-4 py-3">Assignment status</th>
                    <th className="px-4 py-3">Workspace role</th>
                    <th className="px-4 py-3">Clearance</th>
                    <th className="px-4 py-3">Permitted actions</th>
                    <th className="px-4 py-3">V2 decision authorization</th>
                    <th className="px-4 py-3">Assigned at</th>
                    <th className="px-4 py-3">Record</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5EDF4]">
                  {authorityApprovers.map((approver, index) => {
                    const status = String(approver.assignment_status || "UNKNOWN").toUpperCase();
                    const actions = stringList(approver.actions_json);
                    const isActive = status === "ACTIVE";
                    return <tr key={String(approver.assignment_id || index)} className="align-top">
                      <td className="px-4 py-3">
                        <div className="font-semibold text-[#102B49]">{textValue(approver.display_name, "Name not recorded")}</div>
                        <div className="mt-0.5 text-xs text-[#526B82]">{textValue(approver.email, "Email not recorded")}</div>
                        <div className="mt-1 font-mono text-[11px] text-[#647B90]">Internal user {textValue(approver.principal_id)}</div>
                      </td>
                      <td className="px-4 py-3"><span className={`inline-flex rounded-full border px-2.5 py-1 text-xs font-semibold ${isActive ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-slate-200 bg-slate-50 text-slate-700"}`}>{formatIISLabel(status)}</span></td>
                      <td className="px-4 py-3 text-sm text-[#18324E]">{formatIISLabel(textValue(approver.workspace_role, "Not available"))}</td>
                      <td className="px-4 py-3 text-sm text-[#18324E]">{formatIISLabel(textValue(approver.clearance_level, "Not recorded"))}</td>
                      <td className="px-4 py-3"><div className="flex max-w-[230px] flex-wrap gap-1">{actions.map((action) => <span key={action} className="rounded-md bg-[#EFF5FA] px-2 py-1 text-[11px] font-medium text-[#34536F]">{formatIISLabel(action)}</span>)}</div></td>
                      <td className="px-4 py-3">
                        {approver.authorization_ready === true && approver.decision_grants_ready === true ? (
                          <span className="inline-flex rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800">Case-scoped decision grants active</span>
                        ) : !isActive ? (
                          <span className="text-xs text-slate-500">Inactive assignment</span>
                        ) : approver.workspace_iis_read_ready !== true ? (
                          <div className="max-w-[250px] text-xs leading-5 text-amber-900">{textValue(approver.authorization_block_reason, "Assign this member IIS Read Only base access in Administration V2. Do not grant elevated permissions.")}</div>
                        ) : approver.case_eligibility_ready !== true ? (
                          <div className="max-w-[250px] text-xs leading-5 text-amber-900">{textValue(approver.authorization_block_reason, "The assignment is blocked by membership, conflict, recusal, separation-of-duties or clearance controls.")}</div>
                        ) : (
                          <div className="max-w-[260px] space-y-2">
                            <div className="text-xs leading-5 text-amber-900">{textValue(approver.authorization_block_reason, "The assignment is eligible but still needs its two investigation-scoped decision grants.")}</div>
                            {approverAuthorizationAssignmentId === String(approver.assignment_id) ? <>
                              <label className="block">
                                <span className="mb-1 block text-xs font-semibold text-[#355670]">Reconciliation reason (16–2,000 characters)</span>
                                <textarea rows={3} value={approverAuthorizationReason} onChange={(event) => setApproverAuthorizationReason(event.target.value)} className="w-full rounded-lg border border-[#C9D8E5] bg-white px-2.5 py-2 text-xs text-slate-900 outline-none focus:border-[#2C82AA]" />
                              </label>
                              <div className="flex flex-wrap gap-2">
                                <IISActionButton type="button" className={`${button} min-h-8 px-3 py-1 text-xs`} pending={busyActionKey === "reconcile-approver-grants"} pendingLabel="Reconciling grants…" disabled={busy || approverAuthorizationReason.trim().length < 16 || approverAuthorizationReason.trim().length > 2000} onClick={() => void reconcileAuthorityApproverAuthorization(String(approver.assignment_id))}>Reconcile decision grants</IISActionButton>
                                <button type="button" className={secondary} disabled={busy} onClick={() => { setApproverAuthorizationAssignmentId(null); setApproverAuthorizationReason(""); }}>Cancel</button>
                              </div>
                            </> : <button type="button" className="inline-flex min-h-8 items-center rounded-lg border border-[#B8D5E6] bg-white px-3 py-1.5 text-xs font-semibold text-[#17658D] hover:bg-[#F1F8FC] disabled:opacity-50" disabled={busy} onClick={() => { setApproverAuthorizationAssignmentId(String(approver.assignment_id)); setApproverAuthorizationReason("Link the existing independent APPROVER assignment to its two minimum decision capabilities for this investigation. Preserve the existing case assignment, clearance and separation-of-duties controls."); }}>Reconcile case decision authorization</button>}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3 text-xs leading-5 text-[#526B82]">{approver.assigned_at ? formatIISDateTime(String(approver.assigned_at)) : "Not recorded"}{approver.expires_at ? <div className="mt-1">Expires: {formatIISDateTime(String(approver.expires_at))}</div> : <div className="mt-1">No expiry recorded</div>}</td>
                      <td className="px-4 py-3"><div className="max-w-[280px]"><details><summary className="cursor-pointer text-xs font-semibold text-[#17658D]">View assignment</summary><div className="mt-2 space-y-2 rounded-lg bg-[#F5F8FB] p-3 text-xs leading-5 text-[#355670]"><div><strong>Assignment ID</strong><div className="break-all font-mono">{textValue(approver.assignment_id)}</div></div><div><strong>Assigned by</strong><div>{textValue(approver.assigned_by_user_id)}</div></div><div><strong>Assignment reason</strong><div className="whitespace-pre-wrap">{textValue(approver.assignment_reason, "Not recorded")}</div></div>{approver.revoked_at ? <><div><strong>Revoked at</strong><div>{formatIISDateTime(String(approver.revocation_event_at || approver.revoked_at))}</div></div><div><strong>Revoked by</strong><div>{textValue(approver.revoked_by_display_name, "Name not recorded")} {approver.revoked_by_user_id ? `(User ${textValue(approver.revoked_by_user_id)})` : ""}</div></div><div><strong>Revocation reason</strong><div className="whitespace-pre-wrap">{textValue(approver.revocation_reason, "Reason not available in the event ledger")}</div></div><div><strong>Revocation event</strong><div className="break-all font-mono">{textValue(approver.revocation_event_id, "Event reference not returned")}</div></div></> : null}</div></details>{isActive ? <div className="mt-2 space-y-2">{revokingAssignmentId === String(approver.assignment_id) ? <div className="rounded-lg border border-amber-200 bg-amber-50 p-3"><label className="block"><span className="mb-1 block text-xs font-semibold text-amber-950">Mandatory revocation reason (16–2,000 characters)</span><textarea rows={3} value={revocationReason} onChange={(event) => setRevocationReason(event.target.value)} className="w-full rounded-lg border border-amber-300 bg-white px-2.5 py-2 text-xs text-slate-900 outline-none focus:border-amber-500" /></label><div className="mt-2 flex flex-wrap gap-2"><IISActionButton type="button" className={`${button} min-h-8 px-3 py-1 text-xs`} pending={busyActionKey === `revoke-approver:${String(approver.assignment_id)}`} pendingLabel="Revoking approver…" disabled={busy || revocationReason.trim().length < 16 || revocationReason.trim().length > 2000} onClick={() => void revokeAuthorityApprover(String(approver.assignment_id))}>Confirm revocation</IISActionButton><button type="button" className={secondary} disabled={busy} onClick={() => { setRevokingAssignmentId(null); setRevocationReason(""); }}>Cancel</button></div></div> : <button type="button" className="inline-flex min-h-8 items-center rounded-lg border border-rose-200 bg-white px-3 py-1.5 text-xs font-semibold text-rose-800 hover:bg-rose-50 disabled:opacity-50" disabled={busy} onClick={() => { setRevokingAssignmentId(String(approver.assignment_id)); setRevocationReason(""); }}>Revoke approver</button>}</div> : null}</div></td>
                    </tr>;
                  })}
                </tbody>
              </table>
            </div> : <div className="rounded-xl border border-dashed border-[#CCDCE9] bg-[#F7FAFD] px-4 py-7 text-center"><div className="text-sm font-semibold text-[#18324E]">{authorityStatus === "AUTHORIZED" ? "No existing authority approver assignment is available" : "No authority approver is assigned"}</div><p className="mt-1 text-xs leading-5 text-[#657B90]">{authorityStatus === "AUTHORIZED" ? "Reconciliation can only repair an existing active APPROVER assignment. An authorized case administrator must assess the case assignment records before any permission change; do not create workspace-wide approval privileges." : "Assign an eligible independent workspace member before submitting the initial authority package."}</p></div>}
            <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-[#526B82]"><span className="rounded-full bg-[#EAF5FB] px-2.5 py-1 font-semibold text-[#17658D]">{activeAuthorityApprovers.length} active approver{activeAuthorityApprovers.length === 1 ? "" : "s"}</span><span>Independent approval requires two active Authorization V2 grants linked to the exact APPROVER assignment and investigation. Workspace membership or legacy roles alone do not confer decision authority.</span></div>
          </section>

          {String(latestMandate.status).toUpperCase()==="DRAFT" && String(latestScope?.status).toUpperCase()==="DRAFT" ? <div className="rounded-2xl border border-[#D8E4F0] bg-white p-5 shadow-[0_8px_28px_rgba(15,39,71,0.04)]"><div className="text-sm font-semibold text-[#102B49]">Submit initial authority package</div><p className="mt-1 text-xs leading-5 text-[#526B82]">The workspace authority manager must designate one eligible independent approver for this specific package. When several approvers are available, select the person who should proceed. The designated user must decide from their own authenticated account.</p><div className="mt-4 grid gap-3 md:grid-cols-2"><label className="block"><span className={label}>Designated package approver *</span><select className={input} value={designatedApproverAssignmentId} onChange={(event) => setDesignatedApproverAssignmentId(event.target.value)} required><option value="">Select an eligible approver</option>{eligibleAuthorityApprovers.map((approver) => <option key={String(approver.assignment_id)} value={String(approver.assignment_id)}>{textValue(approver.display_name, "Name not recorded")} · User {textValue(approver.principal_id)} · {textValue(approver.email, "Email unavailable")}</option>)}</select><p className="mt-1 text-[11px] text-[#657B90]">{eligibleAuthorityApprovers.length} eligible assignment{eligibleAuthorityApprovers.length === 1 ? "" : "s"} available. Only server-vetted active assignments are listed.</p></label><Field label="Designation reason (16–2,000 characters)" value={designationReason} onChange={setDesignationReason} rows={2} required placeholder="Explain why this approver is designated for this authority decision." /></div><IISActionButton disabled={busy || !hasActiveAuthorityApprover || !designatedApproverAssignmentId || designationReason.trim().length < 16 || designationReason.trim().length > 2000} pending={busyActionKey === "submit-initial-authority-package"} pendingLabel="Submitting authority package…" className={`${button} mt-4`} onClick={()=>void runAction(submitInitialAuthorityPackage,"Authority package submitted and the selected approver was designated.","submit-initial-authority-package","Submitting authority package…")}>Submit mandate and designate approver</IISActionButton>{!hasActiveAuthorityApprover ? <p className="mt-2 text-xs font-medium text-amber-800">Submission is unavailable until at least one eligible independent approver is displayed above.</p> : null}</div> : null}
          {String(latestMandate.status).toUpperCase()==="SUBMITTED" ? <div className="rounded-2xl border border-[#D8E4F0] bg-white p-5 shadow-[0_8px_28px_rgba(15,39,71,0.04)]"><SectionTitle eyebrow="Package-level authority designation" title="Designated independent approver" description="The workspace authority manager selects one persisted, server-eligible approver for this specific package. When multiple approvers are available, select who should proceed. Reassignment is recorded in the existing append-only case event ledger."/><div className="mb-4 rounded-xl border border-[#DCE7F1] bg-[#F7FAFD] p-4"><div className="grid gap-3 sm:grid-cols-2"><div><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Currently designated approver</div><div className="mt-1 text-sm font-semibold text-[#18324E]">{textValue(designatedApprover.display_name, "No approver designated")}</div><div className="mt-0.5 text-xs text-[#526B82]">{textValue(designatedApprover.email, "Select an eligible approver below")}</div><div className="mt-1 font-mono text-[11px] text-[#647B90]">User {textValue(designatedApprover.approver_user_id || designatedApprover.principal_id, "Not selected")}</div></div><div><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Designation status</div><div className="mt-1 text-sm font-semibold text-[#18324E]">{formatIISLabel(textValue(designatedApprover.assignment_status, "NOT DESIGNATED"))}</div><div className="mt-2 text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Designation event</div><div className="mt-1 break-all font-mono text-xs text-[#18324E]">{textValue(designatedApprover.designation_event_id, "No designation event recorded")}</div></div></div><div className="mt-3 grid gap-2 text-xs text-[#526B82] sm:grid-cols-2"><div>Designated by: User {textValue(designatedApprover.designated_by_user_id, "Not recorded")}</div><div>Recorded: {designatedApprover.designation_event_at ? formatIISDateTime(String(designatedApprover.designation_event_at)) : "Not recorded"}</div>{designatedApprover.previous_assignment_id ? <div>Previous assignment: <span className="break-all font-mono">{textValue(designatedApprover.previous_assignment_id)}</span></div> : null}<div>Ledger sequence: {textValue(designatedApprover.designation_event_sequence, "Not available")}</div><div className="sm:col-span-2">Event hash: <span className="break-all font-mono">{textValue(designatedApprover.designation_event_hash, "Not available")}</span></div></div>{designatedApprover.designation_reason ? <div className="mt-3 text-xs leading-5 text-[#526B82]"><strong>Designation reason:</strong> {textValue(designatedApprover.designation_reason)}</div> : null}</div><div className="grid gap-3 md:grid-cols-2"><label className="block"><span className={label}>Select approver for this package *</span><select className={input} value={designatedApproverAssignmentId} onChange={(event) => setDesignatedApproverAssignmentId(event.target.value)}><option value="">Select an eligible approver</option>{eligibleAuthorityApprovers.map((approver) => <option key={String(approver.assignment_id)} value={String(approver.assignment_id)}>{textValue(approver.display_name, "Name not recorded")} · User {textValue(approver.principal_id)} · {textValue(approver.email, "Email unavailable")}</option>)}</select><p className="mt-1 text-[11px] text-[#657B90]">{eligibleAuthorityApprovers.length} eligible option{eligibleAuthorityApprovers.length === 1 ? "" : "s"} available. Only server-vetted active case assignments are listed.</p></label><Field label="Designation / reassignment reason (16–2,000 characters)" value={designationReason} onChange={setDesignationReason} rows={2} required placeholder="Explain why this package is assigned or reassigned to this approver." /></div><div className="mt-3 mb-6 flex flex-wrap items-center gap-2"><IISActionButton type="button" className={secondary} pending={busyActionKey === "designate-submitted-approver"} pendingLabel="Designating approver…" disabled={busy || !designatedApproverAssignmentId || designationReason.trim().length < 16 || designationReason.trim().length > 2000 || designatedApproverAssignmentId === textValue(designatedApprover.assignment_id)} onClick={() => void runAction(designateOrReassignSubmittedApprover, designatedApprover.assignment_id ? "The designated approver has been reassigned and the case event ledger refreshed." : "The eligible approver has been designated for this submitted package.", "designate-submitted-approver", "Designating approver…")}>{designatedApprover.assignment_id ? "Confirm approver reassignment" : "Designate approver for package"}</IISActionButton>{!eligibleAuthorityApprovers.length ? <span className="text-xs text-amber-800">No currently eligible assignment is available. Resolve membership, conflict, clearance or capability restrictions first.</span> : null}</div><SectionTitle eyebrow="Authenticated decision control" title="Independent authority decision" description="The backend matches the authenticated session to the exact designated assignment for this package. No manual identity substitution is permitted."/><div className="mb-4 rounded-xl border border-[#DCE7F1] bg-[#F7FAFD] p-4"><div className="grid gap-3 sm:grid-cols-2"><div><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Authenticated user</div><div className="mt-1 text-sm font-semibold text-[#18324E]">{textValue(decisionActor.display_name, "Identity unavailable")}</div><div className="mt-0.5 text-xs text-[#526B82]">{textValue(decisionActor.email, "Email not available")}</div><div className="mt-1 font-mono text-[11px] text-[#647B90]">User {textValue(decisionActor.authenticated_user_id, "Not resolved")}</div></div><div><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Workspace role</div><div className="mt-1 text-sm font-semibold text-[#18324E]">{formatIISLabel(textValue(decisionActor.workspace_role, "Not available"))}</div><div className="mt-2 text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Decision assignment</div><div className="mt-1 break-all font-mono text-xs text-[#18324E]">{textValue(decisionActorAssignment.assignment_id, "No matching active assignment")}</div></div></div><div className={`mt-3 rounded-lg border px-3 py-2 text-xs leading-5 ${decisionActorEligible ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-amber-200 bg-amber-50 text-amber-950"}`}>{decisionActorEligible ? "Eligible: the authenticated user matches the package designated active APPROVER assignment and passed current Authorization and IIS eligibility checks." : textValue(decisionActor.decision_block_reason, "The server has not confirmed an eligible approver assignment for this authenticated user.")}</div>{decisionActorEligible ? <div className="mt-2 text-xs text-[#526B82]">Clearance: {formatIISLabel(textValue(decisionActorAssignment.clearance_level, "Not recorded"))} · Permitted actions: {stringList(decisionActorAssignment.actions_json).map((action) => formatIISLabel(action)).join(", ") || "Not recorded"}</div> : null}</div><Field label="Decision rationale" value={decisionRationale} onChange={setDecisionRationale} rows={3} required /><div className="mt-3 flex flex-wrap gap-2"><IISActionButton pending={busyActionKey === "authority-decision-approve"} pendingLabel="Recording approval…" disabled={busy || !decisionActorEligible || decisionRationale.trim().length < 16} className={button} onClick={()=>void runAction(()=>institutionalInvestigationV2Api.decideAuthorityPackage(apiContext,{mandate_version:mandateVersion,scope_version:scopeVersion,decision:"APPROVE",rationale:decisionRationale}),"Authority approved. The case is now Authorized.","authority-decision-approve","Recording approval…")}>Approve authority</IISActionButton><IISActionButton pending={busyActionKey === "authority-decision-reject"} pendingLabel="Recording rejection…" disabled={busy || !decisionActorEligible || decisionRationale.trim().length < 16} className={secondary} onClick={()=>void runAction(()=>institutionalInvestigationV2Api.decideAuthorityPackage(apiContext,{mandate_version:mandateVersion,scope_version:scopeVersion,decision:"REJECT",rationale:decisionRationale}),"Authority package rejected. The case remains unauthorized.","authority-decision-reject","Recording rejection…")}>Reject</IISActionButton></div></div> : null}
        </div> : null}
      </div> : <div className="mt-4 space-y-4">
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs leading-5 text-emerald-900">Initial authority has been approved. The current approved mandate remains the upper boundary for all scope and planning activity. Any change to the authority basis, jurisdiction expansion or permitted activities requires a separately governed mandate-amendment workflow and is not offered here.</div>
        {latestMandate ? (
          <section className="rounded-2xl border border-[#D8E4F0] bg-white p-5 shadow-[0_8px_28px_rgba(15,39,71,0.04)]">
            <SectionTitle eyebrow="Persisted case assignments" title="Independent authority approver register" description="These records are retrieved from the IIS case-access ledger. After case authorization, this register remains available for a Case Manager with MANAGE_CASE authority to reconcile missing investigation-scoped decision grants. The appointed approver cannot self-issue decision capabilities. The backend revalidates the exact assignment, membership, clearance, conflict and separation-of-duties controls." />
            {authorityApprovers.length ? <div className="overflow-x-auto rounded-xl border border-[#DCE7F1]">
              <table className="w-full min-w-[1050px] border-collapse text-left text-sm">
                <thead className="bg-[#EFF5FA] text-[11px] uppercase tracking-[0.08em] text-[#4C6680]">
                  <tr>
                    <th className="px-4 py-3">Appointed approver</th>
                    <th className="px-4 py-3">Assignment status</th>
                    <th className="px-4 py-3">Workspace role</th>
                    <th className="px-4 py-3">Clearance</th>
                    <th className="px-4 py-3">Permitted actions</th>
                    <th className="px-4 py-3">V2 decision authorization</th>
                    <th className="px-4 py-3">Assigned at</th>
                    <th className="px-4 py-3">Record</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5EDF4]">
                  {authorityApprovers.map((approver, index) => {
                    const status = String(approver.assignment_status || "UNKNOWN").toUpperCase();
                    const actions = stringList(approver.actions_json);
                    const isActive = status === "ACTIVE";
                    return <tr key={String(approver.assignment_id || index)} className="align-top">
                      <td className="px-4 py-3">
                        <div className="font-semibold text-[#102B49]">{textValue(approver.display_name, "Name not recorded")}</div>
                        <div className="mt-0.5 text-xs text-[#526B82]">{textValue(approver.email, "Email not recorded")}</div>
                        <div className="mt-1 font-mono text-[11px] text-[#647B90]">Internal user {textValue(approver.principal_id)}</div>
                      </td>
                      <td className="px-4 py-3"><span className={`inline-flex rounded-full border px-2.5 py-1 text-xs font-semibold ${isActive ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-slate-200 bg-slate-50 text-slate-700"}`}>{formatIISLabel(status)}</span></td>
                      <td className="px-4 py-3 text-sm text-[#18324E]">{formatIISLabel(textValue(approver.workspace_role, "Not available"))}</td>
                      <td className="px-4 py-3 text-sm text-[#18324E]">{formatIISLabel(textValue(approver.clearance_level, "Not recorded"))}</td>
                      <td className="px-4 py-3"><div className="flex max-w-[230px] flex-wrap gap-1">{actions.map((action) => <span key={action} className="rounded-md bg-[#EFF5FA] px-2 py-1 text-[11px] font-medium text-[#34536F]">{formatIISLabel(action)}</span>)}</div></td>
                      <td className="px-4 py-3">
                        {approver.authorization_ready === true && approver.decision_grants_ready === true ? (
                          <span className="inline-flex rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800">Case-scoped decision grants active</span>
                        ) : !isActive ? (
                          <span className="text-xs text-slate-500">Inactive assignment</span>
                        ) : approver.workspace_iis_read_ready !== true ? (
                          <div className="max-w-[250px] text-xs leading-5 text-amber-900">{textValue(approver.authorization_block_reason, "Assign this member IIS Read Only base access in Administration V2. Do not grant elevated permissions.")}</div>
                        ) : approver.case_eligibility_ready !== true ? (
                          <div className="max-w-[250px] text-xs leading-5 text-amber-900">{textValue(approver.authorization_block_reason, "The assignment is blocked by membership, conflict, recusal, separation-of-duties or clearance controls.")}</div>
                        ) : (
                          <div className="max-w-[260px] space-y-2">
                            <div className="text-xs leading-5 text-amber-900">{textValue(approver.authorization_block_reason, "The assignment is eligible but still needs its two investigation-scoped decision grants.")}</div>
                            {approverAuthorizationAssignmentId === String(approver.assignment_id) ? <>
                              <label className="block">
                                <span className="mb-1 block text-xs font-semibold text-[#355670]">Reconciliation reason (16–2,000 characters)</span>
                                <textarea rows={3} value={approverAuthorizationReason} onChange={(event) => setApproverAuthorizationReason(event.target.value)} className="w-full rounded-lg border border-[#C9D8E5] bg-white px-2.5 py-2 text-xs text-slate-900 outline-none focus:border-[#2C82AA]" />
                              </label>
                              <div className="flex flex-wrap gap-2">
                                <IISActionButton type="button" className={`${button} min-h-8 px-3 py-1 text-xs`} pending={busyActionKey === "reconcile-approver-grants"} pendingLabel="Reconciling grants…" disabled={busy || approverAuthorizationReason.trim().length < 16 || approverAuthorizationReason.trim().length > 2000} onClick={() => void reconcileAuthorityApproverAuthorization(String(approver.assignment_id))}>Reconcile decision grants</IISActionButton>
                                <button type="button" className={secondary} disabled={busy} onClick={() => { setApproverAuthorizationAssignmentId(null); setApproverAuthorizationReason(""); }}>Cancel</button>
                              </div>
                            </> : <button type="button" className="inline-flex min-h-8 items-center rounded-lg border border-[#B8D5E6] bg-white px-3 py-1.5 text-xs font-semibold text-[#17658D] hover:bg-[#F1F8FC] disabled:opacity-50" disabled={busy} onClick={() => { setApproverAuthorizationAssignmentId(String(approver.assignment_id)); setApproverAuthorizationReason("Link the existing independent APPROVER assignment to its two minimum decision capabilities for this investigation. Preserve the existing case assignment, clearance and separation-of-duties controls."); }}>Reconcile case decision authorization</button>}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3 text-xs leading-5 text-[#526B82]">{approver.assigned_at ? formatIISDateTime(String(approver.assigned_at)) : "Not recorded"}{approver.expires_at ? <div className="mt-1">Expires: {formatIISDateTime(String(approver.expires_at))}</div> : <div className="mt-1">No expiry recorded</div>}</td>
                      <td className="px-4 py-3"><div className="max-w-[280px]"><details><summary className="cursor-pointer text-xs font-semibold text-[#17658D]">View assignment</summary><div className="mt-2 space-y-2 rounded-lg bg-[#F5F8FB] p-3 text-xs leading-5 text-[#355670]"><div><strong>Assignment ID</strong><div className="break-all font-mono">{textValue(approver.assignment_id)}</div></div><div><strong>Assigned by</strong><div>{textValue(approver.assigned_by_user_id)}</div></div><div><strong>Assignment reason</strong><div className="whitespace-pre-wrap">{textValue(approver.assignment_reason, "Not recorded")}</div></div>{approver.revoked_at ? <><div><strong>Revoked at</strong><div>{formatIISDateTime(String(approver.revocation_event_at || approver.revoked_at))}</div></div><div><strong>Revoked by</strong><div>{textValue(approver.revoked_by_display_name, "Name not recorded")} {approver.revoked_by_user_id ? `(User ${textValue(approver.revoked_by_user_id)})` : ""}</div></div><div><strong>Revocation reason</strong><div className="whitespace-pre-wrap">{textValue(approver.revocation_reason, "Reason not available in the event ledger")}</div></div><div><strong>Revocation event</strong><div className="break-all font-mono">{textValue(approver.revocation_event_id, "Event reference not returned")}</div></div></> : null}</div></details>{isActive ? <div className="mt-2 space-y-2">{revokingAssignmentId === String(approver.assignment_id) ? <div className="rounded-lg border border-amber-200 bg-amber-50 p-3"><label className="block"><span className="mb-1 block text-xs font-semibold text-amber-950">Mandatory revocation reason (16–2,000 characters)</span><textarea rows={3} value={revocationReason} onChange={(event) => setRevocationReason(event.target.value)} className="w-full rounded-lg border border-amber-300 bg-white px-2.5 py-2 text-xs text-slate-900 outline-none focus:border-amber-500" /></label><div className="mt-2 flex flex-wrap gap-2"><IISActionButton type="button" className={`${button} min-h-8 px-3 py-1 text-xs`} pending={busyActionKey === `revoke-approver:${String(approver.assignment_id)}`} pendingLabel="Revoking approver…" disabled={busy || revocationReason.trim().length < 16 || revocationReason.trim().length > 2000} onClick={() => void revokeAuthorityApprover(String(approver.assignment_id))}>Confirm revocation</IISActionButton><button type="button" className={secondary} disabled={busy} onClick={() => { setRevokingAssignmentId(null); setRevocationReason(""); }}>Cancel</button></div></div> : <button type="button" className="inline-flex min-h-8 items-center rounded-lg border border-rose-200 bg-white px-3 py-1.5 text-xs font-semibold text-rose-800 hover:bg-rose-50 disabled:opacity-50" disabled={busy} onClick={() => { setRevokingAssignmentId(String(approver.assignment_id)); setRevocationReason(""); }}>Revoke approver</button>}</div> : null}</div></td>
                    </tr>;
                  })}
                </tbody>
              </table>
            </div> : <div className="rounded-xl border border-dashed border-[#CCDCE9] bg-[#F7FAFD] px-4 py-7 text-center"><div className="text-sm font-semibold text-[#18324E]">{authorityStatus === "AUTHORIZED" ? "No existing authority approver assignment is available" : "No authority approver is assigned"}</div><p className="mt-1 text-xs leading-5 text-[#657B90]">{authorityStatus === "AUTHORIZED" ? "Reconciliation can only repair an existing active APPROVER assignment. An authorized case administrator must assess the case assignment records before any permission change; do not create workspace-wide approval privileges." : "Assign an eligible independent workspace member before submitting the initial authority package."}</p></div>}
            <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-[#526B82]"><span className="rounded-full bg-[#EAF5FB] px-2.5 py-1 font-semibold text-[#17658D]">{activeAuthorityApprovers.length} active approver{activeAuthorityApprovers.length === 1 ? "" : "s"}</span><span>Independent approval requires two active Authorization V2 grants linked to the exact APPROVER assignment and investigation. Workspace membership or legacy roles alone do not confer decision authority.</span></div>
          </section>
        ) : null}
        <div className="grid gap-3 md:grid-cols-2"><div className="rounded-xl border border-slate-100 bg-slate-50 p-3"><div className="text-[10px] uppercase text-slate-400">Current mandate</div><div className="mt-1 text-sm font-semibold text-slate-800">{textValue(currentMandate?.title,"Mandate recorded")}</div><div className="mt-1 text-xs text-slate-500">Version {bundle.case.current_mandate_version || "—"}</div></div><div className="rounded-xl border border-slate-100 bg-slate-50 p-3"><div className="text-[10px] uppercase text-slate-400">Current scope</div><div className="mt-1 text-sm font-semibold text-slate-800">Version {bundle.case.current_scope_version || "—"}</div><div className="mt-1 text-xs text-slate-500">{String(activeScope.objective || "Approved scope")}</div></div></div>
        <details className="rounded-xl border border-[#DCE7F1] bg-white p-4"><summary className="cursor-pointer text-sm font-semibold text-[#183B5B]">View approved mandate and scope details</summary><div className="mt-3 grid gap-3 md:grid-cols-2"><div className="rounded-xl bg-[#F3F8FC] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Authority source</div><p className="mt-1 text-sm font-semibold text-[#18324E]">{formatIISLabel(String(readObject(currentMandate?.mandate_payload_json).authority_type || readObject(readObject(currentMandate?.mandate_payload_json).authority_basis).type || "Not recorded"))}</p><p className="mt-1 break-words text-xs text-[#526B82]">{String(readObject(readObject(currentMandate?.mandate_payload_json).authority_basis).reference_id || "Reference not recorded")}</p></div><div className="rounded-xl bg-[#F3F8FC] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Mandate purpose</div><p className="mt-1 text-sm text-[#18324E]">{String(readObject(currentMandate?.mandate_payload_json).purpose || "Not recorded")}</p></div><div className="rounded-xl bg-[#F3F8FC] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Permitted activities</div><ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-[#425B73]">{stringList(currentMandate?.permitted_activities_json ?? readObject(currentMandate?.mandate_payload_json).permitted_activities).map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul></div><div className="rounded-xl bg-[#F3F8FC] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Approved scope</div><p className="mt-1 text-sm font-semibold text-[#18324E]">{String(activeScope.objective || "Not recorded")}</p><p className="mt-1 text-xs text-[#526B82]">Questions: {stringList(activeScope.questions).length} · Jurisdictions: {stringList(activeScope.jurisdictions).join(", ") || "Not recorded"}</p></div></div></details>
        <details className="rounded-2xl border border-[#D8E4F0] bg-white p-5 shadow-[0_8px_28px_rgba(15,39,71,0.04)]">
          <summary className="cursor-pointer text-sm font-semibold text-[#102B49]">Propose a scope amendment — only when a material change is required</summary>
          <p className="mt-2 text-xs leading-5 text-[#607991]">The current approved scope remains effective during review. Do not use this workflow for routine question, hypothesis or workplan creation. A scope amendment is required only when the authorized objective, questions, period, jurisdiction or permitted activities genuinely need to change.</p>
          <div className="mt-4">
        <form onSubmit={createAmendment} className="space-y-4 rounded-2xl border border-[#D8E4F0] bg-white p-5 shadow-[0_8px_28px_rgba(15,39,71,0.05)]"><SectionTitle eyebrow="Scope control" title="Propose a new scope version" description="An amendment creates an immutable version. The approved scope stays effective until an independent decision accepts the new version. Authority and jurisdiction expansion remain prohibited."/><Field label="New scope objective" value={scopeObjective} onChange={setScopeObjective} rows={4} required/><ScopeQuestionEditor questions={scopeQuestions} onChange={setScopeQuestions} disabled={busy} /><div className="grid gap-3 md:grid-cols-2"><fieldset className="rounded-xl border border-[#E1EAF2] p-3"><legend className="px-1 text-xs font-semibold text-[#18324E]">Jurisdictions included *</legend><div className="space-y-2">{availableInScope.map((item, index) => { const code = String(item.jurisdiction_code || "").toUpperCase(); return <label key={`${code}-${index}`} className="flex items-start gap-2 text-xs text-[#425B73]"><input type="checkbox" checked={lines(scopeJurisdictions).includes(code)} onChange={() => toggleLine(code, scopeJurisdictions, setScopeJurisdictions)} className="mt-0.5 accent-[#1677A8]"/><span><strong>{code}</strong> — {String(item.jurisdiction_name || "")}</span></label>; })}</div></fieldset><fieldset className="rounded-xl border border-[#E1EAF2] p-3"><legend className="px-1 text-xs font-semibold text-[#18324E]">Permitted activities within mandate *</legend><div className="space-y-2">{stringList(currentMandate?.permitted_activities_json ?? readObject(currentMandate?.mandate_payload_json).permitted_activities).map((activity, index) => <label key={`${activity}-${index}`} className="flex items-start gap-2 text-xs text-[#425B73]"><input type="checkbox" checked={lines(scopeActivities).includes(activity)} onChange={() => toggleLine(activity, scopeActivities, setScopeActivities)} className="mt-0.5 accent-[#1677A8]"/><span>{activity}</span></label>)}</div></fieldset></div><div className="grid gap-3 md:grid-cols-2"><Field label="Period start (local time)" type="datetime-local" value={scopeStart} onChange={setScopeStart} required/><Field label="Period end (local time)" type="datetime-local" value={scopeEnd} onChange={setScopeEnd} required/></div><Field label="Scope boundary rationale" value={scopeBasis} onChange={setScopeBasis} rows={4} required/><details className="rounded-xl border border-[#E1EAF2] bg-[#F7FAFD] p-3"><summary className="cursor-pointer text-xs font-semibold text-[#244B6A]">Optional scope details</summary><div className="mt-3 grid gap-3 md:grid-cols-2"><Field label="Additional matter types" value={matterTypes} onChange={setMatterTypes} rows={2}/><Field label="Excluded matters" value={scopeExcluded} onChange={setScopeExcluded} rows={2}/><Field label="Limitations" value={scopeLimitations} onChange={setScopeLimitations} rows={2}/></div></details><Field label="Material change reason" value={amendmentReason} onChange={setAmendmentReason} rows={4} required/><IISActionButton type="submit" pending={busyActionKey === "create-scope-amendment"} pendingLabel="Creating scope amendment…" className={button} disabled={busy}>Create scope amendment draft</IISActionButton></form>          </div>
        </details>
        {bundle.scope_versions.map((scope) => {
          const v = Number(scope.version_number);
          const st = String(scope.status || "").toUpperCase();
          const pendingThisVersion = scopeDecisionPending?.version === v;
          const feedbackForThisVersion = scopeDecisionFeedback?.version === v ? scopeDecisionFeedback : null;
          const feedbackClass = feedbackForThisVersion?.tone === "success"
            ? "border-emerald-200 bg-emerald-50 text-emerald-900"
            : feedbackForThisVersion?.tone === "warning"
              ? "border-amber-200 bg-amber-50 text-amber-950"
              : feedbackForThisVersion?.tone === "error"
                ? "border-rose-200 bg-rose-50 text-rose-900"
                : "border-sky-200 bg-sky-50 text-sky-900";
          return <section key={String(scope.scope_version_id)} className="rounded-xl border border-slate-200 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-sm font-semibold text-slate-900">Scope version {v}</div>
              <span className="rounded-md bg-slate-100 px-2 py-1 text-[10px] font-bold uppercase">{formatIISLabel(st)}</span>
            </div>
            <div className="mt-2 flex flex-wrap gap-2">
              {st === "DRAFT" ? <IISActionButton type="button" className={secondary} pending={busyActionKey === `submit-scope-amendment:${v}`} pendingLabel="Submitting scope amendment…" disabled={busy} onClick={() => void runAction(() => institutionalInvestigationV2Api.submitScopeAmendment(apiContext, v), "Scope amendment submitted for independent decision.", `submit-scope-amendment:${v}`, "Submitting scope amendment…")}>Submit version {v}</IISActionButton> : null}
              {st === "SUBMITTED" ? <>
                <IISActionButton type="button" className={secondary} pending={pendingThisVersion && scopeDecisionPending?.decision === "APPROVE"} pendingLabel="Approving scope…" disabled={busy || Boolean(scopeDecisionPending) || decisionRationale.trim().length < 16} onClick={() => void runScopeDecision(v, "APPROVE")}>
                  {pendingThisVersion && scopeDecisionPending?.decision === "APPROVE" ? `Approving version ${v}…` : `Approve version ${v}`}
                </IISActionButton>
                <IISActionButton type="button" className={secondary} pending={pendingThisVersion && scopeDecisionPending?.decision === "REJECT"} pendingLabel="Rejecting scope…" disabled={busy || Boolean(scopeDecisionPending) || decisionRationale.trim().length < 16} onClick={() => void runScopeDecision(v, "REJECT")}>
                  {pendingThisVersion && scopeDecisionPending?.decision === "REJECT" ? `Rejecting version ${v}…` : `Reject version ${v}`}
                </IISActionButton>
              </> : null}
            </div>
            {feedbackForThisVersion ? <div className={`mt-3 rounded-lg border px-3 py-2 text-xs leading-5 ${feedbackClass}`} role="status" aria-live="polite" aria-atomic="true">{feedbackForThisVersion.message}</div> : null}
            {st === "SUBMITTED" ? <div className="mt-3"><Field label="Decision rationale (minimum 16 characters)" value={decisionRationale} onChange={setDecisionRationale} rows={2} required /></div> : null}
          </section>;
        })}
        <section className={card}>
          <SectionTitle eyebrow="IIS operational readiness" title="Post-authorization readiness" description="TTL derives administrative references and relationships from the approved scope. Operational authorship remains restricted to active case-team roles." />
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <div className="rounded-xl border border-[#DCE7F1] bg-[#F7FAFD] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Approved scope</div><div className="mt-1 text-lg font-semibold text-[#102B49]">Version {String(approvedScopeRow?.version_number || "—")}</div><div className="mt-1 text-[11px] text-[#607991]">Authority and scope are approved</div></div>
            <div className="rounded-xl border border-[#DCE7F1] bg-[#F7FAFD] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Scope questions</div><div className="mt-1 text-lg font-semibold text-[#102B49]">{currentScopeQuestions.length} / {approvedScopeQuestionTexts.length}</div><div className="mt-1 text-[11px] text-[#607991]">Automatically materialized</div></div>
            <div className="rounded-xl border border-[#DCE7F1] bg-[#F7FAFD] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Hypotheses</div><div className="mt-1 text-lg font-semibold text-[#102B49]">{currentScopeHypotheses.length}</div><div className="mt-1 text-[11px] text-[#607991]">Optional, investigator-authored</div></div>
            <div className="rounded-xl border border-[#DCE7F1] bg-[#F7FAFD] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Operational owners</div><div className="mt-1 text-lg font-semibold text-[#102B49]">{activeOperationalAssignments.length}</div><div className="mt-1 text-[11px] text-[#607991]">Active case-team assignments</div></div>
          </div>
          {planningLoadError ? <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950"><strong>Planning register retrieval failed.</strong><div className="mt-1 break-words">{showError(planningLoadError)}</div><p className="mt-2">The current authenticated role must hold investigation plan read capability and an active case READ assignment. This upgrade does not broaden Auditor or Approver permissions. An authorized workspace administrator should review the actual API denial or service error.</p><IISActionButton type="button" className={`${secondary} mt-2`} pending={busyActionKey === "retry-planning-registers"} pendingLabel="Reloading planning registers…" disabled={busy} onClick={() => { if (busy) return; setBusy(true); setBusyActionKey("retry-planning-registers"); setNotice("Reloading planning registers…"); void load().finally(() => { setBusy(false); setBusyActionKey(null); }); }}>Retry planning registers</IISActionButton></div> : null}
          {assignmentLoadError ? <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950"><strong>Operational assignment register retrieval failed.</strong><div className="mt-1 break-words">{showError(assignmentLoadError)}</div><p className="mt-2">Workplan creation requires an active CASE_LEAD, CASE_MANAGER or INVESTIGATOR assignment. Do not grant operational authority to an independent approver to bypass this control.</p></div> : null}
          {!planningLoadError && missingApprovedScopeQuestions.length > 0 ? <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3"><div className="min-w-0"><div className="text-sm font-semibold text-amber-950">Approved-scope questions need materialization</div><p className="mt-1 text-xs leading-5 text-amber-900">TTL will create the missing question records from the exact approved scope wording, generate Q-codes and record a case event. This backfill requires investigation plan manage capability.</p></div><IISActionButton type="button" className={button} pending={busyActionKey === "materialize-scope-questions"} pendingLabel="Materializing approved questions…" disabled={busy} onClick={() => void materializeApprovedScopeQuestions()}>Materialize approved questions</IISActionButton></div> : null}
        </section>

        <section className={card}>
          <SectionTitle eyebrow="Approved-scope question register" title="Investigative questions" description="Question wording comes from the approved scope and is immutable within that scope version. Additions or changes require a governed scope amendment." />
          {planningLoadError ? <p className="text-xs text-amber-800">The question register could not be loaded: {showError(planningLoadError)}</p> : currentScopeQuestions.length ? <div className="space-y-2">{currentScopeQuestions.map((question) => <div key={String(question.question_id)} className="rounded-xl border border-[#DCE7F1] bg-[#FBFDFF] p-3"><div className="flex flex-wrap items-center justify-between gap-2"><div className="text-sm font-semibold text-[#102B49]">{String(question.question_code || "Question")}</div><span className="rounded-md bg-emerald-50 px-2 py-1 text-[10px] font-bold uppercase text-emerald-800">{formatIISLabel(String(question.record_status || "ACTIVE"))}</span></div><p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-[#18324E]">{String(question.question_text || "")}</p><div className="mt-2 text-xs leading-5 text-[#607991]"><strong>Objective inherited from approved scope:</strong> {String(question.objective || activeScope.objective || "Not recorded")}</div></div>)}</div> : <IISEmptyState title="No materialized questions" description="Use the authorized materialization action above. TTL will not invent or rewrite the approved-scope questions." />}
          <p className="mt-3 text-[11px] leading-5 text-[#607991]">Technical question IDs, codes, scope references, timestamps and provenance hashes are generated and retained by TTL. They are not editable fields.</p>
        </section>

        <AssessmentCriteriaWorkbench
          context={apiContext}
          questions={currentScopeQuestions}
          scopeVersionId={currentScopeVersionId}
          scopeVersion={planning?.current_scope_version ?? null}
          currentWorkplan={planning?.current_approved_workplan || null}
          revisions={planning?.assessment_criteria_revisions || []}
          schemaAvailable={planning?.assessment_criteria_available === true}
          canCreate={actorCanSubmitWorkplans}
          canReview={actorCanReviewWorkplans}
          canDecide={actorCanApproveWorkplans}
          onRefresh={() => { void load(); }}
        />

        <form onSubmit={createHypothesis} className={card}>
          <SectionTitle eyebrow="Hypothesis testing" title="Register a proposed hypothesis" description="A hypothesis is an investigator-authored explanation to test. It is not a finding, conclusion or verification result. TTL generates the hypothesis code and record identifier." />
          <div className="grid gap-3 md:grid-cols-2">
            <Field label="Title" value={hypothesisTitle} onChange={setHypothesisTitle} required placeholder="Describe the proposition to examine" />
            <label className="block"><span className={label}>Linked approved-scope question *</span><select className={input} value={questionId} onChange={(event) => setQuestionId(event.target.value)} required><option value="">Select an active question</option>{currentScopeQuestions.map((question) => <option key={String(question.question_id)} value={String(question.question_id)}>{String(question.question_code)} — {String(question.question_text || "").slice(0, 100)}</option>)}</select></label>
            <label className="block"><span className={label}>Testability</span><select className={input} value={testability} onChange={(event) => setTestability(event.target.value)}><option value="TESTABLE">Testable</option><option value="PARTIALLY_TESTABLE">Partially testable</option><option value="NOT_TESTABLE_WITH_AVAILABLE_EVIDENCE">Not testable with available evidence</option></select></label>
            <Field label="Hypothesis statement" value={hypothesisText} onChange={setHypothesisText} rows={3} required />
            <div className="md:col-span-2"><Field label="Alternative explanation" value={alternativeExplanation} onChange={setAlternativeExplanation} rows={3} required /></div>
          </div>
          <IISActionButton type="submit" className={`${button} mt-3`} pending={busyActionKey === "create-hypothesis"} pendingLabel="Recording hypothesis…" disabled={busy || Boolean(planningLoadError) || currentScopeQuestions.length === 0}>Create proposed hypothesis</IISActionButton>
        </form>

        <section className={card}>
          <SectionTitle eyebrow="Hypothesis register" title="Current proposed hypotheses" description="Hypotheses are version-bound to the approved scope and linked to a canonical question. A scope amendment does not silently retarget historical hypotheses." />
          {planningLoadError ? <p className="text-xs text-amber-800">The hypothesis register could not be loaded: {showError(planningLoadError)}</p> : currentScopeHypotheses.length ? <div className="space-y-2">{currentScopeHypotheses.map((hypothesis) => { const linked = currentScopeQuestions.find((question) => String(question.question_id) === String(hypothesis.question_id)); return <div key={String(hypothesis.hypothesis_id)} className="rounded-xl border border-[#DCE7F1] bg-[#FBFDFF] p-3"><div className="flex flex-wrap items-center justify-between gap-2"><div className="text-sm font-semibold text-[#102B49]">{String(hypothesis.hypothesis_code || "Hypothesis")} · {String(hypothesis.title || "Untitled")}</div><span className="rounded-md bg-slate-100 px-2 py-1 text-[10px] font-bold uppercase text-slate-700">{formatIISLabel(String(hypothesis.hypothesis_state || "PROPOSED"))}</span></div><div className="mt-1 text-xs text-[#607991]">Linked question: {String(linked?.question_code || "Current-scope question")}</div><p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-[#18324E]">{String(hypothesis.hypothesis_text || "")}</p><p className="mt-2 text-xs leading-5 text-[#607991]"><strong>Alternative explanation:</strong> {String(hypothesis.alternative_explanation || "Not recorded")}</p></div>; })}</div> : <IISEmptyState title="No hypotheses recorded" description="That is acceptable. A workplan may explicitly record that no hypothesis is required, with a rationale." />}
        </section>

        <form onSubmit={createPlan} className={card}>
          <SectionTitle eyebrow="Workplan governance" title={amendmentBaseVersion !== null ? `Amend approved workplan v${amendmentBaseVersion}` : "Build an immutable workplan draft"} description="TTL derives identifiers, scope links and structured payloads. Successor amendments preserve the approved version and create a separately governed draft." />
          {planning?.current_approved_workplan && planning.actor_workplan_eligibility?.can_create_successor ? <div className="mb-4 rounded-xl border border-sky-200 bg-sky-50 p-3">
            <div className="flex flex-wrap items-center justify-between gap-3"><div><div className="text-xs font-semibold text-sky-950">Current approved workplan v{Number((planning.current_approved_workplan as AnyRecord).version_number)}</div><p className="mt-1 text-[11px] leading-5 text-sky-900">Start from the current approved version to preserve questions, procedures, owners and milestones. TTL creates the next DRAFT version; the approved version remains effective until independent review and approval.</p></div><button type="button" className={secondary} onClick={startSuccessorWorkplanAmendment}>Start successor amendment from current plan</button></div>
          </div> : null}
          {amendmentBaseVersion !== null ? <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">Amendment basis: approved workplan v{amendmentBaseVersion}. The latest recorded workplan sequence is v{amendmentBaseMaxVersion ?? amendmentBaseVersion}; TTL will create the next immutable sequence version v{(amendmentBaseMaxVersion ?? amendmentBaseVersion) + 1}. The previous approved version remains unchanged and effective until the successor passes independent review and approval. Enter a new amendment rationale before creating the draft.</div> : null}
          <div className="grid gap-3 md:grid-cols-2">
            <Field label="Workplan title" value={planTitle} onChange={setPlanTitle} required />
            <Field label="Workplan rationale" value={planRationale} onChange={setPlanRationale} rows={3} required />
          </div>
          <div className="mt-3 grid gap-3 md:grid-cols-2"><Field label="Workplan assumptions (one per line)" value={planAssumptions} onChange={setPlanAssumptions} rows={2} /><Field label="Workplan exclusions (one per line)" value={planExclusions} onChange={setPlanExclusions} rows={2} /></div>
          <div className="mt-3 rounded-xl border border-[#DCE7F1] bg-[#F7FAFD] p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#52718D]">Objective inherited from approved scope</div><p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-[#18324E]">{String(activeScope.objective || "Approved scope objective unavailable")}</p><p className="mt-1 text-[11px] text-[#607991]">The workplan cannot replace or expand the approved scope objective. Changes require a scope amendment.</p></div>

          <fieldset className="mt-4 rounded-xl border border-[#DCE7F1] p-3"><legend className="px-1 text-xs font-semibold text-[#18324E]">Questions included in this workplan *</legend><p className="mb-2 text-[11px] text-[#607991]">Select from TTL-generated questions in the current approved scope. The underlying question IDs are attached automatically.</p>{planningLoadError ? <p className="text-xs text-amber-800">Question selection unavailable: {showError(planningLoadError)}</p> : currentScopeQuestions.length ? <div className="grid gap-2 md:grid-cols-2">{currentScopeQuestions.map((question) => { const id = String(question.question_id); return <label key={id} className="flex items-start gap-2 rounded-lg border border-[#E3ECF4] p-2 text-xs text-[#425B73]"><input type="checkbox" checked={selectedWorkplanQuestionIds.includes(id)} onChange={() => updateWorkplanQuestions(toggleSelected(selectedWorkplanQuestionIds, id))} className="mt-0.5 accent-[#1677A8]" /><span><strong>{String(question.question_code)}</strong> — {String(question.question_text || "")}</span></label>; })}</div> : <p className="text-xs text-amber-800">No approved-scope questions are available. Materialize them using an authorized planning manager before creating a workplan.</p>}</fieldset>

          <div className="mt-4 rounded-xl border border-[#DCE7F1] p-3"><label className="block"><span className={label}>Hypothesis treatment *</span><select className={input} value={hypothesisMode} onChange={(event) => setHypothesisMode(event.target.value as "REQUIRED" | "NOT_REQUIRED")}><option value="NOT_REQUIRED">No hypothesis required for this workplan</option><option value="REQUIRED">Include existing proposed hypotheses</option></select></label>
            {hypothesisMode === "REQUIRED" ? <div className="mt-3"><p className="mb-2 text-[11px] text-[#607991]">Select active hypotheses from the current approved scope. Their record IDs are generated and linked automatically.</p>{activeScopeHypotheses.filter((hypothesis) => selectedWorkplanQuestionIds.includes(String(hypothesis.question_id))).length ? <div className="grid gap-2 md:grid-cols-2">{activeScopeHypotheses.filter((hypothesis) => selectedWorkplanQuestionIds.includes(String(hypothesis.question_id))).map((hypothesis) => { const id = String(hypothesis.hypothesis_id); return <label key={id} className="flex items-start gap-2 rounded-lg border border-[#E3ECF4] p-2 text-xs text-[#425B73]"><input type="checkbox" checked={selectedWorkplanHypothesisIds.includes(id)} onChange={() => setSelectedWorkplanHypothesisIds((current) => toggleSelected(current, id))} className="mt-0.5 accent-[#1677A8]" /><span><strong>{String(hypothesis.hypothesis_code)}</strong> — {String(hypothesis.title || "Untitled")}</span></label>; })}</div> : <p className="text-xs text-amber-800">No current-scope hypotheses are available. Create a proposed hypothesis first or choose No hypothesis required.</p>}</div> : <div className="mt-3"><Field label="Why is a hypothesis not required?" value={hypothesisRationale} onChange={setHypothesisRationale} rows={2} required placeholder="Explain why the workplan can answer its approved-scope questions without a proposed explanatory hypothesis." /></div>}
          </div>

          <div className="mt-5"><div className="flex flex-wrap items-center justify-between gap-2"><div><h4 className="text-sm font-semibold text-[#102B49]">Procedures</h4><p className="mt-1 text-xs text-[#607991]">Procedure codes, sequence and JSON are generated by TTL. Each procedure must map to a mandate-permitted activity, at least one approved-scope question and an active operational owner.</p></div><button type="button" className={secondary} onClick={() => setProcedureDrafts((current) => [...current, newProcedureDraft()])}>Add procedure</button></div>
            <div className="mt-3 space-y-3">{procedureDrafts.map((procedure, index) => <div key={index} className="rounded-xl border border-[#DCE7F1] bg-[#FBFDFF] p-3"><div className="mb-3 flex items-center justify-between"><div className="text-xs font-semibold text-[#244B6A]">Procedure {index + 1} <span className="ml-1 text-[10px] font-normal text-[#607991]">Code generated on save</span></div>{procedureDrafts.length > 1 ? <button type="button" className="text-xs font-semibold text-rose-700 underline" onClick={() => removeProcedure(index)}>Remove</button> : null}</div>
                <div className="grid gap-3 md:grid-cols-2"><Field label="Procedure title" value={procedure.title} onChange={(value) => updateProcedure(index, { title: value })} required /><Field label="Method" value={procedure.method} onChange={(value) => updateProcedure(index, { method: value })} rows={3} required /><label className="block"><span className={label}>Mandate-permitted activity *</span><select className={input} value={procedure.permittedActivity} onChange={(event) => updateProcedure(index, { permittedActivity: event.target.value })} required><option value="">Select an approved activity</option>{(Array.isArray(activeScope.permitted_activities) ? activeScope.permitted_activities : []).map((activity) => <option key={String(activity)} value={String(activity)}>{String(activity)}</option>)}</select></label><Field label="Evidence needs (one per line)" value={procedure.evidenceNeeds} onChange={(value) => updateProcedure(index, { evidenceNeeds: value })} rows={2} /><Field label="Expected output" value={procedure.expectedOutput} onChange={(value) => updateProcedure(index, { expectedOutput: value })} rows={2} required />
                  <label className="block"><span className={label}>Accountable operational owner *</span><select className={input} value={procedure.ownerAssignmentId} onChange={(event) => updateProcedure(index, { ownerAssignmentId: event.target.value })} required><option value="">Select an active case-team owner</option>{activeOperationalAssignments.map((assignment) => <option key={String(assignment.assignment_id)} value={String(assignment.assignment_id)}>{formatIISLabel(String(assignment.role || ""))} · Internal user {String(assignment.principal_id || "—")}</option>)}</select></label>
                  <Field label="Due date and time (local)" type="datetime-local" value={procedure.dueAt} onChange={(value) => updateProcedure(index, { dueAt: value })} required />
                </div>
                <details className="mt-3 rounded-lg border border-[#E3ECF4] bg-white p-3"><summary className="cursor-pointer text-xs font-semibold text-[#244B6A]">Eligible Derived Artifact output types <span className="ml-1 font-normal text-[#607991]">({procedure.supportedArtifactTypes.length} selected)</span></summary><p className="mt-2 text-[11px] leading-5 text-[#607991]">Select every output category this exact procedure is approved and capable of producing. These declarations control later Derived Artifact registration; source evidence types remain separate. Leave empty when the procedure does not produce a registrable derivative.</p><div className="mt-3 grid gap-3 lg:grid-cols-2">{DERIVED_ARTIFACT_TYPE_GROUPS.map((group) => <fieldset key={group.category} className="rounded-lg border border-[#E3ECF4] p-2"><legend className="px-1 text-[10px] font-bold uppercase tracking-wide text-[#52718D]">{group.category}</legend><div className="grid gap-1 sm:grid-cols-2">{group.options.map((option) => <label key={option.value} className="flex items-start gap-2 rounded-md px-1.5 py-1 text-[11px] text-[#425B73] hover:bg-[#F7FAFD]"><input type="checkbox" checked={procedure.supportedArtifactTypes.includes(option.value)} onChange={() => updateProcedure(index, { supportedArtifactTypes: toggleSelected(procedure.supportedArtifactTypes, option.value) })} className="mt-0.5 accent-[#1677A8]" /><span>{option.label}</span></label>)}</div></fieldset>)}</div></details>
                <fieldset className="mt-3 rounded-lg border border-[#E3ECF4] p-2"><legend className="px-1 text-[11px] font-semibold text-[#244B6A]">Linked questions *</legend><div className="grid gap-1 md:grid-cols-2">{currentScopeQuestions.filter((question) => selectedWorkplanQuestionIds.includes(String(question.question_id))).map((question) => { const id = String(question.question_id); const checked = (procedure.questionIds ?? selectedWorkplanQuestionIds).includes(id); return <label key={id} className="flex items-start gap-2 text-xs text-[#425B73]"><input type="checkbox" checked={checked} onChange={() => updateProcedureQuestions(index, toggleSelected(procedure.questionIds ?? selectedWorkplanQuestionIds, id))} className="mt-0.5 accent-[#1677A8]" /><span>{String(question.question_code)} — {String(question.question_text || "")}</span></label>; })}</div></fieldset>
                {hypothesisMode === "REQUIRED" ? <fieldset className="mt-3 rounded-lg border border-[#E3ECF4] p-2"><legend className="px-1 text-[11px] font-semibold text-[#244B6A]">Linked hypotheses (optional per procedure)</legend><div className="grid gap-1 md:grid-cols-2">{activeScopeHypotheses.filter((hypothesis) => selectedWorkplanHypothesisIds.includes(String(hypothesis.hypothesis_id)) && (procedure.questionIds ?? selectedWorkplanQuestionIds).includes(String(hypothesis.question_id))).map((hypothesis) => { const id = String(hypothesis.hypothesis_id); const checked = (procedure.hypothesisIds ?? selectedWorkplanHypothesisIds).includes(id); return <label key={id} className="flex items-start gap-2 text-xs text-[#425B73]"><input type="checkbox" checked={checked} onChange={() => updateProcedure(index, { hypothesisIds: toggleSelected(procedure.hypothesisIds ?? selectedWorkplanHypothesisIds, id) })} className="mt-0.5 accent-[#1677A8]" /><span>{String(hypothesis.hypothesis_code)} — {String(hypothesis.title || "Untitled")}</span></label>; })}</div></fieldset> : null}
                {index > 0 ? <fieldset className="mt-3 rounded-lg border border-[#E3ECF4] p-2"><legend className="px-1 text-[11px] font-semibold text-[#244B6A]">Depends on earlier procedures</legend><div className="grid gap-1 md:grid-cols-2">{procedureDrafts.slice(0, index).map((prior, priorIndex) => { const code = `PRO-${String(priorIndex + 1).padStart(3, "0")}`; return <label key={code} className="flex items-start gap-2 text-xs text-[#425B73]"><input type="checkbox" checked={procedure.dependencies.includes(code)} onChange={() => updateProcedure(index, { dependencies: toggleSelected(procedure.dependencies, code) })} className="mt-0.5 accent-[#1677A8]" /><span>{`Procedure ${priorIndex + 1}`} — {prior.title || "Untitled procedure"}</span></label>; })}</div></fieldset> : null}
              </div>)}</div>
          </div>

          <div className="mt-5"><div className="flex flex-wrap items-center justify-between gap-2"><div><h4 className="text-sm font-semibold text-[#102B49]">Milestones</h4><p className="mt-1 text-xs text-[#607991]">Milestone codes, sequence and JSON are generated by TTL. Each milestone requires an accountable operational owner and acceptance criteria.</p></div><button type="button" className={secondary} onClick={() => setMilestoneDrafts((current) => [...current, newMilestoneDraft()])}>Add milestone</button></div>
            <div className="mt-3 space-y-3">{milestoneDrafts.map((milestone, index) => <div key={index} className="rounded-xl border border-[#DCE7F1] bg-[#FBFDFF] p-3"><div className="mb-3 flex items-center justify-between"><div className="text-xs font-semibold text-[#244B6A]">Milestone {index + 1} <span className="ml-1 text-[10px] font-normal text-[#607991]">Code generated on save</span></div>{milestoneDrafts.length > 1 ? <button type="button" className="text-xs font-semibold text-rose-700 underline" onClick={() => removeMilestone(index)}>Remove</button> : null}</div><div className="grid gap-3 md:grid-cols-2"><Field label="Milestone title" value={milestone.title} onChange={(value) => updateMilestone(index, { title: value })} required /><Field label="Description" value={milestone.description} onChange={(value) => updateMilestone(index, { description: value })} rows={2} required /><label className="block"><span className={label}>Accountable operational owner *</span><select className={input} value={milestone.ownerAssignmentId} onChange={(event) => updateMilestone(index, { ownerAssignmentId: event.target.value })} required><option value="">Select an active case-team owner</option>{activeOperationalAssignments.map((assignment) => <option key={String(assignment.assignment_id)} value={String(assignment.assignment_id)}>{formatIISLabel(String(assignment.role || ""))} · Internal user {String(assignment.principal_id || "—")}</option>)}</select></label><Field label="Due date and time (local)" type="datetime-local" value={milestone.dueAt} onChange={(value) => updateMilestone(index, { dueAt: value })} required /><div className="md:col-span-2"><Field label="Acceptance criteria (one per line)" value={milestone.acceptanceCriteria} onChange={(value) => updateMilestone(index, { acceptanceCriteria: value })} rows={2} required /></div></div>{index > 0 ? <fieldset className="mt-3 rounded-lg border border-[#E3ECF4] p-2"><legend className="px-1 text-[11px] font-semibold text-[#244B6A]">Depends on earlier milestones</legend><div className="grid gap-1 md:grid-cols-2">{milestoneDrafts.slice(0, index).map((prior, priorIndex) => { const code = `MS-${String(priorIndex + 1).padStart(3, "0")}`; return <label key={code} className="flex items-start gap-2 text-xs text-[#425B73]"><input type="checkbox" checked={milestone.dependencies.includes(code)} onChange={() => updateMilestone(index, { dependencies: toggleSelected(milestone.dependencies, code) })} className="mt-0.5 accent-[#1677A8]" /><span>{`Milestone ${priorIndex + 1}`} — {prior.title || "Untitled milestone"}</span></label>; })}</div></fieldset> : null}</div>)}</div>
          </div>

          <div className="mt-4 rounded-xl border border-[#DCE7F1] bg-[#F7FAFD] p-3 text-[11px] leading-5 text-[#607991]">TTL will generate the workplan ID and procedure/milestone codes; bind selected question and hypothesis IDs; serialize the structured payload; calculate the immutable plan hash; and record the case event. No raw JSON or technical identifier entry is required.</div>
          {!activeOperationalAssignments.length ? <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">No active Case Lead, Case Manager or Investigator assignment is available. Establish an eligible operational assignment through Governance &amp; Access before creating this workplan. An Auditor or independent Approver assignment cannot be used as a substitute.</div> : null}
          <IISActionButton type="submit" pending={busyActionKey === "create-workplan"} pendingLabel="Creating workplan draft…" className={`${button} mt-4`} disabled={busy || Boolean(planningLoadError) || Boolean(assignmentLoadError) || !currentScopeQuestions.length || !activeOperationalAssignments.length}>Create workplan draft</IISActionButton>
        </form>
        <section className={card}>
          <SectionTitle eyebrow="Workplan register" title="Submission, review and decision" description="The author/submitter cannot review. The author/submitter/reviewer cannot approve. Backend separation-of-duties checks are authoritative." />
          {(planning?.workplans || []).some((item) => String(item.status || "").toUpperCase() === "DRAFT") ? <div className={`mb-3 rounded-xl border p-3 text-xs leading-5 ${actorCanSubmitWorkplans ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-amber-200 bg-amber-50 text-amber-950"}`}>
            {actorCanSubmitWorkplans
              ? "Your current IIS case-access projection permits workplan submission. Submit only the displayed DRAFT version. Authorization V2 and backend case-access checks are still revalidated when you submit. After submission, an independent reviewer must act."
              : `Your current IIS case-access projection does not permit workplan submission. Ask an active Case Lead, Case Manager or Investigator assigned to this investigation to submit the DRAFT. ${assignmentLoadError ? "The case-team assignment register could not be loaded, so the available submitter cannot be confirmed. Retry the page or ask an authorized Case Manager to verify Governance & Access assignments." : activeOperationalAssignments.length ? "An active operational assignment exists; coordinate with the assigned case-team member to submit the DRAFT." : "No active operational submitter is currently listed. Ask an authorized Case Manager to review Governance & Access and establish an eligible case assignment."} Workspace ownership alone does not grant case-level submission authority.`}
          </div> : null}
          {(planning?.workplans || []).some((item) => String(item.status || "").toUpperCase() === "SUBMITTED") ? <div className={`mb-3 rounded-xl border p-3 text-xs leading-5 ${actorCanReviewWorkplans ? "border-sky-200 bg-sky-50 text-sky-950" : "border-slate-200 bg-slate-50 text-slate-700"}`}>
            {actorCanReviewWorkplans
              ? "Your current case-access projection passes the workplan-review role check. The backend still verifies the independent reviewer capability and prevents the author or submitter, case initiator, operational assignees and approvers from reviewing."
              : `This workplan is SUBMITTED and requires an independent Reviewer or Workplan Reviewer. ${assignmentLoadError ? "The case-team assignment register could not be loaded; retry or ask an authorized Case Manager to verify the reviewer assignment." : activeWorkplanReviewerAssignments.length ? "An eligible reviewer assignment is listed; coordinate with that assigned reviewer to complete the independent review." : "No active independent reviewer assignment is currently listed. Ask an authorized Case Manager to arrange an eligible reviewer through Governance & Access."} The author and submitter cannot review; operational case roles and Approver assignments cannot substitute for an independent reviewer.`}
          </div> : null}
          {(planning?.workplans || []).some((item) => String(item.status || "").toUpperCase() === "REVIEWED") ? <div className={`mb-3 rounded-xl border p-3 text-xs leading-5 ${actorCanApproveWorkplans ? "border-sky-200 bg-sky-50 text-sky-950" : "border-slate-200 bg-slate-50 text-slate-700"}`}>
            {actorCanApproveWorkplans
              ? "Your current case-access projection passes the Approver role check. Final approval still requires the independent reviewer recommendation, Authorization V2 decision capability and backend separation-of-duties validation."
              : `This workplan has been reviewed and requires an independent Approver. ${assignmentLoadError ? "The case-team assignment register could not be loaded; retry or ask an authorized Case Manager to verify the Approver assignment." : activeWorkplanApproverAssignments.length ? "An Approver assignment is listed; coordinate with that assigned approver to complete the governed decision." : "No active Approver assignment is currently listed. Ask the authorized IIS authority administrator to verify the case's authority-approver designation and resolve the gap through the approved authority-governance process. APPROVER is not assigned through ordinary Governance & Access case assignment."} The author, submitter and reviewer cannot approve it. Workspace ownership alone does not replace the assigned case-level Approver role.`}
          </div> : null}
          {planningLoadError ? <p className="text-xs text-amber-800">Workplan register retrieval failed: {showError(planningLoadError)}. This does not grant a reason to widen the current role or case assignment.</p> : (planning?.workplans?.length || 0) > 0 ? <>
            {((actorCanReviewWorkplans && (planning?.workplans || []).some((workplan) => String(workplan.status || "").toUpperCase() === "SUBMITTED")) || (actorCanApproveWorkplans && (planning?.workplans || []).some((workplan) => String(workplan.status || "").toUpperCase() === "REVIEWED"))) ? <div className="mb-3 max-w-2xl"><Field label="Review / decision rationale (minimum 16 characters)" value={workplanDecisionRationale} onChange={setWorkplanDecisionRationale} rows={2} required /></div> : null}
            <IISRegisterTable
              rows={(planning?.workplans || []).map((workplan, index) => ({ ...workplan, __rowKey: String(workplan.workplan_id || index) })) as AnyRecord[]}
              rowKey={(workplan) => String(workplan.__rowKey)}
              caption="Workplan version register"
              minWidthClass="min-w-[1050px]"
              loadedScopeNote="50 per page within the returned authorized case result."
              density="comfortable"
              columns={[
                { key: "version", label: "Workplan", className: "min-w-[125px]", render: (workplan) => <div className="font-semibold text-slate-900">Version {String(workplan.version_number || "—")}</div> },
                { key: "status", label: "Lifecycle", className: "min-w-[135px]", render: (workplan) => <span className="inline-flex rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] font-semibold uppercase tracking-wide text-slate-700">{formatIISLabel(String(workplan.status || "Not recorded"))}</span> },
                { key: "reference", label: "Workplan reference / integrity", className: "min-w-[280px]", render: (workplan) => <div className="break-all text-[10px] text-slate-600"><div className="font-mono">{String(workplan.workplan_id || "—")}</div><div className="mt-1 text-slate-400">Hash: {String(workplan.plan_hash || "Not returned")}</div></div> },
                { key: "recorded", label: "Recorded · EAT", className: "min-w-[170px]", render: (workplan) => <span className="whitespace-nowrap text-[10px] tabular-nums text-slate-600">{formatIISDateTime(workplan.created_at || workplan.submitted_at || workplan.updated_at)}</span> },
                { key: "actions", label: "Governed action", className: "min-w-[260px]", render: (workplan) => {
                  const version = Number(workplan.version_number);
                  const status = String(workplan.status || "").toUpperCase();
                  const pendingKey = (action: string) => `workplan:${version}:${action}`;
                  return <div className="flex flex-wrap items-center gap-2">
                    {status === "DRAFT" && actorCanSubmitWorkplans ? <IISActionButton type="button" className={secondary} pending={busyActionKey === pendingKey("submit")} pendingLabel="Submitting workplan…" disabled={busy || workplanSubmitInFlightRef.current.size > 0} onClick={() => void submitWorkplanVersion(version)}>Submit v{version}</IISActionButton> : null}
                    {status === "DRAFT" && !actorCanSubmitWorkplans ? <span className="text-[10px] text-amber-800">Awaiting an eligible operational submitter.</span> : null}
                    {status === "SUBMITTED" && actorCanReviewWorkplans ? <>
                      <IISActionButton type="button" className={secondary} pending={busyActionKey === pendingKey("recommend")} pendingLabel="Recording recommendation…" disabled={busy || workplanDecisionRationale.trim().length < 16} onClick={() => void runAction(() => institutionalInvestigationV2Api.reviewWorkplan(apiContext, version, { decision: "RECOMMEND", rationale: workplanDecisionRationale }), `Workplan v${version} independently recommended.`, pendingKey("recommend"), "Recording recommendation…")}>Recommend</IISActionButton>
                      <IISActionButton type="button" className={secondary} pending={busyActionKey === pendingKey("return")} pendingLabel="Returning workplan…" disabled={busy || workplanDecisionRationale.trim().length < 16} onClick={() => void runAction(() => institutionalInvestigationV2Api.reviewWorkplan(apiContext, version, { decision: "RETURN", rationale: workplanDecisionRationale }), `Workplan v${version} returned for revision.`, pendingKey("return"), "Returning workplan…")}>Return</IISActionButton>
                    </> : null}
                    {status === "SUBMITTED" && !actorCanReviewWorkplans ? <span className="text-[10px] text-slate-500">Awaiting an eligible independent reviewer.</span> : null}
                    {status === "REVIEWED" && actorCanApproveWorkplans ? <>
                      <IISActionButton type="button" className={secondary} pending={busyActionKey === pendingKey("approve")} pendingLabel="Recording approval…" disabled={busy || workplanDecisionRationale.trim().length < 16} onClick={() => void runAction(() => institutionalInvestigationV2Api.decideWorkplan(apiContext, version, { decision: "APPROVE", rationale: workplanDecisionRationale }), `Workplan v${version} approved; case planning pointer updated.`, pendingKey("approve"), "Recording approval…")}>Approve</IISActionButton>
                      <IISActionButton type="button" className={secondary} pending={busyActionKey === pendingKey("reject")} pendingLabel="Recording rejection…" disabled={busy || workplanDecisionRationale.trim().length < 16} onClick={() => void runAction(() => institutionalInvestigationV2Api.decideWorkplan(apiContext, version, { decision: "REJECT", rationale: workplanDecisionRationale }), `Workplan v${version} rejected.`, pendingKey("reject"), "Recording approval…")}>Reject</IISActionButton>
                    </> : null}
                    {status === "REVIEWED" && !actorCanApproveWorkplans ? <span className="text-[10px] text-slate-500">Awaiting an eligible independent approver.</span> : null}
                    {!["DRAFT", "SUBMITTED", "REVIEWED"].includes(status) ? <span className="text-[10px] text-slate-500">No action available in this state.</span> : null}
                  </div>;
                } },
              ]}
              emptyText="No workplan versions have been returned."
            />
          </> : <IISEmptyState title="No workplan versions" description="Create the first version after questions, hypotheses and operational owners are available." />}
        </section>
      </div>}
      </div>
    </section>
    <StateNotice message={notice} success={success} pending={busy} />
  </div>;
}
