"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Archive, Database, FileClock, LockKeyhole, RefreshCw, Save, ShieldCheck } from "lucide-react";
import { useOptionalWorkspaceTime } from "../WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../lib/workspace-time";
import LegalHoldRegister from "./LegalHoldRegister";
import DataGovernanceArchiveDispositionPanel from "./DataGovernanceArchiveDispositionPanel";
import {
  createDataGovernanceRetentionPolicy,
  createDataGovernanceRetentionPolicyVersion,
  submitDataGovernanceRetentionPolicyVersion,
  decideDataGovernanceRetentionSubmission,
  activateDataGovernanceRetentionPolicyVersion,
  evaluateDataGovernanceRetentionRecords,
  getDataGovernanceRetentionEvaluations,
  getDataGovernanceRetentionEvaluationHistory,
  getDataGovernanceOverview,
  updateDataGovernanceClassification,
  type DataGovernanceClassificationLevel,
  type DataGovernanceOverview,
  type DataGovernanceRecordType,
  type DataGovernanceRetentionEvaluation,
  type DataGovernanceRetentionEvaluationPage,
  type DataGovernanceRetentionEvaluationHistoryPage,
  type DataGovernanceSensitivityLevel,
  type RetentionPolicyCreate,
  type RetentionPolicyVersionCreate,
} from "../../lib/workspace-data-governance-v2-api";

const LEVELS: DataGovernanceClassificationLevel[] = ["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"];
const SENSITIVITY_LEVELS: DataGovernanceSensitivityLevel[] = ["INTERNAL", "CONFIDENTIAL", "RESTRICTED"];
const EMPTY_POLICY: RetentionPolicyCreate = {
  policy_key: "",
  record_type_code: "",
  policy_name: "",
  policy_description: "",
  retention_mode: "FIXED_PERIOD",
  retention_period_days: undefined,
  retention_start_event: "RECORD_CREATED",
  basis_type: "INSTITUTIONAL_POLICY",
  basis_reference: "",
  basis_description: "",
  change_reason: "",
};
const EMPTY_VERSION: RetentionPolicyVersionCreate = {
  expected_latest_version: 1,
  policy_name: "",
  policy_description: "",
  retention_mode: "FIXED_PERIOD",
  retention_period_days: undefined,
  retention_start_event: "RECORD_CREATED",
  basis_type: "INSTITUTIONAL_POLICY",
  basis_reference: "",
  basis_description: "",
  change_reason: "",
};

function label(value: string): string {
  return value.toLowerCase().replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function safeTimeZone(value: string | null | undefined): string {
  const candidate = value?.trim() || "UTC";
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: candidate });
    return candidate;
  } catch {
    return "UTC";
  }
}

function getTimeZoneParts(instant: number, timeZone: string) {
  const values = new Intl.DateTimeFormat("en-US", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(instant));
  const part = (type: Intl.DateTimeFormatPartTypes) => values.find((item) => item.type === type)?.value ?? "";
  return {
    year: Number(part("year")),
    month: Number(part("month")),
    day: Number(part("day")),
    hour: Number(part("hour")),
    minute: Number(part("minute")),
  };
}

function toWorkspaceDateTimeInput(value: string | null | undefined, timezone: string): string {
  if (!value) return "";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "";
  const parts = getTimeZoneParts(parsed.getTime(), safeTimeZone(timezone));
  const pad = (part: number) => String(part).padStart(2, "0");
  return `${parts.year}-${pad(parts.month)}-${pad(parts.day)}T${pad(parts.hour)}:${pad(parts.minute)}`;
}

function fromWorkspaceDateTimeInput(value: string, timezone: string): string | null {
  if (!value) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value);
  if (!match) throw new Error("Enter a valid workspace date and time.");
  const [, yearText, monthText, dayText, hourText, minuteText] = match;
  const target = {
    year: Number(yearText), month: Number(monthText), day: Number(dayText),
    hour: Number(hourText), minute: Number(minuteText),
  };
  const wallClockUtc = Date.UTC(target.year, target.month - 1, target.day, target.hour, target.minute);
  const normalized = new Date(wallClockUtc);
  if (normalized.getUTCFullYear() !== target.year || normalized.getUTCMonth() + 1 !== target.month
      || normalized.getUTCDate() !== target.day || target.hour > 23 || target.minute > 59) {
    throw new Error("Enter a valid workspace date and time.");
  }

  const zone = safeTimeZone(timezone);
  let candidate = wallClockUtc;
  for (let attempt = 0; attempt < 5; attempt += 1) {
    const observed = getTimeZoneParts(candidate, zone);
    const observedAsUtc = Date.UTC(observed.year, observed.month - 1, observed.day, observed.hour, observed.minute);
    const adjustment = wallClockUtc - observedAsUtc;
    if (adjustment === 0) return new Date(candidate).toISOString();
    candidate += adjustment;
  }
  throw new Error(`The selected local time does not exist in ${zone} because of a timezone transition. Choose another time.`);
}

function formatWorkspaceInstant(
  value: string | null | undefined,
  timezone: string,
  locale: string,
  dateFormat: string,
): string {
  if (!value) return "Not set";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return formatWorkspaceDateTime(value, timezone, { dateStyle: "medium", timeStyle: "short" }, locale, dateFormat);
}

