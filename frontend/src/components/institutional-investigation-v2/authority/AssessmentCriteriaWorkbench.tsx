"use client";

import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import {
  formatIISDateTime,
  formatIISLabel,
  makeIISIdempotencyKey,
  institutionalInvestigationV2Api,
  type IISCaseApiContext,
  type IISRecordPayload,
} from "@/lib/institutional-investigation-v2-api";

type CriterionDraft = {
  statement: string;
  evaluation_method: string;
  acceptance_condition: string;
  failure_condition: string;
  evidence_requirements: string;
};

type WorkplanBinding = {
  workplan_id?: string;
  version_number?: number;
  scope_version_id?: string;
  scope_hash?: string;
  plan_hash?: string;
  question_ids?: string[];
} | null;

const panel = "rounded-2xl border border-[#D8E4F0] bg-white p-5 shadow-[0_8px_28px_rgba(15,39,71,0.05)]";
const input = "mt-1 w-full rounded-xl border border-[#C9D7E6] bg-white px-3 py-2.5 text-sm text-[#122B45] outline-none transition focus:border-[#1677A8] focus:ring-2 focus:ring-[#D7EEF8] disabled:bg-slate-50 disabled:text-slate-500";
const label = "block text-xs font-semibold text-[#18324E]";
const primary = "inline-flex min-h-9 items-center justify-center rounded-lg bg-[#102B49] px-3 py-2 text-xs font-semibold text-white transition hover:bg-[#17476C] disabled:cursor-not-allowed disabled:opacity-50";
const secondary = "inline-flex min-h-9 items-center justify-center rounded-lg border border-[#C8D8E8] bg-white px-3 py-2 text-xs font-semibold text-[#183B5B] transition hover:border-[#7FB8D6] hover:bg-[#F0F8FC] disabled:cursor-not-allowed disabled:opacity-50";

function newCriterion(): CriterionDraft {
  return {
    statement: "",
    evaluation_method: "",
    acceptance_condition: "",
    failure_condition: "",
    evidence_requirements: "",
  };
}

function textValue(value: unknown, fallback = ""): string {
  return value === null || value === undefined ? fallback : String(value);
}

function lines(value: string): string[] {
  return value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
}

function criteriaPayload(value: unknown): IISRecordPayload {
  if (value && typeof value === "object" && !Array.isArray(value)) return value as IISRecordPayload;
  if (typeof value === "string") {
    try {
      const parsed: unknown = JSON.parse(value);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed as IISRecordPayload;
    } catch {
      return {};
    }
  }
  return {};
}

function stateClass(status: string): string {
  const normalized = status.toUpperCase();
  if (normalized === "APPROVED") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (normalized === "RETURNED" || normalized === "REJECTED" || normalized === "SUPERSEDED") return "border-amber-200 bg-amber-50 text-amber-900";
  if (normalized === "REVIEWED") return "border-sky-200 bg-sky-50 text-sky-800";
  return "border-slate-200 bg-slate-100 text-slate-700";
}

function previewText(value: unknown, maxLength = 132): string {
  const normalized = textValue(value).replace(/\\s+/g, " ").trim();
  if (normalized.length <= maxLength) return normalized;
  return `${normalized.slice(0, maxLength - 1).trimEnd()}…`;
}

function revisionDetailsId(revisionId: string): string {
  return `criteria-revision-details-${revisionId.replace(/[^a-zA-Z0-9_-]/g, "-")}`;
}

