"use client";

import { useMemo } from "react";
import IISCaseSubpageLoader from "@/components/institutional-investigation-v2/shared/IISCaseSubpageLoader";
import IISOperationalWorkbench, {
  type IISDatasetSpec,
  type IISOperationSpec,
  type IISOperationFieldSpec,
  type IISSelectOption,
} from "@/components/institutional-investigation-v2/operations/IISOperationalWorkbench";
import {
  institutionalInvestigationV2Api as api,
  type IISCaseApiContext,
  type IISRecordPayload,
} from "@/lib/institutional-investigation-v2-api";

type FieldContext = Parameters<NonNullable<IISOperationFieldSpec["options"]>>[0];
type DataRecord = Record<string, unknown>;

const PRIORITIES = ["CRITICAL", "HIGH", "MEDIUM", "LOW"];
const RECOMMENDATION_TYPES = [
  { value: "CONTROL_REMEDIATION", label: "Control remediation" },
  { value: "EVIDENCE_GAP_REMEDIATION", label: "Evidence-gap remediation" },
  { value: "GOVERNANCE_ENHANCEMENT", label: "Governance enhancement" },
  { value: "PROCESS_IMPROVEMENT", label: "Process improvement" },
];
const MANAGEMENT_DECISIONS = ["ACCEPT", "REJECT", "MODIFY", "DEFER", "REFER"];

function isRecord(value: unknown): value is DataRecord {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function asRecord(value: unknown): DataRecord {
  return isRecord(value) ? value : {};
}

function asText(value: unknown): string {
  return typeof value === "string" || typeof value === "number" ? String(value).trim() : "";
}

function createRecommendationIdentity(idempotencyKey: string): string {
  // The Workbench key is stable for an unchanged form submission. Deriving the
  // record identity from it keeps retries idempotent after a lost response.
  const token = asText(idempotencyKey).split(":").pop() || "";
  if (!token) throw new Error("TTL could not generate a stable recommendation identity. Refresh the form and retry.");
  return `iis-recommendation:${token}`;
}

function datasetRecords(datasets: Record<string, unknown>, datasetKey: string, collectionKey: string): DataRecord[] {
  const dataset = asRecord(datasets[datasetKey]);
  const records = dataset[collectionKey];
  return Array.isArray(records) ? records.filter(isRecord) : [];
}

function unwrapRecommendation(value: unknown): DataRecord {
  const result = asRecord(value);
  return isRecord(result.recommendation) ? result.recommendation : result;
}

function isActiveAssignment(assignment: DataRecord): boolean {
  if (assignment.revoked_at) return false;
  const now = Date.now();
  const effectiveAt = asText(assignment.effective_at);
  const expiresAt = asText(assignment.expires_at);
  if (effectiveAt && Number.isFinite(Date.parse(effectiveAt)) && Date.parse(effectiveAt) > now) return false;
  if (expiresAt && Number.isFinite(Date.parse(expiresAt)) && Date.parse(expiresAt) <= now) return false;
  return true;
}

function operationalAssignments(datasets: Record<string, unknown>): DataRecord[] {
  return datasetRecords(datasets, "assignments", "assignments").filter((assignment) =>
    assignment.principal_type === "INTERNAL_USER"
    && ["CASE_LEAD", "CASE_MANAGER", "INVESTIGATOR"].includes(asText(assignment.role).toUpperCase())
    && isActiveAssignment(assignment),
  );
}

function caseManagerAssignments(datasets: Record<string, unknown>): DataRecord[] {
  return operationalAssignments(datasets).filter((assignment) => asText(assignment.role).toUpperCase() === "CASE_MANAGER");
}

function recommendationRecords(datasets: Record<string, unknown>): DataRecord[] {
  return datasetRecords(datasets, "recommendations", "recommendations");
}

function currentFindingRecords(datasets: Record<string, unknown>): DataRecord[] {
  const planning = asRecord(datasets.planning);
  const currentScope = Number(planning.current_scope_version || 0);
  return datasetRecords(datasets, "findings", "findings").filter((finding) => {
    const status = asText(finding.workflow_status ?? finding.current_status ?? finding.status).toUpperCase();
    const scopeNumber = Number(finding.scope_version_number || 0);
    return status === "APPROVED" && (!currentScope || scopeNumber === currentScope);
  });
}

function currentApprovedWorkplan(datasets: Record<string, unknown>): DataRecord | null {
  const planning = asRecord(datasets.planning);
  const workplan = asRecord(planning.current_approved_workplan);
  return asText(workplan.workplan_id) && Number(workplan.version_number) > 0 ? workplan : null;
}

function workplanObjectives(datasets: Record<string, unknown>): string[] {
  const workplan = currentApprovedWorkplan(datasets);
  if (!workplan) return [];
  const seed = asRecord(workplan.amendment_seed);
  return Array.isArray(seed.objectives)
    ? seed.objectives.filter((item): item is string => typeof item === "string" && item.trim().length >= 8)
    : [];
}

function eligibleRecommendationRecords(datasets: Record<string, unknown>, requiredStatus?: string): DataRecord[] {
  return recommendationRecords(datasets).filter((recommendation) => {
    const status = asText(recommendation.current_status).toUpperCase();
    return requiredStatus ? status === requiredStatus : ["DRAFT", "SUBMITTED"].includes(status);
  });
}

function recommendationOptions(datasets: Record<string, unknown>, requiredStatus?: string): IISSelectOption[] {
  return eligibleRecommendationRecords(datasets, requiredStatus).map((recommendation) => {
    const id = asText(recommendation.recommendation_id);
    const version = Number(recommendation.current_version || 0);
    const title = asText(recommendation.title) || id;
    const status = asText(recommendation.current_status);
    return {
      value: id,
      label: `${title} · v${version} · ${status}`,
      description: id,
    };
  }).filter((option) => option.value);
}

function findingOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  return currentFindingRecords(datasets).map((finding) => {
    const id = asText(finding.finding_id);
    const version = Number(finding.finding_version ?? finding.current_version ?? 0);
    const title = asText(finding.title) || id;
    return {
      value: `${id}::${version}`,
      label: `${title} · v${version} · Approved`,
      description: id,
    };
  }).filter((option) => {
    const versionText = option.value.split("::").pop() || "";
    return Boolean(option.value) && Number(versionText) > 0;
  });
}

function workplanObjectiveOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  return workplanObjectives(datasets).map((objective, index) => ({
    value: objective,
    label: objective,
    description: `Approved workplan objective ${index + 1}`,
  }));
}

function assignmentOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  return operationalAssignments(datasets).map((assignment) => {
    const assignmentId = asText(assignment.assignment_id);
    const role = asText(assignment.role).toUpperCase();
    const principalId = asText(assignment.principal_id);
    const name = asText(assignment.display_name ?? assignment.principal_name ?? assignment.full_name);
    const label = name ? `${name} · ${role}` : `${role.replace(/_/g, " ")} · User ${principalId}`;
    return { value: assignmentId, label, description: assignmentId };
  }).filter((option) => option.value);
}

function managerAssignmentOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  return caseManagerAssignments(datasets).map((assignment) => {
    const assignmentId = asText(assignment.assignment_id);
    const principalId = asText(assignment.principal_id);
    const name = asText(assignment.display_name ?? assignment.principal_name ?? assignment.full_name);
    return {
      value: assignmentId,
      label: name ? `${name} · CASE MANAGER` : `CASE MANAGER · User ${principalId}`,
      description: assignmentId,
    };
  }).filter((option) => option.value);
}

function actionDependencyOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  return datasetRecords(datasets, "actions", "actions").map((action) => {
    const id = asText(action.action_id);
    const title = asText(action.recommendation_title) || id;
    return { value: id, label: title, description: `${id} · ${asText(action.current_status)}` };
  }).filter((option) => option.value);
}

function milestoneDependencyOptions(includeSecond: boolean): IISSelectOption[] {
  return [
    { value: "MILESTONE_01", label: "Milestone 1" },
    ...(includeSecond ? [{ value: "MILESTONE_02", label: "Milestone 2" }] : []),
  ];
}

function parseLines(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(asText).filter(Boolean);
  return asText(value).split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
}

function isoTimestamp(value: unknown, label: string): string {
  const source = asText(value);
  if (!source) throw new Error(`${label} is required.`);
  const parsed = new Date(source);
  if (!Number.isFinite(parsed.getTime())) throw new Error(`${label} must be a valid date and time.`);
  return parsed.toISOString();
}

function requiredText(value: unknown, label: string, minimum: number): string {
  const result = asText(value);
  if (result.length < minimum) throw new Error(`${label} must contain at least ${minimum} characters.`);
  return result;
}

function findAssignment(datasets: Record<string, unknown>, assignmentId: string): DataRecord {
  const assignment = operationalAssignments(datasets).find((item) => asText(item.assignment_id) === assignmentId);
  if (!assignment) throw new Error("Select an active Case Lead, Case Manager or Investigator assignment from this investigation.");
  return assignment;
}

