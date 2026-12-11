"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  listPTLEntityDiscoveryCandidateDecisions,
  submitPTLEntityDiscoveryCandidateDecision,
  type PTLEntityDiscoveryCandidate,
  type PTLEntityDiscoveryCandidateDetail,
  type PTLEntityDiscoveryDecision,
  type PTLEntityDiscoveryDecisionType,
  type PTLSubject,
} from "@/lib/public-trust-layer-api";

const DECISION_LABELS: Record<PTLEntityDiscoveryDecisionType, string> = {
  LINK_EXISTING_SUBJECT: "Link to an existing PTL subject",
  PROPOSE_SUBJECT_CREATION: "Propose subject creation",
  REJECT_CANDIDATE: "Reject candidate",
  CONFIRM_SOURCE_IDENTIFIER: "Confirm source identifier",
  REJECT_SOURCE_IDENTIFIER: "Reject source identifier",
  REQUEST_CANDIDATE_MERGE: "Request candidate merge review",
};

const TERMINAL_CANDIDATE_STATUSES = new Set(["REJECTED", "SUPERSEDED"]);
const TERMINAL_IDENTIFIER_STATUSES = new Set(["CONFIRMED", "REJECTED", "RETIRED"]);

function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function formatLabel(value: string): string {
  return value
    .toLowerCase()
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function errorMessage(failure: unknown): string {
  if (failure instanceof Error && failure.message) return failure.message;
  if (typeof failure === "string") return failure;
  if (failure && typeof failure === "object") {
    const record = failure as Record<string, unknown>;
    const detail = record.detail;
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object") {
      const message = (detail as Record<string, unknown>).message;
      if (typeof message === "string") return message;
    }
    if (typeof record.message === "string") return record.message;
  }
  return "The request could not be completed. Refresh the candidate and decision history before retrying.";
}

function createDecisionId(): string {
  if (typeof globalThis.crypto?.randomUUID !== "function") {
    throw new Error("A secure browser UUID generator is required to submit a reviewer decision.");
  }
  return globalThis.crypto.randomUUID();
}

type PTLEvidenceObservation = PTLEntityDiscoveryCandidateDetail["evidence_observations"][number];
type PTLSourceIdentifier = PTLEntityDiscoveryCandidateDetail["identifiers"][number];
type PTLEvidenceObservationRow = {
  observation: PTLEvidenceObservation;
  sourceNamespace: string;
};

/**
 * Evidence observations store source-system provenance, while the canonical
 * source namespace is held on the candidate's source-identifier rows. Resolve
 * the namespace through the strongest shared source keys first. If the match
 * is ambiguous, display that ambiguity instead of inventing a namespace.
 */
function resolveEvidenceSourceNamespace(
  observation: PTLEvidenceObservation,
  identifiers: PTLSourceIdentifier[],
): string {
  const matchingIdentifiers = identifiers.filter((identifier) => {
    if (observation.source_system_id && identifier.source_system_id !== observation.source_system_id) return false;
    if (observation.source_system_key && identifier.source_system_key !== observation.source_system_key) return false;
    if (observation.provider_id && identifier.provider_id !== observation.provider_id) return false;
    return Boolean(observation.source_system_id || observation.source_system_key || observation.provider_id);
  });
  const namespaces = Array.from(new Set(
    matchingIdentifiers
      .map((identifier) => identifier.source_namespace_key)
      .filter((value): value is string => Boolean(value?.trim())),
  )).sort((left, right) => left.localeCompare(right));

  if (namespaces.length === 1) return namespaces[0];
  if (namespaces.length > 1) return `Ambiguous namespace match: ${namespaces.join(" · ")}`;
  if (observation.source_system_key && !observation.source_system_key.startsWith("sha256:")) {
    return observation.source_system_key;
  }
  if (observation.source_system_id && !observation.source_system_id.startsWith("sha256:")) {
    return observation.source_system_id;
  }
  if (observation.provider_id) return `Namespace unresolved · provider ${observation.provider_id}`;
  return "Source namespace not resolved";
}