export default function DataGovernancePanel({ workspaceId }: { workspaceId: number }) {
  const [data, setData] = useState<DataGovernanceOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [selectedCode, setSelectedCode] = useState<string>("");
  const [classificationLevel, setClassificationLevel] = useState<DataGovernanceClassificationLevel>("INTERNAL");
  const [sensitivityLevel, setSensitivityLevel] = useState<DataGovernanceSensitivityLevel>("INTERNAL");
  const [classificationRationale, setClassificationRationale] = useState("");
  const [classificationBasis, setClassificationBasis] = useState("");
  const [classificationReason, setClassificationReason] = useState("");
  const [policyDraft, setPolicyDraft] = useState<RetentionPolicyCreate>(EMPTY_POLICY);
  const [versionPolicyId, setVersionPolicyId] = useState("");
  const [versionDraft, setVersionDraft] = useState<RetentionPolicyVersionCreate>(EMPTY_VERSION);
  const [evaluationRecordType, setEvaluationRecordType] = useState("");
  const [evaluationSaving, setEvaluationSaving] = useState(false);
  const [evaluationError, setEvaluationError] = useState<string | null>(null);
  const [evaluationNotice, setEvaluationNotice] = useState<string | null>(null);
  const [evaluationItems, setEvaluationItems] = useState<DataGovernanceRetentionEvaluation[]>([]);
  const [evaluationPage, setEvaluationPage] = useState<DataGovernanceRetentionEvaluationPage["pagination"] | null>(null);
  const [evaluationOffset, setEvaluationOffset] = useState(0);
  const [evaluationSourceOffset, setEvaluationSourceOffset] = useState(0);
  const [evaluationHistoryMode, setEvaluationHistoryMode] = useState(false);
  const [evaluationHistory, setEvaluationHistory] = useState<DataGovernanceRetentionEvaluationHistoryPage | null>(null);
  const loadRequestId = useRef(0);
  const activeWorkspaceId = useRef(workspaceId);
  activeWorkspaceId.current = workspaceId;
  const workspaceTime = useOptionalWorkspaceTime();
  const workspaceTimezone = safeTimeZone(workspaceTime?.workspaceId === workspaceId ? workspaceTime.timezone : "UTC");
  const workspaceLocale = workspaceTime?.workspaceId === workspaceId ? workspaceTime.locale : "en-US";
  const workspaceDateFormat = workspaceTime?.workspaceId === workspaceId ? workspaceTime.dateFormat : "YYYY-MM-DD";
  const workspaceTimeLabel = workspaceTime?.workspaceId === workspaceId && workspaceTime.status === "ready"
    ? workspaceTimezone
    : "UTC fallback";

  const load = useCallback(async () => {
    if (activeWorkspaceId.current !== workspaceId) return;
    const requestId = ++loadRequestId.current;
    setLoading(true);
    setError(null);
    try {
      const result = await getDataGovernanceOverview(workspaceId);
      if (requestId !== loadRequestId.current || activeWorkspaceId.current !== workspaceId) return;
      if (result.workspace_id !== workspaceId) {
        throw new Error("Data Governance overview returned a different workspace.");
      }
      setData(result);
      const firstWorkspaceRecord = result.catalogue.find((item) => item.workspace_governance_eligible_now)
        ?? result.catalogue.find((item) => item.workspace_assignable);
      setSelectedCode((current) => result.catalogue.some((item) => item.record_type_code === current)
        ? current
        : firstWorkspaceRecord?.record_type_code || result.catalogue[0]?.record_type_code || "");
      setPolicyDraft((current) => {
        const recordType = result.catalogue.some((item) => item.record_type_code === current.record_type_code && item.workspace_governance_eligible_now)
          ? current.record_type_code
          : firstWorkspaceRecord?.record_type_code || "";
        const options = result.catalogue.find((item) => item.record_type_code === recordType)?.retention_start_event_options ?? [];
        return {
          ...current,
          record_type_code: recordType,
          retention_start_event: options.some((option) => option.value === current.retention_start_event)
            ? current.retention_start_event
            : options[0]?.value ?? "RECORD_CREATED",
        };
      });
      setVersionPolicyId((current) => result.retention_policies.some((item) => item.policy_id === current)
        ? current
        : result.retention_policies[0]?.policy_id || "");
      const activePolicy = result.retention_policies.find((item) => item.active_policy_version_id);
      setEvaluationRecordType((current) => result.catalogue.some((item) => item.record_type_code === current
        && result.retention_policies.some((policy) => policy.record_type_code === current && policy.active_policy_version_id))
        ? current
        : activePolicy?.record_type_code || "");
    } catch (err) {
      if (requestId !== loadRequestId.current || activeWorkspaceId.current !== workspaceId) return;
      setError(err instanceof Error ? err.message : "Unable to load Data Governance registry.");
    } finally {
      if (requestId === loadRequestId.current && activeWorkspaceId.current === workspaceId) setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    setData(null);
    setLoading(true);
    setSaving(false);
    setError(null);
    setNotice(null);
    setSelectedCode("");
    setVersionPolicyId("");
    setPolicyDraft(EMPTY_POLICY);
    setVersionDraft(EMPTY_VERSION);
    setEvaluationRecordType("");
    setEvaluationSaving(false);
    setEvaluationError(null);
    setEvaluationNotice(null);
    setEvaluationItems([]);
    setEvaluationPage(null);
    setEvaluationOffset(0);
    setEvaluationSourceOffset(0);
    setEvaluationHistoryMode(false);
    setEvaluationHistory(null);
  }, [workspaceId]);

  useEffect(() => {
    void load();
    return () => { loadRequestId.current += 1; };
  }, [load, reloadKey]);

  const assignments = useMemo(
    () => new Map((data?.classifications ?? []).map((item) => [item.record_type_code, item])),
    [data?.classifications],
  );
  const selectedRecord = data?.catalogue.find((item) => item.record_type_code === selectedCode) ?? null;
  const selectedAssignment = selectedCode ? assignments.get(selectedCode) : undefined;
  const selectedVersionPolicy = data?.retention_policies.find((item) => item.policy_id === versionPolicyId) ?? null;
  const successorBlockedByLifecycle = selectedVersionPolicy?.lifecycle_status === "SUBMITTED_PENDING_DECISION"
    || selectedVersionPolicy?.lifecycle_status === "APPROVED_NOT_ACTIVE";
  const selectedVersionRecord = selectedVersionPolicy
    ? data?.catalogue.find((item) => item.record_type_code === selectedVersionPolicy.record_type_code) ?? null
    : null;
  const policyDraftRecord = data?.catalogue.find((item) => item.record_type_code === policyDraft.record_type_code) ?? null;
  const policyDraftEvents = policyDraftRecord?.retention_start_event_options ?? [];
  const versionDraftEvents = selectedVersionRecord?.retention_start_event_options ?? [];
  const activeRetentionPolicies = data?.retention_policies.filter((policy) => Boolean(policy.active_policy_version_id)) ?? [];
  const activeEvaluationPolicy = activeRetentionPolicies.find((policy) => policy.record_type_code === evaluationRecordType) ?? null;
  const displayInstant = (value: string | null | undefined) =>
    formatWorkspaceInstant(value, workspaceTimezone, workspaceLocale, workspaceDateFormat);

  useEffect(() => {
    if (!selectedRecord) return;
    setClassificationLevel(selectedAssignment?.classification_level ?? selectedRecord.default_classification);
    setSensitivityLevel(selectedAssignment?.sensitivity_level ?? selectedRecord.default_sensitivity);
    setClassificationRationale(selectedAssignment?.rationale ?? "");
    setClassificationBasis(selectedAssignment?.legal_basis_reference ?? "");
    setClassificationReason("");
  }, [selectedCode, selectedRecord?.default_classification, selectedAssignment?.assignment_version]);

  useEffect(() => {
    if (!selectedVersionPolicy || selectedVersionPolicy.version_number === null) return;
    setVersionDraft({
      expected_latest_version: selectedVersionPolicy.version_number,
      policy_name: selectedVersionPolicy.policy_name ?? "",
      policy_description: selectedVersionPolicy.policy_description ?? "",
      retention_mode: selectedVersionPolicy.retention_mode ?? "FIXED_PERIOD",
      retention_period_days: selectedVersionPolicy.retention_period_days ?? undefined,
      retention_start_event: versionDraftEvents.some((option) => option.value === selectedVersionPolicy.retention_start_event)
        ? selectedVersionPolicy.retention_start_event as RetentionPolicyVersionCreate["retention_start_event"]
        : versionDraftEvents[0]?.value ?? "RECORD_CREATED",
      basis_type: (selectedVersionPolicy.basis_type as RetentionPolicyVersionCreate["basis_type"]) ?? "INSTITUTIONAL_POLICY",
      basis_reference: selectedVersionPolicy.basis_reference ?? "",
      basis_description: selectedVersionPolicy.basis_description ?? "",
      effective_from: selectedVersionPolicy.effective_from,
      change_reason: "",
    });
  }, [versionPolicyId, selectedVersionPolicy?.version_number, selectedVersionRecord?.record_type_code]);

  async function saveClassification(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedRecord || !selectedRecord.workspace_assignable || !selectedRecord.workspace_governance_eligible_now || !data?.permissions.manage_classifications) return;
    setSaving(true); setError(null); setNotice(null);
    try {
      await updateDataGovernanceClassification(workspaceId, selectedRecord.record_type_code, {
        expected_version: selectedAssignment?.assignment_version ?? 0,
        classification_level: classificationLevel,
        sensitivity_level: sensitivityLevel,
        rationale: classificationRationale,
        legal_basis_reference: classificationBasis.trim() || null,
        change_reason: classificationReason,
      });
      if (activeWorkspaceId.current !== workspaceId) return;
      setClassificationReason("");
      setNotice("Record classification saved and audited.");
      await load();
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) setError(err instanceof Error ? err.message : "Unable to save record classification.");
    } finally { if (activeWorkspaceId.current === workspaceId) setSaving(false); }
  }

  async function saveRetentionPolicy(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!data?.permissions.manage_retention || !policyDraft.record_type_code || !data.catalogue.some((item) => item.record_type_code === policyDraft.record_type_code && item.workspace_governance_eligible_now)) return;
    setSaving(true); setError(null); setNotice(null);
    try {
      await createDataGovernanceRetentionPolicy(workspaceId, {
        ...policyDraft,
        retention_period_days: policyDraft.retention_mode === "FIXED_PERIOD" ? Number(policyDraft.retention_period_days) : null,
      });
      if (activeWorkspaceId.current !== workspaceId) return;
      setPolicyDraft(EMPTY_POLICY);
      setNotice("Retention policy draft created. It is not yet published or enforced against records.");
      await load();
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) setError(err instanceof Error ? err.message : "Unable to create retention policy draft.");
    } finally { if (activeWorkspaceId.current === workspaceId) setSaving(false); }
  }

  async function saveRetentionPolicyVersion(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!data?.permissions.manage_retention || !selectedVersionPolicy || selectedVersionPolicy.version_number === null || !selectedVersionRecord?.workspace_governance_eligible_now) return;
    setSaving(true); setError(null); setNotice(null);
    try {
      await createDataGovernanceRetentionPolicyVersion(workspaceId, selectedVersionPolicy.policy_id, {
        ...versionDraft,
        retention_period_days: versionDraft.retention_mode === "FIXED_PERIOD" ? Number(versionDraft.retention_period_days) : null,
      });
      if (activeWorkspaceId.current !== workspaceId) return;
      setNotice("Successor retention policy version created as a draft. The previous version remains unchanged.");
      await load();
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) setError(err instanceof Error ? err.message : "Unable to create successor retention policy draft.");
    } finally { if (activeWorkspaceId.current === workspaceId) setSaving(false); }
  }


  async function submitRetentionVersion(policyId: string, versionId: string, latestVersion: number) {
    if (!data?.permissions.manage_retention) return;
    const reason = window.prompt("Submission reason (minimum 5 characters):");
    if (reason === null) return;
    if (reason.trim().length < 5) { setError("Enter a substantive submission reason of at least 5 characters."); return; }
    setSaving(true); setError(null); setNotice(null);
    try {
      await submitDataGovernanceRetentionPolicyVersion(workspaceId, policyId, versionId, {
        expected_latest_version: latestVersion,
        submission_reason: reason.trim(),
      });
      if (activeWorkspaceId.current !== workspaceId) return;
      setNotice("Retention policy version submitted. An independent reviewer must decide before activation.");
      await load();
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) setError(err instanceof Error ? err.message : "Unable to submit retention policy version.");
    } finally { if (activeWorkspaceId.current === workspaceId) setSaving(false); }
  }

  async function decideRetentionSubmission(submissionId: string, decisionCode: "APPROVED" | "REJECTED" | "CHANGES_REQUESTED") {
    if (!data?.permissions.manage_retention) return;
    const reason = window.prompt(`${label(decisionCode)} decision reason (minimum 5 characters):`);
    if (reason === null) return;
    if (reason.trim().length < 5) { setError("Enter a substantive decision reason of at least 5 characters."); return; }
    setSaving(true); setError(null); setNotice(null);
    try {
      await decideDataGovernanceRetentionSubmission(workspaceId, submissionId, {
        decision_code: decisionCode,
        decision_reason: reason.trim(),
      });
      if (activeWorkspaceId.current !== workspaceId) return;
      setNotice(`Independent retention policy decision recorded: ${label(decisionCode)}.`);
      await load();
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) setError(err instanceof Error ? err.message : "Unable to record retention policy decision.");
    } finally { if (activeWorkspaceId.current === workspaceId) setSaving(false); }
  }

  async function loadRetentionEvaluationPage(nextOffset = 0) {
    if (!evaluationRecordType) return;
    setEvaluationSaving(true);
    setEvaluationError(null);
    try {
      const result = await getDataGovernanceRetentionEvaluations(workspaceId, evaluationRecordType, 50, nextOffset);
      if (activeWorkspaceId.current !== workspaceId || result.workspace_id !== workspaceId) return;
      setEvaluationItems(result.items);
      setEvaluationPage(result.pagination);
      setEvaluationOffset(result.pagination.offset);
      setEvaluationHistoryMode(false);
      setEvaluationHistory(null);
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) setEvaluationError(err instanceof Error ? err.message : "Unable to load the current retention register.");
    } finally {
      if (activeWorkspaceId.current === workspaceId) setEvaluationSaving(false);
    }
  }

  async function runRetentionEvaluation() {
    if (!data?.permissions.manage_retention || !activeEvaluationPolicy) return;
    setEvaluationSaving(true);
    setEvaluationError(null);
    setEvaluationNotice(null);
    try {
      const result = await evaluateDataGovernanceRetentionRecords(workspaceId, evaluationRecordType, 50, evaluationSourceOffset);
      if (activeWorkspaceId.current !== workspaceId || result.workspace_id !== workspaceId) return;
      const counts = Object.entries(result.status_counts).map(([status, count]) => `${label(status)}: ${count}`).join(" · ");
      const nextOffset = result.page?.has_more && result.page.next_offset !== null ? result.page.next_offset : 0;
      setEvaluationSourceOffset(nextOffset);
      setEvaluationNotice(result.source_acquisition_status === "ROOT_METADATA_ACQUIRED"
        ? `Evaluated source page at offset ${evaluationSourceOffset}: ${result.records_evaluated} records. ${counts || "No records were returned."}${nextOffset === 0 ? " Source scan complete; another run will start from the first page." : ""}`
        : `No records were evaluated: ${label(result.source_acquisition_status)}.`);
      await loadRetentionEvaluationPage(0);
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) setEvaluationError(err instanceof Error ? err.message : "Unable to evaluate retention for this source page.");
    } finally {
      if (activeWorkspaceId.current === workspaceId) setEvaluationSaving(false);
    }
  }

  async function loadRetentionEvaluationHistory(nextOffset = 0) {
    if (!evaluationRecordType) return;
    setEvaluationSaving(true);
    setEvaluationError(null);
    try {
      const result = await getDataGovernanceRetentionEvaluationHistory(workspaceId, evaluationRecordType, 50, nextOffset);
      if (activeWorkspaceId.current !== workspaceId || result.workspace_id !== workspaceId) return;
      setEvaluationHistory(result);
      setEvaluationItems(result.items);
      setEvaluationPage(result.pagination);
      setEvaluationOffset(result.pagination.offset);
      setEvaluationHistoryMode(true);
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) setEvaluationError(err instanceof Error ? err.message : "Unable to load immutable retention evaluation history.");
    } finally {
      if (activeWorkspaceId.current === workspaceId) setEvaluationSaving(false);
    }
  }

  async function activateRetentionVersion(policyId: string, versionId: string) {
    if (!data?.permissions.manage_retention) return;
    const reason = window.prompt("Activation reason (minimum 5 characters). Activation does not evaluate or delete records:");
    if (reason === null) return;
    if (reason.trim().length < 5) { setError("Enter a substantive activation reason of at least 5 characters."); return; }
    setSaving(true); setError(null); setNotice(null);
    try {
      await activateDataGovernanceRetentionPolicyVersion(workspaceId, policyId, {
        policy_version_id: versionId,
        activation_reason: reason.trim(),
      });
      if (activeWorkspaceId.current !== workspaceId) return;
      setNotice("Retention policy version manually activated. No record-level evaluation, archival or disposition was executed.");
      await load();
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) setError(err instanceof Error ? err.message : "Unable to activate retention policy version.");
    } finally { if (activeWorkspaceId.current === workspaceId) setSaving(false); }
  }

  if (loading && !data) return <div role="status" className="mt-7 rounded-xl border border-slate-200 bg-slate-50 p-5 text-xs text-slate-500">Loading governed record catalogue…</div>;
  if (error && !data) return <div role="alert" className="mt-7 rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800">{error} <button type="button" onClick={() => setReloadKey((value) => value + 1)} className="ml-2 font-semibold underline">Retry</button></div>;

  return (
    <div className="mt-7 space-y-7">
      {error ? <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">{error}</div> : null}
      {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-800">{notice}</div> : null}

      <div className="rounded-xl border border-amber-200 bg-amber-50 p-4">
        <div className="flex items-start gap-3">
          <ShieldCheck size={18} className="mt-0.5 shrink-0 text-amber-800" />
          <div>
            <p className="text-xs font-semibold text-amber-950">Retention governance — controlled approval and manual activation</p>
            <p className="mt-1 text-xs leading-5 text-amber-900">This release governs immutable retention-policy versions through submission, independent decision and explicit activation. Record-level expiry evaluation is available as an explicit, bounded operation. Legal holds, preservation release, archival and disposition remain separate governed controls and are not performed by this operation.</p>
          </div>
        </div>
      </div>

      <section aria-labelledby="dg-control-availability-heading" className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="mb-4">
          <h3 id="dg-control-availability-heading" className="text-sm font-semibold text-slate-950">Governance control availability</h3>
          <p className="mt-1 text-xs leading-5 text-slate-500">These control states come from the Data Governance service. Draft configuration does not imply operational retention, preservation or disposal authority.</p>
        </div>
        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
          {[
            { name: "Record-level retention evaluation", state: data?.controls.record_level_retention_evaluation },
            { name: "Preservation-hold management · DG-08", state: data?.controls.preservation_hold_management },
            { name: "Verified record archival · DG-09", state: data?.controls.archival_execution },
            { name: "Controlled disposition review · DG-10", state: data?.controls.controlled_disposition },
            { name: "Automatic disposition", state: data?.controls.automatic_disposition ? "ENABLED" : "DISABLED" },
          ].map((control) => <div key={control.name} className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <p className="text-[10px] font-medium leading-4 text-slate-600">{control.name}</p>
            <p className="mt-1 text-[11px] font-semibold text-slate-800">{label(String(control.state ?? "NOT_REPORTED"))}</p>
          </div>)}
        </div>
        <p className="mt-3 text-[10px] leading-4 text-slate-500">Retention policy effect: {label(data?.controls.policy_creation_effect ?? "NOT_REPORTED")}. Source disposition executor: {label(data?.controls.source_disposition_executor ?? "NOT_REPORTED")}. Automatic disposition remains disabled.</p>
      </section>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4"><div className="flex items-center gap-2 text-slate-500"><Database size={15}/><span className="text-[10px] font-semibold uppercase tracking-wide">Catalogue families</span></div><p className="mt-2 text-2xl font-semibold text-slate-950">{data?.catalogue.length ?? 0}</p><p className="mt-1 text-[11px] text-slate-500">Platform-controlled record types</p></div>
        <div className="rounded-xl border border-slate-200 bg-white p-4"><div className="flex items-center gap-2 text-slate-500"><ShieldCheck size={15}/><span className="text-[10px] font-semibold uppercase tracking-wide">Classification coverage</span></div><p className="mt-2 text-2xl font-semibold text-slate-950">{data?.classification_coverage.coverage_percentage ?? 0}%</p><p className="mt-1 text-[11px] text-slate-500">{data?.classification_coverage.classified_families ?? 0} of {data?.classification_coverage.eligible_families ?? 0} eligible families classified</p></div>
        <div className="rounded-xl border border-slate-200 bg-white p-4"><div className="flex items-center gap-2 text-slate-500"><FileClock size={15}/><span className="text-[10px] font-semibold uppercase tracking-wide">Policy drafts</span></div><p className="mt-2 text-2xl font-semibold text-slate-950">{data?.retention_policies.length ?? 0}</p><p className="mt-1 text-[11px] text-slate-500">Versioned, not yet enforced</p></div>
        <div className="rounded-xl border border-slate-200 bg-white p-4"><div className="flex items-center gap-2 text-slate-500"><Archive size={15}/><span className="text-[10px] font-semibold uppercase tracking-wide">Disposition</span></div><p className="mt-2 text-sm font-semibold text-slate-950">Review only</p><p className="mt-1 text-[11px] text-slate-500">Independent request and decision; execution disabled</p></div>
      </div>

      <section aria-labelledby="dg-classification-coverage-heading" className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
          <div>
            <h3 id="dg-classification-coverage-heading" className="text-sm font-semibold text-slate-950">Workspace classification coverage</h3>
            <p className="mt-1 text-xs leading-5 text-slate-500">Coverage is measured only against active, currently effective workspace-governed catalogue families. Catalogue defaults are reference suggestions and never count as assigned classifications.</p>
          </div>
          <span className="w-fit rounded-full border border-slate-200 px-2.5 py-1 text-[10px] font-semibold text-slate-700">{data?.classification_coverage.is_complete ? "Coverage complete" : "Review outstanding families"}</span>
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] uppercase tracking-wide text-slate-500">Eligible families</p><p className="mt-1 text-xl font-semibold text-slate-950">{data?.classification_coverage.eligible_families ?? 0}</p></div>
          <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] uppercase tracking-wide text-slate-500">Classified</p><p className="mt-1 text-xl font-semibold text-slate-950">{data?.classification_coverage.classified_families ?? 0}</p></div>
          <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] uppercase tracking-wide text-slate-500">Unclassified</p><p className="mt-1 text-xl font-semibold text-slate-950">{data?.classification_coverage.unclassified_families ?? 0}</p></div>
        </div>
        <div className="mt-4" role="progressbar" aria-label="Workspace classification coverage" aria-valuemin={0} aria-valuemax={100} aria-valuenow={data?.classification_coverage.coverage_percentage ?? 0}>
          <div className="mb-1 flex items-center justify-between text-[10px] text-slate-500"><span>Classification coverage</span><span>{data?.classification_coverage.coverage_percentage ?? 0}%</span></div>
          <div className="h-2 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-slate-800" style={{ width: `${Math.max(0, Math.min(100, data?.classification_coverage.coverage_percentage ?? 0))}%` }} /></div>
        </div>
        {data?.classification_coverage.by_product_domain.length ? <div className="mt-5 grid gap-2 md:grid-cols-2 xl:grid-cols-3">
          {data.classification_coverage.by_product_domain.map((domain) => <div key={domain.product_domain} className="rounded-lg border border-slate-200 p-3"><div className="flex items-center justify-between gap-2"><p className="text-xs font-semibold text-slate-800">{label(domain.product_domain)}</p><p className="text-[10px] tabular-nums text-slate-500">{domain.coverage_percentage}%</p></div><p className="mt-1 text-[10px] text-slate-500">{domain.classified_families} classified · {domain.unclassified_families} outstanding · {domain.eligible_families} eligible</p></div>)}
        </div> : <p className="mt-4 rounded-lg border border-dashed border-slate-300 p-3 text-xs text-slate-500">No active, currently effective workspace catalogue families are eligible for classification.</p>}
        {data?.classification_coverage.unclassified_record_type_codes.length ? <div className="mt-5 border-t border-slate-200 pt-4">
          <div className="flex items-center justify-between gap-2"><h4 className="text-xs font-semibold text-slate-900">Classification work queue</h4><span className="text-[10px] text-slate-500">Manual decisions · one family at a time</span></div>
          <div className="mt-2 flex flex-wrap gap-2">
            {data.classification_coverage.unclassified_record_type_codes.map((code) => {
              const item = data.catalogue.find((record) => record.record_type_code === code);
              if (!item) return null;
              return <button key={code} type="button" onClick={() => setSelectedCode(code)} className={`rounded-lg border px-3 py-2 text-left text-[11px] font-medium ${selectedCode === code ? "border-slate-900 bg-slate-100 text-slate-950" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}>{item.record_type_label}<span className="ml-2 text-[9px] text-slate-400">Review</span></button>;
            })}
          </div>
        </div> : null}
        <p className="mt-4 border-t border-slate-100 pt-3 text-[10px] leading-4 text-slate-500">Stored assignments: {data?.classification_coverage.stored_assignments ?? 0}. Assignments outside the current catalogue window: {data?.classification_coverage.assignments_outside_effective_window ?? 0}. Assignments without an active catalogue entry: {data?.classification_coverage.assignments_without_active_catalogue_entry ?? 0}. These do not inflate current coverage. No assignments are created automatically.</p>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white">
        <div className="flex flex-col gap-2 border-b border-slate-200 p-5 sm:flex-row sm:items-center sm:justify-between">
          <div><h3 className="text-sm font-semibold text-slate-950">Governed record catalogue</h3><p className="mt-1 text-xs leading-5 text-slate-500">Platform-controlled record families and source adapter contracts. Source identifiers are fixed by TTL and cannot be entered as arbitrary table names.</p></div>
          <button type="button" onClick={() => setReloadKey((value) => value + 1)} disabled={loading} className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-wait disabled:opacity-60"><RefreshCw size={13}/>{loading ? "Refreshing…" : "Refresh"}</button>
        </div>
        <div className="grid gap-0 lg:grid-cols-[minmax(0,1fr)_minmax(300px,0.85fr)]">
          <div className="max-h-[560px] divide-y divide-slate-100 overflow-auto">
            {(data?.catalogue ?? []).map((item: DataGovernanceRecordType) => {
              const assignment = assignments.get(item.record_type_code);
              const currentLevel = assignment?.classification_level ?? "UNASSIGNED";
              const active = selectedCode === item.record_type_code;
              const classificationState = item.classification_status;
              return <button key={item.record_type_code} type="button" onClick={() => setSelectedCode(item.record_type_code)} className={`block w-full border-l-2 px-4 py-3 text-left transition ${active ? "border-slate-950 bg-slate-50" : "border-transparent hover:bg-slate-50"}`}>
                <div className="flex items-start justify-between gap-3"><span className="text-xs font-semibold text-slate-900">{item.record_type_label}</span><span className="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-600">{currentLevel}</span></div>
                <p className="mt-1 text-[10px] font-medium text-slate-500">{label(classificationState)}</p>
                <p className="mt-1 text-[11px] leading-5 text-slate-500">{item.description}</p>
                <p className="mt-1 text-[10px] text-slate-400">Catalogue suggestion: {item.default_classification} / {item.default_sensitivity} · not assigned</p>
                <p className="mt-1 text-[10px] text-slate-400">{label(item.product_domain)} · {item.source_adapter_key} · {item.integrity_requirement}</p>
                <p className="mt-1 text-[10px] text-slate-500">{item.workspace_assignable ? "Workspace-governed" : `${label(item.scope_kind)} scope · managed outside workspace settings`} · {item.is_currently_effective ? "Currently effective" : "Outside effective window"}</p>
                <p className="mt-1 text-[10px] text-slate-500">Source mapping: {label(item.adapter_mapping.mapping_status)}</p>
                <p className="mt-1 text-[10px] text-slate-400">Effective from {displayInstant(item.effective_from)} · {item.effective_until ? `until ${displayInstant(item.effective_until)}` : "no end date"} · {workspaceTimeLabel}</p>
              </button>;
            })}
          </div>
          <div className="border-t border-slate-200 p-5 lg:border-l lg:border-t-0">
            {selectedRecord ? <>
              <details
                key={selectedRecord.record_type_code}
                aria-label="Source adapter mapping"
                className="mb-5 rounded-lg border border-slate-200 bg-slate-50 p-3"
              >
                <summary
                  aria-controls={`dg-source-adapter-mapping-${selectedRecord.record_type_code}`}
                  className="cursor-pointer rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-slate-700"
                >
                  <span className="flex items-start justify-between gap-3">
                    <span className="min-w-0">
                      <span className="block text-xs font-semibold text-slate-900">Source adapter mapping</span>
                      <span className="mt-1 block text-[10px] text-slate-500">
                        Registry {selectedRecord.adapter_mapping.registry_version} / {selectedRecord.adapter_mapping.scope_mode}
                      </span>
                      <span className="mt-1 block text-[10px] text-slate-500">
                        Contract binding: {label(selectedRecord.adapter_mapping.binding_status)} / Source activation: {selectedRecord.adapter_mapping.activation_enabled ? "Enabled" : "Disabled"}
                      </span>
                    </span>
                    <span className="shrink-0 rounded-full border border-slate-300 bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-700">
                      {label(selectedRecord.adapter_mapping.mapping_status)}
                    </span>
                  </span>
                  <span className="mt-2 block text-[10px] font-medium text-slate-600">
                    View mapping scope, included and excluded sources, and safety notes
                  </span>
                </summary>

                <div
                  id={`dg-source-adapter-mapping-${selectedRecord.record_type_code}`}
                  className="mt-3 border-t border-slate-200 pt-3"
                >
                  <p className="text-[11px] leading-5 text-slate-600">
                    {selectedRecord.adapter_mapping.scope_summary}
                  </p>

                  {selectedRecord.adapter_mapping.source_relations.length ? <div className="mt-3">
                    <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Included sources</p>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {selectedRecord.adapter_mapping.source_relations.map((relation) => <span key={relation.relation_name} className="rounded-md border border-slate-200 bg-white px-2 py-1 font-mono text-[9px] text-slate-600">{relation.relation_name}</span>)}
                    </div>
                  </div> : null}

                  {selectedRecord.adapter_mapping.excluded_relations.length ? <div className="mt-3">
                    <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Excluded / unresolved sources</p>
                    <div className="mt-1 space-y-1">
                      {selectedRecord.adapter_mapping.excluded_relations.map((relation) => <p key={relation.relation_name} className="text-[10px] leading-4 text-slate-600"><span className="font-mono">{relation.relation_name}</span> - {relation.reason}</p>)}
                    </div>
                  </div> : null}

                  {selectedRecord.adapter_mapping.safety_notes.length ? <ul className="mt-3 list-disc space-y-1 pl-4 text-[10px] leading-4 text-slate-600">
                    {selectedRecord.adapter_mapping.safety_notes.map((note, index) => <li key={`${selectedRecord.record_type_code}-mapping-note-${index}`}>{note}</li>)}
                  </ul> : null}

                  <p className="mt-3 border-t border-slate-200 pt-2 text-[10px] font-medium text-slate-500">
                    Allowlisted metadata contract only. This panel does not expose source-record contents or activate adapter readers.
                  </p>
                </div>
              </details>
              <h4 className="text-xs font-semibold text-slate-950">Classification assignment</h4>
              <p className="mt-1 text-[11px] leading-5 text-slate-500">A workspace assignment applies only to this record family and is versioned. When no assignment exists, the form is prefilled with catalogue suggestions for review; nothing is stored until you explicitly save.</p>
              {!selectedRecord.workspace_assignable ? <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] leading-5 text-amber-900">This record family is governed at {label(selectedRecord.scope_kind)} scope. Workspace administrators cannot classify or set retention for account-security or platform audit records.</p> : <>
                {!selectedRecord.workspace_governance_eligible_now ? <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] leading-5 text-amber-900">This record family is outside its effective catalogue window. Existing workspace classification remains visible, but new or changed classification decisions are disabled until the catalogue entry is active and effective.</p> : null}
                <form onSubmit={saveClassification} className="mt-5 space-y-4">
                <div><label htmlFor="dg-classification-level" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Classification level</label><select id="dg-classification-level" value={classificationLevel} onChange={(e) => setClassificationLevel(e.target.value as DataGovernanceClassificationLevel)} disabled={!data?.permissions.manage_classifications || !selectedRecord.workspace_governance_eligible_now || saving} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-900 disabled:bg-slate-100">{LEVELS.map((level) => <option key={level} value={level}>{level}</option>)}</select></div>
                <div><label htmlFor="dg-sensitivity-level" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Sensitivity level</label><select id="dg-sensitivity-level" value={sensitivityLevel} onChange={(e) => setSensitivityLevel(e.target.value as DataGovernanceSensitivityLevel)} disabled={!data?.permissions.manage_classifications || !selectedRecord.workspace_governance_eligible_now || saving} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-900 disabled:bg-slate-100">{SENSITIVITY_LEVELS.map((level) => <option key={level} value={level}>{level}</option>)}</select></div>
                <div><label htmlFor="dg-classification-rationale" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Classification rationale</label><textarea id="dg-classification-rationale" value={classificationRationale} onChange={(e) => setClassificationRationale(e.target.value)} rows={3} maxLength={1000} required minLength={5} disabled={!data?.permissions.manage_classifications || !selectedRecord.workspace_governance_eligible_now || saving} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs text-slate-900 disabled:bg-slate-100" placeholder="Explain the handling rationale for this record family."/></div>
                <div><label htmlFor="dg-classification-basis" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Legal or policy reference <span className="font-normal text-slate-400">(optional)</span></label><input id="dg-classification-basis" value={classificationBasis} onChange={(e) => setClassificationBasis(e.target.value)} maxLength={500} disabled={!data?.permissions.manage_classifications || !selectedRecord.workspace_governance_eligible_now || saving} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs text-slate-900 disabled:bg-slate-100" placeholder="Reference an applicable policy or obligation."/></div>
                {data?.permissions.manage_classifications ? <><div><label htmlFor="dg-classification-reason" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Reason for change</label><input id="dg-classification-reason" value={classificationReason} onChange={(e) => setClassificationReason(e.target.value)} required minLength={5} maxLength={500} disabled={!selectedRecord.workspace_governance_eligible_now || saving} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs text-slate-900 disabled:bg-slate-100" placeholder="Required for the audit record."/></div><div className="flex items-center justify-between gap-2 border-t border-slate-200 pt-4"><p className="text-[10px] text-slate-500">Assignment version · {selectedAssignment?.assignment_version ?? "New"}</p><button type="submit" disabled={saving || !selectedRecord.workspace_governance_eligible_now || classificationRationale.trim().length < 5 || classificationReason.trim().length < 5} className="inline-flex items-center gap-2 rounded-lg bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white disabled:bg-slate-300"><Save size={13}/>{saving ? "Saving…" : "Save classification"}</button></div></> : <p className="rounded-lg bg-amber-50 p-3 text-[11px] leading-5 text-amber-900">Read access is available. Classification changes require data_governance.classification.manage.</p>}
                </form>
              </>}
            </> : <p className="text-xs text-slate-500">Select a record family to review its classification.</p>}
          </div>
        </div>
      </section>

      <section aria-labelledby="dg-retention-evaluation-heading" className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <h3 id="dg-retention-evaluation-heading" className="text-sm font-semibold text-slate-950">Record-level retention evaluation</h3>
            <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-500">Evaluate one bounded page from a record family against its currently active, independently approved policy. Each explicit run appends an immutable audit evaluation and advances the source scan until all pages have been examined.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => void loadRetentionEvaluationPage(0)} disabled={evaluationSaving || !evaluationRecordType} className="rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 disabled:opacity-50">Load current register</button>
            <button type="button" onClick={() => void loadRetentionEvaluationHistory(0)} disabled={evaluationSaving || !evaluationRecordType} className="rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 disabled:opacity-50">Immutable history</button>
          </div>
        </div>
        {evaluationError ? <p role="alert" className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-[11px] text-rose-800">{evaluationError}</p> : null}
        {evaluationNotice ? <p role="status" className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-700">{evaluationNotice}</p> : null}
        <div className="mt-4 grid gap-3 md:grid-cols-[minmax(0,1fr)_auto] md:items-end">
          <div>
            <label htmlFor="dg-evaluation-record-type" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Active retention policy / record family</label>
            <select id="dg-evaluation-record-type" value={evaluationRecordType} onChange={(event) => { setEvaluationRecordType(event.target.value); setEvaluationItems([]); setEvaluationPage(null); setEvaluationHistory(null); setEvaluationHistoryMode(false); setEvaluationOffset(0); setEvaluationSourceOffset(0); setEvaluationError(null); setEvaluationNotice(null); }} disabled={evaluationSaving || !activeRetentionPolicies.length} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs">
              <option value="">Select a family with an active policy</option>
              {activeRetentionPolicies.map((policy) => <option key={policy.policy_id} value={policy.record_type_code}>{data?.catalogue.find((record) => record.record_type_code === policy.record_type_code)?.record_type_label ?? policy.record_type_code} · Version {policy.active_version_number ?? "—"}</option>)}
            </select>
            {activeEvaluationPolicy ? <p className="mt-1 text-[10px] text-slate-500">{label(activeEvaluationPolicy.retention_mode ?? "not available")} · {activeEvaluationPolicy.retention_period_days === null ? "No fixed duration" : `${activeEvaluationPolicy.retention_period_days} days`} · Starts: {label(activeEvaluationPolicy.retention_start_event ?? "not available")}</p> : <p className="mt-1 text-[10px] text-slate-500">Only explicitly activated and effective policies can be evaluated.</p>}
          </div>
          {data?.permissions.manage_retention ? <button type="button" onClick={() => void runRetentionEvaluation()} disabled={evaluationSaving || !activeEvaluationPolicy} className="rounded-lg bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white disabled:bg-slate-300">{evaluationSaving ? "Evaluating…" : "Evaluate next source page"}</button> : null}
        </div>
        <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-900">Evaluation calculates retention state only. An expired period is not a deletion instruction. Legal holds, preservation releases, archival and disposition remain separate governed controls and are not changed by this operation.</p>
        <p className="mt-2 text-[10px] text-slate-500">Next source-page offset: {evaluationSourceOffset} · page size 50</p>
        {evaluationItems.length ? <>
          <div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            {(["RETENTION_ACTIVE","EXPIRY_REACHED","RETAINED_INDEFINITE","REVIEW_REQUIRED","AWAITING_START_EVENT","INVALID_SOURCE_EVENT"] as const).map((status) => {
              const count = evaluationItems.filter((item) => item.record_status === status).length;
              return <div key={status} className="rounded-lg border border-slate-200 bg-slate-50 p-3"><p className="text-[10px] font-medium text-slate-600">{label(status)} · current page</p><p className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{count}</p></div>;
            })}
          </div>
          <div className="mt-4 overflow-x-auto rounded-lg border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200 text-left text-[10px]">
              <thead className="bg-slate-50 text-slate-600"><tr><th className="px-3 py-2 font-semibold">Record</th><th className="px-3 py-2 font-semibold">Status</th><th className="px-3 py-2 font-semibold">Retention start</th><th className="px-3 py-2 font-semibold">Expires</th><th className="px-3 py-2 font-semibold">Evaluation</th></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {evaluationItems.map((item) => <tr key={item.evaluation_id}>
                  <td className="px-3 py-2"><p className="font-semibold text-slate-800">{item.source_relation}</p><p className="mt-0.5 font-mono text-slate-500">{item.source_record_key}</p></td>
                  <td className="px-3 py-2"><span className="rounded-full border border-slate-200 px-2 py-1 font-semibold text-slate-700">{label(item.record_status)}</span></td>
                  <td className="px-3 py-2 text-slate-600">{displayInstant(item.retention_start_at)}</td>
                  <td className="px-3 py-2 text-slate-600">{displayInstant(item.expires_at)}</td>
                  <td className="px-3 py-2 text-slate-600">{displayInstant(item.evaluated_at)}{item.reason_detail ? <p className="mt-1 max-w-xs leading-4 text-slate-500">{item.reason_detail}</p> : null}{item.source_event_reference ? <p className="mt-1 font-mono text-slate-400">Event {item.source_event_reference}</p> : null}</td>
                </tr>)}
              </tbody>
            </table>
          </div>
          <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-[10px] text-slate-500">{evaluationHistoryMode ? "Immutable evaluation history" : "Current evaluation projection"} · {evaluationPage?.total_items ?? evaluationItems.length} total records · Page size 50</p>
            <div className="flex gap-2">
              <button type="button" onClick={() => evaluationHistoryMode ? void loadRetentionEvaluationHistory(Math.max(0, evaluationOffset - 50)) : void loadRetentionEvaluationPage(Math.max(0, evaluationOffset - 50))} disabled={evaluationSaving || evaluationOffset === 0} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-40">Previous</button>
              <button type="button" onClick={() => evaluationHistoryMode ? void loadRetentionEvaluationHistory(evaluationPage?.next_offset ?? evaluationOffset + 50) : void loadRetentionEvaluationPage(evaluationPage?.next_offset ?? evaluationOffset + 50)} disabled={evaluationSaving || !evaluationPage?.has_more} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-40">Next</button>
            </div>
          </div>
        </> : <p className="mt-4 rounded-lg border border-dashed border-slate-300 p-4 text-xs text-slate-500">No evaluation results are loaded. Choose an active policy, run a bounded evaluation, or load the current register/history.</p>}
        {evaluationHistoryMode && evaluationHistory?.items.length ? <p className="mt-3 text-[10px] leading-5 text-slate-500">History is append-only. Evaluation IDs and SHA-256 fingerprints remain the authoritative audit references; the current register is only the latest projection.</p> : null}
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="mb-5"><h3 className="text-sm font-semibold text-slate-950">Retention policy governance</h3><p className="mt-1 text-xs leading-5 text-slate-500">Define immutable policy versions, submit them for independent review, record a decision and explicitly activate an approved version. Effective dates are entered in {workspaceTimeLabel} and stored as UTC instants.</p><p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-900">The governing policy is activated separately from record-level evaluation. Bounded retention evaluation is now available; preservation-hold integration, archival execution and disposition remain separate governed controls.</p></div>
        {data?.retention_policies.length ? <div className="mb-5 divide-y divide-slate-100 rounded-lg border border-slate-200">{data.retention_policies.map((policy) => <div key={policy.policy_id} className="p-3">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <div><p className="text-xs font-semibold text-slate-900">{policy.policy_name ?? policy.policy_key}</p><p className="mt-1 text-[10px] text-slate-500">{policy.policy_key} · {policy.record_type_code} · Latest version {policy.version_number ?? "—"}</p><p className="mt-1 text-[10px] text-slate-500">{label(policy.retention_mode ?? "not available")} · {policy.retention_period_days === null ? "No fixed duration" : `${policy.retention_period_days} days`} · Start: {label(policy.retention_start_event ?? "not available")}</p></div>
            <span className={`w-fit rounded-full border px-2.5 py-1 text-[10px] font-semibold ${policy.lifecycle_status === "ACTIVE" ? "border-slate-800 bg-slate-900 text-white" : "border-amber-200 bg-amber-50 text-amber-800"}`}>{label(policy.lifecycle_status ?? "DRAFT")}{policy.lifecycle_status === "ACTIVE" ? " · POLICY ONLY" : ""}</span>
          </div>
          <details className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
            <summary className="cursor-pointer text-[11px] font-semibold text-slate-700">Immutable version history ({policy.versions?.length ?? 0} versions)</summary>
            {policy.versions?.length ? <ol className="mt-3 space-y-3">
              {policy.versions.map((version) => <li key={version.policy_version_id} className="border-l-2 border-slate-300 pl-3">
                <div className="flex flex-wrap items-center gap-2"><span className="text-[11px] font-semibold text-slate-900">Version {version.version_number}</span><span className={`rounded-full border px-2 py-0.5 text-[9px] font-semibold ${version.lifecycle_status === "ACTIVE" ? "border-slate-800 bg-slate-900 text-white" : "border-slate-200 bg-white text-slate-700"}`}>{label(version.lifecycle_status ?? "DRAFT")}</span><span className="text-[10px] text-slate-500">Created {displayInstant(version.created_at)} · {workspaceTimeLabel}</span></div>
                <p className="mt-1 text-[10px] text-slate-600">{label(version.retention_mode)} · {version.retention_period_days === null ? "No fixed duration" : `${version.retention_period_days} days`} · Starts: {label(version.retention_start_event)} · Basis: {label(version.basis_type)}</p>
                {version.submission_id ? <p className="mt-1 text-[10px] text-slate-600">Submitted {displayInstant(version.submitted_at)} · SHA-256 {version.submission_sha256?.slice(0, 12)}…</p> : null}
                {version.decision_code ? <p className="mt-1 text-[10px] text-slate-600">Decision: {label(version.decision_code)} · {version.decided_by_user_id ? `Reviewer ${version.decided_by_user_id}` : "Reviewer pending"} · {displayInstant(version.decided_at)}</p> : null}
                {version.decision_reason ? <p className="mt-1 text-[10px] leading-4 text-slate-600">Decision reason: {version.decision_reason}</p> : null}
                {version.activated_at ? <p className="mt-1 text-[10px] text-slate-600">Activated {displayInstant(version.activated_at)}. This does not trigger record-level retention evaluation.</p> : null}
                {data?.permissions.manage_retention && policy.version_number === version.version_number && version.lifecycle_status === "DRAFT" ? <button type="button" disabled={saving || !data.catalogue.some((item) => item.record_type_code === policy.record_type_code && item.workspace_governance_eligible_now)} onClick={() => void submitRetentionVersion(policy.policy_id, version.policy_version_id, version.version_number)} className="mt-2 rounded-lg border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-50">Submit for independent review</button> : null}
                {data?.permissions.manage_retention && policy.version_number === version.version_number && version.lifecycle_status === "SUBMITTED_PENDING_DECISION" && version.submission_id ? <div className="mt-2 flex flex-wrap gap-2"><button type="button" disabled={saving} onClick={() => void decideRetentionSubmission(version.submission_id!, "APPROVED")} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-50">Approve</button><button type="button" disabled={saving} onClick={() => void decideRetentionSubmission(version.submission_id!, "REJECTED")} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-50">Reject</button><button type="button" disabled={saving} onClick={() => void decideRetentionSubmission(version.submission_id!, "CHANGES_REQUESTED")} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-50">Request changes</button></div> : null}
                {data?.permissions.manage_retention && policy.version_number === version.version_number && version.lifecycle_status === "APPROVED_NOT_ACTIVE" ? <button type="button" disabled={saving || !data.catalogue.some((item) => item.record_type_code === policy.record_type_code && item.workspace_governance_eligible_now)} onClick={() => void activateRetentionVersion(policy.policy_id, version.policy_version_id)} className="mt-2 rounded-lg bg-slate-950 px-3 py-1.5 text-[10px] font-semibold text-white disabled:opacity-50">Activate approved version</button> : null}
                <p className="mt-1 text-[10px] text-slate-600">Reference: {version.basis_reference}</p>
                {version.basis_description ? <p className="mt-1 text-[10px] leading-4 text-slate-600">Basis explanation: {version.basis_description}</p> : null}
                {version.policy_description ? <p className="mt-1 text-[10px] leading-4 text-slate-600">Policy description: {version.policy_description}</p> : null}
                <p className="mt-1 text-[10px] text-slate-600">Effective from: {displayInstant(version.effective_from)}</p>
                {version.change_reason ? <p className="mt-1 text-[10px] leading-4 text-slate-600">Change reason: {version.change_reason}</p> : null}
              </li>)}
            </ol> : <p className="mt-2 text-[10px] text-slate-500">No version history is available for this policy record.</p>}
          </details>
        </div>)}</div> : <p className="mb-5 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-4 text-xs text-slate-500">No retention policy drafts have been created for this workspace.</p>}
        {data?.permissions.manage_retention ? <form onSubmit={saveRetentionPolicy} className="grid gap-4 md:grid-cols-2">
          <div><label htmlFor="dg-policy-key" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Policy key</label><input id="dg-policy-key" required minLength={3} maxLength={64} pattern="[a-z0-9][a-z0-9._-]{2,63}" value={policyDraft.policy_key} onChange={(e) => setPolicyDraft((v) => ({ ...v, policy_key: e.target.value.toLowerCase() }))} disabled={saving} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs" placeholder="e.g. trading-records-retention"/></div>
          <div><label htmlFor="dg-policy-record-type" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Record family</label><select id="dg-policy-record-type" required value={policyDraft.record_type_code} onChange={(e) => { const record = data?.catalogue.find((item) => item.record_type_code === e.target.value); const options = record?.retention_start_event_options ?? []; setPolicyDraft((v) => ({ ...v, record_type_code: e.target.value, retention_start_event: options.some((option) => option.value === v.retention_start_event) ? v.retention_start_event : options[0]?.value ?? "RECORD_CREATED" })); }} disabled={saving || !(data?.catalogue ?? []).some((item) => item.workspace_governance_eligible_now)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="" disabled>Select an eligible record family</option>{(data?.catalogue ?? []).filter((item) => item.workspace_governance_eligible_now).map((item) => <option key={item.record_type_code} value={item.record_type_code}>{item.record_type_label}</option>)}</select>{!(data?.catalogue ?? []).some((item) => item.workspace_governance_eligible_now) ? <p className="mt-1 text-[10px] text-amber-700">No currently effective workspace record family is eligible for a new retention draft.</p> : null}</div>
          <div><label htmlFor="dg-policy-name" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Policy name</label><input id="dg-policy-name" required minLength={2} maxLength={160} value={policyDraft.policy_name} onChange={(e) => setPolicyDraft((v) => ({ ...v, policy_name: e.target.value }))} disabled={saving} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs"/></div>
          <div><label htmlFor="dg-retention-mode" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Retention mode</label><select id="dg-retention-mode" value={policyDraft.retention_mode} onChange={(e) => setPolicyDraft((v) => ({ ...v, retention_mode: e.target.value as RetentionPolicyCreate["retention_mode"], retention_period_days: undefined }))} disabled={saving} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="FIXED_PERIOD">Fixed period</option><option value="INDEFINITE">Indefinite</option><option value="REVIEW_REQUIRED">Review required</option></select></div>
          {policyDraft.retention_mode === "FIXED_PERIOD" ? <div><label htmlFor="dg-retention-days" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Retention period (days)</label><input id="dg-retention-days" type="number" min={1} max={36500} required value={policyDraft.retention_period_days ?? ""} onChange={(e) => setPolicyDraft((v) => ({ ...v, retention_period_days: e.target.value ? Number(e.target.value) : undefined }))} disabled={saving} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs"/></div> : <div className="rounded-lg bg-slate-50 p-3 text-[11px] leading-5 text-slate-600">No fixed duration is recorded for this policy mode.</div>}
          <div><label htmlFor="dg-retention-trigger" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Retention start event</label><select id="dg-retention-trigger" value={policyDraft.retention_start_event} onChange={(e) => setPolicyDraft((v) => ({ ...v, retention_start_event: e.target.value as RetentionPolicyCreate["retention_start_event"] }))} disabled={saving || !policyDraftEvents.length} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs">{policyDraftEvents.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select>{policyDraftEvents.find((option) => option.value === policyDraft.retention_start_event) ? <p className="mt-1 text-[10px] leading-4 text-slate-500">{policyDraftEvents.find((option) => option.value === policyDraft.retention_start_event)?.description}</p> : null}</div>
          <div><label htmlFor="dg-retention-basis-type" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Basis type</label><select id="dg-retention-basis-type" value={policyDraft.basis_type} onChange={(e) => setPolicyDraft((v) => ({ ...v, basis_type: e.target.value as RetentionPolicyCreate["basis_type"] }))} disabled={saving} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="LAW">Law</option><option value="REGULATION">Regulation</option><option value="CONTRACT">Contract</option><option value="INSTITUTIONAL_POLICY">Institutional policy</option><option value="OPERATIONAL">Operational</option></select></div>
          <div><label htmlFor="dg-retention-basis-reference" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Basis reference</label><input id="dg-retention-basis-reference" required minLength={3} maxLength={500} value={policyDraft.basis_reference} onChange={(e) => setPolicyDraft((v) => ({ ...v, basis_reference: e.target.value }))} disabled={saving} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs" placeholder="Specific legal, contractual or policy reference"/></div>
          <div><label htmlFor="dg-retention-effective-from" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Effective from ({workspaceTimeLabel}) <span className="font-normal text-slate-400">(optional)</span></label><input id="dg-retention-effective-from" type="datetime-local" value={toWorkspaceDateTimeInput(policyDraft.effective_from, workspaceTimezone)} onChange={(e) => { try { setPolicyDraft((v) => ({ ...v, effective_from: fromWorkspaceDateTimeInput(e.target.value, workspaceTimezone) })); setError(null); } catch (err) { setError(err instanceof Error ? err.message : "Invalid workspace date/time."); } }} disabled={saving} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs"/></div>
          <div className="md:col-span-2"><label htmlFor="dg-retention-description" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Policy description <span className="font-normal text-slate-400">(optional)</span></label><textarea id="dg-retention-description" rows={2} maxLength={2000} value={policyDraft.policy_description ?? ""} onChange={(e) => setPolicyDraft((v) => ({ ...v, policy_description: e.target.value }))} disabled={saving} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs"/></div>
          <div className="md:col-span-2"><label htmlFor="dg-retention-basis-description" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Basis explanation <span className="font-normal text-slate-400">(optional)</span></label><textarea id="dg-retention-basis-description" rows={2} maxLength={2000} value={policyDraft.basis_description ?? ""} onChange={(e) => setPolicyDraft((v) => ({ ...v, basis_description: e.target.value }))} disabled={saving} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs"/></div>
          <div className="md:col-span-2"><label htmlFor="dg-retention-change-reason" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Reason for draft</label><input id="dg-retention-change-reason" required minLength={5} maxLength={500} value={policyDraft.change_reason} onChange={(e) => setPolicyDraft((v) => ({ ...v, change_reason: e.target.value }))} disabled={saving} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs" placeholder="Why is this retention policy being proposed?"/></div>
          <div className="md:col-span-2 flex flex-col gap-2 border-t border-slate-200 pt-4 sm:flex-row sm:items-center sm:justify-between"><p className="text-[10px] leading-5 text-slate-500">Creating a draft does not activate retention. Submission, independent decision and activation are separate explicit actions. Activation does not authorize archival or disposition.</p><button type="submit" disabled={saving || !data?.catalogue.some((item) => item.record_type_code === policyDraft.record_type_code && item.workspace_governance_eligible_now) || !policyDraft.policy_key.trim() || !policyDraft.policy_name.trim() || policyDraft.basis_reference.trim().length < 3 || policyDraft.change_reason.trim().length < 5 || (policyDraft.retention_mode === "FIXED_PERIOD" && (!policyDraft.retention_period_days || policyDraft.retention_period_days < 1))} className="inline-flex items-center justify-center gap-2 rounded-lg bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white disabled:bg-slate-300"><Save size={13}/>{saving ? "Creating draft…" : "Create retention draft"}</button></div>
        </form> : <p className="rounded-lg bg-amber-50 p-4 text-[11px] leading-5 text-amber-900">You can view retention policy drafts but do not have data_governance.retention.manage.</p>}
        {data?.permissions.manage_retention && data.retention_policies.length ? (
          <form onSubmit={saveRetentionPolicyVersion} className="mt-7 grid gap-4 border-t border-slate-200 pt-5 md:grid-cols-2">
            <div className="md:col-span-2"><h4 className="text-xs font-semibold text-slate-900">Append a successor draft version</h4><p className="mt-1 text-[11px] leading-5 text-slate-500">Existing versions are append-only. A successor creates a new draft; it does not alter an earlier submission, decision or activation.</p>{selectedVersionPolicy && !selectedVersionRecord?.workspace_governance_eligible_now ? <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] text-amber-900">This policy's record family is not currently eligible under the catalogue effective window. Successor drafts are disabled.</p> : null}{successorBlockedByLifecycle ? <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] text-amber-900">A submitted version must receive an independent decision first. An approved version must be explicitly activated before a successor draft can be created.</p> : null}</div>
            <div className="md:col-span-2"><label htmlFor="dg-version-policy" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Existing retention policy</label><select id="dg-version-policy" value={versionPolicyId} onChange={(event) => setVersionPolicyId(event.target.value)} disabled={saving} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs">{data.retention_policies.map((policy) => <option key={policy.policy_id} value={policy.policy_id}>{policy.policy_key} · {policy.policy_name ?? policy.policy_key} · v{policy.version_number ?? "—"}</option>)}</select></div>
            <div><label htmlFor="dg-version-name" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Successor policy name</label><input id="dg-version-name" required minLength={2} maxLength={160} value={versionDraft.policy_name} onChange={(event) => setVersionDraft((current) => ({ ...current, policy_name: event.target.value }))} disabled={saving || !selectedVersionPolicy || selectedVersionPolicy.version_number === null || !selectedVersionRecord?.workspace_governance_eligible_now} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs"/></div>
            <div><label htmlFor="dg-version-mode" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Retention mode</label><select id="dg-version-mode" value={versionDraft.retention_mode} onChange={(event) => setVersionDraft((current) => ({ ...current, retention_mode: event.target.value as RetentionPolicyVersionCreate["retention_mode"], retention_period_days: undefined }))} disabled={saving || !selectedVersionPolicy || selectedVersionPolicy.version_number === null || !selectedVersionRecord?.workspace_governance_eligible_now} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="FIXED_PERIOD">Fixed period</option><option value="INDEFINITE">Indefinite</option><option value="REVIEW_REQUIRED">Review required</option></select></div>
            {versionDraft.retention_mode === "FIXED_PERIOD" ? <div><label htmlFor="dg-version-days" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Retention period (days)</label><input id="dg-version-days" required type="number" min={1} max={36500} value={versionDraft.retention_period_days ?? ""} onChange={(event) => setVersionDraft((current) => ({ ...current, retention_period_days: event.target.value ? Number(event.target.value) : undefined }))} disabled={saving || !selectedVersionPolicy || selectedVersionPolicy.version_number === null || !selectedVersionRecord?.workspace_governance_eligible_now} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs"/></div> : <div className="rounded-lg bg-slate-50 p-3 text-[11px] text-slate-600">No fixed duration is specified for this policy mode.</div>}
            <div><label htmlFor="dg-version-start-event" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Retention start event</label><select id="dg-version-start-event" value={versionDraft.retention_start_event} onChange={(event) => setVersionDraft((current) => ({ ...current, retention_start_event: event.target.value as RetentionPolicyVersionCreate["retention_start_event"] }))} disabled={saving || !selectedVersionPolicy || selectedVersionPolicy.version_number === null || !selectedVersionRecord?.workspace_governance_eligible_now || !versionDraftEvents.length} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs">{versionDraftEvents.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select>{versionDraftEvents.find((option) => option.value === versionDraft.retention_start_event) ? <p className="mt-1 text-[10px] leading-4 text-slate-500">{versionDraftEvents.find((option) => option.value === versionDraft.retention_start_event)?.description}</p> : null}</div>
            <div><label htmlFor="dg-version-basis-type" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Basis type</label><select id="dg-version-basis-type" value={versionDraft.basis_type} onChange={(event) => setVersionDraft((current) => ({ ...current, basis_type: event.target.value as RetentionPolicyVersionCreate["basis_type"] }))} disabled={saving || !selectedVersionPolicy || selectedVersionPolicy.version_number === null || !selectedVersionRecord?.workspace_governance_eligible_now} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="LAW">Law</option><option value="REGULATION">Regulation</option><option value="CONTRACT">Contract</option><option value="INSTITUTIONAL_POLICY">Institutional policy</option><option value="OPERATIONAL">Operational</option></select></div>
            <div><label htmlFor="dg-version-basis-ref" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Basis reference</label><input id="dg-version-basis-ref" required minLength={3} maxLength={500} value={versionDraft.basis_reference} onChange={(event) => setVersionDraft((current) => ({ ...current, basis_reference: event.target.value }))} disabled={saving || !selectedVersionPolicy || selectedVersionPolicy.version_number === null || !selectedVersionRecord?.workspace_governance_eligible_now} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs"/></div>
            <div><label htmlFor="dg-version-effective-from" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Effective from ({workspaceTimeLabel}) <span className="font-normal text-slate-400">(optional)</span></label><input id="dg-version-effective-from" type="datetime-local" value={toWorkspaceDateTimeInput(versionDraft.effective_from, workspaceTimezone)} onChange={(event) => { try { setVersionDraft((current) => ({ ...current, effective_from: fromWorkspaceDateTimeInput(event.target.value, workspaceTimezone) })); setError(null); } catch (err) { setError(err instanceof Error ? err.message : "Invalid workspace date/time."); } }} disabled={saving || !selectedVersionPolicy || selectedVersionPolicy.version_number === null || !selectedVersionRecord?.workspace_governance_eligible_now} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs"/></div>
            <div className="md:col-span-2"><label htmlFor="dg-version-change-reason" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Reason for successor version</label><input id="dg-version-change-reason" required minLength={5} maxLength={500} value={versionDraft.change_reason} onChange={(event) => setVersionDraft((current) => ({ ...current, change_reason: event.target.value }))} disabled={saving || !selectedVersionPolicy || selectedVersionPolicy.version_number === null || !selectedVersionRecord?.workspace_governance_eligible_now} className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs"/></div>
            <div className="md:col-span-2 flex items-center justify-between gap-3 border-t border-slate-200 pt-4"><p className="text-[10px] text-slate-500">Next version: {(selectedVersionPolicy?.version_number ?? 0) + 1} · Status: DRAFT</p><button type="submit" disabled={saving || !selectedVersionPolicy || selectedVersionPolicy.version_number === null || !selectedVersionRecord?.workspace_governance_eligible_now || successorBlockedByLifecycle || !versionDraft.policy_name.trim() || !versionDraft.basis_reference.trim() || !versionDraft.change_reason.trim() || (versionDraft.retention_mode === "FIXED_PERIOD" && (!versionDraft.retention_period_days || versionDraft.retention_period_days < 1))} className="inline-flex items-center justify-center gap-2 rounded-lg bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white disabled:bg-slate-300"><Save size={13}/>{saving ? "Creating version…" : "Append successor draft"}</button></div>
          </form>
        ) : null}
      </section>
      <LegalHoldRegister workspaceId={workspaceId} />
      {data ? <DataGovernanceArchiveDispositionPanel key={workspaceId} workspaceId={workspaceId} permissions={data.permissions} /> : null}
    </div>
  );
}