function buildActionPlan(values: Record<string, unknown>, datasets: Record<string, unknown>, prefix: string, fallback: { rationale?: string; outcome?: string }): DataRecord {
  const get = (name: string) => values[`${prefix}_${name}`];
  const assignmentId = asText(get("owner_assignment"));
  const assignment = findAssignment(datasets, assignmentId);
  const principalId = asText(assignment.principal_id);
  if (!principalId) throw new Error("The selected operational assignment has no internal principal ID.");
  const role = asText(assignment.role).toUpperCase();
  const displayName = asText(assignment.display_name ?? assignment.principal_name ?? assignment.full_name)
    || `${role.replace(/_/g, " ")} · User ${principalId}`;

  const firstMilestoneCriteria = parseLines(get("milestone_1_acceptance_criteria"));
  if (firstMilestoneCriteria.length < 1) throw new Error("Milestone 1 requires at least one acceptance criterion.");
  const milestones: DataRecord[] = [{
    milestone_code: "MILESTONE_01",
    title: requiredText(get("milestone_1_title"), "Milestone 1 title", 5),
    description: requiredText(get("milestone_1_description"), "Milestone 1 description", 8),
    due_at: isoTimestamp(get("milestone_1_due_at"), "Milestone 1 due date"),
    acceptance_criteria: firstMilestoneCriteria,
    dependencies: [],
  }];

  const includeSecond = get("include_milestone_2") === true;
  const includeThird = get("include_milestone_3") === true;
  if (includeThird && !includeSecond) throw new Error("Milestone 3 requires Milestone 2 to be enabled first.");
  if (includeSecond) {
    const criteria = parseLines(get("milestone_2_acceptance_criteria"));
    if (criteria.length < 1) throw new Error("Milestone 2 requires at least one acceptance criterion.");
    milestones.push({
      milestone_code: "MILESTONE_02",
      title: requiredText(get("milestone_2_title"), "Milestone 2 title", 5),
      description: requiredText(get("milestone_2_description"), "Milestone 2 description", 8),
      due_at: isoTimestamp(get("milestone_2_due_at"), "Milestone 2 due date"),
      acceptance_criteria: criteria,
      dependencies: parseLines(get("milestone_2_dependencies")),
    });
  }
  if (includeThird) {
    const criteria = parseLines(get("milestone_3_acceptance_criteria"));
    if (criteria.length < 1) throw new Error("Milestone 3 requires at least one acceptance criterion.");
    milestones.push({
      milestone_code: "MILESTONE_03",
      title: requiredText(get("milestone_3_title"), "Milestone 3 title", 5),
      description: requiredText(get("milestone_3_description"), "Milestone 3 description", 8),
      due_at: isoTimestamp(get("milestone_3_due_at"), "Milestone 3 due date"),
      acceptance_criteria: criteria,
      dependencies: parseLines(get("milestone_3_dependencies")),
    });
  }

  const overallDueAt = isoTimestamp(get("due_at"), "Action plan due date");
  const milestoneDueDates = milestones.map((milestone) => Date.parse(asText(milestone.due_at)));
  const invalidMilestoneOrder = milestoneDueDates.some((value, index) => index > 0 && value < milestoneDueDates[index - 1]);
  if (invalidMilestoneOrder) throw new Error("Milestone due dates must be in chronological order.");
  if (milestoneDueDates.some((value) => value > Date.parse(overallDueAt))) {
    throw new Error("The overall action-plan due date must be on or after every milestone due date.");
  }

  const acceptanceCriteria = parseLines(get("acceptance_criteria"));
  if (acceptanceCriteria.length < 1) throw new Error("The action plan requires at least one overall acceptance criterion.");
  return {
    action_rationale: requiredText(get("action_rationale") || fallback.rationale, "Action rationale", 12),
    required_outcome: requiredText(get("required_outcome") || fallback.outcome, "Required outcome", 8),
    responsible_party: { party_type: "INTERNAL_USER", party_id: principalId, display_name: displayName },
    owner_assignment_id: assignmentId,
    due_at: overallDueAt,
    dependency_action_ids: Array.isArray(get("dependency_action_ids")) ? get("dependency_action_ids") : [],
    acceptance_criteria: acceptanceCriteria,
    milestones,
  };
}