function evidenceSearchText(row: PTLEvidenceObservationRow): string {
  const { observation } = row;
  return [
    row.sourceNamespace,
    observation.source_record_id,
    observation.source_record_type,
    observation.canonical_evidence_id,
    observation.evidence_version,
    observation.observation_id,
    observation.source_field_path,
    observation.source_field_value,
    observation.observation_kind,
    observation.source_system_id,
    observation.source_system_key,
    observation.provider_id,
  ].filter((value) => value !== null && value !== undefined).join(" ").toLocaleLowerCase();
}

type Props = {
  workspaceId: number;
  institutionSubjectId: string;
  candidate: PTLEntityDiscoveryCandidate;
  candidateDetail: PTLEntityDiscoveryCandidateDetail;
  candidates: PTLEntityDiscoveryCandidate[];
  subjects: PTLSubject[];
  onDecisionCommitted: (candidateId: string) => Promise<void>;
};

/**
 * Reviewer controls for PTL B3.1. All writes are delegated to the existing
 * PTL decision API; the backend enforces PTL Operating plus the approved
 * workspace-scoped `public_trust_layer:approve` action.
 *
 * This component never creates subjects or relationships and never performs
 * a physical candidate merge. Merge is a request recorded in the existing
 * append-only decision ledger.
 */
