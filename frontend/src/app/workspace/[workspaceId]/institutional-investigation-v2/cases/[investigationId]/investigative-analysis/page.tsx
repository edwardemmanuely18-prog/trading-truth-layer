"use client";

import { useMemo } from "react";
import IISCaseSubpageLoader from "@/components/institutional-investigation-v2/shared/IISCaseSubpageLoader";
import IISOperationalWorkbench, {
  type IISDatasetSpec,
  type IISOperationSpec,
  type IISOperationFieldSpec,
  type IISSelectOption,
} from "@/components/institutional-investigation-v2/operations/IISOperationalWorkbench";
import ClaimIntelligenceContextPanel from "@/components/institutional-investigation-v2/analysis/ClaimIntelligenceContextPanel";
import { institutionalInvestigationV2Api as api, formatIISLabel } from "@/lib/institutional-investigation-v2-api";
import type { IISCaseApiContext, IISRecordPayload } from "@/lib/institutional-investigation-v2-api";

const ANALYTICAL_VIEWS: IISSelectOption[] = [
  { value: "MARKET_ENVIRONMENT", label: "Market Environment", description: "Rates, yields, inflation, credit, liquidity and market-state references." },
  { value: "STRATEGY_PORTFOLIO_EXPOSURES", label: "Strategy & Portfolio Exposures", description: "Governed exposure, leverage, concentration, hedge and position references." },
  { value: "FINANCING_LIQUIDITY", label: "Financing & Liquidity", description: "Financing facilities, margin, collateral, funding and cash-liquidity context." },
  { value: "OBSERVED_EVENTS", label: "Observed Events", description: "Source-linked market, trading, account, capital, financing and governance events." },
  { value: "OUTCOMES", label: "Outcomes", description: "Performance, drawdown, financial-result and execution output references." },
  { value: "EVIDENCE_CLAIM_CONTEXT", label: "Evidence & Claim Context", description: "Claim identity, verification lineage, source provenance and evidence coverage." },
];

const DISCREPANCY_TYPES: IISSelectOption[] = [
  { value: "VALUE_MISMATCH", label: "Value mismatch" },
  { value: "TIMESTAMP_MISMATCH", label: "Timestamp mismatch" },
  { value: "SCOPE_MISMATCH", label: "Scope mismatch" },
  { value: "CLASSIFICATION_MISMATCH", label: "Classification mismatch" },
  { value: "RECONCILIATION_BREAK", label: "Reconciliation break" },
  { value: "MISSING_RECORD", label: "Missing record" },
  { value: "DUPLICATE_RECORD", label: "Duplicate record" },
  { value: "METHODOLOGY_DIVERGENCE", label: "Methodology divergence" },
  { value: "OTHER", label: "Other" },
];

const SUPPORT_ASSESSMENTS: IISSelectOption[] = [
  { value: "SUPPORTS", label: "Supports" },
  { value: "CONTRADICTS", label: "Contradicts" },
  { value: "MIXED", label: "Mixed" },
  { value: "INCONCLUSIVE", label: "Inconclusive" },
  { value: "NOT_TESTED", label: "Not tested" },
];