export default function AssessmentCriteriaWorkbench({
  context,
  questions,
  scopeVersionId,
  scopeVersion,
  currentWorkplan,
  revisions,
  schemaAvailable,
  canCreate,
  canReview,
  canDecide,
  onRefresh,
}: {
  context: IISCaseApiContext;
  questions: IISRecordPayload[];
  scopeVersionId: string;
  scopeVersion: number | null;
  currentWorkplan: WorkplanBinding;
  revisions: IISRecordPayload[];
  schemaAvailable: boolean;
  canCreate: boolean;
  canReview: boolean;
  canDecide: boolean;
  onRefresh: () => void;
}) {
  const [questionId, setQuestionId] = useState("");
  const [rationale, setRationale] = useState("");
  const [criteria, setCriteria] = useState<CriterionDraft[]>([newCriterion()]);
  const [reviewRationaleByRevision, setReviewRationaleByRevision] = useState<Record<string, string>>({});
  const [decisionRationaleByRevision, setDecisionRationaleByRevision] = useState<Record<string, string>>({});
  const [idempotencyKey, setIdempotencyKey] = useState(() => makeIISIdempotencyKey("assessment-criteria-create"));
  const [busyKey, setBusyKey] = useState("");
  const [notice, setNotice] = useState("");
  const [noticeError, setNoticeError] = useState(false);
  const [historyExpanded, setHistoryExpanded] = useState(true);
  const [expandedRevisionIds, setExpandedRevisionIds] = useState<Record<string, boolean>>({});

  const currentWorkplanId = textValue(currentWorkplan?.workplan_id);
  const currentPlanVersion = Number(currentWorkplan?.version_number || 0);
  useEffect(() => {
    setIdempotencyKey(makeIISIdempotencyKey("assessment-criteria-create"));
  }, [currentWorkplanId, currentPlanVersion, scopeVersionId]);
  const eligibleQuestions = useMemo(() => {
    const included = new Set((currentWorkplan?.question_ids || []).map(String));
    return questions.filter((item) => included.has(String(item.question_id || "")));
  }, [questions, currentWorkplan?.question_ids]);
  const questionById = useMemo(() => new Map(questions.map((item) => [
    String(item.question_id || ""), item,
  ])), [questions]);
  const sortedRevisions = useMemo(() => [...revisions].sort((a, b) => {
    const byQuestion = textValue(a.question_code).localeCompare(textValue(b.question_code));
    if (byQuestion !== 0) return byQuestion;
    return Number(b.version_number || 0) - Number(a.version_number || 0);
  }), [revisions]);

  async function perform(key: string, action: () => Promise<unknown>, success: string) {
    if (busyKey) return;
    setBusyKey(key);
    setNotice("");
    setNoticeError(false);
    try {
      await action();
      setNotice(success);
      onRefresh();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "The assessment-criteria operation was not accepted.");
      setNoticeError(true);
    } finally {
      setBusyKey("");
    }
  }

  async function createDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!currentWorkplanId || !scopeVersionId) {
      setNotice("A current approved scope and approved workplan are required. No request was sent.");
      setNoticeError(true);
      return;
    }
    if (!eligibleQuestions.some((item) => String(item.question_id) === questionId)) {
      setNotice("Select a question included in the exact current approved workplan.");
      setNoticeError(true);
      return;
    }
    const bodyCriteria = criteria.map((item) => ({
      statement: item.statement.trim(),
      evaluation_method: item.evaluation_method.trim(),
      acceptance_condition: item.acceptance_condition.trim(),
      failure_condition: item.failure_condition.trim(),
      evidence_requirements: lines(item.evidence_requirements),
    }));
    await perform("create", async () => {
      await institutionalInvestigationV2Api.createAssessmentCriteriaRevision(context, questionId, {
        rationale: rationale.trim(),
        criteria: bodyCriteria,
        idempotency_key: idempotencyKey,
      });
      setRationale("");
      setCriteria([newCriterion()]);
      setIdempotencyKey(makeIISIdempotencyKey("assessment-criteria-create"));
    }, "Assessment-criteria draft created as an immutable revision. Its author can now submit it for independent review.");
  }

  const rotateIdempotencyKey = () => setIdempotencyKey(makeIISIdempotencyKey("assessment-criteria-create"));
  const updateCriterion = (index: number, patch: Partial<CriterionDraft>) => {
    setCriteria((current) => current.map((item, itemIndex) => itemIndex === index ? { ...item, ...patch } : item));
    rotateIdempotencyKey();
  };

  const addCriterion = () => {
    setCriteria((current) => current.length >= 25 ? current : [...current, newCriterion()]);
    rotateIdempotencyKey();
  };
  const removeCriterion = (index: number) => {
    setCriteria((current) => current.length <= 1 ? current : current.filter((_, itemIndex) => itemIndex !== index));
    rotateIdempotencyKey();
  };

  const schemaUnavailable = !schemaAvailable;
  return (
    <section className={panel}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[10px] font-bold uppercase tracking-[0.12em] text-[#52718D]">Assessment standards</div>
          <h3 className="mt-1 text-base font-semibold text-[#102B49]">Versioned assessment criteria</h3>
          <p className="mt-1 max-w-4xl text-xs leading-5 text-[#607991]">
            Criteria are separate immutable records linked to an approved scope question and the exact approved workplan. Only an independently reviewed and approved revision becomes effective.
          </p>
        </div>
        <div className="rounded-xl border border-[#D8E4F0] bg-[#F7FAFD] px-3 py-2 text-right">
          <div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Current basis</div>
          <div className="mt-1 text-xs font-semibold text-[#18324E]">Scope {scopeVersion ?? "—"} · Workplan {currentPlanVersion || "—"}</div>
        </div>
      </div>

      {schemaUnavailable ? (
        <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-950">
          <strong>Assessment criteria are not enabled yet.</strong>
          <p className="mt-1">The database extension has not been installed. Planning and Scope remains available; criteria operations stay disabled until the criteria tables, append-only controls and workspace isolation policies pass their database post-check.</p>
        </div>
      ) : !currentWorkplanId ? (
        <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-950">
          <strong>An approved workplan is required.</strong>
          <p className="mt-1">Complete the existing workplan submission, independent review and approval process before drafting assessment criteria.</p>
        </div>
      ) : null}

      <form onSubmit={createDraft} className="mt-5 space-y-4 rounded-xl border border-[#DCE7F1] bg-[#FBFDFF] p-4">
        <div>
          <h4 className="text-sm font-semibold text-[#18324E]">Draft criteria for a workplan question</h4>
          <p className="mt-1 text-[11px] leading-5 text-[#607991]">TTL assigns revision and criterion identities, binds the current scope/workplan hashes and records the immutable draft.</p>
        </div>
        <label className={label}>
          Approved-scope question
          <select className={input} value={questionId} onChange={(event) => { setQuestionId(event.target.value); rotateIdempotencyKey(); }} required disabled={schemaUnavailable || !currentWorkplanId || !canCreate}>
            <option value="">Select a question in the current approved workplan</option>
            {eligibleQuestions.map((question) => {
              const id = String(question.question_id || "");
              return <option key={id} value={id}>{textValue(question.question_code, "Question")} — {textValue(question.question_text).slice(0, 180)}</option>;
            })}
          </select>
        </label>
        <label className={label}>
          Criteria rationale
          <textarea className={input} rows={3} minLength={16} maxLength={5000} value={rationale} onChange={(event) => { setRationale(event.target.value); rotateIdempotencyKey(); }} required disabled={schemaUnavailable || !canCreate} placeholder="Explain why these criteria are appropriate to assess the selected approved-scope question." />
        </label>
        <div className="space-y-3">
          {criteria.map((item, index) => (
            <div key={`criterion-${index}`} className="rounded-xl border border-[#D8E4F0] bg-white p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="text-xs font-semibold text-[#183B5B]">Criterion {index + 1}</div>
                <button type="button" className={secondary} onClick={() => removeCriterion(index)} disabled={criteria.length <= 1 || schemaUnavailable || !canCreate}>Remove</button>
              </div>
              <div className="mt-3 grid gap-3 md:grid-cols-2">
                <label className={label}>
                  Criterion statement
                  <textarea className={input} rows={3} minLength={12} maxLength={1200} value={item.statement} onChange={(event) => updateCriterion(index, { statement: event.target.value })} required disabled={schemaUnavailable || !canCreate} placeholder="State the condition or standard that must be assessed." />
                </label>
                <label className={label}>
                  Evaluation method
                  <textarea className={input} rows={3} minLength={12} maxLength={2000} value={item.evaluation_method} onChange={(event) => updateCriterion(index, { evaluation_method: event.target.value })} required disabled={schemaUnavailable || !canCreate} placeholder="Describe the procedure, test or comparison used to evaluate this criterion." />
                </label>
                <label className={label}>
                  Acceptance condition
                  <textarea className={input} rows={2} minLength={8} maxLength={1500} value={item.acceptance_condition} onChange={(event) => updateCriterion(index, { acceptance_condition: event.target.value })} required disabled={schemaUnavailable || !canCreate} placeholder="Define the observable condition for a positive assessment." />
                </label>
                <label className={label}>
                  Failure condition
                  <textarea className={input} rows={2} minLength={8} maxLength={1500} value={item.failure_condition} onChange={(event) => updateCriterion(index, { failure_condition: event.target.value })} required disabled={schemaUnavailable || !canCreate} placeholder="Define the observable condition for a negative assessment." />
                </label>
                <label className={`${label} md:col-span-2`}>
                  Evidence requirements
                  <textarea className={input} rows={2} value={item.evidence_requirements} onChange={(event) => updateCriterion(index, { evidence_requirements: event.target.value })} disabled={schemaUnavailable || !canCreate} placeholder="One expected evidence characteristic per line. TTL converts these into structured entries." />
                </label>
              </div>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={secondary} onClick={addCriterion} disabled={criteria.length >= 25 || schemaUnavailable || !canCreate}>Add another criterion</button>
          <button type="submit" className={primary} disabled={Boolean(busyKey) || schemaUnavailable || !currentWorkplanId || !canCreate || !eligibleQuestions.length}>
            {busyKey === "create" ? "Creating immutable draft…" : "Create criteria draft"}
          </button>
          {!canCreate && !schemaUnavailable ? <span className="text-[11px] text-[#607991]">Draft creation requires the existing case planning update permission.</span> : null}
        </div>
      </form>

      {notice ? <div className={`mt-3 rounded-lg border px-3 py-2 text-xs leading-5 ${noticeError ? "border-rose-200 bg-rose-50 text-rose-900" : "border-emerald-200 bg-emerald-50 text-emerald-900"}`} role="status" aria-live="polite">{notice}</div> : null}

      <div className="mt-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h4 className="text-sm font-semibold text-[#18324E]">Criteria revision history</h4>
            <p className="mt-1 text-[11px] text-[#607991]">All captured revisions remain preserved. Expand a revision to inspect its full criteria, review record and final decision.</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] text-[#607991]">{revisions.length} revision{revisions.length === 1 ? "" : "s"}</span>
            {historyExpanded && sortedRevisions.length > 1 ? <>
              <button
                type="button"
                className={secondary}
                onClick={() => setExpandedRevisionIds(Object.fromEntries(sortedRevisions.map((revision) => [textValue(revision.revision_id), true])))}
              >Expand all</button>
              <button
                type="button"
                className={secondary}
                onClick={() => setExpandedRevisionIds({})}
              >Collapse all</button>
            </> : null}
            <button
              type="button"
              className={secondary}
              aria-expanded={historyExpanded}
              aria-controls="criteria-revision-history-list"
              onClick={() => setHistoryExpanded((current) => !current)}
            >{historyExpanded ? "Hide history" : "Show history"}</button>
          </div>
        </div>
        <div id="criteria-revision-history-list" hidden={!historyExpanded}>
          {sortedRevisions.length ? (
            <div className="mt-3 space-y-3">
              {sortedRevisions.map((revision) => {
                const revisionId = textValue(revision.revision_id);
                const revisionPanelId = revisionDetailsId(revisionId);
                const isExpanded = expandedRevisionIds[revisionId] === true;
                const question = questionById.get(textValue(revision.question_id));
                const status = textValue(revision.status, "UNKNOWN").toUpperCase();
                const payload = criteriaPayload(revision.criteria_payload_json);
                const details = Array.isArray(payload.criteria) ? payload.criteria as IISRecordPayload[] : [];
                const previewCriteria = details.slice(0, 3);
                const exactCurrentBinding = Boolean(
                  currentWorkplanId
                  && textValue(revision.workplan_id) === currentWorkplanId
                  && textValue(revision.scope_version_id) === scopeVersionId
                  && Number(revision.workplan_version_number || 0) === currentPlanVersion
                  && textValue(revision.scope_hash) === textValue(currentWorkplan?.scope_hash)
                  && textValue(revision.workplan_hash) === textValue(currentWorkplan?.plan_hash)
                  && textValue(revision.question_record_hash) === textValue(question?.record_hash)
                );
                const integrityValid = revision.integrity_valid === true;
                const reviewRationale = textValue(reviewRationaleByRevision[revisionId]);
                const decisionRationale = textValue(decisionRationaleByRevision[revisionId]);
                const canReviewRevision = revision.can_review === true && canReview && exactCurrentBinding;
                const canDecideRevision = revision.can_decide === true && canDecide && exactCurrentBinding;
                const effective = status === "APPROVED" && exactCurrentBinding && integrityValid
                  && textValue(revision.review_decision).toUpperCase() === "RECOMMEND"
                  && textValue(revision.final_decision).toUpperCase() === "APPROVE";
                const rationalePreview = previewText(payload.rationale, 240);
                return (
                  <article key={revisionId} className="rounded-xl border border-[#D8E4F0] bg-white p-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="text-sm font-semibold text-[#18324E]">{textValue(revision.question_code, textValue(question?.question_code, "Investigation question"))} · Revision {Number(revision.version_number || 0)}</div>
                        <div className="mt-1 text-[11px] text-[#607991]">Scope {textValue(revision.scope_version_id) === scopeVersionId ? (scopeVersion ?? "current") : "historical"} · Workplan {Number(revision.workplan_version_number || 0)} · {formatIISDateTime(revision.created_at)}</div>
                        <div className="mt-2 flex flex-wrap items-center gap-1.5">
                          <span className={`rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase ${stateClass(status)}`}>{formatIISLabel(status)}</span>
                          {effective ? <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[10px] font-bold text-emerald-800">Effective for current plan</span> : null}
                          <span className={`rounded-full border px-2 py-0.5 text-[9px] font-semibold ${integrityValid ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-rose-200 bg-rose-50 text-rose-900"}`}>{integrityValid ? "Integrity verified" : "Integrity failed"}</span>
                          <span className={`rounded-full border px-2 py-0.5 text-[9px] font-semibold ${exactCurrentBinding ? "border-sky-200 bg-sky-50 text-sky-800" : "border-slate-200 bg-slate-100 text-slate-700"}`}>{exactCurrentBinding ? "Current basis" : "Historical basis"}</span>
                          <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[9px] font-semibold text-slate-600">{details.length} criteria</span>
                          {revision.review_decision ? <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[9px] font-semibold text-slate-600">Review: {formatIISLabel(textValue(revision.review_decision))}</span> : null}
                          {revision.final_decision ? <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[9px] font-semibold text-slate-600">Decision: {formatIISLabel(textValue(revision.final_decision))}</span> : null}
                        </div>
                      </div>
                      <button
                        type="button"
                        className={secondary}
                        aria-expanded={isExpanded}
                        aria-controls={revisionPanelId}
                        onClick={() => setExpandedRevisionIds((current) => ({ ...current, [revisionId]: !current[revisionId] }))}
                      >{isExpanded ? "Collapse details" : "Expand details"}</button>
                    </div>

                    {!isExpanded ? (
                      <div className="mt-3 grid gap-3 rounded-lg border border-[#E3ECF4] bg-[#FBFDFF] p-3 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
                        <div className="min-w-0">
                          <div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Revision summary</div>
                          <p className="mt-1 text-xs leading-5 text-[#425B73]">{rationalePreview || "No rationale recorded"}</p>
                        </div>
                        <div className="min-w-0">
                          <div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Criteria preview</div>
                          {previewCriteria.length ? (
                            <ul className="mt-1 space-y-1.5">
                              {previewCriteria.map((criterion, index) => (
                                <li key={`${textValue(criterion.criterion_code, "criterion")}-${index}`} className="text-xs leading-5 text-[#425B73]">
                                  <span className="font-semibold text-[#183B5B]">{textValue(criterion.criterion_code, `AC-${String(index + 1).padStart(3, "0")}`)}</span>
                                  <span> · {previewText(criterion.statement, 156)}</span>
                                </li>
                              ))}
                            </ul>
                          ) : <p className="mt-1 text-xs text-[#607991]">No criteria are recorded in this revision.</p>}
                          {details.length > previewCriteria.length ? <p className="mt-1 text-[10px] font-semibold text-[#607991]">+ {details.length - previewCriteria.length} more criterion{details.length - previewCriteria.length === 1 ? "" : "a"} in full view</p> : null}
                        </div>
                      </div>
                    ) : null}

                    <div id={revisionPanelId} hidden={!isExpanded}>
                      {isExpanded ? (
                        <div className="mt-3 border-t border-[#E3ECF4] pt-3">
                        {!exactCurrentBinding && status !== "REJECTED" ? <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-[11px] leading-5 text-slate-600">Historical basis: this revision is not bound to the exact current approved scope, question and workplan hashes.</p> : null}
                        {!integrityValid ? <p className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[11px] leading-5 text-rose-900">Integrity verification failed. This revision cannot be treated as effective or advanced.</p> : null}
                        <p className="mt-3 whitespace-pre-wrap text-xs leading-5 text-[#425B73]">{textValue(payload.rationale, "No rationale recorded")}</p>
                        <div className="mt-3 space-y-2">
                          {details.map((criterion, index) => (
                            <div key={`${textValue(criterion.criterion_code, "criterion")}-${index}`} className="rounded-lg border border-[#E3ECF4] bg-[#FBFDFF] p-3">
                              <div className="text-xs font-semibold text-[#183B5B]">{textValue(criterion.criterion_code, `Criterion ${index + 1}`)} · {textValue(criterion.statement)}</div>
                              <div className="mt-2 grid gap-2 md:grid-cols-2">
                                <div><div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Evaluation method</div><p className="mt-1 whitespace-pre-wrap text-xs leading-5 text-[#425B73]">{textValue(criterion.evaluation_method, "Not recorded")}</p></div>
                                <div><div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Acceptance condition</div><p className="mt-1 whitespace-pre-wrap text-xs leading-5 text-[#425B73]">{textValue(criterion.acceptance_condition, "Not recorded")}</p></div>
                                <div><div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Failure condition</div><p className="mt-1 whitespace-pre-wrap text-xs leading-5 text-[#425B73]">{textValue(criterion.failure_condition, "Not recorded")}</p></div>
                                <div><div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Evidence requirements</div><ul className="mt-1 list-disc space-y-1 pl-4 text-xs leading-5 text-[#425B73]">{(Array.isArray(criterion.evidence_requirements) ? criterion.evidence_requirements : []).map((entry, entryIndex) => <li key={entryIndex}>{String(entry)}</li>)}</ul></div>
                              </div>
                            </div>
                          ))}
                        </div>
                        <div className="mt-3 grid gap-2 sm:grid-cols-2">
                          {revision.review_decision ? <div className="rounded-lg bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Independent review</div><div className="mt-1 text-xs font-semibold text-[#18324E]">{formatIISLabel(textValue(revision.review_decision))}</div><p className="mt-1 whitespace-pre-wrap text-xs leading-5 text-[#607991]">{textValue(revision.review_rationale)}</p></div> : null}
                          {revision.final_decision ? <div className="rounded-lg bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-[#607991]">Final decision</div><div className="mt-1 text-xs font-semibold text-[#18324E]">{formatIISLabel(textValue(revision.final_decision))}</div><p className="mt-1 whitespace-pre-wrap text-xs leading-5 text-[#607991]">{textValue(revision.decision_rationale)}</p></div> : null}
                        </div>
                        <div className="mt-3 flex flex-wrap items-center gap-2">
                          {revision.can_submit === true ? <button type="button" className={secondary} disabled={Boolean(busyKey)} onClick={() => perform(`submit:${revisionId}`, () => institutionalInvestigationV2Api.submitAssessmentCriteriaRevision(context, revisionId), "Criteria revision submitted. It is now awaiting independent review.")}>{busyKey === `submit:${revisionId}` ? "Submitting…" : "Submit for independent review"}</button> : null}
                          {canReviewRevision ? <>
                            <button type="button" className={secondary} disabled={Boolean(busyKey) || reviewRationale.trim().length < 16} aria-busy={busyKey === `review:${revisionId}`} onClick={() => perform(`review:${revisionId}`, () => institutionalInvestigationV2Api.reviewAssessmentCriteriaRevision(context, revisionId, { decision: "RECOMMEND", rationale: reviewRationale.trim() }), "Independent review recommendation recorded. Final approval remains a separate decision.")}>{busyKey === `review:${revisionId}` ? "Recommending\u2026" : "Recommend approval"}</button>
                            <button type="button" className={secondary} disabled={Boolean(busyKey) || reviewRationale.trim().length < 16} aria-busy={busyKey === `return:${revisionId}`} onClick={() => perform(`return:${revisionId}`, () => institutionalInvestigationV2Api.reviewAssessmentCriteriaRevision(context, revisionId, { decision: "RETURN", rationale: reviewRationale.trim() }), "Criteria revision returned with a recorded review rationale. A corrected successor revision is required.")}>{busyKey === `return:${revisionId}` ? "Returning\u2026" : "Return to author"}</button>
                          </> : null}
                          {canDecideRevision ? <>
                            <button type="button" className={primary} disabled={Boolean(busyKey) || decisionRationale.trim().length < 16} aria-busy={busyKey === `approve:${revisionId}`} onClick={() => perform(`approve:${revisionId}`, () => institutionalInvestigationV2Api.decideAssessmentCriteriaRevision(context, revisionId, { decision: "APPROVE", rationale: decisionRationale.trim() }), "Assessment criteria independently approved for this exact scope and workplan.")}>{busyKey === `approve:${revisionId}` ? "Approving\u2026" : "Approve revision"}</button>
                            <button type="button" className={secondary} disabled={Boolean(busyKey) || decisionRationale.trim().length < 16} aria-busy={busyKey === `reject:${revisionId}`} onClick={() => perform(`reject:${revisionId}`, () => institutionalInvestigationV2Api.decideAssessmentCriteriaRevision(context, revisionId, { decision: "REJECT", rationale: decisionRationale.trim() }), "Assessment criteria rejected. A successor revision is required for further consideration.")}>{busyKey === `reject:${revisionId}` ? "Rejecting\u2026" : "Reject revision"}</button>
                          </> : null}
                        </div>
                        {canReviewRevision ? <label className={`${label} mt-3`}>Independent review rationale (minimum 16 characters)<textarea className={input} rows={2} minLength={16} maxLength={5000} value={reviewRationale} onChange={(event) => setReviewRationaleByRevision((current) => ({ ...current, [revisionId]: event.target.value }))} placeholder="Record the basis for recommending approval or returning this revision." /></label> : null}
                        {canDecideRevision ? <label className={`${label} mt-3`}>Final decision rationale (minimum 16 characters)<textarea className={input} rows={2} minLength={16} maxLength={5000} value={decisionRationale} onChange={(event) => setDecisionRationaleByRevision((current) => ({ ...current, [revisionId]: event.target.value }))} placeholder="Record the basis for approving or rejecting this reviewed revision." /></label> : null}
                          <div className="mt-3 break-all text-[10px] text-[#71869A]">Integrity digest: {textValue(revision.revision_hash, "Not available")}</div>
                        </div>
                      ) : null}
                    </div>
                  </article>
                );
              })}
            </div>
          ) : (
            <div className="mt-3 rounded-xl border border-dashed border-[#C9D7E6] bg-[#FBFDFF] p-4 text-xs text-[#607991]">No assessment-criteria revisions have been created for this investigation yet.</div>
          )}
        </div>
      </div>
      <p className="mt-4 text-[10px] leading-5 text-[#71869A]">Backend authorization is authoritative. Every mutation revalidates case assignment, role, clearance, reviewer independence, approver separation, current scope and workplan hashes, and the immutable revision digest. This panel does not edit existing approved-scope questions.</p>
    </section>
  );
}
