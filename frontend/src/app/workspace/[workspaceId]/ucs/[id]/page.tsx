"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import {
  api,
  isApiError,
  type UCSClaimDefinition,
  type UCSClaimMaterializationResponse,
  type UCSClaimResponse,
  type UCSClaimType,
  type UCSRequirementStatus,
} from "@/lib/api";

import ClaimOperationsPageShell, {
  Badge,
  ChapterAvailability,
  Metric,
  MiniTag,
  Panel,
} from "@/components/claim-operations/ClaimOperationsShell";
import {
  V2AnalyticalVisualization,
  V2AnalyticalVisualizationGallery,
  type V2AnalyticalOutput,
} from "@/components/claim-operations/V2AnalyticalVisualizations";
import PublicVerificationLaunchButton from "@/components/claim-operations/PublicVerificationLaunchButton";
import {
  FindingRecordCard,
  PublicDisclosurePanel,
  RelationshipEdgeCard,
  RevalidationPanel,
  TrustContributionPanel,
} from "../../../../../components/claim-operations/ClaimIntelligencePrimitives";

type LoadState =
  | "loading"
  | "ready"
  | "not_found"
  | "error";

const UI_SYSTEM_VERSION = "2.0";


type ClaimDefinitionAuthoringContract = {
  institutional_question?: unknown;
};

function getAuthoringContractQuestion(
  definition: UCSClaimDefinition,
): string | null {
  const contract = (
    definition as UCSClaimDefinition & {
      authoring_contract?: ClaimDefinitionAuthoringContract | null;
    }
  ).authoring_contract;

  const value =
    contract && typeof contract.institutional_question === "string"
      ? contract.institutional_question.trim()
      : "";

  return value || null;
}

function displayClaimInstitutionalQuestion(
  definition: UCSClaimDefinition,
): string {
  // Plane A institutional question is canonical and must never fall back to
  // the workspace-authored claim-specific question. The authored question is
  // preserved separately and rendered as interpretation context.
  return (
    String(definition.institutional_question ?? "").trim() ||
    "Question not supplied"
  );
}

const EVIDENCE_CONTRACT_ORIGINS = new Set([
  "ACQUISITION",
  "REGISTRY_DERIVED",
]);

const DOWNSTREAM_DEPENDENCY_ORIGINS = new Set([
  "CROSS_PILLAR",
  "SUBSYSTEM_DERIVED",
]);

const SEMANTIC_REGISTRY_CLASSES: Record<string, readonly string[]> = {
  terminal: ["TERMINAL"],
  user: ["USER"],
  broker: ["BROKER"],
  server: ["SERVER"],
  gateway: ["GATEWAY"],
  session: ["SESSION"],
  authentication: ["AUTHENTICATION"],
  endpoint: ["ENDPOINT"],
  connection: ["CONNECTION"],
  instrument: ["INSTRUMENT"],
  trade: ["TRADE"],
  order: ["ORDER"],
  execution: ["EXECUTION", "DEAL"],
  position: ["POSITION"],
  account: ["ACCOUNT"],
  balance: ["BALANCE"],
  equity: ["EQUITY"],
  margin: ["MARGIN"],
  buying_power: ["BUYING_POWER"],
  symbol: ["SYMBOL"],
  price: ["PRICE"],
  quote: ["QUOTE"],
  market_data: ["MARKET_DATA"],
  history: ["HISTORY"],
  activity: ["ACTIVITY"],
  review: ["REVIEW"],
  reviews: ["REVIEW"],
  reference: ["REFERENCE"],
  references: ["REFERENCE"],
  counterparty: ["COUNTERPARTY_RECORD"],
  counterparty_record: ["COUNTERPARTY_RECORD"],
  counterparty_records: ["COUNTERPARTY_RECORD"],
  external_validation: ["EXTERNAL_VALIDATION"],
  external_validations: ["EXTERNAL_VALIDATION"],
  cash_balance: ["CASH_BALANCE"],
  cash_transfer: ["DEPOSIT", "WITHDRAWAL"],
  funding_event: ["DEPOSIT", "WITHDRAWAL"],
  settlement_instruction: ["SETTLEMENT_INSTRUCTION"],
  settlement_confirmation: ["SETTLEMENT_CONFIRMATION"],
  custody_holding: ["CUSTODY_HOLDING"],
  corporate_action: ["DIVIDEND_INCOME"],
  bank_statement: ["BANK_STATEMENT"],
  collateral: ["COLLATERAL"],
  payment: ["PAYMENT"],
  trade_cost: ["FEE_COMMISSION"],
  balance_adjustment: ["ADJUSTMENT"],
  provider_report: ["CUSTOM · APPROVED REPORT SURFACE"],
};

const TRANSPARENCY_PROFILE_KEYS = new Set([
  "transparency_traceability_profile",
  "transparency_evidence_composition_profile",
  "transparency_audit_source_profile",
]);

const COMPLIANCE_VISUALIZATION_KEYS = new Set([
  "compliance_control_coverage_profile",
  "compliance_evidence_class_profile",
  "compliance_control_graph",
]);

const REPUTATION_PROFILE_KEYS = new Set([
  "reputation_evidence_coverage_profile",
  "reputation_signal_composition_profile",
  "reputation_source_profile",
  "reputation_source_diversity_count",
  "reputation_independent_source_count",
  "reputation_independence_state",
  "reputation_review_requirement_state",
  "reputation_temporal_profile",
  "reputation_relationship_graph",
]);

// Reputation card hierarchy: structured profiles receive two normal-column
// widths so their canonical fields do not collapse into narrow cards; state and
// count outputs remain compact one-column metrics.
const REPUTATION_LARGE_ANALYTICS_KEYS = new Set([
  "reputation_evidence_coverage_profile",
  "reputation_signal_composition_profile",
  "reputation_source_profile",
  "reputation_temporal_profile",
  "external_validation",
]);

const REPUTATION_COMPACT_ANALYTICS_KEYS = new Set([
  "reputation_source_diversity_count",
  "reputation_independent_source_count",
  "reputation_independence_state",
  "reputation_review_requirement_state",
]);

const REPUTATION_PRIMARY_METRIC_KEYS = new Set([
  "review_count",
  "reference_count",
  "external_validation_count",
  "counterparty_score",
]);

const DOWNSTREAM_OWNER_BY_TYPE: Record<string, string> = {
  performance_metrics: "TPS",
  risk_metrics: "DAS",
  verification_result: "TVS",
  verification_artifact: "TVS",
  integrity_scan: "Integrity / Evidence Reasoning",
  evidence_graph: "Evidence Reasoning",
};

function requirementOrigin(
  requirement: NonNullable<
    UCSClaimDefinition["evidence_requirements"]
  >["requirements"][number],
): string {
  return String(requirement.origin ?? "").trim().toUpperCase();
}

function displayableEvidenceRequirements(
  requirements: NonNullable<
    UCSClaimDefinition["evidence_requirements"]
  >["requirements"],
) {
  return requirements.filter((item) =>
    EVIDENCE_CONTRACT_ORIGINS.has(requirementOrigin(item)),
  );
}

function downstreamDependencyRequirements(
  requirements: NonNullable<
    UCSClaimDefinition["evidence_requirements"]
  >["requirements"],
) {
  return requirements.filter((item) =>
    DOWNSTREAM_DEPENDENCY_ORIGINS.has(requirementOrigin(item)),
  );
}

function displayableEvidenceRecords<T extends { evidence_type: string }>(
  records: readonly T[],
): T[] {
  // Subsystem analytics such as TPS/DAS outputs are downstream state, not raw
  // Registry evidence inventory. Keep actual evidence/claim projections visible.
  return records.filter(
    (item) =>
      !["PERFORMANCE_METRICS", "RISK_METRICS"].includes(
        canonicalEvidenceType(item.evidence_type),
      ),
  );
}

function registrySourcesForRequirement(
  requirement: NonNullable<
    UCSClaimDefinition["evidence_requirements"]
  >["requirements"][number],
): readonly string[] {
  const semantic = String(requirement.evidence_type ?? "")
    .trim()
    .toLowerCase();

  const mapped = SEMANTIC_REGISTRY_CLASSES[semantic];
  if (mapped?.length) {
    return mapped;
  }

  const origin = requirementOrigin(requirement);

  if (origin === "CROSS_PILLAR") {
    return ["CANONICAL CLAIM STATE"];
  }

  if (origin === "SUBSYSTEM_DERIVED") {
    return [
      DOWNSTREAM_OWNER_BY_TYPE[semantic] ??
        "DOWNSTREAM SUBSYSTEM OUTPUT",
    ];
  }

  // AUDIT_EVENT has a dedicated Transparency source surface even though the
  // canonical evidence origin is REGISTRY_DERIVED at the Plane B projection
  // boundary. Keep the UI explicit about the actual audit producer.
  if (semantic === "audit_event") {
    return ["SOURCE AUDIT EVENT"];
  }

  if (origin === "REGISTRY_DERIVED") {
    return ["REGISTRY-DERIVED RECORD"];
  }

  return ["REGISTERED SOURCE RECORD"];
}

function requirementPolicyLabels(
  requirement: NonNullable<
    UCSClaimDefinition["evidence_requirements"]
  >["requirements"][number],
): string[] {
  const labels: string[] = [];

  if (requirement.conditional_required) {
    labels.push("Conditional");
  }

  if (
    Number(requirement.min_independent_sources ?? 0) > 0
  ) {
    labels.push(
      `≥${requirement.min_independent_sources} independent source${
        requirement.min_independent_sources === 1 ? "" : "s"
      }`,
    );
  }

  if (requirement.freshness_required) {
    labels.push("Freshness");
  }

  if (requirement.reconciliation_required) {
    labels.push("Reconciliation");
  }

  if (
    String(requirement.authority ?? "").toUpperCase() !==
    "NOT_REQUIRED"
  ) {
    labels.push(
      `Authority: ${displayValue(requirement.authority)}`,
    );
  }

  if (requirement.coverage_required === false) {
    labels.push("Coverage optional");
  }

  return labels;
}

function displayInstitutionalSystemValue(value: unknown): string {
  return displayValue(value == null ? "" : value)
    .replace(/\bEVIDENCE\s+REGISTRY\s+V2\b/gi, "EVIDENCE REGISTRY")
    .replace(/\bV2\s+SCORE\s+READY\b/gi, "SCORE READY")
    .replace(/\b(TVS|TPS|UCS|DAS|CNS)(?:[_ -]?V2)\b/gi, "$1")
    .replace(/\b(TVS)2[-_]/gi, "$1-")
    .replace(/\bUCS-V2-(\d+)\b/gi, "UCS-$1")
    .replace(/\bV[12]\b/gi, "")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function claimTypeLabel(value: UCSClaimType | string | null | undefined): string {
  return displayValue(value ?? "").replace(/_/g, " ");
}


type V2ContextRecord = Record<string, unknown>;

function readV2ContextRecord(
  source: unknown,
  ...keys: string[]
): V2ContextRecord | null {
  if (!isRecord(source)) return null;

  for (const key of keys) {
    const value = source[key];
    if (isRecord(value)) return value;
  }

  return null;
}

function readV2String(
  source: V2ContextRecord | null | undefined,
  ...keys: string[]
): string | null {
  if (!source) return null;

  for (const key of keys) {
    const value = source[key];

    if (typeof value === "string" && value.trim()) {
      return value.trim();
    }

    if (typeof value === "number" || typeof value === "boolean") {
      return String(value);
    }
  }

  return null;
}

function readV2Number(
  source: V2ContextRecord | null | undefined,
  ...keys: string[]
): number | null {
  if (!source) return null;

  for (const key of keys) {
    const value = source[key];

    if (typeof value === "number" && Number.isFinite(value)) {
      return value;
    }

    if (typeof value === "string" && value.trim()) {
      const parsed = Number(value);
      if (Number.isFinite(parsed)) return parsed;
    }
  }

  return null;
}

function readV2Boolean(
  source: V2ContextRecord | null | undefined,
  ...keys: string[]
): boolean | null {
  if (!source) return null;

  for (const key of keys) {
    const value = source[key];

    if (typeof value === "boolean") return value;

    if (typeof value === "string") {
      const normalized = value.trim().toLowerCase();

      if (normalized === "true" || normalized === "yes") {
        return true;
      }

      if (normalized === "false" || normalized === "no") {
        return false;
      }
    }
  }

  return null;
}

function readV2StringList(
  source: V2ContextRecord | null | undefined,
  ...keys: string[]
): string[] {
  if (!source) return [];

  for (const key of keys) {
    const value = source[key];

    if (Array.isArray(value)) {
      return value
        .filter(
          (item): item is string =>
            typeof item === "string" && item.trim().length > 0,
        )
        .map((item) => item.trim());
    }
  }

  return [];
}

function V2ContextBadge({
  value,
  tone = "neutral",
}: {
  value: string;
  tone?: "neutral" | "info" | "success" | "warning";
}) {
  return <Badge value={displayInstitutionalSystemValue(value)} tone={tone} />;
}


function buildTrustIntelligenceEliteVisualizationOutputs(
  value: Record<string, unknown> | null,
  analytics: UCSClaimResponse["state"]["analytics"] | undefined,
): V2AnalyticalOutput[] {
  if (!value) return [];

  const elite = isRecord(value.elite_analytics)
    ? value.elite_analytics
    : analytics?.domain_output_metadata &&
        isRecord(analytics.domain_output_metadata["trust_intelligence_elite"])
      ? analytics.domain_output_metadata["trust_intelligence_elite"] as Record<string, unknown>
      : value;

  const pillars = Array.isArray(elite.pillars)
    ? elite.pillars.filter(isRecord)
    : Array.isArray(value.pillars)
      ? value.pillars.filter(isRecord)
      : [];

  const categoryOutput = (
    record: unknown,
    key: string,
    label: string,
  ): V2AnalyticalOutput | null => {
    if (!isRecord(record)) return null;
    const entries = Object.entries(record)
      .map(([itemLabel, rawValue]) => ({
        label: itemLabel,
        value:
          typeof rawValue === "number" && Number.isFinite(rawValue)
            ? rawValue
            : Number(rawValue),
      }))
      .filter((item) => Number.isFinite(item.value));

    if (!entries.length) return null;

    return {
      key,
      label,
      value: entries,
      source_system: "TRUST_INTELLIGENCE",
      domain: "TRUST_INTELLIGENCE",
      visualization: {
        kind: "CATEGORY_VALUE",
        label_field: "label",
        value_field: "value",
        unit: "COUNT",
        display_unit: "count",
      },
    };
  };

  const countByField = (
    source: Array<Record<string, unknown>>,
    field: string,
  ): Record<string, number> => {
    const result: Record<string, number> = {};
    source.forEach((item) => {
      const key = String(item[field] ?? "UNKNOWN").trim().toUpperCase() || "UNKNOWN";
      result[key] = (result[key] ?? 0) + 1;
    });
    return result;
  };

  const outputs: V2AnalyticalOutput[] = [];

  const summary = isRecord(elite.summary) ? elite.summary : null;
  const pillarStateProfile = summary
    ? {
        CURRENT: Number(summary.current_pillars ?? 0) || 0,
        STALE: Number(summary.stale_pillars ?? 0) || 0,
        MISSING: Number(summary.missing_pillars ?? 0) || 0,
      }
    : countByField(pillars, "snapshot_state");

  const pushCategory = (record: unknown, key: string, label: string) => {
    const output = categoryOutput(record, key, label);
    if (output) outputs.push(output);
  };

  pushCategory(
    pillarStateProfile,
    "trust_intelligence_pillar_state_profile",
    "Pillar state profile",
  );
  pushCategory(
    countByField(pillars, "snapshot_state"),
    "trust_intelligence_snapshot_state_distribution",
    "Snapshot freshness distribution",
  );
  pushCategory(
    elite.verification_band_distribution,
    "trust_intelligence_verification_distribution",
    "Verification band distribution",
  );
  pushCategory(
    elite.verification_state_distribution,
    "trust_intelligence_verification_state_distribution",
    "Verification state distribution",
  );
  pushCategory(
    elite.dependency_health_distribution,
    "trust_intelligence_dependency_health_profile",
    "Dependency health profile",
  );
  pushCategory(
    elite.revalidation_scope,
    "trust_intelligence_revalidation_scope_profile",
    "Revalidation scope profile",
  );
  pushCategory(
    elite.lifecycle_distribution,
    "trust_intelligence_lifecycle_distribution",
    "Lifecycle distribution",
  );

  if (pillars.length) {
    pushCategory(
      {
        MATERIALIZED: pillars.filter((item) => item.analytics_materialized === true).length,
        UNAVAILABLE: pillars.filter((item) => item.analytics_materialized !== true).length,
      },
      "trust_intelligence_analytics_materialization_profile",
      "Analytics materialization profile",
    );
  }

  const dependencyGraph =
    isRecord(elite.dependency_graph)
      ? elite.dependency_graph
      : isRecord(value.dependency_graph)
        ? value.dependency_graph
        : null;

  if (dependencyGraph && Array.isArray(dependencyGraph.edges) && dependencyGraph.edges.length) {
    outputs.push({
      key: "trust_intelligence_dependency_graph",
      label: "Trust Intelligence dependency graph",
      value: dependencyGraph,
      source_system: "TRUST_INTELLIGENCE",
      domain: "TRUST_INTELLIGENCE",
      visualization: { kind: "RELATIONSHIP_GRAPH" },
    });
  }

  const revalidationGraph =
    isRecord(elite.revalidation_graph)
      ? elite.revalidation_graph
      : isRecord(value.revalidation_graph)
        ? value.revalidation_graph
        : null;

  if (revalidationGraph && Array.isArray(revalidationGraph.edges) && revalidationGraph.edges.length) {
    outputs.push({
      key: "trust_intelligence_revalidation_graph",
      label: "Trust Intelligence revalidation graph",
      value: revalidationGraph,
      source_system: "TRUST_INTELLIGENCE",
      domain: "TRUST_INTELLIGENCE",
      visualization: { kind: "RELATIONSHIP_GRAPH" },
    });
  }

  const trustStateTimeline =
    Array.isArray(elite.trust_state_timeline)
      ? elite.trust_state_timeline
      : Array.isArray(value.trust_state_timeline)
        ? value.trust_state_timeline
        : [];

  const currentTrustStateTimeline =
    Array.isArray(elite.current_trust_state_timeline)
      ? elite.current_trust_state_timeline
      : Array.isArray(value.current_trust_state_timeline)
        ? value.current_trust_state_timeline
        : [];
  const historicalTrustStateTimeline =
    Array.isArray(elite.historical_trust_state_timeline)
      ? elite.historical_trust_state_timeline
      : Array.isArray(value.historical_trust_state_timeline)
        ? value.historical_trust_state_timeline
        : [];
  const trustTrendTimeline =
    Array.isArray(elite.trust_trend_timeline)
      ? elite.trust_trend_timeline
      : Array.isArray(value.trust_trend_timeline)
        ? value.trust_trend_timeline
        : [];

  const pushStateTimeline = (
    key: string,
    label: string,
    points: unknown[],
  ) => {
    if (!points.length) return;
    outputs.push({
      key,
      label,
      value: points,
      source_system: "TRUST_INTELLIGENCE",
      domain: "TRUST_INTELLIGENCE",
      visualization: {
        kind: "STATE_TIMELINE",
        x_field: "timestamp",
        value_field: "state",
      },
    });
  };

  pushStateTimeline(
    "trust_intelligence_current_trust_state_timeline",
    "Current trust state",
    currentTrustStateTimeline,
  );
  outputs.push({
    key: "trust_intelligence_historical_trust_state_timeline",
    label: "Historical trust state",
    value: historicalTrustStateTimeline,
    source_system: "TRUST_INTELLIGENCE",
    domain: "TRUST_INTELLIGENCE",
    visualization: {
      kind: "STATE_TIMELINE",
      x_field: "timestamp",
      value_field: "state",
    },
  });
  pushStateTimeline(
    "trust_intelligence_trust_trend_timeline",
    "Trust trend",
    trustTrendTimeline,
  );

  if (trustStateTimeline.length >= 2) {
    outputs.push({
      key: "trust_intelligence_trust_state_timeline",
      label: "Trust state timeline",
      value: trustStateTimeline,
      source_system: "TRUST_INTELLIGENCE",
      domain: "TRUST_INTELLIGENCE",
      visualization: {
        kind: "STATE_TIMELINE",
        x_field: "timestamp",
        value_field: "state",
      },
    });
  }

  return outputs;
}

export default function InternalClaimViewPage() {
  const params = useParams<{
    workspaceId: string;
    id: string;
  }>();
  const searchParams = useSearchParams();

  const workspaceId = Number(params.workspaceId);
  const claimId = Number(params.id);

  const requestedType = normalizeClaimType(searchParams.get("claim_type"));
  const requestedVersion = parseOptionalPositiveInt(
    searchParams.get("version_number"),
  );

  const [response, setResponse] = useState<UCSClaimResponse | null>(null);
  const [loadState, setLoadState] = useState<LoadState>("loading");
  const [errorMessage, setErrorMessage] = useState("");
  const [materializing, setMaterializing] = useState(false);
  const [materializationError, setMaterializationError] = useState("");
  const [materializationProgress, setMaterializationProgress] =
    useState<UCSClaimMaterializationResponse | null>(null);
  const [planeBLoading, setPlaneBLoading] = useState(false);
  const [planeBError, setPlaneBError] = useState("");
  const router = useRouter();

  const loadClaim = useCallback(async () => {
    if (
      !Number.isInteger(workspaceId) ||
      workspaceId < 1 ||
      !Number.isInteger(claimId) ||
      claimId < 1
    ) {
      setLoadState("error");
      setErrorMessage("Invalid workspace or claim identifier.");
      return;
    }

    setLoadState("loading");
    setErrorMessage("");
    setPlaneBLoading(false);
    setPlaneBError("");

    try {
      // Plane A is the fast canonical definition. Show it immediately.
      const planeA = await api.getUcsV2Claim(
        workspaceId,
        claimId,
        requestedType ?? undefined,
        requestedVersion,
        false,
      );

      setResponse(planeA);
      setLoadState("ready");

      // Plane B is hydrated independently. A slow snapshot database read
      // must never blank the already-rendered claim definition.
      setPlaneBLoading(true);
      try {
        const full = await api.getUcsV2Claim(
          workspaceId,
          claimId,
          requestedType ?? undefined,
          requestedVersion,
          true,
        );
        setResponse(full);
        setPlaneBError("");
      } catch (error) {
        setPlaneBError(
          error instanceof Error
            ? error.message
            : String(error),
        );
      } finally {
        setPlaneBLoading(false);
      }
    } catch (error) {
      const message =
        error instanceof Error ? error.message : String(error);

      if (
        isApiError(error) &&
        error.status === 404 &&
        (message.includes("Claim not found") ||
          message.includes("Canonical claim is unavailable"))
      ) {
        setResponse(null);
        setLoadState("not_found");
        setErrorMessage(message);
        return;
      }

      setResponse(null);
      setLoadState("error");
      setErrorMessage(
        message === "Failed to fetch"
          ? `Unable to reach the canonical UCS claim endpoint for claim ${claimId}. Check the backend request log for GET /api/workspaces/${workspaceId}/claims/${claimId}/ucs?include_state=false.`
          : message,
      );
    }
  }, [workspaceId, claimId, requestedType, requestedVersion]);

  // Refresh after a server-side action without doing a full browser reload.
  // Plane A updates immediately; the potentially slow Plane B hydration stays
  // visible as a localized loading state instead of replacing the whole page.
  const refreshAfterAction = useCallback(async () => {
    setPlaneBError("");
    setPlaneBLoading(true);

    try {
      const planeA = await api.getUcsV2Claim(
        workspaceId,
        claimId,
        requestedType ?? undefined,
        requestedVersion,
        false,
      );

      setResponse(planeA);
      setLoadState("ready");

      const full = await api.getUcsV2Claim(
        workspaceId,
        claimId,
        requestedType ?? undefined,
        requestedVersion,
        true,
      );

      setResponse(full);
    } catch (error) {
      setPlaneBError(
        error instanceof Error
          ? error.message
          : String(error),
      );
    } finally {
      setPlaneBLoading(false);
    }
  }, [workspaceId, claimId, requestedType, requestedVersion]);


  const materializeClaim = useCallback(async () => {
    if (
      !Number.isInteger(workspaceId) ||
      workspaceId < 1 ||
      !Number.isInteger(claimId) ||
      claimId < 1
    ) {
      setMaterializationError(
        "The canonical claim identifiers are required before materialization.",
      );
      return;
    }

    setMaterializing(true);
    setMaterializationError("");

    const canonicalClaimType =
      response?.claim?.claim_type ??
      response?.definition?.claim_type ??
      requestedType;

    if (!canonicalClaimType) {
      setMaterializing(false);
      setMaterializationError(
        "The canonical persisted claim type is unavailable.",
      );
      return;
    }

    const canonicalVersion =
      response?.claim?.version_number ?? requestedVersion ?? 1;

    try {
      const queued = await api.materializeUcsV2Claim(
        workspaceId,
        claimId,
        canonicalClaimType,
        canonicalVersion,
        true,
      );

      setMaterializationProgress(queued);

      const operationId = queued.operation_id;
      let snapshotRefreshed = false;
      if (!operationId) {
        throw new Error(
          "Materialization was accepted but no operation identifier was returned.",
        );
      }

      while (true) {
        const status = await api.getUcsV2MaterializationStatus(
          workspaceId,
          claimId,
          operationId,
          canonicalVersion,
        );

        setMaterializationProgress(status);

        const normalizedStatus = String(status.status ?? "").toUpperCase();

        const phase = String(status.stage ?? "").toLowerCase();
        const snapshotReady =
          status.progress_percent != null &&
          Number(status.progress_percent) >= 96 &&
          (phase.includes("snapshot") || phase.includes("temporal trust"));

        if (snapshotReady && !snapshotRefreshed) {
          snapshotRefreshed = true;
          await refreshAfterAction();
        }

        if (normalizedStatus === "COMPLETED" || normalizedStatus === "COMPLETED_WITH_WARNINGS") {
          if (!snapshotRefreshed) {
            await refreshAfterAction();
          }
          setMaterializationProgress(null);
          break;
        }

        if (normalizedStatus === "FAILED") {
          throw new Error(
            status.error ??
              status.message ??
              "Materialization failed before the new institutional snapshot was persisted.",
          );
        }

        await new Promise((resolve) => setTimeout(resolve, 250));
      }
    } catch (error) {
      const message =
        error instanceof Error ? error.message : String(error);
      setMaterializationError(message);
      setMaterializationProgress((current) =>
        current
          ? {
              ...current,
              status: "FAILED",
              stage: "Materialization failed",
              message,
            }
          : null,
      );
    } finally {
      setMaterializing(false);
    }
  }, [
    workspaceId,
    claimId,
    requestedType,
    requestedVersion,
    response,
    refreshAfterAction,
  ]);

  useEffect(() => {
    void loadClaim();
  }, [loadClaim]);

  const claim = response?.claim ?? null;
  const definition = response?.definition ?? null;
  const state = response?.state ?? null;
  const composition = response?.composition ?? null;

  const materialized = Boolean(
    response?.metadata.snapshot_available && response?.state.materialized !== false,
  );

  const evidence = state?.evidence;
  const performance = state?.performance;
  const analytics = state?.analytics;
  const verification = state?.verification;
  const evidenceCapabilities = readCapabilityRecords(evidence);

  const definitionReadiness = useMemo(() => {
    if (!definition) {
      return {
        identity: "PENDING",
        requirements: "PENDING",
        authority: "PENDING",
        scope: "PENDING",
        verification: "PENDING",
        reliance: "PENDING",
      };
    }

    return {
      identity: definition.identity.claim_id ? "DEFINED" : "PENDING",
      requirements: (() => {
        const rawRequirements = definition.evidence_requirements?.requirements ?? [];

        return rawRequirements.length
          ? `${rawRequirements.length} REQUIREMENTS`
          : "DEFINED";
      })(),
      authority: definition.authority_model ? "DEFINED" : "NOT DEFINED",
      scope:
        definition.scope?.resolution_status &&
        definition.scope.resolution_status !== "UNSET"
          ? displayValue(definition.scope.resolution_status)
          : "DEFINED",
      verification: definition.verification_method?.engine
        ? displayInstitutionalSystemValue(definition.verification_method.engine)
        : "DEFINED",
      reliance: displayValue(
        definition.consumers?.reliance_class ?? "DEFINED",
      ),
    };
  }, [definition]);

  return (
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="library"
      eyebrow="Institutional Claim Governance"
      title={
        definition?.name ??
        claim?.name ??
        `Claim #${definition?.identity?.claim_number ?? claim?.claim_number ?? claimId}`
      }
      description="Internal Claim View is split into two information planes. Plane A is the persisted Universal Claim Specification and exists immediately after draft creation. Plane B is the materialized institutional state from Evidence Registry, TPS, TVS, DAS, Trust Intelligence and governed downstream systems."
    >
      {loadState === "loading" ? (
        <LoadingState />
      ) : null}

      {loadState === "not_found" ? (
        <ErrorState
          title="Claim Not Found"
          message={
            errorMessage ||
            "The requested canonical claim does not exist in this workspace."
          }
          workspaceId={workspaceId}
        />
      ) : null}

      {loadState === "error" ? (
        <ErrorState
          title="Unable to Load Claim"
          message={
            errorMessage || "The canonical claim could not be loaded."
          }
          workspaceId={workspaceId}
          onRetry={() => void loadClaim()}
        />
      ) : null}

      {loadState === "ready" && definition && claim && response ? (
        <div className="space-y-8">
          <ClaimHero
            definition={definition}
            claim={claim}
            workspaceId={workspaceId}
            materialized={materialized}
            materializing={materializing}
            planeBLoading={planeBLoading}
            materializationError={materializationError}
            materializationProgress={materializationProgress}
            onMaterialize={() => void materializeClaim()}
            onEdit={() => router.push(`/workspace/${workspaceId}/claim-operations/builder?edit_claim_id=${claim.id}`)}
            onLifecycleComplete={refreshAfterAction}
            verification={verification}
          />

          {materializationProgress ? (
            <MaterializationProgressPanel
              progress={materializationProgress}
              materialized={materialized}
              operationLabel="Materialization"
            />
          ) : null}

          <PlaneSummary
            claimType={definition.claim_type}
            definitionReadiness={definitionReadiness}
            state={state}
            materialized={materialized}
            evidence={evidence}
            verification={verification}
            performance={performance}
            analytics={analytics}
          />

          <PlaneASection
            definition={definition}
            claim={claim}
            evidence={evidence}
            evidenceCapabilities={evidenceCapabilities}
            state={state}
            performance={performance}
          />

          <PlaneBSection
            state={state}
            materialized={materialized}
            evidence={evidence}
            performance={performance}
            verification={verification}
            composition={composition}
            definition={definition}
            workspaceId={workspaceId}
            claimId={claim.id}
            claimType={claim.claim_type}
            versionNumber={claim.version_number}
            planeBLoading={planeBLoading}
            planeBError={planeBError}
          />
        </div>
      ) : null}
    </ClaimOperationsPageShell>
  );
}

function MaterializationProgressPanel({
  progress,
  materialized,
  operationLabel = "Materialization",
}: {
  progress: UCSClaimMaterializationResponse | import("@/lib/api").UCSClaimLifecycleProgressResponse;
  materialized: boolean;
  operationLabel?: string;
}) {
  const percent = Math.max(
    0,
    Math.min(100, Number(progress.progress_percent ?? 0)),
  );
  const status = String(progress.status ?? "RUNNING").toUpperCase();
  const failed = status === "FAILED";
  const completed = status === "COMPLETED" || status === "COMPLETED_WITH_WARNINGS";
  const warningCompletion = status === "COMPLETED_WITH_WARNINGS";

  const panelClass = failed
    ? "border-rose-200 bg-rose-50 text-rose-950"
    : completed
      ? "border-emerald-200 bg-emerald-50 text-emerald-950"
      : "border-blue-200 bg-blue-50 text-blue-950";

  return (
    <section className={`rounded-2xl border p-4 shadow-sm ${panelClass}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[11px] font-semibold uppercase tracking-[0.18em]">
            {failed
              ? `${operationLabel} failed`
              : completed
                ? warningCompletion
                  ? `${operationLabel} completed with warning`
                  : `${operationLabel} complete`
                : `Updating institutional state · ${operationLabel}`}
          </div>
          <h3 className="mt-1.5 text-base font-semibold break-words">
            {progress.stage ?? "Preparing institutional materialization"}
          </h3>
          <p className="mt-1 text-xs leading-5 opacity-80 break-words">
            {progress.message ??
              "The existing completed state remains visible until the new canonical snapshot is ready."}
          </p>
        </div>

        <div className="shrink-0 text-right">
          <div className="text-2xl font-semibold tabular-nums">
            {Math.round(percent)}%
          </div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] opacity-70">
            Stage {progress.stage_index ?? 0} of {progress.stage_count ?? 12}
          </div>
        </div>
      </div>

      <div className="mt-3 h-2 overflow-hidden rounded-full bg-white/70">
        <div
          className="h-full rounded-full bg-current transition-[width] duration-500 ease-out"
          style={{ width: `${percent}%` }}
        />
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs">
        <span>
          {materialized
            ? "The last completed institutional snapshot remains visible during this update."
            : "Plane B is being created for this claim version."}
        </span>
        {!failed ? (
          <span className="font-semibold">
            All sections refresh together after the canonical snapshot reaches 100%.
          </span>
        ) : null}
      </div>
    </section>
  );
}

function ClaimHero({
  definition,
  claim,
  workspaceId,
  materialized,
  materializing,
  materializationProgress,
  planeBLoading,
  materializationError,
  onMaterialize,
  onEdit,
  onLifecycleComplete,
  verification,
}: {
  definition: UCSClaimDefinition;
  claim: UCSClaimResponse["claim"];
  workspaceId: number;
  materialized: boolean;
  materializing: boolean;
  materializationProgress: UCSClaimMaterializationResponse | null;
  planeBLoading: boolean;
  materializationError: string;
  onMaterialize: () => void;
  onEdit: () => void;
  onLifecycleComplete: () => Promise<void>;
  verification: UCSClaimResponse["state"]["verification"] | undefined;
}) {
  return (
    <section className="rounded-3xl border border-slate-300 bg-white p-7 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-6">
        <div className="max-w-4xl">
          <div className="text-xs font-semibold uppercase tracking-[0.2em] text-slate-500">
            Canonical Internal Claim Record
          </div>
          <h2 className="mt-3 text-3xl font-semibold tracking-tight text-slate-950">
            {definition.name}
          </h2>
          <p className="mt-3 text-sm leading-7 text-slate-600">
            {displayClaimInstitutionalQuestion(definition)}
          </p>

          <div className="mt-4 flex flex-wrap gap-2">
            <Badge value={displayValue(definition.claim_type)} tone="info" />
            <Badge
              value={displayValue(claim.lifecycle)}
              tone={lifecycleTone(claim.lifecycle)}
            />
            <Badge
              value={displayValue(claim.visibility)}
              tone={claim.visibility === "PUBLIC" ? "success" : "neutral"}
            />
            <Badge
              value={materialized ? "STATE MATERIALIZED" : "DEFINITION AVAILABLE"}
              tone={materialized ? "success" : "warning"}
            />
          </div>
        </div>

        <div className="min-w-[180px] text-right">
          <div className="text-xs uppercase tracking-[0.16em] text-slate-600">
            Claim Number
          </div>
          <div className="mt-1 text-3xl font-semibold text-slate-950">
            {definition.identity.claim_number ??
              claim.claim_number ??
              "Not available"}
          </div>
          <div className="mt-1 text-xs text-slate-600">
            Workspace #{workspaceId} · System {UI_SYSTEM_VERSION}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            Internal Claim ID: {definition.identity.claim_id ?? claim.id ?? "Not available"}
          </div>
        </div>
      </div>

      <div className="mt-6 grid gap-4 md:grid-cols-4">
        <HeroFact
          label="Trust Pillar"
          value={`${definition.pillar_number} · ${claimTypeLabel(definition.claim_type)}`}
        />
        <HeroFact
          label="Trust Layer"
          value={definition.layer}
        />
        <HeroFact
          label="Verification Method"
          value={displayInstitutionalSystemValue(definition.verification_method?.engine ?? "Not defined")}
        />
        <HeroFact
          label="Evidence Universe"
          value={scopePeriod(definition.scope)}
        />
      </div>

      <div className="mt-6 rounded-2xl border border-slate-300 bg-slate-100 p-4 shadow-sm">
        <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-600">Lifecycle control</div>
        <LifecycleController
          claim={claim}
          definition={definition}
          workspaceId={workspaceId}
          materialized={materialized}
          onEdit={onEdit}
          onCompleted={onLifecycleComplete}
        />
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Link href={`/workspace/${workspaceId}/claim-operations/evidence-review?claim_id=${claim.id}&claim_type=${encodeURIComponent(claim.claim_type)}&version_number=${claim.version_number}`} className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800">Open Evidence Review</Link>
          <Link href={`/workspace/${workspaceId}/claim-operations/governance?claim_id=${claim.id}&claim_type=${encodeURIComponent(claim.claim_type)}&version_number=${claim.version_number}`} className="rounded-xl border border-indigo-300 bg-indigo-50 px-4 py-2.5 text-sm font-semibold text-indigo-900 hover:bg-indigo-100">Governance</Link>
          <button
            type="button"
            onClick={onMaterialize}
            disabled={materializing}
            className="rounded-xl border border-slate-950 bg-white px-4 py-2.5 text-sm font-semibold text-slate-950 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {materializing
              ? `Updating · ${Math.round(Number(materializationProgress?.progress_percent ?? 0))}%`
              : materialized
                ? "Refresh Evidence"
                : "Materialize Evidence"}
          </button>
          
          <Link href={`/workspace/${workspaceId}/claim-operations/library`} className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-100">Claim Library</Link>
          {verification?.certificate_id ? (
            claim.lifecycle === "LOCKED" ? (
              <PublicVerificationLaunchButton
                certificateId={String(verification.certificate_id)}
                variant="toolbar"
              />
            ) : (
              <button
                type="button"
                disabled
                title="Public verification becomes available after the claim is locked."
                className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-500 disabled:cursor-not-allowed"
              >
                Public Verification
                <span className="ml-2 text-[10px] font-medium uppercase tracking-[0.1em]">
                  Available after Lock
                </span>
              </button>
            )
          ) : null}
        </div>
        {claim.lifecycle === "LOCKED" ? (
          <LockedCertificateCard
            certificateId={verification?.certificate_id ?? null}
          />
        ) : null}

        {claim.lifecycle === "LOCKED" ? (
          <div className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm font-semibold text-emerald-900">LOCKED · TERMINAL</div>
        ) : null}
      </div>


      {materializationError ? (
        <div className="mt-4 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm leading-6 text-rose-900">
          <div className="font-semibold">Materialization failed</div>
          <div className="mt-1">{materializationError}</div>
        </div>
      ) : null}
    </section>
  );
}

function LockedCertificateCard({
  certificateId,
}: {
  certificateId: string | null | undefined;
}) {
  return (
    <section className="mt-4 overflow-hidden rounded-3xl border border-emerald-200 bg-gradient-to-br from-emerald-50 via-white to-slate-50 shadow-sm">
      <div className="border-b border-emerald-100 bg-emerald-950 px-5 py-4 text-white">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-emerald-300">
              TVS · Verification Certificate
            </div>
            <div className="mt-1 text-lg font-semibold">Locked verification artifact</div>
          </div>
          <Badge value={certificateId ? "CERTIFICATE ISSUED" : "CERTIFICATE NOT EXPOSED"} tone={certificateId ? "success" : "warning"} />
        </div>
      </div>
      <div className="grid gap-4 p-5 md:grid-cols-[1fr_auto] md:items-center">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">Certificate ID</div>
          <div className="mt-2 break-all text-base font-semibold text-slate-950">
            {certificateId ?? "Not available in the canonical TVS state."}
          </div>
          <div className="mt-2 text-xs leading-5 text-slate-600">
            This artifact identifies the TVS verification result for this locked claim. It is not a TPS performance value and not a universal TTL trust score.
          </div>
        </div>
        {certificateId ? (
          <PublicVerificationLaunchButton
            certificateId={certificateId}
            variant="certificate"
          />
        ) : null}
      </div>
    </section>
  );
}


function lifecycleActionLabel(action: "verify" | "publish" | "lock"): string {
  return action.charAt(0).toUpperCase() + action.slice(1);
}

function LifecycleController({
  claim,
  definition,
  workspaceId,
  materialized,
  onEdit,
  onCompleted,
}: {
  claim: UCSClaimResponse["claim"];
  definition: UCSClaimDefinition;
  workspaceId: number;
  materialized: boolean;
  onEdit: () => void;
  onCompleted: () => Promise<void>;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [progress, setProgress] =
    useState<import("@/lib/api").UCSClaimLifecycleProgressResponse | null>(null);
  const [error, setError] = useState("");

  const run = useCallback(
    async (action: "verify" | "publish" | "lock") => {
      if (busy !== null) return;

      const canonicalClaimType = claim.claim_type ?? definition.claim_type;
      const canonicalClaimId = claim.id ?? definition.identity.claim_id;
      const canonicalVersion =
        claim.version_number ?? definition.identity.version_number ?? null;

      if (!canonicalClaimType) {
        setError("The canonical persisted claim type is unavailable.");
        return;
      }
      if (canonicalClaimId == null) {
        setError("The canonical claim identifier is unavailable.");
        return;
      }
      if (canonicalVersion == null) {
        setError("The canonical claim version is unavailable.");
        return;
      }

      const localQueued: import("@/lib/api").UCSClaimLifecycleProgressResponse = {
        workspace_id: workspaceId,
        claim_id: canonicalClaimId,
        version_number: canonicalVersion,
        claim_type: canonicalClaimType,
        action,
        status: "QUEUED",
        operation_id: `local-${action}-${Date.now()}`,
        progress_percent: 0,
        stage: "Queued",
        stage_index: 0,
        stage_count: 5,
        message: `${action.replace(/_/g, " ")} request accepted. Contacting the lifecycle controller.`,
      };

      setBusy(action);
      setError("");
      setProgress(localQueued);

      // Yield one browser frame after the local state commit. This makes the
      // operator-visible PROCESSING state paint before the network round trip.
      await new Promise<void>((resolve) => {
        requestAnimationFrame(() => resolve());
      });

      try {
        const queued = await api.startUcsV2Lifecycle(
          workspaceId,
          canonicalClaimId,
          action,
          canonicalClaimType,
          canonicalVersion,
        );

        setProgress({
          ...localQueued,
          ...queued,
          status: String(queued.status ?? "QUEUED").toUpperCase() as
            | "QUEUED"
            | "RUNNING"
            | "COMPLETED"
            | "FAILED",
        });

        const operationId = queued.operation_id;
        if (!operationId) {
          throw new Error(
            "Lifecycle transition was accepted but no operation identifier was returned.",
          );
        }

        while (true) {
          const status = await api.getUcsV2LifecycleStatus(
            workspaceId,
            canonicalClaimId,
            operationId,
            canonicalVersion,
          );

          setProgress(status);

          const normalizedStatus = String(status.status ?? "").toUpperCase();

          if (
            normalizedStatus === "COMPLETED" ||
            normalizedStatus === "COMPLETED_WITH_WARNINGS"
          ) {
            const completed = {
              ...status,
              status:
                normalizedStatus === "COMPLETED_WITH_WARNINGS"
                  ? "COMPLETED_WITH_WARNINGS"
                  : "COMPLETED",
              progress_percent: 100,
              stage_index: 5,
              stage_count: 5,
              stage: status.stage || `${lifecycleActionLabel(action)} complete`,
              message:
                status.message || `${lifecycleActionLabel(action)} lifecycle action completed.`,
            } as import("@/lib/api").UCSClaimLifecycleProgressResponse;

            setProgress(completed);
            setBusy(null);

            // Refresh the large UCS read model only after authoritative
            // lifecycle completion. This cannot delay the button acknowledgement.
            void onCompleted().catch((refreshError) => {
              const message =
                refreshError instanceof Error
                  ? refreshError.message
                  : String(refreshError);
              setError(
                `Lifecycle completed, but the UCS read-model refresh failed: ${message}`,
              );
            });
            return;
          }

          if (normalizedStatus === "FAILED") {
            throw new Error(
              status.error ??
                status.message ??
                "Lifecycle transition failed before completion.",
            );
          }

          await new Promise((resolve) => setTimeout(resolve, 150));
        }
      } catch (actionError) {
        const message =
          actionError instanceof Error
            ? actionError.message
            : String(actionError);

        setError(message);
        setProgress((current) =>
          current
            ? {
                ...current,
                status: "FAILED",
                stage: `${lifecycleActionLabel(action)} failed`,
                message,
              }
            : null,
        );
        setBusy(null);
      }
    },
    [busy, claim, definition, onCompleted, workspaceId],
  );

  const verifyEnabled = claim.lifecycle === "DRAFT";
  const publishEnabled = claim.lifecycle === "VERIFIED";
  const lockEnabled = claim.lifecycle === "PUBLISHED";

  return (
    <>
      <div className="mt-3 grid gap-2 md:grid-cols-4">
        <LifecycleStageButton
          label="Edit Draft"
          enabled={claim.lifecycle === "DRAFT" && claim.mutable && busy === null}
          onClick={onEdit}
          status={
            claim.lifecycle === "DRAFT"
              ? "CURRENT"
              : claim.lifecycle === "LOCKED"
                ? "LOCKED"
                : "COMPLETED"
          }
        />

        <LifecycleButton
          label="Verify"
          action="verify"
          busy={busy}
          onAction={(action) => void run(action)}
          tone="info"
          enabled={verifyEnabled}
          status={verifyEnabled ? "CONTROL AVAILABLE" : "VERIFIED"}
          disabledReason={
            verifyEnabled
              ? undefined
              : "Verification already completed for this claim version."
          }
        />

        <LifecycleButton
          label="Publish"
          action="publish"
          busy={busy}
          onAction={(action) => void run(action)}
          tone="success"
          enabled={publishEnabled}
          status={publishEnabled ? "CONTROL AVAILABLE" : "REQUIRES VERIFIED"}
          disabledReason={
            publishEnabled
              ? undefined
              : "Publication control requires VERIFIED."
          }
        />

        <LifecycleButton
          label="Lock"
          action="lock"
          busy={busy}
          onAction={(action) => void run(action)}
          tone="danger"
          enabled={lockEnabled}
          status={lockEnabled ? "CONTROL AVAILABLE" : "REQUIRES PUBLISHED"}
          disabledReason={
            lockEnabled
              ? undefined
              : "Lock control requires PUBLISHED."
          }
        />
      </div>

      {progress ? (
        <div className="mt-4" aria-live="polite">
          <MaterializationProgressPanel
            progress={progress}
            materialized={materialized}
            operationLabel={`Lifecycle · ${String(progress.action ?? "update").replace(/_/g, " ")}`}
          />
        </div>
      ) : null}

      {error ? <LifecycleFeedback message={error} /> : null}
    </>
  );
}

function LifecycleButton({
  label,
  action,
  busy,
  onAction,
  tone,
  enabled,
  status,
  disabledReason,
}: {
  label: string;
  action: "verify" | "publish" | "lock";
  busy: string | null;
  onAction: (action: "verify" | "publish" | "lock") => void;
  tone: "info" | "success" | "danger";
  enabled: boolean;
  status: string;
  disabledReason?: string;
}) {
  const toneClasses = {
    info: "border-blue-200 bg-blue-50 text-blue-900 hover:bg-blue-100",
    success: "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100",
    danger: "border-rose-200 bg-rose-50 text-rose-800 hover:bg-rose-100",
  } as const;
  return (
    <button
      type="button"
      onClick={() => onAction(action)}
      disabled={!enabled || busy !== null}
      title={enabled ? label : disabledReason}
      className={`w-full rounded-xl border px-4 py-3 text-left text-sm font-semibold transition disabled:cursor-not-allowed disabled:border-slate-300 disabled:bg-white disabled:text-slate-600 disabled:opacity-100 ${enabled ? toneClasses[tone] : ""}`}
    >
      <div>{busy === action ? `${label}…` : label}</div>
      <div className="mt-1 text-[11px] font-medium uppercase tracking-[0.12em] opacity-70">
        {busy === action ? "PROCESSING" : status}
      </div>
    </button>
  );
}

function LifecycleFeedback({ message }: { message: string }) {
  const normalized = message.trim();
  const titleMatch = normalized.match(/^([A-Z][A-Z _·—-]+)(?:\n|\r\n)/);
  const title = titleMatch?.[1]?.trim() || "LIFECYCLE CONTROL — NOT AUTHORIZED";
  const body = titleMatch
    ? normalized.slice(titleMatch[0].length).trim()
    : normalized.replace(/^LIFECYCLE CONTROL — NOT AUTHORIZED\s*/i, "").trim();

  return (
    <div className="mt-3 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm leading-6 text-rose-900">
      <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-rose-700">
        {title}
      </div>
      <div className="mt-2 whitespace-pre-wrap">{body}</div>
    </div>
  );
}

function LifecycleStageButton({
  label,
  enabled,
  onClick,
  status,
}: {
  label: string;
  enabled: boolean;
  onClick: () => void;
  status: "CURRENT" | "COMPLETED" | "LOCKED";
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={!enabled}
      className={`w-full rounded-xl border px-4 py-3 text-left text-sm font-semibold disabled:cursor-not-allowed ${
        enabled
          ? "border-slate-300 bg-white text-slate-800 hover:bg-slate-100"
          : status === "CURRENT"
            ? "border-blue-200 bg-blue-50 text-blue-900"
            : "border-slate-300 bg-white text-slate-600"
      }`}
    >
      <div>{label}</div>
      <div className="mt-1 text-[11px] font-medium uppercase tracking-[0.12em] opacity-70">
        {status}
      </div>
    </button>
  );
}

function HeroFact({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-2xl border border-slate-300 bg-slate-100 p-4 shadow-sm">
      <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
        {label}
      </div>
      <div className="mt-2 text-sm font-semibold leading-6 text-slate-900">
        {displayValue(value)}
      </div>
    </div>
  );
}

function PlaneSummary({
  claimType,
  definitionReadiness,
  state,
  materialized,
  evidence,
  verification,
  performance,
  analytics,
}: {
  claimType: UCSClaimType;
  definitionReadiness: Record<string, string>;
  state: UCSClaimResponse["state"] | null;
  materialized: boolean;
  evidence: UCSClaimResponse["state"]["evidence"] | undefined;
  verification: UCSClaimResponse["state"]["verification"] | undefined;
  performance: UCSClaimResponse["state"]["performance"] | undefined;
  analytics: UCSClaimResponse["state"]["analytics"] | undefined;
}) {
  const capabilities = readCapabilityRecords(evidence);
  const inventory = readEvidenceInventory(evidence, capabilities);
  const observedTypes = inventory.filter((item) => item.observed);
  const requiredCount = definitionReadiness.requirements || "Not available";

  return (
    <div className="space-y-5">
      <div className="grid gap-5 lg:grid-cols-2">
        <section className="overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm">
          <div className="border-b border-slate-300 bg-slate-950 px-6 py-5 text-white">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-500">
                  Plane A · Canonical Definition
                </div>
                <h2 className="mt-2 text-xl font-semibold tracking-tight">
                  What this claim means
                </h2>
                <p className="mt-2 max-w-xl text-sm leading-6 text-slate-300">
                  The persisted UCS contract defines the institutional question,
                  evidence obligations, authority, scope and verification method.
                </p>
              </div>
              <Badge value="CANONICAL" tone="info" />
            </div>
          </div>

          <div className="p-6">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              <SummaryMetric
                label="Definition"
                value={definitionReadiness.identity}
                detail="Canonical identity and lineage."
              />
              <SummaryMetric
                label="Evidence Contract"
                value={requiredCount}
                detail="Required evidence profile."
              />
              <SummaryMetric
                label="Authority"
                value={definitionReadiness.authority}
                detail="Authority model and source basis."
              />
              <SummaryMetric
                label="Scope"
                value={definitionReadiness.scope}
                detail="Evidence universe and resolution."
              />
              <SummaryMetric
                label="Verification"
                value={definitionReadiness.verification}
                detail="Canonical verification method."
              />
              <SummaryMetric
                label="Reliance"
                value={definitionReadiness.reliance}
                detail="Consumer and reliance posture."
              />
            </div>

            <div className="mt-5 rounded-2xl border border-blue-200 bg-blue-50 p-4">
              <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-blue-700">
                Definition posture
              </div>
              <div className="mt-2 text-sm leading-6 text-blue-900">
                Plane A is authoritative for the claim definition. It remains
                reviewable even when downstream evidence or analytical state has
                not yet been materialized.
              </div>
            </div>
          </div>
        </section>

        <section className="overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm">
          <div className="border-b border-slate-300 bg-slate-100 px-6 py-5">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-500">
                  Plane B · Materialized State
                </div>
                <h2 className="mt-2 text-xl font-semibold tracking-tight text-slate-950">
                  What the current evidence supports
                </h2>
                <p className="mt-2 max-w-xl text-sm leading-6 text-slate-600">
                  Materialized outputs from Evidence Registry, TPS and TVS are
                  shown as downstream institutional state. Nothing here is
                  reconstructed in the browser.
                </p>
              </div>
              <Badge
                value={materialized ? "MATERIALIZED" : "PENDING"}
                tone={materialized ? "success" : "warning"}
              />
            </div>
          </div>

          <div className="p-6">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              <SummaryMetric
                label="Snapshot"
                value={materialized ? "MATERIALIZED" : "PENDING"}
                detail={
                  state?.snapshot_id
                    ? `Snapshot ${displayValue(state.snapshot_id)}.`
                    : "Canonical snapshot state."
                }
              />
              <SummaryMetric
                label="Registered Objects"
                value={formatValue(evidence?.evidence_count)}
                detail="All observed claim-scoped Registry objects used as the denominator for object coverage."
              />
              <SummaryMetric
                label="Mapped Objects"
                value={formatValue(evidence?.mapped_count)}
                detail="Observed Registry objects mapped to at least one canonical claim requirement."
              />
              <SummaryMetric
                label="Eligible Objects"
                value={formatValue(evidence?.eligible_count)}
                detail="Mapped objects crossing the downstream eligibility boundary."
              />
              <SummaryMetric
                label="Required Coverage"
                value={formatRatio(evidence?.required_evidence_coverage_ratio ?? evidence?.coverage_ratio)}
                detail="Matched required-evidence requirements divided by required requirements."
              />
              <SummaryMetric
                label="Eligible Object Coverage"
                value={formatRatio(evidence?.eligible_object_coverage_ratio ?? evidence?.object_coverage_ratio)}
                detail="Eligible objects divided by registered objects; separate from required-evidence coverage."
              />
              <SummaryMetric
                label="Observed Evidence Classes"
                value={formatValue(evidence?.evidence_type_count)}
                detail="Distinct evidence classes exposed by the current claim-scoped snapshot."
              />
              <SummaryMetric
                label="Required Class Coverage"
                value={formatRatio(evidence?.evidence_class_coverage_ratio)}
                detail={
                  evidence?.evidence_class_coverage_ratio != null
                    ? "Observed required evidence classes divided by the claim-required evidence-class population. This is separate from the total observed evidence-class count."
                    : "Canonical required evidence-class coverage was not supplied by the materialized evidence state."
                }
              />
              <SummaryMetric
                label="Analytical Coverage"
                value={formatRatio(analytics?.analytical_coverage_ratio)}
                detail="Claim-specific DAS analytical coverage supplied by the canonical state."
              />
              <SummaryMetric
                label="TVS Verdict"
                value={displayValue(verification?.verification_band ?? "Not available")}
                detail="Verification state owned by TVS."
              />
              <SummaryMetric
                label="TPS State"
                value={
                  performance?.available
                    ? "AVAILABLE"
                    : materialized
                      ? "NO TPS OUTPUT"
                      : "NOT MATERIALIZED"
                }
                detail="No unavailable/pending value is inferred from a missing TPS result."
              />
              <SummaryMetric
                label="DAS State"
                value={
                  analytics?.available
                    ? `${analytics.domain_output_count ?? 0} COMPUTED STATES`
                    : materialized
                      ? "NO DAS OUTPUT"
                      : "NOT MATERIALIZED"
                }
                detail={
                  analytics?.available
                    ? `${analytics.domain_unavailable_count ?? 0} unavailable · ${analytics.domain_insufficient_count ?? 0} insufficient · ${analytics.domain_not_applicable_count ?? 0} not applicable.`
                    : "No DAS state is inferred when canonical analytics output is absent."
                }
              />
            </div>

            <div className="mt-5 grid gap-3 md:grid-cols-2">
              <div className="rounded-2xl border border-slate-300 bg-white p-4 shadow-sm">
                <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">
                  Materialization Control
                </div>
                <div className="mt-2 text-sm font-semibold text-slate-950">
                  {materialized
                    ? "Snapshot attached and readable"
                    : "Awaiting downstream snapshot"}
                </div>
                <div className="mt-1 text-xs leading-5 text-slate-600">
                  {state?.stale
                    ? "The current state is flagged stale and requires revalidation."
                    : state?.revalidation_required
                      ? "Revalidation is required before the state should be relied upon."
                      : "No additional browser-side state reconstruction is performed."}
                </div>
              </div>

              <div className="rounded-2xl border border-slate-300 bg-white p-4 shadow-sm">
                <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">
                  Evidence Inventory
                </div>
                <div className="mt-2 text-sm font-semibold text-slate-950">
                  {observedTypes.length || inventory.length
                    ? `${observedTypes.length || inventory.length} evidence classes exposed`
                    : "No class inventory exposed"}
                </div>
                <div className="mt-1 text-xs leading-5 text-slate-600">
                  The detailed evidence matrix below resolves availability,
                  contribution and downstream processing.
                </div>
              </div>
            </div>

            {!materialized ? (
              <div className="mt-5 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-900">
                The canonical claim is available in Plane A, but downstream
                institutional state is not yet attached to this claim version.
                {state?.limitations?.length ? (
                  <div className="mt-2 text-xs text-amber-800">
                    {state.limitations.map(displayValue).join(" ")}
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        </section>
      </div>
    </div>
  );
}

function SummaryMetric({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <div className="rounded-2xl border border-slate-300 bg-slate-100 p-4 shadow-sm">
      <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
        {label}
      </div>
      <div className="mt-2 break-words text-base font-semibold leading-6 text-slate-950">
        {displayValue(value)}
      </div>
      <div className="mt-1 text-xs leading-5 text-slate-600">
        {detail}
      </div>
    </div>
  );
}

function PlaneASection({
  definition,
  claim,
  evidence,
  evidenceCapabilities,
  state,
  performance,
}: {
  definition: UCSClaimDefinition;
  claim: UCSClaimResponse["claim"];
  evidence: UCSClaimResponse["state"]["evidence"] | undefined;
  evidenceCapabilities: EvidenceCapabilityRecord[];
  state: UCSClaimResponse["state"] | null;
  performance: UCSClaimResponse["state"]["performance"] | undefined;
}) {
  const visibleEvidenceCapabilities = displayableEvidenceRecords(
    evidenceCapabilities,
  );
  const visibleEvidenceInventory = displayableEvidenceRecords(
    readEvidenceInventory(
      evidence,
      evidenceCapabilities,
      state?.analytics?.domain_outputs,
    ),
  );

  return (
    <>
      <Chapter number="1" title="Claim Identity">
        <Panel
          title="Canonical Claim Identity"
          description="The institutional identity of the claim, including lineage and issuer/audit identity where present."
        >
          <DefinitionGrid
            entries={[
              ["Claim Number", formatValue(
                definition.identity.claim_number ?? claim.claim_number
              )],
              ["Internal Claim ID", formatValue(definition.identity.claim_id ?? claim.id)],
              ["Name", definition.name],
              ["Type", displayValue(definition.claim_type)],
              ["Domain", displayValue(definition.claim_type)],
              ["Classification / Layer", displayValue(definition.layer)],
              ["Primary Pillar", String(definition.pillar_number)],
              ["Workspace", String(definition.identity.workspace_id)],
              ["System Version", UI_SYSTEM_VERSION],
              [
                "Claim Lineage",
                displayValue(definition.identity.version_relationship),
              ],
              [
                "Root Claim",
                formatValue(definition.identity.root_claim_id),
              ],
              [
                "Parent Claim",
                formatValue(definition.identity.parent_claim_id),
              ],
              ["Lifecycle", displayValue(definition.lifecycle.lifecycle)],
              ["Visibility", displayValue(definition.lifecycle.visibility)],
              ["Mutable", definition.lifecycle.mutable ? "Yes" : "No"],
              ["Terminal", definition.lifecycle.terminal ? "Yes" : "No"],
              ["Claim Hash", displayValue(definition.lineage.claim_hash ?? "Not exposed")],
              [
                "Recomputed Claim Hash",
                recomputedClaimHash(claim, definition),
              ],
              ["Issuer / Created By", definition.created_by ?? "Not exposed"],
              ["Created At", formatDateTime(definition.created_at)],
            ]}
          />
        </Panel>
      </Chapter>

      <Chapter number="2" title="Institutional Purpose">
        <Panel
          title="Institutional Purpose and Decision Context"
          description="The claim is an institutional question with an explicit decision context and intended consumers. TTL does not own the downstream decision."
        >
          <div className="space-y-5">
            <div className="rounded-3xl border border-blue-200 bg-blue-50 px-5 py-5 shadow-sm sm:px-6">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-blue-800">
                    Claim question
                  </div>
                  <div className="mt-2 text-lg font-semibold tracking-tight text-slate-950">
                    Institutional Question
                  </div>
                </div>
                <div className="rounded-full border border-blue-200 bg-white px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-blue-800">
                  PLANE A · UCS
                </div>
              </div>

              <div className="mt-4 grid gap-4 lg:grid-cols-2">
                <div className="rounded-2xl border border-blue-200 bg-white p-4 shadow-sm">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-blue-800">
                    TTL institutional question
                  </div>
                  <div className="mt-1 text-[10px] font-medium uppercase tracking-[0.12em] text-slate-500">
                    Canonical Plane A · system-defined
                  </div>
                  <p className="mt-3 break-words text-[15px] font-semibold leading-7 text-slate-950">
                    {String(definition.institutional_question ?? "Question not supplied").trim() || "Question not supplied"}
                  </p>
                </div>

                <div className="rounded-2xl border border-slate-300 bg-white p-4 shadow-sm">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-800">
                    Claim-specific question
                  </div>
                  <div className="mt-1 text-[10px] font-medium uppercase tracking-[0.12em] text-slate-500">
                    Authored by workspace user
                  </div>
                  <p className="mt-3 break-words text-[15px] font-semibold leading-7 text-slate-950">
                    {getAuthoringContractQuestion(definition) ?? "Not supplied"}
                  </p>
                </div>
              </div>

              <p className="mt-3 text-sm leading-6 text-slate-700">
                These are two distinct institutional fields. The TTL institutional
                question defines the canonical pillar meaning; the claim-specific
                question records how the workspace framed this particular claim.
                A difference between them is not a data defect. Claim Intelligence
                may use the authored question as interpretation context while the
                canonical Plane A question remains authoritative for the claim
                definition, evidence eligibility, TVS verification and lifecycle
                controls.
              </p>
            </div>

            <div className="grid gap-5 lg:grid-cols-2">
              <DefinitionBlock
                label="Purpose"
                value={definition.purpose}
              />
              <DefinitionBlock
                label="Decision Supported"
                value={definition.decision_context ?? "Not defined"}
              />
              <DefinitionBlock
                label="Business Context"
                value={definition.business_context ?? "Not defined"}
              />
              <DefinitionBlock
                label="Methodology Notes"
                value={definition.methodology_notes ?? "Not defined"}
              />
              <DefinitionBlock
                label="Intended Consumers"
                value={joinValues(definition.consumers?.intended_consumers)}
              />
            </div>
          </div>
        </Panel>
      </Chapter>

      <Chapter number="3" title="Pillar / Layer Mapping">
        <Panel
          title="Trust Pillar and Composition"
          description="The canonical pillar definition, trust layer, representative outcomes, evidence ownership and downstream consumers."
        >
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="space-y-5">
              <DefinitionGrid
                entries={[
                  [
                    "Pillar",
                    `${definition.pillar_number} · ${claimTypeLabel(definition.claim_type)}`,
                  ],
                  [
                    "Trust Layer",
                    definition.layer,
                  ],
                  [
                    "Pillar Question",
                    definition.institutional_question,
                  ],
                  [
                    "Pillar Purpose",
                    definition.purpose,
                  ],
                  [
                    "Source Domains",
                    joinValues(definition.output_profile?.source_domains ?? []),
                  ],
                ]}
              />
            </div>

            <div className="space-y-5">
              <TagList
                title="Representative Outputs"
                values={definition.output_profile?.primary_outputs ?? []}
              />
              <TagList
                title="Downstream Consumers"
                values={definition.output_profile?.primary_consumers ?? []}
              />
              <TagList
                title="Source Domains"
                values={definition.output_profile?.source_domains ?? []}
              />
            </div>
          </div>
        </Panel>
      </Chapter>

      <Chapter number="4" title="Evidence Requirement Profile">
        <Panel
          title="Claim Evidence Contract, Observation & Analytical Coverage"
          description="The claim definition specifies the semantic evidence contract. The materialized state records what has actually been observed, what remains unavailable, which analytics each evidence class can support, which engine consumes it, and what downstream verification can establish. Capability, acquisition availability, observed evidence and claim sufficiency remain distinct."

        >
          <EvidenceRequirementTable
            requirements={definition.evidence_requirements?.requirements ?? []}
            inventory={visibleEvidenceInventory}
            requirementStatus={evidence?.requirement_status ?? {}}
          />

          <EvidenceContractSummary
            requirements={definition.evidence_requirements?.requirements ?? []}
            inventory={visibleEvidenceInventory}
            capabilities={evidenceCapabilities}
            evidence={evidence}
          />

          <div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            <Metric
              label="Minimum Sufficiency"
              value={displayValue(
                definition.evidence_requirements?.minimum_sufficiency ?? "Not available",
              )}
            />
            <Metric
              label="Verification Depth"
              value={displayValue(
                definition.evidence_requirements?.verification_depth ?? "Not available",
              )}
            />
            <Metric
              label="System Version"
              value={UI_SYSTEM_VERSION}
            />
            <Metric
              label="Revalidation Required"
              value={
                definition.evidence_requirements?.revalidation_required
                  ? "YES"
                  : "NO"
              }
            />
          </div>

          <div className="mt-7">
            <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-slate-950">
                  Evidence Processing & Analytical Contribution
                </h3>
                <p className="mt-1 text-xs leading-5 text-slate-600">
                  A claim may remain sufficient even when some supporting evidence
                  is unavailable. Missing evidence limits the specific analytics
                  that depend on it; it is not silently converted into zero.
                </p>
              </div>
              <Badge
                value={`${visibleEvidenceCapabilities.length} CAPABILITY RECORDS`}
                tone={visibleEvidenceCapabilities.length ? "info" : "warning"}
              />
            </div>

            {visibleEvidenceCapabilities.length ? (
              <EvidenceCapabilityTable capabilities={visibleEvidenceCapabilities} />
            ) : (
              <UnavailableNotice
                title="Evidence processing map not materialized"
                detail="The claim definition is available, but the current canonical snapshot does not yet expose the evidence processing projection."
              />
            )}

            <div className="mt-6">
              <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-950">
                    Observed Evidence Inventory
                  </h3>
                  <p className="mt-1 text-xs leading-5 text-slate-600">
                    Registry-backed evidence classes currently exposed to this claim.
                    Per-class counts are shown only when supplied by the materialized
                    snapshot or capability projection.
                  </p>
                </div>
                <Badge
                  value={`${visibleEvidenceInventory.filter((item) => item.observed).length} OBSERVED CLASSES`}
                  tone="success"
                />
              </div>
              <EvidenceInventoryTable rows={visibleEvidenceInventory} />
            </div>
          </div>
        </Panel>
      </Chapter>

      <Chapter number="5" title="Authority Model">
        <Panel
          title="Authority and Source Basis"
          description="Authority is claim-specific. Plane A defines the authority contract; Plane B shows source-specific authority that has actually been materialized for this claim version."
        >
          {(() => {
            const authorityMaterialization = readAuthorityMaterialization(state);
            const materializedAuthorityBases = readAuthorityBases(
              authorityMaterialization?.authority_bases,
            );
            const definitionAuthorityBases = definition.authority_model?.authority_bases ?? [];
            const authorityBases = materializedAuthorityBases.length
              ? materializedAuthorityBases
              : definitionAuthorityBases;
            const authorityMaterializationCompleted =
              authorityMaterialization?.materialized === true;
            const authorityBasisMaterialized =
              materializedAuthorityBases.length > 0 ||
              authorityMaterializationCompleted;

            const authorityJurisdiction =
              definition.authority_model?.jurisdiction ??
              summarizeAuthorityBasisField(authorityBases, "jurisdiction");
            const authorityContract =
              definition.authority_model?.contract_id ??
              summarizeAuthorityBasisField(authorityBases, "contract_id");
            const authorityScope =
              definition.authority_model?.scope ??
              summarizeAuthorityBasisField(authorityBases, "scope_description");
            const authorityStatus =
              authorityMaterialization?.status ??
              definition.authority_model?.status ??
              "Not available";

            return (
              <>
                <div className="space-y-5">
                  <section className="rounded-3xl border border-slate-300 bg-slate-100 p-5 shadow-sm sm:p-6">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <h3 className="text-sm font-semibold text-slate-900">
                          Canonical Authority Contract
                        </h3>
                        <p className="mt-1 text-xs leading-5 text-slate-600">
                          Plane A authority requirements governing this claim version.
                        </p>
                      </div>
                      <Badge value="PLANE A" tone="info" />
                    </div>

                    <div className="mt-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                      {[
                        [
                          "Required Authority Classes",
                          joinValues(
                            definition.authority_model?.required_authority_classes,
                          ),
                        ],
                        [
                          "Preferred Authority Classes",
                          joinValues(
                            definition.authority_model?.preferred_authority_classes,
                          ),
                        ],
                        [
                          "Required Authority Types",
                          joinValues(
                            definition.authority_model?.required_authority_types,
                          ),
                        ],
                        [
                          "Preferred Authority Types",
                          joinValues(
                            definition.authority_model?.preferred_authority_types,
                          ),
                        ],
                        [
                          "Independent Authority Required",
                          definition.authority_model?.independent_authority_required
                            ? "Yes"
                            : "No",
                        ],
                        [
                          "Claim Coverage Period",
                          `${formatDateTime(definition.scope?.period_start)} → ${formatDateTime(definition.scope?.period_end)}`,
                        ],
                        [
                          "Authority Effective Period",
                          definition.authority_model?.effective_period_start ||
                          definition.authority_model?.effective_period_end
                            ? `${formatDateTime(
                                definition.authority_model?.effective_period_start,
                              )} → ${formatDateTime(
                                definition.authority_model?.effective_period_end,
                              )}`
                            : "OPEN-ENDED · PLANE A CONTRACT",
                        ],
                        [
                          "Jurisdiction",
                          authorityJurisdiction ?? "NOT DECLARED BY PLANE A CONTRACT",
                        ],
                        [
                          "Contract",
                          authorityContract ?? "NOT DECLARED BY PLANE A CONTRACT",
                        ],
                        [
                          "Scope",
                          authorityScope ?? "CLAIM_SCOPED",
                        ],
                        ["Status", displayValue(authorityStatus)],
                      ].map(([label, value]) => (
                        <AuthorityFieldCard
                          key={label}
                          label={label}
                          value={value}
                        />
                      ))}
                    </div>
                    <div className="mt-5 rounded-3xl border border-slate-200 bg-white/70 p-3 sm:p-4">
                      <div className="grid gap-4 md:grid-cols-2">
                      <div className="rounded-2xl border border-blue-200 bg-blue-50/80 p-5 shadow-sm">
                        <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-blue-800">Plane A contract basis</div>
                        <div className="mt-2 text-sm leading-6 text-blue-950">The effective period, contract identifier and claim scope are definition-level policy. They do not establish external source authority.</div>
                      </div>
                      <div className="rounded-2xl border border-amber-200 bg-amber-50/80 p-5 shadow-sm">
                        <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-amber-800">Observed authority basis</div>
                        <div className="mt-2 text-sm leading-6 text-amber-950">{authorityMaterializedAuthorityBasesLabel(authorityBasisMaterialized)}</div>
                      </div>
                      </div>
                    </div>
                  </section>

                  <section className="rounded-3xl border border-slate-300 bg-white p-5 shadow-sm sm:p-6 lg:p-7">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">Observed Plane B</div>
                        <h3 className="mt-1 text-sm font-semibold text-slate-900">
                          Authority Bases
                        </h3>
                        <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">
                          Source-specific authority actually materialized for this claim version. Expand a basis to inspect its complete institutional record.
                        </p>
                      </div>
                      <Badge
                        value={
                          authorityBasisMaterialized
                            ? "MATERIALIZED"
                            : "NOT MATERIALIZED"
                        }
                        tone={authorityBasisMaterialized ? "success" : "warning"}
                      />
                    </div>

                    <div className="mt-5 space-y-4">
                      {authorityBases.length ? (
                        <div className="space-y-4">
                          {authorityBases.map((basis, index) => (
                            <details
                              key={`${basis.source_id ?? basis.source_name ?? "authority"}-${index}`}
                              className="group overflow-hidden rounded-3xl border border-slate-300 bg-slate-100 shadow-sm"
                              open={authorityBases.length === 1 && index === 0}
                            >
                              <summary className="cursor-pointer list-none px-5 py-4 sm:px-6">
                                <div className="flex flex-wrap items-center justify-between gap-4">
                                  <div className="min-w-0">
                                    <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">Authority basis {index + 1}</div>
                                    <div className="mt-1 text-base font-semibold text-slate-950">
                                      {basis.authority_type ?? "Authority basis"}
                                    </div>
                                    <div className="mt-1 break-words text-xs leading-5 text-slate-600">
                                      {basis.source_name ?? basis.source_id ?? "Source not available"}
                                    </div>
                                  </div>
                                  <div className="flex shrink-0 items-center gap-2">
                                    <Badge
                                      value={
                                        basis.independent
                                          ? "INDEPENDENT"
                                          : "NOT INDEPENDENT"
                                      }
                                      tone={
                                        basis.independent ? "success" : "neutral"
                                      }
                                    />
                                    <span className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600 transition group-open:bg-slate-950 group-open:text-white">
                                      <span className="group-open:hidden">Expand</span>
                                      <span className="hidden group-open:inline">Collapse</span>
                                    </span>
                                  </div>
                                </div>
                              </summary>

                              <div className="border-t border-slate-300 bg-slate-50 p-5 sm:p-6">
                                <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                                  <AuthorityFieldCard
                                    label="Source"
                                    value={
                                      basis.source_name ??
                                      basis.source_id ??
                                      "Not available"
                                    }
                                  />
                                  <AuthorityFieldCard
                                    label="Basis"
                                    value={basis.basis ?? "Not available"}
                                  />
                                  <AuthorityFieldCard
                                    label="Contract"
                                    value={basis.contract_id ?? "Not available"}
                                  />
                                  <AuthorityFieldCard
                                    label="Jurisdiction"
                                    value={
                                      basis.jurisdiction ?? "Not available"
                                    }
                                  />
                                  <AuthorityFieldCard
                                    label="Effective"
                                    value={`${formatDateTime(
                                      basis.effective_from,
                                    )} → ${formatDateTime(
                                      basis.effective_to,
                                    )}`}
                                  />
                                  <AuthorityFieldCard
                                    label="Weight"
                                    value={String(
                                      basis.authority_weight ?? "Not available",
                                    )}
                                  />
                                </div>

                                <div className="mt-4 grid gap-4 lg:grid-cols-2">
                                  <AuthorityFieldCard
                                    label="Scope"
                                    value={basis.scope_description ?? "Not available"}
                                  />
                                  <AuthorityFieldCard
                                    label="Limitations"
                                    value={joinValues(basis.limitations)}
                                  />
                                </div>
                              </div>
                            </details>
                          ))}
                        </div>
                      ) : authorityMaterializationCompleted ? null : (
                        <UnavailableNotice
                          title="No authority basis recorded"
                          detail="The canonical authority model exists, but no source-specific authority basis has been materialized for this claim version."
                        />
                      )}
                    </div>
                  </section>
                </div>

                <section className="grid gap-4 pt-1 xl:grid-cols-2">
                  <DefinitionBlock
                    label="Authority Limitations"
                    value={joinValues(definition.authority_model?.limitations)}
                  />
                  <DefinitionBlock
                    label="Authority Notes"
                    value={definition.authority_model?.authority_notes ?? "Not available"}
                  />
                </section>
              </>
            );
          })()}
        </Panel>
      </Chapter>

      <Chapter number="6" title="Evidence Scope">
        <Panel
          title="Evidence Universe and Temporal Boundary"
          description="The scope defines the universe from which evidence may establish the claim. The temporal boundary is part of the evidence contract, not merely a page filter."
        >
          {state?.observed_scope ? (
            <ObservedScopeSummary observed={state.observed_scope} />
          ) : (
            <UnavailableNotice
              title="Observed scope not materialized"
              detail="The current claim snapshot does not expose materialized Evidence Registry scope state."
            />
          )}

          {definition.claim_type === "INFRASTRUCTURE" ? (
            <div className="mt-6 rounded-3xl border border-blue-200 bg-blue-50/60 p-5 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-blue-800">Infrastructure Evidence Boundary</div>
                  <h3 className="mt-1 text-lg font-semibold tracking-tight text-blue-950">Account identity is governed by Identity</h3>
                  <p className="mt-2 max-w-4xl text-sm leading-6 text-blue-950">
                    ACCOUNT evidence is intentionally outside the Infrastructure claim contract. This claim evaluates the operating environment through gateway, session, authentication, connection, endpoint, terminal and server evidence; account identity, ownership and account-level operating state remain owned by the Identity claim.
                  </p>
                </div>
                <Badge value="NOT IN INFRASTRUCTURE CONTRACT" tone="info" />
              </div>
            </div>
          ) : (
            (() => {
              const requirements = definition.evidence_requirements?.requirements ?? [];
              const accountRequirement = requirements.find(
                (requirement) => String(requirement.evidence_type ?? "").trim().toUpperCase() === "ACCOUNT",
              );
              const accountContextState = state?.analytics?.domain_output_states?.["account_context"];
              const accountOperatingState = state?.analytics?.domain_output_states?.["account_operating_state"];
              const accountProjectionComputed =
                accountContextState === "COMPUTED" || accountOperatingState === "COMPUTED";
              const reputationAccountBoundary =
                definition.claim_type === "REPUTATION" &&
                !accountRequirement &&
                !accountProjectionComputed;

              if (reputationAccountBoundary) {
                return (
                  <div className="mt-6 overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm">
                    <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 bg-slate-950 px-6 py-5 text-white">
                      <div className="min-w-0">
                        <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-300">Account Context</div>
                        <div className="mt-1 text-xl font-semibold tracking-tight">Account &amp; Operating Environment</div>
                        <div className="mt-1 text-sm leading-6 text-slate-300">Account-level operating state is not part of the canonical Reputation evidence requirement unless explicit account context is supplied.</div>
                      </div>
                      <Badge value="NOT A REPUTATION REQUIREMENT" tone="info" />
                    </div>
                    <div className="space-y-4 p-6">
                      <div className="grid gap-3 md:grid-cols-3">
                        <Metric
                          label="Observed Accounts"
                          value={formatValue(evidence?.evidence_type_counts?.["ACCOUNT"] ?? 0)}
                          detail="Explicit ACCOUNT objects present in the claim-scoped evidence inventory."
                        />
                        <Metric
                          label="Account Contract"
                          value="NOT REQUIRED"
                          detail="ACCOUNT is not declared as a canonical Reputation evidence requirement."
                        />
                        <Metric
                          label="Operating State"
                          value="NOT ESTABLISHED"
                          detail="TTL does not infer account operating state for Reputation from unrelated evidence."
                        />
                      </div>
                      <div className="rounded-2xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm leading-6 text-blue-950">
                        Reputation is governed by REVIEW, REFERENCE, COUNTERPARTY_RECORD and EXTERNAL_VALIDATION evidence. Any account context shown here would be contextual only and must be explicitly represented by claim-scoped evidence.
                      </div>
                    </div>
                  </div>
                );
              }

              return (
                <div className="mt-6">
                  <AccountOperatingStateOutput
                    value={state?.analytics?.domain_outputs?.["account_operating_state"] ?? null}
                    accountContextValue={state?.analytics?.domain_outputs?.["account_context"] ?? null}
                    stateValue={
                      state?.analytics?.domain_output_states?.["account_context"] === "COMPUTED"
                        ? "COMPUTED"
                        : state?.analytics?.domain_output_states?.["account_operating_state"] ??
                          state?.analytics?.domain_output_states?.["account_context"] ??
                          "STATE NOT MATERIALIZED"
                    }
                    computed={
                      (state?.analytics?.domain_output_states?.["account_context"] === "COMPUTED" &&
                        state?.analytics?.domain_outputs?.["account_context"] != null) ||
                      (state?.analytics?.domain_output_states?.["account_operating_state"] === "COMPUTED" &&
                        state?.analytics?.domain_outputs?.["account_operating_state"] != null)
                    }
                    explicitState={Boolean(
                      state?.analytics?.domain_output_states?.["account_context"] ??
                      state?.analytics?.domain_output_states?.["account_operating_state"],
                    )}
                    accountEvidenceCount={
                      evidence?.evidence_type_counts?.["ACCOUNT"] ?? null
                    }
                    claimEvidenceCount={evidence?.evidence_count ?? null}
                  />
                </div>
              );
            })()
          )}
        </Panel>
      </Chapter>

      <Chapter number="7" title="Verification Method">
        <Panel
          title="Canonical Verification Method"
          description="The verification method is part of the claim definition. The default method is TVS; claim-specific rules and reconciliations remain explicit."
        >
          <DefinitionGrid
            entries={[
              ["Engine", displayInstitutionalSystemValue(definition.verification_method?.engine ?? "Not available")],
              ["System Version", UI_SYSTEM_VERSION],
              [
                "Representation / Reality Test",
                definition.verification_method?.representation_reality_test
                  ? "Required"
                  : "Not required",
              ],
              [
                "Required Reconciliations",
                joinValues(
                  definition.verification_method?.required_reconciliations,
                ),
              ],
            ]}
          />
          <TagList
            title="Verification Rules"
            values={definition.verification_method?.rules ?? []}
          />
          <DefinitionBlock
            label="Verification Notes"
            value={displayInstitutionalSystemValue(definition.verification_method?.notes ?? "Not available")}
          />
        </Panel>
      </Chapter>

      <Chapter number="8" title="Sufficiency Rules">
        <Panel
          title="Establishment Contract"
          description="The claim becomes responsibly established only under the conditions defined here."
        >
          <DefinitionGrid
            entries={[
              [
                "Minimum Required Evidence Items",
                String(
                  definition.sufficiency_rules?.minimum_required_items ?? "Not available",
                ),
              ],
              [
                "Minimum Coverage Ratio",
                formatRatio(
                  definition.sufficiency_rules?.minimum_required_coverage_ratio,
                ),
              ],
              [
                "Minimum Independent Sources",
                String(
                  definition.sufficiency_rules?.minimum_independent_sources ?? "Not available",
                ),
              ],
              [
                "Authority Required",
                definition.sufficiency_rules?.require_authority ? "Yes" : "No",
              ],
              [
                "Reconciliation Required",
                definition.sufficiency_rules?.require_reconciliation ? "Yes" : "No",
              ],
              [
                "Partial Allowed",
                definition.sufficiency_rules?.allow_partial ? "Yes" : "No",
              ],
              [
                "Conditional Allowed",
                definition.sufficiency_rules?.allow_conditional ? "Yes" : "No",
              ],
              [
                "Block on Conflict",
                definition.sufficiency_rules?.block_on_conflict ? "Yes" : "No",
              ],
              [
                "Block on Unknown",
                definition.sufficiency_rules?.block_on_unknown ? "Yes" : "No",
              ],
              [
                "Block on Unobservable Required",
                definition.sufficiency_rules?.block_on_unobservable_required
                  ? "Yes"
                  : "No",
              ],
              [
                "Block on Stale Required",
                definition.sufficiency_rules?.block_on_stale_required ? "Yes" : "No",
              ],
              [
                "Required Outcome",
                definition.sufficiency_rules?.required_outcome ?? "Not available",
              ],
            ]}
          />
        </Panel>
      </Chapter>

      <Chapter number="9" title="Materiality Context">
        <Panel
          title="Claim-Specific Materiality"
          description="Materiality is contextual. The canonical policy avoids a universal hard-coded threshold and instead describes what would change decision posture."
        >
          <div className="grid gap-5 lg:grid-cols-2">
            <DefinitionGrid
              entries={[
                [
                  "Default Materiality Level",
                  definition.materiality_context?.default_level ?? "Not available",
                ],
                [
                  "Threshold Policy",
                  definition.materiality_context?.threshold_policy ?? "Not available",
                ],
              ]}
            />
            <TagList
              title="Materiality Basis"
              values={definition.materiality_context?.materiality_basis ?? []}
            />
          </div>
          <TagList
            title="Decision Impact Dimensions"
            values={
              definition.materiality_context?.decision_impact_dimensions ?? []
            }
          />
          <TagList
            title="Material Findings"
            values={definition.materiality_context?.material_findings ?? []}
          />
          <DefinitionBlock
            label="Materiality Notes"
            value={definition.materiality_context?.notes ?? "Not available"}
          />
        </Panel>
      </Chapter>

      <Chapter number="10" title="Freshness / Revalidation">
        <Panel
          title="Freshness and Revalidation Policy"
          description="The freshness contract defines how quickly evidence can become stale, what changes trigger review, and what must be revalidated."
        >
          <DefinitionGrid
            entries={[
              [
                "Expected Freshness",
                formatFreshnessPolicyValue(
                  definition.freshness_revalidation?.expected_freshness_seconds,
                  definition.freshness_revalidation?.policy_mode,
                ),
              ],
              [
                "Evidence Age Limit",
                formatFreshnessPolicyValue(
                  definition.freshness_revalidation?.evidence_age_limit_seconds,
                  definition.freshness_revalidation?.policy_mode,
                ),
              ],
              [
                "Policy Mode",
                definition.freshness_revalidation?.policy_mode ?? "EVENT_DRIVEN",
              ],
              [
                "Policy Basis",
                definition.freshness_revalidation?.policy_basis ?? "CLAIM_MATERIALITY_AND_CHANGE_EVENTS",
              ],
              [
                "Change Sensitive",
                definition.freshness_revalidation?.change_sensitive
                  ? "Yes"
                  : "No",
              ],
              [
                "Adaptive Monitoring",
                definition.freshness_revalidation?.adaptive_monitoring
                  ? "Yes"
                  : "No",
              ],
              [
                "Stale Outcome",
                definition.freshness_revalidation?.stale_outcome ?? "Not available",
              ],
            ]}
          />
          <TagList
            title="Event Triggers"
            values={definition.freshness_revalidation?.event_triggers ?? []}
          />
          <TagList
            title="Review Conditions"
            values={definition.freshness_revalidation?.review_conditions ?? []}
          />
          <TagList
            title="Revalidation Scope"
            values={
              definition.freshness_revalidation?.revalidation_scope ?? []
            }
          />
          <DefinitionBlock
            label="Policy Notes"
            value={definition.freshness_revalidation?.notes ?? "No additional policy note was supplied."}
          />
        </Panel>
      </Chapter>

      <Chapter number="11" title="Decision Context">
        <Panel
          title="Institutional Decision Context"
          description="TTL defines the evidence and verification context that supports a decision. The actual decision remains with the authorized decision authority."
        >
          <DefinitionBlock
            label="Decision Supported"
            value={definition.decision_context ?? "Not defined"}
          />
          <div className="mt-5 rounded-2xl border border-blue-200 bg-blue-50 p-4 text-sm leading-6 text-blue-900">
            Decision ownership remains outside TTL. This field specifies the institutional decision that this claim is designed to inform; it does not imply that TTL makes the decision.
          </div>
        </Panel>
      </Chapter>

      <Chapter number="12" title="Consumers / Reliance">
        <Panel
          title="Authorized Consumers and Reliance"
          description="Portability and reliance are constrained by the claim's disclosure and reliance context."
        >
          <DefinitionGrid
            entries={[
              [
                "Disclosure Class",
                definition.consumers?.disclosure_class ?? "Not available",
              ],
              [
                "Reliance Class",
                definition.consumers?.reliance_class ?? "Not available",
              ],
              [
                "Portability",
                definition.consumers?.portability ?? "Not available",
              ],
              [
                "Reliance Limitations",
                joinValues(definition.consumers?.reliance_limitations),
              ],
            ]}
          />
          <TagList
            title="Intended Consumers"
            values={definition.consumers?.intended_consumers ?? []}
          />
          <TagList
            title="Reliance Limitations"
            values={definition.consumers?.reliance_limitations ?? []}
          />
        </Panel>
      </Chapter>
    </>
  );
}

function SystemArchitectureGuide() {
  const systems = [
    {
      code: "CNS",
      name: "Currency Normalization System",
      description: "Freezes the governed monetary calculation context used by downstream analytics.",
    },
    {
      code: "TPS",
      name: "Trading Performance System",
      description: "Owns trading-performance statistics such as profitability, execution and risk-adjusted outputs.",
    },
    {
      code: "DAS",
      name: "Domain Analytics System",
      description: "Owns non-TPS domain analytics, including bounded operational, financial, risk and market context.",
    },
    {
      code: "TVS",
      name: "Trading Verification System",
      description: "Determines what the available evidence can establish for this claim and preserves limitations.",
    },
    {
      code: "CIL",
      name: "Claim Intelligence Layer",
      description: "Synthesizes bounded claim-level findings from evidence, analytics, reasoning and verification state.",
    },
  ] as const;

  return (
    <section className="rounded-[26px] border border-slate-200 bg-white p-6 shadow-sm lg:p-7">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-4xl">
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">System architecture</div>
          <h3 className="mt-2 text-xl font-semibold tracking-tight text-slate-950">How the claim state is produced</h3>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
            Each subsystem owns a distinct responsibility. This page only presents the canonical state produced by those owners.
          </p>
        </div>
        <Badge value={`SYSTEM ${UI_SYSTEM_VERSION}`} tone="info" />
      </div>
      <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {systems.map((system) => (
          <div key={system.code} className="min-w-0 rounded-2xl border border-slate-200 bg-slate-50 p-4">
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-bold text-slate-950">{system.code}</span>
              <span className="shrink-0 whitespace-nowrap rounded-full border border-slate-300 bg-white px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-600">2.0</span>
            </div>
            <div className="mt-2 text-sm font-semibold leading-5 text-slate-900 break-words">{system.name}</div>
            <p className="mt-2 text-xs leading-5 text-slate-600">{system.description}</p>
          </div>
        ))}
      </div>
    </section>
  );
}

function PlaneBSection({
  state,
  materialized,
  evidence,
  performance,
  verification,
  composition,
  definition,
  workspaceId,
  claimId,
  claimType,
  versionNumber,
  planeBLoading,
  planeBError,
}: {
  state: UCSClaimResponse["state"] | null;
  materialized: boolean;
  evidence: UCSClaimResponse["state"]["evidence"] | undefined;
  performance: UCSClaimResponse["state"]["performance"] | undefined;
  verification: UCSClaimResponse["state"]["verification"] | undefined;
  composition: UCSClaimResponse["composition"] | null;
  definition: UCSClaimDefinition;
  workspaceId: number;
  claimId: number | null;
  claimType: UCSClaimType;
  versionNumber: number;
  planeBLoading: boolean;
  planeBError: string;
}) {
  const evidenceCapabilities = readCapabilityRecords(evidence);
  const claimIntelligence = state?.claim_intelligence ?? null;
  const findings = readRecord(state?.findings);
  const trustIntelligence = readRecord(state?.trust_intelligence);
  const relationships = readRecord(state?.relationships);
  const publicTrust = readRecord(state?.public_trust);
  const history = readRecord(state?.governance_history);
  const analytics = state?.analytics;

  const visualizationOutputs = useMemo(() => {
    const outputs: Array<{
      key: string;
      label?: string;
      value: unknown;
      source_system?: string | null;
      domain?: string | null;
      methodology?: string | null;
      measurement?: {
        unit?: string | null;
        display_unit?: string | null;
        currency?: string | null;
        currency_source?: string | null;
      } | null;
      visualization?: DASVisualizationDescriptor | null;
    }> = [];

    const claimType = String(definition.claim_type ?? "").trim().toUpperCase();

    // TPS trading-series visualizations are claim-specific. A Risk claim may
    // still expose the dedicated RiskPerformanceAnalytics card below, but its
    // Trading/P&L chart population must never be injected into the generic V2
    // visualization gallery.
    if (claimType === "TRADING" && performance?.available) {
      const derived = readTPSDerivedOutputs(performance);
      const measurementKeys = new Set([
        "equity_curve",
        "equity_return_series",
        "periodic_returns",
        "pnl_distribution",
        "p_and_l_distribution",
        "symbol_performance",
        "symbol_attribution",
        "strategy_performance",
        "strategy_attribution",
        "fill_distribution",
      ]);

      const performanceCandidates: Record<string, unknown> = {
        ...derived,
        ...(performance.derived_outputs ?? {}),
      };

      for (const key of measurementKeys) {
        const value = performanceCandidates[key];
        if (value === null || value === undefined) continue;
        outputs.push({
          key,
          label: labelize(key),
          value,
          source_system: "TPS",
          domain: "TRADING_PERFORMANCE",
          measurement: readTPSOutputMeasurement(performance, key),
        });
      }
    }

    // The backend remains authoritative for the Risk analytical surface. The
    // page only selects which already-materialized DAS outputs are eligible for
    // visualization; it never recalculates or reinterprets the metrics.
    const riskVisualizationKeys = new Set([
      "exposure_series",
      "gross_exposure_series",
      "net_exposure_series",
      "exposure_utilization_series",
      "net_to_gross_exposure_ratio",
      "concentration_series",
      "long_exposure_ratio",
      "short_exposure_ratio",
      "symbol_concentration",
      "symbol_exposure_composition",
      "position_size_distribution",
      "leverage_series",
      "capital_base_series",
      "capital_to_exposure_series",
      "margin_series",
      "margin_utilization_series",
      "margin_headroom_series",
      "margin_stress_series",
      "drawdown_series",
      "rolling_drawdown",
      "drawdown_velocity",
      "recovery_duration",
      "relative_spread",
      "spread_bps",
      "top_n_exposure_concentration",
      "max_position_exposure",
      "median_position_exposure",
      "position_size_dispersion",
    ]);

    if (analytics?.domain_outputs) {
      for (const [key, value] of Object.entries(analytics.domain_outputs)) {
        if (value === null || value === undefined) continue;
        if (claimType === "RISK" && !riskVisualizationKeys.has(key)) continue;
        if (claimType !== "RISK" && riskVisualizationKeys.has(key)) continue;
        const measurement = readDASOutputMeasurement(analytics, key);
        outputs.push({
          key,
          label: measurement?.label ?? labelize(key),
          value,
          source_system: measurement?.source ?? "DAS",
          domain: "DOMAIN_ANALYTICS",
          measurement,
          visualization: measurement?.visualization ?? null,
        });
      }
    }

    return outputs;
  }, [analytics, performance, definition.claim_type]);

  const trustIntelligenceEliteVisualizationOutputs = useMemo(
    () =>
      definition.claim_type === "TRUST_INTELLIGENCE"
        ? buildTrustIntelligenceEliteVisualizationOutputs(
            trustIntelligence,
            analytics,
          )
        : [],
    [analytics, definition.claim_type, trustIntelligence],
  );

  const transparencyProfileOutputs = useMemo(() => {
    const claimType = String(definition.claim_type ?? "").trim().toUpperCase();
    if (claimType !== "TRANSPARENCY") return [];
    return visualizationOutputs.filter((output) =>
      TRANSPARENCY_PROFILE_KEYS.has(String(output.key ?? "").trim().toLowerCase()),
    );
  }, [definition.claim_type, visualizationOutputs]);

  const reputationProfileOutputs = useMemo(() => {
    const claimType = String(definition.claim_type ?? "").trim().toUpperCase();
    if (claimType !== "REPUTATION") return [];
    const order: Record<string, number> = {
      reputation_evidence_coverage_profile: 0,
      reputation_signal_composition_profile: 1,
      reputation_source_profile: 2,
      reputation_source_diversity_count: 3,
      reputation_independent_source_count: 4,
      reputation_independence_state: 5,
      reputation_review_requirement_state: 6,
      reputation_temporal_profile: 7,
      reputation_relationship_graph: 8,
    };
    const seen = new Set<string>();
    return visualizationOutputs
      .filter((output) => {
        const key = String(output.key ?? "").trim().toLowerCase();
        return REPUTATION_PROFILE_KEYS.has(key);
      })
      .filter((output) => {
        const key = String(output.key ?? "").trim().toLowerCase();
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      })
      .sort(
        (a, b) =>
          (order[String(a.key ?? "").trim().toLowerCase()] ?? 99) -
          (order[String(b.key ?? "").trim().toLowerCase()] ?? 99),
      );
  }, [definition.claim_type, visualizationOutputs]);

  const complianceVisualizationOutputs = useMemo(() => {
    const claimType = String(definition.claim_type ?? "").trim().toUpperCase();
    if (claimType !== "COMPLIANCE") return [];

    const order: Record<string, number> = {
      compliance_control_coverage_profile: 0,
      compliance_evidence_class_profile: 1,
      compliance_control_graph: 2,
    };

    return visualizationOutputs
      .filter((output) =>
        COMPLIANCE_VISUALIZATION_KEYS.has(
          String(output.key ?? "").trim().toLowerCase(),
        ),
      )
      .sort(
        (a, b) =>
          (order[String(a.key ?? "").trim().toLowerCase()] ?? 99) -
          (order[String(b.key ?? "").trim().toLowerCase()] ?? 99),
      );
  }, [definition.claim_type, visualizationOutputs]);

  const standardVisualizationOutputs = useMemo(() => {
    const excludedKeys = new Set([
      ...transparencyProfileOutputs.map((output) =>
        String(output.key ?? "").trim().toLowerCase(),
      ),
      ...complianceVisualizationOutputs.map((output) =>
        String(output.key ?? "").trim().toLowerCase(),
      ),
      ...reputationProfileOutputs.map((output) =>
        String(output.key ?? "").trim().toLowerCase(),
      ),
    ]);

    if (!excludedKeys.size) return visualizationOutputs;

    return visualizationOutputs.filter((output) => {
      const key = String(output.key ?? "").trim().toLowerCase();
      // Dedicated Reputation outputs belong exclusively to the Reputation
      // profile deck. Keeping this explicit prevents the same graph/profile
      // from appearing once in the standard gallery and again in the profile deck.
      if (String(definition.claim_type ?? "").trim().toUpperCase() === "REPUTATION" && REPUTATION_PROFILE_KEYS.has(key)) {
        return false;
      }
      return !excludedKeys.has(key);
    });
  }, [
    complianceVisualizationOutputs,
    reputationProfileOutputs,
    transparencyProfileOutputs,
    visualizationOutputs,
  ]);

  const planeBNotice = planeBLoading ? (
    <UnavailableNotice
      title="Loading Plane B"
      detail="Canonical Plane A is available. Downstream materialized state is loading from the exact claim/version snapshot."
    />
  ) : planeBError ? (
    <UnavailableNotice
      title="Plane B unavailable"
      detail={planeBError}
    />
  ) : !materialized ? (
    <UnavailableNotice
      title="Plane B not yet materialized"
      detail="No downstream state is shown as fact until the canonical snapshot exists. This section is intentionally gated rather than inferred."
    />
  ) : null;

  return (
    <div className="ttl-plane-b space-y-6">
      <section className="ttl-plane-b__hero overflow-hidden rounded-[26px] border border-slate-800 bg-slate-950 p-6 text-white shadow-sm lg:p-7">
        <div className="flex flex-wrap items-start justify-between gap-5">
          <div className="max-w-4xl">
            <div className="flex flex-wrap items-center gap-2">
              <span className="ttl-plane-b__eyebrow">PLANE B · MATERIALIZED INSTITUTIONAL STATE</span>
              <Badge
                value={materialized ? "SNAPSHOT ATTACHED" : "SNAPSHOT PENDING"}
                tone={materialized ? "success" : "warning"}
              />
            </div>
            <h2 className="mt-3 text-2xl font-semibold tracking-tight lg:text-3xl">
              Evidence, calculation, reasoning, verification and downstream state
            </h2>
            <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-300">
              Plane B is the observed state of this exact claim record. Values below are projected from the canonical snapshot and remain attributable to their owning subsystem.
            </p>
          </div>

          <div className="grid min-w-[250px] grid-cols-2 gap-2 text-right">
            <div className="rounded-2xl border border-white/10 bg-white/5 p-3">
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-400">Claim</div>
              <div className="mt-1 text-sm font-semibold text-white">#{claimId ?? "—"}</div>
            </div>
            <div className="rounded-2xl border border-white/10 bg-white/5 p-3">
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-400">Type</div>
              <div className="mt-1 text-sm font-semibold text-white">{displayValue(claimType)}</div>
            </div>
          </div>
        </div>
      </section>

      <SystemArchitectureGuide />

      <Chapter number="A" title="Evidence Provenance · Evidence Registry">
        <Panel
          title="Actual Evidence Provenance"
          description="Evidence Registry-owned source records, synchronization context, coverage, quality, missing evidence and confidence."
        >
          {planeBNotice}
          {materialized && evidence ? (
            <>
              <DefinitionGrid
                entries={[
                  ["Source Count", formatValue(evidence.source_count)],
                  ["Evidence Count", formatValue(evidence.evidence_count)],
                  [
                    "Evidence Type Count",
                    formatValue(evidence.evidence_type_count),
                  ],
                  ["Required-Evidence Coverage", evidence.required_evidence_coverage_ratio == null ? (evidence.coverage_ratio == null ? "Not available" : formatRatio(evidence.coverage_ratio)) : formatRatio(evidence.required_evidence_coverage_ratio)],
                  ["Eligible Object Coverage", evidence.eligible_object_coverage_ratio == null ? (evidence.object_coverage_ratio == null ? "Not available" : formatRatio(evidence.object_coverage_ratio)) : formatRatio(evidence.eligible_object_coverage_ratio)],
                  [
                    "Evidence-Class Coverage",
                    claimType === "TRUST_INTELLIGENCE"
                      ? trustIntelligenceRequiredCoverage(evidence)
                      : evidence.evidence_class_coverage_ratio == null
                        ? "Not available"
                        : formatRatio(evidence.evidence_class_coverage_ratio),
                  ],
                  ["Coverage Basis", evidence.coverage_basis ?? "Not available"],
                  ["Evidence Quality", evidence.evidence_quality ?? "Not available"],
                  ["Source Provenance", evidence.source_count_state ?? "Not available"],
                  [
                    "Registry Snapshot",
                    evidence.registry_snapshot_id ?? "Not available",
                  ],
                  ["Generated At", formatDateTime(evidence.generated_at)],
                ]}
              />
              <TagList
                title="Missing Required Evidence"
                values={evidence.missing_required ?? []}
              />
              <TagList
                title="Conflicts"
                values={evidence.conflicts ?? []}
              />
            </>
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="B" title="Evidence State · Materialization">
        <Panel
          title="Observed Evidence State"
          description="The actual evidence state is separate from the definition of what evidence is required."
        >
          {planeBNotice}
          {materialized && evidence ? (
            <EvidenceStateMatrix
              evidence={evidence}
              domainOutputs={analytics?.domain_outputs ?? null}
              claimType={claimType}
              materialized={materialized}
            />
          ) : materialized ? (
            <UnavailableNotice
              title="Evidence state not exposed"
              detail="The snapshot exists, but the canonical evidence-state projection is not present in the response. No browser-side evidence state is inferred."
            />
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="C" title="Calculation & Reasoning Context">
        <Panel
          title="CNS Calculation Context and Evidence Reasoning"
          description="The claim snapshot exposes the governed calculation run and reasoning context that downstream TPS, DAS and TVS consumed. The browser renders these states and never reconstructs them."
        >
          {planeBNotice}
          {materialized ? (
            <V2CalculationReasoningSection state={state} />
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="D" title="Verification · TVS">
        <Panel
          title="Actual Verification State"
          description="TVS-owned claim-specific verification output. The Internal Claim View consumes the governed result, reasoning context and limitations without recalculating verification."
        >
          {planeBNotice}
          {materialized && verification ? (
            <TVSInstitutionalScorePanel verification={verification} />
          ) : materialized ? (
            <UnavailableNotice
              title="Verification state not exposed"
              detail="The claim snapshot exists, but no canonical TVS verification state is present in the response. No verification result is inferred."
            />
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="E" title="Claim Intelligence · Institutional Assessment">
        <Panel
          title="Claim-Level Institutional Intelligence"
          description="A deterministic interpretation of this exact claim definition against its materialized evidence, analytics, reasoning, verification and temporal state. This layer explains what the claim supports for its authored decision context; it does not replace TVS, Trust Intelligence or IIS."
        >
          {planeBNotice}
          {materialized ? (
            <ClaimIntelligenceExecutiveSection
              value={claimIntelligence}
              claimType={definition.claim_type}
            />
          ) : (
            <ClaimIntelligencePreMaterialization definition={definition} />
          )}
        </Panel>
      </Chapter>

      <Chapter number="F" title="Claim Findings · Detailed Records">
        <Panel
          title="Detailed Institutional Findings & Lineage"
          description="The detailed record layer preserves observations, interpretation, evidence/analytic/reasoning/verification bases and lineage produced by Claim Intelligence."
        >
          {planeBNotice}
          {materialized ? (
            <>
              <ClaimFindingsIntelligence value={findings} />
            </>
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="G" title="Trust Intelligence">
        <Panel
          title="Trust Contribution State"
          description="This view consumes only canonical cross-pillar Trust Intelligence state already materialized by the backend. It does not create a browser-side trust score or substitute Trust Intelligence for TVS, Evidence Reasoning, IIS or Temporal Trust."
        >
          {planeBNotice}
          {materialized ? (
            <TrustIntelligenceSection
              claimType={definition.claim_type}
              value={trustIntelligence}
              claimIntelligence={claimIntelligence}
            />
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="H" title="Analytics">
        <Panel
          title="Canonical Analytics State"
          description="Analytics are shown from the materialized outputs of TPS and DAS. A missing or non-computable output is represented by its state rather than a synthetic value."
        >
          {planeBNotice}
          {materialized ? (
            <>
              <ClaimAnalyticsIntelligence
                value={analytics as unknown as Record<string, unknown>}
                evidence={evidence as unknown as Record<string, unknown> | undefined}
              />
              {definition.claim_type === "TRUST_INTELLIGENCE" ? (
                <>
                  <TrustIntelligenceEliteAnalytics
                    value={trustIntelligence}
                    analytics={analytics}
                  />
                  {trustIntelligenceEliteVisualizationOutputs.length ? (
                    <V2AnalyticalVisualizationGallery
                      outputs={trustIntelligenceEliteVisualizationOutputs}
                      intelligence={(claimIntelligence as unknown as Record<string, unknown> | null) ?? null}
                      title="Trust Intelligence · Elite analytical graphs"
                      description="Read-only visualization of canonical lower-pillar state already materialized for Trust Intelligence. The browser does not calculate or infer a new trust score."
                      layout="profile_deck"
                    />
                  ) : null}
                </>
              ) : null}
              {standardVisualizationOutputs.length ? (
                <V2AnalyticalVisualizationGallery
                  outputs={standardVisualizationOutputs}
                  intelligence={(claimIntelligence as unknown as Record<string, unknown> | null) ?? null}
                  layout="standard"
                />
              ) : null}

              {transparencyProfileOutputs.length ? (
                <V2AnalyticalVisualizationGallery
                  outputs={transparencyProfileOutputs}
                  intelligence={(claimIntelligence as unknown as Record<string, unknown> | null) ?? null}
                  title="Transparency evidence profiles"
                  description="Dedicated transparency profiles are presented as a compact institutional comparison surface. Each profile preserves canonical observations, source ownership and analytical context without recalculation."
                  layout="profile_deck"
                />
              ) : null}

              {reputationProfileOutputs.length ? (
                <V2AnalyticalVisualizationGallery
                  outputs={reputationProfileOutputs}
                  intelligence={(claimIntelligence as unknown as Record<string, unknown> | null) ?? null}
                  title="Reputation evidence intelligence"
                  description="Dedicated Reputation analytics expose evidence-class coverage, signal composition, source diversity, temporal observations and only explicitly represented relationships. Source diversity is never treated as proof of independence."
                  layout="profile_deck"
                />
              ) : null}

              {definition.claim_type === "RISK" && performance?.available ? (
                <div className="mt-10 border-t-2 border-slate-200 pt-8">
                  <RiskPerformanceAnalytics performance={performance} />
                </div>
              ) : null}

              {analytics?.domain_outputs && Object.keys(analytics.domain_outputs).length ? (
                <div className="mt-5">
                  <div className="mb-4 rounded-2xl border border-blue-200 bg-blue-50 p-4 shadow-sm">
                    <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-blue-900">
                      Claim Analytics Scope
                    </div>
                    <div className="mt-2 text-sm leading-6 text-blue-950">
                      The outputs below are restricted to analytics applicable to the canonical{" "}
                      {" "}{displayValue(definition.claim_type)} claim and its claim-scoped evidence.
                      DAS does not substitute analytics from another claim type.
                    </div>
                  </div>
                  <div className="mb-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                    Claim-Specific DAS Outputs
                  </div>
                  {(() => {
                    const outputEntries = Object.entries(analytics.domain_outputs);
                    const complianceEliteKeyOrder = [
                      "compliance_evidence_breadth",
                      "provider_attribution_coverage",
                      "compliance_source_diversity",
                      "compliance_control_surface_coverage",
                      "account_context_completeness",
                    ];
                    const complianceEliteKeySet = new Set(complianceEliteKeyOrder);
                    const outputByNormalizedKey = new Map(
                      outputEntries.map(([key, value]) => [normalizeOutputKey(key), [key, value] as [string, unknown]]),
                    );
                    const complianceEliteEntries =
                      definition.claim_type === "COMPLIANCE"
                        ? complianceEliteKeyOrder.map((requestedKey) => {
                            const found = outputByNormalizedKey.get(requestedKey);
                            return found ?? [requestedKey, null] as [string, unknown];
                          })
                        : [];
                    const smallCardKeys = new Set([
                      "accounts",
                      "ownership",
                      "account_scope",
                    ]);
                    const tableKeys = new Set([
                      "subjects",
                      "authority",
                    ]);
                    const evidenceContextKeys = new Set([
                      "account_operating_state",
                    ]);
                    const identityDedicatedKeys = new Set([
                      "identity_evidence_coverage",
                      "identity_consistency",
                      "authentication_account_concordance",
                      "identity_relationship_graph",
                    ]);
                     const infrastructureVisualizationKeys = new Set([
                       "gateway_connectivity_timeline",
                       "session_authentication_timeline",
                     ]);
                    const institutionalVerdictKeys = new Set([
                      "institutional_diligence_verdict",
                      "institutional_diligence_interpretation",
                      "verdict_blocking_conditions",
                    ]);

                    const renderDASObservationProfile = (
                      value: unknown,
                      measurement: DASMeasurementDescriptor | null,
                    ): ReactNode | null => {
                      const serializedRows =
                        typeof value === "string"
                          ? readSerializedObservationPairs(value)
                          : [];
                      const rows =
                        serializedRows.length >= 1
                          ? serializedRows
                          : readAnalyticalObservationRows(value).map((row) => ({
                              timestamp:
                                typeof row.timestamp === "string"
                                  ? row.timestamp
                                  : "",
                              value:
                                row.value ??
                                row.y ??
                                row.amount ??
                                row.count,
                            }));

                      if (!rows.length) return null;

                      const validRows = rows.filter(
                        (row) =>
                          typeof row.timestamp === "string" &&
                          row.timestamp.trim() &&
                          !Number.isNaN(Date.parse(row.timestamp)),
                      );
                      const first = rows[0];
                      const latest = rows[rows.length - 1];
                      const firstTimestamp = first?.timestamp || "";
                      const latestTimestamp = latest?.timestamp || "";
                      const firstValue = first?.value;
                      const latestValue = latest?.value;

                      const temporalSpanDays =
                        validRows.length >= 2
                          ? Math.max(
                              0,
                              (Date.parse(validRows[validRows.length - 1].timestamp) -
                                Date.parse(validRows[0].timestamp)) /
                                86_400_000,
                            )
                          : null;

                      const formattedSpan =
                        temporalSpanDays == null
                          ? "Not established"
                          : temporalSpanDays < 1
                            ? `${Math.round(temporalSpanDays * 24)}h represented`
                            : `${temporalSpanDays.toFixed(1)}d represented`;

                      return (
                        <div className="mt-3 overflow-hidden rounded-2xl border border-slate-200 bg-slate-50">
                          <div className="border-b border-slate-200 bg-white px-3 py-2.5">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div>
                                <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-400">
                                  Series Profile
                                </div>
                                <div className="mt-0.5 text-xs font-semibold text-slate-900">
                                  Canonical materialized observations
                                </div>
                              </div>
                              <div className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] font-semibold uppercase tracking-[0.1em] text-slate-500">
                                {formatCount(rows.length)} observations
                              </div>
                            </div>
                          </div>

                          <div className="grid gap-2 p-3 sm:grid-cols-2 xl:grid-cols-2">
                            <div className="min-w-0 rounded-xl border border-slate-200 bg-white px-3 py-2.5">
                              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                                Observation Count
                              </div>
                              <div className="mt-1 text-sm font-semibold text-slate-950">
                                {formatCount(rows.length)}
                              </div>
                            </div>

                            <div className="min-w-0 rounded-xl border border-slate-200 bg-white px-3 py-2.5">
                              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                                Coverage Window
                              </div>
                              <div className="mt-1 text-xs font-medium leading-5 text-slate-800">
                                {validRows.length >= 2
                                  ? `${formatDateTime(firstTimestamp)} → ${formatDateTime(latestTimestamp)}`
                                  : "Temporal range not established"}
                              </div>
                            </div>

                            <div className="min-w-0 rounded-xl border border-slate-200 bg-white px-3 py-2.5">
                              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                                Opening Observation
                              </div>
                              <div className="mt-1 text-sm font-semibold text-slate-950">
                                {formatAnalyticalValue(
                                  Number(firstValue),
                                  measurement?.unit,
                                  measurement?.currency,
                                )}
                              </div>
                              <div className="mt-1 text-[9px] leading-4 text-slate-500">
                                {firstTimestamp ? formatDateTime(firstTimestamp) : "Timestamp not supplied"}
                              </div>
                            </div>

                            <div className="min-w-0 rounded-xl border border-slate-200 bg-white px-3 py-2.5">
                              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                                Latest Observation
                              </div>
                              <div className="mt-1 text-sm font-semibold text-slate-950">
                                {formatAnalyticalValue(
                                  Number(latestValue),
                                  measurement?.unit,
                                  measurement?.currency,
                                )}
                              </div>
                              <div className="mt-1 text-[9px] leading-4 text-slate-500">
                                {latestTimestamp ? formatDateTime(latestTimestamp) : "Timestamp not supplied"}
                              </div>
                            </div>
                          </div>

                          <div className="grid gap-2 border-t border-slate-200 bg-white p-3 sm:grid-cols-3">
                            <div>
                              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">Temporal Span</div>
                              <div className="mt-1 text-xs font-medium text-slate-800">{formattedSpan}</div>
                            </div>
                            <div>
                              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">Unit</div>
                              <div className="mt-1 text-xs font-medium text-slate-800">{humanizeAnalyticsUnit(measurement?.unit || measurement?.display_unit) || "Not supplied"}</div>
                            </div>
                            <div>
                              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">Analytical Owner</div>
                              <div className="mt-1 text-xs font-medium text-slate-800">{displayValue(measurement?.source || "DAS")}</div>
                            </div>
                          </div>

                          {!validRows.length ? (
                            <div className="border-t border-amber-200 bg-amber-50 px-3 py-2 text-[10px] leading-5 text-amber-900">
                              The materialized output contains structured observations, but canonical timestamps were not sufficient to establish a temporal coverage window.
                            </div>
                          ) : null}
                        </div>
                      );
                    };

                    const renderIntegritySeveritySummary = (value: unknown): ReactNode => {
                      const rows = readAnalyticalObservationRows(value)
                        .map((row) => ({
                          label: String(row.label ?? row.category ?? row.key ?? row.name ?? "Severity"),
                          value: Number(row.value ?? row.count ?? row.frequency ?? row.y ?? 0),
                        }))
                        .filter((row) => Number.isFinite(row.value));
                      const orderedLabels = ["Warning", "High", "Critical", "Fatal"];
                      const byLabel = new Map(rows.map((row) => [row.label.toLowerCase(), row.value]));
                      const normalizedRows = orderedLabels.map((label) => ({
                        label,
                        value: byLabel.get(label.toLowerCase()) ?? 0,
                      }));
                      const total = normalizedRows.reduce((sum, row) => sum + Math.max(0, row.value), 0);
                      const max = Math.max(1, ...normalizedRows.map((row) => Math.abs(row.value)));

                      return (
                        <div className="mt-2 rounded-xl border border-slate-200 bg-slate-50 p-3">
                          <div className="flex items-center justify-between gap-3">
                            <div className="text-[8px] font-semibold uppercase tracking-[0.14em] text-slate-400">Current alert counts</div>
                            <div className="text-[9px] font-semibold uppercase tracking-[0.1em] text-slate-500">{formatCount(total)} total</div>
                          </div>
                          <div className="mt-3 space-y-2">
                            {normalizedRows.map((row) => (
                              <div key={row.label} className="grid grid-cols-[60px_1fr_38px] items-center gap-2">
                                <div className="text-[10px] font-medium text-slate-700">{row.label}</div>
                                <div className="h-1.5 overflow-hidden rounded-full bg-slate-200">
                                  <div
                                    className="h-full rounded-full bg-slate-700"
                                    style={{ width: row.value > 0 ? `${Math.max(4, (row.value / max) * 100)}%` : "0%" }}
                                  />
                                </div>
                                <div className="text-right text-[10px] font-semibold tabular-nums text-slate-950">{formatCount(row.value)}</div>
                              </div>
                            ))}
                          </div>
                          <div className="mt-3 border-t border-slate-200 pt-2 text-[9px] leading-4 text-slate-500">
                            Canonical Integrity Monitor counts only; no alert inference is performed in the UI.
                          </div>
                        </div>
                      );
                    };

                    const renderGenericCard = ([key, value]: [string, unknown]) => {
                      const explicitState = analytics.domain_output_states?.[key];
                      const stateValue =
                        typeof explicitState === "string" && explicitState.trim()
                          ? explicitState.trim().toUpperCase()
                          : "STATE NOT MATERIALIZED";
                      const computed = stateValue === "COMPUTED" && value != null;
                      const measurement = readDASOutputMeasurement(analytics, key);
                      const outputLabel = labelize(measurement?.label?.trim() || key);
                      const outputSource = measurement?.source?.trim() || "DAS";
                      const normalizedOutputKey = normalizeOutputKey(key);
                      const isInstitutionalSeries = institutionalSeriesKey(normalizedOutputKey);
                      const isInstitutionalStructured = institutionalStructuredOutputKey(normalizedOutputKey);
                      const isInstitutionalCard = isInstitutionalSeries || isInstitutionalStructured;
                      const structuredOutput =
                        !isInstitutionalSeries &&
                        (Array.isArray(value) ||
                          isRecord(value) ||
                          (typeof value === "string" && readSerializedObservationPairs(value).length >= 2));
                      const compactSummary = formatDisplayText(compactDASOutputSummary(key, value, measurement));

                      const isReputationLargeProfile =
                        definition.claim_type === "REPUTATION" &&
                        REPUTATION_LARGE_ANALYTICS_KEYS.has(normalizedOutputKey);
                      const isReputationCompactMetric =
                        definition.claim_type === "REPUTATION" &&
                        (REPUTATION_COMPACT_ANALYTICS_KEYS.has(normalizedOutputKey) ||
                          REPUTATION_PRIMARY_METRIC_KEYS.has(normalizedOutputKey));
                      const cardMinHeight = isReputationLargeProfile
                        ? "min-h-[285px]"
                        : isReputationCompactMetric
                          ? "min-h-[165px]"
                          : "min-h-[230px]";

                      return (
                        <div
                          key={key}
                          className={`flex ${cardMinHeight} min-w-0 self-start flex-col overflow-hidden rounded-2xl border border-slate-300 bg-white p-4 shadow-sm ${analyticsCardLayoutClass(key)}`}
                        >
                          <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
                            <div className="min-w-0 flex-1 break-words pr-1 text-[10px] font-semibold uppercase leading-4 tracking-[0.12em] text-slate-500">
                              {outputLabel}
                            </div>
                            <div className="shrink-0">
                              <Badge
                                value={compactInstitutionalToken(stateValue)}
                                tone={
                                  stateValue === "COMPUTED"
                                    ? "success"
                                    : stateValue === "INSUFFICIENT" || stateValue === "UNKNOWN"
                                      ? "warning"
                                      : stateValue === "UNAVAILABLE"
                                        ? "neutral"
                                        : "info"
                                }
                              />
                            </div>
                          </div>

                          <div className={`mt-4 min-w-0 ${computed && !structuredOutput ? "text-2xl leading-8 font-semibold text-slate-950" : ""}`}>
                            {computed ? (
                              normalizedOutputKey === "account_context" ? (
                                <AccountContextCompactCard value={value} />
                              ) : normalizedOutputKey === "integrity_alert_severity_profile" ? (
                                renderIntegritySeveritySummary(value)
                              ) : normalizedOutputKey === "tvs_verification_quality" ? (
                                <TVSVerificationQualityCardValue value={value} />
                              ) : isInstitutionalCard ? (
                                <CompactAnalyticsMaterializationProfile
                                  value={value}
                                  measurement={measurement}
                                  outputKey={normalizedOutputKey}
                                />
                              ) : structuredOutput ? (
                                <>
                                  {renderDASObservationProfile(value, measurement) ?? (
                                    <div className="rounded-2xl border border-slate-200 bg-slate-50 px-3 py-3">
                                      <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-400">Canonical Structured Output</div>
                                      <div className="mt-1 text-sm font-semibold text-slate-950">Materialized structured data is available</div>
                                      <div className="mt-1 text-xs leading-5 text-slate-600">Open the observation detail to inspect the canonical values and timestamps.</div>
                                    </div>
                                  )}
                                  <StructuredAnalyticalValueDetails
                                    value={value}
                                    unit={measurement?.unit}
                                    currency={measurement?.currency}
                                    outputKey={key}
                                  />
                                </>
                              ) : (
                                <div className="break-words text-2xl font-semibold leading-8 text-slate-950">
                                  {compactSummary}
                                </div>
                              )
                            ) : (
                              <div className="space-y-2">
                                <div className="text-base font-semibold leading-6 text-slate-950">
                                  {
                                    stateValue === "INSUFFICIENT"
                                      ? "Insufficient qualifying evidence"
                                      : stateValue === "NOT_APPLICABLE"
                                        ? "Not applicable to this claim scope"
                                        : stateValue === "UNKNOWN" || stateValue === "STATE NOT MATERIALIZED"
                                          ? "Canonical state not resolved"
                                          : "Not available in this claim scope"
                                  }
                                </div>
                                {measurement?.limitations?.length ? (
                                  <div className="text-xs font-normal leading-5 text-slate-600">
                                    {measurement.limitations[0]}
                                  </div>
                                ) : null}
                              </div>
                            )}
                          </div>

                          <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-slate-100 pt-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-400">
                            <span>Owner · {labelize(displayInstitutionalSystemValue(outputSource))}</span>
                            <span>Unit · {labelize(measurement?.display_unit || measurement?.unit || "State")}</span>
                            {measurement?.currency ? <span>{measurement.currency}</span> : null}
                          </div>
                          {!explicitState ? (
                            <div className="mt-2 text-xs leading-5 text-amber-700">
                              The snapshot supplied an output value without an explicit canonical output state, so the UI will not infer COMPUTED.
                            </div>
                          ) : null}
                        </div>
                      );
                    };

                    const renderComplianceEliteMetricCard = ([key, value]: [string, unknown]): ReactNode => {
                      const explicitState = analytics.domain_output_states?.[key];
                      const stateValue =
                        typeof explicitState === "string" && explicitState.trim()
                          ? explicitState.trim().toUpperCase()
                          : "STATE NOT MATERIALIZED";
                      const measurement = readDASOutputMeasurement(analytics, key);
                      const labels: Record<string, string> = {
                        compliance_evidence_breadth: "Evidence Breadth",
                        provider_attribution_coverage: "Provider Attribution",
                        compliance_source_diversity: "Source Diversity",
                        compliance_control_surface_coverage: "Control Surface Coverage",
                        account_context_completeness: "Account Context Completeness",
                      };
                      const descriptions: Record<string, string> = {
                        compliance_evidence_breadth: "Observed canonical Compliance evidence classes across the bounded evidence surface.",
                        provider_attribution_coverage: "Claim-scoped evidence objects carrying explicit provider attribution.",
                        compliance_source_diversity: "Distinct explicitly named provider or broker values.",
                        compliance_control_surface_coverage: "Observed canonical analytical control surfaces.",
                        account_context_completeness: "Explicit account-context dimensions materialized by DAS.",
                      };
                      const computed = stateValue === "COMPUTED" && value != null;
                      return (
                        <div
                          key={key}
                          className="min-h-[165px] min-w-0 rounded-2xl border border-indigo-200 bg-white p-3.5 shadow-sm"
                        >
                          <div className="flex min-w-0 items-start justify-between gap-2">
                            <div className="min-w-0 break-words text-[9px] font-semibold uppercase leading-4 tracking-[0.11em] text-slate-500">
                              {labels[key] ?? labelize(key)}
                            </div>
                            <Badge
                              value={compactInstitutionalToken(stateValue)}
                              tone={computed ? "success" : "neutral"}
                            />
                          </div>
                          <div className="mt-4 text-2xl font-semibold tabular-nums text-slate-950">
                            {computed
                              ? formatAnalyticalValue(
                                  value,
                                  measurement?.unit,
                                  measurement?.currency,
                                )
                              : "Not available"}
                          </div>
                          <div className="mt-2.5 text-[9px] leading-4 text-slate-500">
                            {descriptions[key] ?? "Canonical DAS evidence-observability metric."}
                          </div>
                          <div className="mt-3 border-t border-slate-100 pt-2 text-[8px] font-semibold uppercase tracking-[0.1em] text-slate-400">
                            Owner · DAS
                          </div>
                        </div>
                      );
                    };

                    const renderIdentityIntelligence = (): ReactNode | null => {
                      const domainOutputs = analytics?.domain_outputs ?? {};
                      const coverage = domainOutputs["identity_evidence_coverage"];
                      const consistency = domainOutputs["identity_consistency"];
                      const concordance = domainOutputs["authentication_account_concordance"];
                      const graph = domainOutputs["identity_relationship_graph"];
                      const coverageState = String(analytics.domain_output_states?.["identity_evidence_coverage"] ?? "STATE NOT MATERIALIZED").toUpperCase();
                      const consistencyState = String(analytics.domain_output_states?.["identity_consistency"] ?? "STATE NOT MATERIALIZED").toUpperCase();
                      const concordanceState = String(analytics.domain_output_states?.["authentication_account_concordance"] ?? "STATE NOT MATERIALIZED").toUpperCase();
                      const graphState = String(analytics.domain_output_states?.["identity_relationship_graph"] ?? "STATE NOT MATERIALIZED").toUpperCase();

                      const hasIdentityOutput = [coverage, consistency, concordance, graph].some((item) => item != null);
                      if (!hasIdentityOutput) return null;

                      const coverageRecord = isRecord(coverage) ? coverage : {};
                      const coverageRatio = Number(coverageRecord.coverage_ratio);
                      const missingRequired = Array.isArray(coverageRecord.missing_required_evidence_classes)
                        ? coverageRecord.missing_required_evidence_classes.map(String)
                        : [];
                      const consistencyRecord = isRecord(consistency) ? consistency : {};
                      const conflicts = Array.isArray(consistencyRecord.conflicts) ? consistencyRecord.conflicts.filter(isRecord) : [];
                      const concordanceRecord = isRecord(concordance) ? concordance : {};
                      const relationshipRows = Array.isArray(concordanceRecord.relationships) ? concordanceRecord.relationships.filter(isRecord) : [];
                      const graphRecord = isRecord(graph) ? graph : {};
                      const graphNodes = Number(graphRecord.node_count ?? (Array.isArray(graphRecord.nodes) ? graphRecord.nodes.length : 0));
                      const graphEdges = Number(graphRecord.edge_count ?? (Array.isArray(graphRecord.edges) ? graphRecord.edges.length : 0));
                      const relationshipClasses = Array.isArray(graphRecord.relationship_classes) ? graphRecord.relationship_classes.map(String) : [];

                      return (
                        <section className="space-y-4 rounded-3xl border border-indigo-200 bg-indigo-50/60 p-6 shadow-sm">
                          <div className="flex flex-wrap items-start justify-between gap-4">
                            <div className="max-w-4xl">
                              <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-indigo-900">Identity Intelligence</div>
                              <h3 className="mt-2 text-2xl font-semibold tracking-tight text-indigo-950">Canonical Identity analytics</h3>
                              <p className="mt-2 text-sm leading-6 text-indigo-950">
                                Identity intelligence below is rendered from canonical DAS outputs. It reports explicit evidence coverage, explicit attribute conflicts, explicit authentication-to-account concordance, and the explicit relationship topology without inferring ownership or relationships.
                              </p>
                            </div>
                            <Badge value="DAS · IDENTITY" tone="info" />
                          </div>

                          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
                            <div className="rounded-2xl border border-slate-200 bg-white p-4">
                              <div className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Identity Evidence Coverage</div>
                              <div className="mt-2 text-2xl font-semibold text-slate-950">
                                {coverageState === "COMPUTED" && Number.isFinite(coverageRatio) ? `${(coverageRatio * 100).toFixed(1)}%` : "Not established"}
                              </div>
                              <div className="mt-1 text-xs leading-5 text-slate-600">Required evidence classes observed in the claim-scoped canonical evidence universe.</div>
                              {missingRequired.length ? <div className="mt-3 flex flex-wrap gap-2">{missingRequired.map((item) => <MiniTag key={item} value={`Missing · ${labelize(item)}`} tone="warning" />)}</div> : null}
                            </div>

                            <div className="rounded-2xl border border-slate-200 bg-white p-4">
                              <div className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Identity Consistency</div>
                              <div className="mt-2 text-2xl font-semibold text-slate-950">
                                {consistencyState === "COMPUTED" && isRecord(consistency) ? (consistencyRecord.consistent === true ? "CONSISTENT" : `${formatCount(conflicts.length)} CONFLICT${conflicts.length === 1 ? "" : "S"}`) : "Not established"}
                              </div>
                              <div className="mt-1 text-xs leading-5 text-slate-600">Explicit provider, platform, environment, account-scope and account-name contradictions only.</div>
                              {conflicts.length ? (
                                <div className="mt-3 space-y-2">
                                  {conflicts.slice(0, 4).map((conflict, index) => (
                                    <div key={`${String(conflict.attribute ?? "conflict")}-${index}`} className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] leading-4 text-amber-900">
                                      <span className="font-semibold">{labelize(String(conflict.attribute ?? "Identity attribute"))}:</span> {Array.isArray(conflict.values) ? conflict.values.map(String).join(" · ") : "Explicit conflict"}
                                    </div>
                                  ))}
                                </div>
                              ) : null}
                            </div>

                            <div className="rounded-2xl border border-slate-200 bg-white p-4">
                              <div className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Authentication → Account Concordance</div>
                              <div className="mt-2 text-2xl font-semibold text-slate-950">
                                {concordanceState === "COMPUTED" && isRecord(concordance) ? `${formatCount(Number(concordanceRecord.concordant_count ?? 0))} concordant` : "Not established"}
                              </div>
                              <div className="mt-1 text-xs leading-5 text-slate-600">Evaluates only explicit authentication/account references; matching names or providers do not create a relationship.</div>
                              {concordanceState === "COMPUTED" ? <div className="mt-3 grid grid-cols-3 gap-2 text-[10px]">
                                <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-2 py-2 text-emerald-900">Concordant<br /><span className="text-sm font-semibold">{formatCount(Number(concordanceRecord.concordant_count ?? 0))}</span></div>
                                <div className="rounded-lg border border-amber-200 bg-amber-50 px-2 py-2 text-amber-900">Discordant<br /><span className="text-sm font-semibold">{formatCount(Number(concordanceRecord.discordant_count ?? 0))}</span></div>
                                <div className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-2 text-slate-700">Unresolved<br /><span className="text-sm font-semibold">{formatCount(Number(concordanceRecord.unresolved_count ?? 0))}</span></div>
                              </div> : null}
                            </div>

                            <div className="rounded-2xl border border-slate-200 bg-white p-4">
                              <div className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Identity Relationship Graph</div>
                              <div className="mt-2 text-2xl font-semibold text-slate-950">
                                {graphState === "COMPUTED" && graphEdges > 0 ? `${formatCount(graphEdges)} explicit edges` : "No explicit edges"}
                              </div>
                              <div className="mt-1 text-xs leading-5 text-slate-600">Only canonical evidence relationships are rendered. No inferred graph edges are created.</div>
                              {graphState === "COMPUTED" && graphEdges > 0 ? <div className="mt-3 flex flex-wrap gap-2">
                                <MiniTag value={`${formatCount(graphNodes)} nodes`} tone="info" />
                                {relationshipClasses.slice(0, 6).map((item) => <MiniTag key={item} value={labelize(item)} tone="neutral" />)}
                              </div> : null}
                            </div>
                          </div>

                          {relationshipRows.length ? (
                            <details className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
                              <summary className="cursor-pointer list-none border-b border-slate-200 px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-600">Explicit authentication relationships · {formatCount(relationshipRows.length)}</summary>
                              <div className="divide-y divide-slate-100">
                                {relationshipRows.slice(0, 12).map((row, index) => (
                                  <div key={`${String(row.authentication_id ?? row.authentication ?? "authentication")}-${index}`} className="grid gap-2 px-4 py-3 md:grid-cols-[1.2fr_1fr_1fr]">
                                    <div><div className="text-[9px] uppercase tracking-[0.1em] text-slate-400">Authentication</div><div className="mt-1 text-xs font-semibold text-slate-900">{String(row.authentication_id ?? row.authentication ?? "Not supplied")}</div></div>
                                    <div><div className="text-[9px] uppercase tracking-[0.1em] text-slate-400">Account reference</div><div className="mt-1 text-xs font-semibold text-slate-900">{Array.isArray(row.account_references) ? row.account_references.map(String).join(" · ") : String(row.account_reference ?? "Not supplied")}</div></div>
                                    <div><div className="text-[9px] uppercase tracking-[0.1em] text-slate-400">State</div><div className="mt-1 text-xs font-semibold text-slate-900">{String(row.state ?? "UNRESOLVED")}</div></div>
                                  </div>
                                ))}
                              </div>
                            </details>
                          ) : null}
                        </section>
                      );
                    };

                    const identityIntelligence = renderIdentityIntelligence();

                    const renderTableOutput = ([key, value]: [string, unknown]) => {
                      const explicitState = analytics.domain_output_states?.[key];
                      const stateValue =
                        typeof explicitState === "string" && explicitState.trim()
                          ? explicitState.trim().toUpperCase()
                          : "STATE NOT MATERIALIZED";
                      const computed = stateValue === "COMPUTED" && value != null;

                      if (key === "subjects") {
                        return (
                          <SubjectOutput
                            key={key}
                            value={value}
                            stateValue={stateValue}
                            computed={computed}
                            explicitState={Boolean(explicitState)}
                          />
                        );
                      }

                      if (key === "authority") {
                        return (
                          <AuthorityOutput
                            key={key}
                            value={value}
                            stateValue={stateValue}
                            computed={computed}
                            explicitState={Boolean(explicitState)}
                          />
                        );
                      }

                      return (
                        <UnavailableNotice
                          title={`Unsupported structured output: ${labelize(key)}`}
                          detail="This structured output is owned by a dedicated presentation section and is not rendered as a generic analytics card."
                        />
                      );
                    };

                    const smallCards = outputEntries.filter(([key]) =>
                      smallCardKeys.has(key),
                    );
                    const tableOutputs = outputEntries.filter(([key]) =>
                      tableKeys.has(key),
                    );
                    const institutionalVerdict = analytics.domain_outputs[
                      "institutional_diligence_verdict"
                    ];
                    const institutionalInterpretation =
                      analytics.domain_outputs["institutional_diligence_interpretation"];
                    const institutionalBlockingConditions =
                      analytics.domain_outputs["verdict_blocking_conditions"];
                    const institutionalVerdictState =
                      analytics.domain_output_states?.["institutional_diligence_verdict"];
                    const institutionalVerdictVisible = Object.prototype.hasOwnProperty.call(
                      analytics.domain_outputs,
                      "institutional_diligence_verdict",
                    );

                    const transparencyProfileEntries =
                      definition.claim_type === "TRANSPARENCY"
                        ? outputEntries.filter(([key]) =>
                            TRANSPARENCY_PROFILE_KEYS.has(normalizeOutputKey(key)),
                          )
                        : [];

                    const transparencyProfileKeySet = new Set(
                      transparencyProfileEntries.map(([key]) => normalizeOutputKey(key)),
                    );

                    const reputationProfileEntries =
                      definition.claim_type === "REPUTATION"
                        ? outputEntries.filter(([key]) => {
                            const normalized = normalizeOutputKey(key);
                            return (
                              (REPUTATION_PROFILE_KEYS.has(normalized) || normalized === "external_validation") &&
                              normalized !== "reputation_relationship_graph"
                            );
                          })
                        : [];
                    const reputationPrimaryMetricEntries =
                      definition.claim_type === "REPUTATION"
                        ? outputEntries.filter(([key]) =>
                            REPUTATION_PRIMARY_METRIC_KEYS.has(normalizeOutputKey(key)),
                          )
                        : [];
                    const reputationCardOrder: Record<string, number> = {
                      reputation_evidence_coverage_profile: 0,
                      reputation_signal_composition_profile: 1,
                      reputation_source_profile: 2,
                      external_validation: 3,
                      reputation_temporal_profile: 4,
                    };
                    const reputationProfilePresentationEntries = [...reputationProfileEntries].sort(
                      (a, b) =>
                        (reputationCardOrder[normalizeOutputKey(a[0])] ?? 99) -
                        (reputationCardOrder[normalizeOutputKey(b[0])] ?? 99),
                    );
                    const reputationPrimaryMetricOrder: Record<string, number> = {
                      review_count: 0,
                      reference_count: 1,
                      external_validation_count: 2,
                      counterparty_score: 3,
                    };
                    const reputationPrimaryMetricPresentationEntries = [...reputationPrimaryMetricEntries].sort(
                      (a, b) =>
                        (reputationPrimaryMetricOrder[normalizeOutputKey(a[0])] ?? 99) -
                        (reputationPrimaryMetricOrder[normalizeOutputKey(b[0])] ?? 99),
                    );
                    const reputationProfileKeySet = new Set(
                      reputationProfileEntries.map(([key]) => normalizeOutputKey(key)),
                    );
                    const reputationPrimaryMetricKeySet = new Set(
                      reputationPrimaryMetricEntries.map(([key]) => normalizeOutputKey(key)),
                    );
                    const otherOutputs = outputEntries.filter(
                      ([key]) =>
                        !smallCardKeys.has(key) &&
                        !tableKeys.has(key) &&
                        !evidenceContextKeys.has(key) &&
                        !institutionalVerdictKeys.has(key) &&
                        !identityDedicatedKeys.has(key) &&
                        !infrastructureVisualizationKeys.has(key) &&
                        !transparencyProfileKeySet.has(normalizeOutputKey(key)) &&
                        !complianceEliteKeySet.has(key) &&
                        !reputationProfileKeySet.has(normalizeOutputKey(key)) &&
                        !reputationPrimaryMetricKeySet.has(normalizeOutputKey(key)),
                    );

                    return (
                      <div className="space-y-5">
                        {institutionalVerdictVisible ? (
                          <div className="rounded-2xl border border-slate-300 bg-white p-6 shadow-sm">
                            <div className="flex flex-wrap items-center justify-between gap-3">
                              <div>
                                <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                                  Institutional Diligence Verdict
                                </div>
                                <div className="mt-2 text-2xl font-semibold text-slate-950">
                                  {displayValue(
                                    institutionalVerdict == null
                                      ? "No canonical value"
                                      : String(institutionalVerdict),
                                  )}
                                </div>
                              </div>
                              <Badge
                                value={displayValue(
                                  String(institutionalVerdictState ?? "STATE NOT MATERIALIZED"),
                                )}
                                tone={
                                  institutionalVerdictState === "COMPUTED"
                                    ? "success"
                                    : "neutral"
                                }
                              />
                            </div>

                            {institutionalInterpretation != null ? (
                              <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm leading-6 text-slate-700">
                                {displayInstitutionalSystemValue(
                                  String(institutionalInterpretation),
                                )}
                              </div>
                            ) : null}

                            {Array.isArray(institutionalBlockingConditions) &&
                            institutionalBlockingConditions.length ? (
                              <div className="mt-4">
                                <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                                  Blocking Conditions
                                </div>
                                <div className="mt-2 flex flex-wrap gap-2">
                                  {institutionalBlockingConditions.map((condition) => (
                                    <span
                                      key={displayInstitutionalSystemValue(condition)}
                                      className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] font-medium text-amber-900"
                                    >
                                      {labelize(
                                        displayInstitutionalSystemValue(condition),
                                      )}
                                    </span>
                                  ))}
                                </div>
                              </div>
                            ) : (
                              <div className="mt-4 text-xs text-slate-600">
                                No blocking conditions were reported by the canonical DD analytics state.
                              </div>
                            )}
                          </div>
                        ) : null}
                        {identityIntelligence}

                        {reputationProfileEntries.length || reputationPrimaryMetricEntries.length ? (
                          <section className="space-y-3">
                            <div className="flex flex-wrap items-center justify-between gap-3">
                              <div>
                                <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                                  Reputation Analytical Surface
                                </div>
                                <div className="mt-1 max-w-4xl text-xs leading-5 text-slate-600">
                                  Structured Reputation profiles use a two-column reading surface; compact counts and explicit state outputs remain single-column metrics. The grouping changes presentation only and does not alter canonical DAS values.
                                </div>
                              </div>
                              <Badge
                                value={`${formatCount(reputationProfileEntries.length + reputationPrimaryMetricEntries.length)} outputs`}
                                tone="info"
                              />
                            </div>

                            {reputationProfilePresentationEntries.some(([key]) =>
                              REPUTATION_LARGE_ANALYTICS_KEYS.has(normalizeOutputKey(key)),
                            ) ? (
                              <div className="grid items-start gap-4 md:grid-cols-2 xl:grid-cols-4">
                                {reputationProfilePresentationEntries
                                  .filter(([key]) =>
                                    REPUTATION_LARGE_ANALYTICS_KEYS.has(normalizeOutputKey(key)),
                                  )
                                  .map(([key, value]) => renderGenericCard([key, value]))}
                              </div>
                            ) : null}

                            {reputationPrimaryMetricEntries.length ? (
                              <div className="grid items-start gap-3 md:grid-cols-2 xl:grid-cols-4">
                                {reputationPrimaryMetricPresentationEntries.map(([key, value]) =>
                                  renderGenericCard([key, value]),
                                )}
                              </div>
                            ) : null}

                            {reputationProfileEntries.some(([key]) =>
                              REPUTATION_COMPACT_ANALYTICS_KEYS.has(normalizeOutputKey(key)),
                            ) ? (
                              <div className="grid items-start gap-3 md:grid-cols-2 xl:grid-cols-4">
                                {reputationProfilePresentationEntries
                                  .filter(([key]) =>
                                    REPUTATION_COMPACT_ANALYTICS_KEYS.has(normalizeOutputKey(key)),
                                  )
                                  .map(([key, value]) => renderGenericCard([key, value]))}
                              </div>
                            ) : null}
                          </section>
                        ) : null}

                        {complianceEliteEntries.length ? (
                          <section className="space-y-3">
                            <div className="flex flex-wrap items-center justify-between gap-3">
                              <div>
                                <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                                  Compliance Elite Analytics
                                </div>
                                <div className="mt-1 text-xs leading-5 text-slate-600">
                                  Evidence-observability metrics for the canonical Compliance claim. These measures describe explicit evidence coverage and context depth; they are not legal or regulatory compliance scores.
                                </div>
                              </div>
                              <Badge
                                value={`${formatCount(complianceEliteEntries.length)} elite metrics`}
                                tone="info"
                              />
                            </div>
                            <div className="grid items-start gap-3 md:grid-cols-2 xl:grid-cols-5">
                              {complianceEliteEntries.map((entry) =>
                                renderComplianceEliteMetricCard(entry),
                              )}
                            </div>
                          </section>
                        ) : null}

                        {smallCards.length ? (
                          <div className="grid items-start gap-5 md:grid-cols-2 xl:grid-cols-4">
                            {smallCards.map(([key, value]) =>
                              renderGenericCard([key, value]),
                            )}
                          </div>
                        ) : null}

                        {tableOutputs.length ? (
                          <div className="space-y-5">
                            {tableOutputs.map(([key, value]) =>
                              renderTableOutput([key, value]),
                            )}
                          </div>
                        ) : null}

                        {transparencyProfileEntries.length ? (
                          <section className="space-y-3">
                            <div className="flex flex-wrap items-center justify-between gap-3">
                              <div>
                                <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                                  Transparency Evidence Profiles
                                </div>
                                <div className="mt-1 text-xs leading-5 text-slate-600">
                                  Dedicated claim-scoped transparency profiles are arranged as a single institutional comparison surface.
                                </div>
                              </div>
                              <Badge
                                value={`${formatCount(transparencyProfileEntries.length)} profiles`}
                                tone="info"
                              />
                            </div>
                            <div className="grid items-start gap-5 lg:grid-cols-2 xl:grid-cols-3">
                              {transparencyProfileEntries.map(([key, value]) =>
                                renderGenericCard([key, value]),
                              )}
                            </div>
                          </section>
                        ) : null}

                        {otherOutputs.length ? (
                          <div className="grid items-start gap-5 md:grid-cols-2 xl:grid-cols-4">
                            {otherOutputs.map(([key, value]) =>
                              renderGenericCard([key, value]),
                            )}
                          </div>
                        ) : null}
                      </div>
                    );
                  })()}
                </div>
              ) : null}

              {!performance?.available && !(analytics?.domain_outputs && Object.keys(analytics.domain_outputs).length) ? (
                <UnavailableNotice
                  title="No analytics currently computable"
                  detail="The current claim-scoped evidence does not expose a materialized TPS or DAS analytic output for this version."
                />
              ) : null}

              <div className="mt-5 grid gap-3 md:grid-cols-3">
                <Metric
                  label="Analytical Coverage"
                  value={analytics?.analytical_coverage_ratio == null ? "Not available" : formatRatio(analytics.analytical_coverage_ratio)}
                  detail="Computed DAS outputs divided by materialized DAS output states."
                />
                <Metric
                  label="Computed Outputs"
                  value={formatValue(
                    Object.values(analytics?.domain_output_states ?? {}).filter(
                      (state) => String(state).toUpperCase() === "COMPUTED",
                    ).length,
                  )}
                  detail="DAS states whose canonical state is COMPUTED."
                />
                <Metric
                  label="Unavailable Outputs"
                  value={formatValue(analytics?.domain_unavailable_count)}
                  detail="DAS states reported as UNAVAILABLE."
                />
              </div>
              <div className="mt-3 grid gap-3 md:grid-cols-3">
                <Metric
                  label="Insufficient Outputs"
                  value={formatValue(analytics?.domain_insufficient_count)}
                  detail="DAS states reported as INSUFFICIENT."
                />
                <Metric
                  label="Not Applicable"
                  value={formatValue(analytics?.domain_not_applicable_count)}
                  detail="DAS states reported as NOT APPLICABLE."
                />
                <Metric
                  label="Unknown Outputs"
                  value={formatValue(analytics?.domain_unknown_count)}
                  detail="DAS states whose canonical state is unresolved."
                />
              </div>

              <div className="mt-5 rounded-2xl border border-slate-300 bg-slate-100 p-4 shadow-sm">
                <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
                  Analytical basis
                </div>
                <div className="mt-2 text-sm leading-6 text-slate-700">
                  TPS remains the owner of trading-performance statistics. DAS computes only deterministic analytics applicable to the canonical claim type and the evidence available inside that claim scope. UCS transports and presents those already-computed states.
                </div>
                {analytics?.limitations?.length ? (
                  <div className="mt-3 text-xs leading-5 text-slate-600">
                    Limitations: {analytics.limitations.join(" ")}
                  </div>
                ) : null}
              </div>
            </>
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="I" title="Governance">
        <Panel
          title="Lifecycle, Lineage and Publication"
          description="Governance facts are claim-owned; additional governance state is shown only when materialized."
        >
          <DefinitionGrid
            entries={[
              ["Lifecycle", displayValue(definition.lifecycle.lifecycle)],
              ["Visibility", displayValue(definition.lifecycle.visibility)],
              ["Mutable", definition.lifecycle.mutable ? "Yes" : "No"],
              ["Terminal", definition.lifecycle.terminal ? "Yes" : "No"],
              ["System Version", UI_SYSTEM_VERSION],
              ["Root Claim", formatValue(definition.identity.root_claim_id)],
              ["Parent Claim", formatValue(definition.identity.parent_claim_id)],
              ["Created By", definition.created_by ?? "Not available"],
              ["Verified By", definition.verified_by ?? "Not available"],
              ["Published By", definition.published_by ?? "Not available"],
              ["Locked By", definition.locked_by ?? "Not available"],
              ["Verified At", formatDateTime(definition.verified_at)],
              ["Published At", formatDateTime(definition.published_at)],
              ["Locked At", formatDateTime(definition.locked_at)],
            ]}
          />

        </Panel>
      </Chapter>

      <Chapter number="J" title="Relationships">
        <Panel
          title="Relationship Intelligence"
          description="How this claim connects evidence, analytical systems, institutional decisions and downstream consumers. The semantic relationship state is canonical; this view translates it into an institutional reading without changing the underlying graph."
        >
          {(() => {
            const relationshipEdges = Array.isArray(relationships?.relationship_edges)
              ? relationships.relationship_edges.filter(
                  (item): item is Record<string, unknown> =>
                    Boolean(item && typeof item === "object"),
                )
              : [];
            const sourceNodes = Array.isArray(relationships?.source_nodes)
              ? relationships.source_nodes.filter(
                  (item): item is Record<string, unknown> =>
                    Boolean(item && typeof item === "object"),
                )
              : [];
            const processingNodes = Array.isArray(relationships?.processing_nodes)
              ? relationships.processing_nodes.filter(
                  (item): item is Record<string, unknown> =>
                    Boolean(item && typeof item === "object"),
                )
              : [];
            const consumers = Array.isArray(relationships?.institutional_consumers)
              ? relationships.institutional_consumers.map(displayInstitutionalSystemValue).filter(Boolean)
              : [];
            const intendedConsumers = definition.consumers?.intended_consumers ?? [];
            const primaryOutputs =
              definition.output_profile?.primary_outputs ?? [];
            const sourceDomains =
              definition.output_profile?.source_domains ?? [];

            const relationshipText = (edge: Record<string, unknown>) =>
              String(edge.relationship ?? edge.type ?? "")
                .trim()
                .toUpperCase();

            const edgeEndpoint = (
              edge: Record<string, unknown>,
              side: "source" | "target",
            ): string => {
              const raw =
                side === "source"
                  ? edge.source ?? edge.from ?? edge.subject
                  : edge.target ?? edge.to ?? edge.object;
              return String(raw ?? "").trim();
            };

            const semanticLabel = (raw: unknown): string => {
              const value = String(raw ?? "")
                .trim()
                .replace(/^DECISION:/i, "")
                .replace(/^CLAIM:/i, "")
                .replace(/[_-]+/g, " ")
                .replace(/\s+/g, " ");
              return displayValue(value);
            };

            const decisionSupportEdges = relationshipEdges.filter((edge) =>
              relationshipText(edge).includes("SUPPORTS DECISION DIMENSION"),
            );
            const dependencyEdges = relationshipEdges.filter((edge) =>
              relationshipText(edge).includes("DEPENDS ON"),
            );

            const dedupeLabels = (items: string[]) =>
              Array.from(new Set(items.filter(Boolean)));

            const decisionAreas = dedupeLabels(
              decisionSupportEdges.map((edge) =>
                semanticLabel(edgeEndpoint(edge, "target")),
              ),
            );

            const dependencyAreas = dedupeLabels(
              dependencyEdges.map((edge) =>
                semanticLabel(edgeEndpoint(edge, "target")),
              ),
            );

            const processingOwnerDescription = (raw: unknown): string => {
              const key = String(raw ?? "").trim().toUpperCase();
              const descriptions: Record<string, string> = {
                CNS: "Canonical normalization and shared calculation context.",
                TPS: "Trading-performance measurements and trading population analytics.",
                DAS: "Non-TPS domain analytics and claim-scoped analytical outputs.",
                "EVIDENCE REASONING":
                  "Evidence reconciliation, dependency and conflict reasoning.",
                TVS: "Claim-specific verification authority and verification state.",
                CIL: "Bounded claim-level interpretation and decision-context intelligence.",
              };
              return (
                descriptions[key] ??
                "Materialized processing or verification owner represented by the canonical relationship state."
              );
            };

            const outputOwner = (raw: unknown): string => {
              const normalized = String(raw ?? "")
                .trim()
                .toLowerCase()
                .replace(/[_/→-]+/g, " ");

              if (
                normalized.includes("execution") ||
                normalized.includes("trade") ||
                normalized.includes("position") ||
                normalized.includes("performance") ||
                normalized.includes("strategy")
              ) {
                return "TPS / Trading analytics";
              }

              return "Claim contract / declared downstream surface";
            };

            const sourceCount = sourceNodes.length;
            const processorCount = processingNodes.length;
            const consumerCount =
              consumers.length || definition.output_profile?.primary_consumers?.length || 0;

            return (
              <div className="space-y-5">
                <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
                  <Metric
                    label="Institutional Consumers"
                    value={String(consumerCount)}
                    detail="Declared or materialized downstream institutional audiences."
                  />
                  <Metric
                    label="Explicit Relationships"
                    value={String(relationshipEdges.length)}
                    detail="Canonical semantic relationships attached to this claim."
                  />
                  <Metric
                    label="Source Groups"
                    value={String(sourceCount)}
                    detail="Materialized acquisition/source relationship nodes."
                  />
                  <Metric
                    label="Processing Owners"
                    value={String(processorCount)}
                    detail="Materialized processing and verification owners."
                  />
                </div>

                <div className="grid gap-5 lg:grid-cols-2">
                  <section className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
                    <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">
                      Decision support
                    </div>
                    <div className="mt-2 text-sm leading-6 text-slate-700">
                      These are the decision areas that the canonical relationship
                      state explicitly connects this claim to.
                    </div>

                    <div className="mt-4 space-y-2">
                      {decisionAreas.length ? (
                        decisionAreas.map((area) => (
                          <div
                            key={area}
                            className="rounded-xl border border-blue-200 bg-blue-50/60 px-4 py-3"
                          >
                            <div className="text-sm font-semibold text-slate-950">
                              {area}
                            </div>
                            <div className="mt-1 text-xs leading-5 text-slate-600">
                              This claim has an explicit SUPPORTS DECISION DIMENSION
                              relationship to this institutional decision area.
                            </div>
                          </div>
                        ))
                      ) : (
                        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">
                          No explicit decision-support relationships are currently
                          materialized.
                        </div>
                      )}
                    </div>
                  </section>

                  <section className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
                    <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">
                      Evidence dependencies
                    </div>
                    <div className="mt-2 text-sm leading-6 text-slate-700">
                      Canonical evidence domains that this claim explicitly depends
                      on. The view does not infer dependencies from analytics.
                    </div>

                    <div className="mt-4 grid gap-2 sm:grid-cols-2">
                      {dependencyAreas.length ? (
                        dependencyAreas.map((area) => (
                          <div
                            key={area}
                            className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3"
                          >
                            <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                              Depends on
                            </div>
                            <div className="mt-1 text-sm font-semibold text-slate-900">
                              {area}
                            </div>
                          </div>
                        ))
                      ) : (
                        <div className="sm:col-span-2 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">
                          No explicit evidence dependencies are currently materialized.
                        </div>
                      )}
                    </div>
                  </section>
                </div>

                <div className="grid gap-5 lg:grid-cols-2">
                  <section className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
                    <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">
                      Processing ownership
                    </div>
                    <div className="mt-2 text-sm leading-6 text-slate-700">
                      The canonical systems below own the corresponding processing,
                      analytics, reasoning or verification state.
                    </div>
                    <div className="mt-4 space-y-2">
                      {processingNodes.length ? (
                        processingNodes.map((node, index) => {
                          const owner = displayValue(
                            node.id ?? node.label ?? "Processing owner",
                          );
                          const state = displayValue(node.state ?? "STATE");
                          const normalizedState = state.toUpperCase();
                          const tone =
                            ["MATERIALIZED", "COMPUTED", "ESTABLISHMENT_READY", "SUPPORTED"].includes(
                              normalizedState,
                            )
                              ? ("success" as const)
                              : ["LIMITED", "INSUFFICIENT", "INCONCLUSIVE", "NOT_MATERIALIZED"].includes(
                                    normalizedState,
                                  )
                                ? ("warning" as const)
                                : ("neutral" as const);

                          return (
                            <div
                              key={`${owner}-${index}`}
                              className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3"
                            >
                              <div className="flex items-start justify-between gap-3">
                                <div className="min-w-0">
                                  <div className="text-sm font-semibold text-slate-950">
                                    {owner}
                                  </div>
                                  <div className="mt-1 text-xs leading-5 text-slate-600">
                                    {processingOwnerDescription(owner)}
                                  </div>
                                </div>
                                <Badge value={state} tone={tone} />
                              </div>
                            </div>
                          );
                        })
                      ) : (
                        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">
                          No processing-owner relationships are currently materialized.
                        </div>
                      )}
                    </div>
                  </section>

                  <section className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
                    <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">
                      Downstream consumers
                    </div>
                    <div className="mt-2 text-sm leading-6 text-slate-700">
                      Institutional consumers are shown as declared or materialized
                      relationships. TTL does not infer consumers that the claim
                      contract does not state.
                    </div>
                    <div className="mt-4 space-y-2">
                      {(consumers.length ? consumers : intendedConsumers.map(displayInstitutionalSystemValue)).length ? (
                        (consumers.length ? consumers : intendedConsumers.map(displayInstitutionalSystemValue)).map(
                          (consumer) => (
                            <div
                              key={consumer}
                              className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3"
                            >
                              <span className="text-sm font-semibold text-slate-900">
                                {consumer}
                              </span>
                              <Badge
                                value={consumers.length ? "MATERIALIZED CONSUMER" : "DECLARED CONSUMER"}
                                tone={consumers.length ? "success" : "info"}
                              />
                            </div>
                          ),
                        )
                      ) : (
                        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">
                          No institutional consumers are currently declared or materialized.
                        </div>
                      )}
                    </div>
                  </section>
                </div>

                <section className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">
                        Governed outputs
                      </div>
                      <div className="mt-2 text-sm leading-6 text-slate-700">
                        Primary outputs declared by the claim contract, with their
                        canonical analytical ownership shown where the V2 architecture
                        defines it.
                      </div>
                    </div>
                    <MiniTag
                      value={`${primaryOutputs.length} declared outputs`}
                      tone="info"
                    />
                  </div>

                  <div className="mt-4 grid gap-2 md:grid-cols-2">
                    {primaryOutputs.length ? (
                      primaryOutputs.map((output) => (
                        <div
                          key={output}
                          className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3"
                        >
                          <div className="flex items-start justify-between gap-3">
                            <div className="min-w-0">
                              <div className="text-sm font-semibold text-slate-950">
                                {displayValue(output)}
                              </div>
                              <div className="mt-1 text-xs text-slate-500">
                                Owner · {outputOwner(output)}
                              </div>
                            </div>
                            <Badge value="CONTRACT DECLARED" tone="info" />
                          </div>
                        </div>
                      ))
                    ) : (
                      <div className="md:col-span-2 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">
                        No primary outputs are declared by the current claim definition.
                      </div>
                    )}
                  </div>
                </section>

                <section className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
                  <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">
                    Source and processing lineage
                  </div>
                  <div className="mt-2 text-sm leading-6 text-slate-700">
                    Source domains identify where institutional context is declared
                    to originate. Processing owners identify where materialized
                    state is produced or verified.
                  </div>
                  <div className="mt-4 grid gap-5 lg:grid-cols-2">
                    <div>
                      <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                        Source domains
                      </div>
                      <div className="mt-2 flex flex-wrap gap-2">
                        {sourceDomains.length ? (
                          sourceDomains.map((item) => (
                            <MiniTag key={item} value={item} tone="neutral" />
                          ))
                        ) : (
                          <span className="text-sm text-slate-500">
                            No source domains declared.
                          </span>
                        )}
                      </div>
                    </div>
                    <div>
                      <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                        Relationship pattern
                      </div>
                      <div className="mt-2 rounded-xl border border-blue-200 bg-blue-50/60 px-4 py-3 text-sm leading-6 text-slate-700">
                        {relationshipEdges.length
                          ? `${relationshipEdges.length} canonical relationship edges connect this claim to its declared decision areas, evidence dependencies, processing owners and downstream consumers.`
                          : "No canonical relationship edges are currently materialized."}
                      </div>
                    </div>
                  </div>
                </section>

                {definition.claim_type !== "REPUTATION" ? (
                  <details className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
                    <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4">
                      <div>
                        <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                          Canonical relationship detail
                        </div>
                        <div className="mt-1 text-sm font-semibold text-slate-950">
                          Expand exact materialized relationship record
                        </div>
                        <div className="mt-1 text-xs leading-5 text-slate-500">
                          For auditors and forensic reviewers. The canonical edge and
                          node records below are not reinterpreted by the browser.
                        </div>
                      </div>
                      <span className="shrink-0 rounded-full border border-slate-300 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-600">
                        {relationshipEdges.length} edges
                      </span>
                    </summary>
                    <div className="border-t border-slate-200 p-5">
                      {!materialized ? planeBNotice : <RelationshipRecordSection value={relationships} />}
                    </div>
                  </details>
                ) : null}
              </div>
            );
          })()}
        </Panel>
      </Chapter>

      <Chapter number="K" title="Public Trust">
        <Panel
          title="Public Trust Posture"
          description="Public exposure remains governed by lifecycle, visibility, disclosure class, reliance class and materialized public-trust state."
        >
          <DefinitionGrid
            entries={[
              ["Visibility", displayValue(definition.lifecycle.visibility)],
              [
                "Disclosure Class",
                definition.consumers?.disclosure_class ?? "Not available",
              ],
              [
                "Reliance Class",
                definition.consumers?.reliance_class ?? "Not available",
              ],
              [
                "Portability",
                definition.consumers?.portability ?? "Not available",
              ],
            ]}
          />
          {!materialized ? planeBNotice : null}
          {materialized ? (
            <>
              <PublicTrustIntelligence value={publicTrust} claimIntelligence={claimIntelligence} />
            </>
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="L" title="Governance History">
        <Panel
          title="Audit Timeline, Reviews, Challenges and Approvals"
          description="This chapter never fabricates history. Only materialized governance-history records are rendered."
        >
          {!materialized ? planeBNotice : null}
          {materialized ? (
            <GovernanceHistorySection value={history} />
          ) : null}
        </Panel>
      </Chapter>

      <Panel
        title="Canonical UCS Composition"
        description="The page/report composition is defined by UCS and identifies which domain owns each information field."
      >
        <ChapterAvailability
          chapterNames={(composition?.chapters ?? []).map(displayValue)}
        />
        <div className="mt-5 grid gap-4 lg:grid-cols-2">
          <DefinitionGrid
            entries={[
              ["Composition Title", composition?.title ?? "Not available"],
              ["Composition Purpose", composition?.purpose ?? "Not available"],
              [
                "Primary Outputs",
                joinValues(composition?.primary_outputs),
              ],
              [
                "Institutional Consumers",
                joinValues(composition?.primary_consumers),
              ],
              [
                "Source Domains",
                joinValues(composition?.source_domains),
              ],
            ]}
          />
          <MaterializationMetadata
            state={state}
            workspaceId={workspaceId}
            claimId={claimId}
            claimType={claimType}
            versionNumber={versionNumber}
          />
        </div>
      </Panel>

      <InternalNavigation
        workspaceId={workspaceId}
        claimId={claimId}
        claimType={claimType}
        versionNumber={versionNumber}
      />
    </div>
  );
}


type TPSPerformanceState = NonNullable<UCSClaimResponse["state"]["performance"]>;
type TPSValueMap = Record<string, unknown>;

type TPSFamilyDefinition = {
  id: string;
  title: string;
  subtitle: string;
  outputs: Array<{
    key: string;
    label: string;
  }>;
};

// Trading claim presentation is intentionally narrower than the shared TPS engine.
// The TPS engine is reused by Risk/Financial claims; this view exposes only
// analytics owned by the Trading institutional question.
const TPS_INSTITUTIONAL_FAMILIES: TPSFamilyDefinition[] = [
  {
    id: "trade",
    title: "01 · Trade Outcomes",
    subtitle:
      "Profitability, win/loss behavior, distribution, lifecycle, frequency and attribution derived from explicit trade observations.",
    outputs: [
      ["trade_count", "Trade Count"],
      ["net_profit", "Net Profit"],
      ["gross_profit", "Gross Profit"],
      ["gross_loss", "Gross Loss"],
      ["profit_factor", "Profit Factor"],
      ["expectancy", "Expectancy"],
      ["win_rate", "Win Rate"],
      ["loss_rate", "Loss Rate"],
      ["average_win", "Average Win"],
      ["average_loss", "Average Loss"],
      ["payoff_ratio", "Payoff Ratio"],
      ["trade_duration", "Trade Duration"],
      ["trade_frequency", "Trade Frequency"],
      ["pnl_distribution", "P&L Distribution"],
      ["symbol_performance", "Symbol Attribution"],
      ["strategy_performance", "Strategy Attribution"],
      ["trade_lifecycle_completeness", "Trade Lifecycle Completeness"],
    ].map(([key, label]) => ({ key, label })),
  },
  {
    id: "order",
    title: "02 · Order Behaviour",
    subtitle:
      "Order population, fill behavior, state outcomes, lifecycle duration and order-to-trade relationships.",
    outputs: [
      ["order_count", "Order Count"],
      ["fill_rate", "Fill Rate"],
      ["unfilled_rate", "Unfilled Rate"],
      ["partial_fill_rate", "Partial Fill Rate"],
      ["cancellation_rate", "Cancellation Rate"],
      ["rejection_rate", "Rejection Rate"],
      ["order_lifecycle_duration", "Order Lifecycle Duration"],
      ["order_to_trade_conversion", "Order → Trade Conversion"],
      ["order_execution_conversion", "Order → Execution Conversion"],
    ].map(([key, label]) => ({ key, label })),
  },
  {
    id: "execution",
    title: "03 · Execution Quality",
    subtitle:
      "Execution quality, price, latency, costs, slippage, fill distribution and consistency from execution/deal evidence.",
    outputs: [
      ["execution_count", "Execution Count"],
      ["deal_count", "Deal Count"],
      ["average_execution_price", "Average Execution Price"],
      ["fill_quality", "Fill Quality"],
      ["fill_distribution", "Fill Distribution"],
      ["slippage", "Slippage"],
      ["execution_latency", "Execution Latency"],
      ["execution_cost", "Execution Cost"],
      ["total_commission", "Total Commission"],
      ["total_fees", "Total Fees"],
      ["execution_consistency", "Execution Consistency"],
      ["execution_price_context", "Execution Price Context"],
      ["execution_price_comparison", "Execution Price Comparison"],
      ["bid_ask_quality", "Bid / Ask Quality"],
    ].map(([key, label]) => ({ key, label })),
  },
  {
    id: "position-management",
    title: "04 · Position Management",
    subtitle:
      "Trading-side position state and holding behavior derived from explicit position and trade observations. Aggregate risk, leverage, margin and capital-state measures belong to the Risk and Financial claims.",
    outputs: [
      ["open_position_count", "Open Position Count"],
      ["holding_duration", "Holding Duration"],
      ["position_turnover", "Position Turnover"],
      ["unrealized_pnl", "Unrealized P&L"],
    ].map(([key, label]) => ({ key, label })),
  },
  {
    id: "market",
    title: "05 · Market & Pricing Context",
    subtitle:
      "Observed price and quote context used directly for trading execution and valuation analysis. Market-regime, benchmark and broader risk interpretation belong to their owning claims when explicitly supported.",
    outputs: [
      ["spread", "Spread"],
      ["spread_at_execution", "Spread at Execution"],
      ["quote_freshness", "Quote Freshness"],
      ["bid_ask_quality", "Bid / Ask Quality"],
      ["execution_context", "Execution Context"],
      ["valuation_reference", "Valuation Reference"],
      ["mark_to_market", "Mark to Market"],
      ["price_validation", "Price Validation"],
    ].map(([key, label]) => ({ key, label })),
  },
  {
    id: "reconciliation",
    title: "06 · Reconciliation",
    subtitle:
      "Explicit record-linkage statistics that describe how much of the observable trading lifecycle is connected.",
    outputs: [
      ["order_execution_conversion", "Order → Execution"],
      ["execution_trade_conversion", "Execution → Trade"],
      ["deal_trade_conversion", "Deal → Trade"],
      ["lifecycle_completeness", "Lifecycle Completeness"],
      ["trade_lifecycle_completeness", "Trade Lifecycle Completeness"],
    ].map(([key, label]) => ({ key, label })),
  },
  {
    id: "sufficiency",
    title: "07 · Data Sufficiency",
    subtitle:
      "Analytical coverage and limitations for this exact claim-scoped evidence set. This is diagnostic state, not a trust score.",
    outputs: [
      ["data_sufficiency", "Analytical Sufficiency"],
    ].map(([key, label]) => ({ key, label })),
  },
];

function readTPSDerivedOutputs(
  performance: TPSPerformanceState,
): TPSValueMap {
  const source = performance as unknown as Record<string, unknown>;
  const result: TPSValueMap = {};

  const merge = (candidate: unknown) => {
    if (!isRecord(candidate)) return;
    for (const [key, value] of Object.entries(candidate)) {
      if (result[key] === undefined || result[key] === null) {
        result[key] = value;
      }
      const normalized = normalizeOutputKey(key);
      if (normalized && (result[normalized] === undefined || result[normalized] === null)) {
        result[normalized] = value;
      }
    }
  };

  merge(source.derived_outputs);
  merge(source.processed_outputs);
  merge(source.computed_outputs);
  merge(source.outputs);

  const claimMetrics = source.claim_metrics;
  if (isRecord(claimMetrics)) {
    merge(claimMetrics.derived_outputs);
    merge(claimMetrics.processed_outputs);
    merge(claimMetrics.computed_outputs);
    merge(claimMetrics.outputs);
    merge(claimMetrics.profitability);
    merge(claimMetrics.win_loss);
    merge(claimMetrics.risk);
    merge(claimMetrics.capital);
    merge(claimMetrics.execution);
    merge(claimMetrics.exposure);
  }

  return result;
}

function readTPSOutputState(
  performance: TPSPerformanceState,
  key: string,
): string {
  const source = performance as unknown as Record<string, unknown>;
  const normalized = normalizeOutputKey(key);

  const states = source.derived_output_states ?? source.output_states;
  if (isRecord(states)) {
    const direct = states[key] ?? states[normalized];
    if (typeof direct === "string" && direct.trim()) {
      return direct.trim().toUpperCase();
    }
  }

  const claimMetrics = source.claim_metrics;
  const claimMetricsMetadata =
    isRecord(claimMetrics) && isRecord(claimMetrics.metadata)
      ? claimMetrics.metadata
      : null;

  const claimMetricStateCandidates = [
    isRecord(claimMetricsMetadata?.derived_output_states)
      ? claimMetricsMetadata.derived_output_states
      : null,
    isRecord(claimMetricsMetadata?.output_states)
      ? claimMetricsMetadata.output_states
      : null,
  ];

  for (const candidate of claimMetricStateCandidates) {
    if (!candidate) continue;
    const direct = candidate[key] ?? candidate[normalized];
    if (typeof direct === "string" && direct.trim()) {
      return direct.trim().toUpperCase();
    }
  }

  const metadataCandidates = [
    source.derived_output_metadata,
    source.output_measurement_metadata,
    source.measurement_metadata,
    claimMetricsMetadata?.derived_output_metadata,
    claimMetricsMetadata?.output_measurement_metadata,
    claimMetricsMetadata?.measurement_metadata,
  ];

  for (const candidate of metadataCandidates) {
    if (!isRecord(candidate)) continue;
    const direct = candidate[key] ?? candidate[normalized];
    if (isRecord(direct)) {
      const state = direct.state;
      if (typeof state === "string" && state.trim()) {
        return state.trim().toUpperCase();
      }
    }
  }

  const outputs = readTPSDerivedOutputs(performance);
  const value = outputs[normalized] ?? outputs[key];
  return value !== null && value !== undefined && value !== ""
    ? "COMPUTED"
    : "UNKNOWN";
}


const TRADING_DATA_SUFFICIENCY_EXCLUDED_KEYS = new Set([
  "balances",
  "balance",
  "equities",
  "equity",
  "margins",
  "margin",
  "buying_power",
  "account_ids",
  "account_id",
  "symbols",
  "symbol",
  "strategy_tags",
  "strategy_tag",
]);

const TRADING_DATA_SUFFICIENCY_EXCLUDED_VALUES = new Set([
  "BALANCE",
  "EQUITY",
  "MARGIN",
  "BUYING_POWER",
  "ACCOUNT_ID",
  "ACCOUNT_IDS",
  "SYMBOL",
  "SYMBOLS",
  "STRATEGY_TAG",
  "STRATEGY_TAGS",
]);

function sanitizeTradingDataSufficiency(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value
      .filter((item) => {
        if (typeof item !== "string") return true;
        return !TRADING_DATA_SUFFICIENCY_EXCLUDED_VALUES.has(
          item.trim().toUpperCase(),
        );
      })
      .map(sanitizeTradingDataSufficiency);
  }

  if (isRecord(value)) {
    return Object.fromEntries(
      Object.entries(value)
        .filter(
          ([key]) =>
            !TRADING_DATA_SUFFICIENCY_EXCLUDED_KEYS.has(
              key.trim().toLowerCase(),
            ),
        )
        .map(([key, item]) => [key, sanitizeTradingDataSufficiency(item)]),
    );
  }

  return value;
}

function formatTPSStructuredValue(value: unknown): ReactNode {
  if (value === null || value === undefined || value === "") {
    return <span className="text-slate-500">No canonical value</span>;
  }

  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return <span>{renderUnknown(value)}</span>;
  }

  if (Array.isArray(value)) {
    if (!value.length) {
      return <span className="text-slate-500">None recorded</span>;
    }

    return (
      <div className="max-h-64 overflow-auto pr-1 text-xs leading-5 text-slate-700">
        {value.map((item, index) => (
          <div key={index} className="border-b border-slate-100 py-1 last:border-0">
            {formatTPSStructuredValue(item)}
          </div>
        ))}
      </div>
    );
  }

  if (isRecord(value)) {
    const entries = Object.entries(value).filter(
      ([, item]) => item !== null && item !== undefined && item !== "",
    );

    if (!entries.length) {
      return <span className="text-slate-500">No canonical value</span>;
    }

    return (
      <div className="max-h-80 overflow-auto rounded-xl border border-slate-200 bg-slate-50">
        {entries.map(([key, item]) => (
          <div
            key={key}
            className="flex gap-3 border-b border-slate-200 px-3 py-2 last:border-0"
          >
            <div className="min-w-0 flex-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
              {labelize(key)}
            </div>
            <div className="min-w-0 flex-[2] break-words text-xs font-medium text-slate-800">
              {formatTPSStructuredValue(item)}
            </div>
          </div>
        ))}
      </div>
    );
  }

  return <span>{renderUnknown(value)}</span>;
}

function TPSMetricCard({
  label,
  value,
  state,
  measurement,
  structured = false,
  outputKey,
}: {
  label: string;
  value: unknown;
  state: string;
  measurement: TPSMeasurementDescriptor | null;
  structured?: boolean;
  outputKey?: string;
}) {
  const renderedValue =
    outputKey === "data_sufficiency" || outputKey === "analytical_sufficiency"
      ? sanitizeTradingDataSufficiency(value)
      : value;
  const computed =
    state === "COMPUTED" &&
    renderedValue !== null &&
    renderedValue !== undefined &&
    renderedValue !== "";

  const message =
    measurement?.reason ??
    ({
      INSUFFICIENT: "Relevant evidence exists, but the available observations are insufficient for this calculation.",
      UNAVAILABLE: "The evidence required for this output is not present in the claim-scoped analytical context.",
      NOT_APPLICABLE: "This analytical output is not applicable to the current claim scope.",
      UNKNOWN: "The canonical analytical state could not be determined.",
    } as Record<string, string>)[state] ??
    "No canonical analytical value is currently available.";

  const unitLabel = measurement?.unit ? humanizeTPSUnit(measurement.unit) : null;
  const sourceLabel = measurement?.currency
    ? `${measurement.currency}${unitLabel ? ` · ${unitLabel}` : ""}`
    : unitLabel;

  return (
    <div className={`flex min-w-0 max-w-full flex-col overflow-hidden rounded-2xl border border-slate-300 bg-white p-5 shadow-sm ${structured ? "md:col-span-2 xl:col-span-4" : "min-h-[148px]"}`}>
      <div className="flex min-h-[30px] min-w-0 items-start justify-between gap-3">
        <div className="min-w-0 max-w-full break-words text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
          {label}
        </div>
        <div className="shrink-0 whitespace-nowrap"><Badge value={displayValue(state)} tone={state === "COMPUTED" ? "success" : state === "INSUFFICIENT" ? "warning" : "neutral"} /></div>
      </div>

      <div className={`mt-3 min-w-0 max-w-full ${structured ? "min-h-[3.5rem] text-base" : "min-h-[3.5rem] text-xl"} flex items-center break-words font-semibold leading-7 text-slate-950 [overflow-wrap:anywhere]`}>
        {computed
          ? (structured ? <span>Structured output</span> : formatTPSMeasurement(renderedValue, measurement))
          : <span className="text-base leading-6 text-slate-700">{message}</span>}
      </div>

      <div className="mt-auto border-t border-slate-100 pt-3">
        <div className="flex min-h-[18px] flex-wrap items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-500">
          {computed && sourceLabel ? <span className="break-words">{sourceLabel}</span> : <span>{state === "COMPUTED" ? "CANONICAL OUTPUT" : "ANALYTICAL STATE"}</span>}
          {measurement?.source ? <span className="break-words">· SOURCE {measurement.source}</span> : null}
          {!computed && measurement?.evidence_basis?.length ? <span className="break-words">· EVIDENCE BASIS {measurement.evidence_basis.join(" · ")}</span> : null}
          {structured ? <span>· DETAILS BELOW</span> : null}
        </div>
      </div>

      {computed && structured ? (
        <div className="mt-3 max-h-[22rem] overflow-auto rounded-xl border border-slate-200 bg-slate-50">
          {formatTPSStructuredValue(renderedValue)}
        </div>
      ) : null}
    </div>
  );
}

function TPSFamilySection({
  family,
  values,
  performance,
}: {
  family: TPSFamilyDefinition;
  values: TPSValueMap;
  performance: TPSPerformanceState;
}) {
  const states = family.outputs.map((output) => ({
    output,
    value:
      values[output.key] ??
      values[normalizeOutputKey(output.key)],
    state: readTPSOutputState(performance, output.key),
  }));

  const counts = {
    computed: states.filter(({ state }) => state === "COMPUTED").length,
    insufficient: states.filter(({ state }) => state === "INSUFFICIENT").length,
    unavailable: states.filter(({ state }) => state === "UNAVAILABLE").length,
    notApplicable: states.filter(({ state }) => state === "NOT_APPLICABLE").length,
    unknown: states.filter(({ state }) => state === "UNKNOWN").length,
  };

  return (
    <section className="overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm">
      <div className="border-b border-slate-300 bg-slate-950 px-6 py-5 text-white">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-300">
              TPS analytical family
            </div>
            <h3 className="mt-1 text-xl font-semibold tracking-tight">
              {family.title}
            </h3>
            <p className="mt-1 max-w-4xl text-sm leading-6 text-slate-300">
              {family.subtitle}
            </p>
          </div>

          <div className="flex flex-wrap justify-end gap-2">
            <Badge value={`${counts.computed} COMPUTED`} tone="success" />
            {counts.insufficient ? (
              <Badge value={`${counts.insufficient} INSUFFICIENT`} tone="warning" />
            ) : null}
            {counts.unavailable ? (
              <Badge value={`${counts.unavailable} UNAVAILABLE`} tone="neutral" />
            ) : null}
            {counts.notApplicable ? (
              <Badge value={`${counts.notApplicable} N/A`} tone="neutral" />
            ) : null}
            {counts.unknown ? (
              <Badge value={`${counts.unknown} UNKNOWN`} tone="neutral" />
            ) : null}
          </div>
        </div>
      </div>

      <div className="p-6">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          {states.map(({ output, value, state }) => {
            const structured =
              Array.isArray(value) ||
              isRecord(value) ||
              [
                "pnl_distribution",
                "p_and_l_distribution",
                "symbol_performance",
                "symbol_attribution",
                "strategy_performance",
                "strategy_attribution",
                "fill_distribution",
                "benchmark_context",
                "equity_return_series",
                "equity_curve",
                "periodic_returns",
                "data_sufficiency",
                "analytical_sufficiency",
              ].includes(output.key);

            return (
              <TPSMetricCard
                key={`${family.id}-${output.key}`}
                label={output.label}
                value={value}
                state={state}
                measurement={readTPSOutputMeasurement(
                  performance,
                  normalizeOutputKey(output.key),
                )}
                structured={structured}
                outputKey={normalizeOutputKey(output.key)}
              />
            );
          })}
        </div>
      </div>
    </section>
  );
}

function TradingPerformanceInstitutionalFlow({
  performance,
}: {
  performance: TPSPerformanceState;
}) {
  const values = useMemo(() => readTPSDerivedOutputs(performance), [performance]);

  const headline = [
    {
      key: "trade_count",
      label: "Trade Count",
      value: values.trade_count ?? performance.trade_count,
    },
    {
      key: "net_profit",
      label: "Net Profit",
      value: values.net_profit ?? performance.net_profit,
    },
    {
      key: "gross_profit",
      label: "Gross Profit",
      value: values.gross_profit ?? performance.gross_profit,
    },
    {
      key: "gross_loss",
      label: "Gross Loss",
      value: values.gross_loss ?? performance.gross_loss,
    },
    {
      key: "profit_factor",
      label: "Profit Factor",
      value: values.profit_factor ?? performance.profit_factor,
    },
    {
      key: "expectancy",
      label: "Expectancy",
      value: values.expectancy ?? performance.expectancy,
    },
    {
      key: "max_drawdown",
      label: "Max Drawdown",
      value: values.max_drawdown ?? performance.max_drawdown,
    },
    {
      key: "volatility",
      label: "Volatility",
      value: values.volatility ?? performance.volatility,
    },
    {
      key: "sharpe",
      label: "Sharpe",
      value: values.sharpe ?? performance.sharpe,
    },
    {
      key: "sortino",
      label: "Sortino",
      value: values.sortino ?? performance.sortino,
    },
    {
      key: "performance_band",
      label: "Performance Band",
      value: performance.performance_band,
    },
  ] as const;

  return (
    <div className="space-y-6">
      <section className="rounded-3xl border border-slate-300 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-600">
              TPS · Trading Performance
            </div>
            <h3 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">
              Institutional Performance Flow
            </h3>
            <p className="mt-1 max-w-4xl text-sm leading-6 text-slate-600">
              Canonical TPS outputs grouped by analytical function. Values are
              read from the materialized claim-scoped performance result; the
              browser does not calculate trading statistics.
            </p>
          </div>

          <div className="rounded-xl border border-slate-300 bg-slate-100 px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600">
            TPS {performance.version ?? "Not available"}
          </div>
        </div>

        <div className="mt-5 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          {headline.map(({ key, label, value }) => (
            <div
              key={key}
              className="rounded-2xl border border-slate-300 bg-slate-50 p-5"
            >
              {(() => {
                const measurement = readTPSOutputMeasurement(performance, key);
                return (
                  <>
                    <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                      {label}
                    </div>
                    <div className="mt-3 min-h-[2rem] break-words text-xl font-semibold tracking-tight text-slate-950">
                      {formatTPSMeasurement(value, measurement)}
                    </div>
                    <div className="mt-4 border-t border-slate-200 pt-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                      {measurement?.display_unit ?? measurement?.unit ?? "state"}
                    </div>
                  </>
                );
              })()}
            </div>
          ))}
        </div>
      </section>

      {TPS_INSTITUTIONAL_FAMILIES.map((family) => (
        <TPSFamilySection
          key={family.id}
          family={family}
          values={values}
          performance={performance}
        />
      ))}
    </div>
  );
}

function EvidenceRequirementTable({
  requirements,
}: {
  requirements: NonNullable<
    UCSClaimDefinition["evidence_requirements"]
  >["requirements"];
  inventory?: EvidenceInventoryRow[];
  requirementStatus?: Record<string, UCSRequirementStatus>;
}) {
  const evidenceRequirements = displayableEvidenceRequirements(
    requirements,
  );
  const downstreamRequirements = downstreamDependencyRequirements(
    requirements,
  );
  const contractTableRequirements = evidenceRequirements.length
    ? evidenceRequirements
    : downstreamRequirements;
  const isCrossPillarOnlyContract =
    evidenceRequirements.length === 0 && downstreamRequirements.length > 0;

  if (!requirements.length) {
    return (
      <UnavailableNotice
        title="No evidence requirements exposed"
        detail="The claim definition does not currently expose a populated evidence requirement profile."
      />
    );
  }

  return (
    <div className="space-y-5">
      <div className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-300 bg-slate-950 px-5 py-4 text-white">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">
              Canonical evidence object contract
            </div>
            <div className="mt-1 text-sm font-semibold">
              {isCrossPillarOnlyContract
                ? "Canonical claim-state dependency contract"
                : "Evidence classes and accepted Registry representations"}
            </div>
            <p className="mt-2 max-w-4xl text-xs leading-5 text-slate-300">
              Plane A defines whole evidence objects. Individual fields inside
              TRADE, ORDER, EXECUTION, POSITION and the other registered classes
              remain internal details consumed downstream by CNS, TPS, DAS,
              Evidence Reasoning and TVS.
            </p>
          </div>

          <div className="rounded-full border border-white/15 bg-white/10 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-200">
            {contractTableRequirements.length} {isCrossPillarOnlyContract ? "canonical dependencies" : "source evidence classes"}
          </div>
        </div>

        {!evidenceRequirements.length && downstreamRequirements.length ? (
          <div className="border-b border-blue-200 bg-blue-50 px-5 py-3 text-xs leading-5 text-blue-950">
            This claim has no direct Registry evidence classes. Its canonical contract is represented by the downstream cross-pillar claim-state dependencies shown in the table below.
          </div>
        ) : null}

        <div className="overflow-x-auto">
          <table className="min-w-[980px] w-full table-fixed text-sm">
            <colgroup>
              <col className="w-[190px]" />
              <col className="w-[125px]" />
              <col className="w-[135px]" />
              <col className="w-[145px]" />
              <col className="w-[300px]" />
              <col className="w-[245px]" />
            </colgroup>

            <thead className="bg-slate-100">
              <tr className="border-b border-slate-300">
                {[
                  "Evidence Class",
                  "Requirement",
                  "Role",
                  "Origin",
                  "Registry Source Classes",
                  "Contract Policies",
                ].map((heading) => (
                  <th
                    key={heading}
                    className="px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500"
                  >
                    {heading}
                  </th>
                ))}
              </tr>
            </thead>

            <tbody className="divide-y divide-slate-100">
              {contractTableRequirements.map((item, index) => {
                const policies = requirementPolicyLabels(item);

                return (
                  <tr
                    key={`${item.evidence_type}-${item.level}-${item.role}-${item.origin}`}
                    className={`align-top ${
                      index % 2 === 0
                        ? "bg-white"
                        : "bg-slate-50/70"
                    }`}
                  >
                    <td className="px-4 py-4">
                      <div className="font-semibold text-slate-950">
                        {displayValue(item.evidence_type)}
                      </div>
                      <div className="mt-1 text-[10px] font-medium uppercase tracking-[0.1em] text-slate-500">
                        canonical semantic class
                      </div>
                    </td>

                    <td className="px-4 py-4">
                      <Badge
                        value={displayValue(item.level)}
                        tone={
                          item.level === "REQUIRED"
                            ? "danger"
                            : "neutral"
                        }
                      />
                    </td>

                    <td className="px-4 py-4 text-slate-700">
                      {displayValue(item.role)}
                    </td>

                    <td className="px-4 py-4 text-slate-700">
                      {displayValue(item.origin)}
                    </td>

                    <td className="px-4 py-4">
                      <div className="flex flex-wrap gap-1.5">
                        {registrySourcesForRequirement(item).map(
                          (source) => (
                            <span
                              key={source}
                              className="rounded-md border border-slate-300 bg-slate-100 px-2 py-1 text-[11px] font-medium leading-4 text-slate-700"
                            >
                              {source}
                            </span>
                          ),
                        )}
                      </div>
                    </td>

                    <td className="px-4 py-4">
                      {policies.length ? (
                        <div className="flex flex-wrap gap-1.5">
                          {policies.map((policy) => (
                            <span
                              key={policy}
                              className="rounded-full border border-blue-200 bg-blue-50 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.07em] text-blue-900"
                            >
                              {policy}
                            </span>
                          ))}
                        </div>
                      ) : (
                        <span className="text-xs text-slate-400">
                          Standard evidence contract
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="border-t border-slate-300 bg-slate-100 px-5 py-3 text-[10px] font-medium uppercase tracking-[0.1em] text-slate-600">
          Registry objects are mapped to semantic claim classes; raw/provider
          aliases do not become separate Plane A requirements.
        </div>
      </div>

      {downstreamRequirements.length && evidenceRequirements.length ? (
        <div className="overflow-hidden rounded-2xl border border-violet-200 bg-violet-50/40 shadow-sm">
          <div className="border-b border-violet-200 bg-violet-100 px-5 py-4">
            <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-violet-700">
              Downstream dependencies
            </div>
            <div className="mt-1 text-sm font-semibold text-violet-950">
              Claim-state and engine-owned inputs
            </div>
            <p className="mt-2 max-w-4xl text-xs leading-5 text-violet-900">
              These are not additional raw Registry evidence classes. They are
              supplied by Claim Operations or the owning downstream subsystem
              after source evidence has crossed the evidence boundary.
            </p>
          </div>

          <div className="overflow-x-auto">
            <table className="min-w-[760px] w-full text-sm">
              <thead className="bg-white/80">
                <tr className="border-b border-violet-200">
                  {[
                    "Dependency",
                    "Origin",
                    "Requirement",
                    "Role",
                    "Owning Boundary",
                  ].map((heading) => (
                    <th
                      key={heading}
                      className="px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.14em] text-violet-700"
                    >
                      {heading}
                    </th>
                  ))}
                </tr>
              </thead>

              <tbody className="divide-y divide-violet-100">
                {downstreamRequirements.map((item) => {
                  const semantic = String(
                    item.evidence_type ?? "",
                  )
                    .trim()
                    .toLowerCase();

                  const owner =
                    requirementOrigin(item) === "CROSS_PILLAR"
                      ? "Claim Operations · lower-pillar claim state"
                      : DOWNSTREAM_OWNER_BY_TYPE[semantic] ??
                        "Owning downstream subsystem";

                  return (
                    <tr
                      key={`${item.evidence_type}-${item.level}-${item.role}-${item.origin}`}
                      className="bg-white/70"
                    >
                      <td className="px-4 py-3 font-semibold text-slate-950">
                        {displayValue(item.evidence_type)}
                      </td>
                      <td className="px-4 py-3 text-slate-700">
                        {displayValue(item.origin)}
                      </td>
                      <td className="px-4 py-3">
                        <Badge
                          value={displayValue(item.level)}
                          tone={
                            item.level === "REQUIRED"
                              ? "warning"
                              : "neutral"
                          }
                        />
                      </td>
                      <td className="px-4 py-3 text-slate-700">
                        {displayValue(item.role)}
                      </td>
                      <td className="px-4 py-3 font-medium text-violet-950">
                        {owner}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function RequirementFlag({
  required,
  requiredLabel,
  optionalLabel,
}: {
  required: boolean;
  requiredLabel: string;
  optionalLabel: string;
}) {
  return (
    <span
      className={`inline-flex rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.08em] ${
        required
          ? "border-blue-200 bg-blue-50 text-blue-900"
          : "border-slate-300 bg-slate-100 text-slate-600"
      }`}
    >
      {required ? requiredLabel : optionalLabel}
    </span>
  );
}

function EvidenceStateMatrix({
  evidence,
  domainOutputs,
  claimType,
  materialized,
}: {
  evidence: NonNullable<UCSClaimResponse["state"]["evidence"]>;
  domainOutputs?: Record<string, unknown> | null;
  claimType: UCSClaimType;
  materialized: boolean;
}) {
  const capabilities = readCapabilityRecords(evidence);
  const inventory = readEvidenceInventory(evidence, capabilities, domainOutputs);
  const observedTypes = inventory.filter((item) => item.observed);
  const evidenceRecord = evidence as unknown as V2ContextRecord;
  const requiredEvidenceClassCount = readV2Number(
    evidenceRecord,
    "required_evidence_class_count",
    "required_requirement_count",
  );

  return (
    <div className="space-y-6">
      <div className="grid items-start gap-4 md:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="Required Evidence Coverage"
          value={evidence.required_evidence_coverage_ratio == null ? (evidence.coverage_ratio == null ? "Not available" : formatRatio(evidence.coverage_ratio)) : formatRatio(evidence.required_evidence_coverage_ratio)}
          detail={evidence.coverage_basis ?? "Matched required-evidence requirements divided by required requirements."}
        />
        <Metric
          label="Observed Evidence Classes"
          value={formatValue(evidence.evidence_type_count)}
          detail="Distinct evidence classes exposed by the current claim-scoped Registry state."
        />
        <Metric
          label="Required Evidence Class Coverage"
          value={
            claimType === "TRUST_INTELLIGENCE"
              ? trustIntelligenceRequiredCoverage(evidence)
              : evidence.evidence_class_coverage_ratio == null
                ? "Not available"
                : formatRatio(evidence.evidence_class_coverage_ratio)
          }
          detail={
            claimType === "TRUST_INTELLIGENCE"
              ? "For Trust Intelligence, required-class coverage is reconciled against the canonical lower-pillar dependencies rather than raw Registry evidence classes."
              : evidence.evidence_class_coverage_ratio == null
                ? "Canonical required evidence-class coverage was not supplied by the materialized evidence state."
                : "Observed required evidence classes divided by the claim-required evidence-class population. This is separate from the total observed evidence-class count."
          }
        />
        <Metric
          label="Eligible Object Coverage"
          value={evidence.object_coverage_ratio == null ? "Not available" : formatRatio(evidence.object_coverage_ratio)}
          detail="Eligible objects divided by the registered/observed object population."
        />
        <Metric
          label="Observed Objects"
          value={formatValue(evidence.evidence_count)}
          detail="Registered / observed claim-scoped Registry objects."
        />
        <Metric
          label="Mapped Objects"
          value={formatValue(evidence.mapped_count ?? null)}
          detail="Registered objects mapped to at least one canonical claim requirement."
        />
        <Metric
          label="Eligible Objects"
          value={formatValue(evidence.eligible_count)}
          detail="Mapped objects crossing the downstream eligibility boundary."
        />
        <Metric
          label="Mapped · Excluded"
          value={formatValue(evidence.excluded_count)}
          detail="Mapped Registry objects that did not cross strict downstream eligibility."
        />
        <Metric
          label="Mapped + Unmapped Check"
          value={
            evidence.evidence_count != null && evidence.mapped_count != null && evidence.unmapped_count != null
              ? `${formatValue(evidence.mapped_count)} + ${formatValue(evidence.unmapped_count)} = ${formatValue(evidence.evidence_count)}`
              : "Not established"
          }
          detail="Canonical invariant: registered = mapped + unmapped."
        />
        <Metric
          label="Unmapped Objects"
          value={formatValue(evidence.unmapped_count)}
          detail="Registered objects that did not map to any canonical claim requirement."
        />
        <Metric
          label="Evidence Types"
          value={formatValue(evidence.evidence_type_count)}
          detail="Distinct canonical evidence classes observed."
        />
        <Metric
          label="Sources"
          value={formatValue(evidence.source_count)}
          detail={evidence.source_count === 0 ? "No distinct source identity was resolved; this is not an invented source." : "Distinct source identity."}
        />
        <Metric
          label="Quality"
          value={displayValue(evidence.evidence_quality ?? "Not available")}
          detail="Evidence quality state."
        />
      </div>
      <div className="mt-6">
        {claimType === "TRUST_INTELLIGENCE" ? (
          <div className="rounded-2xl border border-blue-200 bg-blue-50/60 p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-blue-800">
                  Materialized Cross-Pillar Boundary
                </div>
                <div className="mt-1 text-sm font-semibold text-blue-950">
                  Trust Intelligence consumes the canonical lower-pillar states already materialized for this workspace.
                </div>
              </div>
              <Badge
                value={materialized ? "MATERIALIZED" : "NOT MATERIALIZED"}
                tone={materialized ? "success" : "warning"}
              />
            </div>
            <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              <SummaryMetric
                label="Canonical Dependencies"
                value={formatValue(requiredEvidenceClassCount)}
                detail="The Trust Intelligence contract is defined over lower-pillar claim-state dependencies rather than raw Registry classes."
              />
              <SummaryMetric
                label="Required Coverage"
                value={trustIntelligenceRequiredCoverage(evidence)}
                detail="Matched canonical lower-pillar dependencies divided by required dependencies."
              />
              <SummaryMetric
                label="Observed Classes"
                value={formatValue(observedTypes.length)}
                detail="Detailed cross-pillar evidence is presented once in the Plane A inventory; no duplicate inventory is rendered here."
              />
            </div>
          </div>
        ) : (
          <>
            <div className="mb-3">
              <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
                Materialized Evidence Inventory
              </div>
              <div className="mt-1 text-sm text-slate-600">
                Evidence classes actually exposed by the current claim snapshot.
              </div>
            </div>
            <EvidenceInventoryCards
              rows={readEvidenceInventory(evidence, capabilities, domainOutputs)}
            />
          </>
        )}
      </div>
    </div>
  );
}

type EvidenceInventoryRow = {
  evidence_type: string;
  observed: boolean;
  count: number | null;
  state: string;
};

function canonicalEvidenceType(value: unknown): string {
  // The authoritative evidence taxonomy/alias layer lives upstream. The
  // Internal Claim View only normalizes formatting for stable display and
  // collapses harmless singular/plural Registry aliases for presentation.
  const token = String(value ?? "")
    .trim()
    .toUpperCase()
    .replace(/\s+/g, "_");
  const aliases: Record<string, string> = {
    EXECUTIONS: "EXECUTION",
    ORDERS: "ORDER",
    POSITIONS: "POSITION",
    PRICES: "PRICE",
    QUOTES: "QUOTE",
    SYMBOLS: "SYMBOL",
    TRADES: "TRADE",
    EQUITIES: "EQUITY",
    INSTRUMENTS: "INSTRUMENT",
    REVIEW: "REVIEW",
    REVIEWS: "REVIEW",
    REFERENCE: "REFERENCE",
    REFERENCES: "REFERENCE",
    COUNTERPARTY: "COUNTERPARTY_RECORD",
    COUNTERPARTY_RECORD: "COUNTERPARTY_RECORD",
    COUNTERPARTY_RECORDS: "COUNTERPARTY_RECORD",
    COUNTERPARTIES: "COUNTERPARTY_RECORD",
    EXTERNAL_VALIDATION: "EXTERNAL_VALIDATION",
    EXTERNAL_VALIDATIONS: "EXTERNAL_VALIDATION",
    "IDENTITY_CLAIMS": "IDENTITY_CLAIM",
    "INFRASTRUCTURE_CLAIMS": "INFRASTRUCTURE_CLAIM",
    "FINANCIAL_CLAIMS": "FINANCIAL_CLAIM",
    "TRADING_CLAIMS": "TRADING_CLAIM",
    "RISK_CLAIMS": "RISK_CLAIM",
    "GOVERNANCE_CLAIMS": "GOVERNANCE_CLAIM",
    "DUE_DILIGENCE_CLAIMS": "DUE_DILIGENCE_CLAIM",
    "TRANSPARENCY_CLAIMS": "TRANSPARENCY_CLAIM",
    "INTEGRITY_CLAIMS": "INTEGRITY_CLAIM",
    "COMPLIANCE_CLAIMS": "COMPLIANCE_CLAIM",
    "REPUTATION_CLAIMS": "REPUTATION_CLAIM",
  };
  return aliases[token] ?? token;
}

function readEvidenceInventory(
  evidence: UCSClaimResponse["state"]["evidence"] | undefined,
  capabilities: EvidenceCapabilityRecord[] = [],
  domainOutputs: Record<string, unknown> | null | undefined = undefined,
): EvidenceInventoryRow[] {
  const source = evidence as unknown as Record<string, unknown> | undefined;
  const rows = new Map<string, EvidenceInventoryRow>();

  const add = (
    type: unknown,
    count: unknown,
    state: unknown = "OBSERVED",
  ) => {
    const key = canonicalEvidenceType(type);

    if (!key) {
      return;
    }

    const numericCount =
      typeof count === "number" && Number.isFinite(count)
        ? count
        : typeof count === "string" && Number.isFinite(Number(count))
          ? Number(count)
          : null;

    const normalizedState =
      typeof state === "string" && state.trim()
        ? state.trim().toUpperCase()
        : numericCount !== null && numericCount > 0
          ? "OBSERVED"
          : "UNKNOWN";

    const previous = rows.get(key);

    rows.set(key, {
      evidence_type: key,
      observed:
        (previous?.observed ?? false) ||
        (numericCount !== null && numericCount > 0) ||
        ["OBSERVED", "COMPUTABLE", "PARTIAL"].includes(normalizedState),
      count:
        numericCount !== null
          ? numericCount
          : previous?.count ?? null,
      state:
        previous?.state && previous.state !== "UNKNOWN"
          ? previous.state
          : normalizedState,
    });
  };

  if (source) {
    // Raw Registry type counts are the authoritative preservation layer for
    // provider-visible classes such as DEPOSIT and WITHDRAWAL. Prefer these
    // when available, while retaining the existing semantic/canonical counts.
    for (const key of [
      "raw_evidence_type_counts",
      "evidence_type_counts",
      "evidence_by_type_counts",
      "type_counts",
      "counts_by_type",
    ]) {
      const value = source[key];

      if (isRecord(value)) {
        Object.entries(value).forEach(([type, count]) =>
          add(type, count, "OBSERVED"),
        );
      }
    }

    const rawEvidenceTypes = source["raw_evidence_types"];

    if (Array.isArray(rawEvidenceTypes)) {
      rawEvidenceTypes.forEach((type) => add(type, null, "OBSERVED"));
    } else if (isRecord(rawEvidenceTypes)) {
      Object.entries(rawEvidenceTypes).forEach(([type, count]) =>
        add(type, count, "OBSERVED"),
      );
    }

    const evidenceTypes = source["evidence_types"];

    if (Array.isArray(evidenceTypes)) {
      evidenceTypes.forEach((type) => add(type, null, "OBSERVED"));
    } else if (isRecord(evidenceTypes)) {
      Object.entries(evidenceTypes).forEach(([type, count]) =>
        add(type, count, "OBSERVED"),
      );
    }
  }

  for (const capability of capabilities) {
    add(
      capability.evidence_type,
      capability.observed_count > 0
        ? capability.observed_count
        : null,
      capability.state,
    );
  }

  // Financial DAS retains explicit directional funding analytics. Surface those
  // canonical counts as raw DEPOSIT/WITHDRAWAL evidence classes when the Registry
  // projection did not expose the raw names directly in its evidence summary.
  if (isRecord(domainOutputs)) {
    const depositRaw = domainOutputs.deposit_count;
    const withdrawalRaw = domainOutputs.withdrawal_count;
    const depositCount =
      typeof depositRaw === "number"
        ? depositRaw
        : typeof depositRaw === "string" && Number.isFinite(Number(depositRaw))
          ? Number(depositRaw)
          : null;
    const withdrawalCount =
      typeof withdrawalRaw === "number"
        ? withdrawalRaw
        : typeof withdrawalRaw === "string" && Number.isFinite(Number(withdrawalRaw))
          ? Number(withdrawalRaw)
          : null;
    if (depositCount !== null && depositCount > 0) {
      add("DEPOSIT", depositCount, "OBSERVED");
    }
    if (withdrawalCount !== null && withdrawalCount > 0) {
      add("WITHDRAWAL", withdrawalCount, "OBSERVED");
    }
  }

  return Array.from(rows.values()).sort((left, right) =>
    left.evidence_type.localeCompare(right.evidence_type),
  );
}

function EvidenceInventoryTable({
  rows,
}: {
  rows: EvidenceInventoryRow[];
}) {
  if (!rows.length) {
    return (
      <UnavailableNotice
        title="Evidence inventory not exposed"
        detail="The current materialized snapshot does not expose enough information to enumerate observed evidence classes."
      />
    );
  }

  return (
    <div className="overflow-x-auto rounded-2xl border border-slate-300">
      <table className="min-w-[720px] w-full text-left text-sm">
        <thead className="bg-slate-100">
          <tr className="border-b border-slate-300">
            {["Evidence Class", "Observed State", "Available Objects"].map(
              (heading) => (
                <th
                  key={heading}
                  className="px-4 py-3 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-600"
                >
                  {heading}
                </th>
              ),
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={row.evidence_type}
              className="border-b border-slate-100 last:border-b-0"
            >
              <td className="px-4 py-4 font-semibold text-slate-950 whitespace-nowrap">
                {labelize(row.evidence_type)}
              </td>
              <td className="px-4 py-4">
                <CapabilityStateBadge value={row.observed ? "OBSERVED" : row.state} />
              </td>
              <td className="px-4 py-4 text-slate-700">
                {row.count === null
                  ? "Count not supplied"
                  : formatCount(row.count)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function EvidenceInventoryCards({
  rows,
}: {
  rows: EvidenceInventoryRow[];
}) {
  if (!rows.length) {
    return (
      <UnavailableNotice
        title="Evidence inventory not exposed"
        detail="The current materialized snapshot does not expose enough information to enumerate observed evidence classes."
      />
    );
  }

  return (
    <div className="grid items-start gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      {rows.map((row) => (
        <article
          key={row.evidence_type}
          className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                Evidence Class
              </div>
              <div className="mt-1 break-words text-sm font-semibold text-slate-950">
                {labelize(row.evidence_type)}
              </div>
            </div>
            <CapabilityStateBadge value={row.observed ? "OBSERVED" : row.state} />
          </div>
          <div className="mt-4 rounded-xl border border-slate-100 bg-slate-50 px-3 py-2.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
              Available Objects
            </div>
            <div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">
              {row.count === null ? "Not supplied" : formatCount(row.count)}
            </div>
          </div>
        </article>
      ))}
    </div>
  );
}

function EvidenceCapabilityTable({
  capabilities,
}: {
  capabilities: EvidenceCapabilityRecord[];
}) {
  return (
    <div className="overflow-x-auto rounded-2xl border border-slate-300">
      <table className="min-w-[1180px] w-full text-left text-sm">
        <thead className="bg-slate-100">
          <tr className="border-b border-slate-300">
            {[
              "Evidence",
              "What It Establishes",
              "Derived / Processed Outputs",
              "Processing Domain",
              "Downstream Consumers",
            ].map((heading) => (
              <th
                key={heading}
                className="px-5 py-3 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-600"
              >
                {heading}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {capabilities.map((item) => (
            <tr
              key={item.evidence_type}
              className="border-b border-slate-100 last:border-b-0 align-top"
            >
              <td className="px-5 py-4 font-semibold text-slate-950">
                {displayInstitutionalSystemValue(item.evidence_type)}
              </td>
              <td className="px-5 py-4 text-slate-700">
                <InlineTagList
                  values={item.establishes.map(displayInstitutionalSystemValue)}
                  empty="Not specified"
                />
              </td>
              <td className="px-5 py-4 text-slate-700">
                <InlineTagList
                  values={item.derived_outputs.map(displayInstitutionalSystemValue)}
                  empty="No derived outputs declared"
                />
              </td>
              <td className="px-5 py-4 text-slate-700">
                {displayInstitutionalSystemValue(
                  item.processing_domain || "Not specified",
                )}
                {item.notes ? (
                  <div className="mt-2 text-xs leading-5 text-slate-600">
                    {displayInstitutionalSystemValue(item.notes)}
                  </div>
                ) : null}
              </td>
              <td className="px-5 py-4 text-slate-700">
                <InlineTagList
                  values={item.downstream_domains.map(displayInstitutionalSystemValue)}
                  empty="No downstream consumers declared"
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ProcessedOutputValueCards({
  capabilities,
  performance,
}: {
  capabilities: EvidenceCapabilityRecord[];
  performance: UCSClaimResponse["state"]["performance"] | undefined;
}) {
  const groups = useMemo(() => {
    const seen = new Set<string>();

    const grouped = capabilities
      .map((capability) => {
        const outputs = capability.derived_outputs.filter((output) => {
          const key = output.trim();
          if (!key || seen.has(key)) {
            return false;
          }

          seen.add(key);
          return true;
        });

        return {
          evidenceType: capability.evidence_type,
          outputs,
        };
      })
      .filter((group) => group.outputs.length > 0);

    /*
     * Volatility, Sharpe and Sortino are TPS risk statistics.
     * They are displayed with the TRADE output family because they
     * describe the risk characteristics of the trading claim.
     *
     * Their values are NOT calculated in the browser. They are read
     * from the materialized TPS performance/risk state.
     */
    const tradeGroup = grouped.find(
      (group) => canonicalEvidenceType(group.evidenceType) === "TRADE",
    );

    if (tradeGroup) {
      for (const output of ["Volatility", "Sharpe", "Sortino"]) {
        if (!tradeGroup.outputs.some(
          (existing) =>
            normalizeOutputKey(existing) === normalizeOutputKey(output),
        )) {
          tradeGroup.outputs.push(output);
        }
      }
    }

    return grouped.sort((a, b) => {
      const aTrade =
        canonicalEvidenceType(a.evidenceType) === "TRADE" ? 0 : 1;
      const bTrade =
        canonicalEvidenceType(b.evidenceType) === "TRADE" ? 0 : 1;

      return aTrade - bTrade;
    });
  }, [capabilities]);

  const outputs = useMemo(
    () => groups.flatMap((group) => group.outputs),
    [groups],
  );

  const computedValues = useMemo(
    () => readProcessedOutputValues(performance),
    [performance],
  );

  if (!outputs.length) {
    return null;
  }

  const computedCount = outputs.filter((output) =>
    hasProcessedOutputValue(
      readOutputValue(computedValues, output),
    ),
  ).length;

  return (
    <section className="rounded-3xl border border-slate-300 bg-white p-6 shadow-sm">
      <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-600">
            TPS / Derived Output State
          </div>
          <h3 className="mt-2 text-xl font-semibold tracking-tight text-slate-950">
            Derived / Processed Trading Outputs
          </h3>
          <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">
            Canonical analytical outputs are grouped by their source evidence.
            Trade outputs reuse the TPS performance values already materialized
            for this claim; outputs without a computed value remain explicitly
            pending.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge
            value={`${computedCount} COMPUTED`}
            tone={computedCount ? "success" : "warning"}
          />
          <Badge value={`${outputs.length} OUTPUTS`} tone="info" />
        </div>
      </div>

      <div className="space-y-7">
        {groups.map((group) => (
          <div key={group.evidenceType}>
            <div className="mb-3 flex items-center gap-3">
              <div className="h-px flex-1 bg-slate-200" />
              <Badge value={displayValue(group.evidenceType)} tone="neutral" />
              <div className="h-px flex-1 bg-slate-200" />
            </div>

            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
              {group.outputs.map((output) => {
                const rawValue = readOutputValue(computedValues, output);
                const computed = hasProcessedOutputValue(rawValue);

                return (
                  <div
                    key={output}
                    className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm"
                  >
                    <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-600">
                      {displayValue(output)}
                    </div>
                    <div className="mt-3 break-words text-2xl font-semibold tracking-tight text-slate-950">
                      {computed ? renderUnknown(rawValue) : "—"}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

function RiskPerformanceAnalytics({
  performance,
}: {
  performance: TPSPerformanceState;
}) {
  const values = useMemo(() => readProcessedOutputValues(performance), [performance]);
  const keys = [
    "max_drawdown",
    "volatility",
    "sharpe",
    "sortino",
    "recovery_factor",
    "latest_exposure",
    "latest_margin",
    "latest_buying_power",
  ];

  const entries = keys
    .map((key) => ({
      key,
      value: readOutputValue(values, key),
    }))
    .filter((item) => item.value !== undefined && item.value !== null && item.value !== "");

  if (!entries.length) return null;

  return (
    <div className="mb-6 mt-5">
      <div className="mb-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
        TPS Risk-Relevant Outputs
      </div>
      <div className="grid items-start gap-5 md:grid-cols-2 xl:grid-cols-4">
        {entries.map(({ key, value }) => {
          const measurement = readTPSOutputMeasurement(performance, key);
          return (
            <div
              key={key}
              className="min-h-[150px] min-w-0 rounded-2xl border border-slate-300 bg-white p-6 shadow-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0 break-words text-base font-semibold text-slate-950">
                  {labelize(key)}
                </div>
                <Badge value="COMPUTED" tone="success" />
              </div>
              <div className="mt-4 min-w-0 break-words text-xl font-semibold leading-7 text-slate-950">
                {formatTPSMeasurement(value, measurement)}
              </div>
              {measurement?.unit ? (
                <div className="mt-3 flex flex-wrap gap-2">
                  <span className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                    {humanizeTPSUnit(measurement.unit)}
                  </span>
                  {measurement.currency ? (
                    <span className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                      {measurement.currency}
                    </span>
                  ) : null}
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function readProcessedOutputValues(
  performance: UCSClaimResponse["state"]["performance"] | undefined,
): Record<string, unknown> {
  if (!performance) {
    return {};
  }

  const source = performance as unknown as Record<string, unknown>;
  const values: Record<string, unknown> = {};

  const copyRecord = (record: Record<string, unknown>) => {
    Object.entries(record).forEach(([key, value]) => {
      if (!hasProcessedOutputValue(values[key])) {
        values[key] = value;
      }

      const normalized = normalizeOutputKey(key);
      if (normalized && !hasProcessedOutputValue(values[normalized])) {
        values[normalized] = value;
      }
    });
  };

  const candidates = [
    source["processed_outputs"],
    source["computed_outputs"],
    source["derived_outputs"],
    source["outputs"],
  ];

  for (const candidate of candidates) {
    if (isRecord(candidate)) {
      copyRecord(candidate);
    }
  }

  copyRecord(source);

  for (const key of ["metrics", "claim_metrics"]) {
    const candidate = source[key];
    if (isRecord(candidate)) {
      copyRecord(candidate);

      for (const nestedKey of [
        "profitability",
        "win_loss",
        "risk",
        "performance",
      ]) {
        const nested = candidate[nestedKey];
        if (isRecord(nested)) {
          copyRecord(nested);
        }
      }

      for (const outputKey of [
        "processed_outputs",
        "computed_outputs",
        "derived_outputs",
        "outputs",
      ]) {
        const nested = candidate[outputKey];
        if (isRecord(nested)) {
          copyRecord(nested);
        }
      }
    }
  }

  for (const key of [
    "profitability",
    "win_loss",
    "risk",
    "performance",
  ]) {
    const candidate = source[key];
    if (isRecord(candidate)) {
      copyRecord(candidate);
    }
  }

  return values;
}

function readOutputValue(
  values: Record<string, unknown>,
  output: string,
): unknown {
  if (hasProcessedOutputValue(values[output])) {
    return values[output];
  }

  const normalized = normalizeOutputKey(output);
  return normalized ? values[normalized] : undefined;
}

function normalizeOutputKey(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/&/g, "and")
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
}

type TPSMeasurementDescriptor = {
  key?: string;
  state?: string | null;
  reason?: string | null;
  unit?: string | null;
  display_unit?: string | null;
  currency?: string | null;
  currency_source?: string | null;
  source?: string | null;
  evidence_basis?: string[];
};

function resolveTPSReportingCurrency(
  performance: TPSPerformanceState,
  claimMetricsMetadata: Record<string, unknown> | null,
): string | null {
  const source = performance as unknown as Record<string, unknown>;
  const performanceMetadata = isRecord(source.metadata) ? source.metadata : null;
  const nestedClaimNormalization =
    claimMetricsMetadata && isRecord(claimMetricsMetadata.currency_normalization)
      ? claimMetricsMetadata.currency_normalization
      : null;
  const nestedPerformanceNormalization =
    performanceMetadata && isRecord(performanceMetadata.currency_normalization)
      ? performanceMetadata.currency_normalization
      : null;

  const candidates = [
    source.reporting_currency,
    claimMetricsMetadata?.reporting_currency,
    nestedClaimNormalization?.reporting_currency,
    performanceMetadata?.reporting_currency,
    nestedPerformanceNormalization?.reporting_currency,
  ];

  for (const candidate of candidates) {
    if (typeof candidate === "string" && candidate.trim()) {
      return candidate.trim().toUpperCase();
    }
  }

  return null;
}

const TPS_MEASUREMENT_FALLBACKS: Record<
  string,
  Pick<TPSMeasurementDescriptor, "unit" | "display_unit">
> = {
  trade_count: { unit: "COUNT", display_unit: "count" },
  order_count: { unit: "COUNT", display_unit: "count" },
  execution_count: { unit: "COUNT", display_unit: "count" },
  deal_count: { unit: "COUNT", display_unit: "count" },
  open_position_count: { unit: "COUNT", display_unit: "count" },

  net_profit: { unit: "CURRENCY", display_unit: "currency" },
  gross_profit: { unit: "CURRENCY", display_unit: "currency" },
  gross_loss: { unit: "CURRENCY", display_unit: "currency" },
  expectancy: { unit: "CURRENCY", display_unit: "currency" },
  average_win: { unit: "CURRENCY", display_unit: "currency" },
  average_loss: { unit: "CURRENCY", display_unit: "currency" },
  max_drawdown: { unit: "CURRENCY", display_unit: "currency" },
  unrealized_pnl: { unit: "CURRENCY", display_unit: "currency" },
  execution_cost: { unit: "CURRENCY", display_unit: "currency" },
  total_commission: { unit: "CURRENCY", display_unit: "currency" },
  total_fees: { unit: "CURRENCY", display_unit: "currency" },
  mark_to_market: { unit: "CURRENCY", display_unit: "currency" },

  profit_factor: { unit: "RATIO", display_unit: "ratio" },
  payoff_ratio: { unit: "RATIO", display_unit: "ratio" },
  sharpe: { unit: "RATIO", display_unit: "ratio" },
  sortino: { unit: "RATIO", display_unit: "ratio" },
  recovery_factor: { unit: "RATIO", display_unit: "ratio" },
  execution_consistency: { unit: "RATIO", display_unit: "ratio" },
  position_turnover: { unit: "RATIO", display_unit: "ratio" },

  win_rate: { unit: "RATE", display_unit: "%" },
  loss_rate: { unit: "RATE", display_unit: "%" },
  fill_rate: { unit: "RATE", display_unit: "%" },
  unfilled_rate: { unit: "RATE", display_unit: "%" },
  partial_fill_rate: { unit: "RATE", display_unit: "%" },
  cancellation_rate: { unit: "RATE", display_unit: "%" },
  rejection_rate: { unit: "RATE", display_unit: "%" },

  trade_duration: { unit: "SECONDS", display_unit: "seconds" },
  holding_duration: { unit: "SECONDS", display_unit: "seconds" },
  order_lifecycle_duration: { unit: "SECONDS", display_unit: "seconds" },
  execution_latency: {
    unit: "MILLISECONDS",
    display_unit: "milliseconds",
  },
  quote_freshness: { unit: "SECONDS", display_unit: "seconds" },

  trade_frequency: {
    unit: "COUNT_PER_DAY",
    display_unit: "count / day",
  },
  volatility: {
    unit: "RETURN_STDDEV",
    display_unit: "return standard deviation",
  },

  average_execution_price: {
    unit: "PRICE_QUOTE",
    display_unit: "price quote",
  },
  slippage: {
    unit: "PRICE_DELTA",
    display_unit: "price delta",
  },
  execution_price_context: {
    unit: "PRICE_DELTA",
    display_unit: "price delta",
  },
  execution_price_comparison: {
    unit: "PRICE_DELTA",
    display_unit: "price delta",
  },
  spread: {
    unit: "PRICE_DELTA",
    display_unit: "price delta",
  },
  spread_at_execution: {
    unit: "PRICE_DELTA",
    display_unit: "price delta",
  },
  valuation_reference: {
    unit: "PRICE_QUOTE",
    display_unit: "price quote",
  },
};

function readTPSOutputMeasurement(
  performance: TPSPerformanceState,
  key: string,
): TPSMeasurementDescriptor | null {
  const source = performance as unknown as Record<string, unknown>;

  const claimMetrics = source.claim_metrics;
  const claimMetricsMetadata =
    isRecord(claimMetrics) && isRecord(claimMetrics.metadata)
      ? claimMetrics.metadata
      : null;

  const metadataCandidates = [
    source.derived_output_metadata,
    source.output_measurement_metadata,
    source.measurement_metadata,
    claimMetricsMetadata?.derived_output_metadata,
    claimMetricsMetadata?.output_measurement_metadata,
    claimMetricsMetadata?.measurement_metadata,
  ];

  for (const candidate of metadataCandidates) {
    if (!isRecord(candidate)) continue;

    const direct =
      candidate[key] ??
      candidate[normalizeOutputKey(key)];

    if (isRecord(direct)) {
      return {
        state:
          typeof direct.state === "string"
            ? direct.state
            : null,
        reason:
          typeof direct.reason === "string"
            ? direct.reason
            : null,
        key:
          typeof direct.key === "string"
            ? direct.key
            : key,
        unit:
          typeof direct.unit === "string"
            ? direct.unit
            : null,
        display_unit:
          typeof direct.display_unit === "string"
            ? direct.display_unit
            : null,
        currency:
          typeof direct.currency === "string"
            ? direct.currency
            : resolveTPSReportingCurrency(performance, claimMetricsMetadata),
        currency_source:
          typeof direct.currency_source === "string"
            ? direct.currency_source
            : null,
        evidence_basis: Array.isArray(direct.evidence_basis)
          ? direct.evidence_basis.filter(
              (item): item is string => typeof item === "string",
            )
          : undefined,
      };
    }
  }

  const metadata = source.metadata;

  if (isRecord(metadata)) {
    const nestedCandidates = [
      metadata.derived_output_metadata,
      metadata.output_measurement_metadata,
      metadata.measurement_metadata,
    ];

    for (const candidate of nestedCandidates) {
      if (!isRecord(candidate)) continue;

      const direct =
        candidate[key] ??
        candidate[normalizeOutputKey(key)];

      if (isRecord(direct)) {
        return {
          state:
            typeof direct.state === "string"
              ? direct.state
              : null,
          reason:
            typeof direct.reason === "string"
              ? direct.reason
              : null,
          key:
            typeof direct.key === "string"
              ? direct.key
              : key,
          unit:
            typeof direct.unit === "string"
              ? direct.unit
              : null,
          display_unit:
            typeof direct.display_unit === "string"
              ? direct.display_unit
              : null,
          currency:
            typeof direct.currency === "string"
              ? direct.currency
              : resolveTPSReportingCurrency(performance, claimMetricsMetadata),
          currency_source:
            typeof direct.currency_source === "string"
              ? direct.currency_source
              : null,
          evidence_basis: Array.isArray(direct.evidence_basis)
            ? direct.evidence_basis.filter(
                (item): item is string => typeof item === "string",
              )
            : undefined,
        };
      }
    }
  }

  const fallback = TPS_MEASUREMENT_FALLBACKS[normalizeOutputKey(key)];

  if (fallback) {
    return {
      key,
      state: null,
      reason: null,
      unit: fallback.unit,
      display_unit: fallback.display_unit,
      currency:
        fallback.unit === "CURRENCY"
          ? resolveTPSReportingCurrency(performance, null)
          : null,
      currency_source:
        fallback.unit === "CURRENCY"
          ? "reporting_currency"
          : null,
      evidence_basis: undefined,
    };
  }

  return null;
}

function humanizeTPSUnit(unit: string): string {
  const normalized = unit.trim().toUpperCase();
  const labels: Record<string, string> = {
    CURRENCY: "currency",
    RATE: "%",
    RATIO: "ratio",
    MULTIPLE: "multiple",
    COUNT: "count",
    OBSERVATIONS: "observations",
    INDEX: "index",
    PRICE: "price",
    POINTS: "points",
    PIPS: "pips",
    TICKS: "ticks",
    SECONDS: "seconds",
    MILLISECONDS: "milliseconds",
    MINUTES: "minutes",
    HOURS: "hours",
    DAYS: "days",
    COUNT_PER_DAY: "count / day",
    RETURN_STDDEV: "return standard deviation",
    PRICE_DELTA: "price delta",
    PRICE_QUOTE: "price quote",
    CURRENCY_SERIES_SUMMARY: "currency series",
    CURRENCY_BY_SYMBOL: "currency by symbol",
    CURRENCY_BY_STRATEGY: "currency by strategy",
    CURRENCY_SERIES: "currency series",
    FILL_DISTRIBUTION: "fill distribution",
  };

  return labels[normalized] ?? displayValue(unit);
}

function formatTPSMeasurement(
  value: unknown,
  measurement: TPSMeasurementDescriptor | null,
): ReactNode {
  if (value === null || value === undefined || value === "") {
    return <span className="text-slate-500">No canonical value displayed</span>;
  }

  /*
   * Structured values are rendered by the existing TPS structured renderer.
   * Measurement units are attached only to scalar values.
   */
  if (
    typeof value !== "number" &&
    typeof value !== "string"
  ) {
    return formatTPSStructuredValue(value);
  }

  const scalar = String(value);

  if (!measurement) {
    return <span>{scalar}</span>;
  }

  const unit = measurement.unit?.trim().toUpperCase() ?? "";
  const displayUnitRaw =
    measurement.display_unit?.trim() ||
    measurement.unit?.trim() ||
    "";
  const displayUnit = humanizeTPSUnit(displayUnitRaw);

  /*
   * Currency-valued outputs.
   *
   * The currency comes from TPS/Currency V2 metadata; it is never hard-coded.
   */
  if (unit === "CURRENCY") {
    const currency = measurement.currency?.trim().toUpperCase();

    if (currency && typeof value === "number") {
      try {
        return (
          <span>
            {new Intl.NumberFormat(undefined, {
              style: "currency",
              currency,
              maximumFractionDigits: 2,
            }).format(value)}
          </span>
        );
      } catch {
        return (
          <span>
            {scalar} {currency}
          </span>
        );
      }
    }

    return (
      <span>
        {scalar}
        {currency ? ` ${currency}` : ""}
      </span>
    );
  }

  /*
   * Rates are canonical ratios such as 0.5283 and are displayed as
   * percentages only when TPS identifies the measurement as RATE.
   */
  if (
    unit === "RATE" ||
    displayUnit === "%" ||
    displayUnit.toLowerCase() === "percent"
  ) {
    if (typeof value === "number") {
      return <span>{(value * 100).toFixed(2)}%</span>;
    }

    return <span>{scalar}</span>;
  }

  /*
   * Ratio values such as Profit Factor, Sharpe and Sortino remain ratios.
   * The measurement badge below the value is the sole unit presentation.
   */
  if (
    unit === "RATIO" ||
    unit === "MULTIPLE"
  ) {
    const numericValue = Number(value);
    return (
      <span>
        {Number.isFinite(numericValue)
          ? numericValue.toFixed(2)
          : scalar}
      </span>
    );
  }

  /*
   * Duration/temporal values are formatted into a human-readable scalar.
   * The declared unit remains in the measurement badge below the value.
   */
  if (
    unit === "SECONDS" ||
    unit === "MILLISECONDS" ||
    unit === "MINUTES" ||
    unit === "HOURS" ||
    unit === "DAYS"
  ) {
    if (typeof value === "number") {
      return <span>{formatHumanDuration(value, unit)}</span>;
    }

    return <span>{scalar}</span>;
  }

  /*
   * Counts remain plain scalar values. The declared unit is displayed below.
   */
  if (unit === "COUNT" || unit === "OBSERVATIONS" || unit === "INDEX") {
    const numericValue = Number(value);
    return <span>{Number.isFinite(numericValue) ? formatCount(numericValue) : scalar}</span>;
  }

  /* Generic scalar outputs use bounded semantic precision instead of raw
   * floating-point serialization. The canonical numeric value is unchanged. */
  if (typeof value === "number" && Number.isFinite(value)) {
    return <span>{value.toLocaleString(undefined, { maximumFractionDigits: 4 })}</span>;
  }
  return <span>{scalar}</span>;
}

function formatHumanDuration(
  value: number,
  unit: string,
): string {
  const normalized = unit.trim().toUpperCase();

  let seconds = value;

  if (normalized === "MILLISECONDS") {
    seconds = value / 1000;
  } else if (normalized === "MINUTES") {
    seconds = value * 60;
  } else if (normalized === "HOURS") {
    seconds = value * 3600;
  } else if (normalized === "DAYS") {
    seconds = value * 86400;
  }

  if (seconds >= 86400) {
    return `${(seconds / 86400).toFixed(2)} days`;
  }

  if (seconds >= 3600) {
    return `${(seconds / 3600).toFixed(2)} hours`;
  }

  if (seconds >= 60) {
    return `${(seconds / 60).toFixed(2)} minutes`;
  }

  if (normalized === "MILLISECONDS") {
    return `${value.toFixed(2)} milliseconds`;
  }

  return `${seconds.toFixed(2)} seconds`;
}

function hasProcessedOutputValue(value: unknown): boolean {
  return (
    value !== null &&
    value !== undefined &&
    !(typeof value === "string" && value.trim() === "")
  );
}

function InlineTagList({
  values,
  empty,
}: {
  values: readonly string[];
  empty: string;
}) {
  if (!values.length) {
    return <span className="text-xs text-slate-600">{empty}</span>;
  }

  return (
    <div className="flex flex-wrap gap-1.5">
      {values.map((value, index) => (
        <span
          key={`${value}-${index}`}
          className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-[11px] font-medium text-slate-700"
        >
          {labelize(displayInstitutionalSystemValue(value))}
        </span>
      ))}
    </div>
  );
}

function CapabilityStateBadge({ value }: { value: string }) {
  const normalized = value.toUpperCase();

  let tone: "neutral" | "success" | "warning" | "danger" | "info" = "neutral";

  if (normalized === "OBSERVED" || normalized === "COMPUTABLE") {
    tone = "success";
  } else if (normalized === "PARTIAL" || normalized === "UNKNOWN") {
    tone = "warning";
  } else if (normalized === "INSUFFICIENT") {
    tone = "danger";
  } else if (normalized === "UNAVAILABLE" || normalized === "NOT_REPORTED") {
    tone = "neutral";
  } else if (normalized === "NOT_APPLICABLE" || normalized === "STATE NOT MATERIALIZED") {
    tone = "info";
  }

  return <Badge value={displayValue(normalized)} tone={tone} />;
}

type EvidenceCapabilityRecord = {
  evidence_type: string;
  state: string;
  observed_count: number;
  establishes: string[];
  derived_outputs: string[];
  processing_domain?: string | null;
  downstream_domains: string[];
  minimum_inputs?: string[];
  notes?: string | null;
};

function readCapabilityRecords(
  evidence: UCSClaimResponse["state"]["evidence"] | undefined,
): EvidenceCapabilityRecord[] {
  if (!evidence) {
    return [];
  }

  const source = evidence as unknown as Record<string, unknown>;
  const raw = source["evidence_capabilities"] ?? source["capabilities"];

  if (!Array.isArray(raw)) {
    return [];
  }

  return raw.filter(isEvidenceCapabilityRecord).map((item) => ({
    ...item,
    observed_count: Number.isFinite(Number(item.observed_count))
      ? Number(item.observed_count)
      : 0,
    establishes: Array.isArray(item.establishes) ? item.establishes : [],
    derived_outputs: Array.isArray(item.derived_outputs)
      ? item.derived_outputs
      : [],
    downstream_domains: Array.isArray(item.downstream_domains)
      ? item.downstream_domains
      : [],
  }));
}

function isEvidenceCapabilityRecord(
  value: unknown,
): value is EvidenceCapabilityRecord {
  if (!isRecord(value)) {
    return false;
  }

  return (
    typeof value.evidence_type === "string" &&
    typeof value.state === "string"
  );
}

function TVSInstitutionalScorePanel({
  verification,
}: {
  verification: NonNullable<UCSClaimResponse["state"]["verification"]>;
}) {
  const verificationRecord = verification as unknown as Record<string, unknown>;
  const score =
    verification.verification_score ??
    verificationRecord.score ??
    verification.assessed_verification_score ??
    null;
  const maximum =
    verification.verification_maximum ??
    verificationRecord.maximum_points ??
    verification.assessed_verification_maximum ??
    verification.maximum_points ??
    null;
  const state = String(
    verification.verification_state ??
      verificationRecord.state ??
      "NOT_ESTABLISHED",
  );
  const band = String(
    verification.verification_band ??
      verificationRecord.band ??
      "NOT_ESTABLISHED",
  );

  const displayScore =
    typeof score === "number" || typeof score === "string"
      ? score
      : null;

  const displayMaximum =
    typeof maximum === "number" || typeof maximum === "string"
      ? maximum
      : null;

  const scoreText =
    displayScore == null
      ? "Not supplied by TVS"
      : displayMaximum == null
        ? formatValue(displayScore)
        : `${formatValue(displayScore)} / ${formatValue(displayMaximum)}`;

  const componentCount = Object.values(
    verification.component_states ?? {},
  ).filter(Boolean).length;

  return (
    <div className="space-y-5">
      <div className="grid gap-4 xl:grid-cols-[1.35fr_0.65fr]">
        <section className="min-w-0 overflow-hidden rounded-[24px] border border-slate-800 bg-slate-950 p-6 text-white shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-400">
                TVS · Canonical Verification
              </div>
              <div className="mt-2 text-sm font-medium text-slate-200">
                Claim-specific verification result · TVS remains the sole verification authority.
              </div>
            </div>
            <Badge value={displayValue(state)} tone="info" />
          </div>

          <div className="mt-7 grid gap-5 sm:grid-cols-[1fr_auto] sm:items-end">
            <div className="min-w-0">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">
                Verification score
              </div>
              <div className="mt-2 break-words text-4xl font-semibold tracking-tight text-white sm:text-5xl">
                {scoreText}
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                <MiniTag value={`Band · ${labelize(band)}`} tone="info" />
                {verification.score_basis ? (
                  <MiniTag
                    value={`Basis · ${labelize(String(verification.score_basis))}`}
                    tone="neutral"
                  />
                ) : null}
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-1 sm:min-w-[180px]">
              <div className="rounded-2xl border border-white/10 bg-white/5 p-3">
                <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                  Components
                </div>
                <div className="mt-1 text-xl font-semibold text-white">
                  {componentCount || "—"}
                </div>
              </div>
              <div className="rounded-2xl border border-white/10 bg-white/5 p-3">
                <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                  Certificate
                </div>
                <div className="mt-1 break-all text-xs font-medium text-slate-200">
                  {verification.certificate_id ?? "Not available"}
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="min-w-0 rounded-[24px] border border-slate-200 bg-white p-5 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
            Verification context
          </div>
          <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-1">
            <SummaryMetric
              label="Assessed Score"
              value={
                verification.assessed_verification_score == null
                  ? "Not supplied"
                  : formatValue(verification.assessed_verification_score)
              }
              detail="TVS-provided assessed component score."
            />
            <SummaryMetric
              label="Assessed Maximum"
              value={
                verification.assessed_verification_maximum == null
                  ? "Not supplied"
                  : formatValue(verification.assessed_verification_maximum)
              }
              detail="TVS-provided assessed denominator."
            />
            <SummaryMetric
              label="System Version"
              value={UI_SYSTEM_VERSION}
              detail="Current user-facing system release represented by this claim view."
            />
            <SummaryMetric
              label="Generated"
              value={formatDateTime(verification.generated_at)}
              detail="Certificate generation timestamp."
            />
          </div>
        </section>
      </div>

      <section className="overflow-hidden rounded-[24px] border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-200 bg-slate-50 px-5 py-4">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="min-w-0">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                TVS component scorecard
              </div>
              <div className="mt-1 max-w-3xl text-sm leading-6 text-slate-600">
                Scores, denominators, states and component details are read directly from TVS. UCS does not recalculate any verification score.
              </div>
            </div>
            <Badge
              value={verification.reasoning_available ? "REASONING AVAILABLE" : "CERTIFICATE PROJECTED"}
              tone="neutral"
            />
          </div>
        </div>
        <div className="p-5">
          <VerificationScoreGrid verification={verification} />
          <GovernanceScoringBreakdown verification={verification} />
        </div>
      </section>

      {verification.limitations?.length ? (
        <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-amber-800">
            TVS limitations
          </div>
          <div className="mt-2 space-y-1.5 text-sm leading-6 text-amber-950">
            {verification.limitations.map((item, index) => (
              <div key={`${item}-${index}`} className="break-words">
                {item}
              </div>
            ))}
          </div>
        </section>
      ) : null}

      {verification.notes?.length ? (
        <section className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
            TVS notes
          </div>
          <div className="mt-2 space-y-1.5 text-sm leading-6 text-slate-700">
            {verification.notes.map((item, index) => (
              <div key={`${item}-${index}`} className="break-words">
                {item}
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}

function GovernanceScoringBreakdown({
  verification,
}: {
  verification: NonNullable<UCSClaimResponse["state"]["verification"]>;
}) {
  const source = verification as unknown as Record<string, unknown>;
  const details = isRecord(source.component_details)
    ? source.component_details
    : {};

  const component = (key: string): Record<string, unknown> =>
    isRecord(details[key]) ? details[key] : {};

  const review = component("reviews");
  const disputes = component("disputes");
  const governance = component("governance");

  const reviewScore = review.canonical_score ?? verification.review_score ?? null;
  const reviewMaximum = review.canonical_maximum ?? verification.review_maximum ?? null;
  const disputeScore = disputes.canonical_score ?? verification.dispute_score ?? null;
  const disputeMaximum = disputes.canonical_maximum ?? verification.dispute_maximum ?? null;
  const governanceScore = governance.canonical_score ?? verification.governance_score ?? null;
  const governanceMaximum = governance.canonical_maximum ?? verification.governance_maximum ?? null;

  const reviewAssessment = review.primary_assessment ??
    (isRecord(review.details) ? review.details.primary_assessment : null);
  const reviewConfidence = review.primary_confidence ??
    (isRecord(review.details) ? review.details.primary_confidence : null);
  const reviewDirectional = review.directional_contribution ??
    review.average_directional_contribution ??
    (isRecord(review.details)
      ? review.details.directional_contribution ?? review.details.average_directional_contribution
      : null);
  const reviewCount = review.review_count ??
    review.scored_review_count ??
    (isRecord(review.details) ? review.details.review_count ?? review.details.scored_review_count : null);

  const disputeActive = disputes.active_disputes ?? disputes.open_disputes ??
    (isRecord(disputes.details) ? disputes.details.active_disputes ?? disputes.details.open_disputes : null);
  const disputePenalty = disputes.active_penalty ??
    (isRecord(disputes.details) ? disputes.details.active_penalty : null);

  const approvalContribution = governance.approval_contribution ??
    (isRecord(governance.details) ? governance.details.approval_contribution : null);
  const approvedApprovals = governance.approved_approvals ??
    (isRecord(governance.details) ? governance.details.approved_approvals : null);
  const challengePenalty = governance.challenge_penalty ??
    (isRecord(governance.details) ? governance.details.challenge_penalty : null);
  const activeChallenges = governance.active_challenges ??
    (isRecord(governance.details) ? governance.details.active_challenges : null);

  const formatPoints = (value: unknown, maximum: unknown) => {
    const score = typeof value === "number" ? value : Number(value);
    const max = typeof maximum === "number" ? maximum : Number(maximum);
    if (!Number.isFinite(score)) return "Not supplied";
    return Number.isFinite(max)
      ? `${score.toFixed(2)} / ${max.toFixed(2)}`
      : score.toFixed(2);
  };

  const formatContribution = (value: unknown) => {
    const numeric = typeof value === "number" ? value : Number(value);
    if (!Number.isFinite(numeric)) return "Not supplied";
    return `${numeric >= 0 ? "+" : ""}${numeric.toFixed(2)}`;
  };

  const assessmentLabel = (value: unknown) => {
    const token = String(value ?? "").trim();
    return token ? labelize(displayInstitutionalSystemValue(token)) : "Not supplied";
  };

  const recordCountText = (value: unknown) => {
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return "Not supplied";
    return Math.trunc(numeric).toLocaleString("en-US");
  };

  const cards = [
    {
      title: "Independent Review",
      score: formatPoints(reviewScore, reviewMaximum),
      accent: "border-blue-200 bg-blue-50/70",
      fields: [
        ["Assessment", assessmentLabel(reviewAssessment)],
        ["Confidence", reviewConfidence == null ? "Not supplied" : `${Number(reviewConfidence).toFixed(0)}%`],
        ["Directional contribution", formatContribution(reviewDirectional)],
        ["Reviews", recordCountText(reviewCount)],
      ],
      note: "Directional assessment and confidence are canonical TVS scoring inputs.",
      badge: "TVS COMPONENT",
    },
    {
      title: "Dispute Resolution",
      score: formatPoints(disputeScore, disputeMaximum),
      accent: "border-amber-200 bg-amber-50/70",
      fields: [
        ["Active disputes", recordCountText(disputeActive)],
        ["Active penalty", disputePenalty == null ? "Not supplied" : `−${Number(disputePenalty).toFixed(2)}`],
        ["Resolved", recordCountText(disputes.resolved_disputes)],
        ["Dismissed / withdrawn", recordCountText(disputes.dismissed_disputes)],
      ],
      note: "Active unresolved disputes reduce the fixed 8-point component; resolution removes the active penalty.",
      badge: "TVS COMPONENT",
    },
    {
      title: "Claim Approval",
      score: governanceMaximum == null ? "Parent Governance not supplied" : `Governance ${formatPoints(governanceScore, governanceMaximum)}`,
      accent: "border-emerald-200 bg-emerald-50/70",
      fields: [
        ["Approved decisions", recordCountText(approvedApprovals)],
        ["Directional contribution", formatContribution(approvalContribution)],
        ["Per approved decision", "+1.00"],
        ["Scoring scope", "Within Governance / 12"],
      ],
      note: "Approval is a bounded Governance contribution, not a standalone TVS component.",
      badge: "WITHIN GOVERNANCE",
    },
    {
      title: "Claim Challenge",
      score: governanceMaximum == null ? "Parent Governance not supplied" : `Governance ${formatPoints(governanceScore, governanceMaximum)}`,
      accent: "border-rose-200 bg-rose-50/70",
      fields: [
        ["Active challenges", recordCountText(activeChallenges)],
        ["Directional contribution", challengePenalty == null ? "Not supplied" : `−${Number(challengePenalty).toFixed(2)}`],
        ["Per active challenge", "−1.50"],
        ["Scoring scope", "Within Governance / 12"],
      ],
      note: "Active challenges reduce the bounded Governance component; adjudication remains governed by workflow state.",
      badge: "WITHIN GOVERNANCE",
    },
  ] as const;

  const [breakdownExpanded, setBreakdownExpanded] = useState(false);

  return (
    <section className="mt-5 overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm">
      <button
        type="button"
        onClick={() => setBreakdownExpanded((current) => !current)}
        aria-expanded={breakdownExpanded}
        className="flex w-full items-start justify-between gap-4 border-b border-slate-200 bg-slate-50 px-6 py-5 text-left transition hover:bg-slate-100"
      >
        <span className="min-w-0 max-w-4xl">
          <span className="block text-[10px] font-semibold uppercase tracking-[0.18em] text-indigo-700">
            Governance scoring detail
          </span>
          <span className="mt-2 block text-lg font-semibold tracking-tight text-slate-950">
            Canonical TVS contribution breakdown
          </span>
          <span className="mt-2 block text-sm leading-6 text-slate-600">
            This section exposes the canonical component details already materialized by TVS. The Internal Claim View does not recalculate the score.
          </span>
        </span>
        <span className="flex shrink-0 items-center gap-2">
          <Badge value="TVS OWNED" tone="info" />
          <span className="rounded-full border border-slate-300 bg-white px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-600">
            {breakdownExpanded ? "Collapse" : "Expand"}
          </span>
        </span>
      </button>

      {breakdownExpanded ? (
        <div className="grid gap-4 p-6 xl:grid-cols-2">
        {cards.map((card) => (
          <article key={card.title} className={`rounded-2xl border p-5 ${card.accent}`}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.17em] text-slate-500">
                  {card.badge}
                </div>
                <h4 className="mt-2 text-lg font-semibold text-slate-950">{card.title}</h4>
              </div>
              <div className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-950">
                {card.score}
              </div>
            </div>

            <div className="mt-5 grid gap-3 sm:grid-cols-2">
              {card.fields.map(([field, value]) => (
                <div key={field} className="rounded-xl border border-slate-200 bg-white/80 p-3">
                  <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">
                    {field}
                  </div>
                  <div className="mt-1 break-words text-sm font-semibold text-slate-900">
                    {String(value)}
                  </div>
                </div>
              ))}
            </div>

            <div className="mt-4 text-xs leading-5 text-slate-600">
              {card.note}
            </div>
          </article>
        ))}
        </div>
      ) : null}
    </section>
  );
}

function VerificationScoreGrid({
  verification,
}: {
  verification: NonNullable<UCSClaimResponse["state"]["verification"]>;
}) {
  const source = verification as unknown as Record<string, unknown>;
  const componentStates = verification.component_states ?? {};
  const componentDetails = verification.component_details ?? {};

  const rows: Array<{
    label: string;
    key: keyof typeof verification;
    maximumKey: keyof typeof verification;
    stateKey: string;
  }> = [
    { label: "Evidence", key: "evidence_score", maximumKey: "evidence_maximum", stateKey: "evidence" },
    { label: "Integrity", key: "integrity_score", maximumKey: "integrity_maximum", stateKey: "integrity" },
    { label: "Governance", key: "governance_score", maximumKey: "governance_maximum", stateKey: "governance" },
    { label: "Transparency", key: "transparency_score", maximumKey: "transparency_maximum", stateKey: "transparency" },
    { label: "Stability", key: "stability_score", maximumKey: "stability_maximum", stateKey: "stability" },
    { label: "Network", key: "network_score", maximumKey: "network_maximum", stateKey: "network" },
    { label: "Reviews", key: "review_score", maximumKey: "review_maximum", stateKey: "reviews" },
    { label: "Disputes", key: "dispute_score", maximumKey: "dispute_maximum", stateKey: "disputes" },
  ];

  const stateTone = (value: string) => {
    const normalized = value.toUpperCase();
    if (["ASSESSED", "COMPUTED", "AVAILABLE", "VALID", "PUBLISHED", "STABLE", "TRANSPARENT"].includes(normalized)) {
      return "success" as const;
    }
    if (["LIMITED", "CONTEXT_INCOMPLETE", "INSUFFICIENT", "PENDING_V2"].includes(normalized)) {
      return "warning" as const;
    }
    return "neutral" as const;
  };

  return (
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
      {rows.map(({ label, key, maximumKey, stateKey }) => {
        const rawDetail = componentDetails[stateKey];
        const detailRecord = isRecord(rawDetail) ? rawDetail : {};
        const canonicalScore = detailRecord.canonical_score;
        const canonicalMaximum = detailRecord.canonical_maximum;
        const score = source[key as string] ?? canonicalScore;
        const maximum = source[maximumKey as string] ?? canonicalMaximum;
        const state = String(
          componentStates[stateKey] ??
            detailRecord.assessment_state ??
            "",
        ).trim().toUpperCase();
        const reason = typeof detailRecord.reason === "string" ? detailRecord.reason : null;

        const hasScore = score !== null && score !== undefined;
        const hasMaximum = maximum !== null && maximum !== undefined;
        const aggregateAvailable =
          verification.verification_score !== null &&
          verification.verification_score !== undefined;
        const value = hasScore
          ? hasMaximum
            ? `${formatUnknownScalar(score)} / ${formatUnknownScalar(maximum)}`
            : formatUnknownScalar(score)
          : aggregateAvailable
            ? "Component detail unavailable"
            : "Not supplied by TVS";

        return (
          <article
            key={label}
            className="min-w-0 rounded-2xl border border-slate-200 bg-slate-50 p-4"
          >
            <div className="flex min-w-0 items-start justify-between gap-3">
              <div className="min-w-0 max-w-full">
                <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                  {label}
                </div>
                <div className="mt-2 break-words text-2xl font-semibold tracking-tight text-slate-950">
                  {value}
                </div>
              </div>
              <div className="shrink-0 whitespace-nowrap">
                <Badge
                  value={displayValue(
                    state ||
                      (hasScore
                        ? "ASSESSED"
                        : aggregateAvailable
                          ? "PROJECTION PENDING"
                          : "NOT SUPPLIED"),
                  )}
                  tone={stateTone(
                    state ||
                      (hasScore
                        ? "ASSESSED"
                        : aggregateAvailable
                          ? "LIMITED"
                          : "NOT SUPPLIED"),
                  )}
                />
              </div>
            </div>

            {reason ? (
              <div className="mt-3 break-words text-xs leading-5 text-slate-600">
                {reason}
              </div>
            ) : null}

            <div className="mt-3 flex flex-wrap gap-2 border-t border-slate-200 pt-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-400">
              <span>
                {hasMaximum
                  ? "TVS denominator supplied"
                  : aggregateAvailable
                    ? "Component denominator unavailable in current snapshot"
                    : "Denominator not supplied"}
              </span>
              {isRecord(detailRecord) && typeof detailRecord.scoring_included === "boolean" ? (
                <span>
                  {detailRecord.scoring_included ? "Included in score" : "Excluded from score"}
                </span>
              ) : null}
            </div>
          </article>
        );
      })}
    </div>
  );
}

function trustIntelligenceRequiredCoverage(
  evidence: UCSClaimResponse["state"]["evidence"] | undefined,
): string {
  const required = Number(evidence?.required_requirement_count);
  const matched = Number(evidence?.matched_required_requirement_count);
  if (Number.isFinite(required) && required > 0 && Number.isFinite(matched)) {
    return formatRatio(matched / required);
  }
  return formatRatio(evidence?.evidence_class_coverage_ratio);
}

function MetricGrid({
  values,
}: {
  values: Array<[string, number | null | undefined]>;
}) {
  return (
    <div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
      {values.map(([label, value]) => (
        <Metric
          key={label}
          label={label}
          value={formatValue(value)}
        />
      ))}
    </div>
  );
}

function TrustIntelligenceSection({
  claimType,
  value,
  claimIntelligence,
}: {
  claimType: UCSClaimType;
  value: Record<string, unknown> | null;
  claimIntelligence?: Record<string, unknown> | null;
}) {
  if (!value) {
    return (
      <UnavailableNotice
        title="Trust Intelligence state not exposed"
        detail="The canonical snapshot does not expose claim-facing Trust Intelligence state."
      />
    );
  }

  const status =
    typeof value.materialization_status === "string"
      ? value.materialization_status.trim().toUpperCase()
      : null;

  const currentTrust = compactInstitutionalToken(
    value.current_trust_state ?? "NOT_MATERIALIZED",
  );
  const historicalTrust = compactInstitutionalToken(
    value.historical_trust_state ?? "NOT_MATERIALIZED",
  );
  const trend = compactInstitutionalToken(
    value.trust_trend ?? "NOT_MATERIALIZED",
  );
  const revalidation = compactInstitutionalToken(
    value.revalidation_trigger_state ?? "NOT_MATERIALIZED",
  );

  const priorities = Array.isArray(value.improvement_priorities)
    ? value.improvement_priorities.map((item) => displayInstitutionalSystemValue(item)).join(" · ")
    : "No additional improvement priority was identified by the claim-facing synthesis engine.";

  const revalidationReasons = Array.isArray(value.revalidation_reasons)
    ? value.revalidation_reasons.map((item) => displayInstitutionalSystemValue(item)).join(" · ")
    : "No material revalidation trigger was observed by this claim-facing engine.";

  const synthesized =
    status === "CLAIM_CONTRIBUTION_SYNTHESIZED" ||
    status === "CROSS_PILLAR_SYNTHESIZED";

  const trustDrivers = Array.isArray(value.trust_drivers) ? value.trust_drivers.map((item) => displayInstitutionalSystemValue(item)) : [];
  const revalidationTriggers = Array.isArray(value.revalidation_triggers) ? value.revalidation_triggers.map((item) => displayInstitutionalSystemValue(item)) : [];
  const eliteRelationships = Array.isArray(value.elite_relationships) ? value.elite_relationships.map((item) => displayInstitutionalSystemValue(item)) : [];
  const claimQuestion = displayInstitutionalSystemValue(value.institutional_question ?? claimIntelligence?.institutional_question ?? "Not stated");
  const claimPurpose = displayInstitutionalSystemValue(value.purpose ?? claimIntelligence?.purpose ?? "Not stated");
  const decisionContext = displayInstitutionalSystemValue(value.decision_context ?? claimIntelligence?.decision_supported ?? claimIntelligence?.decision_context ?? "Not stated");

  return (
    <div className="mt-4 space-y-4">
      <div className="rounded-2xl border border-blue-200 bg-blue-50 p-5 shadow-sm">
        <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-blue-900">Claim-level contribution context</div>
        <div className="mt-3 grid gap-4 md:grid-cols-3">
          <DefinitionBlock label="Institutional Question" value={claimQuestion} />
          <DefinitionBlock label="Claim Purpose" value={claimPurpose} />
          <DefinitionBlock label="Decision Context" value={decisionContext} />
        </div>
        <div className="mt-4">
          <InstitutionalClaimSummaryPanel
            value={claimIntelligence ?? value}
            title="Claim assessment synthesis"
            tone="emerald"
          />
        </div>
      </div>

      <div className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-300 bg-slate-100 px-4 py-3">
          <div>
            <div className="text-sm font-semibold text-slate-950">
              {displayValue(claimType)} contribution to Trust Intelligence
            </div>
            <div className="mt-1 text-xs leading-5 text-slate-600">
              Claim-facing synthesis derived from already-materialized canonical claim state.
            </div>
          </div>
          <Badge
            value={status ? compactInstitutionalToken(status) : "State not materialized"}
            tone={synthesized ? "success" : "warning"}
          />
        </div>

        <div className="grid gap-3 p-4 sm:grid-cols-2 xl:grid-cols-4">
          {([
            ["Current Trust State", currentTrust],
            ["Historical Trust State", historicalTrust],
            ["Trust Trend", trend],
            ["Revalidation Trigger", revalidation],
          ] as Array<[string, string]>).map(([label, item]) => (
            <div
              key={label}
              className="min-w-0 overflow-hidden rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
            >
              <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                {label}
              </div>
              <div className="mt-2 min-h-[2.75rem] min-w-0">
                <span className="block break-words text-[13px] font-semibold leading-5 text-slate-950 line-clamp-2">
                  {item}
                </span>
              </div>
              <div className="mt-3 border-t border-slate-100 pt-2 text-[9px] font-semibold uppercase tracking-[0.1em] text-slate-400">
                Claim-level state
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="rounded-2xl border border-blue-200 bg-blue-50 p-5 shadow-sm">
        <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-blue-900">
          Synthesis interpretation
        </div>
        <div className="mt-2 text-sm leading-6 text-blue-950">
          {displayInstitutionalSystemValue(
            value.explanation ??
              "The claim-facing Trust Intelligence engine interpreted the current canonical claim state.",
          )}
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-3">
        <CILFindingCategory
          title="Trust Drivers"
          description="Positive evidence or analytical states that support reliance within the defined claim scope."
          values={trustDrivers}
          empty="No claim-specific trust drivers were materialized."
          tone="success"
        />
        <CILFindingCategory
          title="Revalidation Triggers"
          description="Material changes or dependencies that would require the claim state to be reassessed."
          values={revalidationTriggers}
          empty="No claim-specific revalidation triggers were materialized."
          tone="warning"
        />
        <CILFindingCategory
          title="Relationship Dependencies"
          description="Institutional dependencies linking this claim to evidence, reasoning, verification and downstream state."
          values={eliteRelationships}
          empty="No claim-specific relationship dependencies were materialized."
          tone="info"
        />
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-2xl border border-amber-300 bg-amber-50 p-5 shadow-sm">
          <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-amber-950">
            Improvement priorities
          </div>
          <div className="mt-2 text-sm leading-6 text-amber-950">
            {priorities}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-300 bg-slate-100 p-5 shadow-sm">
          <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-700">
            Revalidation / next action
          </div>
          <div className="mt-2 text-sm leading-6 text-slate-800">
            {revalidationReasons}
          </div>
        </div>
      </div>

      <div className="rounded-2xl border border-slate-300 bg-white shadow-sm">
        <div className="border-b border-slate-300 bg-slate-100 px-4 py-3">
          <div className="text-sm font-semibold text-slate-950">
            Trust Intelligence processing state
          </div>
          <div className="mt-1 text-xs leading-5 text-slate-600">
            This is a claim-facing cross-pillar synthesis surface only. Continuous monitoring, affected-claim identification, targeted revalidation and current-versus-historical trust state remain governed backend responsibilities.

          </div>
        </div>
        <div className="grid gap-3 p-4 md:grid-cols-3">
          <Metric
            label="Synthesis Status"
            value={displayInstitutionalSystemValue(
              value.synthesis_status ?? "Not performed",
            )}
          />
          <Metric
            label="Current-State Confidence"
            value={displayInstitutionalSystemValue(
              value.current_state_confidence ??
                value.confidence ??
                "Not established",
            )}
          />
          <Metric
            label={
              String(claimType).toUpperCase() === "TRUST_INTELLIGENCE"
                ? "Pillars Synthesized"
                : "Contribution Scope"
            }
            value={
              String(claimType).toUpperCase() === "TRUST_INTELLIGENCE"
                ? formatValue(
                    typeof value.pillar_count === "number"
                      ? value.pillar_count
                      : "Not supplied",
                  )
                : "CLAIM LEVEL"
            }
          />
        </div>
      </div>
    </div>
  );
}



function TrustIntelligenceEliteAnalytics({
  value,
  analytics,
}: {
  value: Record<string, unknown> | null;
  analytics: UCSClaimResponse["state"]["analytics"] | undefined;
}) {
  if (!value) {
    return null;
  }

  const elite = isRecord(value.elite_analytics)
    ? value.elite_analytics
    : (
      analytics?.domain_output_metadata &&
      isRecord(analytics.domain_output_metadata["trust_intelligence_elite"])
    )
      ? analytics.domain_output_metadata["trust_intelligence_elite"] as Record<string, unknown>
      : null;

  if (!elite) {
    return null;
  }

  const summary = isRecord(elite.summary) ? elite.summary : {};
  const pillars = Array.isArray(elite.pillars)
    ? elite.pillars.filter(isRecord)
    : [];
  const verificationDistribution = isRecord(elite.verification_band_distribution)
    ? elite.verification_band_distribution
    : {};
  const lifecycleDistribution = isRecord(elite.lifecycle_distribution)
    ? elite.lifecycle_distribution
    : {};
  const dependencyGraph = isRecord(elite.dependency_graph)
    ? elite.dependency_graph
    : {};
  const revalidationGraph = isRecord(elite.revalidation_graph)
    ? elite.revalidation_graph
    : {};
  const [hoveredDependency, setHoveredDependency] = useState<Record<string, unknown> | null>(null);

  const formatState = (item: unknown) =>
    displayInstitutionalSystemValue(
      typeof item === "string" ? item : item ?? "NOT_REPORTED",
    );

  const distributionEntries = (record: Record<string, unknown>) =>
    Object.entries(record)
      .map(([key, raw]) => [key, Number(raw) || 0] as [string, number])
      .sort((left, right) => right[1] - left[1]);

  const totalDistribution = (record: Record<string, unknown>) =>
    Math.max(
      1,
      distributionEntries(record).reduce((sum, [, count]) => sum + count, 0),
    );

  const verificationEntries = distributionEntries(verificationDistribution);
  const lifecycleEntries = distributionEntries(lifecycleDistribution);
  const dependencyEdges = Array.isArray(dependencyGraph.edges)
    ? dependencyGraph.edges.filter(isRecord)
    : [];
  const revalidationEdges = Array.isArray(revalidationGraph.edges)
    ? revalidationGraph.edges.filter(isRecord)
    : [];

  const graphPillars = pillars.slice(0, 11);
  const centerX = 500;
  const centerY = 190;
  const radiusX = 390;
  const radiusY = 130;

  return (
    <section className="mt-8 space-y-5">
      <div className="rounded-3xl border border-slate-300 bg-white shadow-sm">
        <div className="border-b border-slate-300 bg-slate-950 px-6 py-5 text-white">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-400">
                Trust Intelligence · Elite Analytics
              </div>
              <div className="mt-1 text-xl font-semibold tracking-tight">
                Cross-pillar institutional state intelligence
              </div>
              <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-300">
                This layer exposes canonical dependency state, freshness, verification distribution,
                lifecycle posture, provenance and governed revalidation topology. It does not calculate
                a new trust score and does not infer unsupported causality.
              </p>
            </div>
            <Badge value="CANONICAL PROJECTION" tone="info" />
          </div>
        </div>

        <div className="grid gap-3 p-5 md:grid-cols-2 xl:grid-cols-5">
          {[
            ["Required Pillars", summary.required_pillars],
            ["Current Pillars", summary.current_pillars],
            ["Stale Pillars", summary.stale_pillars],
            ["Missing Pillars", summary.missing_pillars],
            ["Coverage", summary.coverage_ratio == null
  ? "Not available"
  : formatRatio(readV2Number(summary, "coverage_ratio"))],
          ].map(([label, rawValue]) => (
            <SummaryMetric
              key={String(label)}
              label={String(label)}
              value={formatValue(rawValue)}
              detail="Backend-owned Trust Intelligence dependency projection."
            />
          ))}
        </div>
      </div>

      <div className="grid gap-5 xl:grid-cols-[1.35fr_0.65fr]">
        <section className="rounded-3xl border border-slate-300 bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                Dependency Graph
              </div>
              <div className="mt-1 text-lg font-semibold text-slate-950">
                Trust Intelligence → lower-pillar canonical states
              </div>
            </div>
            <Badge
              value={`${dependencyEdges.length} DEPENDENCIES`}
              tone="info"
            />
          </div>

          <div className="mt-4 overflow-hidden rounded-2xl border border-slate-200 bg-slate-50 p-2">
            <svg
              viewBox="0 0 1000 380"
              className="h-auto w-full"
              role="img"
              aria-label="Trust Intelligence dependency graph"
              onMouseLeave={() => setHoveredDependency(null)}
            >
              {graphPillars.map((pillar, index) => {
                const angle = (-Math.PI / 2) + ((Math.PI * 2) * index) / Math.max(1, graphPillars.length);
                const x = centerX + radiusX * Math.cos(angle);
                const y = centerY + radiusY * Math.sin(angle);
                const label = String(pillar.claim_type ?? "PILLAR").replace(/_/g, " ");
                const state = String(pillar.snapshot_state ?? "UNKNOWN").toUpperCase();
                const boxClass =
                  state === "CURRENT"
                    ? "fill-emerald-50 stroke-emerald-300"
                    : state === "STALE"
                      ? "fill-amber-50 stroke-amber-300"
                      : "fill-rose-50 stroke-rose-300";
                return (
                  <g
                    key={`${label}-${index}`}
                    className="cursor-pointer"
                    onMouseEnter={() => setHoveredDependency(pillar)}
                    onMouseLeave={() => setHoveredDependency(null)}
                  >
                    <line
                      x1={centerX}
                      y1={centerY}
                      x2={x}
                      y2={y}
                      className="stroke-slate-300"
                      strokeWidth="2"
                    />
                    <rect
                      x={x - 70}
                      y={y - 24}
                      width="140"
                      height="48"
                      rx="12"
                      className={boxClass}
                      strokeWidth="2"
                    />
                    <text
                      x={x}
                      y={y - 2}
                      textAnchor="middle"
                      className="fill-slate-900 text-[10px] font-semibold"
                    >
                      {label.length > 21 ? `${label.slice(0, 20)}…` : label}
                    </text>
                    <text
                      x={x}
                      y={y + 14}
                      textAnchor="middle"
                      className="fill-slate-500 text-[8px] font-semibold uppercase"
                    >
                      {state}
                    </text>
                    <title>
                      {`${label} · ${state} · TVS ${String(pillar.verification_state ?? "NOT_REPORTED")} · ${String(pillar.verification_band ?? "NOT_REPORTED")}`}
                    </title>
                  </g>
                );
              })}
              <circle
                cx={centerX}
                cy={centerY}
                r="58"
                className="fill-slate-950 stroke-slate-700"
                strokeWidth="2"
              />
              <text
                x={centerX}
                y={centerY - 5}
                textAnchor="middle"
                className="fill-white text-[13px] font-semibold"
              >
                TRUST
              </text>
              <text
                x={centerX}
                y={centerY + 13}
                textAnchor="middle"
                className="fill-slate-300 text-[11px] font-semibold"
              >
                INTELLIGENCE
              </text>
            </svg>
            {hoveredDependency ? (
              <div className="pointer-events-none absolute right-3 top-3 z-10 w-[min(320px,calc(100%-1.5rem))] rounded-2xl border border-slate-300 bg-slate-950/95 p-3 text-white shadow-xl backdrop-blur">
                <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-sky-300">
                  Lower-pillar canonical dependency
                </div>
                <div className="mt-1 text-sm font-semibold">
                  {formatState(hoveredDependency.claim_type)}
                </div>
                <div className="mt-2 grid gap-1.5 text-[10px] leading-4 text-slate-300">
                  <div>Lifecycle · {formatState(hoveredDependency.claim_status)}</div>
                  <div>Snapshot · {formatState(hoveredDependency.snapshot_state)}</div>
                  <div>TVS state · {formatState(hoveredDependency.verification_state)}</div>
                  <div>TVS band · {formatState(hoveredDependency.verification_band)}</div>
                  <div>Analytics · {hoveredDependency.analytics_materialized ? "MATERIALIZED" : "UNAVAILABLE"}</div>
                  <div className="break-all">Snapshot ID · {formatValue(hoveredDependency.snapshot_id ?? null) || "Not supplied"}</div>
                  <div>Generated · {formatDateTime(typeof hoveredDependency.snapshot_generated_at === "string" ? hoveredDependency.snapshot_generated_at : null)}</div>
                </div>
              </div>
            ) : null}
          </div>
        </section>

        <section className="rounded-3xl border border-slate-300 bg-white p-5 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
            Verification Distribution
          </div>
          <div className="mt-1 text-lg font-semibold text-slate-950">
            Lower-pillar verification posture
          </div>
          <div className="mt-4 space-y-3">
            {verificationEntries.length ? verificationEntries.map(([key, count]) => (
              <div key={key}>
                <div className="flex items-center justify-between gap-3 text-xs font-semibold">
                  <span>{formatState(key)}</span>
                  <span>{count}</span>
                </div>
                <div className="mt-1 h-2 overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-slate-950"
                    style={{ width: `${Math.min(100, (count / totalDistribution(verificationDistribution)) * 100)}%` }}
                  />
                </div>
              </div>
            )) : (
              <div className="text-sm text-slate-500">Verification distribution not established.</div>
            )}
          </div>

          <div className="mt-7 border-t border-slate-200 pt-5">
            <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
              Lifecycle Distribution
            </div>
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              {lifecycleEntries.map(([key, count]) => (
                <div
                  key={key}
                  className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2"
                >
                  <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">
                    {formatState(key)}
                  </div>
                  <div className="mt-1 text-lg font-semibold text-slate-950">
                    {count}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
      </div>

      <section className="rounded-3xl border border-slate-300 bg-white shadow-sm">
        <div className="border-b border-slate-200 bg-slate-100 px-5 py-4">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                Pillar State Matrix
              </div>
              <div className="mt-1 text-lg font-semibold text-slate-950">
                Snapshot provenance and verification state
              </div>
            </div>
            <Badge
              value={`${pillars.length} PILLARS`}
              tone="neutral"
            />
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-[980px] w-full text-left text-sm">
            <thead className="bg-white">
              <tr className="border-b border-slate-200">
                {[
                  "Pillar",
                  "Lifecycle",
                  "Snapshot",
                  "TVS State",
                  "TVS Band",
                  "Analytics",
                  "Generated",
                ].map((heading) => (
                  <th
                    key={heading}
                    className="px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500"
                  >
                    {heading}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {pillars.map((pillar) => (
                <tr
                  key={`${String(pillar.claim_type)}-${String(pillar.claim_id)}-${String(pillar.version_number)}`}
                  className="border-b border-slate-100 last:border-b-0"
                >
                  <td className="px-4 py-3 font-semibold text-slate-950">
                    {formatState(pillar.claim_type)}
                  </td>
                  <td className="px-4 py-3">
                    <Badge value={formatState(pillar.claim_status)} tone="neutral" />
                  </td>
                  <td className="px-4 py-3">
                    <Badge value={formatState(pillar.snapshot_state)} tone={pillar.snapshot_state === "CURRENT" ? "success" : "warning"} />
                    <div className="mt-1 break-all text-[10px] text-slate-500">
                      {formatValue(pillar.snapshot_id ?? null) || "No snapshot"}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs font-medium">
                    {formatState(pillar.verification_state)}
                  </td>
                  <td className="px-4 py-3 text-xs font-medium">
                    {formatState(pillar.verification_band)}
                  </td>
                  <td className="px-4 py-3">
                    <Badge
                      value={pillar.analytics_materialized ? "MATERIALIZED" : "UNAVAILABLE"}
                      tone={pillar.analytics_materialized ? "success" : "warning"}
                    />
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-600">
                    {formatDateTime(
                      typeof pillar.snapshot_generated_at === "string"
                        ? pillar.snapshot_generated_at
                        : null,
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {revalidationEdges.length ? (
        <section className="rounded-3xl border border-amber-300 bg-amber-50 p-5 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-amber-900">
            Revalidation Dependency Graph
          </div>
          <div className="mt-1 text-lg font-semibold text-amber-950">
            Dependencies requiring attention
          </div>
          <div className="mt-4 grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {revalidationEdges.map((edge) => (
              <div
                key={String(edge.target)}
                className="rounded-2xl border border-amber-200 bg-white p-4"
              >
                <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-amber-700">
                  Affected pillar
                </div>
                <div className="mt-1 text-sm font-semibold text-amber-950">
                  {formatState(edge.target)}
                </div>
                <div className="mt-2 text-xs text-amber-900">
                  {formatState(edge.reason)}
                </div>
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </section>
  );
}

function V2EngineOwnershipStrip({
  state,
  claimType,
}: {
  state: UCSClaimResponse["state"] | null;
  claimType: UCSClaimType;
}) {
  const calculation =
    readV2ContextRecord(
      state,
      "calculation_context",
      "normalized_calculation_context",
      "cns_context",
      "calculation",
    ) ?? {};

  const performance = state?.performance as unknown as Record<string, unknown> | undefined;
  const analytics = state?.analytics as unknown as Record<string, unknown> | undefined;
  const verification = state?.verification as unknown as Record<string, unknown> | undefined;

  const calculationRunId =
    readV2String(calculation, "calculation_run_id", "run_id") ?? "Not available";

  const tpsRunId =
    readV2String(
      performance,
      "calculation_run_id",
      "tps_calculation_run_id",
      "run_id",
    ) ?? "Not available";

  const dasRunId =
    readV2String(
      analytics,
      "calculation_run_id",
      "das_calculation_run_id",
      "run_id",
    ) ?? "Not available";

  const tvsRunId =
    readV2String(
      verification,
      "calculation_run_id",
      "tvs_calculation_run_id",
      "run_id",
    ) ?? "Not available";

  return (
    <div className="mb-5 rounded-2xl border border-slate-300 bg-slate-50 p-4 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
            System ownership
          </div>
          <div className="mt-1 text-xs leading-5 text-slate-600">
            The claim snapshot identifies a shared CNS calculation context and preserves downstream engine lineage for this {displayValue(claimType)} claim.
          </div>
        </div>
        <V2ContextBadge value={displayValue(claimType)} tone="info" />
      </div>

      <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        <SummaryMetric
          label="CNS Calculation Run"
          value={calculationRunId}
          detail="Shared normalization/calculation lineage."
        />
        <SummaryMetric
          label="TPS Calculation Run"
          value={tpsRunId}
          detail="Trading-performance ownership."
        />
        <SummaryMetric
          label="DAS Calculation Run"
          value={dasRunId}
          detail="Non-TPS analytics ownership."
        />
        <SummaryMetric
          label="TVS Calculation Run"
          value={tvsRunId}
          detail="Claim-specific verification lineage."
        />
      </div>
    </div>
  );
}

function V2CalculationReasoningSection({
  state,
}: {
  state: UCSClaimResponse["state"] | null;
}) {
  const calculation =
    readV2ContextRecord(
      state,
      "calculation_context",
      "normalized_calculation_context",
      "cns_context",
      "calculation",
    ) ?? {};

  const reasoning =
    readV2ContextRecord(
      state,
      "evidence_reasoning",
      "evidence_reasoning_context",
      "reasoning_context",
      "reconciliation_context",
      "reasoning",
    ) ?? {};

  const temporal =
    readV2ContextRecord(
      state,
      "temporal_trust",
      "temporal_state",
      "revalidation_context",
    ) ?? {};

  const lineage =
    readV2ContextRecord(
      state,
      "claim_output_lineage",
      "output_lineage",
      "calculation_lineage",
    ) ?? {};

  const calculationRunId =
    readV2String(calculation, "calculation_run_id", "run_id", "calculation_id") ??
    readV2String(lineage, "calculation_run_id");
  const normalizationId = readV2String(calculation, "normalization_id", "cns_normalization_id", "context_id");
  const reportingCurrency = readV2String(calculation, "reporting_currency", "base_currency", "normalized_currency");
  const registrySnapshotId = readV2String(calculation, "registry_snapshot_id", "evidence_registry_snapshot_id");
  const frozen = readV2Boolean(calculation, "frozen", "immutable", "context_frozen");

  // CNS lifecycle readiness is established by the canonical normalized
  // calculation context and its lineage identifiers. The persisted `frozen`
  // flag is an additional state attribute, not the materialization predicate.
  // Older/valid snapshots may legitimately omit `frozen` while still carrying
  // a complete materialized CNS context.
  const cnsContextMaterialized = Boolean(
    calculationRunId && normalizationId,
  );
  const cnsContextBadgeValue =
    frozen === true
      ? "FROZEN"
      : frozen === false
        ? "NOT FROZEN"
        : cnsContextMaterialized
          ? "MATERIALIZED"
          : "STATE NOT MATERIALIZED";
  const cnsContextBadgeTone =
    frozen === true
      ? "success"
      : frozen === false
        ? "warning"
        : cnsContextMaterialized
          ? "success"
          : "neutral";

  const reasoningAuthority = readV2ContextRecord(reasoning, "authority_context") ?? {};
  const reasoningCoverage = readV2ContextRecord(reasoning, "coverage_context") ?? {};
  const reasoningIndependence = readV2ContextRecord(reasoning, "independence_context") ?? {};
  const reasoningDependency = readV2ContextRecord(reasoning, "dependency_context") ?? {};
  const reasoningReconciliation = readV2ContextRecord(reasoning, "reconciliation_context") ?? {};

  const reasoningStatus =
    readV2String(reasoning, "status", "reasoning_status", "materialization_status") ??
    "NOT_MATERIALIZED";

  const authorityState = readV2String(reasoningAuthority, "status", "authority_status", "state") ??
    readV2String(reasoning, "authority_state", "authority_status");
  const coverageState = readV2String(reasoningCoverage, "status", "coverage_status", "state") ??
    readV2String(reasoning, "coverage_state", "coverage_status");
  const independenceState = readV2String(reasoningIndependence, "status", "independence_status", "state") ??
    readV2String(reasoning, "independence_state", "independence_status");
  const dependencyState = readV2String(reasoningDependency, "status", "dependency_status", "state") ??
    readV2String(reasoning, "dependency_state", "dependency_status");
  const reconciliationState = readV2String(reasoningReconciliation, "status", "reconciliation_status", "state") ??
    readV2String(reasoning, "reconciliation_state", "reconciliation_status");

  const conflictCount =
    readV2Number(reasoning, "conflict_count", "conflicts", "total_conflicts") ??
    readV2Number(reasoningReconciliation, "conflict_count", "total_conflicts");
  const unresolvedConflictCount =
    readV2Number(reasoning, "unresolved_conflict_count", "unresolved_conflicts", "open_conflicts") ??
    readV2Number(reasoningReconciliation, "unresolved_conflict_count", "open_conflicts");

  const temporalCurrentState = readV2String(temporal, "current_state", "trust_state", "state") ?? "NOT_MATERIALIZED";
  const revalidationRequired = readV2Boolean(temporal, "revalidation_required");
  const lastEventId = readV2String(temporal, "last_event_id", "event_id");
  const historicalState = readV2String(temporal, "historical_state", "historical_trust_state") ?? "NOT_MATERIALIZED";
  const revalidationStatus =
    readV2String(temporal, "revalidation_status", "status") ?? "NOT_MATERIALIZED";
  const triggerState = readV2String(temporal, "trigger_state") ?? "NOT_MATERIALIZED";
  const affectedClaims = readV2Number(temporal, "affected_claim_count", "affected_claims");
  const staleSince = readV2String(temporal, "stale_since");
  const temporalReasons = readV2StringList(temporal, "reasons", "revalidation_reasons");

  const limitations = [
    ...readV2StringList(calculation, "limitations", "calculation_limitations"),
    ...readV2StringList(reasoning, "limitations", "reasoning_limitations"),
    ...readV2StringList(temporal, "limitations", "revalidation_limitations"),
  ];

  const hasCalculation = Object.keys(calculation).length > 0 || Boolean(calculationRunId) || Boolean(normalizationId);
  const hasReasoning = Object.keys(reasoning).length > 0;
  const hasTemporal = Object.keys(temporal).length > 0;

  if (!hasCalculation && !hasReasoning && !hasTemporal) {
    return (
      <UnavailableNotice
        title="Institutional calculation context not exposed"
        detail="The current claim snapshot does not expose a separate CNS calculation, evidence-reasoning or temporal-trust projection. No browser-side context is inferred."
      />
    );
  }

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-sm font-semibold text-slate-950">CNS · Normalized Calculation Context</div>
            <div className="mt-1 text-xs leading-5 text-slate-600">One governed calculation context shared by TPS, DAS and downstream verification. Identifiers are lineage metadata, not derived claims.</div>
          </div>
          <V2ContextBadge
            value={cnsContextBadgeValue}
            tone={cnsContextBadgeTone}
          />
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <SummaryMetric label="Calculation Run" value={calculationRunId ?? "Not available"} detail="Shared lineage identifier." />
          <SummaryMetric label="Normalization Context" value={normalizationId ?? "Not available"} detail="CNS normalization context identifier." />
          <SummaryMetric label="Reporting Currency" value={reportingCurrency ?? "Not available"} detail="Governed reporting currency." />
          <SummaryMetric label="Registry Snapshot" value={registrySnapshotId ?? "Not available"} detail="Evidence Registry snapshot consumed by the calculation." />
        </div>
      </section>

      <section className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-sm font-semibold text-slate-950">Canonical Evidence Reasoning Context</div>
            <div className="mt-1 text-xs leading-5 text-slate-600">Backend-materialized reasoning across authority, coverage, independence, dependency, representation and reconciliation. Investigation and adjudication remain outside this view.</div>
          </div>
          <V2ContextBadge value={labelize(reasoningStatus)} tone={reasoningStatus === "MATERIALIZED" ? "success" : "warning"} />
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <SummaryMetric label="Authority" value={authorityState ?? "Not available"} detail="Source authority posture; absence is not treated as authority." />
          <SummaryMetric label="Coverage" value={coverageState ?? "Not available"} detail="Claim-scoped evidence coverage posture." />
          <SummaryMetric label="Independence" value={independenceState ?? "Not available"} detail="Independent-source posture." />
          <SummaryMetric label="Dependency" value={dependencyState ?? "Not available"} detail="Upstream/dependency posture." />
          <SummaryMetric label="Reconciliation" value={reconciliationState ?? "Not available"} detail="Cross-source reconciliation state." />
          <SummaryMetric label="Conflicts" value={conflictCount == null ? "Not available" : formatValue(conflictCount)} detail="Preserved conflict count." />
          <SummaryMetric label="Open Conflicts" value={unresolvedConflictCount == null ? "Not available" : formatValue(unresolvedConflictCount)} detail="Unresolved reconciliation conflicts." />
          <SummaryMetric label="Representation" value={readV2String(readV2ContextRecord(reasoning, "representation_context") ?? {}, "status", "representation_status", "state") ?? "Not available"} detail="Claim-scope representation/reality posture." />
        </div>
      </section>

      <section className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-sm font-semibold text-slate-950">Temporal Trust & Revalidation</div>
            <div className="mt-1 text-xs leading-5 text-slate-600">Historical state, current state and revalidation triggers are rendered from the temporal trust service. No temporal verdict is reconstructed in the browser.</div>
          </div>
          <V2ContextBadge
            value={
              typeof temporal.applicable !== "boolean"
                ? "NOT_MATERIALIZED"
                : temporal.applicable === false
                  ? "NOT APPLICABLE"
                  : revalidationRequired === true
                    ? "REVALIDATION REQUIRED"
                    : "APPLICABLE · NO REVALIDATION REQUIRED"
            }
            tone={
              typeof temporal.applicable !== "boolean"
                ? "warning"
                : revalidationRequired === true
                  ? "warning"
                  : temporal.applicable === false
                    ? "info"
                    : "success"
            }
          />
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <SummaryMetric label="Current State" value={temporalCurrentState} detail="Current governed temporal posture." />
          <SummaryMetric label="Historical State" value={historicalState} detail="Prior governed history available to this snapshot." />
          <SummaryMetric label="Revalidation" value={revalidationStatus} detail="Current revalidation posture." />
          <SummaryMetric label="Trigger State" value={triggerState} detail={lastEventId ? `Last event ${lastEventId}` : "No open temporal trigger was supplied."} />
          <SummaryMetric label="Affected Claims" value={affectedClaims == null ? "Not available" : formatValue(affectedClaims)} detail="Claims identified by the temporal dependency model." />
          <SummaryMetric label="Stale Since" value={staleSince ? formatDateTime(staleSince) : "Not stale"} detail="Temporal snapshot staleness boundary." />
        </div>
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <TagPanel title="Temporal Reasons" values={temporalReasons} empty="No temporal reason or revalidation trigger was supplied." />
          <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm leading-6 text-slate-700">
            Temporal Trust ownership remains separate from TVS. TVS verifies the claim-specific evidence context; Temporal Trust determines whether materially changed inputs require targeted revalidation.
          </div>
        </div>
      </section>

      {limitations.length ? (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-900">
          <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-amber-800">Context limitations</div>
          <div className="mt-2">{limitations.join(" ")}</div>
        </div>
      ) : null}
    </div>
  );
}

function RelationshipRecordSection({
  value,
}: {
  value: Record<string, unknown> | null;
}) {
  if (!value) {
    return (
      <UnavailableNotice
        title="Relationships state not exposed"
        detail="The canonical snapshot response does not expose relationship state for this claim version."
      />
    );
  }

  const status = typeof value.materialization_status === "string"
    ? value.materialization_status.trim().toUpperCase()
    : "STATE PRESENT";
  const sourceNodes = Array.isArray(value.source_nodes)
    ? value.source_nodes.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
    : [];
  const processingNodes = Array.isArray(value.processing_nodes)
    ? value.processing_nodes.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
    : [];
  const institutionalConsumers = Array.isArray(value.institutional_consumers)
    ? value.institutional_consumers.map(displayInstitutionalSystemValue).filter(Boolean)
    : [];
  const edges = Array.isArray(value.relationship_edges)
    ? value.relationship_edges.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
    : [];

  const grouped = new Map<string, { node: Record<string, unknown>; count: number; observed: number; sourceIds: number }>();
  for (const node of sourceNodes) {
    const type = String(node.type ?? "SOURCE_GROUP");
    const label = String(node.label ?? node.id ?? "Source group");
    const key = `${type}:${label}`;
    const current = grouped.get(key);
    if (current) {
      current.count += 1;
      current.observed += Number(node.observed_object_count ?? 0) || 0;
      current.sourceIds += Number(node.source_id_count ?? 0) || 0;
    } else {
      grouped.set(key, {
        node,
        count: 1,
        observed: Number(node.observed_object_count ?? 0) || 0,
        sourceIds: Number(node.source_id_count ?? 0) || 0,
      });
    }
  }
  const sourceGroups = Array.from(grouped.values()).slice(0, 10);

  const edgeLabel = (edge: Record<string, unknown>) => {
    const relationship = displayValue(edge.relationship ?? edge.type ?? "RELATIONSHIP");
    const source = displayValue(edge.source ?? edge.from ?? edge.subject ?? "Claim");
    const target = displayValue(edge.target ?? edge.to ?? edge.object ?? "State");
    return `${source} → ${relationship} → ${target}`;
  };

  const nodeTone = (raw: unknown): "neutral" | "success" | "warning" => {
    const normalized = String(raw ?? "").toUpperCase();
    if (["MATERIALIZED", "OBSERVED", "COMPUTED", "SUPPORTED", "REQUIRED", "SUPPORTING"].includes(normalized)) return "success";
    if (["INCONCLUSIVE", "LIMITED", "INSUFFICIENT", "NOT_MATERIALIZED", "NO_COMPUTED_OUTPUT"].includes(normalized)) return "warning";
    return "neutral";
  };

  return (
    <div className="space-y-5">
      <div className="rounded-3xl border border-slate-800 bg-slate-950 p-6 text-white shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-indigo-300">Materialized relationship graph</div>
            <div className="mt-2 text-2xl font-semibold">Institutional relationship topology</div>
            <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-300">Acquisition sources, processing domains and semantic edges are grouped at institutional level. Individual Registry records remain queryable through the evidence inventory.</p>
          </div>
          <Badge value={status} tone={status === "MATERIALIZED" ? "success" : "warning"} />
        </div>
        <div className="mt-5 grid gap-3 md:grid-cols-4">
          <Metric label="Source Groups" value={String(sourceGroups.length)} detail="Grouped acquisition state." />
          <Metric label="Processing Domains" value={String(processingNodes.length)} detail="Processing and verification ownership." />
          <Metric label="Relationship Edges" value={String(edges.length)} detail="Explicit semantic edges." />
          <Metric label="Consumers" value={String(institutionalConsumers.length)} detail="Declared institutional consumers." />
        </div>
      </div>

      <details open className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Evidence and processing</div>
            <div className="mt-1 text-sm font-semibold text-slate-950">Source groups and processing owners</div>
          </div>
          <Badge value={`${sourceNodes.length + processingNodes.length} nodes`} tone="neutral" />
        </summary>
        <div className="grid gap-4 border-t border-slate-200 p-5 lg:grid-cols-[1.2fr_0.8fr]">
          <div className="min-w-0 rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
            <div className="flex min-w-0 items-center justify-between gap-3">
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Evidence / acquisition</div>
                <div className="mt-1 text-sm font-semibold text-slate-950">Grouped source state</div>
              </div>
              <Badge value={`${sourceNodes.length} backend nodes`} tone="neutral" />
            </div>
            <div className="mt-4 grid min-w-0 gap-3 sm:grid-cols-2">
              {sourceGroups.map(({ node, count, observed, sourceIds }, index) => (
                <div key={`${String(node.id ?? "source")}-${index}`} className="min-w-0 rounded-2xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex min-w-0 items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="break-words text-xs font-semibold uppercase tracking-[0.12em] text-slate-500">{displayValue(node.type ?? "SOURCE_GROUP")}</div>
                      <div className="mt-1 break-words text-sm font-semibold text-slate-950">{displayValue(node.label ?? node.id ?? "Source group")}</div>
                    </div>
                    {count > 1 ? <MiniTag value={`×${count}`} tone="neutral" /> : null}
                  </div>
                  {(observed || sourceIds) ? (
                    <div className="mt-3 grid grid-cols-2 gap-2 text-xs text-slate-600">
                      {observed ? <div>Observed · <strong>{formatCount(observed)}</strong></div> : null}
                      {sourceIds ? <div>Source IDs · <strong>{formatCount(sourceIds)}</strong></div> : null}
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
            {sourceNodes.length > 10 ? (
              <div className="mt-4 rounded-2xl border border-indigo-200 bg-indigo-50 p-4 text-xs leading-5 text-indigo-900">
                {sourceNodes.length - 10} additional backend relationship nodes remain represented in the canonical state and are intentionally grouped here to keep the Internal View bounded.
              </div>
            ) : null}
          </div>

          <div className="min-w-0 rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Processing / verification</div>
            <div className="mt-4 space-y-2">
              {processingNodes.map((node, index) => (
                <div key={`${String(node.id ?? "processor")}-${index}`} className="flex min-w-0 items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
                  <div className="min-w-0">
                    <div className="break-words text-xs font-semibold text-slate-950">{displayValue(node.id ?? node.label ?? "Processing domain")}</div>
                    <div className="mt-0.5 break-words text-[11px] uppercase tracking-[0.12em] text-slate-500">{displayValue(node.type ?? "PROCESSING_DOMAIN")}</div>
                  </div>
                  <Badge value={displayValue(node.state ?? "STATE")} tone={nodeTone(node.state)} />
                </div>
              ))}
            </div>
          </div>
        </div>
      </details>

      <details open className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Relationship edges</div>
            <div className="mt-1 text-sm font-semibold text-slate-950">Semantic claim topology</div>
          </div>
          <Badge value={`${edges.length} explicit edge${edges.length === 1 ? "" : "s"}`} tone="info" />
        </summary>
        <div className="border-t border-slate-200 p-5">
          <div className="grid gap-2 md:grid-cols-2">
            {edges.slice(0, 12).map((edge, index) => (
              <div key={`${String(edge.id ?? index)}-${index}`} className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs leading-5 text-slate-700 break-words">
                {edgeLabel(edge)}
              </div>
            ))}
          </div>
          {edges.length > 12 ? (
            <div className="mt-3 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-xs leading-5 text-indigo-900">
              {edges.length - 12} additional semantic edges remain in canonical state and are intentionally omitted from the bounded preview.
            </div>
          ) : null}
        </div>
      </details>

      <details className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Institutional consumers</div>
            <div className="mt-1 text-sm font-semibold text-slate-950">Declared downstream consumers</div>
          </div>
          <Badge value={String(institutionalConsumers.length)} tone="info" />
        </summary>
        <div className="border-t border-slate-200 p-5">
          <div className="flex min-w-0 flex-wrap gap-2">
            {institutionalConsumers.length
              ? institutionalConsumers.map((item, index) => <MiniTag key={`${item}-${index}`} value={item} tone="info" />)
              : <span className="text-sm text-slate-600">No institutional consumers supplied.</span>}
          </div>
        </div>
      </details>
    </div>
  );
}

function RelationshipGroup({
  title,
  description,
  items,
  emptyLabel,
  renderItem,
}: {
  title: string;
  description: string;
  items: unknown[];
  emptyLabel: string;
  renderItem: (item: unknown) => ReactNode;
}) {
  return (
    <div className="border-b border-slate-200">
      <div className="px-4 py-4">
        <div className="text-xs font-semibold uppercase tracking-[0.12em] text-slate-600">
          {title}
        </div>
        <div className="mt-1 text-xs leading-5 text-slate-500">
          {description}
        </div>
      </div>
      {items.length ? (
        <div className="divide-y divide-slate-100">
          {items.map((item, index) => (
            <div
              key={`${title}-${index}`}
              className="px-4 py-3"
            >
              {renderItem(item)}
            </div>
          ))}
        </div>
      ) : (
        <div className="px-4 pb-4 text-sm text-slate-600">
          {emptyLabel}
        </div>
      )}
    </div>
  );
}

function RelationshipScalar({
  label,
  value,
  description,
}: {
  label: string;
  value: unknown;
  description: string;
}) {
  return (
    <div className="grid gap-2 border-b border-slate-200 px-4 py-4 md:grid-cols-[220px_1fr]">
      <div>
        <div className="text-xs font-semibold uppercase tracking-[0.12em] text-slate-600">
          {label}
        </div>
        <div className="mt-1 text-xs leading-5 text-slate-500">
          {description}
        </div>
      </div>
      <div className="whitespace-pre-wrap break-words text-sm text-slate-700">
        {value == null || value === "" ? "Not available" : renderUnknown(value)}
      </div>
    </div>
  );
}

function renderRelationshipTarget(item: unknown): ReactNode {
  if (typeof item === "string") {
    return (
      <div className="text-sm font-medium text-slate-900">
        {displayValue(item)}
      </div>
    );
  }

  if (item && typeof item === "object" && !Array.isArray(item)) {
    const record = item as Record<string, unknown>;
    const target =
      record.claim_id ??
      record.claimId ??
      record.output ??
      record.target ??
      record.name ??
      record.id;

    const source = record.source;
    return (
      <div className="grid gap-1 md:grid-cols-[1fr_260px]">
        <div className="text-sm font-medium text-slate-900">
          {target == null || target === "" ? "Relationship target" : renderUnknown(target)}
        </div>
        <div className="text-xs text-slate-600 md:text-right">
          {source == null || source === "" ? "Explicit relationship" : `Source: ${renderUnknown(source)}`}
        </div>
      </div>
    );
  }

  return (
    <div className="text-sm text-slate-700">
      {renderUnknown(item)}
    </div>
  );
}

function renderDependency(item: unknown): ReactNode {
  if (!item || typeof item !== "object" || Array.isArray(item)) {
    return renderRelationshipTarget(item);
  }

  const record = item as Record<string, unknown>;
  const type = record.type ?? record.evidence_type ?? record.evidenceType;
  const required = record.required;
  const role = record.role;
  const source = record.source;

  return (
    <div className="grid gap-3 md:grid-cols-[1fr_auto_auto_auto] md:items-center">
      <div className="text-sm font-semibold text-slate-900">
        {type == null ? "Declared dependency" : renderUnknown(type)}
      </div>
      <Badge
        value={required === true ? "REQUIRED" : required === false ? "SUPPORTING" : "DECLARED"}
        tone={required === true ? "info" : "neutral"}
      />
      {role != null ? (
        <div className="text-xs font-medium uppercase tracking-[0.1em] text-slate-500">
          {renderUnknown(role)}
        </div>
      ) : null}
      {source != null ? (
        <div className="text-xs text-slate-600">
          {renderUnknown(source)}
        </div>
      ) : null}
    </div>
  );
}

function GovernanceHistorySection({
  value,
}: {
  value: Record<string, unknown> | null;
}) {
  if (!value) {
    return (
      <UnavailableNotice
        title="Governance History state not exposed"
        detail="The canonical snapshot does not expose governance-history state. No browser-side governance history is inferred."
      />
    );
  }

  const status = readStringField(value.materialization_status)?.toUpperCase() ?? null;

  if (status === "NOT_MATERIALIZED" || status === "DOMAIN_NOT_MATERIALIZED") {
    return (
      <UnavailableNotice
        title="Governance History not materialized"
        detail={
          readStringField(value.reason) ??
          "No canonical governance-history output was supplied for this claim version."
        }
      />
    );
  }

  const audit = governanceRecordArray(value.audit_timeline);
  const reviews = governanceRecordArray(value.reviews);
  const disputes = governanceRecordArray(value.disputes);
  const challenges = governanceRecordArray(value.challenges);
  const approvals = governanceRecordArray(value.approvals);
  const records = [...reviews, ...disputes, ...challenges, ...approvals];

  const activeDisputes = disputes.filter((record) => isActiveGovernanceStatus(record.status));
  const activeChallenges = challenges.filter((record) => isActiveGovernanceStatus(record.status));
  const approved = approvals.filter(
    (record) => readStringField(record.status)?.toUpperCase() === "APPROVED",
  );

  if (status === "MATERIALIZED_EMPTY" || records.length === 0) {
    return (
      <div className="mt-4 rounded-2xl border border-slate-300 bg-slate-100 p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="text-sm font-semibold text-slate-950">
              Governance History
            </div>
            <div className="mt-1 text-xs leading-5 text-slate-600">
              The governance domain is explicitly materialized for this exact
              claim/version and contains no workflow records.
            </div>
          </div>
          <Badge value="MATERIALIZED · NO RECORDS" tone="neutral" />
        </div>
        {audit.length ? (
          <div className="mt-4 text-xs leading-5 text-slate-600">
            {audit.length} system governance audit event{audit.length === 1 ? "" : "s"} recorded.
          </div>
        ) : null}
      </div>
    );
  }

  const summaryCards = [
    {
      label: "Total Workflow Records",
      value: String(records.length),
      detail: "Persisted review, dispute, challenge and approval records.",
    },
    {
      label: "Independent Reviews",
      value: String(reviews.length),
      detail: "Structured Independent Review inputs supplied to TVS.",
    },
    {
      label: "Active Disputes",
      value: String(activeDisputes.length),
      detail: "Current unresolved dispute exposure for TVS.",
    },
    {
      label: "Active Challenges",
      value: String(activeChallenges.length),
      detail: "Current challenge exposure within Governance.",
    },
    {
      label: "Approved Decisions",
      value: String(approved.length),
      detail: "Approved Governance inputs, subject to the component cap.",
    },
  ];

  return (
    <div className="mt-4 space-y-5">
      <div className="rounded-2xl border border-slate-300 bg-white shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 bg-slate-100 px-5 py-4">
          <div>
            <div className="text-sm font-semibold text-slate-950">
              Materialized Governance History
            </div>
            <div className="mt-1 max-w-4xl text-xs leading-5 text-slate-600">
              Persisted governance decisions and events are presented as
              institutional records. TVS consumes these records as structured
              inputs and remains the sole scoring authority.
            </div>
          </div>
          <Badge value="MATERIALIZED" tone="success" />
        </div>

        <div className="grid gap-3 p-5 sm:grid-cols-2 xl:grid-cols-5">
          {summaryCards.map((card) => (
            <div
              key={card.label}
              className="rounded-2xl border border-slate-300 bg-slate-50 p-4"
            >
              <div className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">
                {card.label}
              </div>
              <div className="mt-1 text-2xl font-semibold text-slate-950">
                {card.value}
              </div>
              <div className="mt-1 text-xs leading-5 text-slate-600">
                {card.detail}
              </div>
            </div>
          ))}
        </div>

        {(activeDisputes.length || activeChallenges.length) ? (
          <div className="mx-5 mb-5 rounded-2xl border border-amber-200 bg-amber-50 p-4">
            <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-amber-800">
              Current Governance Exposure
            </div>
            <div className="mt-2 grid gap-3 md:grid-cols-2">
              {activeDisputes.length ? (
                <div className="rounded-xl border border-amber-200 bg-white p-3">
                  <div className="text-sm font-semibold text-amber-950">
                    {activeDisputes.length} active dispute{activeDisputes.length === 1 ? "" : "s"}
                  </div>
                  <div className="mt-1 text-xs leading-5 text-amber-900">
                    Current active dispute state is a negative Dispute Resolution input.
                    Formal adjudication belongs to the future Investigation Center.
                  </div>
                </div>
              ) : null}
              {activeChallenges.length ? (
                <div className="rounded-xl border border-amber-200 bg-white p-3">
                  <div className="text-sm font-semibold text-amber-950">
                    {activeChallenges.length} active challenge{activeChallenges.length === 1 ? "" : "s"}
                  </div>
                  <div className="mt-1 text-xs leading-5 text-amber-900">
                    Current active challenge state is a negative Governance input.
                    Formal adjudication belongs to the future Investigation Center.
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>

      {reviews.length ? (
        <GovernanceWorkflowTable
          title="Independent Reviews"
          records={reviews}
          kind="REVIEW"
        />
      ) : null}
      {disputes.length ? (
        <GovernanceWorkflowTable
          title="Disputes"
          records={disputes}
          kind="DISPUTE"
        />
      ) : null}
      {challenges.length ? (
        <GovernanceWorkflowTable
          title="Challenges"
          records={challenges}
          kind="CHALLENGE"
        />
      ) : null}
      {approvals.length ? (
        <GovernanceWorkflowTable
          title="Approvals"
          records={approvals}
          kind="APPROVAL"
        />
      ) : null}

      {audit.length ? (
        <GovernanceAuditTimeline records={audit} />
      ) : null}
    </div>
  );
}

function GovernanceWorkflowTable({
  title,
  records,
  kind,
}: {
  title: string;
  records: Record<string, unknown>[];
  kind: "REVIEW" | "DISPUTE" | "CHALLENGE" | "APPROVAL";
}) {
  const [expanded, setExpanded] = useState(records.length <= 3);
  const [selectedId, setSelectedId] = useState<string | null>(
    records.length <= 3 && records[0] ? String(records[0].id) : null,
  );

  const selectedRecord = selectedId
    ? records.find((record) => String(record.id) === selectedId) ?? null
    : null;

  const selectedPayload =
    selectedRecord && isRecord(selectedRecord.payload)
      ? selectedRecord.payload
      : {};

  const selectedIdentity = isRecord(selectedPayload.actor_identity)
    ? selectedPayload.actor_identity
    : isRecord(selectedPayload.review) && isRecord(selectedPayload.review.reviewer)
      ? selectedPayload.review.reviewer
      : null;

  const selectedReview = isRecord(selectedPayload.review)
    ? selectedPayload.review
    : null;

  const selectedResolution = isRecord(selectedPayload.resolution)
    ? selectedPayload.resolution
    : null;

  const selectedStatus =
    selectedRecord
      ? readStringField(selectedRecord.status)?.toUpperCase() ?? "NOT STATED"
      : "NOT STATED";

  const toggleSection = () => {
    setExpanded((current) => !current);
  };

  return (
    <section className="overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm">
      <button
        type="button"
        onClick={toggleSection}
        aria-expanded={expanded}
        className="w-full border-b border-slate-200 bg-slate-100 px-5 py-4 text-left transition hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-indigo-200 focus:ring-inset"
      >
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <div className="text-sm font-semibold text-slate-950">{title}</div>
              <Badge
                value={`${records.length} RECORD${records.length === 1 ? "" : "S"}`}
                tone="neutral"
              />
            </div>
            <div className="mt-1 max-w-4xl text-xs leading-5 text-slate-600">
              {governanceKindDescription(kind)}
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <span className="hidden text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500 sm:inline">
              {expanded ? "Collapse section" : "Expand section"}
            </span>
            <span
              aria-hidden="true"
              className={`inline-flex h-8 w-8 items-center justify-center rounded-full border border-slate-300 bg-white text-sm font-semibold text-slate-700 transition-transform ${
                expanded ? "rotate-180" : ""
              }`}
            >
              ↓
            </span>
          </div>
        </div>
      </button>

      {expanded ? (
        <div className="p-4 sm:p-5">
          <div className="overflow-hidden rounded-2xl border border-slate-300">
            <div className="max-h-[400px] overflow-auto overscroll-contain">
              <table className="min-w-[980px] w-full border-collapse">
                <thead className="sticky top-0 z-10 bg-slate-950 text-white">
                  <tr>
                    <th className="whitespace-nowrap px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.13em]">
                      Status
                    </th>
                    <th className="min-w-[230px] px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.13em]">
                      Record
                    </th>
                    <th className="min-w-[320px] px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.13em]">
                      Summary
                    </th>
                    <th className="min-w-[180px] px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.13em]">
                      Attribution
                    </th>
                    <th className="whitespace-nowrap px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.13em]">
                      Created
                    </th>
                    <th className="whitespace-nowrap px-4 py-3 text-right text-[10px] font-semibold uppercase tracking-[0.13em]">
                      Detail
                    </th>
                  </tr>
                </thead>

                <tbody className="divide-y divide-slate-200">
                  {records.map((record) => {
                    const payload = isRecord(record.payload) ? record.payload : {};
                    const identity = isRecord(payload.actor_identity)
                      ? payload.actor_identity
                      : isRecord(payload.review) && isRecord(payload.review.reviewer)
                        ? payload.review.reviewer
                        : null;
                    const review = isRecord(payload.review)
                      ? payload.review
                      : null;
                    const status =
                      readStringField(record.status)?.toUpperCase() ?? "NOT STATED";
                    const recordId = String(record.id);
                    const isSelected = selectedId === recordId;

                    return (
                      <tr
                        key={recordId}
                        className={`align-top transition ${
                          isSelected
                            ? "bg-indigo-50/70"
                            : "bg-white hover:bg-slate-50"
                        }`}
                      >
                        <td className="px-4 py-4">
                          <Badge
                            value={labelize(status)}
                            tone={governanceStatusTone(status)}
                          />
                        </td>

                        <td className="px-4 py-4">
                          <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                            Record #{recordId}
                          </div>
                          <div className="mt-1 text-sm font-semibold leading-5 text-slate-950">
                            {readStringField(record.title) || `${labelize(kind)} record`}
                          </div>
                          {review ? (
                            <div className="mt-2 flex flex-wrap gap-1.5">
                              {readStringField(review.assessment) ? (
                                <MiniTag
                                  value={`Assessment · ${labelize(
                                    String(review.assessment),
                                  )}`}
                                  tone="info"
                                />
                              ) : null}
                              {review.confidence != null ? (
                                <MiniTag
                                  value={`Confidence · ${String(review.confidence)}%`}
                                  tone="info"
                                />
                              ) : null}
                            </div>
                          ) : null}
                        </td>

                        <td className="px-4 py-4">
                          <div className="max-w-[420px] text-sm leading-6 text-slate-700">
                            {readStringField(record.summary) || "No summary recorded."}
                          </div>
                        </td>

                        <td className="px-4 py-4">
                          <div className="text-sm font-semibold text-slate-950">
                            {identity
                              ? readStringField(identity.name) ?? "Name not supplied"
                              : "Not supplied"}
                          </div>
                          <div className="mt-1 text-xs leading-5 text-slate-600">
                            {identity
                              ? readStringField(identity.title) ??
                                "Professional title not supplied"
                              : "Professional title not supplied"}
                          </div>
                          {identity && readStringField(identity.organization) ? (
                            <div className="mt-1 text-xs text-slate-600">
                              {readStringField(identity.organization)}
                            </div>
                          ) : null}
                        </td>

                        <td className="whitespace-nowrap px-4 py-4 text-xs leading-5 text-slate-600">
                          {formatDateTime(readStringField(record.created_at))}
                        </td>

                        <td className="px-4 py-4 text-right">
                          <button
                            type="button"
                            onClick={() =>
                              setSelectedId((current) =>
                                current === recordId ? null : recordId,
                              )
                            }
                            aria-expanded={isSelected}
                            className="inline-flex items-center justify-center rounded-full border border-slate-300 bg-white px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-700 transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-900"
                          >
                            {isSelected ? "Hide" : "Inspect"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {records.length > 4 ? (
            <div className="mt-2 text-[11px] font-medium uppercase tracking-[0.12em] text-slate-500">
              Scroll within the table to inspect the full materialized record set.
            </div>
          ) : null}

          {selectedRecord ? (
            <div className="mt-4 rounded-2xl border border-indigo-200 bg-indigo-50/60 p-4 sm:p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-indigo-700">
                    Record detail
                  </div>
                  <div className="mt-1 text-base font-semibold text-slate-950">
                    {readStringField(selectedRecord.title) ||
                      `${labelize(kind)} record`}
                  </div>
                </div>
                <Badge
                  value={labelize(selectedStatus)}
                  tone={governanceStatusTone(selectedStatus)}
                />
              </div>

              <div className="mt-4 grid gap-3 lg:grid-cols-3">
                <GovernanceDetail
                  label="Reason / Basis"
                  value={
                    readStringField(selectedRecord.reason) ?? "Not recorded"
                  }
                />
                <GovernanceDetail
                  label="Outcome"
                  value={
                    readStringField(selectedRecord.outcome) ?? "Not recorded"
                  }
                />
                <GovernanceDetail
                  label="Created"
                  value={formatDateTime(
                    readStringField(selectedRecord.created_at),
                  )}
                />
              </div>

              <div className="mt-4 grid gap-3 lg:grid-cols-[minmax(0,1fr)_320px]">
                <div className="rounded-2xl border border-indigo-200 bg-white p-4 shadow-sm">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">
                    Governance context
                  </div>
                  <div className="mt-2 text-sm leading-6 text-slate-700">
                    {governanceKindImpact(kind, selectedStatus)}
                  </div>

                  {selectedReview ? (
                    <div className="mt-4 flex flex-wrap gap-2">
                      {readStringField(selectedReview.assessment) ? (
                        <MiniTag
                          value={`Assessment · ${labelize(
                            String(selectedReview.assessment),
                          )}`}
                          tone="info"
                        />
                      ) : null}
                      {selectedReview.confidence != null ? (
                        <MiniTag
                          value={`Confidence · ${String(selectedReview.confidence)}%`}
                          tone="info"
                        />
                      ) : null}
                    </div>
                  ) : null}
                </div>

                <div className="rounded-2xl border border-slate-300 bg-white p-4 shadow-sm">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">
                    Professional Attribution
                  </div>
                  <div className="mt-2 text-sm font-semibold text-slate-950">
                    {selectedIdentity
                      ? readStringField(selectedIdentity.name) ??
                        "Name not supplied"
                      : "Not supplied"}
                  </div>
                  <div className="mt-1 text-xs leading-5 text-slate-600">
                    {selectedIdentity
                      ? readStringField(selectedIdentity.title) ??
                        "Professional title not supplied"
                      : "Professional title not supplied"}
                  </div>
                  {selectedIdentity &&
                  readStringField(selectedIdentity.organization) ? (
                    <div className="mt-1 text-xs text-slate-600">
                      {readStringField(selectedIdentity.organization)}
                    </div>
                  ) : null}

                  <div className="mt-4 text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">
                    TVS Input
                  </div>
                  <div className="mt-1 text-xs leading-5 text-slate-700">
                    {governanceKindImpact(kind, selectedStatus)}
                  </div>

                  {selectedResolution ? (
                    <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3">
                      <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-amber-800">
                        Resolution Boundary
                      </div>
                      <div className="mt-1 text-xs leading-5 text-amber-900">
                        {readStringField(selectedResolution.note) ||
                          "Resolution is owned by the future Investigation Center."}
                      </div>
                    </div>
                  ) : null}
                </div>
              </div>
            </div>
          ) : (
            <div className="mt-4 rounded-2xl border border-dashed border-slate-300 bg-slate-50 p-4 text-xs leading-5 text-slate-600">
              Select <span className="font-semibold text-slate-900">Inspect</span> on a
              record to open its institutional detail without expanding the page
              vertically.
            </div>
          )}
        </div>
      ) : null}
    </section>
  );
}

function GovernanceAuditTimeline({ records }: { records: Record<string, unknown>[] }) {
  return (
    <div className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
      <div className="border-b border-slate-200 bg-slate-100 px-5 py-4">
        <div className="text-sm font-semibold text-slate-950">Audit Timeline</div>
        <div className="mt-1 text-xs leading-5 text-slate-600">
          System audit records preserve the governance event lineage without exposing raw payload internals.
        </div>
      </div>
      <div className="max-h-[360px] overflow-y-auto overscroll-contain divide-y divide-slate-200">
        {records.map((record) => (
          <div key={String(record.id)} className="grid gap-3 px-5 py-4 md:grid-cols-[170px_minmax(0,1fr)_220px]">
            <div>
              <Badge value={labelize(readStringField(record.status) ?? "RECORDED")} tone="neutral" />
              <div className="mt-2 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-500">
                {formatDateTime(readStringField(record.created_at))}
              </div>
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-950">
                {readStringField(record.title) || "Governance audit event"}
              </div>
              <div className="mt-1 text-sm leading-6 text-slate-600">
                {readStringField(record.summary) || "No audit summary recorded."}
              </div>
            </div>
            <div className="text-xs leading-5 text-slate-600">
              Actor {readStringField(record.actor_id) ?? "Not supplied"}
              <div className="mt-1 break-all text-slate-500">
                Integrity hash: {readStringField(record.record_hash) ?? "Not available"}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function GovernanceDetail({ label: detailLabel, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
      <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
        {detailLabel}
      </div>
      <div className="mt-1 text-xs leading-5 text-slate-700">{value}</div>
    </div>
  );
}

function governanceRecordArray(value: unknown): Record<string, unknown>[] {
  if (!Array.isArray(value)) return [];
  return value.filter(isRecord);
}

function isActiveGovernanceStatus(status: unknown): boolean {
  const normalized = readStringField(status)?.toUpperCase();
  return Boolean(
    normalized &&
      ["OPEN", "OPENED", "ACTIVE", "PENDING", "UNDER_REVIEW"].includes(normalized),
  );
}

function governanceStatusTone(
  status: string,
): "neutral" | "success" | "warning" | "danger" | "info" {
  if (["APPROVED", "RESOLVED", "REJECTED", "WITHDRAWN", "REVOKED"].includes(status)) {
    return status === "APPROVED" || status === "RESOLVED" ? "success" : "neutral";
  }
  if (["OPEN", "OPENED", "ACTIVE", "UNDER_REVIEW"].includes(status)) return "danger";
  if (status === "PENDING") return "warning";
  return "info";
}

function governanceKindDescription(kind: "REVIEW" | "DISPUTE" | "CHALLENGE" | "APPROVAL"): string {
  if (kind === "REVIEW") return "Structured external or institutional review evidence consumed by Independent Review in TVS.";
  if (kind === "DISPUTE") return "Formal claim dispute history. Active unresolved states are current Dispute Resolution inputs; adjudication is deferred to the future Investigation Center.";
  if (kind === "CHALLENGE") return "Formal challenge history. Active challenges are current Governance inputs; adjudication is deferred to the future Investigation Center.";
  return "Authorized governance approval history. APPROVED decisions are positive Governance inputs within the 12-point component cap.";
}

function governanceKindImpact(kind: "REVIEW" | "DISPUTE" | "CHALLENGE" | "APPROVAL", status: string): string {
  if (kind === "REVIEW") return "Independent Review engine evaluates the structured assessment and confidence.";
  if (kind === "DISPUTE") return isActiveGovernanceStatus(status) ? "Active negative Dispute Resolution input." : "No active dispute penalty from this resolved/closed state.";
  if (kind === "CHALLENGE") return isActiveGovernanceStatus(status) ? "Active negative Governance input." : "No active challenge penalty from this resolved/closed state.";
  return status === "APPROVED" ? "Positive Governance input, subject to the canonical component cap." : "No positive Governance contribution from this state.";
}

function TagPanel({ title, values, empty }: { title: string; values: string[]; empty: string }) {
  return (
    <div className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
      <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">{title}</div>
      <div className="mt-3">
        <InlineTagList values={values} empty={empty} />
      </div>
    </div>
  );
}


/**
 * Presentation-only normalization for authored institutional narrative fields.
 *
 * Backend identity/claim-intelligence payloads may legitimately expose these
 * fields as strings, structured records, or arrays. The UI must render them as
 * readable institutional text rather than leaking JSON/object serialization.
 * This helper never changes the canonical value.
 */
function institutionalNarrativeValue(value: unknown, fallback = "Not stated"): string {
  if (value == null || value === "") return fallback;

  if (typeof value === "string") {
    const rendered = formatDisplayText(value);
    return rendered && rendered !== "—" ? compactNarrative(rendered, 420) : fallback;
  }

  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }

  if (Array.isArray(value)) {
    const rendered = value
      .map((item) => institutionalNarrativeValue(item, ""))
      .filter(Boolean)
      .join(" · ");
    return rendered ? compactNarrative(rendered, 420) : fallback;
  }

  if (isRecord(value)) {
    const preferredKeys = [
      "claim_name",
      "institutional_question",
      "decision_supported",
      "decision_context",
      "summary",
      "narrative",
      "description",
      "text",
      "message",
      "reason",
      "state",
    ];

    for (const key of preferredKeys) {
      const candidate = value[key];
      if (typeof candidate === "string" && candidate.trim()) {
        return institutionalNarrativeValue(candidate, fallback);
      }
    }

    const entries = Object.entries(value)
      .filter(([, item]) => item != null && item !== "")
      .slice(0, 8)
      .map(([key, item]) => {
        const rendered = institutionalNarrativeValue(item, "");
        return rendered ? `${labelize(key)}: ${rendered}` : "";
      })
      .filter(Boolean);

    return entries.length ? compactNarrative(entries.join(" · "), 420) : fallback;
  }

  return fallback;
}

function InstitutionalClaimSummaryPanel({
  value,
  title = "Institutional assessment summary",
  tone = "blue",
}: {
  value: Record<string, unknown> | null;
  title?: string;
  tone?: "blue" | "slate" | "emerald";
}) {
  if (!value) return null;

  const intent = isRecord(value.intent)
    ? value.intent
    : isRecord(value.institutional_intent)
      ? value.institutional_intent
      : {};
  const decisionModel = isRecord(value.decision_model) ? value.decision_model : {};
  const verificationPosture = isRecord(value.verification_posture) ? value.verification_posture : {};
  const temporalPosture = isRecord(value.temporal_posture) ? value.temporal_posture : {};
  const reliancePosture = isRecord(value.reliance_posture) ? value.reliance_posture : {};

  const dimensions = (
    Array.isArray(value.decision_dimensions)
      ? value.decision_dimensions
      : Array.isArray(value.dimensions)
        ? value.dimensions
        : Array.isArray(decisionModel.dimensions)
          ? decisionModel.dimensions
          : []
  ).filter(isRecord);

  const supported = dimensions.filter((item) => String(item.state ?? "").toUpperCase() === "SUPPORTED");
  const limited = dimensions.filter((item) => ["SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED", "CONFLICTED"].includes(String(item.state ?? "").toUpperCase()));
  const unsupported = dimensions.filter((item) => String(item.state ?? "").toUpperCase() === "NOT_SUPPORTED");
  const limitations = readStringArray(value.limitations);

  const contextRecord = isRecord(value.context) ? value.context : null;
  const claimName = institutionalNarrativeValue(
    value.claim_name ?? contextRecord?.claim_name ?? "Institutional claim",
  );
  const question = institutionalNarrativeValue(value.institutional_question ?? intent.institutional_question ?? intent.question);
  const decision = institutionalNarrativeValue(value.decision_supported ?? value.decision_context ?? intent.decision_supported);
  const reliance = compactInstitutionalToken(reliancePosture.current_reliance_state ?? intent.reliance_class ?? value.reliance_class ?? "NOT_ESTABLISHED");
  const verification = compactInstitutionalToken(verificationPosture.state ?? verificationPosture.verification_state ?? "NOT_ESTABLISHED");
  const currentness = compactInstitutionalToken(temporalPosture.current_state ?? temporalPosture.currentness ?? "NOT_ESTABLISHED");
  const summary = value.intelligence_summary ?? value.claim_intelligence_summary ?? value.summary;

  const palette = tone === "emerald"
    ? { border: "border-emerald-200", bg: "bg-emerald-50/70", text: "text-emerald-950", label: "text-emerald-800" }
    : tone === "slate"
      ? { border: "border-slate-300", bg: "bg-slate-50/80", text: "text-slate-950", label: "text-slate-600" }
      : { border: "border-blue-200", bg: "bg-blue-50/80", text: "text-blue-950", label: "text-blue-800" };

  return (
    <section className={`rounded-3xl border ${palette.border} ${palette.bg} p-5 shadow-sm`}>
      <div className={`text-[10px] font-semibold uppercase tracking-[0.18em] ${palette.label}`}>{title}</div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Claim</div>
          <div className="mt-1 break-words text-sm font-semibold text-slate-950">{claimName || "Identity claim"}</div>
        </div>
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Reliance</div>
          <div className="mt-1 break-words text-sm font-semibold text-slate-950">{reliance}</div>
        </div>
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Verification</div>
          <div className="mt-1 break-words text-sm font-semibold text-slate-950">{verification}</div>
        </div>
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Currentness</div>
          <div className="mt-1 break-words text-sm font-semibold text-slate-950">{currentness}</div>
        </div>
      </div>

      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Institutional question</div>
          <div className="mt-1 break-words text-sm leading-6 text-slate-900">{question}</div>
        </div>
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Decision supported</div>
          <div className="mt-1 break-words text-sm leading-6 text-slate-900">{decision}</div>
        </div>
      </div>

      <div className="mt-3 grid gap-3 md:grid-cols-3">
        <div className="rounded-2xl border border-emerald-200 bg-white p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-emerald-800">Supported dimensions</div>
          <div className="mt-1 text-2xl font-semibold text-slate-950">{supported.length}</div>
          <div className="mt-1 text-[10px] text-slate-500">{supported.map((item) => labelize(String(item.dimension ?? item.title ?? "Dimension"))).slice(0, 4).join(" · ") || "None"}</div>
        </div>
        <div className="rounded-2xl border border-amber-200 bg-white p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-amber-800">Limited / conflicted</div>
          <div className="mt-1 text-2xl font-semibold text-slate-950">{limited.length}</div>
          <div className="mt-1 text-[10px] text-slate-500">{limited.map((item) => labelize(String(item.dimension ?? item.title ?? "Dimension"))).slice(0, 4).join(" · ") || "None"}</div>
        </div>
        <div className="rounded-2xl border border-rose-200 bg-white p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-rose-800">Not supported</div>
          <div className="mt-1 text-2xl font-semibold text-slate-950">{unsupported.length}</div>
          <div className="mt-1 text-[10px] text-slate-500">{unsupported.map((item) => labelize(String(item.dimension ?? item.title ?? "Dimension"))).slice(0, 4).join(" · ") || "None"}</div>
        </div>
      </div>

      {limitations.length ? (
        <div className="mt-3 rounded-2xl border border-amber-200 bg-amber-50 p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-amber-800">Material limitations</div>
          <div className="mt-2 flex flex-wrap gap-2">
            {limitations.slice(0, 10).map((item, index) => <MiniTag key={`${item}-${index}`} value={item} tone="warning" />)}
          </div>
        </div>
      ) : null}

      {summary ? (
        <details className="mt-3 overflow-hidden rounded-2xl border border-slate-200 bg-white">
          <summary className="cursor-pointer list-none px-4 py-3 text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Assessment narrative · canonical text</summary>
          <div className={`border-t border-slate-200 px-4 py-3 text-xs leading-6 ${palette.text}`}>
            {institutionalNarrativeValue(summary)}
          </div>
        </details>
      ) : null}
    </section>
  );
}

function ClaimIntelligencePreMaterialization({
  definition,
}: {
  definition: UCSClaimDefinition;
}) {
  return (
    <div className="space-y-5">
      <div className="rounded-3xl border border-indigo-200 bg-gradient-to-br from-slate-950 via-indigo-950 to-slate-900 p-6 text-white shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-4xl">
            <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-indigo-200">
              CIL · Awaiting Plane B
            </div>
            <div className="mt-2 text-2xl font-semibold tracking-tight">
              Institutional intelligence is ready to evaluate this claim.
            </div>
            <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-200">
              The authored question, purpose, decision context, scope, reliance policy and evidence contract are already available. Findings and analytical interpretations will only appear after the canonical claim state has been materialized.
            </p>
          </div>
          <Badge value="MATERIALIZATION REQUIRED" tone="warning" />
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <DefinitionBlock
          label="Institutional Question"
          value={displayClaimInstitutionalQuestion(definition)}
        />
        <DefinitionBlock
          label="Decision Supported"
          value={definition.decision_context ?? "Not defined"}
        />
        <DefinitionBlock
          label="Business Context"
          value={definition.business_context ?? "Not defined"}
        />
        <DefinitionBlock
          label="Purpose"
          value={definition.purpose}
        />
      </div>

      <div className="grid gap-4 md:grid-cols-3">
        <CILMetricCard
          label="Claim Type"
          value={claimTypeLabel(definition.claim_type)}
          detail="Shared CIL engine with a claim-specific intelligence profile."
        />
        <CILMetricCard
          label="Reliance Class"
          value={displayValue(definition.consumers?.reliance_class ?? "Not defined")}
          detail="Authored reliance posture; not inferred by the browser."
        />
        <CILMetricCard
          label="Intended Consumers"
          value={joinValues(definition.consumers?.intended_consumers) || "Not defined"}
          detail="Institutional consumers supplied by the claim owner."
        />
      </div>
    </div>
  );
}

function ClaimIntelligenceExecutiveSection({
  value,
  claimType,
}: {
  value: Record<string, unknown> | null;
  claimType: UCSClaimType;
}) {
  if (!value) {
    return (
      <UnavailableNotice
        title="Claim Intelligence state not exposed"
        detail="The canonical snapshot is materialized, but the Claim Intelligence Layer state is not present in the response. No browser-side interpretation is inferred."
      />
    );
  }

  const intent = isRecord(value.intent)
    ? value.intent
    : isRecord(value.institutional_intent)
      ? value.institutional_intent
      : {};
  const context = isRecord(value.context) ? value.context : {};
  const decisionModel = isRecord(value.decision_model) ? value.decision_model : {};
  const evidencePosture = isRecord(value.evidence_posture) ? value.evidence_posture : {};
  const analyticalPosture = isRecord(value.analytical_posture) ? value.analytical_posture : {};
  const reasoningPosture = isRecord(value.reasoning_posture) ? value.reasoning_posture : {};
  const verificationPosture = isRecord(value.verification_posture) ? value.verification_posture : {};
  const temporalPosture = isRecord(value.temporal_posture) ? value.temporal_posture : {};
  const materialityPosture = isRecord(value.materiality_posture) ? value.materiality_posture : {};
  const reliancePosture = isRecord(value.reliance_posture) ? value.reliance_posture : {};
  const trustContribution = isRecord(value.trust_contribution) ? value.trust_contribution : {};
  const publicTrust = isRecord(value.public_trust_posture) ? value.public_trust_posture : {};

  const rawDimensions = Array.isArray(value.decision_dimensions)
    ? value.decision_dimensions
    : Array.isArray(value.dimensions)
      ? value.dimensions
      : Array.isArray(decisionModel.dimensions)
        ? decisionModel.dimensions
        : [];
  const dimensions = rawDimensions.filter(isRecord);
  const findings = Array.isArray(value.findings)
    ? value.findings.filter(isRecord)
    : [];
  const analytics = Array.isArray(value.analytical_interpretations)
    ? value.analytical_interpretations.filter(isRecord)
    : [];
  const relationships = Array.isArray(value.relationships)
    ? value.relationships.filter(isRecord)
    : [];
  const iisSignals = Array.isArray(value.iis_handoff_signals)
    ? value.iis_handoff_signals.filter(isRecord)
    : [];
  const strengths = readStringArray(value.strengths);
  const limitations = readStringArray(value.limitations);
  const risks = readStringArray(value.observed_risks);
  const controls = readStringArray(value.observed_controls);
  const recommendations = readStringArray(value.recommendations);
  const revalidation = readStringArray(value.revalidation_implications);
  const trustContributionDisplay = isRecord(trustContribution)
    ? {
        ...trustContribution,
        drivers: uniqueStrings(readStringArray(trustContribution.drivers)),
      }
    : trustContribution;
  const publicTrustDisplay = isRecord(publicTrust)
    ? {
        ...publicTrust,
        lifecycle_dependency: normalizePublicLifecycleDependency(
          publicTrust.lifecycle_dependency,
        ),
      }
    : publicTrust;

  const supported = dimensions.filter((item) => {
    const state = String(item.state ?? "").toUpperCase();
    return state === "SUPPORTED";
  }).length;
  const limited = dimensions.filter((item) => {
    const state = String(item.state ?? "").toUpperCase();
    return state === "SUPPORTED_WITH_LIMITATIONS" || state === "PARTIALLY_SUPPORTED" || state === "CONFLICTED";
  }).length;
  const unsupported = dimensions.filter((item) => String(item.state ?? "").toUpperCase() === "NOT_SUPPORTED").length;

  return (
    <div className="ttl-cil-compact space-y-6">
      <section className="overflow-hidden rounded-3xl border border-slate-800 bg-gradient-to-br from-slate-950 via-indigo-950 to-slate-900 text-white shadow-lg">
        <div className="p-6 lg:p-7">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full border border-indigo-300/40 bg-indigo-400/10 px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.2em] text-indigo-200">
              Claim Intelligence Layer
            </span>
            <Badge value={`SYSTEM ${UI_SYSTEM_VERSION}`} tone="info" />
            <Badge value={claimTypeLabel(claimType)} tone="neutral" />
          </div>

          <div className="mt-4 max-w-5xl">
            <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-indigo-300">
              Institutional assessment
            </div>
            <h3 className="mt-2 text-2xl font-semibold tracking-tight lg:text-3xl">
              Institutional assessment of the claim's authored decision context
            </h3>
            <p className="mt-3 max-w-4xl text-sm leading-7 text-slate-300">
              Deterministic claim-level interpretation of the authored decision context against the materialized evidence, analytical, reasoning, verification and temporal state.
            </p>
          </div>
        </div>
      </section>

      <section className="grid gap-4 xl:grid-cols-[1.45fr_0.55fr]">
        <div className="rounded-3xl border border-blue-200 bg-blue-50/80 p-6 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-blue-800">
            Assessment summary
          </div>
          <div className="mt-3">
            <InstitutionalClaimSummaryPanel
              value={value}
              title="Assessment summary"
              tone="blue"
            />
          </div>
        </div>

        <div className="rounded-3xl border border-slate-300 bg-white p-6 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
            Current assessment state
          </div>
          <div className="mt-3 text-xl font-semibold tracking-tight text-slate-950">
            {displayInstitutionalSystemValue(value.institutional_verdict ?? "MATERIALIZED")}
          </div>
          <div className="mt-2 text-sm text-slate-600">
            Confidence · {displayInstitutionalSystemValue(value.confidence ?? "MODERATE")}
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <MiniTag value={claimTypeLabel(claimType)} tone="info" />
            <MiniTag value={value.snapshot_id ? `Snapshot ${displayValue(value.snapshot_id)}` : "Canonical snapshot"} />
          </div>
        </div>
      </section>

      <section className="grid gap-5 xl:grid-cols-[1.3fr_0.7fr]">
        <div className="rounded-3xl border border-indigo-200 bg-indigo-50/80 p-6 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-indigo-700">Institutional intent</div>
          <div className="mt-3 text-lg font-semibold text-slate-950">
            {String(intent.institutional_question ?? intent.question ?? value.institutional_question ?? "Question not exposed")}
          </div>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            <CILInfoBox label="Purpose" value={intent.purpose ?? value.purpose ?? "Not stated"} />
            <CILInfoBox label="Decision Supported" value={intent.decision_supported ?? value.decision_supported ?? value.decision_context ?? "Not stated"} />
            <CILInfoBox label="Business Context" value={intent.business_context ?? value.business_context ?? "Not stated"} />
            <CILInfoBox label="Scope" value={intent.scope_summary ?? value.scope_summary ?? context.scope_summary ?? "Claim-defined scope"} />
          </div>
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            <div className="rounded-2xl border border-indigo-200 bg-white/80 p-4">
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Intended Consumers</div>
              <div className="mt-2 flex flex-wrap gap-2">
                {readStringArray(value.intended_consumers ?? intent.intended_consumers).length
                  ? readStringArray(value.intended_consumers ?? intent.intended_consumers).map((item, index) => (
                      <MiniTag key={`cil-consumer-${item}-${index}`} value={item} tone="info" />
                    ))
                  : <span className="text-sm text-slate-600">Not stated</span>}
              </div>
            </div>
            <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-amber-800">Reliance Limitations</div>
              <div className="mt-2 text-sm leading-6 text-amber-950">
                {readStringArray(value.reliance_limitations ?? intent.reliance_limitations).join(" · ") || "No authored reliance limitation was supplied."}
              </div>
            </div>
          </div>
        </div>

        <div className="rounded-3xl border border-slate-300 bg-white p-6 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">Reliance posture</div>
          <div className="mt-3 text-2xl font-semibold text-slate-950">{displayValue(reliancePosture.current_reliance_state ?? intent.reliance_class ?? "NOT_ESTABLISHED")}</div>
          <div className="mt-2 text-sm leading-6 text-slate-700">{String(reliancePosture.interpretation ?? "Reliance interpretation has not been supplied.")}</div>
          <div className="mt-4 flex flex-wrap gap-2">
            {readStringArray(reliancePosture.intended_consumers).map((item, index) => <MiniTag key={`${item}-${index}`} value={item} tone="info" />)}
          </div>
          {readStringArray(reliancePosture.limitations).length ? (
            <div className="mt-4 rounded-2xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
              <div className="font-semibold uppercase tracking-[0.12em]">Reliance limitations</div>
              <div className="mt-2">{readStringArray(reliancePosture.limitations).join(" · ")}</div>
            </div>
          ) : null}
        </div>
      </section>

      <section className="overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm">
        <details>
          <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-6 py-4">
            <div className="min-w-0">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">Decision model</div>
              <h4 className="mt-1 break-words text-lg font-semibold text-slate-950">What this claim currently supports</h4>
              <div className="mt-1 text-xs text-slate-500">Expand to inspect each claim-specific decision dimension.</div>
            </div>
            <div className="flex flex-wrap gap-2">
              <MiniTag value={`${supported} supported`} tone="success" />
              <MiniTag value={`${limited} limited / conflicted`} tone="warning" />
              <MiniTag value={`${unsupported} not supported`} />
            </div>
          </summary>
          <div className="grid gap-4 p-5 md:grid-cols-2 xl:grid-cols-3">
            {dimensions.length ? dimensions.map((item, index) => {
              const state = String(item.state ?? "NOT_ESTABLISHED").toUpperCase();
              return (
                <CILDimensionCard key={`${String(item.dimension ?? "dimension")}-${index}`} item={item} state={state} />
              );
            }) : (
              <div className="md:col-span-2 xl:col-span-3 rounded-2xl border border-amber-200 bg-amber-50 p-5 text-sm text-amber-900">
                No decision-dimension assessments were materialized.
              </div>
            )}
          </div>
        </details>
      </section>

      <section className="grid gap-5 xl:grid-cols-3">
        <CILPostureCard
          title="Evidence posture"
          value={evidencePosture}
          entries={[
            ["Registered", evidencePosture.registered_objects],
            ["Mapped", evidencePosture.mapped_objects],
            ["Eligible", evidencePosture.eligible_objects],
            ["Required Coverage", ratioLabel(evidencePosture.required_coverage)],
            ["Class Coverage", ratioLabel(evidencePosture.evidence_class_coverage)],
            ["Object Coverage", ratioLabel(evidencePosture.eligible_object_ratio)],
          ]}
        />
        <CILPostureCard
          title="Analytical posture"
          value={analyticalPosture}
          entries={[
            ["Computed", readStringArray(analyticalPosture.computed_outputs).length],
            ["Insufficient", readStringArray(analyticalPosture.insufficient_outputs).length],
            ["Unavailable", readStringArray(analyticalPosture.unavailable_outputs).length],
            ["Interpretations", analyticalPosture.interpretation_count ?? analytics.length],
            ["TPS population", readNestedValue(analyticalPosture.population_context, "TPS_trade_count") ?? "Not supplied"],
          ]}
        />
        <CILPostureCard
          title="Reasoning / verification / temporal"
          value={verificationPosture}
          entries={[
            ["Reasoning", reasoningPosture.status ?? "NOT_MATERIALIZED"],
            ["Open conflicts", reasoningPosture.open_conflicts ?? 0],
            ["TVS state", verificationPosture.state ?? "NOT_AVAILABLE"],
            ["TVS band", verificationPosture.band ?? "NOT_AVAILABLE"],
            ["Temporal state", temporalPosture.current_state ?? "NOT_AVAILABLE"],
            ["Revalidation", temporalPosture.revalidation_required ?? "NOT_ESTABLISHED"],
          ]}
        />
      </section>

      {analytics.length ? <AnalyticsIntelligenceSection analytics={analytics} /> : null}

      <section className="grid gap-5 xl:grid-cols-[0.85fr_1.15fr]">
        <TrustContributionPanel value={trustContributionDisplay} />
        <PublicDisclosurePanel value={publicTrustDisplay} />
      </section>

      <section className="space-y-5">
        <div className="overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm">
          <details>
            <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-5 py-4">
              <div className="min-w-0">
                <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">Claim relationships</div>
                <div className="mt-1 break-words text-lg font-semibold text-slate-950">Intent-aware relationship state</div>
                <div className="mt-1 text-xs leading-5 text-slate-500">Claim-level relationships derived from the materialized Claim Intelligence state.</div>
              </div>
              <Badge value={`${relationships.length} edges`} tone="info" />
            </summary>
            <div className="grid gap-3 p-5 md:grid-cols-2 xl:grid-cols-3">
              {relationships.length ? relationships.slice(0, 12).map((edge, index) => (
                <RelationshipEdgeCard key={`${String(edge.source ?? "source")}-${String(edge.relationship ?? "edge")}-${String(edge.target ?? "target")}-${index}`} edge={cleanRelationshipForDisplay(edge)} />
              )) : (
                <div className="md:col-span-2 xl:col-span-3 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">No Claim Intelligence relationship edges were materialized.</div>
              )}
            </div>
          </details>
        </div>

        <div className="rounded-3xl border border-violet-200 bg-violet-50/60 p-5 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-violet-800">Investigation boundary</div>
          <div className="mt-1 text-lg font-semibold text-violet-950">Bounded IIS handoff</div>
          <p className="mt-2 text-sm leading-6 text-violet-900">
            CIL may surface material signals and unresolved exceptions that warrant downstream investigation. It does not create investigative hypotheses, attribute intent, determine misconduct, or adjudicate outcomes.
          </p>
          <div className="mt-4 rounded-2xl border border-violet-200 bg-white p-4">
            <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Signals available to IIS</div>
            <div className="mt-2 text-2xl font-semibold text-slate-950">{iisSignals.length}</div>
            {iisSignals.length ? (
              <div className="mt-4 space-y-2">
                {iisSignals.slice(0, 6).map((signal, index) => (
                  <div key={`${String(signal.signal_type ?? "signal")}-${index}`} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="text-sm font-semibold text-slate-900">{labelize(String(signal.signal_type ?? "Signal"))}</div>
                      <Badge value={String(signal.materiality ?? "MODERATE")} tone={String(signal.materiality ?? "").toUpperCase() === "HIGH" ? "warning" : "neutral"} />
                    </div>
                    <div className="mt-2 text-xs leading-5 text-slate-700">{String(signal.observation ?? "No observation supplied.")}</div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="mt-2 text-sm text-slate-600">No bounded IIS handoff signal was materialized.</div>
            )}
          </div>
        </div>
      </section>

      <section className="grid gap-4 xl:grid-cols-3">
        <div className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
            Materiality posture
          </div>
          <div className="mt-2 text-xl font-semibold tracking-tight text-slate-950">
            {displayValue(materialityPosture.level ?? intent.materiality_level ?? "MODERATE")}
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            {readStringArray(
              materialityPosture.dimensions ?? intent.materiality_dimensions,
            ).map((item, index) => (
              <MiniTag key={`${item}-${index}`} value={compactInstitutionalToken(item)} tone="info" />
            ))}
          </div>
        </div>

        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-5">
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-amber-800">
            Revalidation implications
          </div>
          <div className="mt-3 space-y-2">
            {revalidation.length ? (
              revalidation.slice(0, 5).map((item, index) => (
                <div
                  key={`${item}-${index}`}
                  className="rounded-xl border border-amber-200 bg-white px-3 py-2 text-xs leading-5 text-amber-950"
                >
                  {compactNarrative(item)}
                </div>
              ))
            ) : (
              <div className="text-sm text-amber-900">
                No additional revalidation implication was materialized.
              </div>
            )}
          </div>
        </div>

        <div className="rounded-2xl border border-blue-200 bg-blue-50 p-5">
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-blue-800">
            Next action
          </div>
          <div className="mt-3 space-y-2">
            {recommendations.length ? (
              recommendations.slice(0, 5).map((item, index) => (
                <div
                  key={`${item}-${index}`}
                  className="rounded-xl border border-blue-200 bg-white px-3 py-2 text-xs leading-5 text-blue-950"
                >
                  {compactNarrative(item)}
                </div>
              ))
            ) : (
              <div className="text-sm text-blue-900">
                No additional recommendation was materialized.
              </div>
            )}
          </div>
        </div>
      </section>

      <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-xs leading-5 text-slate-600">
        <div className="font-semibold uppercase tracking-[0.14em] text-slate-500">CIL boundary</div>
        <div className="mt-2">Claim Intelligence explains this claim-level state. TVS owns verification, Evidence Reasoning owns reconciliation, Trust Intelligence consumes bounded contributions, and IIS owns investigation.</div>
      </div>
    </div>
  );
}

function CILMetricCard({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="min-w-0 max-w-full overflow-hidden rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">{label}</div>
      <div className="mt-2 break-words text-lg font-semibold text-slate-950">{value}</div>
      <div className="mt-1 text-xs leading-5 text-slate-600">{detail}</div>
    </div>
  );
}

function CILDarkMetric({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="rounded-2xl border border-white/10 bg-white/5 p-4">
      <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-400">{label}</div>
      <div className="mt-2 text-xl font-semibold text-white">{value}</div>
      <div className="mt-1 text-xs leading-5 text-slate-300">{detail}</div>
    </div>
  );
}

function CILInfoBox({ label, value }: { label: string; value: unknown }) {
  return (
    <div className="rounded-2xl border border-indigo-200 bg-white/80 p-4">
      <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</div>
      <div className="mt-2 whitespace-pre-wrap break-words text-sm leading-6 text-slate-800">{formatValue(value == null ? "Not stated" : value)}</div>
    </div>
  );
}

function CILDimensionCard({ item, state }: { item: Record<string, unknown>; state: string }) {
  const tone =
    state === "SUPPORTED"
      ? "success"
      : state === "SUPPORTED_WITH_LIMITATIONS" || state === "PARTIALLY_SUPPORTED" || state === "CONFLICTED"
        ? "warning"
        : state === "NOT_SUPPORTED"
          ? "warning"
          : "neutral";
  return (
    <article className="rounded-2xl border border-slate-200 bg-slate-50 p-4 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="text-sm font-semibold text-slate-950">{displayValue(item.title ?? item.dimension ?? "Decision Dimension")}</div>
          <div className="mt-1 text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">{displayValue(item.dimension ?? "DIMENSION")}</div>
        </div>
        <Badge value={displayValue(state)} tone={tone} />
      </div>
      <div className="mt-3 whitespace-pre-wrap break-words text-sm leading-6 text-slate-700">{formatValue(item.interpretation ?? "No interpretation supplied.")}</div>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <CILInfoBox label="Expected Evidence" value={readStringArray(item.expected_evidence_refs).join(", ") || "Claim-defined evidence contract"} />
        <CILInfoBox label="Observed Evidence" value={readStringArray(item.evidence_refs).join(", ") || "None directly represented"} />
      </div>
      <div className="mt-4 grid gap-2 sm:grid-cols-2">
        <CILMicroStat label="Relevance" value={item.relevance ?? "Not established"} />
        <CILMicroStat label="Materiality" value={item.materiality ?? "Not supplied"} />
        <CILMicroStat label="Decision Impact" value={item.decision_impact ?? "Not supplied"} />
        <CILMicroStat label="Reliance Impact" value={item.reliance_impact ?? "Not supplied"} />
      </div>
      <div className="mt-3 rounded-xl border border-indigo-100 bg-indigo-50/70 p-3 text-xs leading-5 text-slate-700">
        <div className="font-semibold uppercase tracking-[0.12em] text-indigo-700">Analytical Inputs</div>
        <div className="mt-1 break-words">{readStringArray(item.analytic_refs).map(labelize).join(", ") || "No qualifying analytical output"}</div>
      </div>
      {readStringArray(item.limitations).length ? (
        <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
          <div className="font-semibold">Limitations</div>
          <div className="mt-1">{readStringArray(item.limitations).join(" · ")}</div>
        </div>
      ) : null}
      <div className="mt-3 flex flex-wrap gap-1.5">
        {readStringArray(item.evidence_refs).map((x) => <MiniTag key={`e-${x}`} value={`Evidence · ${displayValue(x)}`} />)}
        {readStringArray(item.analytic_refs).map((x) => <MiniTag key={`a-${x}`} value={`Analytics · ${displayValue(x)}`} tone="info" />)}
        {readStringArray(item.reasoning_refs).map((x) => <MiniTag key={`r-${x}`} value={`Reasoning · ${displayValue(x)}`} tone="warning" />)}
        {readStringArray(item.verification_refs).map((x) => <MiniTag key={`v-${x}`} value={`TVS · ${displayValue(x)}`} tone="success" />)}
      </div>
    </article>
  );
}

function CILMicroStat({ label, value }: { label: string; value: unknown }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-3 py-2">
      <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">{label}</div>
      <div className="mt-1 break-words text-xs font-semibold text-slate-900">{formatValue(value == null ? "Not established" : value)}</div>
    </div>
  );
}

function CILPostureCard({ title, value, entries }: { title: string; value: Record<string, unknown>; entries: Array<[string, unknown]> }) {
  return (
    <div className="rounded-3xl border border-slate-300 bg-white p-5 shadow-sm">
      <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">{title}</div>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        {entries.map(([label, item]) => (
          <CILMicroStat key={label} label={label} value={item} />
        ))}
      </div>
      {readStringArray(value.limitations).length ? (
        <div className="mt-3 text-xs leading-5 text-amber-800">{readStringArray(value.limitations).join(" · ")}</div>
      ) : null}
    </div>
  );
}

function AnalyticsIntelligenceSection({ analytics }: { analytics: Record<string, unknown>[] }) {
  const [expanded, setExpanded] = useState(false);
  const visible = expanded ? analytics : analytics.slice(0, 8);

  return (
    <section className="ttl-analytics-intelligence overflow-hidden rounded-[24px] border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-200 bg-slate-50/80 px-5 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="ttl-eyebrow">Analytics intelligence</div>
            <div className="mt-1 text-sm font-semibold text-slate-950">Decision-linked analytical interpretation</div>
            <div className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">CIL interprets TPS/DAS outputs; it does not recalculate them.</div>
          </div>
          <div className="flex items-center gap-2">
            <MiniTag value={`${analytics.length} outputs`} tone="info" />
            {analytics.length > 8 ? (
              <button type="button" onClick={() => setExpanded((value) => !value)} className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-700 hover:bg-slate-100">
                {expanded ? "Show summary" : "View all"}
              </button>
            ) : null}
          </div>
        </div>
      </div>
      <div className="grid gap-3 p-5 lg:grid-cols-2">
        {visible.map((item, index) => <CILAnalyticsCard key={`${String(item.metric ?? "metric")}-${index}`} item={item} />)}
      </div>
    </section>
  );
}


const INSTITUTIONAL_FINANCIAL_SERIES_KEYS = new Set([
  "balance_series",
  "cash_balance_series",
  "funding_flow_series",
]);

const INSTITUTIONAL_RISK_SERIES_KEYS = new Set([
  "exposure_series",
  "gross_exposure_series",
  "net_exposure_series",
  "leverage_series",
  "capital_base_series",
  "capital_to_exposure_series",
  "exposure_utilization_series",
  "margin_series",
  "margin_utilization_series",
  "margin_headroom_series",
  "margin_stress_series",
  "net_to_gross_exposure_ratio",
  "long_exposure_ratio",
  "short_exposure_ratio",
  "concentration_series",
  "drawdown_series",
  "rolling_drawdown",
]);

// Structured analytical outputs use the same presentation grammar as the
// canonical materialized-series cards. These are presentation categories only;
// the underlying canonical values remain unchanged.
const INSTITUTIONAL_STRUCTURED_OUTPUT_KEYS = new Set([
  "symbol_exposure_composition",
  "position_size_distribution",
  "symbol_concentration",
  "top_n_exposure_concentration",
  "fill_distribution",
  "p_and_l_distribution",
  "pnl_distribution",
  "governance_evidence_composition",
  "governance_control_surface_profile",
  "governance_activity_mix",
  "governance_coverage_profile",
  "pillar_coverage_profile",
  "verification_band_profile",
  "evidence_composition_profile",
  "due_diligence_dependency_graph",
]);

function readInstitutionalSeriesObservations(
  value: unknown,
): SerializedObservation[] {
  const rows = readAnalyticalObservationRows(value);

  const nativeRows: Array<SerializedObservation | null> = rows.map(
    (row): SerializedObservation | null => {
      const timestamp =
        typeof row.timestamp === "string"
          ? row.timestamp
          : null;

      const itemValue =
        row.value ??
        row.y ??
        row.amount ??
        row.count;

      if (!timestamp || itemValue === undefined) {
        return null;
      }

      return {
        timestamp,
        value: itemValue,
      };
    },
  );

  const validNativeRows = nativeRows.filter(
    (item): item is SerializedObservation => item !== null,
  );

  if (validNativeRows.length >= 2) {
    return validNativeRows;
  }

  if (typeof value === "string") {
    const serializedRows = readSerializedObservationPairs(value);

    if (serializedRows.length >= 2) {
      return serializedRows;
    }
  }

  return validNativeRows;
}

function institutionalSeriesKey(key: string): boolean {
  const normalized = normalizeOutputKey(key);
  return (
    INSTITUTIONAL_RISK_SERIES_KEYS.has(normalized) ||
    INSTITUTIONAL_FINANCIAL_SERIES_KEYS.has(normalized)
  );
}

function institutionalStructuredOutputKey(key: string): boolean {
  return INSTITUTIONAL_STRUCTURED_OUTPUT_KEYS.has(normalizeOutputKey(key));
}

// Analytics card layout grammar:
// - scalar outputs remain compact 4-column cards;
// - long series and structured outputs receive a 2-column reading surface;
// - Account Context spans the full analytics row so inventory/register tables
//   are never forced into the narrow scalar-card geometry.
function analyticsCardLayoutClass(key: string): string {
  const normalized = normalizeOutputKey(key);

  if (normalized === "account_context") {
    return "md:col-span-2 xl:col-span-4";
  }

  if (REPUTATION_LARGE_ANALYTICS_KEYS.has(normalized)) {
    return "md:col-span-2 xl:col-span-2";
  }

  if (
    normalized === "compliance_control_coverage_profile" ||
    normalized === "compliance_evidence_class_profile" ||
    normalized === "compliance_control_graph"
  ) {
    return "md:col-span-2 xl:col-span-2";
  }

  if (
    institutionalSeriesKey(normalized) ||
    institutionalStructuredOutputKey(normalized)
  ) {
    return "md:col-span-2 xl:col-span-2";
  }

  return "md:col-span-1 xl:col-span-1";
}

function seriesTemporalSpanLabel(observations: SerializedObservation[]): string {
  if (observations.length < 2) return "Not established";
  const first = new Date(observations[0].timestamp).getTime();
  const last = new Date(observations[observations.length - 1].timestamp).getTime();
  if (!Number.isFinite(first) || !Number.isFinite(last) || last < first) {
    return "Not established";
  }
  const hours = (last - first) / 3_600_000;
  if (hours >= 24) {
    const days = hours / 24;
    return `${days.toFixed(days >= 10 ? 0 : 1)}d represented`;
  }
  return `${hours.toFixed(1)}h represented`;
}


type InstitutionalStructuredObservation = {
  label: string;
  value: unknown;
  category?: string | null;
  metric?: string | null;
};

function readInstitutionalStructuredObservations(
  value: unknown,
  outputKey: string,
): InstitutionalStructuredObservation[] {
  if (!institutionalStructuredOutputKey(outputKey)) return [];

  const candidate = isRecord(value) && Array.isArray(value.observations)
    ? value.observations
    : Array.isArray(value)
      ? value
      : [];

  return candidate.flatMap((item): InstitutionalStructuredObservation[] => {
    if (!isRecord(item)) {
      return [{ label: "Observation", value: item }];
    }

    const label =
      readStringField(item.label) ??
      readStringField(item.name) ??
      readStringField(item.metric) ??
      readStringField(item.category) ??
      "Observation";

    return [{
      label,
      value: item.value ?? item.count ?? item.amount ?? item.y ?? null,
      category: readStringField(item.category),
      metric: readStringField(item.metric),
    }];
  });
}

function formatInstitutionalStructuredObservationValue(
  outputKey: string,
  value: unknown,
  measurement: DASMeasurementDescriptor | null,
): string {
  const numericValue =
    typeof value === "number"
      ? value
      : typeof value === "string" && value.trim() && Number.isFinite(Number(value))
        ? Number(value)
        : null;

  if (numericValue !== null) {
    if (normalizeOutputKey(outputKey) === "governance_coverage_profile") {
      return `${(numericValue * 100).toFixed(1)}%`;
    }
    return formatAnalyticalValue(
      numericValue,
      measurement?.unit ?? measurement?.display_unit,
      measurement?.currency,
    );
  }

  return formatUnknownScalar(value);
}

function GovernanceStructuredObservationProfile({
  value,
  measurement,
  outputKey,
}: {
  value: unknown;
  measurement: DASMeasurementDescriptor | null;
  outputKey: string;
}): ReactNode | null {
  const normalized = normalizeOutputKey(outputKey);

  if (normalized === "due_diligence_dependency_graph" && isRecord(value)) {
    const nodes = Array.isArray(value.nodes) ? value.nodes : [];
    const edges = Array.isArray(value.edges) ? value.edges : [];

    return (
      <div className="min-w-0">
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-slate-50/80">
          <div className="p-3">
            <div className="rounded-xl border border-slate-200 bg-white px-3 py-2.5">
              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                Dependency Profile
              </div>
              <div className="mt-1 text-sm font-semibold text-slate-950">
                {formatCount(nodes.length)} claim nodes · {formatCount(edges.length)} explicit relationships
              </div>
              <div className="mt-1 text-[10px] leading-4 text-slate-500">
                Canonical lower-pillar dependencies consumed by the Due Diligence claim. Relationships are shown only when explicitly materialized.
              </div>
            </div>
          </div>

          {edges.length ? (
            <div className="border-t border-slate-200 bg-white p-3">
              <div className="grid gap-2 sm:grid-cols-2">
                {edges.slice(0, 12).map((edge, index) => {
                  const edgeRecord = isRecord(edge) ? edge : {};
                  const relationship =
                    readStringField(edgeRecord.relationship) ??
                    readStringField(edgeRecord.relation) ??
                    "DEPENDENCY";
                  const source =
                    readStringField(edgeRecord.source_label) ??
                    readStringField(edgeRecord.source) ??
                    "Source claim";
                  const target =
                    readStringField(edgeRecord.target_label) ??
                    readStringField(edgeRecord.target) ??
                    "Due Diligence";

                  return (
                    <div
                      key={`dd-dependency-edge-${index}`}
                      className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5"
                    >
                      <div className="text-[9px] font-semibold uppercase tracking-[0.08em] text-slate-500">
                        {displayValue(relationship)}
                      </div>
                      <div className="mt-1 truncate text-[10px] font-semibold text-slate-950">
                        {displayValue(source)}
                      </div>
                      <div className="mt-0.5 text-[9px] text-slate-400">
                        → {displayValue(target)}
                      </div>
                    </div>
                  );
                })}
              </div>
              {edges.length > 12 ? (
                <div className="mt-2 px-1 text-[10px] text-slate-500">
                  Showing the first 12 explicit relationships; the canonical dependency graph retains all {formatCount(edges.length)} relationships.
                </div>
              ) : null}
            </div>
          ) : (
            <div className="border-t border-slate-200 bg-white p-3 text-[10px] leading-4 text-slate-500">
              No explicit dependency relationships were materialized for this claim version.
            </div>
          )}
        </div>
      </div>
    );
  }

  const rows = readInstitutionalStructuredObservations(value, outputKey);
  if (!rows.length) return null;

  const isGovernanceCoverage = normalized === "governance_coverage_profile";
  const isDueDiligenceCoverage = normalized === "pillar_coverage_profile";
  const isVerificationProfile = normalized === "verification_band_profile";
  const isEvidenceCompositionProfile = normalized === "evidence_composition_profile";

  const noun =
    isGovernanceCoverage || isDueDiligenceCoverage
      ? "coverage metrics"
      : isVerificationProfile
        ? "verification bands"
        : isEvidenceCompositionProfile
          ? "evidence classes"
          : "observed categories";

  const description =
    isGovernanceCoverage
      ? "Direct presentation of computed Governance coverage outputs."
      : isDueDiligenceCoverage
        ? "Direct presentation of lower-pillar analytical coverage consumed by Due Diligence."
        : isVerificationProfile
          ? "Distribution of explicitly materialized TVS verification bands across the lower-pillar dependencies."
          : isEvidenceCompositionProfile
            ? "Observed claim-scoped evidence composition grouped by canonical evidence class."
            : "Compact presentation of the explicitly observed Governance evidence composition.";

  return (
    <div className="min-w-0">
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-slate-50/80">
        <div className="p-3">
          <div className="rounded-xl border border-slate-200 bg-white px-3 py-2.5">
            <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
              Observation Profile
            </div>
            <div className="mt-1 text-sm font-semibold text-slate-950">
              {formatCount(rows.length)} {noun}
            </div>
            <div className="mt-1 text-[10px] leading-4 text-slate-500">
              {description}
            </div>
          </div>
        </div>

        <div className="border-t border-slate-200 bg-white p-3">
          <div className="grid gap-2 sm:grid-cols-2">
            {rows.slice(0, 24).map((row, index) => (
              <div
                key={`${outputKey}-observation-${row.label}-${index}`}
                className="flex min-w-0 items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5"
              >
                <div className="min-w-0">
                  <div className="truncate text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-500">
                    {displayValue(row.label)}
                  </div>
                  {row.category && normalizeOutputKey(row.category) !== normalizeOutputKey(row.label) ? (
                    <div className="mt-0.5 truncate text-[9px] text-slate-400">
                      {displayValue(row.category)}
                    </div>
                  ) : null}
                </div>
                <div className="shrink-0 text-right text-sm font-semibold tabular-nums text-slate-950">
                  {formatInstitutionalStructuredObservationValue(
                    outputKey,
                    row.value,
                    measurement,
                  )}
                </div>
              </div>
            ))}
          </div>
          {rows.length > 24 ? (
            <div className="mt-2 px-1 text-[10px] text-slate-500">
              Showing the first 24 observations; the canonical snapshot retains all {formatCount(rows.length)} observations.
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function CompactAnalyticsMaterializationProfile({
  value,
  measurement,
  outputKey,
}: {
  value: unknown;
  measurement: DASMeasurementDescriptor | null;
  outputKey: string;
}): ReactNode | null {
  const normalizedOutputKey = normalizeOutputKey(outputKey);
  if (institutionalStructuredOutputKey(normalizedOutputKey)) {
    return (
      <GovernanceStructuredObservationProfile
        value={value}
        measurement={measurement}
        outputKey={normalizedOutputKey}
      />
    );
  }

  const observations = readInstitutionalSeriesObservations(value);

  if (observations.length) {
    const first = observations[0];
    const latest = observations[observations.length - 1];
    const validObservations = observations.filter(
      (observation) =>
        typeof observation.timestamp === "string" &&
        observation.timestamp.trim() &&
        !Number.isNaN(Date.parse(observation.timestamp)),
    );

    const coverageWindow =
      validObservations.length >= 2
        ? `${formatDateTime(validObservations[0].timestamp)} → ${formatDateTime(
            validObservations[validObservations.length - 1].timestamp,
          )}`
        : "Temporal range not established";

    const renderObservationValue = (itemValue: unknown) =>
      formatAnalyticalValue(
        itemValue,
        measurement?.unit ?? measurement?.display_unit,
        measurement?.currency,
      );

    const temporalSpan =
      validObservations.length >= 2
        ? seriesTemporalSpanLabel(validObservations)
        : "Not established";
    const owner = displayInstitutionalSystemValue(measurement?.source ?? "DAS");
    const unit = humanizeAnalyticsUnit(
      measurement?.unit ?? measurement?.display_unit,
    );

    return (
      <div className="min-w-0">
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-slate-50/80">
          <div className="space-y-2 p-3">
            <div className="rounded-xl border border-slate-200 bg-white px-3 py-2.5">
              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                Observation
              </div>
              <div className="mt-1 text-sm font-semibold text-slate-950">
                {formatCount(observations.length)} canonical observations
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white px-3 py-2.5">
              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                Observation Window
              </div>
              <div className="mt-1 break-words text-xs font-semibold leading-5 text-slate-950">
                {coverageWindow}
              </div>
            </div>

            <div className="grid gap-2 sm:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-white px-3 py-2.5">
                <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                  First Observation
                </div>
                <div className="mt-1 break-words text-sm font-semibold text-slate-950">
                  {renderObservationValue(first.value)}
                </div>
                <div className="mt-1 break-words text-[9px] leading-4 text-slate-500">
                  {first.timestamp
                    ? formatDateTime(first.timestamp)
                    : "Timestamp not supplied"}
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white px-3 py-2.5">
                <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                  Latest Observation
                </div>
                <div className="mt-1 break-words text-sm font-semibold text-slate-950">
                  {renderObservationValue(latest.value)}
                </div>
                <div className="mt-1 break-words text-[9px] leading-4 text-slate-500">
                  {latest.timestamp
                    ? formatDateTime(latest.timestamp)
                    : "Timestamp not supplied"}
                </div>
              </div>
            </div>
          </div>

          <details className="group overflow-hidden border-t border-slate-200 bg-white">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-3 py-2.5 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
              <span>View analytical details</span>
              <span className="shrink-0 rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] tracking-[0.08em] text-slate-500">
                <span className="group-open:hidden">Expand</span>
                <span className="hidden group-open:inline">Collapse</span>
              </span>
            </summary>

            <div className="space-y-3 border-t border-slate-200 p-3">
              <div className="grid gap-2 sm:grid-cols-3">
                <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2">
                  <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                    Temporal Span
                  </div>
                  <div className="mt-1 text-xs font-semibold text-slate-900">
                    {temporalSpan}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2">
                  <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                    Unit
                  </div>
                  <div className="mt-1 break-words text-xs font-semibold text-slate-900">
                    {unit || "Not specified"}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2">
                  <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                    Analytical Owner
                  </div>
                  <div className="mt-1 break-words text-xs font-semibold text-slate-900">
                    {owner}
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                  Canonical Observation Register
                </div>
                <div className="mt-2 grid gap-2 sm:grid-cols-2">
                  {observations.slice(0, 60).map((observation, index) => (
                    <div
                      key={`${outputKey}-materialized-observation-${index}`}
                      className="rounded-xl border border-slate-200 bg-white px-3 py-2"
                    >
                      <div className="text-[8px] font-semibold uppercase tracking-[0.1em] text-slate-400">
                        Observation {index + 1}
                      </div>
                      <div className="mt-1 text-xs font-semibold text-slate-900">
                        {observation.timestamp
                          ? formatDateTime(observation.timestamp)
                          : "Timestamp not supplied"}
                      </div>
                      <div className="mt-1 break-words text-xs text-slate-700">
                        Value · {renderObservationValue(observation.value)}
                      </div>
                    </div>
                  ))}
                </div>
                {observations.length > 60 ? (
                  <div className="mt-2 text-[10px] text-slate-500">
                    Showing the first 60 canonical observations.
                  </div>
                ) : null}
              </div>
            </div>
          </details>
        </div>
      </div>
    );
  }

  if (!institutionalStructuredOutputKey(outputKey)) return null;

  const structuredItems = Array.isArray(value)
    ? value
    : isRecord(value)
      ? Object.entries(value)
      : [];

  if (!structuredItems.length) return null;

  return (
    <div className="min-w-0">
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-slate-50/80">
        <div className="p-3">
          <div className="rounded-xl border border-slate-200 bg-white px-3 py-2.5">
            <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
              Observation
            </div>
            <div className="mt-1 text-sm font-semibold text-slate-950">
              {formatCount(structuredItems.length)} structured observations
            </div>
            <div className="mt-1 text-[10px] leading-4 text-slate-500">
              Canonical structured materialization is available.
            </div>
          </div>
        </div>

        <details className="group overflow-hidden border-t border-slate-200 bg-white">
          <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-3 py-2.5 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
            <span>View structured details</span>
            <span className="shrink-0 rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] tracking-[0.08em] text-slate-500">
              <span className="group-open:hidden">Expand</span>
              <span className="hidden group-open:inline">Collapse</span>
            </span>
          </summary>
          <div className="border-t border-slate-200 p-3">
            <div className="grid gap-2 sm:grid-cols-2">
              {structuredItems.slice(0, 60).map((item, index) => {
                if (Array.isArray(value)) {
                  const record = isRecord(item) ? item : { value: item };
                  return (
                    <div
                      key={`${outputKey}-structured-${index}`}
                      className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2"
                    >
                      <div className="text-[8px] font-semibold uppercase tracking-[0.1em] text-slate-400">
                        Observation {index + 1}
                      </div>
                      <div className="mt-2 grid gap-1.5">
                        {Object.entries(record).slice(0, 8).map(([field, fieldValue]) => (
                          <div key={field} className="grid gap-1 sm:grid-cols-[96px_1fr]">
                            <div className="text-[8px] font-semibold uppercase tracking-[0.08em] text-slate-400">
                              {labelize(field)}
                            </div>
                            <div className="break-words text-[10px] leading-4 text-slate-700">
                              {formatUnknownScalar(fieldValue)}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  );
                }

                const [field, fieldValue] = item as [string, unknown];
                return (
                  <div
                    key={`${outputKey}-structured-${field}-${index}`}
                    className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2"
                  >
                    <div className="text-[8px] font-semibold uppercase tracking-[0.1em] text-slate-400">
                      Observation {index + 1}
                    </div>
                    <div className="mt-1 text-xs font-semibold text-slate-900">
                      {labelize(field)}
                    </div>
                    <div className="mt-1 break-words text-xs text-slate-700">
                      {formatUnknownScalar(fieldValue)}
                    </div>
                  </div>
                );
              })}
            </div>
            {structuredItems.length > 60 ? (
              <div className="mt-2 text-[10px] text-slate-500">
                Showing the first 60 structured observations.
              </div>
            ) : null}
          </div>
        </details>
      </div>
    </div>
  );
}

function CILAnalyticsCard({ item }: { item: Record<string, unknown> }) {

  const state = String(item.state ?? "NOT_STATED").toUpperCase();
  const stateLabel = displayValue(state);
  const source = displayInstitutionalSystemValue(item.source ?? "DAS");
  const relevance = displayValue(item.claim_relevance ?? (Array.isArray(item.decision_dimensions) ? item.decision_dimensions.join(" · ") : "CONTEXTUAL"));
  const population = isRecord(item.population) && Object.keys(item.population).length ? item.population : null;
  const populationParts = population ? [
    population.TPS_trade_count != null ? `TPS ${formatUnknownScalar(population.TPS_trade_count)}` : null,
    population.Registry_trade_count != null ? `Registry ${formatUnknownScalar(population.Registry_trade_count)}` : null,
    population.eligible_objects != null ? `Eligible ${formatUnknownScalar(population.eligible_objects)}` : null,
  ].filter(Boolean) : [];
  const refs = [
    ["Evidence", Array.isArray(item.evidence_refs) ? item.evidence_refs.length : 0],
    ["Reasoning", Array.isArray(item.reasoning_refs) ? item.reasoning_refs.length : 0],
    ["Verification", Array.isArray(item.verification_refs) ? item.verification_refs.length : 0],
  ] as const;
  const tone = state === "COMPUTED" ? ("success" as const) : ["INSUFFICIENT", "LIMITED", "CONFLICTED"].includes(state) ? ("warning" as const) : ("neutral" as const);
  const decisionImpact = item.decision_impact ? labelize(String(item.decision_impact)) : "Contextual";
  const materiality = item.materiality ? labelize(String(item.materiality)) : "Not established";
  const interpretation = typeof item.interpretation === "string" ? compactNarrative(formatDisplayText(item.interpretation), 180) : null;
  const scope = typeof item.scope === "string" ? compactNarrative(formatDisplayText(item.scope), 120) : null;
  const basis = typeof item.calculation_basis === "string" ? compactNarrative(formatDisplayText(item.calculation_basis), 120) : null;
  const owner = source;
  const analyticalUnit = humanizeAnalyticsUnit(item.display_unit ?? item.unit);
  const isRiskSeries = institutionalSeriesKey(String(item.metric ?? item.key ?? item.title ?? ""));
  const analyticalValue = isRiskSeries
    ? null
    : analyticalValueSummary(item.value, item.unit ?? item.display_unit, item.currency);

  return (
    <article className="min-h-[280px] min-w-0 overflow-hidden rounded-[20px] border border-slate-200 bg-white">
      <div className="border-b border-slate-200 px-4 py-3">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="break-words text-sm font-semibold text-slate-950">{labelize(String(item.title ?? item.metric ?? "Analytical Output"))}</div>
            <div className="mt-1 flex flex-wrap gap-1.5 text-[9px] font-semibold uppercase tracking-[0.1em] text-slate-400"><span>{source}</span><span>·</span><span>{relevance}</span></div>
          </div>
          <Badge value={stateLabel} tone={tone} />
        </div>
      </div>
      <div className="p-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="min-w-0">
            {isRiskSeries ? (
              <CompactAnalyticsMaterializationProfile
                value={item.value}
                measurement={{
                  label: typeof item.title === "string" ? item.title : null,
                  source,
                  unit: typeof item.unit === "string" ? item.unit : null,
                  display_unit:
                    typeof item.display_unit === "string"
                      ? item.display_unit
                      : null,
                  currency: typeof item.currency === "string" ? item.currency : null,
                }}
                outputKey={String(item.metric ?? item.key ?? item.title ?? "")}
              />
            ) : (
              <>
                <div className="break-words text-xl font-semibold leading-7 tracking-tight text-slate-950">{analyticalValue}</div>
                {analyticalUnit ? <div className="mt-1 break-words text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-400">{analyticalUnit}</div> : null}
                <StructuredAnalyticalValueDetails
                  value={item.value}
                  unit={item.unit ?? item.display_unit}
                  currency={item.currency}
                  outputKey={String(item.metric ?? item.key ?? item.title ?? "")}
                />
              </>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5"><MiniTag value={`Impact · ${decisionImpact}`} tone="info" /><MiniTag value={`Materiality · ${materiality}`} tone="neutral" /></div>
        </div>
        <div className="mt-4 grid gap-2 text-[11px]">
          {populationParts.length ? <div className="flex flex-wrap items-center gap-1.5 rounded-xl bg-slate-50 px-3 py-2 text-slate-600"><span className="font-semibold text-slate-500">Population</span>{populationParts.map((part) => <span key={String(part)} className="rounded-full border border-slate-200 bg-white px-2 py-1 text-[10px] font-medium text-slate-700">{part}</span>)}</div> : null}
          {scope ? <div className="rounded-xl bg-slate-50 px-3 py-2 text-slate-600"><span className="font-semibold text-slate-500">Scope</span> · {scope}</div> : null}
          {owner ? <div className="rounded-xl bg-slate-50 px-3 py-2 text-slate-600"><span className="font-semibold text-slate-500">Owner</span> · {owner}</div> : null}
          {basis ? <div className="rounded-xl bg-slate-50 px-3 py-2 text-slate-600"><span className="font-semibold text-slate-500">Basis</span> · {basis}</div> : null}
        </div>
        <div className="mt-3 grid grid-cols-3 gap-2">{refs.map(([label, count]) => <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2"><div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">{label}</div><div className="mt-1 text-sm font-semibold text-slate-900">{count}</div></div>)}</div>
        {interpretation ? <div className="mt-3 rounded-xl border border-indigo-100 bg-indigo-50/50 px-3 py-3 text-xs leading-5 text-indigo-950"><div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-indigo-700">Interpretation</div><div className="mt-1 break-words">{interpretation}</div></div> : null}
      </div>
    </article>
  );
}


function ratioLabel(value: unknown): string {
  if (typeof value === "number" && Number.isFinite(value)) return `${(value * 100).toFixed(1)}%`;
  if (typeof value === "string" && value.trim() && Number.isFinite(Number(value))) return `${(Number(value) * 100).toFixed(1)}%`;
  return "Not supplied";
}

function readNestedValue(source: unknown, key: string): unknown {
  return isRecord(source) ? source[key] : null;
}

function readStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter((item): item is string | number => typeof item === "string" || typeof item === "number")
    .map(displayInstitutionalSystemValue)
    .filter((item) => item.trim().length > 0);
}

function CILFindingCategory({
  title,
  description,
  values,
  empty,
  tone,
}: {
  title: string;
  description: string;
  values: string[];
  empty: string;
  tone: "success" | "warning" | "info";
}) {
  const palette = {
    success: {
      shell: "border-emerald-200 bg-emerald-50/60",
      title: "text-emerald-900",
      badge: "border-emerald-200 bg-white text-emerald-800",
      item: "border-emerald-100 bg-white",
      body: "text-emerald-950",
      accent: "bg-emerald-600",
    },
    warning: {
      shell: "border-amber-200 bg-amber-50/60",
      title: "text-amber-900",
      badge: "border-amber-200 bg-white text-amber-800",
      item: "border-amber-100 bg-white",
      body: "text-amber-950",
      accent: "bg-amber-500",
    },
    info: {
      shell: "border-indigo-200 bg-indigo-50/60",
      title: "text-indigo-900",
      badge: "border-indigo-200 bg-white text-indigo-800",
      item: "border-indigo-100 bg-white",
      body: "text-indigo-950",
      accent: "bg-indigo-600",
    },
  } as const;

  const styles = palette[tone];
  const visibleValues = values.slice(0, 12);

  return (
    <details
      open
      className={`group min-w-0 overflow-hidden rounded-2xl border shadow-sm ${styles.shell}`}
    >
      <summary className="cursor-pointer list-none px-4 py-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className={`text-[10px] font-semibold uppercase tracking-[0.16em] ${styles.title}`}>
              {title}
            </div>
            <div className={`mt-1 text-xs leading-5 ${styles.body}`}>
              {description}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <span
              className={`whitespace-nowrap rounded-full border px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.1em] ${styles.badge}`}
            >
              {values.length} {values.length === 1 ? "record" : "records"}
            </span>
            <span
              aria-hidden
              className="grid h-6 w-6 place-items-center rounded-full border border-slate-200 bg-white text-xs font-semibold text-slate-500 transition-transform group-open:rotate-180"
            >
              ▾
            </span>
          </div>
        </div>
      </summary>

      <div className="border-t border-current/10 px-4 pb-4 pt-3">
        <div className="space-y-2">
        {visibleValues.length ? (
          visibleValues.map((item, index) => {
            const rendered = formatDisplayText(displayInstitutionalSystemValue(item));
            const summary = compactNarrative(rendered, 235);
            const hasMore = rendered.length > summary.length;

            return (
              <article
                key={`${title}-${index}`}
                className={`relative overflow-hidden rounded-xl border p-3 ${styles.item}`}
              >
                <div className={`absolute inset-y-0 left-0 w-1 ${styles.accent}`} />
                <div className="pl-2">
                  <div className="flex items-center justify-between gap-3">
                    <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-400">
                      {title.replace(/\s*\/\s*/g, " · ")} · {String(index + 1).padStart(2, "0")}
                    </div>
                  </div>

                  <div className={`mt-1 text-xs leading-5 ${styles.body}`}>
                    {summary}
                  </div>

                  {hasMore ? (
                    <details className="mt-2">
                      <summary className="cursor-pointer list-none text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                        View full observation
                      </summary>
                      <div className={`mt-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-5 ${styles.body}`}>
                        {rendered}
                      </div>
                    </details>
                  ) : null}
                </div>
              </article>
            );
          })
        ) : (
          <div className={`rounded-xl border border-dashed px-3 py-3 text-xs leading-5 ${styles.item} ${styles.body}`}>
            {empty}
          </div>
        )}
        </div>

        {values.length > visibleValues.length ? (
          <div className="mt-2 text-[10px] text-slate-500">
            Showing {visibleValues.length} of {values.length} records. Full materialized finding records remain available below.
          </div>
        ) : null}
      </div>
    </details>
  );
}

function CILObservedControlsPanel({
  claimType,
  values,
}: {
  claimType: string;
  values: string[];
}) {
  const isRisk = claimType === "RISK";
  const eligibleClasses = [
    "Risk Limit",
    "Limit Record",
    "Control Record",
    "Governed Control",
    "Control Evidence",
    "Policy Record",
    "Risk Policy",
  ];

  return (
    <details
      open
      className="group min-w-0 overflow-hidden rounded-2xl border border-emerald-200 bg-emerald-50/60 shadow-sm"
    >
      <summary className="cursor-pointer list-none p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-emerald-900">
              Observed Controls
            </div>
            <div className="mt-1 text-xs leading-5 text-emerald-950">
              Only explicit governed control, limit, or policy evidence is classified here. Analytical observations remain evidence and are not promoted into control status.
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <span className="whitespace-nowrap rounded-full border border-emerald-200 bg-white px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.1em] text-emerald-800">
              {values.length} {values.length === 1 ? "record" : "records"}
            </span>
            <span
              aria-hidden
              className="grid h-6 w-6 place-items-center rounded-full border border-emerald-200 bg-white text-xs font-semibold text-emerald-700 transition-transform group-open:rotate-180"
            >
              ▾
            </span>
          </div>
        </div>
      </summary>

      <div className="border-t border-emerald-200 px-4 pb-4 pt-3">
        <div className="rounded-xl border border-emerald-200 bg-white p-3">
        <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">
          Eligible control evidence classes
        </div>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {eligibleClasses.map((item) => (
            <span
              key={item}
              className="rounded-full border border-emerald-100 bg-emerald-50 px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.08em] text-emerald-800"
            >
              {item}
            </span>
          ))}
        </div>
      </div>

        <div className="mt-3 space-y-2">
          {values.length ? (
          values.slice(0, 12).map((item, index) => {
            const rendered = formatDisplayText(displayInstitutionalSystemValue(item));
            const summary = compactNarrative(rendered, 235);
            const hasMore = rendered.length > summary.length;

            return (
              <article
                key={`control-${index}`}
                className="relative overflow-hidden rounded-xl border border-emerald-100 bg-white p-3"
              >
                <div className="absolute inset-y-0 left-0 w-1 bg-emerald-600" />
                <div className="pl-2">
                  <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-400">
                    Governed control · {String(index + 1).padStart(2, "0")}
                  </div>
                  <div className="mt-1 text-xs leading-5 text-emerald-950">{summary}</div>
                  {hasMore ? (
                    <details className="mt-2">
                      <summary className="cursor-pointer list-none text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                        View full control statement
                      </summary>
                      <div className="mt-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-5 text-emerald-950">
                        {rendered}
                      </div>
                    </details>
                  ) : null}
                </div>
              </article>
            );
          })
          ) : (
            <div className="rounded-xl border border-dashed border-emerald-300 bg-white/80 px-3 py-3 text-xs leading-5 text-emerald-900">
              {isRisk
                ? "No explicit governed Risk control evidence is currently materialized. Position, margin, buying-power, balance, equity and collateral observations remain analytical evidence until a separate governed control, policy, or limit record is supplied."
                : "No explicit governed control evidence was materialized for this claim snapshot."}
            </div>
          )}
        </div>
      </div>
    </details>
  );
}

function normalizeFindingValue(value: unknown, key?: string): unknown {
  if (value == null) return value;
  if (typeof value === "string") {
    if (key && isDateTimeField(key)) return formatDateTime(value);
    if (isIsoDateTimeString(value)) return formatDateTime(value);
    return displayInstitutionalSystemValue(value);
  }
  if (Array.isArray(value)) return value.map((item) => normalizeFindingValue(item, key));
  if (isRecord(value)) {
    return Object.fromEntries(
      Object.entries(value).map(([childKey, childValue]) => [
        childKey,
        normalizeFindingValue(childValue, childKey),
      ]),
    );
  }
  return value;
}

function cleanFindingRecordForDisplay(record: Record<string, unknown>): Record<string, unknown> {
  return normalizeFindingValue(record) as Record<string, unknown>;
}

function cleanRelationshipForDisplay(edge: Record<string, unknown>): Record<string, unknown> {
  return normalizeFindingValue(edge) as Record<string, unknown>;
}

function ClaimFindingsIntelligence({ value }: { value: Record<string, unknown> | null }) {
  if (!value) return null;

  const records = Array.isArray(value.finding_records)
    ? value.finding_records
        .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
        .map(cleanFindingRecordForDisplay)
    : [];

  const tags = (key: string) =>
    Array.isArray(value[key])
      ? (value[key] as unknown[])
          .filter((item): item is string | number => typeof item === "string" || typeof item === "number")
          .map(String)
      : [];

  const claimType = String(value.claim_type ?? "").toUpperCase();
  const isRisk = claimType === "RISK";

  const keyFindings = tags("key_findings");
  const strengths = tags("strengths");
  const weaknesses = tags("weaknesses");
  const observedRisks = tags("observed_risks");
  const observedControls = tags("observed_controls");
  const revalidationImpact = tags("revalidation_impact");

  const evidencePosture = isRecord(value.evidence_posture) ? value.evidence_posture : {};
  const verificationPosture = isRecord(value.verification_posture) ? value.verification_posture : {};

  return (
    <div className="mt-5 space-y-5">
      <details open className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
        <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">
              Claim Intelligence · Institutional Synthesis
            </div>
            <div className="mt-1 text-sm leading-6 text-slate-700">
              Bounded claim-level synthesis over the canonical evidence, analytical, reasoning and verification state.
            </div>
          </div>
          <Badge value={`SYSTEM ${UI_SYSTEM_VERSION}`} tone="info" />
        </summary>

        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <DefinitionBlock label="Institutional Question" value={String(value.institutional_question ?? "Not stated")} />
          <DefinitionBlock label="Purpose" value={String(value.purpose ?? "Not stated")} />
          <DefinitionBlock label="Decision Context" value={String(value.decision_context ?? "Not stated")} />
          <DefinitionBlock label="Claim Scope" value={String(value.scope_summary ?? "Claim-defined scope")} />
        </div>

        {value.intelligence_summary || value.claim_intelligence_summary || value.summary ? (
          <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4">
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
              Institutional synthesis
            </div>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-white p-3">
                <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Claim</div>
                <div className="mt-1 break-words text-sm font-semibold leading-6 text-slate-950">
                  {institutionalNarrativeValue(value.claim_name ?? "Institutional claim")}
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-3">
                <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Institutional Question</div>
                <div className="mt-1 break-words text-sm leading-6 text-slate-900">
                  {institutionalNarrativeValue(value.institutional_question)}
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-3">
                <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Decision Context</div>
                <div className="mt-1 break-words text-sm leading-6 text-slate-900">
                  {institutionalNarrativeValue(value.decision_context ?? value.decision_supported)}
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-3">
                <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Purpose</div>
                <div className="mt-1 break-words text-sm leading-6 text-slate-900">
                  {institutionalNarrativeValue(value.purpose)}
                </div>
              </div>
            </div>
            <details className="mt-3 overflow-hidden rounded-xl border border-slate-200 bg-white">
              <summary className="cursor-pointer list-none px-3 py-2.5 text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">
                Canonical narrative · expand
              </summary>
              <div className="border-t border-slate-200 px-3 py-3 text-xs leading-6 text-slate-700">
                {institutionalNarrativeValue(value.intelligence_summary ?? value.claim_intelligence_summary ?? value.summary)}
              </div>
            </details>
          </div>
        ) : null}
      </details>

      <div className="grid min-w-0 gap-3 md:grid-cols-4">
        <Metric label="Material Findings" value={formatValue(Number(value.material_finding_count ?? 0))} />
        <Metric label="Finding Records" value={formatValue(records.length)} />
        <Metric label="TVS State" value={displayValue(verificationPosture.state ?? "Not established")} />
        <Metric
          label="Evidence Coverage"
          value={
            evidencePosture.required_coverage == null
              ? "Not supplied"
              : `${(Number(evidencePosture.required_coverage) * 100).toFixed(1)}%`
          }
        />
      </div>

      <section className="rounded-2xl border border-slate-300 bg-slate-50/70 p-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
              Institutional Findings Register
            </div>
            <div className="mt-1 max-w-4xl text-sm leading-6 text-slate-700">
              Six governed categories separate claim observations, supportive evidence, limitations, risk signals, explicit controls and revalidation dependencies. Full statements remain accessible without forcing long raw payloads into the primary reading surface.
            </div>
          </div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
            {records.length} detailed records
          </div>
        </div>

        <div className="mt-4 grid min-w-0 gap-4 md:grid-cols-2 xl:grid-cols-3">
          <CILFindingCategory
            title="Key Findings"
            description="Material observations that directly affect what the claim currently establishes."
            values={keyFindings}
            empty="No key findings were materialized."
            tone="info"
          />

          <CILFindingCategory
            title="Strengths"
            description="Positive evidence or analytical states that support reliance within the defined claim scope."
            values={strengths}
            empty="No positive claim signal was materialized."
            tone="success"
          />

          <CILFindingCategory
            title="Weaknesses / Limitations"
            description="Coverage, evidence, reconciliation or methodological constraints that bound interpretation."
            values={weaknesses}
            empty="No claim-level weakness was materialized."
            tone="warning"
          />

          <CILFindingCategory
            title="Observed Risks"
            description="Risk signals supported by the materialized evidence and analytics; these are not breach conclusions without explicit limits."
            values={observedRisks}
            empty="No observed risk signal was materialized."
            tone="warning"
          />

          <CILObservedControlsPanel
            claimType={claimType}
            values={observedControls}
          />

          <CILFindingCategory
            title="Revalidation Impact"
            description="Material changes or dependencies that would require the claim state to be reassessed."
            values={revalidationImpact}
            empty="No revalidation impact was materialized."
            tone="info"
          />
        </div>
      </section>

      <details className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 border-b border-slate-300 bg-slate-100 px-4 py-3 text-sm font-semibold text-slate-950">
          <span>Materialized Finding Records</span>
          <span className="shrink-0 whitespace-nowrap rounded-full border border-slate-300 bg-white px-2 py-1 text-[10px] text-slate-600">
            {records.length}
          </span>
        </summary>

        {records.length ? (
          <div className="divide-y divide-slate-200">
            {records.slice(0, 60).map((record, index) => (
              <FindingRecordCard
                key={`${String(record.finding_type ?? "finding")}-${index}`}
                record={record}
                index={index}
              />
            ))}
          </div>
        ) : (
          <div className="px-4 py-5 text-sm text-slate-600">
            No structured finding records are currently materialized.
          </div>
        )}
      </details>

      <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-xs leading-5 text-slate-600">
        Claim Intelligence may identify material signals, limitations and revalidation implications. It does not decide intent, misconduct, fraud, adjudication or investigation outcomes.
      </div>
    </div>
  );
}

type SerializedObservation = { timestamp: string; value: unknown };

function readSerializedObservationPairs(value: string): SerializedObservation[] {
  const matches = Array.from(
    value.matchAll(
      /(?:timestamp|Timestamp)\s*[:=]\s*["']?([0-9]{4}-[0-9]{2}-[0-9]{2}(?:T|\s+)[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})?(?:\s+(?:GMT[+-]\d{1,2}|EAT))?)["']?[\s,;·\-]+(?:value|Value)\s*[:=]\s*["']?(-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)["']?/g,
    ),
  );
  return matches.map((match) => ({
    timestamp: match[1],
    value: Number(match[2]),
  }));
}

function formatSerializedObjectFragments(value: string): string | null {
  const fragments = Array.from(value.matchAll(/\{([^{}]+)\}/g))
    .map((match) => match[1].trim())
    .filter(Boolean);

  if (!fragments.length) return null;

  const formatted = fragments.map((body) => {
    const fields = Array.from(
      body.matchAll(
        /(?:^|,\s*)["']?([A-Za-z0-9_. -]+)["']?\s*:\s*(?:(['"])(.*?)\2|([^,}]+))/g,
      ),
    );

    if (fields.length < 1) return null;

    return fields
      .map((match) => {
        const key = labelize(match[1].trim());
        const rawValue = (match[3] ?? match[4] ?? "").trim();
        return `${key}: ${formatDisplayText(rawValue)}`;
      })
      .join(" · ");
  }).filter((item): item is string => Boolean(item));

  return formatted.length ? formatted.join(" · ") : null;
}

function AccountContextCompactCard({ value }: { value: unknown }): ReactNode {
  const inventory = readAccountContextInventory(value);

  if (!inventory) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-slate-50 px-3 py-3">
        <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-400">
          Account Context
        </div>
        <div className="mt-1 text-sm font-semibold text-slate-950">
          Structured account context is available
        </div>
        <div className="mt-1 text-xs leading-5 text-slate-600">
          Open the account environment detail to inspect the canonical fields.
        </div>
      </div>
    );
  }

  return (
    <div className="min-w-0">
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-slate-50/80">
        <div className="space-y-2 p-3">
          <div className="rounded-xl border border-slate-200 bg-white px-3 py-2.5">
            <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
              Account Inventory
            </div>
            <div className="mt-1 text-sm font-semibold text-slate-950">
              {formatCount(inventory.accounts.length)} observed accounts
            </div>
            <div className="mt-1 text-[10px] leading-4 text-slate-500">
              Explicit account and operating-environment context only.
            </div>
          </div>

          <div className="grid gap-2 sm:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white px-3 py-2">
              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                Providers
              </div>
              <div className="mt-1 text-sm font-semibold text-slate-950">
                {formatCount(inventory.providers.length)}
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white px-3 py-2">
              <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                Evidence Objects
              </div>
              <div className="mt-1 text-sm font-semibold text-slate-950">
                {formatCount(inventory.total_registered_evidence)}
              </div>
            </div>
          </div>
        </div>

        <details className="group overflow-hidden border-t border-slate-200 bg-white">
          <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-3 py-2.5 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
            <span>Inspect account environment</span>
            <span className="shrink-0 rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] tracking-[0.08em] text-slate-500">
              <span className="group-open:hidden">Expand</span>
              <span className="hidden group-open:inline">Collapse</span>
            </span>
          </summary>

          <div className="space-y-3 border-t border-slate-200 p-3">
            {inventory.accounts.length ? (
              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="min-w-[720px] w-full divide-y divide-slate-200">
                  <thead className="bg-slate-50">
                    <tr>
                      {["Account", "Environment", "Operating State", "Provider", "Platform / Server", "Currency"].map((header) => (
                        <th
                          key={header}
                          className="px-3 py-2 text-left text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-500"
                        >
                          {header}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {inventory.accounts.slice(0, 60).map((row, index) => (
                      <tr key={`${row.accountId ?? row.accountName ?? "account"}-${index}`}>
                        <td className="px-3 py-2 align-top">
                          <div className="text-[10px] font-semibold text-slate-950">
                            {row.accountNameValues.length ? row.accountNameValues.join(" · ") : row.accountName ?? "Account name not supplied"}
                          </div>
                          <div className="mt-0.5 font-mono text-[9px] text-slate-500">
                            {row.accountId ?? "Account ID not supplied"}
                          </div>
                        </td>
                        <td className="px-3 py-2 align-top text-[10px] text-slate-700">
                          {row.environment ?? "Not supplied"}
                        </td>
                        <td className="px-3 py-2 align-top text-[10px] text-slate-700">
                          {row.operatingState ?? "Not supplied"}
                        </td>
                        <td className="px-3 py-2 align-top text-[10px] text-slate-700">
                          {row.providerName ?? "Not supplied"}
                        </td>
                        <td className="px-3 py-2 align-top text-[10px] text-slate-700">
                          <div>{row.providerPlatform ?? "Not supplied"}</div>
                          <div className="mt-0.5 text-[9px] text-slate-500">
                            {row.brokerServer ?? "Server not supplied"}
                          </div>
                        </td>
                        <td className="px-3 py-2 align-top text-[10px] font-semibold text-slate-700">
                          {row.accountCurrencyValues.length ? row.accountCurrencyValues.join(" · ") : "Not supplied"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-3 text-xs leading-5 text-amber-900">
                No explicit account environment rows are available in the materialized account context.
              </div>
            )}

            <div className="grid gap-2 sm:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2">
                <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                  Claim Evidence Types
                </div>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {inventory.evidence_types.slice(0, 18).map((row) => (
                    <span
                      key={row.evidence_type}
                      className="rounded-full border border-slate-200 bg-white px-2 py-1 text-[8px] font-semibold uppercase tracking-[0.08em] text-slate-600"
                    >
                      {labelize(row.evidence_type)} · {formatCount(row.count)}
                    </span>
                  ))}
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2">
                <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                  Provider Register
                </div>
                <div className="mt-1 space-y-1.5">
                  {inventory.providers.slice(0, 12).map((provider) => (
                    <div
                      key={provider.provider}
                      className="flex items-center justify-between gap-2 text-[9px] text-slate-700"
                    >
                      <span className="min-w-0 truncate font-medium">
                        {provider.provider}
                      </span>
                      <span className="shrink-0 font-semibold tabular-nums">
                        {formatCount(provider.evidence_count)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </details>
      </div>
    </div>
  );
}

function compactDASOutputSummary(key: string, value: unknown, measurement: DASMeasurementDescriptor | null): string {
  const normalized = normalizeOutputKey(key);
  if (normalized === "account_context" && isRecord(value)) {
    const accounts = Array.isArray(value.accounts) ? value.accounts.length : 0;
    const providers = Array.isArray(value.providers) ? value.providers.length : 0;
    const evidenceTypes = Array.isArray(value.evidence_types) ? value.evidence_types.length : 0;
    const registered = Number(value.total_registered_evidence);
    const parts = [
      accounts ? `${formatCount(accounts)} accounts` : null,
      providers ? `${formatCount(providers)} providers` : null,
      evidenceTypes ? `${formatCount(evidenceTypes)} evidence types` : null,
      Number.isFinite(registered) ? `${formatCount(registered)} registered evidence` : null,
    ].filter(Boolean);
    return parts.length ? parts.join(" · ") : "Account context materialized without inventory totals";
  }
  if (normalized === "accounts" && Array.isArray(value)) {
    const ids = value.map((item) => formatUnknownScalar(item)).filter(Boolean);
    if (!ids.length) return "No explicit accounts";
    return ids.length <= 4 ? `${formatCount(ids.length)} accounts · ${ids.join(" · ")}` : `${formatCount(ids.length)} accounts · ${ids.slice(0, 4).join(" · ")} · +${formatCount(ids.length - 4)} more`;
  }
  if (normalized === "account_operating_state") {
    const rows = readAnalyticalObservationRows(value);
    if (rows.length) return `${formatCount(rows.length)} explicit account operating-state observations`;
  }
  return analyticalValueSummary(value, measurement?.unit, measurement?.currency);
}



type InterpretationSection = {
  label: string;
  value: string;
  emphasis?: "neutral" | "info" | "warning";
};

function parseInstitutionalInterpretation(text: string): {
  lead: string;
  sections: InterpretationSection[];
} {
  const normalized = text.replace(/\s+/g, " ").trim();
  if (!normalized) {
    return {
      lead: "Analytics interpretation was not supplied by the canonical snapshot.",
      sections: [],
    };
  }

  const decisionMarker = "for the decision:";
  const stateMarker = "The current materialized state";
  const limitationMarker = "limitations affect";
  const relianceMarker = "Reliance posture is";
  const boundaryMarker = "This is bounded claim-level interpretation.";

  const decisionIndex = normalized.indexOf(decisionMarker);
  const stateIndex = normalized.indexOf(stateMarker);
  const limitationIndex = normalized.indexOf(limitationMarker);
  const relianceIndex = normalized.indexOf(relianceMarker);
  const boundaryIndex = normalized.indexOf(boundaryMarker);

  const firstMarker = [decisionIndex, stateIndex, limitationIndex, relianceIndex, boundaryIndex]
    .filter((index) => index >= 0)
    .sort((a, b) => a - b)[0];

  const lead = (firstMarker == null ? normalized : normalized.slice(0, firstMarker)).trim();
  const sections: InterpretationSection[] = [];

  const clean = (value: string): string =>
    value.trim().replace(/^[.:\s]+|[.;\s]+$/g, "");

  const add = (
    label: string,
    value: string,
    emphasis: InterpretationSection["emphasis"] = "neutral",
  ) => {
    const cleaned = clean(value);
    if (cleaned) sections.push({ label, value: cleaned, emphasis });
  };

  if (decisionIndex >= 0) {
    const end = [stateIndex, limitationIndex, relianceIndex, boundaryIndex]
      .filter((index) => index > decisionIndex)
      .sort((a, b) => a - b)[0] ?? normalized.length;
    add("Decision context", normalized.slice(decisionIndex + decisionMarker.length, end), "info");
  }

  if (stateIndex >= 0) {
    const end = [limitationIndex, relianceIndex, boundaryIndex]
      .filter((index) => index > stateIndex)
      .sort((a, b) => a - b)[0] ?? normalized.length;
    add("Current materialized support", normalized.slice(stateIndex, end));
  }

  if (limitationIndex >= 0) {
    const end = [relianceIndex, boundaryIndex]
      .filter((index) => index > limitationIndex)
      .sort((a, b) => a - b)[0] ?? normalized.length;
    add("Limitations", normalized.slice(limitationIndex, end), "warning");
  }

  if (relianceIndex >= 0) {
    const end = boundaryIndex > relianceIndex ? boundaryIndex : normalized.length;
    add("Reliance posture", normalized.slice(relianceIndex + relianceMarker.length, end), "info");
  }

  if (boundaryIndex >= 0) {
    add("Interpretation boundary", normalized.slice(boundaryIndex), "warning");
  }

  // Backend wording is canonical and may evolve. If none of the structured
  // markers matched, retain the complete interpretation as a single readable
  // section rather than hiding any part of the canonical text.
  if (!sections.length) {
    add("Canonical interpretation", normalized);
  }

  return { lead, sections };
}

function interpretationToneClasses(
  emphasis: InterpretationSection["emphasis"],
): string {
  if (emphasis === "warning") {
    return "border-amber-200 bg-amber-50 text-amber-950";
  }
  if (emphasis === "info") {
    return "border-indigo-200 bg-indigo-50 text-indigo-950";
  }
  return "border-slate-200 bg-slate-50 text-slate-800";
}

function InstitutionalInterpretationPanel({
  interpretation,
}: {
  interpretation: string;
}) {
  const parsed = parseInstitutionalInterpretation(interpretation);

  return (
    <section className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 max-w-5xl">
          <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">
            Institutional interpretation
          </div>
          <div className="mt-2 text-sm font-medium leading-6 text-slate-950">
            Canonical interpretation of what the current analytical state can support for this exact claim version.
          </div>
        </div>
        <span className="shrink-0 rounded-full border border-slate-300 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-600">
          CANONICAL ANALYTICS
        </span>
      </div>

      <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-4">
        <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
          Claim interpretation
        </div>
        <p className="mt-2 text-sm leading-6 text-slate-800 break-words">
          {parsed.lead}
        </p>
      </div>

      {parsed.sections.length ? (
        <div className="mt-4 grid gap-3 md:grid-cols-2">
          {parsed.sections.map((section, index) => (
            <div
              key={`${section.label}-${index}`}
              className={`rounded-2xl border p-4 ${interpretationToneClasses(section.emphasis)}`}
            >
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] opacity-70">
                {section.label}
              </div>
              <p className="mt-2 text-sm leading-6 break-words">
                {section.value}
              </p>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}

function ClaimAnalyticsIntelligence({
  value,
  evidence,
}: {
  value: Record<string, unknown> | null;
  evidence?: Record<string, unknown>;
}) {
  if (!value) return null;

  const families = Array.isArray(value.analytics_families)
    ? value.analytics_families.map(displayInstitutionalSystemValue)
    : [];
  const higherOrderRelationships = Array.isArray(value.elite_relationships)
    ? value.elite_relationships.map(displayInstitutionalSystemValue)
    : [];
  const population = isRecord(value.population_context)
    ? value.population_context
    : {};
  const applicable = Number(value.applicable_output_count ?? 0);
  const computedCoverage =
    value.applicable_output_coverage_ratio == null
      ? null
      : Number(value.applicable_output_coverage_ratio);

  const domainOutputs = isRecord(value.domain_outputs)
    ? value.domain_outputs
    : {};
  const domainOutputStates = isRecord(value.domain_output_states)
    ? value.domain_output_states
    : {};
  const domainOutputMetadata = isRecord(value.domain_output_metadata)
    ? value.domain_output_metadata
    : {};

  const outputRows = Object.entries(domainOutputs)
    .filter(([key]) => key !== "account_operating_state")
    .slice(0, 24)
    .map(([key, outputValue]) => {
      const rawState = domainOutputStates[key];
      const state = typeof rawState === "string" && rawState.trim()
        ? rawState.trim().toUpperCase()
        : "STATE NOT MATERIALIZED";
      const metadata = isRecord(domainOutputMetadata[key])
        ? domainOutputMetadata[key]
        : {};
      return {
        key,
        value: outputValue,
        state,
        label: displayValue(
          String(metadata.label ?? labelize(key)),
        ),
        source: displayValue(
          String(metadata.source ?? "DAS"),
        ),
        unit: displayValue(
          String(metadata.display_unit ?? metadata.unit ?? "STATE"),
        ),
      };
    });

  const tradeObjects = Number(
    (evidence?.evidence_type_counts as Record<string, unknown> | undefined)?.TRADE ??
      (evidence?.evidence_type_counts as Record<string, unknown> | undefined)?.trade ??
      0,
  );
  const executionObjects = Number(
    (evidence?.evidence_type_counts as Record<string, unknown> | undefined)?.EXECUTION ??
      (evidence?.evidence_type_counts as Record<string, unknown> | undefined)?.execution ??
      0,
  );

  return (
    <div className="mb-5 space-y-5">
      <div className="rounded-3xl border border-indigo-200 bg-indigo-50 p-6 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-4xl">
            <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-indigo-900">Decision Coverage &amp; Analytical Posture</div>
            <h3 className="mt-2 text-2xl font-semibold tracking-tight text-indigo-950">What the current analytical state can support</h3>
            <p className="mt-2 text-sm leading-6 text-indigo-950">
              Analytics remain calculation-owned by TPS and DAS. This layer describes applicability, population, coverage and limitations for the exact claim version; it does not create a new metric or verification result.
            </p>
          </div>
          <Badge value={String(value.claim_type ?? "CLAIM")} tone="info" />
        </div>

        <div className="mt-5 grid gap-3 md:grid-cols-3 xl:grid-cols-5">
          <Metric label="Applicable Outputs" value={formatValue(applicable)} detail="Outputs declared applicable to this claim profile." />
          <Metric label="Applicable Coverage" value={computedCoverage == null ? "Not supplied" : `${(computedCoverage * 100).toFixed(1)}%`} detail="Computed coverage across applicable outputs." />
          <Metric label="Computed" value={formatValue(readV2Number(value, "domain_output_count"))} detail="Canonical DAS outputs in COMPUTED state." />
          <Metric label="Insufficient" value={formatValue(readV2Number(value, "domain_insufficient_count"))} detail="Outputs requiring additional evidence or inputs." />
          <Metric label="Unknown / Unresolved" value={formatValue(readV2Number(value, "domain_unknown_count"))} detail="Outputs without a canonical resolved state." />
        </div>
      </div>

      <InstitutionalInterpretationPanel
        interpretation={displayInstitutionalSystemValue(
          value.interpretation ??
            "Analytics interpretation was not supplied by the canonical snapshot.",
        )}
      />

      <div className="mt-5 grid gap-4 md:grid-cols-2">
          <section className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
            <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">Analytical families</div>
            <div className="mt-3 flex flex-wrap gap-2">
              {families.length ? families.map((item) => <MiniTag key={item} value={item} tone="info" />) : <span className="text-sm text-slate-500">No claim-specific analytical families were exposed.</span>}
            </div>
          </section>
          <section className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
            <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">Decision-relevant relationships</div>
            <div className="mt-3 flex flex-wrap gap-2">
              {higherOrderRelationships.length ? higherOrderRelationships.slice(0, 18).map((item, index) => <MiniTag key={`${item}-${index}`} value={item} tone="neutral" />) : <span className="text-sm text-slate-500">No higher-order analytical relationships were exposed.</span>}
            </div>
          </section>
      </div>

      <details className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Analytical output coverage</div>
            <div className="mt-1 text-sm font-semibold text-slate-950">Exact output states and measurement context</div>
          </div>
          <span className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-600">{outputRows.length} outputs</span>
        </summary>
        <div className="border-t border-slate-200 p-5">
          {outputRows.length ? (
            <div className="overflow-x-auto rounded-2xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200">
                <thead className="bg-slate-50">
                  <tr>
                    <th className="px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Output</th>
                    <th className="px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">State</th>
                    <th className="px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Value</th>
                    <th className="px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Owner</th>
                    <th className="px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Unit</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {outputRows.map((row) => (
                    <tr key={row.key}>
                      <td className="px-4 py-3 text-sm font-semibold text-slate-900">{row.label}</td>
                      <td className="px-4 py-3">
                        <Badge value={row.state} tone={row.state === "COMPUTED" ? "success" : row.state === "INSUFFICIENT" ? "warning" : "neutral"} />
                      </td>
                      <td className="px-4 py-3 text-sm text-slate-700">{row.value == null ? "Not supplied" : analyticalValueSummary(row.value, row.unit, null)}</td>
                      <td className="px-4 py-3 text-xs font-semibold uppercase tracking-[0.1em] text-slate-500">{row.source}</td>
                      <td className="px-4 py-3 text-xs text-slate-500">{row.unit}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">No structured DAS output coverage was exposed by the canonical snapshot.</div>
          )}
        </div>
      </details>

      <div className="grid gap-3 md:grid-cols-4">
        <SummaryMetric label="Registry Trade Objects" value={formatValue(tradeObjects)} detail="Observed Registry population; may exceed analytical population." />
        <SummaryMetric label="TPS Trade Population" value={population.tps_trade_count == null ? "Not supplied" : formatValue(Number(population.tps_trade_count))} detail="TPS performance-calculation population." />
        <SummaryMetric label="Registry Execution Objects" value={formatValue(executionObjects)} detail="Observed execution population before analytical eligibility." />
        <SummaryMetric label="Population Context" value={Object.keys(population).length ? formatValue(Object.keys(population).length) : "Not supplied"} detail="Canonical population-context fields supplied by the analytics state." />
      </div>
    </div>
  );
}

function PublicTrustIntelligence({
  value,
  claimIntelligence,
}: {
  value: Record<string, unknown> | null;
  claimIntelligence?: Record<string, unknown> | null;
}) {
  if (!value) return null;

  const permitted = Array.isArray(value.permitted_fields)
    ? value.permitted_fields.map(displayInstitutionalSystemValue)
    : [];
  const reasons = Array.isArray(value.disclosure_reasons)
    ? value.disclosure_reasons.map(displayInstitutionalSystemValue)
    : [];
  const blocked = Array.isArray(value.blocked_fields)
    ? value.blocked_fields.map(displayInstitutionalSystemValue)
    : [];
  const triggers = Array.isArray(value.revalidation_triggers)
    ? value.revalidation_triggers.map(displayInstitutionalSystemValue)
    : [];
  const basis = Array.isArray(value.publication_basis)
    ? value.publication_basis.map(displayInstitutionalSystemValue)
    : [];

  const temporal =
    claimIntelligence && isRecord(claimIntelligence.temporal_posture)
      ? claimIntelligence.temporal_posture
      : {};
  const publicPosture =
    claimIntelligence && isRecord(claimIntelligence.public_trust_posture)
      ? claimIntelligence.public_trust_posture
      : {};

  const currentness = String(
    value.currentness ?? temporal.current_state ?? "NOT_ESTABLISHED",
  );
  const lifecycle = String(
    value.lifecycle ?? publicPosture.lifecycle ?? "NOT_ESTABLISHED",
  );
  const visibility = String(
    value.visibility ?? publicPosture.visibility ?? "NOT_ESTABLISHED",
  );

  return (
    <div className="mt-5 space-y-4">
      <div className="rounded-[24px] border border-emerald-200 bg-emerald-50/70 p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-3xl">
            <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-emerald-900">
              Public Trust · Disclosure Posture
            </div>
            <div className="mt-2 text-sm leading-6 text-emerald-950">
              Public exposure is constrained by lifecycle, visibility, disclosure class, verification state and the canonical public-field contract.
            </div>
          </div>
          <Badge
            value={labelize(String(value.materialization_status ?? "POLICY_MATERIALIZED"))}
            tone={value.disclosure_eligible === true ? "success" : "warning"}
          />
        </div>

        <div className="mt-5 grid gap-3 md:grid-cols-4">
          {[
            ["Disclosure", value.disclosure_eligible === true ? "ELIGIBLE" : "RESTRICTED"],
            ["Currentness", currentness],
            ["Lifecycle", lifecycle],
            ["Visibility", visibility],
          ].map(([label, item]) => (
            <div
              key={label}
              className="min-w-0 rounded-2xl border border-emerald-200 bg-white p-4"
            >
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                {label}
              </div>
              <div className="mt-2 break-words text-base font-semibold leading-6 text-slate-950">
                {compactInstitutionalToken(item)}
              </div>
            </div>
          ))}
        </div>

        {value.posture_summary ? (
          <div className="mt-4 rounded-2xl border border-emerald-200 bg-white p-4 text-sm leading-6 text-slate-700">
            {displayInstitutionalSystemValue(value.posture_summary)}
          </div>
        ) : null}
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <TagPanel
          title="Permitted Disclosure Fields"
          values={permitted}
          empty="No claim-specific public fields were declared."
        />
        <TagPanel
          title="Disclosure Blockers"
          values={reasons}
          empty="No explicit disclosure constraint was materialized."
        />
        <TagPanel
          title="Blocked Private Fields"
          values={blocked}
          empty="No additional private-field boundary was materialized."
        />
        <TagPanel
          title="Revalidation Triggers"
          values={triggers}
          empty="No claim-specific public-disclosure revalidation trigger was materialized."
        />
      </div>

      <PublicDisclosurePanel value={value} />
      <RevalidationPanel value={value} />

      <div className="grid gap-4 md:grid-cols-2">
        <TagPanel
          title="Blocking Conditions"
          values={
            Array.isArray(value.blocking_conditions)
              ? value.blocking_conditions.map(displayInstitutionalSystemValue)
              : []
          }
          empty="No blocking condition was materialized."
        />
        <TagPanel
          title="Verification Limitations"
          values={
            Array.isArray(value.verification_limitations)
              ? value.verification_limitations.map(displayInstitutionalSystemValue)
              : []
          }
          empty="No verification limitation was materialized."
        />
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-2xl border border-slate-300 bg-white p-4 shadow-sm">
          <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
            Publication basis
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            {basis.length ? (
              basis.map((item, index) => (
                <MiniTag
                  key={`${item}-${index}`}
                  value={compactInstitutionalToken(item)}
                  tone="info"
                />
              ))
            ) : (
              <span className="text-sm text-slate-600">
                No publication basis was supplied.
              </span>
            )}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-300 bg-white p-4 shadow-sm">
          <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
            Claim-type public contract
          </div>
          <div className="mt-3 grid gap-2 text-sm">
            {(
              [
                ["Claim type", value.claim_type ?? "CLAIM"],
                ["Profile", value.profile_version ?? "2.0"],
                ["Disclosure", value.disclosure_class ?? "NOT_DEFINED"],
                ["Reliance", value.reliance_class ?? "NOT_DEFINED"],
                ["Portability", value.portability ?? "NOT_DEFINED"],
              ] as Array<[string, unknown]>
            ).map(([label, item]) => (
              <div
                key={label}
                className="flex flex-wrap items-baseline justify-between gap-3 rounded-xl bg-slate-50 px-3 py-2"
              >
                <span className="text-xs font-semibold uppercase tracking-[0.1em] text-slate-500">
                  {label}
                </span>
                <span className="max-w-[70%] break-words text-right font-medium text-slate-800">
                  {compactInstitutionalToken(item)}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}


function MaterializedRecordSection({
  title,
  value,
  fallbackStatus,
}: {
  title: string;
  value: Record<string, unknown> | null;
  fallbackStatus?: string;
}) {
  if (!value) {
    return (
      <UnavailableNotice
        title={`${title} state not exposed`}
        detail="The current canonical snapshot response does not expose this downstream domain. No browser-side state is inferred."
      />
    );
  }

  const status =
    typeof value.materialization_status === "string"
      ? value.materialization_status.trim().toUpperCase()
      : null;

  const reason =
    typeof value.reason === "string" && value.reason.trim()
      ? value.reason.trim()
      : null;

  if (
    status === "NOT_MATERIALIZED" ||
    status === "DOMAIN_NOT_MATERIALIZED" ||
    status === "DATA_NOT_SUPPLIED"
  ) {
    return (
      <UnavailableNotice
        title={`${title} ${labelize(status).toLowerCase()}`}
        detail={
          reason ??
          (status === "DOMAIN_NOT_MATERIALIZED"
            ? "The downstream domain was not materialized for this claim snapshot."
            : status === "DATA_NOT_SUPPLIED"
              ? "The owning upstream source did not supply records for this claim snapshot."
              : "No canonical downstream output was supplied for this claim version.")
        }
      />
    );
  }

  if (
    status === "CANONICAL_CLAIM_CONTEXT" ||
    status === "CANONICAL_POLICY_CONTEXT" ||
    status === "CANONICAL_SUPPLIED"
  ) {
    const contextLabel =
      status === "CANONICAL_POLICY_CONTEXT"
        ? "CANONICAL POLICY CONTEXT"
        : status === "CANONICAL_SUPPLIED"
          ? "CANONICAL SUPPLIED"
          : "CANONICAL CLAIM CONTEXT";

    return (
      <div className="mt-4 overflow-hidden rounded-2xl border border-slate-300">
        <div className="flex items-center justify-between gap-3 border-b border-slate-300 bg-slate-100 px-4 py-3">
          <div>
            <div className="text-sm font-semibold text-slate-900">{title}</div>
            <div className="mt-1 text-xs leading-5 text-slate-600">
              This section exposes canonical context without asserting unmaterialized
              downstream records.
            </div>
          </div>
          <Badge value={contextLabel} tone="neutral" />
        </div>
        <RecordFieldList
          value={value}
          excludedKeys={["materialization_status"]}
        />
      </div>
    );
  }

  const entries = Object.entries(value).filter(
    ([key]) => !["materialization_status", "reason"].includes(key),
  );

  if (status === "MATERIALIZED_EMPTY") {
    return (
      <div className="mt-4 rounded-2xl border border-slate-300 bg-slate-100 p-5">
        <div className="flex items-center justify-between gap-3">
          <div>
            <div className="text-sm font-semibold text-slate-950">{title}</div>
            <div className="mt-1 text-xs leading-5 text-slate-600">
              The downstream domain is explicitly materialized and contains no
              records in this claim snapshot.
            </div>
          </div>
          <Badge value="MATERIALIZED · NO RECORDS" tone="neutral" />
        </div>
        {reason ? (
          <div className="mt-3 text-xs leading-5 text-slate-600">{reason}</div>
        ) : null}
      </div>
    );
  }

  if (!entries.length) {
    return (
      <div className="mt-4 rounded-2xl border border-amber-200 bg-amber-50 p-5">
        <div className="flex items-center justify-between gap-3">
          <div>
            <div className="text-sm font-semibold text-amber-950">{title}</div>
            <div className="mt-1 text-xs leading-5 text-amber-800">
              The domain contains no displayable records. This is not treated as
              a verified materialized-empty state unless the canonical status says so.
            </div>
          </div>
          <Badge
            value={status ? labelize(status) : "STATE PRESENT · STATUS NOT EXPLICIT"}
            tone={status ? "info" : "warning"}
          />
        </div>
        {reason ? (
          <div className="mt-3 text-xs leading-5 text-amber-800">{reason}</div>
        ) : null}
      </div>
    );
  }

  return (
    <div className="mt-4 overflow-hidden rounded-2xl border border-slate-300">
      <div className="flex items-center justify-between gap-3 border-b border-slate-300 bg-slate-100 px-4 py-3">
        <div>
          <div className="text-sm font-semibold text-slate-900">{title}</div>
          <div className="mt-1 text-xs leading-5 text-slate-600">
            Canonical downstream state is rendered as supplied. Missing explicit
            status is surfaced rather than inferred.
          </div>
        </div>
        <Badge
          value={
            status
              ? labelize(status)
              : fallbackStatus ?? "STATUS NOT EXPLICIT"
          }
          tone={
            status === "MATERIALIZED" || fallbackStatus
              ? "success"
              : "warning"
          }
        />
      </div>
      <RecordFieldList value={value} excludedKeys={["materialization_status", "reason"]} />
    </div>
  );
}

function RecordFieldList({
  value,
  excludedKeys = [],
}: {
  value: Record<string, unknown>;
  excludedKeys?: readonly string[];
}) {
  return (
    <div className="divide-y divide-slate-100">
      {Object.entries(value)
        .filter(([key]) => !excludedKeys.includes(key))
        .map(([key, item]) => (
          <div
            key={key}
            className="grid gap-2 px-4 py-3 md:grid-cols-[220px_1fr]"
          >
            <div className="text-xs font-semibold uppercase tracking-[0.12em] text-slate-600">
              {labelize(key)}
            </div>
            <div className="whitespace-pre-wrap break-words text-sm text-slate-700">
              {renderRecordFieldValue(key, item)}
            </div>
          </div>
        ))}
    </div>
  );
}

function renderRecordFieldValue(key: string, value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "Not available";
  }

  if (typeof value === "string") {
    return isDateTimeField(key) || isIsoDateTimeString(value)
      ? formatDateTime(value)
      : displayValue(value);
  }

  if (Array.isArray(value)) {
    if (!value.length) {
      return "None recorded";
    }
    return value.map((item) => renderUnknown(item)).join(" · ");
  }

  return renderUnknown(value);
}

function isDateTimeField(key: string): boolean {
  const normalized = key.toLowerCase();
  return (
    normalized.endsWith("_at") ||
    normalized.endsWith("_date") ||
    normalized.includes("timestamp") ||
    normalized.includes("time")
  );
}

function MaterializationMetadata({
  state,
  workspaceId,
  claimId,
  claimType,
  versionNumber,
}: {
  state: UCSClaimResponse["state"] | null;
  workspaceId: number;
  claimId: number | null;
  claimType: UCSClaimType;
  versionNumber: number;
}) {
  return (
    <div className="rounded-2xl border border-slate-300 bg-slate-100 p-4 shadow-sm">
      <div className="text-sm font-semibold text-slate-900">
        Read Contract Metadata
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <DefinitionItem
          label="Workspace"
          value={`#${workspaceId}`}
        />
        <DefinitionItem
          label="Claim"
          value={formatValue(claimId)}
        />
        <DefinitionItem
          label="Type"
          value={claimType}
        />
        <DefinitionItem
          label="System Version"
          value={UI_SYSTEM_VERSION}
        />
        <DefinitionItem
          label="State Status"
          value={state?.status ?? "DEFINED"}
        />
        <DefinitionItem
          label="Snapshot"
          value={state?.snapshot_id ?? "Not materialized"}
        />
        <DefinitionItem
          label="Stale"
          value={state?.stale ? "Yes" : "No"}
        />
        <DefinitionItem
          label="Revalidation Required"
          value={state?.revalidation_required ? "Yes" : "No"}
        />
      </div>
    </div>
  );
}

function InternalNavigation({
  workspaceId,
  claimId,
  claimType,
  versionNumber,
}: {
  workspaceId: number;
  claimId: number | null;
  claimType: UCSClaimType;
  versionNumber: number;
}) {
  if (!claimId) {
    return null;
  }

  return (
    <Panel
      title="Governed Navigation"
      description="Continue from the canonical claim record without falling back to the historical trade view."
    >
      <div className="flex flex-wrap gap-3">
        <Link
          href={`/workspace/${workspaceId}/claim-operations/evidence-review?claim_id=${claimId}&claim_type=${encodeURIComponent(
            claimType,
          )}&version_number=${versionNumber}`}
          className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
        >
          Evidence Review
        </Link>
        <Link
          href={`/workspace/${workspaceId}/claim-operations/governance?claim_id=${claimId}&claim_type=${encodeURIComponent(
            claimType,
          )}&version_number=${versionNumber}`}
          className="rounded-xl border border-indigo-300 bg-indigo-50 px-4 py-2.5 text-sm font-semibold text-indigo-900 hover:bg-indigo-100"
        >
          Governance
        </Link>
        <Link
          href={`/workspace/${workspaceId}/claim-operations/library`}
          className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-100"
        >
          Claim Library
        </Link>
        <Link
          href={`/workspace/${workspaceId}/ucs/${claimId}?claim_type=${encodeURIComponent(
            claimType,
          )}&version_number=${versionNumber}`}
          className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-100"
        >
          Refresh UCS View
        </Link>
      </div>
    </Panel>
  );
}

function Chapter({
  number,
  title,
  children,
}: {
  number: string;
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="scroll-mt-6">
      <div className="mb-3 flex items-center gap-3">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-950 text-xs font-semibold text-white">
          {number}
        </span>
        <h2 className="text-xl font-semibold tracking-tight text-slate-950">
          {title}
        </h2>
      </div>
      {children}
    </section>
  );
}

function DefinitionGrid({
  entries,
}: {
  entries: Array<[string, string]>;
}) {
  return (
    <div className="grid gap-3 md:grid-cols-2">
      {entries.map(([label, value]) => (
        <DefinitionItem
          key={label}
          label={label}
          value={value}
        />
      ))}
    </div>
  );
}

function DefinitionItem({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-2xl border border-slate-300 bg-slate-100 p-4 shadow-sm">
      <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
        {label}
      </div>
      <div className="mt-2 break-words text-sm font-semibold text-slate-900">
        {displayValue(value) || "Not available"}
      </div>
    </div>
  );
}

function AuthorityFieldCard({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="min-w-0 rounded-2xl border border-slate-300 bg-white p-4 shadow-sm">
      <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
        {label}
      </div>
      <div className="mt-2 break-words text-sm font-semibold leading-6 text-slate-950">
        {displayValue(value) || "Not available"}
      </div>
    </div>
  );
}

function DefinitionBlock({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="mt-4">
      <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
        {label}
      </div>
      <div className="mt-2 whitespace-pre-wrap rounded-2xl border border-slate-300 bg-white p-4 shadow-sm text-sm leading-7 text-slate-700">
        {displayValue(value) || "Not available"}
      </div>
    </div>
  );
}

function TagList({
  title,
  values,
}: {
  title: string;
  values: readonly string[];
}) {
  return (
    <div className="mt-5">
      <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
        {title}
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {values.length ? (
          values.map((value, index) => (
            <Badge
              key={`${value}-${index}`}
              value={displayValue(value)}
              tone="info"
            />
          ))
        ) : (
          <span className="text-sm text-slate-600">None recorded.</span>
        )}
      </div>
    </div>
  );
}

function UnavailableNotice({
  title,
  detail,
}: {
  title: string;
  detail: string;
}) {
  return (
    <div className="rounded-2xl border border-amber-200 bg-amber-50 p-5">
      <div className="font-semibold text-amber-950">{title}</div>
      <div className="mt-2 text-sm leading-6 text-amber-900">{detail}</div>
    </div>
  );
}

function LoadingState() {
  return (
    <Panel
      title="Loading canonical claim"
      description="Fetching the canonical claim record."
    >
      <div className="rounded-2xl border border-slate-300 bg-slate-100 p-6 text-sm text-slate-700 shadow-sm">
        Loading claim definition and materialized state...
      </div>
    </Panel>
  );
}

function ErrorState({
  title,
  message,
  workspaceId,
  onRetry,
}: {
  title: string;
  message: string;
  workspaceId: number;
  onRetry?: () => void;
}) {
  return (
    <Panel title={title}>
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-5">
        <div className="text-sm leading-6 text-rose-900">{message}</div>
        <div className="mt-4 flex flex-wrap gap-3">
          {onRetry ? (
            <button
              type="button"
              onClick={onRetry}
              className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white"
            >
              Retry
            </button>
          ) : null}
          <Link
            href={`/workspace/${workspaceId}/claim-operations/library`}
            className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700"
          >
            Claim Library
          </Link>
        </div>
      </div>
    </Panel>
  );
}

const CANONICAL_CLAIM_TYPES: readonly UCSClaimType[] = [
  "IDENTITY",
  "INFRASTRUCTURE",
  "FINANCIAL",
  "TRADING",
  "RISK",
  "GOVERNANCE",
  "DUE_DILIGENCE",
  "TRANSPARENCY",
  "INTEGRITY",
  "COMPLIANCE",
  "REPUTATION",
  "TRUST_INTELLIGENCE",
];

function normalizeClaimType(value: string | null): UCSClaimType | null {
  if (!value) {
    return null;
  }

  const normalized = value.trim().toUpperCase();
  return CANONICAL_CLAIM_TYPES.includes(normalized as UCSClaimType)
    ? (normalized as UCSClaimType)
    : null;
}

function parseOptionalPositiveInt(value: string | null): number | undefined {
  if (!value) {
    return undefined;
  }

  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : undefined;
}

function recomputedClaimHash(
  claim: UCSClaimResponse["claim"],
  definition: UCSClaimDefinition,
): string {
  const lifecycle = String(claim.lifecycle ?? "").toUpperCase();

  if (lifecycle === "DRAFT") {
    return "Pending verification";
  }

  return (
    claim.claim_hash ??
    definition.lineage.claim_hash ??
    "Not available"
  );
}

function formatCount(value: number): string {
  if (!Number.isFinite(value)) return "Not available";
  return Math.trunc(value).toLocaleString("en-US").replace(/,/g, "\u202f");
}

function formatGroupedNumber(value: number, maximumFractionDigits = 6): string {
  return value
    .toLocaleString("en-US", { maximumFractionDigits })
    .replace(/,/g, "\u202f");
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "Not available";
  }

  if (typeof value === "number" && !Number.isFinite(value)) {
    return "Not available";
  }

  return formatUnknownScalar(value);
}

function humanizeAnalyticsUnit(value: unknown): string {
  const unit = String(value ?? "").trim().toUpperCase();
  const labels: Record<string, string> = {
    CURRENCY: "currency",
    COUNT: "count",
    COUNT_PER_DAY: "count per day",
    RATE: "rate",
    RATIO: "ratio",
    MULTIPLE: "multiple",
    RETURN_STDDEV: "return standard deviation",
    PRICE_DELTA: "price delta",
    SCORE: "score",
    STATE: "state",
  };
  return labels[unit] ?? (unit ? displayValue(unit) : "");
}

function formatAnalyticalValue(value: unknown, unitValue: unknown, currencyValue: unknown): string {
  if (value == null || value === "") return "Not supplied";
  if (typeof value !== "number" || !Number.isFinite(value)) return formatUnknownScalar(value);
  const unit = String(unitValue ?? "").trim().toUpperCase();
  if (unit === "CURRENCY") {
    const currency = String(currencyValue ?? "").trim().toUpperCase();
    if (currency) {
      try {
        return new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 2 }).format(value);
      } catch {
        // Fall through to numeric formatting when the supplied currency code is invalid.
      }
    }
  }
  if (unit === "RATE") return `${(value * 100).toFixed(2)}%`;
  if (unit === "COUNT") return formatCount(value);
  if (unit === "RATIO" || unit === "MULTIPLE") return formatGroupedNumber(value, 2);
  return formatGroupedNumber(value, 2);
}

function isTimestampValueRecord(value: unknown): value is Record<string, unknown> {
  return isRecord(value) &&
    typeof value.timestamp === "string" &&
    (value.value !== undefined || value.y !== undefined);
}

function readAnalyticalObservationRows(value: unknown): Record<string, unknown>[] {
  const candidates = Array.isArray(value)
    ? value
    : isRecord(value)
      ? (Array.isArray(value.observations)
          ? value.observations
          : Array.isArray(value.series)
            ? value.series
            : Array.isArray(value.points)
              ? value.points
              : [])
      : [];
  return candidates.filter(isRecord);
}

function analyticalValueSummary(value: unknown, unitValue: unknown, currencyValue: unknown): string {
  if (value == null || value === "") return "Not supplied";
  if (typeof value === "number" && Number.isFinite(value)) {
    return formatAnalyticalValue(value, unitValue, currencyValue);
  }

  if (typeof value === "string") {
    const serializedRows = readSerializedObservationPairs(value);
    if (serializedRows.length >= 2) {
      const first = serializedRows[0];
      const last = serializedRows[serializedRows.length - 1];
      return `${formatCount(serializedRows.length)} observations · first ${formatDateTime(first.timestamp)} = ${formatUnknownScalar(first.value)} · latest ${formatDateTime(last.timestamp)} = ${formatUnknownScalar(last.value)}`;
    }
  }

  const rows = readAnalyticalObservationRows(value);
  if (rows.length) {
    const timestamps = rows
      .map((row) => row.timestamp)
      .filter((item): item is string => typeof item === "string" && isDateTimeLikeString(item));
    const first = rows[0];
    const last = rows[rows.length - 1];
    const firstValue = first.value ?? first.y ?? first.amount ?? first.count;
    const lastValue = last.value ?? last.y ?? last.amount ?? last.count;
    if (timestamps.length >= 2) {
      return `${formatCount(rows.length)} observations · first ${formatDateTime(timestamps[0])} = ${formatUnknownScalar(firstValue)} · latest ${formatDateTime(timestamps[timestamps.length - 1])} = ${formatUnknownScalar(lastValue)}`;
    }
    return `${formatCount(rows.length)} structured observations`;
  }

  if (Array.isArray(value)) {
    return `${formatCount(value.length)} structured value${value.length === 1 ? "" : "s"}`;
  }

  if (isRecord(value)) {
    const record = value;
    const listKeys = ["accounts", "providers", "observations", "series", "points", "items", "values"];
    const listKey = listKeys.find((key) => Array.isArray(record[key]));
    if (listKey) {
      const count = Array.isArray(record[listKey]) ? (record[listKey] as unknown[]).length : 0;
      return `${formatCount(count)} ${labelize(listKey).toLowerCase()} record${count === 1 ? "" : "s"}`;
    }
    return `${formatCount(Object.keys(record).length)} structured fields`;
  }

  return formatUnknownScalar(value);
}

function StructuredAnalyticalValueDetails({
  value,
  unit,
  currency,
  outputKey,
}: {
  value: unknown;
  unit?: unknown;
  currency?: unknown;
  outputKey?: string | null;
}) {
  const normalizedOutputKey = normalizeOutputKey(String(outputKey ?? ""));
  if (institutionalStructuredOutputKey(normalizedOutputKey)) {
    const measurement: DASMeasurementDescriptor = {
      unit: typeof unit === "string" ? unit : null,
      display_unit: typeof unit === "string" ? unit : null,
      currency: typeof currency === "string" ? currency : null,
      source: "DAS",
      label: null,
    };
    return (
      <GovernanceStructuredObservationProfile
        value={value}
        measurement={measurement}
        outputKey={normalizedOutputKey}
      />
    );
  }

  const rows = readAnalyticalObservationRows(value);
  const serializedRows = typeof value === "string" ? readSerializedObservationPairs(value) : [];

  if (serializedRows.length >= 2) {
    const preview = serializedRows.slice(0, 12);
    return (
      <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50">
        <summary className="cursor-pointer list-none px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
          Inspect {formatCount(serializedRows.length)} materialized observations
        </summary>
        <div className="max-h-64 overflow-auto border-t border-slate-200">
          {preview.map((row, index) => (
            <div key={`${row.timestamp}-${index}`} className="border-b border-slate-200 px-3 py-2 last:border-b-0">
              <div className="text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-500">{formatDateTime(row.timestamp)}</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{formatAnalyticalValue(Number(row.value), unit, currency)}</div>
            </div>
          ))}
          {serializedRows.length > preview.length ? (
            <div className="px-3 py-2 text-[10px] text-slate-500">Showing the first {formatCount(preview.length)} observations.</div>
          ) : null}
        </div>
      </details>
    );
  }
  if (rows.length) {
    const preview = rows.slice(0, 12);
    return (
      <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50">
        <summary className="cursor-pointer list-none px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
          Inspect {formatCount(rows.length)} materialized observations
        </summary>
        <div className="max-h-64 overflow-auto border-t border-slate-200">
          {preview.map((row, index) => {
            const timestamp = typeof row.timestamp === "string" ? row.timestamp : null;
            const itemValue = row.value ?? row.y ?? row.amount ?? row.count;
            return (
              <div key={`${timestamp ?? "row"}-${index}`} className="border-b border-slate-200 px-3 py-2 last:border-b-0">
                <div className="text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-500">
                  {timestamp ? formatDateTime(timestamp) : `Observation ${index + 1}`}
                </div>
                <div className="mt-1 text-xs font-semibold text-slate-900">
                  {typeof itemValue === "number" ? formatAnalyticalValue(itemValue, unit, currency) : formatUnknownScalar(itemValue)}
                </div>
              </div>
            );
          })}
          {rows.length > preview.length ? (
            <div className="px-3 py-2 text-[10px] text-slate-500">
              Showing the first {formatCount(preview.length)} observations. The canonical snapshot retains all {formatCount(rows.length)} observations.
            </div>
          ) : null}
        </div>
      </details>
    );
  }

  if (Array.isArray(value) && value.length) {
    const recordItems = value.filter(isRecord);
    const primitiveItems = value.filter((item) => !isRecord(item));

    return (
      <details className="mt-3 overflow-hidden rounded-xl border border-slate-200 bg-slate-50">
        <summary className="cursor-pointer list-none px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Structured output details</summary>
        <div className="max-h-80 overflow-auto border-t border-slate-200 p-3">
          {recordItems.length === value.length ? (
            <div className="grid gap-2 sm:grid-cols-2">
              {recordItems.slice(0, 12).map((item, index) => (
                <div key={index} className="rounded-lg border border-slate-200 bg-white p-2.5">
                  <div className="mb-2 text-[8px] font-semibold uppercase tracking-[0.1em] text-slate-400">Observation {index + 1}</div>
                  <div className="grid gap-1.5">
                    {Object.entries(item).slice(0, 8).map(([key, child]) => (
                      <div key={key} className="grid gap-1 sm:grid-cols-[110px_1fr]">
                        <div className="text-[8px] font-semibold uppercase tracking-[0.08em] text-slate-400">{labelize(key)}</div>
                        <div className="break-words text-[10px] leading-4 text-slate-700">{formatUnknownScalar(child)}</div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {primitiveItems.slice(0, 24).map((item, index) => (
                <span key={index} className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[9px] text-slate-700">{formatUnknownScalar(item)}</span>
              ))}
            </div>
          )}
          {value.length > 12 ? <div className="mt-2 px-1 text-[10px] text-slate-500">Showing the first 12 structured values. The canonical snapshot retains all {formatCount(value.length)} values.</div> : null}
        </div>
      </details>
    );
  }

  if (isRecord(value)) {
    const normalizedOutputKey = normalizeOutputKey(String(outputKey ?? ""));

    if (normalizedOutputKey === "account_context") {
      const inventory = readAccountContextInventory(value);
      if (inventory) {
        return (
          <details className="mt-3 overflow-hidden rounded-xl border border-slate-200 bg-slate-50">
            <summary className="cursor-pointer list-none px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
              Inspect account environment
            </summary>
            <div className="space-y-3 border-t border-slate-200 p-3">
              <div className="grid gap-2 sm:grid-cols-4">
                {[
                  ["Accounts", inventory.accounts.length],
                  ["Providers", inventory.providers.length],
                  ["Evidence Types", inventory.evidence_types.length],
                  ["Registered Evidence", inventory.total_registered_evidence],
                ].map(([label, count]) => (
                  <div key={String(label)} className="rounded-lg border border-slate-200 bg-white px-3 py-2">
                    <div className="text-[8px] font-semibold uppercase tracking-[0.1em] text-slate-400">{label}</div>
                    <div className="mt-1 text-sm font-semibold text-slate-900">{formatCount(Number(count))}</div>
                  </div>
                ))}
              </div>

              {inventory.accounts.length ? (
                <section className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[9px] font-semibold uppercase tracking-[0.11em] text-slate-500">Observed accounts</div>
                  <div className="mt-2 grid gap-2 sm:grid-cols-2">
                    {inventory.accounts.slice(0, 12).map((account, index) => (
                      <div key={`${account.accountId ?? account.accountName ?? "account"}-${index}`} className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="truncate text-xs font-semibold text-slate-900">{account.accountName || "Unnamed account"}</div>
                            <div className="mt-0.5 text-[10px] text-slate-500">{account.accountId || "Account ID not supplied"}</div>
                          </div>
                          {account.operatingState ? <span className="shrink-0 rounded-full border border-slate-200 bg-white px-2 py-1 text-[8px] font-semibold uppercase tracking-[0.08em] text-slate-600">{labelize(account.operatingState)}</span> : null}
                        </div>
                        <div className="mt-2 grid gap-1 text-[10px] leading-4 text-slate-600">
                          {account.providerName ? <div><span className="font-semibold text-slate-500">Provider:</span> {account.providerName}</div> : null}
                          {account.providerPlatform ? <div><span className="font-semibold text-slate-500">Platform:</span> {labelize(account.providerPlatform)}</div> : null}
                          {account.environment ? <div><span className="font-semibold text-slate-500">Environment:</span> {labelize(account.environment)}</div> : null}
                          {account.accountCurrencyValues.length ? <div><span className="font-semibold text-slate-500">Currency:</span> {account.accountCurrencyValues.join(" · ")}</div> : null}
                          {account.brokerServer ? <div><span className="font-semibold text-slate-500">Broker server:</span> {account.brokerServer}</div> : null}
                        </div>
                      </div>
                    ))}
                  </div>
                  {inventory.accounts.length > 12 ? <div className="mt-2 text-[9px] text-slate-500">Showing the first 12 accounts; the canonical snapshot retains all {formatCount(inventory.accounts.length)} observations.</div> : null}
                </section>
              ) : null}

              {inventory.providers.length ? (
                <section className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[9px] font-semibold uppercase tracking-[0.11em] text-slate-500">Provider evidence</div>
                  <div className="mt-2 grid gap-2 sm:grid-cols-2">
                    {inventory.providers.slice(0, 8).map((provider) => (
                      <div key={provider.provider} className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <div className="text-xs font-semibold text-slate-900">{provider.provider}</div>
                          <div className="text-[10px] font-semibold text-slate-600">{formatCount(provider.evidence_count)} objects</div>
                        </div>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {provider.evidence_types.slice(0, 8).map((typeRow) => (
                            <span key={`${provider.provider}-${typeRow.evidence_type}`} className="rounded-full border border-slate-200 bg-white px-2 py-1 text-[8px] font-semibold uppercase tracking-[0.08em] text-slate-600">
                              {labelize(typeRow.evidence_type)} · {formatCount(typeRow.count)}
                            </span>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              ) : null}

              {inventory.evidence_types.length ? (
                <section className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[9px] font-semibold uppercase tracking-[0.11em] text-slate-500">Claim evidence classes</div>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {inventory.evidence_types.slice(0, 18).map((typeRow) => (
                      <span key={typeRow.evidence_type} className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.08em] text-slate-600">
                        {labelize(typeRow.evidence_type)} · {formatCount(typeRow.count)}
                      </span>
                    ))}
                  </div>
                </section>
              ) : null}
            </div>
          </details>
        );
      }
    }

    const entries = Object.entries(value);
    return (
      <details className="mt-3 overflow-hidden rounded-xl border border-slate-200 bg-slate-50">
        <summary className="cursor-pointer list-none px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Inspect structured fields</summary>
        <div className="max-h-72 overflow-auto border-t border-slate-200 p-3">
          <div className="grid gap-2 sm:grid-cols-2">
            {entries.slice(0, 24).map(([key, item]) => (
              <div key={key} className="rounded-lg border border-slate-200 bg-white p-2.5">
                <div className="text-[8px] font-semibold uppercase tracking-[0.1em] text-slate-400">{labelize(key)}</div>
                {Array.isArray(item) ? (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {item.slice(0, 8).map((entry, index) => (
                      <span key={`${key}-${index}`} className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] text-slate-700">{formatUnknownScalar(entry)}</span>
                    ))}
                    {item.length > 8 ? <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] text-slate-500">+{formatCount(item.length - 8)} more</span> : null}
                  </div>
                ) : (
                  <div className="mt-1 break-words text-xs leading-5 text-slate-700">{formatUnknownScalar(item)}</div>
                )}
              </div>
            ))}
          </div>
          {entries.length > 24 ? <div className="mt-2 px-1 text-[10px] text-slate-500">Showing the first 24 structured fields.</div> : null}
        </div>
      </details>
    );
  }

  return null;
}

function formatUnknownScalar(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return "—";
    return Number.isInteger(value) ? formatCount(value) : formatGroupedNumber(value, 6);
  }
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string") {
    return isIsoDateTimeString(value) ? formatDateTime(value) : formatDisplayText(value);
  }
  if (Array.isArray(value)) return value.map(formatUnknownScalar).join(" · ");
  if (isRecord(value)) {
    return Object.entries(value)
      .slice(0, 8)
      .map(([key, item]) => {
        const rendered =
          (isDateTimeField(key) || (typeof item === "string" && isIsoDateTimeString(item)))
            ? formatDateTime(String(item))
            : formatUnknownScalar(item);
        return `${labelize(key)}: ${rendered}`;
      })
      .join(" · ");
  }
  return String(value);
}

function formatDisplayText(value: string): string {
  let text = value.replace(/\s+/g, " ").trim();

  const serializedRows = readSerializedObservationPairs(text);
  if (serializedRows.length >= 2) {
    const first = serializedRows[0];
    const last = serializedRows[serializedRows.length - 1];
    return `${formatCount(serializedRows.length)} observations · first ${formatDateTime(first.timestamp)} = ${formatUnknownScalar(first.value)} · latest ${formatDateTime(last.timestamp)} = ${formatUnknownScalar(last.value)}`;
  }

  const serializedObjects = formatSerializedObjectFragments(text);
  if (serializedObjects) {
    return serializedObjects;
  }

  if (text.startsWith("{") && text.endsWith("}")) {
    const body = text.slice(1, -1).trim();
    const matches = Array.from(
      body.matchAll(/(?:^|,\s*)[\"']?([A-Za-z0-9_. -]+)[\"']?\s*:\s*(?:(['\"])(.*?)\2|([^,}]+))/g),
    );
    if (matches.length >= 2) {
      text = matches
        .map((match) => {
          const key = match[1].trim();
          const rawValue = (match[3] ?? match[4] ?? "").trim();
          return `${labelize(key)}: ${formatDisplayText(rawValue)}`;
        })
        .join(" · ");
      return text.replace(/\s{2,}/g, " ").trim();
    }
  }
  if (!text) return "—";

  text = text.replace(/\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?\b/g, (match) => formatDateTime(match));
  text = text.replace(/\{\s*['"]timestamp['"]\s*:\s*['"]([^'"]+)['"]\s*,\s*['"]value['"]\s*:\s*([^,}]+)[^}]*\}/g, (_match, timestamp, itemValue) =>
    `Observation ${formatDateTime(String(timestamp))} · value ${formatUnknownScalar(itemValue)}`
  );
  text = text.replace(/\{\s*['"]([^'"]+)['"]\s*:\s*['"]([^'"]*)['"]\s*\}/g, (_match, key, itemValue) =>
    `${labelize(String(key))}: ${formatDisplayText(String(itemValue))}`
  );

  // Remove leftover Python/JSON delimiters from already-materialized narrative text.
  // Preserve numeric thousands separators such as 2,422 while converting
  // structural commas between fields into readable separators.
  text = text
    .replace(/[{}\[\]]/g, "")
    .replace(/\s*,\s*(?!\d)/g, " · ")
    .replace(/\s+·\s*;\s*/g, " · ")
    .replace(/\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b/gi, (match) =>
      match.replace(/[_-]+/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase())
    )
    .replace(/\s{2,}/g, " ")
    .trim();

  return text;
}

function compactNarrative(value: string, maxLength = 190): string {
  const normalized = value.replace(/\s+/g, " ").trim();
  if (normalized.length <= maxLength) return normalized;
  const boundary = normalized.slice(0, maxLength).lastIndexOf(".");
  const cut = boundary >= 90 ? boundary + 1 : maxLength;
  return `${normalized.slice(0, cut).trim()}…`;
}

function uniqueStrings(values: string[]): string[] {
  return Array.from(new Set(values.map((value) => value.trim()).filter(Boolean)));
}

function normalizePublicLifecycleDependency(value: unknown): string {
  const token = String(value ?? "").trim().toUpperCase();
  if (token === "PUBLISHED_OR_LOCKED_AND_PUBLIC_VISIBILITY") {
    return "Published/Locked + Public Visibility";
  }
  return compactInstitutionalToken(String(value ?? "NOT_ESTABLISHED"));
}

function authorityMaterializedAuthorityBasesLabel(materialized: boolean): string {
  return materialized
    ? "An authoritative source basis has been materialized for this claim version."
    : "No source authority basis has been materialized. Plane A contract requirements remain distinct from observed authority.";
}

function formatFreshnessPolicyValue(seconds: number | null | undefined, mode: string | null | undefined): string {
  if (seconds != null) return formatDuration(seconds);
  const normalized = String(mode ?? "EVENT_DRIVEN").toUpperCase();
  if (normalized === "WINDOW_BOUND") return "Window-bound to claim evidence period";
  if (normalized === "CURRENT_STATE_TIME_BOUND") return "Current-state time policy";
  return "Event-driven / change-sensitive";
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return "Not available";
  }

  const trimmed = value.trim();
  if (!trimmed) {
    return "Not available";
  }

  // Presentation-only normalization for common persisted timezone labels.
  // Canonical values are never changed.
  const withoutDisplaySuffix = trimmed.replace(/\s+EAT$/i, "");
  const normalizedGmt = withoutDisplaySuffix.replace(
    /\s+GMT([+-])(\d{1,2})$/i,
    (_match, sign: string, hour: string) => `${sign}${hour.padStart(2, "0")}:00`,
  );

  // Some Registry-derived timestamps are persisted as epoch milliseconds.
  if (/^\d{10,13}$/.test(normalizedGmt)) {
    const epoch = Number(normalizedGmt);
    const millis = normalizedGmt.length === 10 ? epoch * 1000 : epoch;
    const epochDate = new Date(millis);
    if (!Number.isNaN(epochDate.getTime())) {
      return `${new Intl.DateTimeFormat("en-GB", {
        timeZone: "Africa/Nairobi",
        year: "numeric",
        month: "short",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      }).format(epochDate)} EAT`;
    }
  }

  if (/^\d{4}-\d{2}-\d{2}$/.test(normalizedGmt)) {
    const dateOnly = new Date(`${normalizedGmt}T00:00:00Z`);
    if (!Number.isNaN(dateOnly.getTime())) {
      return new Intl.DateTimeFormat("en-GB", {
        timeZone: "Africa/Nairobi",
        year: "numeric",
        month: "short",
        day: "2-digit",
      }).format(dateOnly);
    }
  }

  const isoWithoutZone = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(normalizedGmt);
  const parsed = new Date(isoWithoutZone ? `${normalizedGmt}Z` : normalizedGmt);
  if (Number.isNaN(parsed.getTime())) {
    return displayValue(trimmed);
  }

  const formatter = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });

  return `${formatter.format(parsed)} EAT`;
}

function formatRiskMetric(
  value: number | null | undefined,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "Not computable";
  }

  return value.toFixed(4);
}

function formatRatio(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "Not available";
  }
  return `${(value * 100).toFixed(1)}%`;
}

function formatDuration(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "Not defined";
  }

  if (value < 60) {
    return `${value}s`;
  }

  const hours = Math.round(value / 3600);
  if (hours < 24) {
    return `${hours}h`;
  }

  const days = Math.round(hours / 24);
  return `${days}d`;
}

type ObservedScopeValue = {
  period_start?: string | null;
  period_end?: string | null;
  entity_ids?: string[];
  account_ids?: string[];
  member_ids?: string[];
  asset_classes?: string[];
  symbols?: string[];
  strategies?: string[];
  currencies?: string[];
  jurisdictions?: string[];
  source_ids?: string[];
  provider_names?: string[];
  provider_platforms?: string[];
  broker_servers?: string[];
  evidence_types?: string[];
  evidence_count?: number;
  source_count?: number;
  resolution_status?: string | null;
  scope_notes?: string | null;
};

function EvidenceContractSummary({
  requirements,
  inventory,
  capabilities,
  evidence,
}: {
  requirements: NonNullable<
    UCSClaimDefinition["evidence_requirements"]
  >["requirements"];
  inventory: EvidenceInventoryRow[];
  capabilities: EvidenceCapabilityRecord[];
  evidence: UCSClaimResponse["state"]["evidence"] | undefined;
}) {
  const required = evidence?.required_requirement_count;
  const matched = evidence?.matched_required_requirement_count;
  const missing = evidence?.missing_required_requirement_count;
  const downstreamRequirements = downstreamDependencyRequirements(requirements);
  const isCrossPillarOnlyContract =
    displayableEvidenceRequirements(requirements).length === 0 &&
    downstreamRequirements.length > 0;

  const observedClasses = inventory.filter((item) => item.observed).length;

  const availableCapabilities = capabilities.filter((item) =>
    inventory.some(
      (row) =>
        row.observed &&
        canonicalEvidenceType(row.evidence_type) ===
          canonicalEvidenceType(item.evidence_type),
    ),
  ).length;

  const requirementBasis =
    required != null
      ? `${formatValue(matched)} / ${formatValue(required)}`
      : "Not available";

  const coverage =
    evidence?.coverage_ratio == null
      ? "Not available"
      : formatRatio(evidence.coverage_ratio);

  return (
    <div className="mt-5 rounded-2xl border border-slate-300 bg-slate-100 p-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-500">
            Evidence Contract Reconciliation
          </div>
          <div className="mt-2 text-sm leading-6 text-slate-700">
            {isCrossPillarOnlyContract
              ? "Required Trust Intelligence dependencies are reconciled against the latest canonical lower-pillar claim states. Observation is not equivalent to verification sufficiency."
              : "Required evidence is reconciled against claim-scoped observed registry state. Observation is not equivalent to verification sufficiency."}
          </div>
        </div>
        <Badge
          value={
            required != null && matched != null
              ? `${matched}/${required} REQUIRED MATCHED`
              : "CANONICAL STATE AVAILABLE"
          }
          tone={
            required != null &&
            matched != null &&
            missing === 0
              ? "success"
              : "warning"
          }
        />
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <SummaryMetric
          label="Required Requirements"
          value={formatValue(required)}
          detail="Canonical requirement count supplied by the materialized state."
        />
        <SummaryMetric
          label="Matched Requirements"
          value={requirementBasis}
          detail={
            missing != null
              ? `${formatValue(missing)} required requirements remain missing.`
              : "Matched requirement count supplied by the materialized state."
          }
        />
        <SummaryMetric
          label="Coverage"
          value={coverage}
          detail="Canonical claim-scoped evidence coverage."
        />
        <SummaryMetric
          label="Observed Classes"
          value={String(observedClasses)}
          detail={`${availableCapabilities} observed classes expose downstream capabilities.`}
        />
      </div>

      {!requirements.length && !isCrossPillarOnlyContract ? (
        <div className="mt-4 text-xs text-slate-600">
          No canonical evidence requirements are exposed.
        </div>
      ) : null}
    </div>
  );
}

function ObservedScopeSummary({
  observed,
}: {
  observed: ObservedScopeValue;
}) {
  const observedSourceCount =
    observed.source_count ??
    (observed.source_ids?.length
      ? new Set(observed.source_ids).size
      : null);

  const entries: Array<[string, string | readonly string[]]> = [
    ["Observed Window Start", formatDateTime(observed.period_start)],
    ["Observed Window End", formatDateTime(observed.period_end)],
    ["Observed Evidence Objects", formatValue(observed.evidence_count)],
    ["Observed Sources", formatValue(observedSourceCount)],
    ["Observed Resolution", observed.resolution_status ?? "Not available"],
    ["Observed Evidence Types", observed.evidence_types ?? []],
    ["Observed Entities", observed.entity_ids ?? []],
    ["Observed Accounts", observed.account_ids ?? []],
    ["Observed Members", observed.member_ids ?? []],
    ["Observed Asset Classes", observed.asset_classes ?? []],
    ["Observed Symbols", observed.symbols ?? []],
    ["Observed Strategies", observed.strategies ?? []],
    ["Observed Currencies", observed.currencies ?? []],
    ["Observed Jurisdictions", observed.jurisdictions ?? []],
    ["Observed Provider Names", observed.provider_names ?? []],
    ["Observed Provider Platforms", observed.provider_platforms ?? []],
    ["Observed Broker Servers", observed.broker_servers ?? []],
  ];

  return (
    <div className="rounded-2xl border border-blue-200 bg-blue-50 p-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-blue-700">
            Materialized Observed Scope
          </div>
          <div className="mt-1 max-w-4xl text-sm leading-6 text-blue-900">
            Registry objects actually eligible within the materialized claim snapshot.
            This is observed state, not a mutation or fallback representation of the
            declared claim scope.
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-full border border-blue-200 bg-white px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-blue-700">
            OBSERVED STATE
          </span>
          <span className="rounded-full border border-blue-200 bg-white px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-blue-700">
            {formatValue(observed.evidence_count)} OBJECTS
          </span>
          <span className="rounded-full border border-blue-200 bg-white px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-blue-700">
            {formatValue(observedSourceCount)} SOURCES
          </span>
        </div>
      </div>

      <div className="mt-5 grid gap-3 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
        {entries.map(([label, value]) => (
          <div key={label} className="min-w-0 rounded-xl border border-blue-200 bg-white p-3 shadow-sm">
            <div className="truncate text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">{label}</div>
            {Array.isArray(value) ? (
              <div className="mt-2 flex min-w-0 flex-wrap gap-1.5">
                {value.length ? value.map((item, index) => <MiniTag key={`${label}-${item}-${index}`} value={displayValue(String(item))} tone="info" />) : <span className="text-xs text-slate-500">None recorded</span>}
              </div>
            ) : (
              <div className="mt-2 break-words text-sm font-semibold text-slate-900">{value}</div>
            )}
          </div>
        ))}
      </div>

      {observed.source_ids?.length ? (
        <div className="mt-4 rounded-2xl border border-blue-200 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                Observed Source IDs
              </div>
              <div className="mt-1 text-xs leading-5 text-slate-600">
                Canonical Evidence Registry identifiers attached to this materialized claim scope.
              </div>
            </div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-600">
              {formatCount(observed.source_ids.length)} canonical IDs
            </div>
          </div>

          <div className="mt-3 max-h-[560px] overflow-y-auto pr-1">
            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
              {observed.source_ids.map((sourceId, index) => (
                <div
                  key={sourceId}
                  className="min-w-0 rounded-xl border border-slate-300 bg-slate-100 px-3 py-2.5 shadow-sm"
                >
                  <div className="mb-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-600">
                    Registry ID {index + 1}
                  </div>
                  <div className="break-all text-xs font-semibold leading-5 text-slate-900">
                    {sourceId}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      ) : null}

      {observed.scope_notes ? (
        <div className="mt-4 rounded-xl border border-blue-200 bg-white p-4 text-xs leading-6 text-blue-900">
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-blue-700">
            Observed Scope Notes
          </div>
          <div className="mt-1">{observed.scope_notes}</div>
        </div>
      ) : null}
    </div>
  );
}

function scopePeriod(
  scope: UCSClaimDefinition["scope"],
): string {
  if (!scope.period_start && !scope.period_end) return "Not defined";
  return `${scope.period_start ? formatDateTime(scope.period_start) : "Open"} → ${
    scope.period_end ? formatDateTime(scope.period_end) : "Open"
  }`;
}

function joinValues(values: readonly string[] | undefined): string {
  if (!values || values.length === 0) {
    return "None recorded";
  }
  return values.map(displayValue).join(" · ");
}

type SubjectObservationRow = {
  subject: string;
  subjectId: string | null;
  source: string | null;
};

function readSubjectObservationRows(value: unknown): SubjectObservationRow[] {
  const rawItems = Array.isArray(value)
    ? value
    : value == null
      ? []
      : [value];

  const rows: SubjectObservationRow[] = [];

  for (const item of rawItems) {
    if (isRecord(item)) {
      const subject =
        readStringField(item.subject) ??
        readStringField(item.subject_name) ??
        readStringField(item.subjectName) ??
        readStringField(item.subject_id) ??
        readStringField(item.user_id) ??
        readStringField(item.name) ??
        readStringField(item.display_name) ??
        readStringField(item.label);

      if (!subject) continue;

      const subjectId =
        readStringField(item.subject_id) ??
        readStringField(item.user_id) ??
        readStringField(item.id) ??
        readStringField(item.login);

      const source =
        readStringField(item.source) ??
        readStringField(item.source_evidence) ??
        readStringField(item.evidence_type) ??
        readStringField(item.basis);

      rows.push({
        subject: displayValue(subject),
        subjectId,
        source,
      });
      continue;
    }

    if (typeof item === "string" || typeof item === "number") {
      const subject = displayValue(String(item));
      if (!subject) continue;

      rows.push({
        subject,
        subjectId: null,
        source: null,
      });
    }
  }

  const deduplicated = new Map<string, SubjectObservationRow>();
  for (const row of rows) {
    const key = `${row.subjectId ?? ""}::${row.subject}::${row.source ?? ""}`;
    if (!deduplicated.has(key)) {
      deduplicated.set(key, row);
    }
  }

  return Array.from(deduplicated.values()).sort((a, b) => {
    const subjectCompare = a.subject.localeCompare(b.subject);
    if (subjectCompare !== 0) return subjectCompare;
    return (a.subjectId ?? "").localeCompare(b.subjectId ?? "");
  });
}

function SubjectOutput({
  value,
  stateValue,
  computed,
  explicitState,
}: {
  value: unknown;
  stateValue: string;
  computed: boolean;
  explicitState: boolean;
}) {
  const rows = computed ? readSubjectObservationRows(value) : [];

  return (
    <div className="md:col-span-2 xl:col-span-3 overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm">
      <div className="border-b border-slate-200 bg-slate-950 px-6 py-5 text-white">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-300">
              Identity Context
            </div>
            <div className="mt-1 text-xl font-semibold tracking-tight">
              Subjects
            </div>
            <div className="mt-1 text-sm text-slate-300">
              Explicit identity subjects materialized from claim-scoped evidence.
            </div>
          </div>

          <div className="flex items-center gap-2">
            {computed ? (
              <span className="rounded-full border border-emerald-300/40 bg-emerald-400/10 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-emerald-200">
                {rows.length} {rows.length === 1 ? "SUBJECT" : "SUBJECTS"} OBSERVED
              </span>
            ) : null}
            <Badge
              value={stateValue}
              tone={
                stateValue === "COMPUTED"
                  ? "success"
                  : stateValue === "INSUFFICIENT" || stateValue === "UNKNOWN"
                    ? "warning"
                    : stateValue === "UNAVAILABLE"
                      ? "neutral"
                      : "info"
              }
            />
          </div>
        </div>
      </div>

      <div className="px-6 py-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">
              Explicit identity association
            </div>
            <div className="mt-1 text-xs leading-5 text-slate-600">
              Each row preserves the observed subject identity and any explicitly
              supplied subject identifier or evidence source.
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] font-medium uppercase tracking-[0.12em] text-slate-600">
            Source: DAS
          </div>
        </div>

        {computed && rows.length ? (
          <div className="max-h-[28rem] overflow-auto rounded-2xl border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="sticky top-0 z-10 bg-slate-50">
                <tr>
                  <th className="bg-slate-50 px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Observed Subject
                  </th>
                  <th className="bg-slate-50 px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Subject ID
                  </th>
                  <th className="bg-slate-50 px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Evidence Source
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {rows.map((row, index) => (
                  <tr
                    key={`${row.subjectId ?? row.subject}-${index}`}
                  >
                    <td className="px-5 py-4 align-top">
                      <div className="font-semibold text-slate-950">
                        {row.subject}
                      </div>
                    </td>
                    <td className="px-5 py-4 align-top">
                      <div className="font-mono text-sm text-slate-700">
                        {row.subjectId ?? "Subject ID not separately supplied"}
                      </div>
                    </td>
                    <td className="px-5 py-4 align-top">
                      <span className="inline-flex rounded-full border border-slate-300 bg-slate-100 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-700">
                        {displayValue(row.source ?? "Claim-scoped identity evidence")}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : computed ? (
          <div className="rounded-2xl border border-amber-200 bg-amber-50 px-5 py-4 text-sm leading-6 text-amber-900">
            DAS reported a computed subjects output, but no subject observation
            could be rendered from the materialized value.
          </div>
        ) : (
          <div className="rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4 text-sm leading-6 text-slate-700">
            No canonical value displayed.
          </div>
        )}

        {!explicitState ? (
          <div className="mt-3 text-xs leading-5 text-amber-700">
            The snapshot supplied an output value without an explicit canonical
            output state, so the UI will not infer COMPUTED.
          </div>
        ) : null}
      </div>
    </div>
  );
}

type AccountOperatingStateRow = {
  accountName: string | null;
  accountNameValues: string[];
  accountId: string | null;
  accountIdValues: string[];
  environment: string | null;
  operatingState: string | null;
  providerName: string | null;
  providerPlatform: string | null;
  brokerServer: string | null;
  accountCurrency: string | null;
  accountCurrencyValues: string[];
};

type ProviderAttributionContext = {
  accountId?: string | null;
  accountName?: string | null;
  accountState?: string | null;
  accountCurrency?: string | null;
  brokerServer?: string | null;
  originalPositionId?: string | null;
  originalTicketId?: string | null;
  originalDealId?: string | null;
  originalOrderId?: string | null;
  originalExecutionId?: string | null;
};

type AccountContextProviderRow = {
  provider: string;
  evidence_count: number;
  evidence_types: Array<{ evidence_type: string; count: number }>;
  attribution_contexts: ProviderAttributionContext[];
};

type AccountContextRow = {
  accountName: string | null;
  accountNameValues: string[];
  accountId: string | null;
  accountIdValues: string[];
  environment: string | null;
  operatingState: string | null;
  providerName: string | null;
  providerPlatform: string | null;
  brokerServer: string | null;
  accountCurrency: string | null;
  accountCurrencyValues: string[];
  environmentValues: string[];
  operatingStateValues: string[];
};

type AccountContextInventory = {
  accounts: AccountContextRow[];
  environments: string[];
  currencies: string[];
  providers: AccountContextProviderRow[];
  evidence_types: Array<{ evidence_type: string; count: number }>;
  total_registered_evidence: number;
  account_evidence_count: number;
  unattributed_provider_evidence_count: number;
};

const ACCOUNT_CONTEXT_PLACEHOLDER_VALUES = new Set([
  "UNKNOWN",
  "UNAVAILABLE",
  "NOT_SUPPLIED",
  "NOT_OBSERVED",
  "N/A",
  "NA",
  "NONE",
  "NULL",
  "NOT SEPARATELY SUPPLIED",
  "ENVIRONMENT NOT SEPARATELY SUPPLIED",
]);

function readStringValues(
  item: Record<string, unknown>,
  ...keys: string[]
): string[] {
  const values: string[] = [];

  const addValue = (value: unknown) => {
    if (value == null) return;

    if (Array.isArray(value)) {
      for (const entry of value) addValue(entry);
      return;
    }

    if (isRecord(value)) {
      for (const nestedKey of [
        "value",
        "code",
        "name",
        "label",
        "display_name",
        "state",
        "status",
        "currency",
      ]) {
        if (nestedKey in value) {
          addValue(value[nestedKey]);
          return;
        }
      }
      return;
    }

    const normalized = displayValue(value).trim();
    if (!normalized) return;
    if (ACCOUNT_CONTEXT_PLACEHOLDER_VALUES.has(normalized.toUpperCase())) return;
    if (!values.some((existing) => existing.toLowerCase() === normalized.toLowerCase())) {
      values.push(normalized);
    }
  };

  for (const key of keys) addValue(item[key]);
  return values;
}

function firstStringValue(values: readonly string[]): string | null {
  return values.length ? values[0] : null;
}

function normalizedUpperValues(values: readonly string[]): string[] {
  return uniqueStrings(
    values
      .map((entry) => displayValue(entry).trim())
      .filter(Boolean)
      .filter(
        (entry) =>
          !ACCOUNT_CONTEXT_PLACEHOLDER_VALUES.has(entry.toUpperCase()),
      )
      .map((entry) => entry.toUpperCase()),
  );
}

function readAccountOperatingStateRows(
  value: unknown,
): AccountOperatingStateRow[] {
  const rawItems = Array.isArray(value) ? value : value == null ? [] : [value];
  const rows: AccountOperatingStateRow[] = [];

  for (const rawItem of rawItems) {
    if (!isRecord(rawItem)) continue;
    const item = rawItem as Record<string, unknown>;
    const nestedProvider = isRecord(item.provider)
      ? (item.provider as Record<string, unknown>)
      : null;

    const accountNameValues = uniqueStrings(
      readStringValues(
        item,
        "account_name_values",
        "accountNameValues",
        "account_name",
        "accountName",
        "broker_account_name",
        "brokerAccountName",
        "name",
        "display_name",
        "displayName",
        "label",
      ).concat(
        nestedProvider
          ? readStringValues(
              nestedProvider,
              "account_name_values",
              "accountNameValues",
              "broker_account_name",
              "brokerAccountName",
              "account_name",
              "accountName",
              "name",
              "display_name",
              "displayName",
              "label",
            )
          : [],
      ),
    );

    const accountIdValues = uniqueStrings(
      readStringValues(
        item,
        "account_id_values",
        "accountIdValues",
        "account_id",
        "accountId",
        "broker_account_id",
        "brokerAccountId",
        "gateway_account_id",
        "gatewayAccountId",
        "provider_account_id",
        "providerAccountId",
        "id",
        "number",
        "login",
      ).concat(
        nestedProvider
          ? readStringValues(
              nestedProvider,
              "broker_account_id",
              "brokerAccountId",
              "account_id",
              "accountId",
              "provider_account_id",
              "providerAccountId",
              "id",
              "number",
              "login",
            )
          : [],
      ),
    );

    const environmentValues = normalizedUpperValues(
      readStringValues(
        item,
        "environment_values",
        "environmentValues",
        "environment",
        "account_environment",
        "accountEnvironment",
        "account_type",
        "accountType",
      ),
    );

    const operatingStateValues = normalizedUpperValues(
      readStringValues(
        item,
        "operating_state_values",
        "operatingStateValues",
        "operating_state",
        "operatingState",
        "account_operating_state",
        "accountOperatingState",
        "account_state",
        "accountState",
        "account_status",
        "accountStatus",
        "operating_status",
        "operatingStatus",
        "trading_status",
        "tradingStatus",
        "state_name",
        "stateName",
        "status_name",
        "statusName",
        "state",
        "status",
      ).concat(
        nestedProvider
          ? readStringValues(
              nestedProvider,
              "account_state",
              "accountState",
              "account_status",
              "accountStatus",
              "operating_state",
              "operatingState",
              "state",
              "status",
            )
          : [],
      ),
    );

    const accountCurrencyValues = normalizedUpperValues(
      readStringValues(
        item,
        "currency_values",
        "currencyValues",
        "account_currency_values",
        "accountCurrencyValues",
        "account_currency",
        "accountCurrency",
        "account_currency_code",
        "accountCurrencyCode",
        "currency_code",
        "currencyCode",
        "base_currency",
        "baseCurrency",
        "deposit_currency",
        "depositCurrency",
        "deposit_currency_code",
        "depositCurrencyCode",
        "deposit_asset_name",
        "depositAssetName",
        "currency",
      ).concat(
        nestedProvider
          ? readStringValues(
              nestedProvider,
              "account_currency",
              "accountCurrency",
              "account_currency_code",
              "accountCurrencyCode",
              "currency_code",
              "currencyCode",
              "base_currency",
              "baseCurrency",
              "deposit_currency",
              "depositCurrency",
              "currency",
            )
          : [],
      ),
    );

    const providerAttribution = providerAttributionContextFromValue(
      item.provider_name ?? item.providerName ?? item.provider ?? item.broker,
    );
    const providerName = firstStringValue(
      uniqueStrings(
        readStringValues(
          item,
          "provider_values",
          "providerValues",
          "provider_name",
          "providerName",
          "provider",
          "broker",
        ).concat(
          nestedProvider
            ? readStringValues(
                nestedProvider,
                "provider_values",
                "providerValues",
                "provider_name",
                "providerName",
                "provider",
                "broker",
              )
            : [],
          providerAttribution.provider ? [providerAttribution.provider] : [],
        ),
      ),
    );

    const providerPlatform = firstStringValue(
      uniqueStrings(
        readStringValues(
          item,
          "platform_values",
          "platformValues",
          "platform",
          "provider_platform",
          "providerPlatform",
        ).concat(
          nestedProvider
            ? readStringValues(
                nestedProvider,
                "platform",
                "provider_platform",
                "providerPlatform",
              )
            : [],
        ),
      ),
    );

    const brokerServer = firstStringValue(
      uniqueStrings(
        readStringValues(
          item,
          "broker_server_values",
          "brokerServerValues",
          "broker_server",
          "brokerServer",
          "account_server",
          "accountServer",
          "server",
        ).concat(
          nestedProvider
            ? readStringValues(
                nestedProvider,
                "broker_server",
                "brokerServer",
                "account_server",
                "accountServer",
                "server",
              )
            : [],
        ),
      ),
    );

    const accountId = firstStringValue(accountIdValues);
    const accountName = firstStringValue(accountNameValues);

    if (!accountId && !accountName) continue;
    if (
      !environmentValues.length &&
      !operatingStateValues.length &&
      !accountCurrencyValues.length &&
      !providerName &&
      !providerPlatform &&
      !brokerServer
    ) {
      continue;
    }

    rows.push({
      accountName,
      accountNameValues,
      accountId,
      accountIdValues,
      environment: firstStringValue(environmentValues),
      operatingState: firstStringValue(operatingStateValues),
      providerName,
      providerPlatform,
      brokerServer,
      accountCurrency:
        accountCurrencyValues.length === 1 ? accountCurrencyValues[0] : null,
      accountCurrencyValues,
    });
  }

  const deduplicated = new Map<string, AccountOperatingStateRow>();
  for (const row of rows) {
    const identity =
      row.accountIdValues[0] ??
      row.accountNameValues[0] ??
      row.accountId ??
      row.accountName ??
      row.providerName ??
      "UNKNOWN_ACCOUNT";

    const key = [
      identity,
      row.environment ?? "",
      row.operatingState ?? "",
      row.providerName ?? "",
      row.providerPlatform ?? "",
      row.brokerServer ?? "",
      row.accountCurrencyValues.join("|") || row.accountCurrency || "",
    ].join("::");

    if (!deduplicated.has(key)) deduplicated.set(key, row);
  }

  return Array.from(deduplicated.values()).sort((a, b) => {
    const left = (a.accountName ?? a.accountId ?? "").localeCompare(
      b.accountName ?? b.accountId ?? "",
    );
    if (left !== 0) return left;
    const envCompare = (a.environment ?? "").localeCompare(
      b.environment ?? "",
    );
    if (envCompare !== 0) return envCompare;
    return (a.operatingState ?? "").localeCompare(
      b.operatingState ?? "",
    );
  });
}

function parseSerializedObjectRecord(value: string): Record<string, string> | null {
  const text = value.trim();
  if (!(text.startsWith("{") && text.endsWith("}"))) return null;

  const body = text.slice(1, -1).trim();
  if (!body) return null;

  const result: Record<string, string> = {};
  const pattern = /(?:^|,\s*)["']?([A-Za-z0-9_.-]+)["']?\s*:\s*(?:(['"])(.*?)\2|([^,}]+))/g;
  for (const match of body.matchAll(pattern)) {
    const key = match[1].trim();
    const raw = (match[3] ?? match[4] ?? "").trim();
    if (!key) continue;
    const normalizedRaw = raw.trim();
    result[key] = /^(?:none|null|undefined|n\/a|—|-)$/i.test(normalizedRaw) ? "" : normalizedRaw;
  }

  return Object.keys(result).length ? result : null;
}

function providerAttributionContextFromValue(value: unknown): {
  provider: string | null;
  context: ProviderAttributionContext | null;
} {
  if (isRecord(value)) {
    const provider =
      readStringField(value.provider_name) ??
      readStringField(value.provider) ??
      readStringField(value.broker) ??
      readStringField(value.provider_platform) ??
      readStringField(value.platform);
    return {
      provider: provider ? displayValue(provider) : null,
      context: {
        accountId: readStringField(value.broker_account_id) ?? readStringField(value.account_id),
        accountName: readStringField(value.broker_account_name) ?? readStringField(value.account_name),
        accountState:
          readStringField(value.account_state) ??
          readStringField(value.accountState) ??
          readStringField(value.account_status) ??
          readStringField(value.accountStatus) ??
          readStringField(value.operating_state) ??
          readStringField(value.operatingState) ??
          readStringField(value.state) ??
          readStringField(value.status),
        accountCurrency:
          readStringField(value.account_currency) ??
          readStringField(value.accountCurrency) ??
          readStringField(value.account_currency_code) ??
          readStringField(value.accountCurrencyCode) ??
          readStringField(value.currency_code) ??
          readStringField(value.currencyCode) ??
          readStringField(value.base_currency) ??
          readStringField(value.baseCurrency) ??
          readStringField(value.currency),
        brokerServer: readStringField(value.broker_server),
        originalPositionId: readStringField(value.original_position_id),
        originalTicketId: readStringField(value.original_ticket_id),
        originalDealId: readStringField(value.original_deal_id),
        originalOrderId: readStringField(value.original_order_id),
        originalExecutionId: readStringField(value.original_execution_id),
      },
    };
  }

  if (typeof value !== "string") return { provider: null, context: null };
  const parsed = parseSerializedObjectRecord(value);
  if (!parsed) return { provider: displayValue(value), context: null };

  const provider =
    parsed.provider_name ||
    parsed.provider ||
    parsed.broker ||
    parsed.provider_platform ||
    parsed.platform ||
    null;

  return {
    provider: provider ? displayValue(provider) : null,
    context: {
      accountId: parsed.broker_account_id || parsed.account_id || null,
      accountName: parsed.broker_account_name || parsed.account_name || null,
      accountState:
        parsed.account_state ||
        parsed.accountState ||
        parsed.account_status ||
        parsed.accountStatus ||
        parsed.operating_state ||
        parsed.operatingState ||
        parsed.state ||
        parsed.status ||
        null,
      accountCurrency:
        parsed.account_currency ||
        parsed.accountCurrency ||
        parsed.account_currency_code ||
        parsed.accountCurrencyCode ||
        parsed.currency_code ||
        parsed.currencyCode ||
        parsed.base_currency ||
        parsed.baseCurrency ||
        parsed.currency ||
        null,
      brokerServer: parsed.broker_server || null,
      originalPositionId: parsed.original_position_id || null,
      originalTicketId: parsed.original_ticket_id || null,
      originalDealId: parsed.original_deal_id || null,
      originalOrderId: parsed.original_order_id || null,
      originalExecutionId: parsed.original_execution_id || null,
    },
  };
}

function providerContextEntries(
  context: ProviderAttributionContext,
): Array<[string, string]> {
  const entries: Array<[string, string]> = [
    ["Account ID", context.accountId ? displayValue(context.accountId) : ""],
    ["Account Name", context.accountName ? displayValue(context.accountName) : ""],
    ["Account State", context.accountState ? displayValue(context.accountState) : ""],
    ["Currency", context.accountCurrency ? displayValue(context.accountCurrency).toUpperCase() : ""],
    ["Broker Server", context.brokerServer ? displayValue(context.brokerServer) : ""],
    ["Position ID", context.originalPositionId ? displayValue(context.originalPositionId) : ""],
    ["Ticket ID", context.originalTicketId ? displayValue(context.originalTicketId) : ""],
    ["Deal ID", context.originalDealId ? displayValue(context.originalDealId) : ""],
    ["Order ID", context.originalOrderId ? displayValue(context.originalOrderId) : ""],
    ["Execution ID", context.originalExecutionId ? displayValue(context.originalExecutionId) : ""],
  ];
  return entries.filter(([, value]) => Boolean(value));
}

function providerContextLabel(context: ProviderAttributionContext): string {
  return providerContextEntries(context)
    .map(([label, value]) => `${label}: ${value}`)
    .join(" · ");
}


function readAccountContextInventory(value: unknown): AccountContextInventory | null {
  if (!isRecord(value)) return null;

  const accounts: AccountContextRow[] = [];
  if (Array.isArray(value.accounts)) {
    value.accounts.forEach((rawItem) => {
      if (!isRecord(rawItem)) return;
      const item = rawItem as Record<string, unknown>;
      const nestedProvider = isRecord(item.provider)
        ? (item.provider as Record<string, unknown>)
        : null;

      const accountNameValues = uniqueStrings(
        readStringValues(
          item,
          "account_name_values",
          "accountNameValues",
          "account_name",
          "accountName",
          "broker_account_name",
          "brokerAccountName",
          "name",
          "display_name",
          "displayName",
          "label",
        ).concat(
          nestedProvider
            ? readStringValues(
                nestedProvider,
                "account_name_values",
                "accountNameValues",
                "broker_account_name",
                "brokerAccountName",
                "account_name",
                "accountName",
                "name",
                "display_name",
                "displayName",
                "label",
              )
            : [],
        ),
      );

      const accountIdValues = uniqueStrings(
        readStringValues(
          item,
          "account_id_values",
          "accountIdValues",
          "account_id",
          "accountId",
          "broker_account_id",
          "brokerAccountId",
          "gateway_account_id",
          "gatewayAccountId",
          "provider_account_id",
          "providerAccountId",
          "id",
          "number",
          "login",
        ).concat(
          nestedProvider
            ? readStringValues(
                nestedProvider,
                "account_id_values",
                "accountIdValues",
                "broker_account_id",
                "brokerAccountId",
                "account_id",
                "accountId",
                "provider_account_id",
                "providerAccountId",
                "id",
                "number",
                "login",
              )
            : [],
        ),
      );

      if (!accountIdValues.length && !accountNameValues.length) return;

      const environmentValues = normalizedUpperValues(
        readStringValues(
          item,
          "environment_values",
          "environmentValues",
          "environment",
          "account_environment",
          "accountEnvironment",
          "account_type",
          "accountType",
        ),
      );

      const operatingStateValues = normalizedUpperValues(
        readStringValues(
          item,
          "operating_state_values",
          "operatingStateValues",
          "operating_state",
          "operatingState",
          "account_operating_state",
          "accountOperatingState",
          "account_state",
          "accountState",
          "account_status",
          "accountStatus",
          "operating_status",
          "operatingStatus",
          "trading_status",
          "tradingStatus",
          "state_name",
          "stateName",
          "status_name",
          "statusName",
          "state",
          "status",
        ),
      );

      const accountCurrencyValues = normalizedUpperValues(
        readStringValues(
          item,
          "currency_values",
          "currencyValues",
          "account_currency_values",
          "accountCurrencyValues",
          "account_currency",
          "accountCurrency",
          "account_currency_code",
          "accountCurrencyCode",
          "currency_code",
          "currencyCode",
          "base_currency",
          "baseCurrency",
          "deposit_currency",
          "depositCurrency",
          "deposit_currency_code",
          "depositCurrencyCode",
          "deposit_asset_name",
          "depositAssetName",
          "currency",
        ).concat(
          nestedProvider
            ? readStringValues(
                nestedProvider,
                "account_currency",
                "accountCurrency",
                "account_currency_code",
                "accountCurrencyCode",
                "currency_code",
                "currencyCode",
                "base_currency",
                "baseCurrency",
                "deposit_currency",
                "depositCurrency",
                "currency",
              )
            : [],
        ),
      );

      const providerAttribution = providerAttributionContextFromValue(
        item.provider_name ?? item.provider ?? item.providerName ?? item.broker,
      );
      const providerName = firstStringValue(
        uniqueStrings(
          readStringValues(
            item,
            "provider_values",
            "providerValues",
            "provider_name",
            "providerName",
            "provider",
            "broker",
          ).concat(
            nestedProvider
              ? readStringValues(
                  nestedProvider,
                  "provider_values",
                  "providerValues",
                  "provider_name",
                  "providerName",
                  "provider",
                  "broker",
                )
              : [],
            providerAttribution.provider ? [providerAttribution.provider] : [],
          ),
        ),
      );

      const providerPlatform = firstStringValue(
        uniqueStrings(
          readStringValues(
            item,
            "platform_values",
            "platformValues",
            "platform",
            "provider_platform",
            "providerPlatform",
          ).concat(
            nestedProvider
              ? readStringValues(
                  nestedProvider,
                  "platform",
                  "provider_platform",
                  "providerPlatform",
                )
              : [],
          ),
        ),
      );

      const brokerServer = firstStringValue(
        uniqueStrings(
          readStringValues(
            item,
            "broker_server_values",
            "brokerServerValues",
            "broker_server",
            "brokerServer",
            "account_server",
            "accountServer",
            "server",
          ).concat(
            nestedProvider
              ? readStringValues(
                  nestedProvider,
                  "broker_server",
                  "brokerServer",
                  "account_server",
                  "accountServer",
                  "server",
                )
              : [],
          ),
        ),
      );

      accounts.push({
        accountId: firstStringValue(accountIdValues),
        accountIdValues,
        accountName: firstStringValue(accountNameValues),
        accountNameValues,
        environment: firstStringValue(environmentValues),
        operatingState: firstStringValue(operatingStateValues),
        providerName,
        providerPlatform,
        brokerServer,
        accountCurrency:
          accountCurrencyValues.length === 1 ? accountCurrencyValues[0] : null,
        accountCurrencyValues,
        environmentValues,
        operatingStateValues,
      });
    });
  }

  const providers: AccountContextProviderRow[] = [];
  if (Array.isArray(value.providers)) {
    value.providers.forEach((item) => {
      if (!isRecord(item)) return;
      const normalizedProvider = providerAttributionContextFromValue(item.provider);
      const provider = normalizedProvider.provider;
      if (!provider) return;
      const evidenceTypes: Array<{ evidence_type: string; count: number }> = [];
      if (Array.isArray(item.evidence_types)) {
        item.evidence_types.forEach((typeRow) => {
          if (!isRecord(typeRow)) return;
          const evidenceType = readStringField(typeRow.evidence_type);
          const count = Number(typeRow.count);
          if (evidenceType && Number.isFinite(count)) {
            evidenceTypes.push({ evidence_type: evidenceType, count });
          }
        });
      }
      const evidenceCount = Number(item.evidence_count);
      providers.push({
        provider,
        evidence_count: Number.isFinite(evidenceCount) ? evidenceCount : 0,
        evidence_types: evidenceTypes.sort((a, b) => a.evidence_type.localeCompare(b.evidence_type)),
        attribution_contexts: normalizedProvider.context ? [normalizedProvider.context] : [],
      });
    });
  }

  const evidenceTypes: Array<{ evidence_type: string; count: number }> = [];
  if (Array.isArray(value.evidence_types)) {
    value.evidence_types.forEach((item) => {
      if (!isRecord(item)) return;
      const evidenceType = readStringField(item.evidence_type);
      const count = Number(item.count);
      if (evidenceType && Number.isFinite(count)) {
        evidenceTypes.push({ evidence_type: evidenceType, count });
      }
    });
  }

  const total = Number(value.total_registered_evidence);
  const accountEvidenceCount = Number(value.account_evidence_count);
  const unattributed = Number(value.unattributed_provider_evidence_count);

  const providerMap = new Map<string, AccountContextProviderRow>();
  for (const providerRow of providers) {
    const key = providerRow.provider.trim().toLowerCase();
    const existing = providerMap.get(key);
    if (!existing) {
      providerMap.set(key, providerRow);
      continue;
    }
    const evidenceTypeMap = new Map<string, number>();
    for (const row of [...existing.evidence_types, ...providerRow.evidence_types]) {
      evidenceTypeMap.set(row.evidence_type, (evidenceTypeMap.get(row.evidence_type) ?? 0) + row.count);
    }
    const mergedContexts = [...existing.attribution_contexts, ...providerRow.attribution_contexts];
    const uniqueContexts = Array.from(
      new Map(mergedContexts.map((context) => [providerContextLabel(context), context])).values(),
    ).filter((context) => providerContextLabel(context));
    providerMap.set(key, {
      provider: existing.provider,
      evidence_count: existing.evidence_count + providerRow.evidence_count,
      evidence_types: Array.from(evidenceTypeMap.entries()).map(([evidence_type, count]) => ({ evidence_type, count })).sort((a, b) => a.evidence_type.localeCompare(b.evidence_type)),
      attribution_contexts: uniqueContexts,
    });
  }

  return {
    accounts,
    environments: Array.isArray(value.environments)
      ? normalizedUpperValues(value.environments.map(displayValue))
      : uniqueStrings(accounts.flatMap((account) => account.environmentValues)),
    currencies: Array.isArray(value.currencies)
      ? normalizedUpperValues(value.currencies.map(displayValue))
      : uniqueStrings(accounts.flatMap((account) => account.accountCurrencyValues)),
    providers: Array.from(providerMap.values()).sort((a, b) => a.provider.localeCompare(b.provider)),
    evidence_types: uniqueStrings(evidenceTypes.map((item) => item.evidence_type)).map((evidence_type) => {
      const count = evidenceTypes.filter((item) => item.evidence_type === evidence_type).reduce((sum, item) => sum + item.count, 0);
      return { evidence_type, count };
    }).sort((a, b) => a.evidence_type.localeCompare(b.evidence_type)),
    total_registered_evidence: Number.isFinite(total) ? total : 0,
    account_evidence_count: Number.isFinite(accountEvidenceCount) ? accountEvidenceCount : 0,
    unattributed_provider_evidence_count: Number.isFinite(unattributed) ? unattributed : 0,
  };
}

function mergeAccountContextRows(
  inventoryRows: readonly AccountContextRow[],
  operatingStateRows: readonly AccountOperatingStateRow[],
): AccountContextRow[] {
  const merged = new Map<string, AccountContextRow>();

  const identityKeys = (row: {
    accountId?: string | null;
    accountIdValues?: readonly string[];
    accountName?: string | null;
    accountNameValues?: readonly string[];
  }): string[] => {
    const ids = [
      ...(row.accountIdValues ?? []),
      row.accountId ?? null,
    ].filter((value): value is string => Boolean(value && value.trim()));
    if (ids.length) {
      return Array.from(new Set(ids.map((value) => `id:${value.trim().toLowerCase()}`)));
    }
    const names = [
      ...(row.accountNameValues ?? []),
      row.accountName ?? null,
    ].filter((value): value is string => Boolean(value && value.trim()));
    return Array.from(new Set(names.map((value) => `name:${value.trim().toLowerCase()}`)));
  };

  const toContextRow = (row: AccountOperatingStateRow): AccountContextRow => ({
    accountName: row.accountName,
    accountNameValues: row.accountNameValues,
    accountId: row.accountId,
    accountIdValues: row.accountIdValues,
    environment: row.environment,
    operatingState: row.operatingState,
    providerName: row.providerName,
    providerPlatform: row.providerPlatform,
    brokerServer: row.brokerServer,
    accountCurrency: row.accountCurrency,
    accountCurrencyValues: row.accountCurrencyValues,
    environmentValues: row.environment ? [row.environment] : [],
    operatingStateValues: row.operatingState ? [row.operatingState] : [],
  });

  for (const row of inventoryRows) {
    const key = identityKeys(row)[0];
    if (!key) continue;
    merged.set(key, {
      ...row,
      accountNameValues: uniqueStrings(
        row.accountNameValues?.length
          ? row.accountNameValues
          : row.accountName
            ? [row.accountName]
            : [],
      ),
      accountIdValues: uniqueStrings(
        row.accountIdValues?.length
          ? row.accountIdValues
          : row.accountId
            ? [row.accountId]
            : [],
      ),
      environmentValues: normalizedUpperValues(
        row.environmentValues?.length
          ? row.environmentValues
          : row.environment
            ? [row.environment]
            : [],
      ),
      operatingStateValues: normalizedUpperValues(
        row.operatingStateValues?.length
          ? row.operatingStateValues
          : row.operatingState
            ? [row.operatingState]
            : [],
      ),
      accountCurrencyValues: normalizedUpperValues(
        row.accountCurrencyValues?.length
          ? row.accountCurrencyValues
          : row.accountCurrency
            ? [row.accountCurrency]
            : [],
      ),
    });
  }

  for (const row of operatingStateRows) {
    const keys = identityKeys(row);
    const existingKey = keys.find((key) => merged.has(key));
    const next = toContextRow(row);

    if (!existingKey) {
      const key = keys[0];
      if (key) merged.set(key, next);
      continue;
    }

    const existing = merged.get(existingKey)!;
    const accountNameValues = uniqueStrings([
      ...(existing.accountNameValues ?? []),
      ...(next.accountNameValues ?? []),
    ]);
    const accountIdValues = uniqueStrings([
      ...(existing.accountIdValues ?? []),
      ...(next.accountIdValues ?? []),
    ]);
    const environmentValues = normalizedUpperValues([
      ...(existing.environmentValues ?? []),
      ...(next.environmentValues ?? []),
    ]);
    const operatingStateValues = normalizedUpperValues([
      ...(existing.operatingStateValues ?? []),
      ...(next.operatingStateValues ?? []),
    ]);
    const accountCurrencyValues = normalizedUpperValues([
      ...(existing.accountCurrencyValues ?? []),
      ...(next.accountCurrencyValues ?? []),
    ]);

    existing.accountNameValues = accountNameValues;
    existing.accountName = accountNameValues.length === 1
      ? accountNameValues[0]
      : existing.accountName ?? next.accountName ?? accountNameValues[0] ?? null;
    existing.accountIdValues = accountIdValues;
    existing.accountId = accountIdValues.length
      ? accountIdValues[0]
      : existing.accountId ?? next.accountId ?? null;
    existing.environmentValues = environmentValues;
    existing.environment = environmentValues.length === 1
      ? environmentValues[0]
      : existing.environment ?? next.environment ?? environmentValues[0] ?? null;
    existing.operatingStateValues = operatingStateValues;
    existing.operatingState = operatingStateValues.length === 1
      ? operatingStateValues[0]
      : existing.operatingState ?? next.operatingState ?? operatingStateValues[0] ?? null;
    existing.providerName = existing.providerName ?? next.providerName;
    existing.providerPlatform = existing.providerPlatform ?? next.providerPlatform;
    existing.brokerServer = existing.brokerServer ?? next.brokerServer;
    existing.accountCurrencyValues = accountCurrencyValues;
    existing.accountCurrency = accountCurrencyValues.length === 1
      ? accountCurrencyValues[0]
      : existing.accountCurrency ?? next.accountCurrency ?? accountCurrencyValues[0] ?? null;
  }

  return Array.from(merged.values()).sort((a, b) =>
    (
      a.accountName ??
      a.accountId ??
      a.accountNameValues[0] ??
      a.accountIdValues[0] ??
      ""
    ).localeCompare(
      b.accountName ??
      b.accountId ??
      b.accountNameValues[0] ??
      b.accountIdValues[0] ??
      "",
    ),
  );
}

function AccountOperatingStateOutput({
  value,
  stateValue,
  computed,
  explicitState,
  accountEvidenceCount,
  claimEvidenceCount,
  accountContextValue,
}: {
  value: unknown;
  stateValue: string;
  computed: boolean;
  explicitState: boolean;
  accountEvidenceCount: number | null;
  claimEvidenceCount: number | null;
  accountContextValue: unknown;
}) {
  const rows = computed ? readAccountOperatingStateRows(value) : [];
  const inventory = readAccountContextInventory(accountContextValue);
  // Both outputs are canonical DAS projections. Merge them by explicit account
  // identity so populated state/currency from account_operating_state is not
  // discarded when an older account_context row lacks one dimension.
  const accountRows = mergeAccountContextRows(
    inventory?.accounts ?? [],
    rows,
  );

  return (
    <details
      className="group overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm"
      open={accountRows.length > 0}
    >
      <summary className="flex cursor-pointer list-none items-start justify-between gap-4 border-b border-slate-200 bg-slate-950 px-6 py-5 text-white">
        <div className="min-w-0 flex-1">
          <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-300">
            Account Context
          </div>
          <div className="mt-1 text-xl font-semibold tracking-tight">
            Account &amp; Operating Environment
          </div>
          <div className="mt-1 text-sm leading-6 text-slate-300">
            Explicit account environment, operating state and provider context
            represented by the claim-scoped evidence.
          </div>
        </div>

        <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">
          {accountRows.length ? (
            <span className="rounded-full border border-emerald-300/40 bg-emerald-400/10 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-emerald-200">
              {accountRows.length} {accountRows.length === 1 ? "ACCOUNT" : "ACCOUNTS"} OBSERVED
            </span>
          ) : null}
          {accountEvidenceCount != null ? (
            <span className="rounded-full border border-blue-300/30 bg-blue-400/10 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-blue-100">
              {formatValue(accountEvidenceCount)} ACCOUNT EVIDENCE OBJECTS
            </span>
          ) : null}
          <span className="rounded-full border border-white/20 bg-white/5 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-200">
            <span className="group-open:hidden">Expand</span>
            <span className="hidden group-open:inline">Collapse</span>
          </span>
          <Badge
            value={stateValue}
            tone={
              stateValue === "COMPUTED"
                ? "success"
                : stateValue === "INSUFFICIENT" || stateValue === "UNKNOWN"
                  ? "warning"
                  : stateValue === "UNAVAILABLE"
                    ? "neutral"
                    : "info"
            }
          />
        </div>
      </summary>

      <div className="space-y-5 p-6">
        <div className="grid gap-3 md:grid-cols-3">
          <Metric
            label="Observed Accounts"
            value={formatValue(accountRows.length)}
            detail="Distinct explicit account observations in the materialized output."
          />
          <Metric
            label="Account Evidence Objects"
            value={formatValue(inventory?.account_evidence_count ?? accountEvidenceCount)}
            detail="Claim-scoped Registry objects classified as ACCOUNT."
          />
          <Metric
            label="Claim Evidence Objects"
            value={formatValue(inventory?.total_registered_evidence ?? claimEvidenceCount)}
            detail="Canonical claim-scoped Registry evidence objects represented by the claim-scoped evidence universe."
          />
        </div>

        {inventory ? (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            <Metric
              label="Registered Evidence"
              value={formatValue(inventory.total_registered_evidence)}
              detail="Unique claim-scoped Registry evidence objects represented in the canonical claim-scoped evidence universe."
            />
            <Metric
              label="Providers"
              value={formatValue(inventory.providers.length)}
              detail="Providers with explicit provider attribution on at least one claim-scoped evidence object."
            />
            <Metric
              label="Explicit Currencies"
              value={formatValue(inventory.currencies.length)}
              detail="Distinct explicit account currency values retained by canonical Identity analytics."
            />
            <Metric
              label="Evidence Types in Claim"
              value={formatValue(inventory.evidence_types.length)}
              detail="Distinct canonical evidence classes registered in this specific claim snapshot."
            />
            <Metric
              label="Provider-Unattributed"
              value={formatValue(inventory.unattributed_provider_evidence_count)}
              detail="Registered evidence objects for which no explicit provider attribution was supplied."
            />
          </div>
        ) : null}

        {inventory?.providers.length ? (
          <div className="overflow-x-auto rounded-2xl border border-slate-200">
            <div className="border-b border-slate-200 bg-slate-50 px-5 py-4">
              <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
                Provider Attribution & Evidence Inventory
              </div>
              <div className="mt-1 text-sm text-slate-600">
                Canonical evidence objects are grouped by explicit provider attribution. Source context is retained separately and never inferred.
              </div>
            </div>
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="bg-white">
                <tr>
                  <th className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Provider / Source Context</th>
                  <th className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Registered Evidence</th>
                  <th className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Evidence Types</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {inventory.providers.map((provider) => (
                  <tr key={provider.provider}>
                    <td className="px-5 py-4 align-top">
                      <div className="font-semibold text-slate-950">{provider.provider}</div>
                      {provider.attribution_contexts.length ? (
                        <details className="mt-2 max-w-xl">
                          <summary className="cursor-pointer text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-500">
                            {formatCount(provider.attribution_contexts.length)} source {provider.attribution_contexts.length === 1 ? "context" : "contexts"}
                          </summary>
                          <div className="mt-2 space-y-2">
                            {provider.attribution_contexts.slice(0, 6).map((context, contextIndex) => (
                              <div key={`${provider.provider}-context-${contextIndex}`} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                                <div className="mb-2 flex items-center justify-between gap-2">
                                  <span className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Source Context {contextIndex + 1}</span>
                                  <span className="rounded-full border border-slate-200 bg-white px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.08em] text-slate-500">Explicit</span>
                                </div>
                                <div className="grid gap-2 sm:grid-cols-2">
                                  {providerContextEntries(context).map(([label, contextValue]) => (
                                    <div key={`${provider.provider}-${contextIndex}-${label}`} className="rounded-lg border border-slate-200 bg-white px-2.5 py-2">
                                      <div className="text-[8px] font-semibold uppercase tracking-[0.1em] text-slate-400">{label}</div>
                                      <div className="mt-0.5 break-words text-[11px] font-medium leading-4 text-slate-800">{contextValue}</div>
                                    </div>
                                  ))}
                                </div>
                              </div>
                            ))}
                            {provider.attribution_contexts.length > 6 ? (
                              <div className="text-[10px] text-slate-500">Showing the first 6 source contexts.</div>
                            ) : null}
                          </div>
                        </details>
                      ) : null}
                    </td>
                    <td className="px-5 py-4 align-top text-sm font-semibold text-slate-800">{formatValue(provider.evidence_count)}</td>
                    <td className="px-5 py-4 align-top">
                      <div className="flex flex-wrap gap-2">
                        {provider.evidence_types.map((typeRow) => (
                          <span key={`${provider.provider}-${typeRow.evidence_type}`} className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-700">
                            {labelize(typeRow.evidence_type)}: {formatCount(typeRow.count)}
                          </span>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}

        {inventory?.evidence_types.length ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
              Evidence Types Registered in This Claim
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              {inventory.evidence_types.map((typeRow) => (
                <span key={typeRow.evidence_type} className="rounded-full border border-blue-200 bg-blue-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-blue-800">
                  {labelize(typeRow.evidence_type)}: {formatCount(typeRow.count)}
                </span>
              ))}
            </div>
          </div>
        ) : null}

        <div className="rounded-2xl border border-blue-200 bg-blue-50 p-4 text-sm leading-6 text-blue-950">
          <div className="font-semibold">Evidence attribution boundary</div>
          <div className="mt-1">
            Account identities and environments are materialized from explicit
            account attributes. Provider totals count claim-scoped Registry objects
            only when provider attribution is explicit; TTL does not redistribute
            unattributed evidence across providers or accounts.
          </div>
        </div>

        {computed && accountRows.length ? (
          <div className="overflow-x-auto rounded-2xl border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <th className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Account
                  </th>
                  <th className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Environment
                  </th>
                  <th className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Operating State
                  </th>
                  <th className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Provider
                  </th>
                  <th className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Platform / Server
                  </th>
                  <th className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Currency
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {accountRows.map((row, index) => (
                  <tr
                    key={`${row.accountId ?? row.accountName ?? "account"}-${row.environment ?? ""}-${row.operatingState ?? ""}-${index}`}
                  >
                    <td className="px-5 py-4 align-top">
                      <div className="font-semibold text-slate-950">
                        {row.accountNameValues.length ? row.accountNameValues.join(" · ") : row.accountName ?? "Account name not supplied"}
                      </div>
                      <div className="mt-1 font-mono text-xs text-slate-500">
                        {row.accountId ?? "Account ID not supplied"}
                      </div>
                    </td>
                    <td className="px-5 py-4 align-top">
                      {row.environmentValues.length ? (
                        <div className="flex flex-wrap gap-2">
                          {row.environmentValues.map((environment, environmentIndex) => (
                            <span
                              key={`${row.accountId ?? row.accountName ?? "account"}-${environment}-${environmentIndex}`}
                              className="inline-flex rounded-full border border-blue-200 bg-blue-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.1em] text-blue-800"
                            >
                              {environment}
                            </span>
                          ))}
                        </div>
                      ) : row.environment ? (
                        <span className="inline-flex rounded-full border border-blue-200 bg-blue-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.1em] text-blue-800">
                          {row.environment}
                        </span>
                      ) : (
                        <span className="text-sm text-slate-500">
                          Environment not separately supplied
                        </span>
                      )}
                    </td>
                    <td className="px-5 py-4 align-top">
                      {row.operatingStateValues.length ? (
                        <div className="flex flex-wrap gap-2">
                          {row.operatingStateValues.map((operatingState, operatingStateIndex) => (
                            <span
                              key={`${row.accountId ?? row.accountName ?? "account"}-${operatingState}-${operatingStateIndex}`}
                              className="inline-flex rounded-full border border-slate-300 bg-slate-100 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-800"
                            >
                              {operatingState}
                            </span>
                          ))}
                        </div>
                      ) : (
                        <span className="text-sm text-slate-500">
                          State not separately supplied
                        </span>
                      )}
                    </td>
                    <td className="px-5 py-4 align-top text-sm text-slate-700">
                      {row.providerName ?? "Not separately supplied"}
                    </td>
                    <td className="px-5 py-4 align-top text-sm text-slate-700">
                      <div>
                        {row.providerPlatform ?? "Platform not separately supplied"}
                      </div>
                      <div className="mt-1 text-xs text-slate-500">
                        {row.brokerServer ?? "Server not separately supplied"}
                      </div>
                    </td>
                    <td className="px-5 py-4 align-top text-sm font-semibold text-slate-800">
                      {row.accountCurrencyValues.length ? row.accountCurrencyValues.join(" · ") : "Not separately supplied"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : computed ? (
          <div className="rounded-2xl border border-amber-200 bg-amber-50 px-5 py-4 text-sm leading-6 text-amber-900">
            DAS reported a computed account-environment output, but no account
            environment/state association could be rendered from the materialized value.
          </div>
        ) : (
          <div className="rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4 text-sm leading-6 text-slate-700">
            No explicit account environment/state association is currently materialized.
            Provider evidence and claim evidence-type inventory may still be available above.
          </div>
        )}

        {!explicitState ? (
          <div className="text-xs leading-5 text-amber-700">
            The snapshot supplied an output value without an explicit canonical
            output state, so the UI will not infer COMPUTED.
          </div>
        ) : null}
      </div>
    </details>
  );
}


type AuthorityObservationRow = {
  source: string | null;
  accountName: string | null;
  accountId: string | null;
  authority: string;
};

function readAuthorityObservationRows(value: unknown): AuthorityObservationRow[] {
  const rawItems = Array.isArray(value) ? value : value == null ? [] : [value];
  const rows: AuthorityObservationRow[] = [];

  for (const item of rawItems) {
    if (!isRecord(item)) continue;

    const source =
      readStringField(item.source) ??
      readStringField(item.source_type) ??
      readStringField(item.authority_source);

    const accountNameValues = readStringValues(
      item,
      "account_name_values",
      "accountNameValues",
      "account_name",
      "accountName",
      "broker_account_name",
      "brokerAccountName",
      "name",
      "display_name",
      "displayName",
    );
    const accountName = accountNameValues.length
      ? accountNameValues.join(" · ")
      : null;

    const accountId =
      readStringField(item.account_id) ??
      readStringField(item.accountId) ??
      readStringField(item.broker_account_id) ??
      readStringField(item.provider_account_id) ??
      readStringField(item.id) ??
      readStringField(item.number) ??
      readStringField(item.login);

    const authorityValue =
      item.authority ??
      item.permission ??
      item.permissions ??
      item.role ??
      item.account_permissions;

    const authorityValues = Array.isArray(authorityValue)
      ? authorityValue.filter(
          (entry): entry is string =>
            typeof entry === "string" && entry.trim().length > 0,
        )
      : authorityValue == null
        ? []
        : [String(authorityValue)];

    for (const authority of authorityValues) {
      const normalizedAuthority = displayValue(authority);
      if (!normalizedAuthority) continue;
      if (!accountName && !accountId) continue;

      rows.push({
        source,
        accountName,
        accountId,
        authority: normalizedAuthority,
      });
    }
  }

  const deduplicated = new Map<string, AuthorityObservationRow>();
  for (const row of rows) {
    const identity = row.accountId ?? row.accountName ?? "UNKNOWN_ACCOUNT";
    const key = `${row.source ?? "UNKNOWN_SOURCE"}::${identity}::${row.authority}`;
    if (!deduplicated.has(key)) {
      deduplicated.set(key, row);
    }
  }

  return Array.from(deduplicated.values()).sort((a, b) => {
    const sourceCompare = (a.source ?? "").localeCompare(b.source ?? "");
    if (sourceCompare !== 0) return sourceCompare;

    const accountCompare = (a.accountName ?? a.accountId ?? "").localeCompare(
      b.accountName ?? b.accountId ?? "",
    );
    if (accountCompare !== 0) return accountCompare;

    return a.authority.localeCompare(b.authority);
  });
}

function AuthorityOutput({
  value,
  stateValue,
  computed,
  explicitState,
}: {
  value: unknown;
  stateValue: string;
  computed: boolean;
  explicitState: boolean;
}) {
  const rows = computed ? readAuthorityObservationRows(value) : [];
  const accountCount = new Set(
    rows.map((row) => row.accountId ?? row.accountName ?? "UNKNOWN_ACCOUNT"),
  ).size;

  return (
    <div className="md:col-span-2 xl:col-span-3 overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm">
      <div className="border-b border-slate-200 bg-slate-950 px-6 py-5 text-white">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-300">
              Account Context
            </div>
            <div className="mt-1 text-xl font-semibold tracking-tight">
              Authority &amp; Permissions
            </div>
            <div className="mt-1 text-sm text-slate-300">
              Explicit authority observations preserved by account and source.
            </div>
          </div>

          <div className="flex items-center gap-2">
            {computed ? (
              <span className="rounded-full border border-emerald-300/40 bg-emerald-400/10 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-emerald-200">
                {accountCount} {accountCount === 1 ? "ACCOUNT" : "ACCOUNTS"} OBSERVED
              </span>
            ) : null}
            <Badge
              value={stateValue}
              tone={
                stateValue === "COMPUTED"
                  ? "success"
                  : stateValue === "INSUFFICIENT" || stateValue === "UNKNOWN"
                    ? "warning"
                    : stateValue === "UNAVAILABLE"
                      ? "neutral"
                      : "info"
              }
            />
          </div>
        </div>
      </div>

      <div className="px-6 py-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">
              Explicit authority association
            </div>
            <div className="mt-1 text-xs leading-5 text-slate-600">
              Each row preserves the relationship between an observed account, its
              evidence source, and the explicitly supplied authority or permission.
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] font-medium uppercase tracking-[0.12em] text-slate-600">
            Source: DAS
          </div>
        </div>

        {computed && rows.length ? (
          <div className="max-h-[28rem] overflow-auto rounded-2xl border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="sticky top-0 z-10 bg-slate-50">
                <tr>
                  <th className="bg-slate-50 px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Source
                  </th>
                  <th className="bg-slate-50 px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Observed Account
                  </th>
                  <th className="bg-slate-50 px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Account ID
                  </th>
                  <th className="bg-slate-50 px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Explicit Authority
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {rows.map((row, index) => (
                  <tr key={`${row.accountId ?? row.accountName ?? "account"}-${row.authority}-${index}`}>
                    <td className="px-5 py-4 align-top">
                      <span className="inline-flex rounded-full border border-slate-300 bg-slate-100 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-700">
                        {displayValue(row.source ?? "Not supplied")}
                      </span>
                    </td>
                    <td className="px-5 py-4 align-top">
                      <div className="font-semibold text-slate-950">
                        {row.accountName ?? "Account name not supplied"}
                      </div>
                    </td>
                    <td className="px-5 py-4 align-top">
                      <div className="font-mono text-sm text-slate-700">
                        {row.accountId ?? "Account ID not supplied"}
                      </div>
                    </td>
                    <td className="px-5 py-4 align-top">
                      <div className="font-medium leading-6 text-slate-900">
                        {row.authority}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : computed ? (
          <div className="rounded-2xl border border-amber-200 bg-amber-50 px-5 py-4 text-sm leading-6 text-amber-900">
            DAS reported a computed authority output, but no account-associated
            authority observation could be rendered from the materialized value.
          </div>
        ) : (
          <div className="rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4 text-sm leading-6 text-slate-700">
            No canonical value displayed.
          </div>
        )}

        {!explicitState ? (
          <div className="mt-3 text-xs leading-5 text-amber-700">
            The snapshot supplied an output value without an explicit canonical output
            state, so the UI will not infer COMPUTED.
          </div>
        ) : null}
      </div>
    </div>
  );
}

type DASMeasurementDescriptor = {
  label?: string | null;
  source?: string | null;
  unit?: string | null;
  display_unit?: string | null;
  currency?: string | null;
  currency_source?: string | null;
  methodology?: string | null;
  required_inputs?: string[];
  source_evidence?: string[];
  limitations?: string[];
  visualization?: {
    kind?: string | null;
    x_field?: string | null;
    y_field?: string | null;
    label_field?: string | null;
    value_field?: string | null;
    unit?: string | null;
    display_unit?: string | null;
    currency?: string | null;
    source_system?: string | null;
  } | null;
};

type DASVisualizationDescriptor = NonNullable<DASMeasurementDescriptor['visualization']>;

function readDASVisualizationDescriptor(value: unknown): DASVisualizationDescriptor | null {
  if (!isRecord(value)) return null;
  return {
    kind: typeof value.kind === 'string' ? value.kind : null,
    x_field: typeof value.x_field === 'string' ? value.x_field : null,
    y_field: typeof value.y_field === 'string' ? value.y_field : null,
    label_field: typeof value.label_field === 'string' ? value.label_field : null,
    value_field: typeof value.value_field === 'string' ? value.value_field : null,
    unit: typeof value.unit === 'string' ? value.unit : null,
    display_unit: typeof value.display_unit === 'string' ? value.display_unit : null,
    currency: typeof value.currency === 'string' ? value.currency : null,
    source_system: typeof value.source_system === 'string' ? value.source_system : null,
  };
}

function resolveDASReportingCurrency(analytics: UCSClaimResponse["state"]["analytics"] | undefined): string | null {
  const direct = analytics?.domain_output_metadata;
  if (!direct || typeof direct !== "object") return null;
  for (const metadata of Object.values(direct)) {
    if (!isRecord(metadata)) continue;
    const currency = metadata["currency"];
    if (typeof currency === "string" && currency.trim()) {
      return currency.trim().toUpperCase();
    }
  }
  return null;
}

function readDASOutputMeasurement(
  analytics: UCSClaimResponse["state"]["analytics"] | undefined,
  key: string,
): DASMeasurementDescriptor | null {
  const metadata = analytics?.domain_output_metadata;
  if (metadata && typeof metadata === "object") {
    const direct = metadata[key];
    if (isRecord(direct)) {
      return {
        label: typeof direct.label === "string" && direct.label.trim()
          ? direct.label.trim()
          : null,
        source: typeof direct.source === "string" && direct.source.trim()
          ? direct.source.trim()
          : null,
        unit: typeof direct.unit === "string" ? direct.unit : null,
        display_unit: typeof direct.display_unit === "string" ? direct.display_unit : null,
        currency: typeof direct.currency === "string" && direct.currency.trim()
          ? direct.currency.trim().toUpperCase()
          : null,
        currency_source: typeof direct.currency_source === "string" ? direct.currency_source : null,
        methodology: typeof direct.methodology === "string" ? direct.methodology : null,
        required_inputs: Array.isArray(direct.required_inputs) ? direct.required_inputs.map(displayInstitutionalSystemValue) : [],
        source_evidence: Array.isArray(direct.source_evidence) ? direct.source_evidence.map(displayInstitutionalSystemValue) : [],
        limitations: Array.isArray(direct.limitations) ? direct.limitations.map(displayInstitutionalSystemValue) : [],
        visualization: readDASVisualizationDescriptor(
          (direct as unknown as Record<string, unknown>)["visualization"],
        ),
      };
    }
    const normalized = normalizeOutputKey(key);
    const normalizedDirect = metadata[normalized];
    if (isRecord(normalizedDirect)) {
      return {
        label: typeof normalizedDirect.label === "string" && normalizedDirect.label.trim()
          ? normalizedDirect.label.trim()
          : null,
        source: typeof normalizedDirect.source === "string" && normalizedDirect.source.trim()
          ? normalizedDirect.source.trim()
          : null,
        unit: typeof normalizedDirect.unit === "string" ? normalizedDirect.unit : null,
        display_unit: typeof normalizedDirect.display_unit === "string" ? normalizedDirect.display_unit : null,
        currency: typeof normalizedDirect.currency === "string" && normalizedDirect.currency.trim()
          ? normalizedDirect.currency.trim().toUpperCase()
          : null,
        currency_source: typeof normalizedDirect.currency_source === "string" ? normalizedDirect.currency_source : null,
        methodology: typeof normalizedDirect.methodology === "string" ? normalizedDirect.methodology : null,
        required_inputs: Array.isArray(normalizedDirect.required_inputs) ? normalizedDirect.required_inputs.map(displayInstitutionalSystemValue) : [],
        source_evidence: Array.isArray(normalizedDirect.source_evidence) ? normalizedDirect.source_evidence.map(displayInstitutionalSystemValue) : [],
        limitations: Array.isArray(normalizedDirect.limitations) ? normalizedDirect.limitations.map(displayInstitutionalSystemValue) : [],
        visualization: readDASVisualizationDescriptor(
          (normalizedDirect as unknown as Record<string, unknown>)["visualization"],
        ),
      };
    }
  }

  const currency = resolveDASReportingCurrency(analytics);
  const fallback: Record<string, DASMeasurementDescriptor> = {
    claim_count: { unit: "COUNT", display_unit: "count" },
    evidence_record_count: { unit: "COUNT", display_unit: "count" },
    verification_result_count: { unit: "COUNT", display_unit: "count" },
    audit_coverage: { unit: "RATE", display_unit: "%" },
    account_identity_evidence_coverage: { unit: "RATE", display_unit: "%" },
    authentication_access_coverage: { unit: "RATE", display_unit: "%" },
    broker_provider_verification_coverage: { unit: "RATE", display_unit: "%" },
    operational_activity_monitoring_coverage: { unit: "RATE", display_unit: "%" },
    account_control_coverage: { unit: "RATE", display_unit: "%" },
    system_control_evidence_coverage: { unit: "RATE", display_unit: "%" },
    compliance_evidence_completeness: { unit: "RATE", display_unit: "%" },
    evidence_record_coverage: { unit: "RATE", display_unit: "%" },
    excluded_evidence_rate: { unit: "RATE", display_unit: "%" },
    provenance_coverage: { unit: "RATE", display_unit: "%" },
    hash_coverage: { unit: "RATE", display_unit: "%" },
    evidence_integrity_coverage: { unit: "RATE", display_unit: "%" },
    consistency: { unit: "RATE", display_unit: "%" },
    integrity_alerts: { unit: "COUNT", display_unit: "count" },
    required_pillar_coverage: { unit: "RATE", display_unit: "%" },
    supporting_pillar_coverage: { unit: "RATE", display_unit: "%" },
    cross_pillar_coverage: { unit: "RATE", display_unit: "%" },
    identity_analytics_coverage: { unit: "RATE", display_unit: "%" },
    financial_analytics_coverage: { unit: "RATE", display_unit: "%" },
    trading_analytics_coverage: { unit: "RATE", display_unit: "%" },
    risk_analytics_coverage: { unit: "RATE", display_unit: "%" },
    governance_analytics_coverage: { unit: "RATE", display_unit: "%" },
    analytical_coverage: { unit: "RATE", display_unit: "%" },
    verification_coverage: { unit: "RATE", display_unit: "%" },
    evidence_coverage: { unit: "RATE", display_unit: "%" },
    material_gap_count: { unit: "COUNT", display_unit: "count" },
    verification_gap_count: { unit: "COUNT", display_unit: "count" },
    diligence_completeness_state: { unit: "STATUS", display_unit: "status" },
    dependency_materialization_coverage: { unit: "RATE", display_unit: "%" },
    verified_required_pillar_count: { unit: "COUNT", display_unit: "count" },
    tvs_verification_breadth: { unit: "RATE", display_unit: "%" },
    tvs_verification_quality: { unit: "STATUS", display_unit: "status" },
    lowest_tvs_verification_band: { unit: "STATUS", display_unit: "status" },
    critical_verification_exception_count: { unit: "COUNT", display_unit: "count" },
    audit_integrity_coverage: { unit: "RATE", display_unit: "%" },
    primary_dd_risk_driver: { unit: "STATUS", display_unit: "driver" },
    evidence_class_coverage: { unit: "RATE", display_unit: "%" },
    control_perimeter_coverage: { unit: "RATE", display_unit: "%" },
    access_authority_coverage: { unit: "RATE", display_unit: "%" },
    operational_environment_coverage: { unit: "RATE", display_unit: "%" },
    governance_record_coverage: { unit: "RATE", display_unit: "%" },
    activity_class_coverage: { unit: "RATE", display_unit: "%" },
    control_coverage: { unit: "RATE", display_unit: "%" },
    governed_activity_count: { unit: "COUNT", display_unit: "count" },
    order_activity: { unit: "COUNT", display_unit: "count" },
    execution_activity: { unit: "COUNT", display_unit: "count" },
    trade_activity: { unit: "COUNT", display_unit: "count" },
    deal_activity: { unit: "COUNT", display_unit: "count" },
    position_activity: { unit: "COUNT", display_unit: "count" },
    leverage: { unit: "RATIO", display_unit: "ratio" },
    margin_utilization: { unit: "RATIO", display_unit: "ratio" },
    margin_headroom: { unit: "CURRENCY", display_unit: "currency", currency },
    leverage_utilization: { unit: "RATIO", display_unit: "ratio" },
    margin_stress: { unit: "RATIO", display_unit: "ratio" },
    capital_efficiency: { unit: "RATIO", display_unit: "ratio" },
    concentration: { unit: "RATIO", display_unit: "ratio" },
    position_concentration: { unit: "RATIO", display_unit: "ratio" },
    exposure: { unit: "CURRENCY", display_unit: "currency", currency },
    gross_exposure: { unit: "CURRENCY", display_unit: "currency", currency },
    net_exposure: { unit: "CURRENCY", display_unit: "currency", currency },
    open_position_count: { unit: "COUNT", display_unit: "count" },
    exposure_utilization: { unit: "RATIO", display_unit: "ratio" },
    unrealized_pnl: { unit: "CURRENCY", display_unit: "currency", currency },
    holding_duration: { unit: "SECONDS", display_unit: "seconds" },
    position_turnover: { unit: "RATIO", display_unit: "ratio" },
    mark_to_market: { unit: "CURRENCY", display_unit: "currency", currency },
    price_validation: { unit: "RATE", display_unit: "%" },
    spread: { unit: "PRICE_DELTA", display_unit: "price delta" },
    bid_ask_quality: { unit: "RATE", display_unit: "%" },
    margin: { unit: "CURRENCY", display_unit: "currency", currency },
    buying_power: { unit: "CURRENCY", display_unit: "currency", currency },

    // Institutional Risk series fallbacks: series must inherit the same
    // presentation unit as their scalar analytical counterparts so the UI
    // never degrades to "UNIT · STATE" when metadata is sparse.
    exposure_series: { unit: "CURRENCY", display_unit: "currency", currency },
    gross_exposure_series: { unit: "CURRENCY", display_unit: "currency", currency },
    net_exposure_series: { unit: "CURRENCY", display_unit: "currency", currency },
    leverage_series: { unit: "RATIO", display_unit: "ratio" },
    capital_to_exposure_series: { unit: "RATIO", display_unit: "ratio" },
    margin_series: { unit: "CURRENCY", display_unit: "currency", currency },
    margin_utilization_series: { unit: "RATIO", display_unit: "ratio" },
    margin_headroom_series: { unit: "CURRENCY", display_unit: "currency", currency },
    margin_stress_series: { unit: "RATIO", display_unit: "ratio" },
    net_to_gross_exposure_ratio: { unit: "RATIO", display_unit: "ratio" },
    concentration_series: { unit: "RATIO", display_unit: "ratio" },
    drawdown_series: { unit: "CURRENCY", display_unit: "currency", currency },
    rolling_drawdown: { unit: "CURRENCY", display_unit: "currency", currency },
  };
  return fallback[normalizeOutputKey(key)] ?? null;
}

function humanizeDASUnit(unit: string): string {
  const labels: Record<string, string> = {
    CURRENCY: "currency", RATIO: "ratio", RATE: "%", COUNT: "count",
    SECONDS: "seconds", MILLISECONDS: "milliseconds", PRICE_DELTA: "price delta", PRICE_QUOTE: "price quote", STATUS: "status",
  };
  return labels[unit.trim().toUpperCase()] ?? displayValue(unit);
}

function parseTVSVerificationQuality(value: unknown): Array<{ band: string; count: number }> {
  const normaliseBand = (band: string) =>
    band.trim().toUpperCase().replace(/[_-]+/g, " ");

  if (Array.isArray(value)) {
    const counts = new Map<string, number>();
    value.forEach((item) => {
      if (!isRecord(item)) return;
      const band =
        readStringField(item.band) ??
        readStringField(item.status) ??
        readStringField(item.quality) ??
        readStringField(item.label);
      const countValue = item.count ?? item.value ?? item.observation_count;
      const count =
        typeof countValue === "number"
          ? countValue
          : typeof countValue === "string" && Number.isFinite(Number(countValue))
            ? Number(countValue)
            : null;
      if (!band || count === null) return;
      const key = normaliseBand(band);
      counts.set(key, (counts.get(key) ?? 0) + count);
    });
    return Array.from(counts, ([band, count]) => ({ band, count }));
  }

  if (isRecord(value)) {
    const candidate = value.bands ?? value.distribution ?? value.observations ?? value.quality;
    if (candidate !== value) {
      const parsed = parseTVSVerificationQuality(candidate);
      if (parsed.length) return parsed;
    }
  }

  if (typeof value === "string") {
    const pattern = /(\d+(?:\.\d+)?)\s+([A-Za-z][A-Za-z _-]*?)(?=\s*·|$)/g;
    const matches: Array<{ band: string; count: number }> = [];
    let match: RegExpExecArray | null;
    while ((match = pattern.exec(value)) !== null) {
      const count = Number(match[1]);
      const band = normaliseBand(match[2]);
      if (Number.isFinite(count) && band) {
        matches.push({ band, count });
      }
    }
    return matches;
  }

  return [];
}

function TVSVerificationQualityCardValue({ value }: { value: unknown }): ReactNode {
  const entries = parseTVSVerificationQuality(value);
  if (!entries.length) {
    return <div className="break-words text-2xl font-semibold leading-8 text-slate-950">{displayValue(value)}</div>;
  }

  const total = entries.reduce((sum, entry) => sum + entry.count, 0);
  const bandDescriptions: Record<string, string> = {
    TRUSTED: "Trusted verification states",
    LIMITED: "Limited verification states",
    DEVELOPING: "Developing verification states",
    UNAVAILABLE: "Unavailable verification states",
    INSUFFICIENT: "Insufficient verification states",
  };

  return (
    <div className="min-w-0">
      <div className="flex flex-wrap gap-2">
        {entries.map((entry) => (
          <div
            key={entry.band}
            className="min-w-[96px] flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5"
          >
            <div className="text-[9px] font-semibold uppercase tracking-[0.1em] text-slate-500">
              {displayValue(entry.band)}
            </div>
            <div className="mt-1 text-xl font-semibold leading-6 tabular-nums text-slate-950">
              {formatCount(entry.count)}
            </div>
            <div className="mt-0.5 text-[9px] leading-4 text-slate-400">
              {bandDescriptions[entry.band] ?? "Verification states"}
            </div>
          </div>
        ))}
      </div>
      <div className="mt-2 text-[9px] leading-4 text-slate-500">
        {formatCount(total)} materialized lower-pillar verification states represented across the reported TVS quality bands.
      </div>
    </div>
  );
}

function formatDASMeasurementValue(
  value: unknown,
  measurement: DASMeasurementDescriptor | null,
): ReactNode {
  if (value === null || value === undefined || value === "") return <span className="text-slate-500">No canonical value displayed</span>;
  if (!measurement || typeof value !== "number") return <span className="break-words">{renderUnknown(value)}</span>;
  const unit = measurement.unit?.trim().toUpperCase() ?? "";
  const currency = measurement.currency?.trim().toUpperCase();

  if (unit === "CURRENCY" && currency) {
    try {
      return (
        <span className="inline-flex max-w-full flex-wrap items-baseline gap-x-2 gap-y-1">
          <span>{new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 2 }).format(value)}</span>
          <span className="text-xs font-medium uppercase tracking-[0.1em] text-slate-500">{currency}</span>
        </span>
      );
    } catch {
      return <span>{value} {currency}</span>;
    }
  }
  if (unit === "CURRENCY") return <span>{value}</span>;
  if (unit === "RATE") return <span>{(value * 100).toFixed(2)}%</span>;
  if (unit === "RATIO") {
    return <span>{new Intl.NumberFormat("en-US", { minimumFractionDigits: value !== 0 && Math.abs(value) < 1 ? 4 : 2, maximumFractionDigits: 6 }).format(value)}</span>;
  }
  if (unit === "COUNT") return <span>{new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(value)}</span>;
  if (unit === "SECONDS") {
    return <span>{formatDuration(value)}<span className="sr-only"> seconds</span></span>;
  }
  return <span>{new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 }).format(value)}</span>;
}

function DASMeasurementBadges({ measurement }: { measurement: DASMeasurementDescriptor | null }) {
  if (!measurement?.unit) return null;
  return (
    <div className="mt-3 flex flex-wrap gap-2">
      <span className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
        {humanizeDASUnit(measurement.unit)}
      </span>
      {measurement.currency ? (
        <span className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
          {measurement.currency}
        </span>
      ) : null}
    </div>
  );
}

function lifecycleTone(
  value: string,
): "neutral" | "success" | "warning" | "danger" | "info" {
  const normalized = value.toUpperCase();
  if (normalized === "LOCKED" || normalized === "PUBLISHED") {
    return "success";
  }
  if (normalized === "VERIFIED") {
    return "info";
  }
  if (normalized === "DRAFT") {
    return "warning";
  }
  return "neutral";
}

function displayValue(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string") return formatDisplayText(value);
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value) || isRecord(value)) return formatUnknownScalar(value);
  return String(value);
}

function labelize(value: string): string {
  const text = displayValue(value)
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  return text.replace(/\b\w/g, (match) => match.toUpperCase());
}

function compactInstitutionalToken(value: unknown): string {
  const raw = String(value ?? "").trim();
  const normalized = raw.toUpperCase();
  const aliases: Record<string, string> = {
    PUBLISHED_OR_LOCKED_AND_PUBLIC_VISIBILITY: "Published/Locked + Public visibility",
    CLAIM_LEVEL_CONTRIBUTION_ONLY: "Claim-level only",
    PUBLISHED_OR_LOCKED_AND_PUBLIC: "Published/Locked + Public",
    CLAIM_INTELLIGENCE_STATE: "Claim Intelligence state",
    MATERIALIZED_BUT_LIMITED: "Materialized but limited",
    NOT_MATERIALIZED: "Not materialized",
    NO_PRIOR_GOVERNED_TRUST_STATE: "No prior governed state",
    INSUFFICIENT_HISTORY: "Insufficient history",
    REVIEW_RECOMMENDED: "Review recommended",
    NO_HISTORY: "No historical state",
    NOT_ESTABLISHED: "Not established",
    STATE_NOT_MATERIALIZED: "State not materialized",
  };
  return aliases[normalized] ?? labelize(raw);
}

type AuthorityBasisView = {
  authority_type?: string | null;
  source_id?: string | null;
  source_name?: string | null;
  basis?: string | null;
  contract_id?: string | null;
  jurisdiction?: string | null;
  effective_from?: string | null;
  effective_to?: string | null;
  scope_description?: string | null;
  authority_weight?: number | string | null;
  independent?: boolean;
  limitations?: string[];
};

type AuthorityMaterializationView = {
  materialized?: boolean;
  status?: string | null;
  authority_bases?: unknown;
};

function readAuthorityMaterialization(
  state: UCSClaimResponse["state"] | null | undefined,
): AuthorityMaterializationView | null {
  if (!state) {
    return null;
  }

  const source = state as unknown as Record<string, unknown>;
  const governanceMetadata = readRecord(source.governance_metadata);
  const governanceState = readRecord(source.governance_state);
  const stateMetadata = readRecord(source.metadata);

  const candidates = [
    source.authority_materialization,
    governanceMetadata?.authority_materialization,
    governanceState?.authority_materialization,
    stateMetadata?.authority_materialization,
  ];

  for (const candidate of candidates) {
    if (isRecord(candidate)) {
      return {
        materialized:
          typeof candidate.materialized === "boolean"
            ? candidate.materialized
            : undefined,
        status:
          typeof candidate.status === "string"
            ? candidate.status
            : candidate.status == null
              ? null
              : String(candidate.status),
        authority_bases: candidate.authority_bases,
      };
    }
  }

  return null;
}

function readAuthorityBases(value: unknown): AuthorityBasisView[] {
  const raw = Array.isArray(value)
    ? value
    : isRecord(value)
      ? [value]
      : [];

  return raw.filter(isRecord).map((item) => ({
    authority_type: readStringField(item.authority_type),
    source_id: readStringField(item.source_id),
    source_name: readStringField(item.source_name),
    basis: readStringField(item.basis),
    contract_id: readStringField(item.contract_id),
    jurisdiction: readStringField(item.jurisdiction),
    effective_from: readStringField(item.effective_from),
    effective_to: readStringField(item.effective_to),
    scope_description: readStringField(item.scope_description),
    authority_weight:
      typeof item.authority_weight === "number" ||
      typeof item.authority_weight === "string"
        ? item.authority_weight
        : null,
    independent: Boolean(item.independent),
    limitations: Array.isArray(item.limitations)
      ? item.limitations.filter(
          (item): item is string => typeof item === "string",
        )
      : [],
  }));
}

function summarizeAuthorityBasisField(
  bases: AuthorityBasisView[],
  field:
    | "jurisdiction"
    | "contract_id"
    | "scope_description"
    | "effective_from"
    | "effective_to",
): string | null {
  const values = Array.from(
    new Set(
      bases
        .map((basis) => basis[field])
        .filter((value): value is string =>
          typeof value === "string" && value.trim().length > 0,
        )
        .map((value) => value.trim()),
    ),
  );

  return values.length ? values.join(" · ") : null;
}

function readStringField(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function readRecord(value: unknown): Record<string, unknown> | null {
  return isRecord(value) ? value : null;
}

function isRecord(
  value: unknown,
): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isIsoDateTimeString(value: string): boolean {
  const trimmed = value.trim();
  return (
    /^\d{4}-\d{2}-\d{2}$/.test(trimmed) ||
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$/.test(trimmed)
  );
}

function isDateTimeLikeString(value: string): boolean {
  const trimmed = value.trim();

  return (
    /^\d{4}-\d{2}-\d{2}$/.test(trimmed) ||
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$/.test(trimmed) ||
    /^\d{10,13}$/.test(trimmed)
  );
}

function renderUnknown(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "Not available";
  }

  if (typeof value === "string") {
    if (isIsoDateTimeString(value)) {
      return formatDateTime(value);
    }
    return displayValue(value);
  }

  if (
    typeof value === "number" ||
    typeof value === "boolean"
  ) {
    return String(value);
  }

  if (Array.isArray(value)) {
    return value.map(renderUnknown).join(" · ");
  }

  if (isRecord(value)) {
    return Object.entries(value)
      .map(([key, item]) => `${labelize(key)}: ${renderUnknown(item)}`)
      .join("\n");
  }

  return String(value);
}