const REVIEW_DECISIONS: IISSelectOption[] = [
  { value: "ACCEPTED", label: "Accept" },
  { value: "RETURNED", label: "Return for revision" },
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function readArray(source: unknown, key: string): unknown[] {
  return isRecord(source) && Array.isArray(source[key]) ? source[key] as unknown[] : [];
}

function textValue(record: Record<string, unknown>, keys: string[]): string | undefined {
  for (const key of keys) {
    const value = record[key];
    if (typeof value === "string" && value.trim()) return value.trim();
    if (typeof value === "number") return String(value);
  }
  return undefined;
}

function makeOption(
  record: unknown,
  idKeys: string[],
  titleKeys: string[],
  detailKeys: string[] = [],
  prefix?: string,
): IISSelectOption | null {
  if (!isRecord(record)) return null;
  const value = textValue(record, idKeys);
  if (!value) return null;
  const rawTitle = textValue(record, titleKeys) || `${prefix || "Case record"} · ${value.slice(0, 16)}`;
  const rawDetail = textValue(record, detailKeys);
  const title = rawTitle.includes("_") ? formatIISLabel(rawTitle) : rawTitle;
  const detail = rawDetail && rawDetail.includes("_") ? formatIISLabel(rawDetail) : rawDetail;
  return { value, label: title, description: detail, data: record };
}

function optionsFrom(
  records: unknown[], idKeys: string[], titleKeys: string[], detailKeys: string[] = [], prefix?: string,
): IISSelectOption[] {
  return records.map((record) => makeOption(record, idKeys, titleKeys, detailKeys, prefix)).filter((option): option is IISSelectOption => Boolean(option));
}

function getWorkpaperFromSelection(selectedContext: unknown): Record<string, unknown> | null {
  if (!isRecord(selectedContext)) return null;
  if (isRecord(selectedContext.workpaper)) return selectedContext.workpaper;
  return selectedContext;
}

function workpaperOptions(datasets: Record<string, unknown>, statuses?: string[]): IISSelectOption[] {
  const records = readArray(datasets.workpapers, "workpapers");
  const filtered = statuses
    ? records.filter((record) => isRecord(record) && statuses.includes(String(record.status || "").toUpperCase()))
    : records;
  const options: IISSelectOption[] = [];
  for (const record of filtered) {
    const option = makeOption(record, ["workpaper_id"], ["title", "analysis_code"], [], "Workpaper");
    if (!option || !isRecord(record)) continue;
    const view = textValue(record, ["view_code"]);
    const status = textValue(record, ["status"]);
    options.push({
      ...option,
      description: [view, status].filter(Boolean).map((value) => value?.includes("_") ? formatIISLabel(value) : value).join(" · "),
    });
  }
  return options;
}

function planningOptions(datasets: Record<string, unknown>, kind: "questions" | "hypotheses"): IISSelectOption[] {
  const records = readArray(datasets.planning, kind);
  const currentPlan = isRecord(datasets.planning) && isRecord(datasets.planning.current_approved_workplan)
    ? datasets.planning.current_approved_workplan
    : null;
  if (!currentPlan) return [];
  const allowedIds = new Set(Array.isArray(currentPlan[`${kind === "questions" ? "question" : "hypothesis"}_ids`])
    ? currentPlan[`${kind === "questions" ? "question" : "hypothesis"}_ids`] as string[]
    : []);
  const currentRecords = records.filter((record) => isRecord(record)
    && allowedIds.has(String(record[kind === "questions" ? "question_id" : "hypothesis_id"] || "")));
  return kind === "questions"
    ? optionsFrom(currentRecords, ["question_id"], ["title", "question_text", "objective", "question_code"], ["record_status", "objective"], "Question")
    : optionsFrom(currentRecords, ["hypothesis_id"], ["title", "hypothesis_text", "alternative_explanation", "hypothesis_code"], ["hypothesis_state", "hypothesis_text"], "Hypothesis");
}

function methodologyProcedureOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  const planning = isRecord(datasets.planning) ? datasets.planning : {};
  const currentPlan = isRecord(planning.current_approved_workplan) ? planning.current_approved_workplan : null;
  if (!currentPlan) return [];
  const version = Number(currentPlan.version_number);
  const procedures = readArray(currentPlan, "methodology_procedures");
  const options: IISSelectOption[] = [];
  for (const record of procedures) {
    if (!isRecord(record)) continue;
    const code = textValue(record, ["procedure_code"]);
    const title = textValue(record, ["title"]);
    const method = textValue(record, ["method"]);
    if (!code || !title || !method || !Number.isInteger(version) || version < 1) continue;
    options.push({
      value: code,
      label: title,
      description: `${method} · Approved workplan v${version} · ${code}`,
      data: { ...record, workplan_id: currentPlan.workplan_id, workplan_version: version },
    });
  }
  return options;
}

function selectedMethodologyProcedure(datasets: Record<string, unknown>, procedureCode: string): {
  title: string; method: string; procedureCode: string; workplanId: string; workplanVersion: number; methodologyVersion: string;
} | null {
  const planning = isRecord(datasets.planning) ? datasets.planning : {};
  const currentPlan = isRecord(planning.current_approved_workplan) ? planning.current_approved_workplan : null;
  if (!currentPlan || !procedureCode) return null;
  const procedure = readArray(currentPlan, "methodology_procedures").find((item) => isRecord(item) && String(item.procedure_code || "") === procedureCode);
  if (!isRecord(procedure)) return null;
  const title = textValue(procedure, ["title"]);
  const method = textValue(procedure, ["method"]);
  const workplanId = textValue(currentPlan, ["workplan_id"]);
  const workplanVersion = Number(currentPlan.version_number);
  const resolvedCode = textValue(procedure, ["procedure_code"]);
  if (!title || !method || !workplanId || !resolvedCode || !Number.isInteger(workplanVersion) || workplanVersion < 1) return null;
  return {
    title, method, procedureCode: resolvedCode, workplanId, workplanVersion,
    methodologyVersion: `WORKPLAN-${workplanVersion}/${resolvedCode}`,
  };
}

function evidenceOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  const records = readArray(datasets.evidence, "evidence_links");
  return optionsFrom(
    records,
    ["evidence_link_id"],
    ["evidence_type", "canonical_evidence_id"],
    ["canonical_evidence_id", "relationship_type", "evidence_version"],
    "Evidence",
  ).map((option) => {
    const record = option.data || {};
    const canonicalId = textValue(record, ["canonical_evidence_id"]);
    const rawType = textValue(record, ["evidence_type"]);
    const type = rawType ? formatIISLabel(rawType) : undefined;
    const version = textValue(record, ["evidence_version"]);
    const rawLifecycle = textValue(record, ["registry_status", "lifecycle_status", "evidence_status", "status"]);
    const lifecycle = rawLifecycle ? formatIISLabel(rawLifecycle) : undefined;
    const rawRelationship = textValue(record, ["relationship_type"]);
    const relationship = rawRelationship ? formatIISLabel(rawRelationship) : undefined;
    return {
      ...option,
      label: `${type || "Evidence"} · ${canonicalId || option.value}`,
      description: [lifecycle || "Linked to this investigation", version ? `Evidence version ${version}` : undefined, relationship].filter(Boolean).join(" · "),
    };
  });
}

function temporalOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  return optionsFrom(readArray(datasets.timeline, "temporal_records"), ["temporal_record_id"], ["title", "record_type"], ["source_domain", "event_occurred_at", "epistemic_support"], "Temporal record");
}

function reconstructionOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  return optionsFrom(readArray(datasets.timeline, "reconstruction_artifacts"), ["reconstruction_id"], ["title", "reconstruction_type"], ["epistemic_support", "created_at"], "Reconstruction");
}

function replayOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  return optionsFrom(readArray(datasets.timeline, "historical_replays"), ["replay_id"], ["methodology_name", "as_of_cutoff", "replay_id"], ["replay_status", "knowledge_basis", "methodology_version"], "Historical replay");
}

function sourceReferenceOptions(datasets: Record<string, unknown>, selectedContext?: unknown): IISSelectOption[] {
  const base = [...evidenceOptions(datasets), ...temporalOptions(datasets)];
  const workpaper = getWorkpaperFromSelection(selectedContext);
  const outputRefs = workpaper ? readArray(workpaper, "canonical_outputs") : [];
  const outputOptions = optionsFrom(outputRefs, ["output_reference_id"], ["output_owner", "output_type"], ["output_id", "output_version"], "Canonical output reference");
  return [...base, ...outputOptions];
}

function canonicalOutputOptions(selectedContext: unknown): IISSelectOption[] {
  const workpaper = getWorkpaperFromSelection(selectedContext);
  if (!workpaper) return [];
  return optionsFrom(
    readArray(workpaper, "canonical_outputs"),
    ["output_reference_id"],
    ["output_owner", "output_type"],
    ["output_id", "output_version", "snapshot_id"],
    "Canonical output",
  );
}

function parseMetadata(value: unknown): Record<string, unknown> {
  if (isRecord(value)) return value;
  if (typeof value === "string" && value.trim()) {
    try {
      const parsed: unknown = JSON.parse(value);
      return isRecord(parsed) ? parsed : {};
    } catch {
      return {};
    }
  }
  return {};
}