export default function PTLEntityDiscoveryReviewWorkspace({
  workspaceId,
  institutionSubjectId,
  candidate,
  candidateDetail,
  candidates,
  subjects,
  onDecisionCommitted,
}: Props) {
  const [decisionType, setDecisionType] = useState<PTLEntityDiscoveryDecisionType | "">("");
  const [rationale, setRationale] = useState("");
  const [targetSubjectId, setTargetSubjectId] = useState("");
  const [targetCandidateId, setTargetCandidateId] = useState("");
  const [sourceIdentifierId, setSourceIdentifierId] = useState("");
  const [evidenceObservationId, setEvidenceObservationId] = useState("");
  const [evidenceSearch, setEvidenceSearch] = useState("");
  const [reviewConfirmed, setReviewConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitNotice, setSubmitNotice] = useState<string | null>(null);
  const [history, setHistory] = useState<PTLEntityDiscoveryDecision[]>([]);
  const [historyPage, setHistoryPage] = useState(1);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const candidateIsTerminal = TERMINAL_CANDIDATE_STATUSES.has(candidate.candidate_status);
  const candidateIsLinked = candidate.candidate_status === "LINKED";

  const eligibleSubjects = useMemo(
    () => subjects.filter(
      (subject) => subject.subject_type === candidate.entity_kind
        && subject.subject_id !== candidate.accepted_subject_id
        && subject.profile_status !== "ARCHIVED",
    ),
    [subjects, candidate.entity_kind, candidate.accepted_subject_id],
  );

  const eligibleMergeCandidates = useMemo(
    () => candidates.filter(
      (item) => item.candidate_id !== candidate.candidate_id
        && item.entity_kind === candidate.entity_kind
        && !TERMINAL_CANDIDATE_STATUSES.has(item.candidate_status)
        && item.candidate_status !== "LINKED",
    ),
    [candidates, candidate.candidate_id, candidate.entity_kind],
  );

  const eligibleIdentifiers = useMemo(
    () => candidateDetail.identifiers.filter(
      (identifier) => !TERMINAL_IDENTIFIER_STATUSES.has(identifier.identifier_status.toUpperCase()),
    ),
    [candidateDetail.identifiers],
  );

  const evidenceObservationRows = useMemo<PTLEvidenceObservationRow[]>(
    () => candidateDetail.evidence_observations.map((observation) => ({
      observation,
      sourceNamespace: resolveEvidenceSourceNamespace(observation, candidateDetail.identifiers),
    })),
    [candidateDetail.evidence_observations, candidateDetail.identifiers],
  );

  const filteredEvidenceObservationRows = useMemo(() => {
    const query = evidenceSearch.trim().toLocaleLowerCase();
    if (!query) return evidenceObservationRows;
    return evidenceObservationRows.filter((row) => evidenceSearchText(row).includes(query));
  }, [evidenceObservationRows, evidenceSearch]);

  const selectedEvidenceObservation = useMemo(
    () => evidenceObservationRows.find((row) => row.observation.observation_id === evidenceObservationId) ?? null,
    [evidenceObservationRows, evidenceObservationId],
  );

  const availableDecisionTypes = useMemo(() => {
    if (candidateIsTerminal) return [] as PTLEntityDiscoveryDecisionType[];
    const options: PTLEntityDiscoveryDecisionType[] = [];
    if (!candidateIsLinked) {
      if (eligibleSubjects.length > 0) options.push("LINK_EXISTING_SUBJECT");
      options.push("PROPOSE_SUBJECT_CREATION", "REJECT_CANDIDATE");
      if (eligibleMergeCandidates.length > 0) options.push("REQUEST_CANDIDATE_MERGE");
    }
    if (eligibleIdentifiers.length > 0) {
      options.push("CONFIRM_SOURCE_IDENTIFIER", "REJECT_SOURCE_IDENTIFIER");
    }
    return options;
  }, [candidateIsTerminal, candidateIsLinked, eligibleSubjects.length, eligibleMergeCandidates.length, eligibleIdentifiers.length]);

  const refreshHistory = useCallback(async (page = 1, append = false) => {
    setHistoryLoading(true);
    setHistoryError(null);
    try {
      const result = await listPTLEntityDiscoveryCandidateDecisions(
        workspaceId,
        institutionSubjectId,
        candidate.candidate_id,
        page,
        25,
      );
      setHistory((current) => append ? [...current, ...result.items] : result.items);
      setHistoryPage(result.page);
      setHistoryTotal(result.total);
    } catch (failure) {
      setHistoryError(errorMessage(failure));
    } finally {
      setHistoryLoading(false);
    }
  }, [workspaceId, institutionSubjectId, candidate.candidate_id]);

  useEffect(() => {
    void refreshHistory(1, false);
  }, [refreshHistory]);

  useEffect(() => {
    if (decisionType && !availableDecisionTypes.includes(decisionType)) {
      setDecisionType("");
      setTargetSubjectId("");
      setTargetCandidateId("");
      setSourceIdentifierId("");
      setReviewConfirmed(false);
    }
  }, [decisionType, availableDecisionTypes]);

  useEffect(() => {
    setEvidenceObservationId("");
    setEvidenceSearch("");
  }, [candidate.candidate_id]);

  const requiresTargetSubject = decisionType === "LINK_EXISTING_SUBJECT";
  const requiresTargetCandidate = decisionType === "REQUEST_CANDIDATE_MERGE";
  const requiresSourceIdentifier = decisionType === "CONFIRM_SOURCE_IDENTIFIER"
    || decisionType === "REJECT_SOURCE_IDENTIFIER";
  const isTerminalWrite = decisionType === "REJECT_CANDIDATE";
  const selectedTargetSubject = eligibleSubjects.find((subject) => subject.subject_id === targetSubjectId);
  const selectedTargetCandidate = eligibleMergeCandidates.find((item) => item.candidate_id === targetCandidateId);
  const selectedSourceIdentifier = eligibleIdentifiers.find((item) => item.identifier_id === sourceIdentifierId);

  const formIsValid = Boolean(
    decisionType
      && rationale.trim().length >= 3
      && reviewConfirmed
      && (!requiresTargetSubject || selectedTargetSubject)
      && (!requiresTargetCandidate || selectedTargetCandidate)
      && (!requiresSourceIdentifier || selectedSourceIdentifier),
  );

  const submitDecision = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!decisionType || !formIsValid || submitting) return;

    setSubmitting(true);
    setSubmitError(null);
    setSubmitNotice(null);

    let decision: PTLEntityDiscoveryDecision;
    try {
      decision = await submitPTLEntityDiscoveryCandidateDecision(
        workspaceId,
        institutionSubjectId,
        candidate.candidate_id,
        {
          decision_id: createDecisionId(),
          expected_candidate_version: candidate.version_number,
          decision_type: decisionType,
          rationale: rationale.trim(),
          ...(requiresTargetSubject ? { target_subject_id: targetSubjectId } : {}),
          ...(requiresTargetCandidate ? {
            target_candidate_id: targetCandidateId,
            expected_target_candidate_version: selectedTargetCandidate?.version_number,
          } : {}),
          ...(requiresSourceIdentifier ? { source_identifier_id: sourceIdentifierId } : {}),
          ...(evidenceObservationId ? { evidence_observation_id: evidenceObservationId } : {}),
          decision_context_json: {
            contract: "PTL_B3.1",
            source_screen: "PROFILE_FOUNDATION_REVIEW",
            institution_subject_id: institutionSubjectId,
            candidate_version_reviewed: candidate.version_number,
            evidence_observation_selected: Boolean(evidenceObservationId),
          },
        },
      );
    } catch (failure) {
      setSubmitError(
        `${errorMessage(failure)} Refresh candidate and decision history before retrying. Do not repeat a request with a new decision ID until its outcome is checked.`,
      );
      setSubmitting(false);
      return;
    }

    setSubmitNotice(
      `${formatLabel(decision.decision_type)} recorded in the PTL decision history. No automatic subject creation, candidate merge, relationship creation or publication occurred.`,
    );
    setDecisionType("");
    setRationale("");
    setTargetSubjectId("");
    setTargetCandidateId("");
    setSourceIdentifierId("");
    setEvidenceObservationId("");
    setReviewConfirmed(false);

    try {
      await Promise.all([
        refreshHistory(1, false),
        onDecisionCommitted(candidate.candidate_id),
      ]);
    } catch (failure) {
      setHistoryError(`Decision was recorded, but the view could not refresh: ${errorMessage(failure)}`);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="mt-4 rounded-xl border border-indigo-200 bg-white p-3 sm:p-4" aria-label="PTL B3.1 reviewer decision workspace">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-indigo-700">PTL B3.1 · Reviewer-controlled reconciliation</div>
          <h4 className="mt-1 text-sm font-semibold text-slate-950">Identity decision and audit history</h4>
          <p className="mt-1 max-w-3xl text-[11px] leading-5 text-slate-600">
            Candidate version {candidate.version_number}. Decisions are append-only and version-checked. Submission requires PTL Operating access plus the separately approved workspace-scoped <code>public_trust_layer:approve</code> action; the backend is authoritative.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refreshHistory(1, false)}
          disabled={historyLoading || submitting}
          className="rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          {historyLoading ? "Refreshing…" : "Refresh decision history"}
        </button>
      </div>

      {candidateIsTerminal ? (
        <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-3 text-[11px] leading-5 text-slate-600">
          This candidate is {formatLabel(candidate.candidate_status).toLowerCase()} and the B3.1 service does not permit further candidate decisions. Its existing decision history remains available below.
        </div>
      ) : availableDecisionTypes.length === 0 ? (
        <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-3 text-[11px] leading-5 text-amber-900">
          No eligible decision action is available from the current candidate details. Confirm that a compatible PTL subject, reviewable source identifier or merge target exists.
        </div>
      ) : (
        <form onSubmit={submitDecision} className="mt-4 space-y-3">
          <div className="grid gap-3 md:grid-cols-2">
            <label className="space-y-1 text-[11px] font-semibold text-slate-700">
              Decision type
              <select
                value={decisionType}
                onChange={(event) => {
                  setDecisionType(event.target.value as PTLEntityDiscoveryDecisionType | "");
                  setTargetSubjectId("");
                  setTargetCandidateId("");
                  setSourceIdentifierId("");
                  setReviewConfirmed(false);
                }}
                required
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs font-normal text-slate-900"
              >
                <option value="">Select a reviewer decision…</option>
                {availableDecisionTypes.map((value) => (
                  <option key={value} value={value}>{DECISION_LABELS[value]}</option>
                ))}
              </select>
            </label>

            {requiresTargetSubject ? (
              <label className="space-y-1 text-[11px] font-semibold text-slate-700">
                Existing {candidate.entity_kind.toLowerCase()} subject
                <select
                  value={targetSubjectId}
                  onChange={(event) => setTargetSubjectId(event.target.value)}
                  required
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs font-normal text-slate-900"
                >
                  <option value="">Select an existing subject…</option>
                  {eligibleSubjects.map((subject) => (
                    <option key={subject.subject_id} value={subject.subject_id}>
                      {subject.display_name} · {subject.subject_code} · {formatLabel(subject.profile_status)}
                    </option>
                  ))}
                </select>
                <span className="block text-[10px] font-normal text-slate-500">Links this candidate to an existing same-kind subject. It does not create a relationship or publish a profile.</span>
              </label>
            ) : null}

            {requiresTargetCandidate ? (
              <label className="space-y-1 text-[11px] font-semibold text-slate-700">
                Same-kind candidate for merge review
                <select
                  value={targetCandidateId}
                  onChange={(event) => setTargetCandidateId(event.target.value)}
                  required
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs font-normal text-slate-900"
                >
                  <option value="">Select comparison candidate…</option>
                  {eligibleMergeCandidates.map((item) => (
                    <option key={item.candidate_id} value={item.candidate_id}>
                      {(item.candidate_display_name || item.candidate_legal_name || "Unnamed candidate")}
                      {` · ${item.candidate_id.slice(0, 8)} · v${item.version_number}`}
                    </option>
                  ))}
                </select>
                <span className="block text-[10px] font-normal text-slate-500">Records a merge request only. Candidate rows are not merged.</span>
              </label>
            ) : null}

            {requiresSourceIdentifier ? (
              <label className="space-y-1 text-[11px] font-semibold text-slate-700">
                Source identifier
                <select
                  value={sourceIdentifierId}
                  onChange={(event) => setSourceIdentifierId(event.target.value)}
                  required
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs font-normal text-slate-900"
                >
                  <option value="">Select source identifier…</option>
                  {eligibleIdentifiers.map((identifier) => (
                    <option key={identifier.identifier_id} value={identifier.identifier_id}>
                      {identifier.source_namespace_key} · {identifier.native_entity_id} · {formatLabel(identifier.identifier_status)}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}

            <div className="space-y-2 md:col-span-2" aria-label="Supporting evidence observation selector">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-[11px] font-semibold text-slate-700">
                    Supporting evidence observation <span className="font-normal text-slate-400">(optional)</span>
                  </div>
                  <p className="mt-0.5 text-[10px] font-normal leading-4 text-slate-500">
                    Select one exact field observation. Each entry retains its source record and canonical Evidence Registry reference.
                  </p>
                </div>
                <div className="flex items-center gap-2 text-[10px] text-slate-500">
                  <span>{filteredEvidenceObservationRows.length} of {evidenceObservationRows.length} observations</span>
                  {evidenceObservationId ? (
                    <button
                      type="button"
                      onClick={() => setEvidenceObservationId("")}
                      className="rounded-md border border-slate-300 px-2 py-1 font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      Clear selection
                    </button>
                  ) : null}
                </div>
              </div>

              <label className="block">
                <span className="sr-only">Search evidence by source namespace, record ID, field or value</span>
                <input
                  type="search"
                  value={evidenceSearch}
                  onChange={(event) => setEvidenceSearch(event.target.value)}
                  placeholder="Search namespace, source record ID, evidence ID, field or value…"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-normal text-slate-900 placeholder:text-slate-400"
                />
              </label>

              <div className="max-h-80 space-y-2 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-2" aria-label="Provenance-aware evidence observations">
                {filteredEvidenceObservationRows.length === 0 ? (
                  <p className="rounded-md border border-dashed border-slate-300 bg-white px-3 py-5 text-center text-[11px] text-slate-500">
                    No evidence observations match this search.
                  </p>
                ) : filteredEvidenceObservationRows.map(({ observation, sourceNamespace }) => {
                  const selected = evidenceObservationId === observation.observation_id;
                  const primaryTimestamp = observation.observed_at || observation.evidence_registered_at;
                  const timestampLabel = observation.observed_at ? "Observed" : "Registered";
                  return (
                    <button
                      key={observation.observation_id}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => setEvidenceObservationId((current) => current === observation.observation_id ? "" : observation.observation_id)}
                      className={`block w-full rounded-lg border px-3 py-2.5 text-left transition-colors focus:outline-none focus:ring-2 focus:ring-indigo-500 ${selected ? "border-indigo-400 bg-indigo-50 ring-1 ring-indigo-200" : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"}`}
                    >
                      <span className="flex flex-wrap items-start justify-between gap-2">
                        <span className="min-w-0 break-all text-[10px] font-bold text-indigo-800">{sourceNamespace}</span>
                        <span className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wide text-slate-600">{formatLabel(observation.observation_kind)}</span>
                      </span>
                      <span className="mt-1 grid gap-1 text-[10px] leading-4 sm:grid-cols-2">
                        <span className="block min-w-0">
                          <span className="font-semibold text-slate-500">Source record ID: </span>
                          <code className="break-all text-slate-800">{observation.source_record_id}</code>
                        </span>
                        <span className="block min-w-0">
                          <span className="font-semibold text-slate-500">Record type: </span>
                          <span className="break-words text-slate-800">{observation.source_record_type}</span>
                        </span>
                      </span>
                      <span className="mt-1 block min-w-0 text-[10px] leading-4">
                        <span className="font-semibold text-slate-500">Field: </span>
                        <code className="break-all text-slate-800">{observation.source_field_path}</code>
                      </span>
                      <span className="mt-1 block rounded-md bg-slate-50 px-2 py-1.5 text-[10px] leading-4 text-slate-800">
                        <span className="mr-1 font-semibold text-slate-500">Value:</span>
                        <span className="break-words">{observation.source_field_value}</span>
                      </span>
                      <span className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[9px] leading-4 text-slate-500">
                        <span>{timestampLabel}: {formatDateTime(primaryTimestamp)}</span>
                        {observation.evidence_registered_at && observation.observed_at ? (
                          <span>Registry recorded: {formatDateTime(observation.evidence_registered_at)}</span>
                        ) : null}
                        {observation.effective_at ? <span>Effective: {formatDateTime(observation.effective_at)}</span> : null}
                      </span>
                      <span className="mt-1 block break-all text-[9px] leading-4 text-slate-500">
                        Canonical evidence: <code>{observation.canonical_evidence_id}</code> · v{observation.evidence_version}
                      </span>
                      <span className="mt-0.5 block break-all text-[8px] leading-3 text-slate-400">
                        Observation ID: {observation.observation_id}
                      </span>
                      <span className="mt-1 block text-right text-[9px] font-semibold text-indigo-700">{selected ? "Selected · click to clear" : "Select this observation"}</span>
                    </button>
                  );
                })}
              </div>

              <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] leading-4 text-amber-900">
                Repeated field values are shown as separate source observations. Repetition alone does not establish independent corroboration or prove identity.
              </div>
              {selectedEvidenceObservation ? (
                <p className="text-[10px] font-medium text-indigo-800" role="status">
                  Selected evidence reference: {selectedEvidenceObservation.observation.canonical_evidence_id} · source record {selectedEvidenceObservation.observation.source_record_id}
                </p>
              ) : (
                <p className="text-[10px] text-slate-500">No single evidence observation selected. The reviewer rationale remains required.</p>
              )}
            </div>
          </div>

          <label className="block space-y-1 text-[11px] font-semibold text-slate-700">
            Reviewer rationale
            <textarea
              value={rationale}
              onChange={(event) => setRationale(event.target.value)}
              minLength={3}
              maxLength={2000}
              required
              rows={3}
              placeholder="Record the evidence-based reason for this identity decision."
              className="w-full resize-y rounded-lg border border-slate-300 px-3 py-2.5 text-xs font-normal leading-5 text-slate-900"
            />
            <span className="block text-right text-[10px] font-normal text-slate-500">{rationale.trim().length}/2,000 characters</span>
          </label>

          {isTerminalWrite ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[10px] leading-5 text-rose-900">
              Rejecting a candidate is a terminal state. The candidate cannot be reconsidered through the B3.1 decision endpoint after rejection.
            </div>
          ) : null}

          <label className="flex items-start gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-[10px] leading-5 text-slate-700">
            <input
              type="checkbox"
              checked={reviewConfirmed}
              onChange={(event) => setReviewConfirmed(event.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300"
            />
            <span>I have reviewed the candidate identifiers and available evidence and confirm that the rationale accurately records the decision being submitted.</span>
          </label>

          {submitError ? (
            <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[11px] leading-5 text-rose-900">{submitError}</div>
          ) : null}
          {submitNotice ? (
            <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-[11px] leading-5 text-emerald-900">{submitNotice}</div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="max-w-2xl text-[10px] leading-5 text-slate-500">
              The API verifies workspace scope, actor authorization, candidate version, target scope and idempotency. A conflict requires refreshing before a new decision is attempted.
            </p>
            <button
              type="submit"
              disabled={!formIsValid || submitting}
              className="inline-flex items-center justify-center rounded-lg bg-indigo-700 px-4 py-2.5 text-xs font-semibold text-white hover:bg-indigo-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? "Recording decision…" : "Record reviewer decision"}
            </button>
          </div>
        </form>
      )}

      <div className="mt-5 border-t border-slate-200 pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h5 className="text-xs font-semibold text-slate-900">Append-only decision history</h5>
            <p className="mt-0.5 text-[10px] text-slate-500">{historyTotal} recorded decision{historyTotal === 1 ? "" : "s"} for this candidate.</p>
          </div>
          {history.length < historyTotal ? (
            <button
              type="button"
              onClick={() => void refreshHistory(historyPage + 1, true)}
              disabled={historyLoading}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              {historyLoading ? "Loading…" : "Load older decisions"}
            </button>
          ) : null}
        </div>
        {historyError ? (
          <div role="alert" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] leading-5 text-amber-900">{historyError}</div>
        ) : null}
        {historyLoading && history.length === 0 ? (
          <p className="mt-3 text-[11px] text-slate-500">Loading reviewer history…</p>
        ) : history.length === 0 ? (
          <p className="mt-3 rounded-lg border border-dashed border-slate-300 px-3 py-3 text-center text-[11px] text-slate-500">No reviewer decisions have been recorded for this candidate.</p>
        ) : (
          <ol className="mt-3 space-y-2">
            {history.map((item) => (
              <li key={item.decision_id} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="text-[11px] font-semibold text-slate-900">{DECISION_LABELS[item.decision_type] ?? formatLabel(item.decision_type)}</div>
                  <time className="text-[10px] text-slate-500">{formatDateTime(item.created_at)}</time>
                </div>
                <p className="mt-1 whitespace-pre-wrap break-words text-[11px] leading-5 text-slate-700">{item.rationale}</p>
                <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-slate-500">
                  <span>Reviewer user ID: {item.decided_by_user_id}</span>
                  {item.target_subject_id ? <span>Target subject: {item.target_subject_id}</span> : null}
                  {item.target_candidate_id ? <span>Target candidate: {item.target_candidate_id}</span> : null}
                  {item.source_identifier_id ? <span>Source identifier: {item.source_identifier_id}</span> : null}
                </div>
                <div className="mt-1 break-all text-[9px] text-slate-400">Decision ID: {item.decision_id}</div>
              </li>
            ))}
          </ol>
        )}
      </div>
    </section>
  );
}