function actionPlanFields(prefix: string, visibleWhen: (context: FieldContext) => boolean, mode: "recommendation" | "response"): IISOperationFieldSpec[] {
  const key = (suffix: string) => `${prefix}_${suffix}`;
  const fields: IISOperationFieldSpec[] = [
    { key: key("action_rationale"), label: "Action rationale", kind: "textarea", wide: true, maxLength: 4000, description: "Leave blank to reuse the recommendation or response rationale.", visibleWhen },
    { key: key("required_outcome"), label: "Required outcome", kind: "textarea", wide: true, maxLength: 2000, description: "Leave blank to reuse the expected recommendation outcome.", visibleWhen },
    { key: key("owner_assignment"), label: "Accountable internal owner", kind: "select", required: true, options: (context) => assignmentOptions(context.datasets), description: "Only active Case Lead, Case Manager and Investigator assignments are offered.", visibleWhen },
    { key: key("due_at"), label: "Action plan due date", kind: "datetime", required: true, visibleWhen },
    { key: key("dependency_action_ids"), label: "Predecessor actions", kind: "multi-select", options: (context) => actionDependencyOptions(context.datasets), description: "Optional. Only existing corrective actions in this investigation are selectable.", wide: true, visibleWhen },
    { key: key("acceptance_criteria"), label: "Overall acceptance criteria", kind: "list", required: true, wide: true, maxItemLength: 2000, description: "One measurable acceptance criterion per line.", visibleWhen },
    { key: key("milestone_1_title"), label: "Milestone 1 · title", kind: "text", required: true, minLength: 5, maxLength: 240, visibleWhen },
    { key: key("milestone_1_description"), label: "Milestone 1 · description", kind: "textarea", required: true, minLength: 8, maxLength: 2000, visibleWhen },
    { key: key("milestone_1_due_at"), label: "Milestone 1 · due date", kind: "datetime", required: true, visibleWhen },
    { key: key("milestone_1_acceptance_criteria"), label: "Milestone 1 · acceptance criteria", kind: "list", required: true, wide: true, maxItemLength: 2000, visibleWhen },
    { key: key("include_milestone_2"), label: "Add a second milestone", kind: "checkbox", description: "Optional. Enable this to add a sequenced milestone.", visibleWhen },
    { key: key("milestone_2_title"), label: "Milestone 2 · title", kind: "text", required: true, minLength: 5, maxLength: 240, visibleWhen: (context) => visibleWhen(context) && context.values[key("include_milestone_2")] === true },
    { key: key("milestone_2_description"), label: "Milestone 2 · description", kind: "textarea", required: true, minLength: 8, maxLength: 2000, visibleWhen: (context) => visibleWhen(context) && context.values[key("include_milestone_2")] === true },
    { key: key("milestone_2_due_at"), label: "Milestone 2 · due date", kind: "datetime", required: true, visibleWhen: (context) => visibleWhen(context) && context.values[key("include_milestone_2")] === true },
    { key: key("milestone_2_acceptance_criteria"), label: "Milestone 2 · acceptance criteria", kind: "list", required: true, wide: true, maxItemLength: 2000, visibleWhen: (context) => visibleWhen(context) && context.values[key("include_milestone_2")] === true },
    { key: key("milestone_2_dependencies"), label: "Milestone 2 · depends on", kind: "multi-select", options: () => [{ value: "MILESTONE_01", label: "Milestone 1" }], description: "Dependencies must point to an earlier milestone.", visibleWhen: (context) => visibleWhen(context) && context.values[key("include_milestone_2")] === true },
    { key: key("include_milestone_3"), label: "Add a third milestone", kind: "checkbox", description: "Optional. Milestone 2 must also be enabled.", visibleWhen: (context) => visibleWhen(context) && context.values[key("include_milestone_2")] === true },
    { key: key("milestone_3_title"), label: "Milestone 3 · title", kind: "text", required: true, minLength: 5, maxLength: 240, visibleWhen: (context) => visibleWhen(context) && context.values[key("include_milestone_3")] === true },
    { key: key("milestone_3_description"), label: "Milestone 3 · description", kind: "textarea", required: true, minLength: 8, maxLength: 2000, visibleWhen: (context) => visibleWhen(context) && context.values[key("include_milestone_3")] === true },
    { key: key("milestone_3_due_at"), label: "Milestone 3 · due date", kind: "datetime", required: true, visibleWhen: (context) => visibleWhen(context) && context.values[key("include_milestone_3")] === true },
    { key: key("milestone_3_acceptance_criteria"), label: "Milestone 3 · acceptance criteria", kind: "list", required: true, wide: true, maxItemLength: 2000, visibleWhen: (context) => visibleWhen(context) && context.values[key("include_milestone_3")] === true },
    { key: key("milestone_3_dependencies"), label: "Milestone 3 · depends on", kind: "multi-select", options: (context) => milestoneDependencyOptions(context.values[key("include_milestone_2")] === true), description: "Dependencies must point to an earlier milestone.", visibleWhen: (context) => visibleWhen(context) && context.values[key("include_milestone_3")] === true },
  ];
  return fields.map((field) => ({ ...field, description: field.description || (mode === "response" ? "Required only when management selects MODIFY." : undefined) }));
}