function buildWorkpaperPayload(values: Record<string, unknown>, context: { datasets: Record<string, unknown>; idempotencyKey: string }): IISRecordPayload {
  const viewCode = String(values.view_code || "").trim();
  const title = String(values.title || "").trim();
  const evidenceIds = Array.isArray(values.evidence_link_ids) ? values.evidence_link_ids as string[] : [];
  const temporalIds = Array.isArray(values.temporal_record_ids) ? values.temporal_record_ids as string[] : [];
  const reconstructionIds = Array.isArray(values.reconstruction_ids) ? values.reconstruction_ids as string[] : [];
  const replayIds = Array.isArray(values.replay_ids) ? values.replay_ids as string[] : [];
  const questions = Array.isArray(values.question_ids) ? values.question_ids as string[] : [];
  const hypotheses = Array.isArray(values.hypothesis_ids) ? values.hypothesis_ids as string[] : [];
  const methodologyProcedureCode = String(values.methodology_procedure_code || "").trim();
  const methodologyProcedure = selectedMethodologyProcedure(context.datasets, methodologyProcedureCode);
  if (!methodologyProcedure) {
    throw new Error("Select the actual procedure applied from the current approved workplan. TTL cannot invent methodology metadata.");
  }
  const hasClaim = isRecord(context.datasets.case) && isRecord(context.datasets.case.case)
    && context.datasets.case.case.claim_id !== null && context.datasets.case.case.claim_id !== undefined;
  if (!(evidenceIds.length || temporalIds.length || reconstructionIds.length || replayIds.length || hasClaim)) {
    throw new Error("Select at least one evidence, temporal, reconstruction or replay reference for this workpaper.");
  }
  const caseRecord = isRecord(context.datasets.case) && isRecord(context.datasets.case.case) ? context.datasets.case.case : {};
  const claimId = caseRecord.claim_id;
  const claimVersion = caseRecord.version_number;
  const compositeSnapshotId = caseRecord.composite_snapshot_id;
  const claimFields: Record<string, unknown> = {};
  if (claimId !== null && claimId !== undefined) {
    if (claimVersion === null || claimVersion === undefined || !compositeSnapshotId) {
      throw new Error("The case has an incomplete canonical claim snapshot. Refresh case context before creating this workpaper.");
    }
    claimFields.claim_id = claimId;
    claimFields.claim_version = claimVersion;
    claimFields.composite_snapshot_id = compositeSnapshotId;
  }
  const analysisCode = `ANALYSIS_${title.toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 54)}`;
  return {
    analysis_code: analysisCode,
    view_code: viewCode,
    title,
    objective: String(values.objective || "").trim(),
    methodology_name: methodologyProcedure.title,
    methodology_version: methodologyProcedure.methodologyVersion,
    assumptions: Array.isArray(values.assumptions) ? values.assumptions : [],
    limitations: Array.isArray(values.limitations) ? values.limitations : [],
    question_ids: questions,
    hypothesis_ids: hypotheses,
    evidence_link_ids: evidenceIds,
    temporal_record_ids: temporalIds,
    reconstruction_ids: reconstructionIds,
    replay_ids: replayIds,
    ...claimFields,
    idempotency_key: context.idempotencyKey,
  };
}

function buildOutputReferencePayload(values: Record<string, unknown>, selectedContext: unknown, idempotencyKey: string): IISRecordPayload {
  const workpaper = getWorkpaperFromSelection(selectedContext);
  const selectedId = String(values.canonical_output_reference_id || "");
  const reference = workpaper ? readArray(workpaper, "canonical_outputs").find((item) => isRecord(item) && item.output_reference_id === selectedId) : null;
  if (!isRecord(reference)) throw new Error("Select an existing canonical output reference from this workpaper.");
  const metadata = parseMetadata(reference.reference_metadata_json);
  const safeMetadata: Record<string, unknown> = {
    ...metadata,
    ...(reference.snapshot_id ? { snapshot_id: reference.snapshot_id } : {}),
    ...(reference.engine_version ? { engine_version: reference.engine_version } : {}),
    ...(reference.methodology_version ? { methodology_version: reference.methodology_version } : {}),
    ...(reference.calculated_at ? { calculated_at: reference.calculated_at } : {}),
    ...(reference.published_at ? { published_at: reference.published_at } : {}),
  };
  return {
    output_owner: reference.output_owner,
    output_type: reference.output_type,
    output_id: reference.output_id,
    output_version: reference.output_version,
    reference_metadata: safeMetadata,
    idempotency_key: idempotencyKey,
  };
}