function recommendationManagementFields(): IISOperationFieldSpec[] {
  const planVisible = (context: FieldContext) => {
    const mode = asText(context.values.mode).toUpperCase();
    return mode === "CREATE" || (mode === "REVISION" && context.values.update_action_plan === true);
  };
  return [
    { key: "mode", label: "Recommendation operation", kind: "select", required: true, options: () => [
      { value: "CREATE", label: "Create a new recommendation" },
      { value: "REVISION", label: "Create a successor revision" },
    ], description: "A revision is available only for a current DRAFT or SUBMITTED recommendation without a management response or corrective action." },
    { key: "recommendationId", label: "Existing recommendation to revise", kind: "select", target: "path", required: true, wide: true, options: (context) => recommendationOptions(context.datasets), visibleWhen: (context) => asText(context.values.mode).toUpperCase() === "REVISION", description: "Select an exact current recommendation. TTL retrieves its complete current record before constructing the successor." },
    { key: "reference_basis", label: "Recommendation basis", kind: "select", required: true, wide: true, options: () => [
      { value: "FINDING", label: "Approved finding version" },
      { value: "WORKPLAN_OBJECTIVE", label: "Objective from current approved workplan" },
    ], visibleWhen: (context) => asText(context.values.mode).toUpperCase() === "CREATE" },
    { key: "finding_reference_key", label: "Approved finding version", kind: "select", required: true, wide: true, options: (context) => findingOptions(context.datasets), description: "Only approved finding versions aligned to the current investigation scope are offered.", visibleWhen: (context) => asText(context.values.mode).toUpperCase() === "CREATE" && asText(context.values.reference_basis) === "FINDING" },
    { key: "workplan_objective", label: "Approved workplan objective", kind: "select", required: true, wide: true, options: (context) => workplanObjectiveOptions(context.datasets), description: "Objectives are taken verbatim from the current approved workplan version.", visibleWhen: (context) => asText(context.values.mode).toUpperCase() === "CREATE" && asText(context.values.reference_basis) === "WORKPLAN_OBJECTIVE" },
    { key: "recommendation_type", label: "Recommendation type", kind: "select", options: () => RECOMMENDATION_TYPES.map((item) => ({ value: item.value, label: item.label })), description: "Required for a new recommendation. On a revision, leave blank to retain the existing type." },
    { key: "title", label: "Recommendation title", kind: "text", maxLength: 240, description: "Required for a new recommendation. Leave blank on a revision to retain the current title." },
    { key: "rationale", label: "Recommendation rationale", kind: "textarea", wide: true, maxLength: 5000, description: "Required for a new recommendation. Explain the evidence-based reason. Leave blank on a revision to retain the current rationale." },
    { key: "expected_outcome", label: "Expected outcome", kind: "textarea", wide: true, maxLength: 2000, description: "Required for a new recommendation. State the observable outcome. Leave blank on a revision to retain the current expected outcome." },
    { key: "priority", label: "Priority", kind: "select", options: () => PRIORITIES.map((item) => ({ value: item, label: item })), description: "Required for a new recommendation. On a revision, leave blank to retain the existing priority." },
    { key: "update_action_plan", label: "Update the action plan in this revision", kind: "checkbox", wide: true, description: "For a revision, leave unchecked to preserve the exact existing action plan. New recommendations always require a plan.", visibleWhen: (context) => asText(context.values.mode).toUpperCase() === "REVISION" },
    ...actionPlanFields("newplan", planVisible, "recommendation"),
    { key: "recommendation_scope_summary", label: "TTL-resolved investigation context", kind: "summary", wide: true, description: "Current approved scope and reference context are supplied by authorized IIS registers.", summary: (context) => {
      const planning = asRecord(context.datasets.planning);
      const workplan = currentApprovedWorkplan(context.datasets);
      return [
        { label: "Investigation", value: asText(planning.investigation_id) || "Active case context", detail: "Resolved from the current case route" },
        { label: "Approved scope", value: planning.current_scope_version ? `Version ${String(planning.current_scope_version)}` : "Unavailable", detail: workplan ? asText(workplan.scope_version_id) : "Scope ID resolved from the exact selected finding when applicable" },
        { label: "Approved workplan", value: workplan ? `Version ${String(workplan.version_number)}` : "Not available", detail: workplan ? asText(workplan.workplan_id) : "A finding-linked recommendation remains available when eligible" },
      ];
    } },
  ];
}

function buildRecommendationPayload(values: Record<string, unknown>, context: FieldContext, caseContext: IISCaseApiContext): IISRecordPayload {
  const mode = asText(values.mode).toUpperCase();
  const revision = mode === "REVISION";
  if (mode !== "CREATE" && !revision) throw new Error("Choose whether to create a recommendation or create a successor revision.");

  const planning = asRecord(context.datasets.planning);
  const currentScopeNumber = Number(planning.current_scope_version || 0);
  const selectedRecommendation = unwrapRecommendation(context.selectedContext);
  const recommendationId = revision
    ? asText(selectedRecommendation.recommendation_id) || asText(values.recommendationId)
    : createRecommendationIdentity(context.idempotencyKey);
  if (revision && !recommendationId) throw new Error("Select and retrieve the current recommendation before creating a revision.");

  let findingReference: DataRecord | null = null;
  let workplanReference: DataRecord | null = null;
  let objectiveText: string | null = null;
  let scopeVersionId = "";
  let scopeVersionNumber = 0;

  if (revision) {
    const findingId = asText(selectedRecommendation.finding_id);
    const findingVersion = Number(selectedRecommendation.finding_version || 0);
    const workplanId = asText(selectedRecommendation.workplan_id);
    const workplanVersion = Number(selectedRecommendation.workplan_version || 0);
    if (findingId && findingVersion > 0) findingReference = { finding_id: findingId, finding_version: findingVersion };
    if (workplanId && workplanVersion > 0) {
      workplanReference = { workplan_id: workplanId, workplan_version: workplanVersion };
      objectiveText = asText(selectedRecommendation.objective_text) || null;
    }
    if (!findingReference && !workplanReference) throw new Error("The selected recommendation has no exact approved finding or workplan objective reference.");
    scopeVersionId = asText(selectedRecommendation.scope_version_id);
    scopeVersionNumber = Number(selectedRecommendation.scope_version_number || 0);
    if (currentScopeNumber && scopeVersionNumber !== currentScopeNumber) throw new Error("This recommendation belongs to an older scope version. Create a new recommendation against a current approved finding or workplan objective instead.");
  } else {
    const basis = asText(values.reference_basis).toUpperCase();
    if (basis === "FINDING") {
      const selected = asText(values.finding_reference_key);
      const separator = selected.lastIndexOf("::");
      if (separator < 1) throw new Error("Select an exact approved finding version.");
      const findingId = selected.slice(0, separator);
      const findingVersion = Number(selected.slice(separator + 2));
      const finding = currentFindingRecords(context.datasets).find((item) => asText(item.finding_id) === findingId && Number(item.finding_version ?? item.current_version ?? 0) === findingVersion);
      if (!finding || !findingId || findingVersion < 1) throw new Error("The selected finding is no longer available as an approved current-scope version. Refresh the reference lists.");
      findingReference = { finding_id: findingId, finding_version: findingVersion };
      scopeVersionId = asText(finding.scope_version_id);
      scopeVersionNumber = Number(finding.scope_version_number || 0);
    } else if (basis === "WORKPLAN_OBJECTIVE") {
      const objective = asText(values.workplan_objective);
      const workplan = currentApprovedWorkplan(context.datasets);
      if (!workplan || !objective || !workplanObjectives(context.datasets).includes(objective)) throw new Error("Select an exact objective from the current approved workplan.");
      workplanReference = { workplan_id: asText(workplan.workplan_id), workplan_version: Number(workplan.version_number) };
      objectiveText = objective;
      scopeVersionId = asText(workplan.scope_version_id);
      scopeVersionNumber = currentScopeNumber;
    } else {
      throw new Error("Select either an approved finding version or an approved workplan objective.");
    }
  }

  if (!scopeVersionId || !Number.isInteger(scopeVersionNumber) || scopeVersionNumber < 1) {
    throw new Error("TTL could not resolve the approved scope version from the selected exact reference. Refresh the planning and finding registers.");
  }

  const existingPlan = asRecord(selectedRecommendation.action_plan);
  const updatePlan = !revision || values.update_action_plan === true;
  const rationale = asText(values.rationale) || (revision ? asText(selectedRecommendation.rationale) : "");
  const expectedOutcome = asText(values.expected_outcome) || (revision ? asText(selectedRecommendation.expected_outcome) : "");
  const title = asText(values.title) || (revision ? asText(selectedRecommendation.title) : "");
  const recommendationType = asText(values.recommendation_type).toUpperCase() || (revision ? asText(selectedRecommendation.recommendation_type) : "");
  const priority = asText(values.priority).toUpperCase() || (revision ? asText(selectedRecommendation.priority) : "");

  if (title.length < 5) throw new Error("Recommendation title must contain at least 5 characters.");
  if (rationale.length < 16) throw new Error("Recommendation rationale must contain at least 16 characters.");
  if (expectedOutcome.length < 8) throw new Error("Expected outcome must contain at least 8 characters.");
  if (!/^[A-Z][A-Z0-9_]{1,63}$/.test(recommendationType)) throw new Error("Select a valid recommendation type.");
  if (!PRIORITIES.includes(priority)) throw new Error("Select a supported recommendation priority.");

  const actionPlan = updatePlan
    ? buildActionPlan(values, context.datasets, "newplan", { rationale, outcome: expectedOutcome })
    : existingPlan;
  if (!isRecord(actionPlan) || !Array.isArray(actionPlan.milestones) || actionPlan.milestones.length < 1) {
    throw new Error("The current recommendation has no valid action plan. Enable Update the action plan and complete the structured plan builder.");
  }

  return {
    recommendation_id: recommendationId,
    recommendation_version: revision ? Number(selectedRecommendation.current_version || 0) + 1 : 1,
    supersedes_version: revision ? Number(selectedRecommendation.current_version || 0) : null,
    investigation_id: caseContext.investigationId,
    scope_version_id: scopeVersionId,
    scope_version_number: scopeVersionNumber,
    recommendation_type: recommendationType,
    title,
    rationale,
    expected_outcome: expectedOutcome,
    priority,
    finding_reference: findingReference,
    workplan_reference: workplanReference,
    objective_text: objectiveText,
    action_plan: actionPlan,
    idempotency_key: context.idempotencyKey,
  };
}