function AnalysisWorkspace({ context, reload }: { context: IISCaseApiContext; reload: () => void }) {
  const datasets = useMemo<IISDatasetSpec[]>(() => [
    { id: "workpapers", title: "Analytical Workpapers", description: "Case-scoped workpapers, methodology versions, source references and independent review states.", load: () => api.listAnalysisWorkpapers(context) },
    { id: "market", title: "Market Environment", description: "Canonical rates, yields, inflation, credit, liquidity and market-state references.", load: () => api.getAnalysisViewMarketEnvironment(context) },
    { id: "exposures", title: "Strategy & Portfolio Exposures", description: "Governed exposure, leverage, concentration, hedge and position references.", load: () => api.getAnalysisViewStrategyPortfolioExposures(context) },
    { id: "financing", title: "Financing & Liquidity", description: "Canonical financing, margin, collateral, funding and cash-liquidity references.", load: () => api.getAnalysisViewFinancingLiquidity(context) },
    { id: "events", title: "Observed Events", description: "Source-linked market, trading, account, capital, financing and governance events.", load: () => api.getAnalysisViewObservedEvents(context) },
    { id: "outcomes", title: "Outcomes", description: "Governed performance, verification, financial-result and execution output references.", load: () => api.getAnalysisViewOutcomes(context) },
    { id: "claim-context", title: "Evidence & Claim Context", description: "Exact claim version, snapshot, source provenance, evidence coverage and verification limitations.", load: () => api.getAnalysisViewEvidenceClaimContext(context) },
    { id: "case", title: "Case identity lookup", description: "Authorized case identity used to resolve exact claim and snapshot references.", visible: false, load: () => api.getCase(context) },
    { id: "planning", title: "Approved planning references", description: "Questions, hypotheses and workplans available to this investigation.", visible: false, load: () => api.getPlanningBundle(context) },
    { id: "evidence", title: "Evidence reference lookup", description: "Authorized evidence links already attached to this investigation.", visible: false, load: () => api.getCaseEvidenceMatrix(context, { includeAcquisitions: false }) },
    { id: "timeline", title: "Temporal reference lookup", description: "Authorized temporal records, reconstructions and replay metadata for this investigation.", visible: false, load: () => api.getInvestigationTimeline(context) },
  ], [context]);

  const operations = useMemo<IISOperationSpec[]>(() => {
    const allWorkpapers = (statuses?: string[]) => (ctx: { datasets: Record<string, unknown> }) => workpaperOptions(ctx.datasets, statuses);
    const sourceRefs = (ctx: { datasets: Record<string, unknown>; selectedContext: unknown }) => sourceReferenceOptions(ctx.datasets, ctx.selectedContext);
    const loadWorkpaper = (_fieldKey: string, value: string) => api.getAnalysisWorkpaper(context, value);

    const workpaperCreateFields: IISOperationFieldSpec[] = [
      { key: "view_code", label: "Analytical view", kind: "select", required: true, wide: true, placeholder: "Select analytical view", options: () => ANALYTICAL_VIEWS },
      { key: "title", label: "Workpaper title", kind: "text", required: true, minLength: 5, maxLength: 240, placeholder: "Give this analytical workpaper a clear title", wide: true },
      { key: "objective", label: "Analytical objective", kind: "textarea", required: true, minLength: 12, maxLength: 4000, placeholder: "What should this analysis establish?", wide: true, description: "State the analytical purpose and the question the work should answer." },
      { key: "methodology_procedure_code", label: "Applied approved methodology", kind: "select", required: true, wide: true, placeholder: "Select the approved procedure actually applied", options: (ctx) => methodologyProcedureOptions(ctx.datasets), description: "Choose the exact procedure performed from the current approved workplan. TTL fills the methodology name and pins its version to that workplan and procedure code. No free-text or guessed versions are accepted." },
      { key: "question_ids", label: "Investigation questions", kind: "multi-select", options: (ctx) => planningOptions(ctx.datasets, "questions"), wide: true, description: "Optional. Only questions returned by the authorized planning bundle are selectable." },
      { key: "hypothesis_ids", label: "Investigative hypotheses", kind: "multi-select", options: (ctx) => planningOptions(ctx.datasets, "hypotheses"), wide: true, description: "Optional. The server verifies these belong to the current approved workplan." },
      { key: "evidence_link_ids", label: "Evidence inputs", kind: "multi-select", options: (ctx) => evidenceOptions(ctx.datasets), wide: true, description: "Select evidence relationships attached to this investigation." },
      { key: "temporal_record_ids", label: "Temporal records", kind: "multi-select", options: (ctx) => temporalOptions(ctx.datasets), wide: true },
      { key: "reconstruction_ids", label: "Temporal reconstructions", kind: "multi-select", options: (ctx) => reconstructionOptions(ctx.datasets), wide: true },
      { key: "replay_ids", label: "Historical replays", kind: "multi-select", options: (ctx) => replayOptions(ctx.datasets), wide: true },
      { key: "assumptions", label: "Assumptions", kind: "list", maxItemLength: 256, wide: true, placeholder: "One genuine analytical assumption per line", description: "Optional. TTL assembles the list payload automatically." },
      { key: "limitations", label: "Limitations", kind: "list", maxItemLength: 256, wide: true, placeholder: "One limitation per line", description: "Optional. Disclose material data, scope and method limitations." },
    ];

    return [
      {
        id: "create-workpaper", group: "Workpaper management", title: "Create analytical workpaper",
        description: "Create a case-scoped workpaper using approved planning records and canonical evidence references.",
        fields: workpaperCreateFields,
        buildPayload: (values, ctx) => buildWorkpaperPayload(values, ctx),
        execute: (_ids, body) => api.createAnalysisWorkpaper(context, body),
      },
      {
        id: "get-workpaper", group: "Workpaper management", title: "Retrieve analytical workpaper",
        description: "Select a workpaper already recorded for this investigation and inspect its complete lineage.",
        fields: [{ key: "workpaperId", label: "Analytical workpaper", kind: "select", target: "path", required: true, placeholder: "Select a workpaper", options: (ctx) => allWorkpapers()(ctx) }],
        body: false,
        execute: (ids) => api.getAnalysisWorkpaper(context, ids.workpaperId),
      },
      {
        id: "add-discrepancy", group: "Analytical examination", title: "Record discrepancy decomposition",
        description: "Document a source-supported discrepancy, competing explanations, materiality and limitations.",
        fields: [
          { key: "workpaperId", label: "Workpaper", kind: "select", target: "path", required: true, options: (ctx) => allWorkpapers(["DRAFT", "RETURNED"])(ctx) },
          { key: "discrepancy_type", label: "Discrepancy type", kind: "select", required: true, options: () => DISCREPANCY_TYPES },
          { key: "statement", label: "Discrepancy statement", kind: "textarea", required: true, minLength: 16, maxLength: 8000, wide: true, placeholder: "Describe the observed discrepancy" },
          { key: "observed_difference", label: "Observed difference", kind: "textarea", required: true, minLength: 4, maxLength: 4000, wide: true, placeholder: "Describe the actual difference identified" },
          { key: "alternative_explanations", label: "Alternative explanations", kind: "list", maxItemLength: 256, wide: true, placeholder: "One evidence-grounded explanation per line" },
          { key: "materiality_context", label: "Materiality context", kind: "textarea", required: true, minLength: 8, maxLength: 2000, wide: true, placeholder: "Explain why the discrepancy matters" },
          { key: "source_reference_ids", label: "Source references", kind: "multi-select", required: true, minSelections: 2, wide: true, options: sourceRefs, description: "Select at least two evidence, temporal or existing canonical output references from this case." },
          { key: "limitations", label: "Limitations", kind: "list", maxItemLength: 256, wide: true, placeholder: "One limitation per line" },
        ],
        buildPayload: (values, buildContext) => ({
          discrepancy_type: values.discrepancy_type,
          statement: values.statement,
          observed_difference: values.observed_difference,
          alternative_explanations: values.alternative_explanations,
          materiality_context: values.materiality_context,
          source_reference_ids: values.source_reference_ids,
          limitations: values.limitations,
          idempotency_key: buildContext.idempotencyKey,
        }),
        loadSelectionContext: loadWorkpaper,
        execute: (ids, body) => api.addAnalysisDiscrepancy(context, ids.workpaperId, body),
      },
      {
        id: "hypothesis-examination", group: "Analytical examination", title: "Examine an investigative hypothesis",
        description: "Record a separate evidence-based examination without changing the planning hypothesis or creating a finding.",
        fields: [
          { key: "workpaperId", label: "Workpaper", kind: "select", target: "path", required: true, options: (ctx) => allWorkpapers(["DRAFT", "RETURNED"])(ctx) },
          { key: "hypothesis_id", label: "Hypothesis", kind: "select", required: true, options: (ctx) => {
            const selectedWorkpaper = getWorkpaperFromSelection(ctx.selectedContext);
            const permitted = new Set(Array.isArray(selectedWorkpaper?.hypothesis_ids) ? selectedWorkpaper.hypothesis_ids as string[] : []);
            return planningOptions(ctx.datasets, "hypotheses").filter((option) => permitted.has(option.value));
          }, description: "Only hypotheses included in this workpaper's approved planning scope are selectable." },
          { key: "support_assessment", label: "Assessment", kind: "select", required: true, options: () => SUPPORT_ASSESSMENTS },
          { key: "examination_basis", label: "Examination basis", kind: "textarea", required: true, minLength: 16, maxLength: 6000, wide: true, placeholder: "Describe the test or examination performed" },
          { key: "reasoning", label: "Reasoning", kind: "textarea", required: true, minLength: 24, maxLength: 10000, wide: true, placeholder: "Explain how the evidence supports this assessment" },
          { key: "source_reference_ids", label: "Source references", kind: "multi-select", required: true, minSelections: 1, wide: true, options: sourceRefs },
          { key: "limitations", label: "Limitations", kind: "list", maxItemLength: 256, wide: true, placeholder: "One limitation per line" },
        ],
        buildPayload: (values, buildContext) => ({
          hypothesis_id: values.hypothesis_id,
          support_assessment: values.support_assessment,
          examination_basis: values.examination_basis,
          reasoning: values.reasoning,
          source_reference_ids: values.source_reference_ids,
          limitations: values.limitations,
          idempotency_key: buildContext.idempotencyKey,
        }),
        loadSelectionContext: loadWorkpaper,
        execute: (ids, body) => api.examineAnalysisHypothesis(context, ids.workpaperId, body),
      },
      {
        id: "output-reference", group: "Canonical output lineage", title: "Attach canonical analytical output reference",
        description: "Link an existing canonical output reference. TTL carries only the approved lineage metadata into the workpaper.",
        fields: [
          { key: "workpaperId", label: "Workpaper", kind: "select", target: "path", required: true, options: (ctx) => allWorkpapers(["DRAFT", "RETURNED"])(ctx) },
          { key: "canonical_output_reference_id", label: "Canonical output", kind: "select", required: true, wide: true, options: (ctx) => canonicalOutputOptions(ctx.selectedContext), description: "Outputs are loaded from this workpaper's exact canonical lineage. No manual output IDs or JSON are accepted." },
        ],
        buildPayload: (values, ctx) => buildOutputReferencePayload(values, ctx.selectedContext, ctx.idempotencyKey),
        loadSelectionContext: loadWorkpaper,
        execute: (ids, body) => api.addAnalysisOutputReference(context, ids.workpaperId, body),
      },
      {
        id: "submit-workpaper", group: "Independent review and acceptance", title: "Submit workpaper for independent review",
        description: "Select a DRAFT or returned workpaper and submit its current version into the governed review process.",
        fields: [{ key: "workpaperId", label: "Workpaper", kind: "select", target: "path", required: true, options: (ctx) => allWorkpapers(["DRAFT", "RETURNED"])(ctx) }],
        body: false,
        execute: (ids) => api.submitAnalysisWorkpaper(context, ids.workpaperId),
      },
      {
        id: "review-workpaper", group: "Independent review and acceptance", title: "Record independent workpaper review",
        description: "Review a submitted workpaper. The server continues to enforce reviewer separation and case permissions.",
        fields: [
          { key: "workpaperId", label: "Submitted workpaper", kind: "select", target: "path", required: true, options: (ctx) => allWorkpapers(["SUBMITTED"])(ctx) },
          { key: "decision", label: "Review decision", kind: "select", required: true, options: () => REVIEW_DECISIONS },
          { key: "rationale", label: "Review rationale", kind: "textarea", required: true, minLength: 24, maxLength: 6000, wide: true, placeholder: "Explain the independent review decision" },
        ],
        execute: (ids, body) => api.reviewAnalysisWorkpaper(context, ids.workpaperId, body),
      },
    ];
  }, [context]);

  return (
    <div className="space-y-5">
      <ClaimIntelligenceContextPanel context={context} />
      <IISOperationalWorkbench
        context={context}
        title="Investigative Analysis & Hypothesis Testing"
        subtitle="Coordinate governed analytical views, investigate discrepancies, examine hypotheses and preserve workpaper lineage. IIS composes authorized source outputs; it does not replace canonical calculation engines."
        datasets={datasets}
        operations={operations}
        onCaseRefresh={reload}
        fullWidthDatasets
        collapsibleDatasets
      />
    </div>
  );
}

export default function InvestigativeAnalysisPage() {
  return <IISCaseSubpageLoader activeModule="investigative-analysis">{({ context, reload }) => <AnalysisWorkspace context={context} reload={reload} />}</IISCaseSubpageLoader>;
}