function managementResponseFields(): IISOperationFieldSpec[] {
  const modifyPlanVisible = (context: FieldContext) => asText(context.values.decision).toUpperCase() === "MODIFY";
  return [
    { key: "recommendationId", label: "Submitted recommendation", kind: "select", target: "path", required: true, wide: true, options: (context) => recommendationOptions(context.datasets, "SUBMITTED"), description: "Only currently submitted recommendation versions are eligible for a management response." },
    { key: "decision", label: "Management response", kind: "select", required: true, options: () => MANAGEMENT_DECISIONS.map((item) => ({ value: item, label: item })) },
    { key: "response_rationale", label: "Management response rationale", kind: "textarea", wide: true, required: true, minLength: 16, maxLength: 5000 },
    { key: "responding_manager_assignment", label: "Your active Case Manager assignment", kind: "select", required: true, options: (context) => managerAssignmentOptions(context.datasets), description: "Select the active CASE_MANAGER assignment belonging to the signed-in user. The server verifies the authenticated responder; another manager's assignment will be rejected.", visibleWhen: (context) => managerAssignmentOptions(context.datasets).length > 1 },
    { key: "authorization_reference", label: "Management authority reference", kind: "text", required: true, minLength: 8, maxLength: 256, wide: true, placeholder: "Enter the actual management mandate, delegation or decision reference.", description: "Use the documented authority instrument or management decision reference. Do not invent a reference or substitute a session identifier." },
    { key: "deferred_until", label: "Deferred until", kind: "datetime", required: true, visibleWhen: (context) => asText(context.values.decision).toUpperCase() === "DEFER" },
    { key: "referred_to", label: "Referred to", kind: "text", required: true, minLength: 2, maxLength: 200, visibleWhen: (context) => asText(context.values.decision).toUpperCase() === "REFER" },
    ...actionPlanFields("modifiedplan", modifyPlanVisible, "response"),
  ];
}

function buildManagementResponsePayload(values: Record<string, unknown>, context: FieldContext): IISRecordPayload {
  const decision = asText(values.decision).toUpperCase();
  if (!MANAGEMENT_DECISIONS.includes(decision)) throw new Error("Select a valid management response decision.");
  const availableManagerAssignments = caseManagerAssignments(context.datasets);
  const selectedAssignmentId = asText(values.responding_manager_assignment);
  const assignment = availableManagerAssignments.length === 1
    ? availableManagerAssignments[0]
    : availableManagerAssignments.find((item) => asText(item.assignment_id) === selectedAssignmentId);
  if (!assignment) throw new Error("Select an active Case Manager assignment belonging to the signed-in responding user.");
  const principalId = asText(assignment.principal_id);
  if (!principalId) throw new Error("The selected Case Manager assignment does not contain a principal ID.");
  const displayName = asText(assignment.display_name ?? assignment.principal_name ?? assignment.full_name) || `Case Manager · User ${principalId}`;
  const payload: IISRecordPayload = {
    decision,
    response_rationale: requiredText(values.response_rationale, "Management response rationale", 16),
    responding_party: { party_type: "INTERNAL_USER", party_id: principalId, display_name: displayName },
    authorization_reference: requiredText(values.authorization_reference, "Management authority reference", 8),
    idempotency_key: context.idempotencyKey,
  };
  if (decision === "DEFER") payload.deferred_until = isoTimestamp(values.deferred_until, "Deferred until");
  if (decision === "REFER") payload.referred_to = requiredText(values.referred_to, "Referred to", 2);
  if (decision === "MODIFY") {
    payload.modified_action_plan = buildActionPlan(values, context.datasets, "modifiedplan", {
      rationale: asText(values.response_rationale),
      outcome: "The revised corrective plan achieves the response-approved outcome.",
    });
  }
  return payload;
}

function ActionsWorkspace({ context, reload }: { context: IISCaseApiContext; reload: () => void }) {
  const datasets = useMemo<IISDatasetSpec[]>(() => [
    { id: "recommendations", title: "Recommendations register", description: "Current versioned recommendations, approved references and governed status.", load: () => api.listRecommendations(context) },
    { id: "actions", title: "Corrective-action register", description: "Current corrective actions, accountable owners, plan versions and evidence-validation state.", load: () => api.listActions(context) },
    { id: "findings", title: "Approved finding references", description: "Authorized finding versions used as recommendation bases.", visible: false, load: async () => api.listFindings(context) },
    { id: "planning", title: "Approved workplan context", description: "Current approved scope and workplan objective references.", visible: false, load: () => api.getPlanningBundle(context) },
    { id: "assignments", title: "Active operational assignments", description: "Current case assignments used for accountable ownership and management response attribution.", visible: false, load: () => api.listAssignments(context) },
  ], [context]);

  const operations = useMemo<IISOperationSpec[]>(() => [
    {
      group: "Recommendation management",
      id: "create-revise-recommendation",
      title: "Create / revise recommendation",
      description: "Create a new recommendation or an immutable successor revision. TTL resolves the investigation, approved scope, exact references, record identity and idempotency key.",
      fields: recommendationManagementFields(),
      loadSelectionContext: async (_fieldKey, recommendationId) => unwrapRecommendation(await api.getRecommendation(context, recommendationId)),
      buildPayload: (values, fieldContext) => buildRecommendationPayload(values, fieldContext, context),
      execute: (_ids, body) => body.supersedes_version !== null && body.supersedes_version !== undefined
        ? api.reviseRecommendation(context, asText(body.recommendation_id), body)
        : api.createRecommendation(context, body),
    },
    {
      group: "Recommendation management",
      id: "submit-recommendation",
      title: "Submit recommendation",
      description: "Select a DRAFT recommendation. TTL resolves its current version and submits it into the governed management-response workflow.",
      fields: [
        { key: "recommendationId", label: "Draft recommendation", kind: "select", target: "path", required: true, wide: true, options: (fieldContext) => recommendationOptions(fieldContext.datasets, "DRAFT") },
      ],
      buildPayload: (_values, fieldContext) => ({ idempotency_key: fieldContext.idempotencyKey }),
      execute: (ids, body) => api.submitRecommendation(context, ids.recommendationId, body),
    },
    {
      group: "Recommendation management",
      id: "management-response",
      title: "Record management response",
      description: "Select a SUBMITTED recommendation and record ACCEPT, REJECT, MODIFY, DEFER or REFER. Only fields relevant to the selected decision are displayed; the response creates the governed corrective action under the existing backend contract.",
      fields: managementResponseFields(),
      buildPayload: (values, fieldContext) => buildManagementResponsePayload(values, fieldContext),
      execute: (ids, body) => api.recordManagementResponse(context, ids.recommendationId, body),
    },
    // Existing action workflows remain available during Batch 2. Batch 3 will
    // replace these generic request fields with the structured action builders.
    {
      group: "Corrective-action management",
      id: "get-action",
      title: "Retrieve corrective action",
      description: "Retrieve an action with its plan, milestones, dependencies and current status. Register-linked details are being expanded in Batch 3.",
      body: false,
      pathFields: [{ key: "actionId", label: "Action ID" }],
      execute: (ids) => api.getAction(context, ids.actionId),
    },
    {
      group: "Corrective-action management",
      id: "update-action-status",
      title: "Update action progress / status",
      description: "Record a governed status transition and progress note. Owner assertion alone does not establish issue resolution.",
      pathFields: [{ key: "actionId", label: "Action ID" }],
      payloadFields: ["target_status", "progress_note", "completion_assertion?", "milestone_updates[]", "idempotency_key"],
      execute: (ids, body) => api.updateActionStatus(context, ids.actionId, body),
    },
    {
      group: "Corrective-action management",
      id: "revise-action-plan",
      title: "Revise action plan",
      description: "Create a versioned action-plan revision while preserving prior milestones and dependencies. Structured editing is part of Batch 3.",
      pathFields: [{ key: "actionId", label: "Action ID" }],
      payloadFields: ["revision_rationale", "action_plan", "idempotency_key"],
      execute: (ids, body) => api.reviseActionPlan(context, ids.actionId, body),
    },
    {
      group: "Evidence, validation & resolution",
      id: "completion-history",
      title: "Read action completion history",
      description: "Retrieve completion submissions, independent validations and resolution assessments.",
      body: false,
      pathFields: [{ key: "actionId", label: "Action ID" }],
      execute: (ids) => api.getActionCompletionHistory(context, ids.actionId),
    },
    {
      group: "Evidence, validation & resolution",
      id: "submit-completion-evidence",
      title: "Submit action completion evidence",
      description: "Submit exact case-linked Evidence Registry references. Owner-reported completion remains evidence-pending until independently validated.",
      pathFields: [{ key: "actionId", label: "Action ID" }],
      payloadFields: ["evidence_link_ids[]", "submission_rationale", "idempotency_key"],
      execute: (ids, body) => api.submitActionCompletionEvidence(context, ids.actionId, body),
    },
    {
      group: "Evidence, validation & resolution",
      id: "validate-completion-evidence",
      title: "Independently validate completion evidence",
      description: "Record an independent validation decision for an exact completion submission.",
      pathFields: [{ key: "actionId", label: "Action ID" }],
      payloadFields: ["submission_id", "decision", "validation_rationale", "idempotency_key"],
      execute: (ids, body) => api.validateActionCompletionEvidence(context, ids.actionId, body),
    },
    {
      group: "Evidence, validation & resolution",
      id: "assess-resolution",
      title: "Assess issue resolution",
      description: "Record a separately governed resolution assessment. Completion and issue resolution remain distinct states.",
      pathFields: [{ key: "actionId", label: "Action ID" }],
      payloadFields: ["resolution_status", "resolution_rationale", "idempotency_key"],
      execute: (ids, body) => api.assessActionIssueResolution(context, ids.actionId, body),
    },
  ], [context]);

  return (
    <IISOperationalWorkbench
      context={context}
      title="Recommendations, Resolution & Action Monitoring"
      subtitle="Translate approved findings and workplan objectives into governed recommendations, obtain accountable management responses, assign corrective actions, track milestones and validate completion with independent evidence. A reported completion is not itself a verified resolution."
      datasets={datasets}
      operations={operations}
      onCaseRefresh={reload}
      fullWidthDatasets
      collapsibleDatasets
    />
  );
}

export default function RecommendationsActionsPage() {
  return <IISCaseSubpageLoader activeModule="recommendations-actions">{({ context, reload }) => <ActionsWorkspace context={context} reload={reload} />}</IISCaseSubpageLoader>;
}
