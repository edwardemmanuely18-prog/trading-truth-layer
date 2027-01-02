import { notFound } from "next/navigation";

import {
  V2AnalyticalVisualization,
  V2AnalyticalVisualizationGallery,
} from "@/components/claim-operations/V2AnalyticalVisualizations";
import PublicRelationshipIntelligence from "@/components/public-verification/PublicRelationshipIntelligence";
import PublicArtifactIntegrityCheck from "@/components/public-verification/PublicArtifactIntegrityCheck";
import { formatPublicDateValue, normalizePublicLabelSource } from "@/lib/ptl-public-display";

interface PageProps {
  params: Promise<{ certificateId: string }>;
}

type GovernanceRecord = {
  id?: number | null;
  record_type: string;
  status: string;
  title?: string | null;
  summary?: string | null;
  reason?: string | null;
  outcome?: string | null;
  parent_record_id?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
  resolved_at?: string | null;
  professional_attribution?: {
    name?: string | null;
    title?: string | null;
    organization?: string | null;
    type?: string | null;
    independence_status?: string | null;
  };
  review_assessment?: {
    assessment?: string | null;
    confidence?: number | null;
  };
};

type VerificationResponse = {
  certificate_id: string;
  verification_record_status: string;
  artifact_verification_status: string;
  claim: {
    claim_id: number | null;
    claim_type: string;
    name: string;
    institutional_question: string;
    purpose: string;
    // Optional public projection of the question submitted through the claim form.
    // The canonical TTL institutional question remains the authoritative Plane A question.
    submitted_question?: string | null;
    user_question?: string | null;
    authored_question?: string | null;
    authoring_question?: string | null;
    claim_specific_question?: string | null;
    authoring_contract?: Record<string, unknown> | null;
    version: number;
    root_claim_id: number | null;
    parent_claim_id: number | null;
    claim_hash: string | null;
  };
  lifecycle: {
    status: string;
    visibility: string;
    verified_at: string | null;
    published_at: string | null;
    locked_at: string | null;
  };
  scope: {
    period_start: string | null;
    period_end: string | null;
    asset_classes: string[];
    symbols: string[];
    strategies: string[];
    currencies: string[];
    jurisdictions: string[];
    evidence_types: string[];
  };
  evidence_basis: {
    evidence_count: number;
    evidence_type_count: number;
    source_count: number;
    coverage_ratio: number | null;
    required_coverage_ratio: number | null;
    quality: string | null;
  };
  claim_outputs?: {
    claim_type: string;
    contract_version: string | null;
    scope: string;
    selection_basis: string;
    computed: Array<{
      key: string;
      label: string;
      value: unknown;
      source_system: "DAS" | "TPS" | string;
      domain: string;
      methodology: string;
      required_inputs: string[];
      source_evidence: string[];
      unit?: string | null;
      display_unit?: string | null;
      currency?: string | null;
      currency_source?: string | null;
      measurement?: {
        unit?: string | null;
        display_unit?: string | null;
        currency?: string | null;
        currency_source?: string | null;
      } | null;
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
    }>;
    computed_count: number;
    declared_count: number;
    analytical_coverage_ratio: number | null;
    unavailable: Array<{
      key: string;
      label: string;
      source_system: string;
      state: string;
      reason?: unknown;
      limitations?: string[];
    }>;
    unavailable_count: number;
    insufficient: Array<{
      key: string;
      label: string;
      source_system: string;
      state: string;
      reason?: unknown;
    }>;
    insufficient_count: number;
    not_applicable: Array<{
      key: string;
      label: string;
      source_system: string;
      state: string;
    }>;
    not_applicable_count: number;
    sources: string[];
    analytics_version: string | null;
    performance_version: string | null;
    registry_snapshot_id: string | null;
    measurement_metadata?: Record<
      string,
      {
        unit?: string | null;
        display_unit?: string | null;
        currency?: string | null;
        currency_source?: string | null;
      }
    > | null;
  };
  claim_intelligence?: {
    status?: string | null;
    claim_intelligence_status?: string | null;
    claim_type?: string | null;
    profile_version?: string | null;
    version?: string | null;
    contract_version?: string | null;
    confidence?: string | number | null;
    institutional_verdict?: string | null;
    intelligence_summary?: string | null;
    decision_dimensions?: Array<Record<string, unknown>>;
    analytical_interpretations?: Array<Record<string, unknown>>;
    findings?: Array<Record<string, unknown>>;
    strengths?: string[];
    limitations?: string[];
    observed_risks?: string[];
    observed_controls?: string[];
    recommendations?: string[];
    revalidation_implications?: string[];
    trust_contribution?: Record<string, unknown>;
    public_trust_posture?: Record<string, unknown>;
    analytics_intelligence?: {
      schema_version?: string | null;
      status?: string | null;
      counts?: {
        engine_interpretations?: number;
        engine_computed_interpretations?: number;
        engine_unavailable_interpretations?: number;
        engine_insufficient_interpretations?: number;
        declared_domain_outputs?: number;
        computed_domain_outputs?: number;
        source_metric_records?: number;
        source_metric_eligible_supporting?: number;
        source_metric_unmapped_candidates?: number;
        source_metric_mapped_but_excluded?: number;
        source_metric_mapping_incomplete?: number;
        source_metric_not_applicable?: number;
        source_metric_disclosed_eligible_values?: number;
        unclassified_interpretations?: number;
      };
      source_submitted_observations?: Array<{
        metric: string;
        title: string;
        state: string;
        value: unknown;
        unit?: string | null;
        owner_system: string;
        provenance_type: string;
        source?: string | null;
        measurement_period?: {
          start?: string | null;
          end?: string | null;
          semantics?: string | null;
        } | null;
        methodology?: string | null;
        methodology_version?: string | null;
        series_key?: string | null;
        environment_classification?: "TEST" | "STAGING" | "PRODUCTION" | "DEVELOPMENT" | null;
        synthetic_reference_data?: boolean;
        independently_verified?: boolean | null;
        verification_state?: string | null;
        limitations?: string[];
      }>;
      returned_source_observation_count?: number;
      source_observations_truncated?: boolean;
    };
  };
  relationships?: {
    materialization_status?: string | null;
    supports?: unknown[];
    consumed_by?: unknown[];
    depends_on?: unknown[];
    source_nodes?: Array<Record<string, unknown>>;
    processing_nodes?: Array<Record<string, unknown>>;
    institutional_consumers?: string[];
    relationship_edges?: Array<Record<string, unknown>>;
    relationship_summary?: string | null;
    verification_certificate?: string | null;
    intelligence_version?: string | null;
  };
  governance_history?: {
    materialization_status: string;
    record_count: number;
    generated_at?: string | null;
    audit_timeline: GovernanceRecord[];
    reviews: GovernanceRecord[];
    disputes: GovernanceRecord[];
    challenges: GovernanceRecord[];
    approvals: GovernanceRecord[];
  };
  verification: {
    certificate_id: string;
    state: string | null;
    band: string | null;
    score: number | null;
    maximum: number | null;
    version: string | null;
    generated_at: string | null;
    limitations: string[];
    notes: string[];
    component_states?: Record<string, string>;
    component_details?: Record<string, {
      assessment_state?: string | null;
      reason?: string | null;
      scoring_included?: boolean;
      canonical_score?: number | null;
      canonical_maximum?: number | null;
      neutral_baseline_points?: number | null;
      average_directional_contribution?: number | null;
      directional_contribution?: number | null;
      primary_assessment?: string | null;
      primary_confidence?: number | null;
      review_count?: number | null;
      scored_review_count?: number | null;
      active_disputes?: number | null;
      open_disputes?: number | null;
      resolved_disputes?: number | null;
      dismissed_disputes?: number | null;
      active_penalty?: number | null;
      approved_approvals?: number | null;
      approval_contribution?: number | null;
      active_challenges?: number | null;
      challenge_penalty?: number | null;
      details?: Record<string, unknown>;
      [key: string]: unknown;
    }>;
  };
  public_trust: {
    disclosure_class: string | null;
    reliance_class: string | null;
    portability: string | null;
    public_summary: string | null;
  };
  artifact: {
    certificate_identity: string;
    claim_hash: string | null;
    version: number;
    artifact_match_status: string;
    artifact_match_reason: string;
    signature_status: string;
    canonical_artifact_hash: string | null;
  };
  artifact_integrity: {
    verification_status: string;
    signature_valid: boolean;
    signing_key_trusted_at_issuance: boolean;
    signature_algorithm: string;
    manifest_sha256: string;
    content_sha256: string | null;
    byte_length: number | null;
    media_type: string | null;
    artifact_role: string;
    artifact_type?: string;
    artifact_version?: number;
    created_at: string | null;
    scope_notice: string;
  } | null;
  artifact_integrity_proofs?: Array<NonNullable<VerificationResponse["artifact_integrity"]>>;
  qr_gateway: {
    url: string;
    path: string;
    role: string;
    proof: string;
  };
  notices: string[];
};

const RAW_API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8001";

const NORMALIZED_API_BASE_URL = RAW_API_BASE_URL
  .replace(/\/+$/, "")
  .replace(/\/api$/i, "");

const API_BASE_URL = `${NORMALIZED_API_BASE_URL}/api`;

const PUBLIC_SITE_ORIGIN =
  process.env.NEXT_PUBLIC_SITE_URL?.replace(/\/+$/, "") ||
  (process.env.VERCEL_ENV === "production" ||
  process.env.NODE_ENV === "production"
    ? "https://www.tradingtruthlayer.com"
    : "http://localhost:3001");

async function loadVerification(certificateId: string): Promise<VerificationResponse> {
  const response = await fetch(
    `${API_BASE_URL}/public/verify/ucs/${encodeURIComponent(certificateId)}`,
    { cache: "no-store" },
  );

  if (response.status === 404) notFound();

  if (!response.ok) {
    throw new Error("TTL public verification service is unavailable.");
  }

  return (await response.json()) as VerificationResponse;
}

function display(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not available";
  return normalizePublicLabelSource(value)
    .replace(/\b(TVS|TPS|UCS|DAS)(?:[_ -]?V2)\b/gi, "$1")
    .replace(/\bTVS2[-_]/gi, "TVS-")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function dateValue(value: string | null): string {
  const formatted = formatPublicDateValue(value);
  return formatted === "Not supplied" ? "Not available" : formatted;
}

function observedPeriodValue(
  start: string | null,
  end: string | null,
): React.ReactNode {
  if (!start && !end) return "Not supplied";

  return (
    <span className="font-medium text-slate-800">
      {start ? dateValue(start) : "Not supplied"}
      <span className="mx-2 text-slate-400">→</span>
      {end ? dateValue(end) : "Not supplied"}
    </span>
  );
}

function ratio(value: number | null): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "Not supplied";
  }
  return `${(value * 100).toFixed(1)}%`;
}

function score(scoreValue: number | null, maximum: number | null): string {
  if (scoreValue === null || scoreValue === undefined) return "Not available";
  return maximum === null || maximum === undefined
    ? String(scoreValue)
    : `${scoreValue} / ${maximum}`;
}

function tags(values: string[]): React.ReactNode {
  if (!values.length) return <span className="text-slate-500">Not supplied</span>;
  return (
    <div className="flex flex-wrap gap-2">
      {values.map((value, index) => (
        <span
          key={`${value}-${index}`}
          className="rounded-full border border-slate-300 bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700"
        >
          {display(value)}
        </span>
      ))}
    </div>
  );
}

type PublicMeasurementDescriptor = {
  unit?: string | null;
  display_unit?: string | null;
  currency?: string | null;
  currency_source?: string | null;
};

const PUBLIC_TPS_MEASUREMENT_FALLBACKS: Record<
  string,
  Pick<PublicMeasurementDescriptor, "unit" | "display_unit">
> = {
  trade_count: { unit: "COUNT", display_unit: "count" },
  order_count: { unit: "COUNT", display_unit: "count" },
  execution_count: { unit: "COUNT", display_unit: "count" },
  deal_count: { unit: "COUNT", display_unit: "count" },
  position_count: { unit: "COUNT", display_unit: "count" },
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
  position_concentration: { unit: "RATIO", display_unit: "ratio" },
  position_turnover: { unit: "RATIO", display_unit: "ratio" },
  win_rate: { unit: "RATE", display_unit: "%" },
  loss_rate: { unit: "RATE", display_unit: "%" },
  fill_rate: { unit: "RATE", display_unit: "%" },
  unfilled_rate: { unit: "RATE", display_unit: "%" },
  partial_fill_rate: { unit: "RATE", display_unit: "%" },
  cancellation_rate: { unit: "RATE", display_unit: "%" },
  rejection_rate: { unit: "RATE", display_unit: "%" },
  order_execution_conversion: { unit: "RATE", display_unit: "%" },
  order_to_trade_conversion: { unit: "RATIO", display_unit: "ratio" },
  execution_trade_conversion: { unit: "RATIO", display_unit: "ratio" },
  deal_trade_conversion: { unit: "RATIO", display_unit: "ratio" },
  trade_duration: { unit: "SECONDS", display_unit: "seconds" },
  holding_duration: { unit: "SECONDS", display_unit: "seconds" },
  order_lifecycle_duration: { unit: "SECONDS", display_unit: "seconds" },
  execution_latency: { unit: "MILLISECONDS", display_unit: "milliseconds" },
  quote_freshness: { unit: "SECONDS", display_unit: "seconds" },
  trade_frequency: { unit: "COUNT_PER_DAY", display_unit: "count / day" },
  volatility: { unit: "RETURN_STDDEV", display_unit: "return standard deviation" },
  average_execution_price: { unit: "PRICE_QUOTE", display_unit: "price quote" },
  slippage: { unit: "PRICE_DELTA", display_unit: "price delta" },
  execution_price_context: { unit: "PRICE_DELTA", display_unit: "price delta" },
  execution_price_comparison: { unit: "PRICE_DELTA", display_unit: "price delta" },
  spread: { unit: "PRICE_DELTA", display_unit: "price delta" },
  spread_at_execution: { unit: "PRICE_DELTA", display_unit: "price delta" },
  valuation_reference: { unit: "PRICE_QUOTE", display_unit: "price quote" },
};

function normalizeOutputKey(key: string): string {
  return String(key ?? "")
    .trim()
    .replace(/\s+/g, "_")
    .replace(/-/g, "_")
    .toLowerCase();
}

function humanizeMeasurementUnit(unit: string): string {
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
  return labels[normalized] ?? display(unit);
}

function publicMeasurementForOutput(
  claimOutputs: NonNullable<VerificationResponse["claim_outputs"]>,
  output: NonNullable<VerificationResponse["claim_outputs"]>["computed"][number],
): PublicMeasurementDescriptor | null {
  const key = normalizeOutputKey(output.key);

  if (output.measurement) {
    return {
      unit: output.measurement.unit ?? null,
      display_unit: output.measurement.display_unit ?? null,
      currency: output.measurement.currency ?? null,
      currency_source: output.measurement.currency_source ?? null,
    };
  }

  if (
    typeof output.unit === "string" ||
    typeof output.display_unit === "string" ||
    typeof output.currency === "string"
  ) {
    return {
      unit: output.unit ?? null,
      display_unit: output.display_unit ?? null,
      currency: output.currency ?? null,
      currency_source: output.currency_source ?? null,
    };
  }

  const metadata = claimOutputs.measurement_metadata;
  if (metadata) {
    const direct = metadata[output.key] ?? metadata[key];
    if (direct) {
      return {
        unit: direct.unit ?? null,
        display_unit: direct.display_unit ?? null,
        currency: direct.currency ?? null,
        currency_source: direct.currency_source ?? null,
      };
    }
  }

  const fallback = PUBLIC_TPS_MEASUREMENT_FALLBACKS[key];
  return fallback
    ? { unit: fallback.unit, display_unit: fallback.display_unit }
    : null;
}

function structuredMetricText(value: unknown, depth = 0): string {
  if (value === null || value === undefined || value === "") {
    return "No canonical value";
  }

  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return display(value);
  }

  if (Array.isArray(value)) {
    if (!value.length) return "None recorded";
    return value
      .map((item) => structuredMetricText(item, depth + 1))
      .filter((item) => item && item !== "No canonical value" && item !== "None recorded")
      .join(" · ") || "None recorded";
  }

  if (isRecord(value)) {
    const entries = Object.entries(value).filter(
      ([, item]) => item !== null && item !== undefined && item !== "",
    );
    if (!entries.length) return "No canonical value";
    return entries
      .map(([key, item]) => `${display(key)}: ${structuredMetricText(item, depth + 1)}`)
      .join(" · ");
  }

  return String(value);
}

function formatStructuredMetric(value: unknown): React.ReactNode {
  // Keep a single deterministic host element for every JSON value shape.
  // Nested array/object values are rendered as readable text so SSR and the
  // first client render cannot disagree about wrapper/div nesting.
  return (
    <span className="break-words whitespace-pre-wrap [overflow-wrap:anywhere]">
      {structuredMetricText(value)}
    </span>
  );
}
function formatHumanDurationValue(value: number, unit: string): string {
  const normalized = unit.trim().toUpperCase();
  let seconds = value;
  if (normalized === "MILLISECONDS") seconds = value / 1000;
  else if (normalized === "MINUTES") seconds = value * 60;
  else if (normalized === "HOURS") seconds = value * 3600;
  else if (normalized === "DAYS") seconds = value * 86400;

  if (seconds >= 86400) return `${(seconds / 86400).toFixed(2)} days`;
  if (seconds >= 3600) return `${(seconds / 3600).toFixed(2)} hours`;
  if (seconds >= 60) return `${(seconds / 60).toFixed(2)} minutes`;
  if (normalized === "MILLISECONDS") return `${value.toFixed(2)} milliseconds`;
  return `${seconds.toFixed(2)} seconds`;
}

function formatPublicMetricValue(
  value: unknown,
  measurement: PublicMeasurementDescriptor | null,
): React.ReactNode {
  if (value === null || value === undefined || value === "") {
    return <span className="text-slate-500">No canonical value displayed</span>;
  }

  if (typeof value !== "number" && typeof value !== "string") {
    return formatStructuredMetric(value);
  }

  const scalar = typeof value === "string" ? display(value) : String(value);
  if (!measurement) return <span className="break-words">{scalar}</span>;

  const unit = measurement.unit?.trim().toUpperCase() ?? "";
  const displayUnitRaw =
    measurement.display_unit?.trim() || measurement.unit?.trim() || "";
  const displayUnit = humanizeMeasurementUnit(displayUnitRaw);

  if (unit === "CURRENCY" || measurement.currency) {
    const currency = measurement.currency?.trim().toUpperCase();
    if (currency && typeof value === "number") {
      try {
        return (
          <span className="inline-flex max-w-full flex-wrap items-baseline gap-x-2 gap-y-1">
            <span className="break-words">
              {new Intl.NumberFormat("en-US", {
                style: "currency",
                currency,
                maximumFractionDigits: 2,
              }).format(value)}
            </span>
            <span className="text-xs font-medium uppercase tracking-[0.1em] text-slate-500">
              {currency}
            </span>
          </span>
        );
      } catch {
        return <span className="break-words">{scalar} {currency}</span>;
      }
    }
    return <span className="break-words">{scalar}</span>;
  }

  if (
    unit === "RATE" ||
    displayUnit === "%" ||
    displayUnit.toLowerCase() === "percent"
  ) {
    if (typeof value === "number") return <span>{(value * 100).toFixed(2)}%</span>;
    return <span className="break-words">{scalar}</span>;
  }

  if (unit === "RATIO" || unit === "MULTIPLE") {
    const numericValue = Number(value);
    return (
      <span>
        {Number.isFinite(numericValue) ? numericValue.toFixed(2) : scalar}
        {displayUnit && displayUnit.toUpperCase() !== unit ? ` ${displayUnit}` : ""}
      </span>
    );
  }

  if (
    unit === "SECONDS" ||
    unit === "MILLISECONDS" ||
    unit === "MINUTES" ||
    unit === "HOURS" ||
    unit === "DAYS"
  ) {
    if (typeof value === "number") {
      return <span>{formatHumanDurationValue(value, unit)}</span>;
    }
    return (
      <span className="break-words">
        {scalar} <span className="text-sm font-medium text-slate-500">{displayUnit || unit.toLowerCase()}</span>
      </span>
    );
  }

  if (unit === "COUNT" || unit === "OBSERVATIONS" || unit === "INDEX") {
    if (typeof value === "number") {
      return (
        <span>
          {new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(value)}
          {displayUnit && displayUnit.toUpperCase() !== unit ? ` ${displayUnit}` : ""}
        </span>
      );
    }
    return <span className="break-words">{scalar}</span>;
  }

  if (displayUnit) {
    return (
      <span className="break-words">
        {scalar} <span className="text-sm font-medium text-slate-500">{displayUnit}</span>
      </span>
    );
  }

  return <span className="break-words">{scalar}</span>;
}

type PublicSourceReportedObservation = NonNullable<
  NonNullable<
    NonNullable<VerificationResponse["claim_intelligence"]>["analytics_intelligence"]
  >["source_submitted_observations"]
>[number];

type PublicSourceMetricSummary = {
  seriesKey: string;
  metric: string;
  title: string;
  source: string | null;
  unit: string | null;
  latest: PublicSourceReportedObservation;
  latestDetermined: boolean;
  observationCount: number;
  observations: PublicSourceReportedObservation[];
  periodStart: string | null;
  periodEnd: string | null;
  verificationState: string;
  valueAmbiguous: boolean;
  observedMinimum: number | null;
  observedMaximum: number | null;
  hasObservedRange: boolean;
  environmentClassifications: string[];
  syntheticReferenceData: boolean;
};

function publicObservationTimestamp(value: string | null | undefined): number | null {
  if (!value) return null;
  const raw = String(value).trim();
  if (!raw) return null;
  const numeric = Number(raw);
  const parsed = Number.isFinite(numeric)
    ? new Date(Math.abs(numeric) < 1e11 ? numeric * 1000 : numeric)
    : new Date(raw);
  const timestamp = parsed.getTime();
  return Number.isFinite(timestamp) ? timestamp : null;
}

function sourceReportedNumericValue(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value !== "string") return null;
  const raw = value.trim().replace(/,/g, "");
  const match = raw.match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?:\s*%?)$/);
  if (!match) return null;
  const parsed = Number(match[1]);
  return Number.isFinite(parsed) ? parsed : null;
}

function summarizeSourceReportedMetrics(
  observations: PublicSourceReportedObservation[],
): PublicSourceMetricSummary[] {
  type ObservationEntry = {
    observation: PublicSourceReportedObservation;
    timestamp: number | null;
    originalIndex: number;
  };
  type Group = {
    seriesKey: string;
    metric: string;
    title: string;
    source: string | null;
    unit: string | null;
    entries: ObservationEntry[];
    periodStart: string | null;
    periodStartTimestamp: number | null;
    periodEnd: string | null;
    periodEndTimestamp: number | null;
    verificationStates: Set<string>;
    reportedValueFingerprints: Set<string>;
    environmentClassifications: Set<string>;
    syntheticReferenceData: boolean;
  };
  const groups = new Map<string, Group>();

  for (const [originalIndex, observation] of observations.entries()) {
    const metric = String(observation.metric || observation.title || "source_metric").trim();
    const source = observation.source?.trim() || null;
    const unit = observation.unit?.trim() || null;
    // The backend fingerprint includes canonical metric definition, source,
    // unit, method/version, measurement dimension, period semantics and scope.
    // Fallback fields preserve safe separation for older public projections.
    const fallbackSeriesKey = [
      metric,
      source ?? "",
      unit ?? "",
      observation.methodology ?? "",
      observation.methodology_version ?? "",
    ].map((part) => String(part).trim().toLowerCase()).join("::");
    const seriesKey = String(observation.series_key || fallbackSeriesKey);
    const period = observation.measurement_period;
    const start = period?.start ?? null;
    const end = period?.end ?? null;
    const startTimestamp = publicObservationTimestamp(start);
    const endTimestamp = publicObservationTimestamp(end);
    const timestamp = endTimestamp ?? startTimestamp;
    const verificationState = String(
      observation.verification_state || (
        observation.independently_verified === true
          ? "INDEPENDENTLY_VERIFIED"
          : observation.independently_verified === false
            ? "NOT_INDEPENDENTLY_VERIFIED"
            : "NOT_ESTABLISHED"
      ),
    ).trim().toUpperCase();
    const environment = String(observation.environment_classification || "").trim().toUpperCase();
    const existing = groups.get(seriesKey);

    if (!existing) {
      groups.set(seriesKey, {
        seriesKey,
        metric,
        title: String(observation.title || observation.metric || "Source-reported metric"),
        source,
        unit,
        entries: [{ observation, timestamp, originalIndex }],
        periodStart: start,
        periodStartTimestamp: startTimestamp,
        periodEnd: end,
        periodEndTimestamp: endTimestamp,
        verificationStates: new Set([verificationState]),
        reportedValueFingerprints: new Set([JSON.stringify(observation.value)]),
        environmentClassifications: new Set(environment ? [environment] : []),
        syntheticReferenceData: observation.synthetic_reference_data === true,
      });
      continue;
    }

    existing.entries.push({ observation, timestamp, originalIndex });
    existing.verificationStates.add(verificationState);
    existing.reportedValueFingerprints.add(JSON.stringify(observation.value));
    if (environment) existing.environmentClassifications.add(environment);
    existing.syntheticReferenceData = existing.syntheticReferenceData || observation.synthetic_reference_data === true;

    if (startTimestamp !== null && (
      existing.periodStartTimestamp === null || startTimestamp < existing.periodStartTimestamp
    )) {
      existing.periodStart = start;
      existing.periodStartTimestamp = startTimestamp;
    } else if (!existing.periodStart && start) {
      existing.periodStart = start;
    }

    if (endTimestamp !== null && (
      existing.periodEndTimestamp === null || endTimestamp > existing.periodEndTimestamp
    )) {
      existing.periodEnd = end;
      existing.periodEndTimestamp = endTimestamp;
    } else if (!existing.periodEnd && end) {
      existing.periodEnd = end;
    }
    if (observation.title && timestamp !== null) existing.title = observation.title;
  }

  return Array.from(groups.values()).map((group) => {
    const dated = group.entries.filter((entry) => entry.timestamp !== null);
    const undated = group.entries.filter((entry) => entry.timestamp === null);
    const maxTimestamp = dated.length ? Math.max(...dated.map((entry) => entry.timestamp as number)) : null;
    const latestEntries = maxTimestamp === null
      ? []
      : dated.filter((entry) => entry.timestamp === maxTimestamp);
    const latestValueFingerprints = new Set(latestEntries.map((entry) => JSON.stringify(entry.observation.value)));
    const conflictingLatestTimestamp = latestValueFingerprints.size > 1;
    const valueAmbiguous = group.reportedValueFingerprints.size > 1 && (
      undated.length > 0 || maxTimestamp === null || conflictingLatestTimestamp
    );
    const latestDetermined = undated.length === 0 && maxTimestamp !== null && !conflictingLatestTimestamp;
    const latestEntry = latestEntries.length
      ? latestEntries[latestEntries.length - 1]
      : group.entries[0];
    const observationsSorted = [...group.entries].sort((left, right) => {
      if (left.timestamp === null && right.timestamp === null) return left.originalIndex - right.originalIndex;
      if (left.timestamp === null) return 1;
      if (right.timestamp === null) return -1;
      return left.timestamp - right.timestamp || left.originalIndex - right.originalIndex;
    }).map((entry) => entry.observation);
    const numericValues = group.entries.map((entry) => sourceReportedNumericValue(entry.observation.value));
    const allNumeric = numericValues.length > 0 && numericValues.every((value) => value !== null);
    const observedMinimum = allNumeric ? Math.min(...numericValues as number[]) : null;
    const observedMaximum = allNumeric ? Math.max(...numericValues as number[]) : null;
    const hasObservedRange = observedMinimum !== null && observedMaximum !== null && observedMinimum !== observedMaximum;

    return {
      seriesKey: group.seriesKey,
      metric: group.metric,
      title: group.title,
      source: group.source,
      unit: group.unit,
      latest: latestEntry.observation,
      latestDetermined,
      observationCount: group.entries.length,
      observations: observationsSorted,
      periodStart: group.periodStart,
      periodEnd: group.periodEnd,
      verificationState: group.verificationStates.size > 1
        ? "MIXED VERIFICATION STATES"
        : Array.from(group.verificationStates)[0] ?? "NOT_ESTABLISHED",
      valueAmbiguous,
      observedMinimum,
      observedMaximum,
      hasObservedRange,
      environmentClassifications: Array.from(group.environmentClassifications).sort(),
      syntheticReferenceData: group.syntheticReferenceData,
    };
  }).sort((left, right) => left.title.localeCompare(right.title) || left.source?.localeCompare(right.source ?? "") || left.seriesKey.localeCompare(right.seriesKey));
}

function summarizeSourceObservationDisclosures(observations: PublicSourceReportedObservation[]) {
  const environments = Array.from(new Set(
    observations
      .map((observation) => String(observation.environment_classification || "").trim().toUpperCase())
      .filter(Boolean),
  )).sort();
  return {
    syntheticReferenceData: observations.some((observation) => observation.synthetic_reference_data === true),
    environments,
    allNotIndependentlyVerified: observations.length > 0 && observations.every((observation) =>
      observation.independently_verified !== true &&
      String(observation.verification_state || "").toUpperCase() !== "INDEPENDENTLY_VERIFIED"
    ),
  };
}

function formatSourceReportedValue(value: unknown, unit: string | null): string {
  if (value === null || value === undefined || value === "") return "Not disclosed";
  if (typeof value !== "number" && typeof value !== "string") {
    return structuredMetricText(value);
  }

  const raw = typeof value === "string" ? value.trim() : value;
  const numeric = typeof raw === "number"
    ? raw
    : (raw !== "" && Number.isFinite(Number(raw)) ? Number(raw) : null);
  const valueText = numeric !== null
    ? new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 }).format(numeric)
    : String(raw);
  const normalizedUnit = String(unit || "").trim().toUpperCase();

  // Source-reported values are disclosed exactly in their stated units. Never
  // scale, average or normalize these values in the public presentation path.
  if (["RATE", "PERCENT", "PERCENTAGE", "PCT", "%", "PERCENTAGE_POINTS"].includes(normalizedUnit)) {
    if (numeric === null) return String(raw);
    return `${valueText}%`;
  }

  const unitLabels: Record<string, string> = {
    COUNT: "count", OBSERVATIONS: "observations", RATIO: "ratio", MULTIPLE: "multiple",
    FRACTION: "fraction", BASIS_POINTS: "bps", BPS: "bps", SECONDS: "seconds",
    MILLISECONDS: "milliseconds", MINUTES: "minutes", HOURS: "hours", DAYS: "days",
  };
  const unitLabel = unitLabels[normalizedUnit] ?? (unit ? display(unit).replace(/_/g, " ") : "");
  return unitLabel ? `${valueText} ${unitLabel}` : valueText;
}

function humanizePublicSource(source: string | null): string {
  if (!source) return "External source via IEC";
  return source
    .trim()
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .split(" ")
    .map((part) => part.toLowerCase() === "api" ? "API" : part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function formatSourceSummaryDate(value: string | null): string {
  if (!value) return "Not supplied";
  const timestamp = publicObservationTimestamp(value);
  if (timestamp === null) return "Date not available";
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Dar_es_Salaam", day: "2-digit", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit", hour12: false,
  }).format(new Date(timestamp)) + " EAT";
}

function formatSourceSummaryWindow(start: string | null, end: string | null): string {
  if (!start && !end) return "Reporting window not supplied";
  const startText = formatSourceSummaryDate(start);
  const endText = formatSourceSummaryDate(end);
  const startTimestamp = publicObservationTimestamp(start);
  const endTimestamp = publicObservationTimestamp(end);
  if (start && end && (start === end || (startTimestamp !== null && startTimestamp === endTimestamp))) return startText;
  if (!start) return `Through ${endText}`;
  if (!end) return `From ${startText}`;
  return `${startText} – ${endText}`;
}

function isStructuredMetricKey(key: string): boolean {
  return [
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
  ].includes(normalizeOutputKey(key));
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function readStringField(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function outputStateLabel(
  computed: number,
  declared: number,
): string {
  if (!declared) return computed ? "COMPUTED" : "NO DECLARED OUTPUTS";
  if (computed === declared) return "COMPLETE";
  if (computed > 0) return "PARTIAL";
  return "NOT MATERIALIZED";
}

function semanticStatusClass(value: unknown): string {
  const normalized = String(value ?? "").toUpperCase();

  if (
    normalized.includes("LOCKED") ||
    normalized.includes("PUBLIC") ||
    normalized.includes("VERIFIED") ||
    normalized.includes("COMPUTED") ||
    normalized.includes("MATCH")
  ) {
    return "border-2 border-2 border-emerald-300 bg-emerald-50 shadow-[0_4px_14px_rgba(5,150,105,0.10)] text-emerald-900";
  }

  if (
    normalized.includes("LIMITED") ||
    normalized.includes("INCONCLUSIVE") ||
    normalized.includes("UNAVAILABLE") ||
    normalized.includes("NOT ASSESSED") ||
    normalized.includes("NOT MATERIALIZED")
  ) {
    return "border-2 border-amber-300 bg-amber-50 text-amber-950";
  }

  return "border-2 border-slate-300 bg-slate-100 text-slate-900";
}

function StatusCard({
  label,
  value,
  detail,
}: {
  label: string;
  value: React.ReactNode;
  detail?: React.ReactNode;
}) {
  return (
    <div
      className={`rounded-2xl border p-5 shadow-sm ${semanticStatusClass(value)}`}
    >
      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] opacity-70">
        {label}
      </div>
      <div className="mt-2 break-words text-sm font-bold tracking-tight">
        {value}
      </div>
      {detail ? (
        <div className="mt-1 text-xs leading-5 opacity-80">{detail}</div>
      ) : null}
    </div>
  );
}

function Card({
  label,
  value,
  detail,
}: {
  label: string;
  value: React.ReactNode;
  detail?: React.ReactNode;
}) {
  return (
    <div className="rounded-2xl border-2 border-slate-300 bg-white p-5 shadow-[0_4px_14px_rgba(15,23,42,0.06)]">
      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
        {label}
      </div>
      <div className="mt-2 break-words text-base font-semibold text-slate-950">
        {value}
      </div>
      {detail ? <div className="mt-1 text-xs leading-5 text-slate-600">{detail}</div> : null}
    </div>
  );
}

function activeGovernanceCount(records: GovernanceRecord[]): number {
  const active = new Set(["OPEN", "OPENED", "ACTIVE", "PENDING", "UNDER_REVIEW"]);
  return records.filter((record) => active.has(display(record.status).toUpperCase())).length;
}

function approvedGovernanceCount(records: GovernanceRecord[]): number {
  return records.filter((record) => display(record.status).toUpperCase() === "APPROVED").length;
}

function GovernanceRecordView({
  record,
}: {
  record: GovernanceRecord;
}) {
  const attribution = record.professional_attribution;
  const detail = [attribution?.title, attribution?.organization, attribution?.type]
    .filter(Boolean)
    .map((value) => display(value))
    .join(" · ");

  return (
    <div className="rounded-2xl border-2 border-slate-300 bg-white p-6 shadow-sm sm:p-7">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full border border-slate-300 bg-slate-100 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-700">
              {display(record.status)}
            </span>
            <span className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">
              {display(record.record_type)}
            </span>
          </div>
          <div className="mt-3 text-base font-semibold text-slate-950">
            {display(record.title || record.record_type)}
          </div>
          {record.summary ? (
            <div className="mt-2 text-sm leading-6 text-slate-700">
              {display(record.summary)}
            </div>
          ) : null}
        </div>
        <div className="text-right text-xs text-slate-500">
          {dateValue(record.created_at ?? null)}
        </div>
      </div>

      {(record.reason || record.outcome || record.review_assessment || attribution) ? (
        <div className="mt-4 grid gap-3 lg:grid-cols-2">
          {record.reason ? <Card label="Reason / basis" value={display(record.reason)} /> : null}
          {record.outcome ? <Card label="Outcome" value={display(record.outcome)} /> : null}
          {record.review_assessment?.assessment ? (
            <Card
              label="Review assessment"
              value={display(record.review_assessment.assessment)}
              detail={
                record.review_assessment.confidence != null
                  ? `Confidence: ${record.review_assessment.confidence}`
                  : undefined
              }
            />
          ) : null}
          {attribution?.name ? (
            <Card
              label="Professional attribution"
              value={display(attribution.name)}
              detail={detail || undefined}
            />
          ) : null}
        </div>
      ) : null}

      {(record.updated_at || record.resolved_at) ? (
        <div className="mt-4 flex flex-wrap gap-x-5 gap-y-2 border-t border-slate-200 pt-3 text-xs text-slate-500">
          {record.updated_at ? <span>Updated: {dateValue(record.updated_at)}</span> : null}
          {record.resolved_at ? <span>Resolved: {dateValue(record.resolved_at)}</span> : null}
        </div>
      ) : null}
    </div>
  );
}

function readPublicField(record: Record<string, unknown>, keys: string[]): unknown {
  for (const key of keys) {
    const value = record[key];
    if (value !== null && value !== undefined && value !== "" && !(Array.isArray(value) && value.length === 0)) {
      return value;
    }
  }
  return null;
}

function publicValueText(value: unknown, depth = 0): string | null {
  if (value === null || value === undefined || value === "") return null;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return display(value);
  }
  if (Array.isArray(value)) {
    const parts = value.map((item) => publicValueText(item, depth + 1)).filter((item): item is string => Boolean(item));
    return parts.length ? parts.join(" · ") : null;
  }
  if (isRecord(value)) {
    const preferred = readPublicField(value, ["title", "label", "name", "display_name", "summary", "description", "status", "state", "key", "id"]);
    if (preferred !== null && depth < 2) return publicValueText(preferred, depth + 1);
    const entries = Object.entries(value)
      .filter(([, item]) => item !== null && item !== undefined && item !== "")
      .slice(0, 8)
      .map(([key, item]) => `${display(key)}: ${publicValueText(item, depth + 1) ?? "Not supplied"}`);
    return entries.length ? entries.join(" · ") : null;
  }
  return null;
}

function publicFieldEntries(
  record: Record<string, unknown>,
  fields: Array<[string, string[]]>,
): Array<[string, unknown]> {
  return fields
    .map(([label, keys]) => [label, readPublicField(record, keys)] as [string, unknown])
    .filter(([, value]) => publicValueText(value) !== null);
}

function concisePublicText(value: unknown, maxLength = 240): string | null {
  const text = publicValueText(value)?.replace(/\s+/g, " ").trim();
  if (!text) return null;
  if (text.length <= maxLength) return text;

  const preview = text.slice(0, maxLength);
  const sentenceEnd = Math.max(preview.lastIndexOf(". "), preview.lastIndexOf("; "));
  if (sentenceEnd >= Math.min(110, maxLength * 0.45)) {
    return `${preview.slice(0, sentenceEnd + 1).trim()}`;
  }

  const cleanEnd = preview.lastIndexOf(" ");
  return `${preview.slice(0, cleanEnd > 0 ? cleanEnd : preview.length).trimEnd()}…`;
}

function normalizedPublicFieldName(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]/g, "");
}

function readNormalizedMetricField(
  record: Record<string, unknown>,
  aliases: string[],
): unknown {
  const normalizedAliases = new Set(aliases.map(normalizedPublicFieldName));
  for (const [key, value] of Object.entries(record)) {
    if (normalizedAliases.has(normalizedPublicFieldName(key)) && value !== null && value !== undefined && value !== "") {
      return value;
    }
  }
  return null;
}

function suppliedMetricCount(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (Array.isArray(value)) return value.length;
  if (isRecord(value)) return Object.keys(value).length;
  return null;
}

type PublicMetricSummary = { headline: string; detail: string | null; structured: boolean };

function summarizePublicMetricOutput(
  output: NonNullable<VerificationResponse["claim_outputs"]>["computed"][number],
): PublicMetricSummary {
  const value = output.value;
  const key = normalizeOutputKey(output.key);
  const structured = isRecord(value) || Array.isArray(value);

  if (!structured) {
    return {
      headline: concisePublicText(value, 150) ?? "No canonical value displayed",
      detail: null,
      structured: false,
    };
  }

  if (key === "account_context" && isRecord(value)) {
    const total = readNormalizedMetricField(value, [
      "total_registered_evidence", "registered_evidence_count", "total_evidence_count",
    ]);
    const providersValue = readNormalizedMetricField(value, ["providers", "provider_records", "source_providers"]);
    const providers = suppliedMetricCount(providersValue);
    const evidenceTypesValue = readNormalizedMetricField(value, ["evidence_types", "evidence_type_counts", "distinct_evidence_classes"]);
    let evidenceTypeCount = suppliedMetricCount(evidenceTypesValue);
    if (Array.isArray(providersValue)) {
      const distinct = new Set<string>();
      for (const provider of providersValue) {
        if (!isRecord(provider)) continue;
        const types = readNormalizedMetricField(provider, ["evidence_types", "evidence types"]);
        if (Array.isArray(types)) {
          for (const type of types) {
            if (typeof type === "string") distinct.add(type.toUpperCase());
            else if (isRecord(type)) {
              const typeName = readNormalizedMetricField(type, ["evidence_type", "type", "class"]);
              if (typeof typeName === "string") distinct.add(typeName.toUpperCase());
            }
          }
        }
      }
      if (distinct.size) evidenceTypeCount = distinct.size;
    }
    const parts: string[] = [];
    if (typeof total === "number") parts.push(`${total.toLocaleString("en-US")} registered evidence records`);
    if (typeof providers === "number") parts.push(`${providers} source providers`);
    if (typeof evidenceTypeCount === "number") parts.push(`${evidenceTypeCount} evidence classes`);
    return {
      headline: parts[0] ?? "Evidence inventory summary",
      detail: parts.slice(1).join(" · ") || "Aggregate account and source context is materialized by DAS.",
      structured: true,
    };
  }

  if (key === "identity_evidence_coverage" && isRecord(value)) {
    const ratio = readNormalizedMetricField(value, ["coverage_ratio", "required_coverage_ratio"]);
    const required = readNormalizedMetricField(value, ["required_evidence_count", "required_class_count"]);
    const covered = readNormalizedMetricField(value, ["covered_required_evidence_count", "required_classes_covered"]);
    const headline = typeof ratio === "number"
      ? `${(Math.abs(ratio) <= 1 ? ratio * 100 : ratio).toFixed(1)}% required coverage`
      : "Required evidence coverage summary";
    const detail = typeof covered === "number" && typeof required === "number"
      ? `${covered} of ${required} required evidence classes covered`
      : "Coverage values are reported by the owning analytical engine.";
    return { headline, detail, structured: true };
  }

  if (Array.isArray(value)) {
    return {
      headline: `${value.length.toLocaleString("en-US")} records represented`,
      detail: "Record-level content is summarized rather than reproduced on this public page.",
      structured: true,
    };
  }

  if (isRecord(value)) {
    const safeMetricAliases = [
      "value", "score", "count", "total", "coverage_ratio", "coverage", "ratio", "percentage", "rate",
      "return", "drawdown", "sharpe", "sortino", "cagr", "volatility", "sample_size", "observation_count",
      "record_count", "required_evidence_count", "covered_required_evidence_count", "missing_count", "matched_count",
      "conflict_count", "win_rate", "profit_factor", "max_drawdown",
    ];
    const safeFields: Array<[string, unknown]> = [];
    for (const alias of safeMetricAliases) {
      const field = readNormalizedMetricField(value, [alias]);
      if ((typeof field === "number" || typeof field === "string" || typeof field === "boolean") && field !== "") {
        const label = display(alias).replace(/_/g, " ");
        if (!safeFields.some(([existing]) => existing === label)) safeFields.push([label, field]);
      }
      if (safeFields.length >= 3) break;
    }
    if (safeFields.length) {
      return {
        headline: `${safeFields[0][0]}: ${display(safeFields[0][1])}`,
        detail: safeFields.slice(1).map(([label, field]) => `${label}: ${display(field)}`).join(" · ") || "Value supplied by the owning engine.",
        structured: true,
      };
    }
    return {
      headline: "Structured output materialized",
      detail: "Record-level fields and identifiers are omitted from this public summary.",
      structured: true,
    };
  }

  return {
    headline: "Structured output materialized",
    detail: "Detailed values are not reproduced in this public summary.",
    structured: true,
  };
}

function ClaimIntelligencePublicSection({
  intelligence,
  claimOutputs,
}: {
  intelligence?: VerificationResponse["claim_intelligence"];
  claimOutputs: NonNullable<VerificationResponse["claim_outputs"]>;
}) {
  const state = intelligence ?? {};
  const dimensions = state.decision_dimensions ?? [];
  const findings = state.findings ?? [];
  const interpretations = state.analytical_interpretations ?? [];
  const strengths = state.strengths ?? [];
  const limitations = state.limitations ?? [];
  const risks = state.observed_risks ?? [];
  const controls = state.observed_controls ?? [];
  const recommendations = state.recommendations ?? [];
  const revalidation = state.revalidation_implications ?? [];
  const confidence = concisePublicText(state.confidence, 50) ?? "Not established";
  const verdict = concisePublicText(state.institutional_verdict ?? state.status ?? state.claim_intelligence_status, 150) ?? "ASSESSMENT NOT MATERIALIZED";
  const boundOutputFor = (item: Record<string, unknown>) => {
    const rawKey = readPublicField(item, ["output_key", "canonical_output_key", "analytical_output_key", "metric_key"]);
    if (typeof rawKey !== "string" || !rawKey.trim()) return { rawKey: null as string | null, output: undefined };
    const normalized = rawKey.trim().toLowerCase();
    return {
      rawKey,
      output: claimOutputs.computed.find((output) => output.key.trim().toLowerCase() === normalized),
    };
  };
  const linkedInterpretations = interpretations.filter((item) => Boolean(boundOutputFor(item).output));

  const renderBriefListPanel = (title: string, items: string[], tone: string) => {
    const visible = items.slice(0, 2).map((item) => concisePublicText(item, 210)).filter((item): item is string => Boolean(item));
    return (
      <div className={`min-w-0 rounded-2xl border p-4 ${tone}`}>
        <div className="text-[10px] font-semibold uppercase tracking-[0.17em]">{title}</div>
        {visible.length ? (
          <ul className="mt-3 space-y-2 text-sm leading-6">
            {visible.map((item, index) => <li key={`${title}-${index}`} className="break-words">{item}</li>)}
          </ul>
        ) : <div className="mt-3 text-xs leading-5 opacity-80">No {title.toLowerCase()} were supplied in the public summary.</div>}
        {items.length > visible.length ? <div className="mt-3 border-t border-current/10 pt-2 text-[11px] leading-5 opacity-75">{items.length - visible.length} additional entries are not reproduced in this public summary.</div> : null}
      </div>
    );
  };

  return (
    <details className="group my-7 overflow-hidden rounded-[32px] border-2 border-slate-200 bg-white shadow-sm">
      <summary className="flex cursor-pointer list-none items-start justify-between gap-4 p-2 sm:p-3">
        <div className="min-w-0 flex-1">
          <SectionHeading
            index="04"
            eyebrow="Claim Intelligence Layer"
            title="Institutional assessment of the claim's authored decision context"
            description="A concise public reading of the exact locked claim snapshot: the current assessment, material decision gaps and the metrics explicitly linked to it. Technical diagnostic detail and record-level evidence inventories are not reproduced here."
          />
        </div>
        <div className="mt-5 mr-5 shrink-0 rounded-full border border-slate-300 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600 sm:mr-7">
          <span className="group-open:hidden">Expand</span>
          <span className="hidden group-open:inline">Collapse</span>
        </div>
      </summary>
      <div className="border-t-2 border-slate-200 bg-slate-50 p-4 sm:p-7">
        <div className="overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-sm">
          <div className="bg-[#171742] p-6 text-white sm:p-7">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="min-w-0 flex-1">
                <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-indigo-200">Current materialized assessment</div>
                <h3 className="mt-2 break-words text-xl font-semibold tracking-tight sm:text-2xl">{verdict}</h3>
                <div className="mt-3 flex flex-wrap gap-2 text-xs text-indigo-100">
                  <span className="rounded-full border border-white/15 px-2.5 py-1">Confidence · {confidence}</span>
                  <span className="rounded-full border border-white/15 px-2.5 py-1">Locked claim snapshot</span>
                </div>
              </div>
              <span className="rounded-xl border border-white/15 bg-white/[0.05] px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-indigo-100">Public summary</span>
            </div>
            <p className="mt-5 max-w-5xl text-sm leading-7 text-indigo-50">
              {concisePublicText(state.intelligence_summary, 360) ?? "This public view summarizes only the assessment fields supplied in the locked claim snapshot. Unreported conditions are not inferred."}
            </p>
          </div>

          <div className="grid gap-px bg-slate-200 sm:grid-cols-2 xl:grid-cols-4">
            <StatusPanel label="Decision dimensions" value={dimensions.length} detail="Dimensions represented in the locked assessment." />
            <StatusPanel label="Material findings" value={findings.length} detail="Findings disclosed for this claim version." />
            <StatusPanel label="Explicit metric links" value={linkedInterpretations.length} detail="Interpretations with an exact computed-output key match." />
            <StatusPanel label="Computed outputs" value={claimOutputs.computed.length} detail="Outputs already materialized for this locked version." />
          </div>

          <div className="space-y-7 p-5 sm:p-7">
            <section>
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">01 · Decision summary</div>
                  <h4 className="mt-1 text-lg font-semibold text-slate-950">What the current assessment establishes</h4>
                  <p className="mt-1 max-w-4xl text-sm leading-6 text-slate-600">Each card gives the current outcome and a short rationale. Detailed evidence records and technical fields remain in the internal claim view.</p>
                </div>
                <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-600">{dimensions.length} dimensions</span>
              </div>
              {dimensions.length ? (
                <div className="mt-4 grid gap-4 xl:grid-cols-2">
                  {dimensions.map((dimension, index) => {
                    const title = concisePublicText(readPublicField(dimension, ["title", "dimension_title", "dimension", "name", "id", "key"]), 100) ?? `Decision dimension ${index + 1}`;
                    const dimensionState = concisePublicText(readPublicField(dimension, ["state", "support_state", "status", "assessment_state"]), 60) ?? "NOT ESTABLISHED";
                    const narrative = concisePublicText(readPublicField(dimension, ["interpretation", "observation", "rationale", "assessment", "summary", "conclusion"]), 245);
                    const applicability = concisePublicText(readPublicField(dimension, ["requirement_applicability", "applicability_state", "requirement_state"]), 90);
                    const missing = concisePublicText(readPublicField(dimension, ["missing_required_evidence_classes", "missing_evidence_classes", "missing_classes", "unmet_requirements"]), 150);
                    const materiality = concisePublicText(dimension.materiality, 35);
                    return (
                      <article key={`${String(dimension.id ?? dimension.dimension ?? index)}-${index}`} className="min-w-0 overflow-hidden rounded-2xl border border-slate-200 bg-white">
                        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 bg-slate-50 p-4">
                          <div className="min-w-0">
                            <div className="break-words text-sm font-semibold text-slate-950">{title}</div>
                            {materiality ? <div className="mt-1 text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Materiality · {materiality}</div> : null}
                          </div>
                          <span className="max-w-full rounded-full border border-slate-300 bg-white px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-700">{dimensionState}</span>
                        </header>
                        <div className="space-y-3 p-4">
                          <p className="break-words text-sm leading-6 text-slate-700">{narrative ?? "No concise rationale was supplied for this dimension in the public projection."}</p>
                          {applicability ? <div className="rounded-xl border border-slate-200 bg-slate-50 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Requirement applicability</div><div className="mt-1 text-xs leading-5 text-slate-700">{applicability}</div></div> : null}
                          {missing ? <div className="rounded-xl border border-amber-200 bg-amber-50 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-amber-800">Outstanding evidence gap</div><div className="mt-1 text-xs leading-5 text-amber-950">{missing}</div></div> : null}
                        </div>
                      </article>
                    );
                  })}
                </div>
              ) : <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">No decision dimensions were materialized in the public projection.</div>}
            </section>

            <section className="border-t border-slate-200 pt-6">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">02 · Computed metric links</div>
              <h4 className="mt-1 text-lg font-semibold text-slate-950">Metrics explicitly referenced by the assessment</h4>
              <p className="mt-1 max-w-4xl text-sm leading-6 text-slate-600">Only exact output-key matches appear here. Interpretations without a canonical metric link and verbose internal diagnostics are omitted from the public summary.</p>
              {linkedInterpretations.length ? (
                <div className="mt-4 grid gap-3 lg:grid-cols-2">
                  {linkedInterpretations.slice(0, 4).map((item, index) => {
                    const binding = boundOutputFor(item);
                    if (!binding.output) return null;
                    const title = concisePublicText(readPublicField(item, ["title", "metric", "name", "label"]), 100) ?? display(binding.output.label);
                    const summary = summarizePublicMetricOutput(binding.output);
                    return (
                      <article key={`${String(item.metric ?? item.title ?? index)}-${index}`} className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4">
                        <div className="flex flex-wrap items-start justify-between gap-2"><h5 className="break-words text-sm font-semibold text-slate-950">{title}</h5><span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-emerald-800">Metric linked</span></div>
                        <div className="mt-3 rounded-xl bg-slate-50 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{display(binding.output.label)} · {display(binding.output.source_system)}</div><div className="mt-1 break-words text-base font-semibold text-slate-950">{summary.structured ? summary.headline : formatPublicMetricValue(binding.output.value, publicMeasurementForOutput(claimOutputs, binding.output))}</div>{summary.detail ? <div className="mt-1 text-xs leading-5 text-slate-600">{summary.detail}</div> : null}</div>
                      </article>
                    );
                  })}
                </div>
              ) : <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">No exact links between the materialized interpretations and computed outputs were supplied. Similar wording alone is not presented as a dependency.</div>}
              {linkedInterpretations.length > 4 ? <p className="mt-3 text-xs leading-5 text-slate-500">Showing 4 of {linkedInterpretations.length} explicit metric links. Additional technical association records are omitted from this public summary.</p> : null}
            </section>

            <section className="border-t border-slate-200 pt-6">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">03 · Material findings</div>
              <h4 className="mt-1 text-lg font-semibold text-slate-950">Key findings and gaps</h4>
              <p className="mt-1 text-sm leading-6 text-slate-600">Findings are summarized for public review; record references, detailed actions and internal diagnostic payloads are not reproduced here.</p>
              {findings.length ? (
                <div className="mt-4 space-y-3">
                  {findings.slice(0, 3).map((finding, index) => {
                    const title = concisePublicText(readPublicField(finding, ["title", "finding_type", "name"]), 110) ?? `Material finding ${index + 1}`;
                    const narrative = concisePublicText(readPublicField(finding, ["interpretation", "observation", "analytical_signal", "summary", "rationale"]), 245);
                    const materiality = concisePublicText(finding.materiality ?? finding.severity, 30) ?? "Finding";
                    return <article key={`${String(finding.title ?? index)}-${index}`} className="rounded-2xl border border-slate-200 bg-white p-4"><div className="flex flex-wrap items-start justify-between gap-3"><h5 className="text-sm font-semibold text-slate-950">{title}</h5><span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-amber-800">{materiality}</span></div><p className="mt-2 break-words text-sm leading-6 text-slate-700">{narrative ?? "The public projection does not include a concise finding summary."}</p></article>;
                  })}
                </div>
              ) : <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">No material findings were supplied in the public projection. This does not establish that no risks exist elsewhere.</div>}
              {findings.length > 3 ? <p className="mt-3 text-xs leading-5 text-slate-500">Showing 3 of {findings.length} material findings. Additional findings and record-level diagnostic details are not reproduced in this public view.</p> : null}
            </section>

            <section className="border-t border-slate-200 pt-6">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">04 · Reliance boundary</div>
              <h4 className="mt-1 text-lg font-semibold text-slate-950">Strengths, limitations, risks and controls</h4>
              <div className="mt-4 grid gap-3 lg:grid-cols-2">
                {renderBriefListPanel("Strengths", strengths, "border-emerald-200 bg-emerald-50 text-emerald-950")}
                {renderBriefListPanel("Limitations", limitations, "border-amber-200 bg-amber-50 text-amber-950")}
                {renderBriefListPanel("Observed risks", risks, "border-rose-200 bg-rose-50 text-rose-950")}
                {renderBriefListPanel("Observed controls", controls, "border-sky-200 bg-sky-50 text-sky-950")}
              </div>
              {(recommendations.length || revalidation.length) ? (
                <details className="mt-4 rounded-2xl border border-slate-200 bg-white">
                  <summary className="cursor-pointer px-4 py-3 text-sm font-semibold text-slate-900">Next steps and reassessment summary <span className="ml-1 text-xs font-normal text-slate-500">({recommendations.length} recommendations · {revalidation.length} reassessment items)</span></summary>
                  <div className="grid gap-3 border-t border-slate-200 p-4 lg:grid-cols-2">
                    {recommendations.length ? <div className="rounded-xl bg-slate-50 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Recommended next steps</div><ul className="mt-2 space-y-2 text-sm leading-6 text-slate-800">{recommendations.slice(0, 2).map((item, index) => <li key={index}>{concisePublicText(item, 210)}</li>)}</ul>{recommendations.length > 2 ? <p className="mt-2 text-xs text-slate-500">Further recommendations are omitted from the public summary.</p> : null}</div> : null}
                    {revalidation.length ? <div className="rounded-xl bg-amber-50 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-amber-800">Reassessment conditions</div><ul className="mt-2 space-y-2 text-sm leading-6 text-amber-950">{revalidation.slice(0, 2).map((item, index) => <li key={index}>{concisePublicText(item, 210)}</li>)}</ul>{revalidation.length > 2 ? <p className="mt-2 text-xs text-amber-800">Further conditions are omitted from the public summary.</p> : null}</div> : null}
                  </div>
                </details>
              ) : null}
              <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs leading-6 text-slate-600">This public assessment is bounded to the supplied locked snapshot. It does not recalculate TPS, DAS or TVS, independently verify source observations, infer missing evidence, or extend the claim beyond its declared scope. Detailed evidence identifiers and internal diagnostic payloads are not published in this summary.</div>
            </section>
          </div>
        </div>
      </div>
    </details>
  );
}

function RelationshipTopologyPublicSection({
  relationships,
}: {
  relationships?: VerificationResponse["relationships"];
}) {
  const value = relationships ?? {};

  return (
    <details className="group my-7 overflow-hidden rounded-[32px] border-2 border-slate-200 bg-white shadow-sm">
      <summary className="flex cursor-pointer list-none items-start justify-between gap-4 p-2 sm:p-3">
        <div className="min-w-0 flex-1">
          <SectionHeading
            index="05"
            eyebrow="Institutional relationship topology"
            title="How the verified claim connects to its evidence and institutional consumers"
            description="This is the public projection of the canonical relationship state for the exact locked claim version. Source families, processing owners, consumers and semantic edges are displayed from the materialized state; the browser does not infer relationships."
          />
        </div>
        <div className="mt-5 mr-5 shrink-0 rounded-full border border-slate-300 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600 sm:mr-7">
          <span className="group-open:hidden">Expand</span>
          <span className="hidden group-open:inline">Collapse</span>
        </div>
      </summary>
      <div className="border-t-2 border-slate-200 bg-[#030817] p-4 sm:p-7">
        <PublicRelationshipIntelligence relationships={value} />
      </div>
    </details>
  );
}

function GovernanceHistorySection({
  history,
}: {
  history: NonNullable<VerificationResponse["governance_history"]>;
}) {
  const reviews = history.reviews ?? [];
  const disputes = history.disputes ?? [];
  const challenges = history.challenges ?? [];
  const approvals = history.approvals ?? [];
  const audit = history.audit_timeline ?? [];

  const groups: Array<[string, GovernanceRecord[]]> = [
    ["Independent reviews", reviews],
    ["Disputes", disputes],
    ["Challenges", challenges],
    ["Approvals", approvals],
    ["Audit timeline", audit],
  ];

  return (
    <details className="group overflow-hidden rounded-3xl border-2 border-slate-200 bg-white shadow-sm">
      <summary className="flex cursor-pointer list-none items-start justify-between gap-4 p-0">
        <div className="min-w-0 flex-1">
          <SectionHeading
            index="07"
            eyebrow="Governance history"
            title="Reviews, disputes, challenges and approvals"
            description="Recorded governance history for this exact claim version. These records are displayed from the canonical Governance source; TVS remains the authority for verification scoring and status."
          />
        </div>
        <div className="mt-5 mr-5 flex shrink-0 items-center gap-2 sm:mr-7">
          <span className="rounded-full border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-600">
            {history.record_count} records
          </span>
          <span className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600">
            <span className="group-open:hidden">Expand</span>
            <span className="hidden group-open:inline">Collapse</span>
          </span>
        </div>
      </summary>

      <div className="border-t-2 border-slate-200 p-5 sm:p-7">
        <div className="overflow-hidden rounded-2xl border-2 border-slate-300 bg-white shadow-sm">
          <div className="max-h-[86vh] min-h-[760px] overflow-y-auto overscroll-contain">
            <div className="sticky top-0 z-30 border-b-2 border-slate-300 bg-white/95 shadow-[0_6px_18px_rgba(15,23,42,0.08)] backdrop-blur-md">
              <div className="grid gap-3 border-t border-slate-200 bg-slate-50 p-4 sm:grid-cols-2 sm:p-5 xl:grid-cols-5">
                <Card label="Total workflow records" value={history.record_count} />
                <Card label="Independent reviews" value={reviews.length} />
                <Card label="Active disputes" value={activeGovernanceCount(disputes)} />
                <Card label="Active challenges" value={activeGovernanceCount(challenges)} />
                <Card label="Approved decisions" value={approvedGovernanceCount(approvals)} />
              </div>
            </div>

          {history.record_count === 0 ? (
            <div className="p-6 text-sm leading-7 text-slate-600 sm:p-7">
              Governance history is materially exposed for this exact claim version and currently contains no review, dispute, challenge or approval records.
            </div>
          ) : (
            <div className="space-y-9 p-7 sm:p-9">
              {groups.map(([title, records]) =>
                records.length ? (
                  <div key={title}>
                    <div className="mb-4 text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-500">
                      {title}
                    </div>
                    <div className="space-y-3">
                      {records.map((record, index) => (
                        <GovernanceRecordView key={`${title}-${record.id ?? index}`} record={record} />
                      ))}
                    </div>
                  </div>
                ) : null,
              )}
            </div>
            )}
          </div>
        </div>
      </div>
    </details>
  );
}

export default async function PublicClaimVerificationPage({ params }: PageProps) {
  const { certificateId } = await params;
  const verification = await loadVerification(certificateId);

  const claimOutputs = verification.claim_outputs ?? {
    claim_type: verification.claim.claim_type,
    contract_version: null,
    scope: "CLAIM_VERSION",
    selection_basis: "NOT_MATERIALIZED",
    computed: [],
    computed_count: 0,
    declared_count: 0,
    analytical_coverage_ratio: null,
    unavailable: [],
    unavailable_count: 0,
    insufficient: [],
    insufficient_count: 0,
    not_applicable: [],
    not_applicable_count: 0,
    sources: [],
    analytics_version: null,
    performance_version: null,
    registry_snapshot_id: null,
  };

  const analyticsIntelligence = verification.claim_intelligence?.analytics_intelligence;
  const sourceReportedMetrics = analyticsIntelligence?.source_submitted_observations ?? [];
  const sourceMetricSummaries = summarizeSourceReportedMetrics(sourceReportedMetrics);
  const sourceObservationDisclosures = summarizeSourceObservationDisclosures(sourceReportedMetrics);
  const sourceReportingSources = Array.from(new Set(sourceMetricSummaries.map((summary) => summary.source).filter((source): source is string => Boolean(source))));
  const sourceReportingStart = sourceMetricSummaries.map((summary) => summary.periodStart).filter((value): value is string => Boolean(value)).sort((left, right) => (publicObservationTimestamp(left) ?? Infinity) - (publicObservationTimestamp(right) ?? Infinity))[0] ?? null;
  const sourceReportingEnd = sourceMetricSummaries.map((summary) => summary.periodEnd).filter((value): value is string => Boolean(value)).sort((left, right) => (publicObservationTimestamp(right) ?? -Infinity) - (publicObservationTimestamp(left) ?? -Infinity))[0] ?? null;
  const sourceMetricCounts = analyticsIntelligence?.counts ?? {};
  const sourceReportedValueCount = sourceMetricCounts.source_metric_disclosed_eligible_values ?? sourceReportedMetrics.length;

  const relationshipGraphOutputs = claimOutputs.computed.filter(
    publicRelationshipGraphOutput,
  );
  const nonGraphAnalyticalOutputs = claimOutputs.computed.filter(
    (output) => !publicRelationshipGraphOutput(output),
  );
  const submittedQuestion = submittedClaimQuestion(verification.claim);

  const verificationPath = `/verify/claim/${encodeURIComponent(
    verification.certificate_id,
  )}`;
  const publicVerificationUrl = `${PUBLIC_SITE_ORIGIN}${verificationPath}`;
  const qrImageUrl = `/api/public/verify/ucs/${encodeURIComponent(
    verification.certificate_id,
  )}/qr`;

  const recordStatus = display(verification.verification_record_status);
  const artifactStatus = display(verification.artifact_verification_status);
  const band = display(verification.verification.band);
  const scoreValue = score(
    verification.verification.score,
    verification.verification.maximum,
  );

  return (
    <main className="min-h-screen bg-[#e4e9f0] text-slate-950">
      <div className="border-b border-slate-800 bg-slate-950">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-5 py-3 sm:px-8">
          <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-400">
            Trading Truth Layer
          </div>
          <div className="text-[10px] font-medium uppercase tracking-[0.16em] text-slate-500">
            Public Verification Center
          </div>
        </div>
      </div>

      <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8 lg:py-10">
        <div className="overflow-hidden rounded-[28px] border-2 border-slate-300 bg-white shadow-[0_28px_80px_rgba(15,23,42,0.14)]">
          <header className="bg-[#030817] px-6 py-9 text-white sm:px-10 lg:px-12 lg:py-11">
            <div className="flex flex-col gap-8 xl:flex-row xl:items-start xl:justify-between">
              <div className="max-w-4xl">
                <div className="inline-flex items-center gap-2 rounded-full border border-emerald-400/30 bg-emerald-400/10 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.18em] text-emerald-300">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                  {recordStatus}
                </div>

                <div className="mt-6 text-[11px] font-semibold uppercase tracking-[0.22em] text-slate-500">
                  Canonical verification record
                </div>
                <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-5xl">
                  {verification.claim.name}
                </h1>
                <p className="mt-4 max-w-3xl text-sm leading-7 text-slate-300">
                  Independent public access to the canonical TTL verification record
                  for the exact locked claim version identified by this TVS certificate.
                </p>

                <div className="mt-7 flex flex-wrap gap-2">
                  <span className="rounded-full border border-slate-700 bg-slate-900 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-300">
                    {display(verification.claim.claim_type)}
                  </span>
                  <span className="rounded-full border border-slate-700 bg-slate-900 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-300">
                    Claim #{verification.claim.claim_id}
                  </span>
                  <span className="rounded-full border border-slate-700 bg-slate-900 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-300">
                    Version {verification.claim.version}
                  </span>
                </div>
              </div>

              <div className="w-full max-w-sm rounded-2xl border border-slate-700 bg-slate-900/80 p-5">
                <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                  Verification certificate
                </div>
                <div className="mt-3 break-all text-sm font-semibold leading-6 text-white">
                  {verification.certificate_id}
                </div>
                <div className="mt-5 grid grid-cols-2 gap-4 border-t border-slate-800 pt-4 text-xs">
                  <div>
                    <div className="text-slate-500">Lifecycle</div>
                    <div className="mt-1 font-semibold text-white">
                      {display(verification.lifecycle.status)}
                    </div>
                  </div>
                  <div>
                    <div className="text-slate-500">Visibility</div>
                    <div className="mt-1 font-semibold text-white">
                      {display(verification.lifecycle.visibility)}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </header>

          <section className="border-b-2 border-slate-200 bg-slate-50 px-6 py-7 sm:px-10 lg:px-12">
            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
              <StatusCard label="Record status" value={recordStatus} detail="Canonical TTL verification record resolved." />
              <StatusCard label="Verification result" value={band} detail={`TVS verification score: ${scoreValue}.`} />
              <StatusCard label="Version status" value={display(verification.lifecycle.status)} detail={`Public visibility: ${display(verification.lifecycle.visibility)}.`} />
              <StatusCard label="Artifact validation" value={artifactStatus} detail="Artifact-byte comparison is separate from record resolution." />
            </div>
          </section>

          <div className="space-y-10 px-6 py-9 sm:px-10 lg:px-12 lg:py-11">
            <section>
              <SectionHeading
                index="01"
                eyebrow="Verification subject"
                title="What was verified?"
                description="The record identifies the exact institutional question, purpose and claim version that the verification applies to."
              />
              <div className="mt-5 space-y-4">
                <div className="grid gap-4 lg:grid-cols-2">
                  <div className="rounded-3xl border-2 border-slate-300 bg-white p-6 shadow-sm sm:p-7">
                    <div className="flex flex-wrap items-start justify-between gap-4">
                      <div>
                        <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                          TTL institutional question
                        </div>
                        <div className="mt-2 text-xl font-semibold tracking-tight text-slate-950">
                          What TTL verifies
                        </div>
                      </div>
                      <div className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600">
                        Canonical · UCS
                      </div>
                    </div>

                    <p className="mt-4 max-w-5xl text-[15px] leading-7 text-slate-800">
                      {verification.claim.institutional_question}
                    </p>

                    <p className="mt-3 text-xs leading-5 text-slate-500">
                      This is the canonical TTL institutional question for the
                      exact verified claim version. It defines what the
                      verification record is intended to establish; the question
                      itself is not treated as evidence.
                    </p>
                  </div>

                  <div className="rounded-3xl border-2 border-slate-300 bg-slate-50 p-6 shadow-sm sm:p-7">
                    <div className="flex flex-wrap items-start justify-between gap-4">
                      <div>
                        <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                          Submitted claim-form question
                        </div>
                        <div className="mt-2 text-xl font-semibold tracking-tight text-slate-950">
                          What the user asked
                        </div>
                      </div>
                      <div className="rounded-full border border-blue-200 bg-blue-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-blue-700">
                        Submitted · Form
                      </div>
                    </div>

                    <p className="mt-4 max-w-5xl text-[15px] leading-7 text-slate-800">
                      {submittedQuestion ?? "Not exposed by the current public verification response."}
                    </p>

                    <p className="mt-3 text-xs leading-5 text-slate-500">
                      This preserves the distinction between the question
                      submitted during claim authoring and the canonical TTL
                      institutional question used by the verified record. It is
                      contextual metadata, not proof and not a verification input.
                    </p>
                  </div>
                </div>

                <div className="grid gap-4 lg:grid-cols-2">
                  <DefinitionPanel
                    label="Claim purpose"
                    value={verification.claim.purpose}
                  />
                </div>
              </div>
            </section>

            <section>
              <SectionHeading
                index="02"
                eyebrow="Evidence basis"
                title="Evidence represented by the record"
                description="These figures are read from the canonical materialized state. The public page does not recalculate evidence or verification results."
              />
              <div className="mt-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
                <Card label="Evidence objects" value={verification.evidence_basis.evidence_count} />
                <Card label="Evidence classes" value={verification.evidence_basis.evidence_type_count} />
                <Card label="Distinct sources" value={verification.evidence_basis.source_count} />
                <Card label="Required coverage" value={ratio(verification.evidence_basis.coverage_ratio)} />
                <Card label="Evidence quality" value={display(verification.evidence_basis.quality)} />
              </div>
              <AccountOperatingEnvironmentPublicSection
                computed={claimOutputs.computed}
              />

              <div className="mt-5 grid gap-4 lg:grid-cols-2">
                <DefinitionPanel
                  label="Observed period"
                  value={observedPeriodValue(
                    verification.scope.period_start,
                    verification.scope.period_end,
                  )}
                />
                <ExpandableDefinitionPanel
                  label="Evidence classes"
                  values={verification.scope.evidence_types}
                />
                <ExpandableDefinitionPanel
                  label="Asset classes"
                  values={verification.scope.asset_classes}
                />
                <ExpandableDefinitionPanel
                  label="Symbols"
                  values={verification.scope.symbols}
                />
              </div>
            </section>

            <details className="group my-7 overflow-hidden rounded-[32px] border-2 border-slate-200 bg-white shadow-sm">
              <summary className="flex cursor-pointer list-none items-start justify-between gap-4 p-2 sm:p-3">
                <div className="min-w-0 flex-1">
                  <SectionHeading
                    index="03"
                    eyebrow="Analytics intelligence"
                    title="Already-computed metrics and analytical outputs"
                    description="Computed metric values, units, calculation ownership and available visualization context are read from the exact locked claim version. Source-submitted measurements remain separate; this page does not recalculate or infer metric values."
                  />
                </div>
                <div className="mt-5 mr-5 shrink-0 rounded-full border border-slate-300 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600 sm:mr-7">
                  <span className="group-open:hidden">Expand</span>
                  <span className="hidden group-open:inline">Collapse</span>
                </div>
              </summary>

              <div className="border-t-2 border-slate-200 p-5 sm:p-7">
                <div className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
                <div className="grid gap-px bg-slate-200 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-6">
                  <StatusPanel
                    label="TTL-calculated outputs"
                    value={claimOutputs.computed.length}
                    detail={`${claimOutputs.computed.length} materialized values from TPS/DAS.`}
                  />
                  <StatusPanel
                    label="Declared analytical outputs"
                    value={claimOutputs.declared_count}
                    detail="Claim-version output contract population."
                  />
                  <StatusPanel
                    label="Source metric records"
                    value={sourceMetricCounts.source_metric_records ?? sourceReportedMetrics.length}
                    detail="Claim-scoped IEC source metric inventory."
                  />
                  <StatusPanel
                    label="Eligible source values disclosed"
                    value={sourceReportedValueCount}
                    detail="Eligible supporting observations with disclosed values."
                  />
                  <StatusPanel
                    label="Analytical coverage"
                    value={ratio(claimOutputs.analytical_coverage_ratio)}
                    detail="Claim-level TPS/DAS output materialization coverage."
                  />
                  <StatusPanel
                    label="Authoritative sources"
                    value={[...new Set([...claimOutputs.sources, ...(sourceReportedMetrics.length ? ["IEC · SOURCE-REPORTED"] : [])])].join(" · ") || "Not materialized"}
                    detail="Calculation and source-reporting ownership."
                  />
                </div>

                {nonGraphAnalyticalOutputs.length ? (
                  <div className="border-t border-slate-200 p-6 sm:p-7">
                    <div className="min-w-0 overflow-hidden">
                      <V2AnalyticalVisualizationGallery
                        outputs={nonGraphAnalyticalOutputs}
                        intelligence={verification.claim_intelligence}
                        className="min-w-0"
                      />
                    </div>
                  </div>
                ) : null}

                {relationshipGraphOutputs.length ? (
                  <div className="border-t border-slate-200 bg-slate-50 p-6 sm:p-7">
                    <div className="mb-4">
                      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                        Relationship topology
                      </div>
                      <div className="mt-1 text-sm leading-6 text-slate-600">
                        Explicit materialized relationships are displayed in
                        dedicated graph containers so the graph canvas cannot
                        overlap adjacent analytical cards.
                      </div>
                    </div>

                    <div className="space-y-5">
                      {relationshipGraphOutputs.map((output) => (
                        <div
                          key={`${output.source_system}-${output.key}`}
                          className="min-h-[380px] min-w-0 overflow-hidden rounded-3xl"
                        >
                          <V2AnalyticalVisualization
                            output={output}
                            intelligence={verification.claim_intelligence}
                            className="h-[380px] min-w-0 sm:h-[460px]"
                          />
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}

                {claimOutputs.computed.length ? (
                  <div className="space-y-6 p-6 sm:p-7">
                    <section>
                      <div className="flex flex-wrap items-end justify-between gap-3">
                        <div>
                          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">Already-materialized metric values</div>
                          <h3 className="mt-1 text-lg font-semibold tracking-tight text-slate-950">Computed outputs for this claim version</h3>
                          <p className="mt-1 max-w-4xl text-sm leading-6 text-slate-600">These values are read directly from the locked claim&apos;s canonical DAS/TPS output projection. TTL does not recompute them here; missing values are not replaced with zeros or inferred from source-reported observations.</p>
                        </div>
                        <span className="rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.13em] text-emerald-800">{claimOutputs.computed.length} computed outputs</span>
                      </div>
                      <div className="mt-4 grid min-w-0 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                        {claimOutputs.computed.map((output) => (
                          <MetricOutputCard
                            key={`${output.source_system}-${output.key}`}
                            output={output}
                            claimOutputs={claimOutputs}
                          />
                        ))}
                      </div>
                    </section>
                    {isIdentityClaimType(verification.claim.claim_type) && claimOutputs.computed.some((output) => ["subjects", "accounts", "ownership", "account_scope", "authority", "account_operating_state"].includes(output.key.trim().toLowerCase())) ? (
                      <details className="group rounded-2xl border border-slate-200 bg-white">
                        <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-3 px-5 py-4">
                          <div><div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Supplementary structured outputs</div><div className="mt-1 text-sm font-semibold text-slate-950">Identity-specific records and account context</div><div className="mt-1 text-xs text-slate-600">Structured rows are shown only when the exact output is present in the computed set.</div></div>
                          <span className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-600"><span className="group-open:hidden">Expand detail</span><span className="hidden group-open:inline">Collapse detail</span></span>
                        </summary>
                        <div className="border-t border-slate-200 p-4 sm:p-5"><IdentityClaimOutputs computed={claimOutputs.computed} /></div>
                      </details>
                    ) : null}
                  </div>
                ) : (
                  <div className="p-6 sm:p-7">
                    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-6">
                      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                        No computed claim outputs disclosed
                      </div>
                      <div className="mt-2 text-sm leading-7 text-slate-700">
                        No claim-specific DAS or TPS output is currently in COMPUTED state
                        for this locked version. Source-reported observations, when eligible and disclosed, are listed separately below. TTL does not substitute zeros or infer calculated values from source observations.
                      </div>
                    </div>
                  </div>
                )}

                <section className="border-t border-slate-200 bg-slate-50/60 p-6 sm:p-7">
                  <div className="flex flex-wrap items-end justify-between gap-3">
                    <div className="min-w-0">
                      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">B. IEC / external source observations</div>
                      <h3 className="mt-1 text-lg font-semibold tracking-tight text-slate-950">Source observation intelligence</h3>
                      <p className="mt-1 max-w-4xl text-sm leading-6 text-slate-600">A concise summary of distinct source-reported metric series. Each row shows the latest disclosed value, comparable observed range, observation count and reporting window. Detailed observation records and technical source metadata remain available in the Internal Claim View. Values remain source-reported and are never averaged or recalculated.</p>
                    </div>
                    <span className="shrink-0 rounded-full border border-amber-200 bg-amber-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.13em] text-amber-900">{sourceMetricSummaries.length} metric series · {sourceReportedMetrics.length} observations</span>
                  </div>

                  {sourceMetricSummaries.length ? (
                    <>
                      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)_minmax(0,2fr)]">
                        <div className="rounded-xl border border-slate-200 bg-white p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Distinct metric series</div><div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{sourceMetricSummaries.length.toLocaleString("en-US")}</div></div>
                        <div className="rounded-xl border border-slate-200 bg-white p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Disclosed observations</div><div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{sourceReportedMetrics.length.toLocaleString("en-US")}</div></div>
                        <div className="rounded-xl border border-slate-200 bg-white p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Reporting sources</div><div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{sourceReportingSources.length.toLocaleString("en-US")}</div></div>
                        <div className="rounded-xl border border-slate-200 bg-white p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Reporting window</div><div className="mt-1 text-sm font-semibold leading-5 text-slate-950 xl:whitespace-nowrap xl:text-[13px]">{formatSourceSummaryWindow(sourceReportingStart, sourceReportingEnd)}</div></div>
                      </div>

                      {(sourceObservationDisclosures.syntheticReferenceData || sourceObservationDisclosures.environments.length || sourceObservationDisclosures.allNotIndependentlyVerified) ? (
                        <div className="mt-3 flex flex-wrap items-center gap-2 rounded-xl border border-amber-200 bg-amber-50/80 px-3 py-2.5">
                          <span className="text-[9px] font-semibold uppercase tracking-[0.14em] text-amber-950">Disclosure</span>
                          {sourceObservationDisclosures.syntheticReferenceData ? <span className="rounded-full border border-amber-300 bg-white px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.1em] text-amber-900">Synthetic reference data</span> : null}
                          {sourceObservationDisclosures.environments.map((environment) => <span key={environment} className="rounded-full border border-amber-300 bg-white px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.1em] text-amber-900">{display(environment)} environment</span>)}
                          {sourceObservationDisclosures.allNotIndependentlyVerified ? <span className="rounded-full border border-amber-300 bg-white px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.1em] text-amber-900">Not independently verified</span> : null}
                        </div>
                      ) : null}

                      <div
                        role="table"
                        aria-label="Source-reported metric summary"
                        className="mt-4 w-full overflow-hidden rounded-xl border border-slate-200 bg-white font-sans"
                      >
                        <div role="rowgroup">
                          <div
                            role="row"
                            className="hidden bg-slate-100 text-[9px] font-semibold uppercase leading-4 tracking-[0.08em] text-slate-600 xl:grid xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1.15fr)_minmax(0,0.95fr)_minmax(5.25rem,0.65fr)_minmax(0,1.3fr)] xl:gap-3"
                          >
                            <div role="columnheader" className="min-w-0 break-words px-3 py-3 [overflow-wrap:anywhere]">Metric / reporting source</div>
                            <div role="columnheader" className="min-w-0 break-words px-2.5 py-3 [overflow-wrap:anywhere]">Latest reported value</div>
                            <div role="columnheader" className="min-w-0 break-words px-2.5 py-3 [overflow-wrap:anywhere]">Observed range</div>
                            <div role="columnheader" className="min-w-0 break-words px-2 py-3 [overflow-wrap:anywhere]">Observations</div>
                            <div role="columnheader" className="min-w-0 break-words px-3 py-3 [overflow-wrap:anywhere]">Reporting time</div>
                          </div>
                        </div>
                        <div role="rowgroup" className="divide-y divide-slate-200">
                          {sourceMetricSummaries.map((summary) => (
                            <div
                              key={summary.seriesKey}
                              role="row"
                              className="grid min-w-0 w-full grid-cols-1 gap-3 p-3 hover:bg-slate-50/70 sm:p-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1.15fr)_minmax(0,0.95fr)_minmax(5.25rem,0.65fr)_minmax(0,1.3fr)] xl:gap-3 xl:px-3 xl:py-3"
                            >
                              <div role="cell" className="grid min-w-0 grid-cols-[minmax(112px,0.72fr)_minmax(0,1.28fr)] gap-3 xl:block xl:px-3 xl:py-3">
                                <span className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500 xl:hidden">Metric / reporting source</span>
                                <div className="min-w-0">
                                  <div className="break-words text-sm font-semibold leading-5 text-slate-950 [overflow-wrap:anywhere]">{display(summary.title || summary.metric)}</div>
                                  <div className="mt-1 break-words text-[10px] text-slate-500 [overflow-wrap:anywhere]">{humanizePublicSource(summary.source)}</div>
                                  <div className="mt-1 text-[9px] uppercase tracking-[0.1em] text-amber-800">IEC · Source-reported</div>
                                  <div className="mt-1 break-words text-[9px] text-slate-500 [overflow-wrap:anywhere]">{display(summary.verificationState)}</div>
                                </div>
                              </div>
                              <div role="cell" className="grid min-w-0 grid-cols-[minmax(112px,0.72fr)_minmax(0,1.28fr)] gap-3 xl:block xl:px-2.5 xl:py-3">
                                <span className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500 xl:hidden">Latest reported value</span>
                                <div className="min-w-0">
                                  <div className="break-words text-sm font-medium leading-5 tabular-nums text-slate-950 [overflow-wrap:anywhere]">{summary.valueAmbiguous ? "Multiple values · ordering unavailable" : formatSourceReportedValue(summary.latest.value, summary.unit)}</div>
                                  <div className="mt-1 break-words text-[9px] leading-4 text-slate-500 [overflow-wrap:anywhere]">{summary.latestDetermined ? "Latest by measurement time" : "Reported value · latest time not established"}</div>
                                </div>
                              </div>
                              <div role="cell" className="grid min-w-0 grid-cols-[minmax(112px,0.72fr)_minmax(0,1.28fr)] gap-3 xl:block xl:px-2.5 xl:py-3">
                                <span className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500 xl:hidden">Observed range</span>
                                <div className="min-w-0 break-words text-sm font-medium leading-5 tabular-nums text-slate-800 [overflow-wrap:anywhere]">
                                  {summary.hasObservedRange && summary.observedMinimum !== null && summary.observedMaximum !== null
                                    ? `${formatSourceReportedValue(summary.observedMinimum, summary.unit)} – ${formatSourceReportedValue(summary.observedMaximum, summary.unit)}`
                                    : summary.observedMinimum !== null
                                      ? formatSourceReportedValue(summary.observedMinimum, summary.unit)
                                      : "Not comparable"}
                                </div>
                              </div>
                              <div role="cell" className="grid min-w-0 grid-cols-[minmax(112px,0.72fr)_minmax(0,1.28fr)] gap-3 xl:block xl:px-2 xl:py-3">
                                <span className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500 xl:hidden">Observations</span>
                                <div className="min-w-0 text-sm font-medium leading-5 tabular-nums text-slate-800">{summary.observationCount.toLocaleString("en-US")}</div>
                              </div>
                              <div role="cell" className="grid min-w-0 grid-cols-[minmax(112px,0.72fr)_minmax(0,1.28fr)] gap-3 xl:block xl:px-3 xl:py-3">
                                <span className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500 xl:hidden">Reporting time</span>
                                <div className="min-w-0 break-words text-sm font-medium leading-5 text-slate-800 [overflow-wrap:anywhere]">{formatSourceSummaryDate(summary.periodEnd ?? summary.periodStart)}</div>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    </>
                  ) : (
                    <div className="mt-4 rounded-2xl border border-slate-200 bg-white p-5 text-sm leading-6 text-slate-600">No eligible source-reported metric values are disclosed in this locked claim projection. Unmapped, excluded, undisclosed or out-of-scope candidates are not promoted into this public summary.</div>
                  )}
                  {analyticsIntelligence?.source_observations_truncated ? <p className="mt-3 text-xs text-slate-500">The public display is capped at 250 eligible source observations. The aggregate count reflects the complete claim-scoped projection.</p> : null}
                </section>

                {(claimOutputs.unavailable.length || claimOutputs.insufficient.length || claimOutputs.not_applicable.length) ? (
                  <div className="border-t border-slate-200 bg-slate-50 px-6 py-4 sm:px-7">
                    <details>
                      <summary className="cursor-pointer text-sm font-semibold text-slate-800">
                        Output availability summary <span className="ml-1 text-xs font-normal text-slate-500">({claimOutputs.unavailable.length} unavailable · {claimOutputs.insufficient.length} insufficient · {claimOutputs.not_applicable.length} not applicable)</span>
                      </summary>
                      <div className="mt-4 grid gap-3 lg:grid-cols-3">
                        {claimOutputs.unavailable.length ? <div className="rounded-xl border border-amber-200 bg-white p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-amber-800">Unavailable</div><div className="mt-2 flex flex-wrap gap-1.5">{claimOutputs.unavailable.map((output) => <span key={`${output.source_system}-${output.key}`} className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-[10px] text-amber-900">{display(output.label)}</span>)}</div></div> : null}
                        {claimOutputs.insufficient.length ? <div className="rounded-xl border border-amber-200 bg-white p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-amber-800">Insufficient</div><div className="mt-2 flex flex-wrap gap-1.5">{claimOutputs.insufficient.map((output) => <span key={`${output.source_system}-${output.key}`} className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-[10px] text-amber-900">{display(output.label)}</span>)}</div></div> : null}
                        {claimOutputs.not_applicable.length ? <div className="rounded-xl border border-slate-200 bg-white p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Not applicable</div><div className="mt-2 flex flex-wrap gap-1.5">{claimOutputs.not_applicable.map((output) => <span key={`${output.source_system}-${output.key}`} className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] text-slate-700">{display(output.label)}</span>)}</div></div> : null}
                      </div>
                    </details>
                  </div>
                ) : null}

                <div className="border-t border-slate-200 px-6 py-4 text-xs leading-6 text-slate-500 sm:px-7">
                  Values shown above are taken from the locked public projection. Unavailable outputs are not replaced by zero and do not imply that the underlying real-world condition is absent.
                </div>
                </div>
              </div>
            </details>

            <ClaimIntelligencePublicSection intelligence={verification.claim_intelligence} claimOutputs={claimOutputs} />

            <RelationshipTopologyPublicSection relationships={verification.relationships} />

            <section>
              <SectionHeading
                index="06"
                eyebrow="TVS verification"
                title="Claim-specific verification certificate"
                description="TVS owns the verification result, score, certificate identity, limitations and issuance timing."
              />
              <div className="mt-5 overflow-hidden rounded-2xl border border-slate-300 bg-slate-50">
                <div className="grid lg:grid-cols-[1fr_280px]">
                  <div className="p-6 sm:p-7">
                    <div className="grid gap-4 sm:grid-cols-2">
                      <Card label="Verification state" value={display(verification.verification.state)} />
                      <Card label="Verification band" value={band} />
                      <Card label="Verification score" value={scoreValue} />
                      <Card label="Certificate version" value={display(verification.verification.version)} />
                      <Card label="Generated at" value={dateValue(verification.verification.generated_at)} />
                      <Card label="Certificate identity" value={verification.verification.certificate_id} />
                    </div>
                  </div>
                  <div className="border-t border-slate-300 bg-[#030817] p-6 text-white lg:border-l lg:border-t-0 sm:p-7">
                    <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                      Issuance posture
                    </div>
                    <div className="mt-4 text-3xl font-semibold">{band}</div>
                    <div className="mt-2 text-sm leading-6 text-slate-300">
                      Verification result issued against the defined claim, evidence universe,
                      methodology and limitations.
                    </div>
                  </div>
                </div>

                {verification.verification.limitations.length ? (
                  <div className="border-t border-amber-300 bg-amber-50 px-6 py-5 text-sm leading-7 text-amber-950 sm:px-7">
                    <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-amber-800">
                      Recorded TVS limitations
                    </div>
                    <div className="mt-2">{verification.verification.limitations.join(" ")}</div>
                  </div>
                ) : null}

                {verification.verification.notes.length ? (
                  <div className="border-t-2 border-slate-200 bg-white px-6 py-5 text-sm leading-7 text-slate-700 sm:px-7">
                    <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                      Verification notes
                    </div>
                    <div className="mt-2">{verification.verification.notes.join(" ")}</div>
                  </div>
                ) : null}
              </div>
            </section>

            {verification.governance_history ? (
              <GovernanceHistorySection history={verification.governance_history} />
            ) : null}

            <section>
              <SectionHeading
                index="08"
                eyebrow="Artifact integrity"
                title="Identity, integrity and authenticity boundary"
              />
              <div className="mt-5 grid gap-4 lg:grid-cols-[1.15fr_0.85fr]">
                <div className="grid gap-4 sm:grid-cols-2">
                  <Card label="Certificate identity" value={verification.artifact.certificate_identity} />
                  <Card label="Claim hash" value={verification.artifact.claim_hash || "Not available"} />
                  <Card label="Artifact comparison" value={display(verification.artifact.artifact_match_status)} detail={verification.artifact.artifact_match_reason} />
                  <Card label="Digital signature" value={display(verification.artifact.signature_status)} />
                </div>
                <div className="rounded-2xl border-2 border-amber-300 bg-amber-50 p-6 shadow-[0_4px_14px_rgba(180,83,9,0.07)]">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-amber-900">
                    Forensic boundary
                  </div>
                  <div className="mt-3 text-sm leading-7 text-amber-950">
                    A resolved verification record confirms the canonical record addressed by
                    the certificate. It does not, by itself, prove that a separate PDF or
                    artifact copy matches the registered artifact bytes.
                  </div>
                </div>
              </div>
              <PublicArtifactIntegrityCheck
                proof={verification.artifact_integrity ?? null}
                proofs={verification.artifact_integrity_proofs ?? []}
              />
            </section>

            <section>
              <SectionHeading
                index="09"
                eyebrow="QR verification gateway"
                title="Canonical verification gateway"
                description="The QR code is a locator to the canonical TTL verification endpoint. It is not the cryptographic proof."
              />
              <div className="mt-5 grid gap-6 lg:grid-cols-[230px_1fr]">
                <div className="flex items-center justify-center rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
                  <img
                    src={qrImageUrl}
                    alt="Trading Truth Layer canonical verification QR locator"
                    width={190}
                    height={190}
                    className="h-[190px] w-[190px]"
                  />
                </div>
                <div className="rounded-2xl border border-slate-300 bg-slate-50 p-6">
                  <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
                    Trusted locator
                  </div>
                  <div className="mt-3 break-all rounded-xl border border-slate-300 bg-white px-4 py-4 font-mono text-xs leading-6 text-slate-700">
                    {publicVerificationUrl}
                  </div>
                  <div className="mt-5 grid gap-4 md:grid-cols-2">
                    <Card label="Gateway role" value={display(verification.qr_gateway.role)} detail="The QR encodes a trusted locator." />
                    <Card label="Cryptographic proof" value="NOT THE QR" detail="Hashes and signatures provide integrity/authenticity when artifact bytes are supplied." />
                  </div>
                  <div className="mt-5 flex flex-wrap gap-3">
                    <a href={publicVerificationUrl} className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800">
                      Open canonical endpoint
                    </a>
                    <a href={PUBLIC_SITE_ORIGIN} className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 hover:bg-slate-100">
                      Trading Truth Layer
                    </a>
                  </div>
                </div>
              </div>
            </section>

            <section>
              <SectionHeading
                index="10"
                eyebrow="Lifecycle and issuance history"
                title="Controlled publication timeline"
              />
              <div className="mt-5 grid gap-4 md:grid-cols-3">
                <TimelineCard label="Verified at" value={dateValue(verification.lifecycle.verified_at)} />
                <TimelineCard label="Published at" value={dateValue(verification.lifecycle.published_at)} />
                <TimelineCard label="Locked at" value={dateValue(verification.lifecycle.locked_at)} emphasized />
              </div>
            </section>

            <section className="rounded-3xl bg-[#030817] p-6 text-slate-200 shadow-sm sm:p-8">
              <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
                Reliance and scope statement
              </div>
              <p className="mt-4 max-w-5xl text-sm leading-7 text-slate-200">
                This record states what TTL verified for the defined claim, evidence universe,
                methodology, timing and limitations represented above. It is not a guarantee
                of future performance and does not constitute an investment, credit or
                allocation decision.
              </p>
              <div className="mt-6 grid gap-4 sm:grid-cols-3">
                <Card label="Disclosure" value={display(verification.public_trust.disclosure_class)} />
                <Card label="Reliance" value={display(verification.public_trust.reliance_class)} />
                <Card label="Portability" value={display(verification.public_trust.portability)} />
              </div>
            </section>

            <footer className="border-t-2 border-slate-200 pt-6 text-xs leading-6 text-slate-500">
              <div className="font-semibold text-slate-700">
                Trading Truth Layer · Canonical Public Verification Record
              </div>
              {verification.notices.map((notice, index) => (
                <div key={`${notice}-${index}`} className="mt-1">
                  {notice}
                </div>
              ))}
            </footer>
          </div>
        </div>
      </div>
    </main>
  );
}

function SectionHeading({
  index,
  eyebrow,
  title,
  description,
}: {
  index: string;
  eyebrow: string;
  title: string;
  description?: string;
}) {
  return (
    <div className="border-b-2 border-slate-200 pb-5">
      <div className="flex items-center gap-3 sm:gap-4">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-slate-700 bg-slate-950 text-[10px] font-semibold tracking-[0.08em] text-white sm:h-10 sm:w-10">
          {index}
        </span>
        <div className="min-w-0">
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
            Section {index.padStart(2, "0")} · {eyebrow}
          </div>
          <h2 className="mt-1 text-2xl font-semibold tracking-tight text-slate-950 sm:text-[26px]">
            {title}
          </h2>
        </div>
      </div>
      {description ? (
        <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600 sm:ml-14">
          {description}
        </p>
      ) : null}
    </div>
  );
}

function StatusPanel({
  label,
  value,
  detail,
}: {
  label: string;
  value: React.ReactNode;
  detail?: React.ReactNode;
}) {
  return (
    <div className="bg-white p-5">
      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
        {label}
      </div>
      <div className="mt-2 break-words text-sm font-semibold text-slate-950">
        {value}
      </div>
      {detail ? (
        <div className="mt-1 text-xs leading-5 text-slate-600">{detail}</div>
      ) : null}
    </div>
  );
}


type PublicComputedOutput = NonNullable<
  VerificationResponse["claim_outputs"]
>["computed"][number];

type IdentityObservationRow = {
  label: string;
  secondary?: string | null;
  tertiary?: string | null;
};

function isIdentityClaimType(claimType: string): boolean {
  return display(claimType).replace(/\s+/g, "_").toUpperCase() === "IDENTITY";
}

function publicRelationshipGraphOutput(
  output: PublicComputedOutput,
): boolean {
  const normalizedKey = normalizeOutputKey(output.key);
  const visualizationKind = String(
    output.visualization?.kind ?? "",
  )
    .trim()
    .toUpperCase();

  return (
    visualizationKind === "RELATIONSHIP_GRAPH" ||
    normalizedKey.includes("relationship_graph") ||
    normalizedKey.includes("relationshipgraph")
  );
}

function readQuestionCandidate(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const normalized = value.trim();
  return normalized || null;
}

function submittedClaimQuestion(
  claim: VerificationResponse["claim"],
): string | null {
  const raw = claim as VerificationResponse["claim"] & {
    submitted_question?: unknown;
    user_question?: unknown;
    authored_question?: unknown;
    authoring_question?: unknown;
    claim_specific_question?: unknown;
    authoring_contract?: unknown;
  };

  const directCandidates = [
    raw.submitted_question,
    raw.user_question,
    raw.authored_question,
    raw.authoring_question,
    raw.claim_specific_question,
  ];

  for (const candidate of directCandidates) {
    const question = readQuestionCandidate(candidate);
    if (question) return question;
  }

  if (isRecord(raw.authoring_contract)) {
    const contractCandidates = [
      raw.authoring_contract.submitted_question,
      raw.authoring_contract.user_question,
      raw.authoring_contract.authored_question,
      raw.authoring_contract.authoring_question,
      raw.authoring_contract.claim_specific_question,
      raw.authoring_contract.question,
    ];

    for (const candidate of contractCandidates) {
      const question = readQuestionCandidate(candidate);
      if (question) return question;
    }
  }

  return null;
}

function outputStatus(output: PublicComputedOutput): string {
  const normalized = output.source_system ? display(output.source_system) : "DAS";
  return normalized.toUpperCase() === "DAS" ? "COMPUTED" : normalized.toUpperCase();
}

function outputByKey(
  outputs: PublicComputedOutput[],
  key: string,
): PublicComputedOutput | undefined {
  return outputs.find((output) => output.key === key);
}

function identityCompactValues(
  value: unknown,
  key: string,
): string[] {
  const rawItems = Array.isArray(value)
    ? value
    : value == null
      ? []
      : [value];

  const values: string[] = [];

  for (const item of rawItems) {
    if (isRecord(item)) {
      if (key === "accounts") {
        const name =
          readStringField(item.account_name) ??
          readStringField(item.accountName) ??
          readStringField(item.broker_account_name) ??
          readStringField(item.name) ??
          readStringField(item.display_name) ??
          readStringField(item.label);

        const id =
          readStringField(item.account_id) ??
          readStringField(item.accountId) ??
          readStringField(item.broker_account_id) ??
          readStringField(item.provider_account_id) ??
          readStringField(item.id) ??
          readStringField(item.number) ??
          readStringField(item.login);

        const textValue = [name, id].filter(Boolean).join(" · ");
        if (textValue) values.push(display(textValue));
        continue;
      }

      const scalar = Object.entries(item)
        .filter(([, field]) => field !== null && field !== undefined && field !== "")
        .map(([field, fieldValue]) => `${display(field)}: ${structuredMetricText(fieldValue)}`)
        .join(" · ");

      if (scalar) values.push(scalar);
      continue;
    }

    if (typeof item === "string" || typeof item === "number" || typeof item === "boolean") {
      values.push(display(String(item)));
    }
  }

  return Array.from(new Set(values));
}

function readSubjectRows(value: unknown): IdentityObservationRow[] {
  const rawItems = Array.isArray(value)
    ? value
    : value == null
      ? []
      : [value];

  const rows: IdentityObservationRow[] = [];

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
        label: display(subject),
        secondary: subjectId,
        tertiary: source ? display(source) : null,
      });
      continue;
    }

    if (typeof item === "string" || typeof item === "number") {
      const valueText = display(String(item));
      if (valueText) {
        rows.push({ label: valueText });
      }
    }
  }

  return dedupeIdentityRows(rows);
}

function readAuthorityRows(value: unknown): IdentityObservationRow[] {
  const rawItems = Array.isArray(value)
    ? value
    : value == null
      ? []
      : [value];

  const rows: IdentityObservationRow[] = [];

  for (const item of rawItems) {
    if (!isRecord(item)) continue;

    const source =
      readStringField(item.source) ??
      readStringField(item.source_type) ??
      readStringField(item.authority_source);

    const accountName =
      readStringField(item.account_name) ??
      readStringField(item.accountName) ??
      readStringField(item.broker_account_name) ??
      readStringField(item.name) ??
      readStringField(item.display_name);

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
      const normalizedAuthority = display(authority);
      if (!normalizedAuthority) continue;
      if (!accountName && !accountId) continue;

      rows.push({
        label: accountName ? display(accountName) : "Account name not supplied",
        secondary: accountId,
        tertiary: `${normalizedAuthority}${source ? ` · ${display(source)}` : ""}`,
      });
    }
  }

  return dedupeIdentityRows(rows);
}

function readAccountOperatingStateRows(value: unknown): IdentityObservationRow[] {
  const rawItems = Array.isArray(value)
    ? value
    : value == null
      ? []
      : [value];

  const rows: IdentityObservationRow[] = [];

  for (const item of rawItems) {
    if (!isRecord(item)) continue;

    const state =
      readStringField(item.state) ??
      readStringField(item.account_state) ??
      readStringField(item.operating_state) ??
      readStringField(item.status);

    if (!state) continue;

    const accountName =
      readStringField(item.account_name) ??
      readStringField(item.accountName) ??
      readStringField(item.name) ??
      readStringField(item.display_name);

    const accountId =
      readStringField(item.account_id) ??
      readStringField(item.accountId) ??
      readStringField(item.broker_account_id) ??
      readStringField(item.provider_account_id) ??
      readStringField(item.id) ??
      readStringField(item.number) ??
      readStringField(item.login);

    if (!accountName && !accountId) continue;

    rows.push({
      label: accountName ? display(accountName) : "Account name not supplied",
      secondary: accountId,
      tertiary: display(state),
    });
  }

  return dedupeIdentityRows(rows);
}

function dedupeIdentityRows(rows: IdentityObservationRow[]): IdentityObservationRow[] {
  const deduped = new Map<string, IdentityObservationRow>();

  for (const row of rows) {
    const key = `${row.label}::${row.secondary ?? ""}::${row.tertiary ?? ""}`;
    if (!deduped.has(key)) {
      deduped.set(key, row);
    }
  }

  return Array.from(deduped.values()).sort((a, b) =>
    `${a.label} ${a.secondary ?? ""}`.localeCompare(
      `${b.label} ${b.secondary ?? ""}`,
    ),
  );
}

function IdentityStatusPill({ value }: { value: string }) {
  const normalized = value.toUpperCase();
  const success = normalized === "COMPUTED";

  return (
    <span
      className={`inline-flex rounded-full border px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.14em] ${
        success
          ? "border-emerald-300 bg-emerald-50 text-emerald-800"
          : "border-amber-300 bg-amber-50 text-amber-900"
      }`}
    >
      {display(value)}
    </span>
  );
}

function IdentityOutputHeader({
  title,
  description,
  status,
  countLabel,
}: {
  title: string;
  description: string;
  status: string;
  countLabel?: string;
}) {
  return (
    <div className="border-b border-slate-200 bg-slate-950 px-6 py-5 text-white">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-300">
            Identity analytics
          </div>
          <div className="mt-1 text-xl font-semibold tracking-tight">{title}</div>
          <div className="mt-1 max-w-3xl text-sm leading-6 text-slate-300">
            {description}
          </div>
        </div>
        <div className="flex items-center gap-2">
          {countLabel ? (
            <span className="rounded-full border border-slate-600 bg-slate-900 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-300">
              {countLabel}
            </span>
          ) : null}
          <IdentityStatusPill value={status} />
        </div>
      </div>
    </div>
  );
}

function IdentityCompactOutput({
  title,
  output,
}: {
  title: string;
  output?: PublicComputedOutput;
}) {
  const values = output ? identityCompactValues(output.value, output.key) : [];

  return (
    <div className="rounded-2xl border-2 border-slate-300 bg-white p-5 shadow-[0_4px_14px_rgba(15,23,42,0.06)]">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
          {title}
        </div>
        <IdentityStatusPill value={output ? "COMPUTED" : "NOT MATERIALIZED"} />
      </div>

      <div className="mt-4 text-[11px] font-medium uppercase tracking-[0.14em] text-slate-500">
        Source: DAS
      </div>

      <div className="mt-3">
        {values.length ? (
          <div className="flex flex-wrap gap-2">
            {values.map((item, index) => (
              <span
                key={`${title}-${index}`}
                className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm font-semibold leading-6 text-slate-900"
              >
                {item}
              </span>
            ))}
          </div>
        ) : (
          <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-600">
            No canonical value displayed.
          </div>
        )}
      </div>

      {output?.methodology ? (
        <div className="mt-4 border-t border-slate-100 pt-3 text-xs leading-5 text-slate-600">
          <span className="font-semibold text-slate-700">Method:</span>{" "}
          {output.methodology}
        </div>
      ) : null}
    </div>
  );
}

function IdentityObservationTable({
  title,
  description,
  output,
  rows,
  columns,
}: {
  title: string;
  description: string;
  output?: PublicComputedOutput;
  rows: IdentityObservationRow[];
  columns: [string, string, string];
}) {
  const status = output ? outputStatus(output) : "NOT MATERIALIZED";

  return (
    <div className="overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-sm">
      <IdentityOutputHeader
        title={title}
        description={description}
        status={status}
        countLabel={rows.length ? `${rows.length} OBSERVED` : undefined}
      />

      <div className="px-6 py-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">
              Explicit evidence association
            </div>
            <div className="mt-1 text-xs leading-5 text-slate-600">
              Values are presented from the canonical DAS output for this exact
              locked claim version. The public page does not infer additional
              identity facts.
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] font-medium uppercase tracking-[0.12em] text-slate-600">
            Source: DAS
          </div>
        </div>

        {rows.length ? (
          <div className="max-h-[28rem] overflow-auto rounded-2xl border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200 text-left">
              <thead className="sticky top-0 z-10 bg-slate-50">
                <tr>
                  {columns.map((column) => (
                    <th
                      key={column}
                      className="bg-slate-50 px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500"
                    >
                      {column}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {rows.map((row, index) => (
                  <tr key={`${title}-${row.label}-${row.secondary}-${index}`}>
                    <td className="px-5 py-4 align-top">
                      <div className="font-semibold text-slate-950">{row.label}</div>
                    </td>
                    <td className="px-5 py-4 align-top">
                      <div className="font-mono text-sm text-slate-700">
                        {row.secondary ?? "Not separately supplied"}
                      </div>
                    </td>
                    <td className="px-5 py-4 align-top">
                      <span className="inline-flex rounded-full border border-slate-300 bg-slate-100 px-3 py-1.5 text-[10px] font-semibold tracking-[0.08em] text-slate-800">
                        {row.tertiary ?? "Not supplied"}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="rounded-2xl border border-amber-200 bg-amber-50 px-5 py-4 text-sm leading-6 text-amber-900">
            {output
              ? `DAS reported ${display(status).toLowerCase()}, but no renderable observation rows were supplied.`
              : "This output is not currently materialized for the claim version."}
          </div>
        )}

        {output?.methodology ? (
          <div className="mt-4 text-xs leading-5 text-slate-600">
            <span className="font-semibold text-slate-700">Method:</span>{" "}
            {output.methodology}
          </div>
        ) : null}
      </div>
    </div>
  );
}


function AccountOperatingEnvironmentPublicSection({
  computed,
}: {
  computed: PublicComputedOutput[];
}) {
  const accounts = outputByKey(computed, "accounts");
  const accountScope = outputByKey(computed, "account_scope");
  const operatingState = outputByKey(computed, "account_operating_state");

  const rawRows = operatingState
    ? (
        Array.isArray(operatingState.value)
          ? operatingState.value
          : operatingState.value == null
            ? []
            : [operatingState.value]
      )
    : [];

  const rows = rawRows
    .filter(isRecord)
    .map((item) => {
      const accountName =
        readStringField(item.account_name) ??
        readStringField(item.accountName) ??
        readStringField(item.name) ??
        readStringField(item.display_name) ??
        "Account name not supplied";

      const accountId =
        readStringField(item.account_id) ??
        readStringField(item.accountId) ??
        readStringField(item.broker_account_id) ??
        readStringField(item.provider_account_id) ??
        readStringField(item.id) ??
        readStringField(item.number) ??
        readStringField(item.login) ??
        "Not separately supplied";

      const rawState =
        readStringField(item.state) ??
        readStringField(item.account_state) ??
        readStringField(item.operating_state) ??
        readStringField(item.status) ??
        readStringField(item.environment) ??
        "Not established";

      const environment =
        readStringField(item.environment) ??
        readStringField(item.account_environment) ??
        rawState;

      const provider =
        readStringField(item.provider_name) ??
        readStringField(item.provider) ??
        readStringField(item.broker) ??
        readStringField(item.platform) ??
        "Not supplied";

      const server =
        readStringField(item.broker_server) ??
        readStringField(item.server) ??
        "Not supplied";

      const currency =
        readStringField(item.account_currency) ??
        readStringField(item.currency) ??
        "Not supplied";

      return {
        accountName,
        accountId,
        state: display(rawState),
        environment: display(environment),
        provider: display(provider),
        server: display(server),
        currency: display(currency),
      };
    })
    .filter(
      (row) =>
        row.accountName !== "Account name not supplied" ||
        row.accountId !== "Not separately supplied",
    );

  const distinctEnvironments = Array.from(
    new Set(rows.map((row) => row.environment).filter(Boolean)),
  );

  const accountCount =
    typeof accounts?.value === "number"
      ? accounts.value
      : Array.isArray(accounts?.value)
        ? accounts.value.length
        : rows.length;

  const scopeValues = accountScope
    ? (
        Array.isArray(accountScope.value)
          ? accountScope.value
          : accountScope.value == null
            ? []
            : [accountScope.value]
      )
        .filter((item) => item !== null && item !== undefined)
        .map((item) =>
          display(typeof item === "object" ? JSON.stringify(item) : item),
        )
    : [];

  const status = operatingState
    ? outputStatus(operatingState)
    : accounts
      ? outputStatus(accounts)
      : "NOT MATERIALIZED";

  const statusClass =
    status === "COMPUTED"
      ? "border-emerald-300 bg-emerald-50 text-emerald-800"
      : "border-amber-300 bg-amber-50 text-amber-900";

  return (
    <details className="group mt-6 overflow-hidden rounded-2xl border-2 border-slate-200 bg-white shadow-sm">
      <summary className="flex cursor-pointer list-none items-start justify-between gap-5 p-5 sm:p-6">
        <div className="min-w-0">
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
            Account &amp; operating environment
          </div>
          <h3 className="mt-1 text-xl font-semibold tracking-tight text-slate-950 sm:text-2xl">
            What account environment does the evidence represent?
          </h3>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">
            Canonical DAS account context for the exact locked claim version.
            TTL exposes only explicitly materialized account identity and
            operating-state information; it does not infer LIVE, DEMO, PAPER,
            FUNDED or simulated status from trading metrics.
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <span
            className={`rounded-full border px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] ${statusClass}`}
          >
            {display(status)}
          </span>
          <span className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600">
            <span className="group-open:hidden">Expand</span>
            <span className="hidden group-open:inline">Collapse</span>
          </span>
        </div>
      </summary>

      <div className="border-t-2 border-slate-200 bg-slate-50 p-5 sm:p-6">
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Card
            label="Accounts observed"
            value={accountCount || "Not supplied"}
            detail="Accounts represented in the canonical claim-scoped DAS output."
          />
          <Card
            label="Operating environments"
            value={
              distinctEnvironments.length
                ? distinctEnvironments.join(" · ")
                : "Not established"
            }
            detail="Explicit account environment/state observations only."
          />
          <Card
            label="Account scope"
            value={scopeValues.length ? scopeValues.join(" · ") : "Not supplied"}
            detail="Canonical account-scope output when materialized."
          />
          <Card
            label="State source"
            value="DAS"
            detail="Account context is projected from the canonical analytical state."
          />
        </div>

        {rows.length ? (
          <div className="mt-5 overflow-auto rounded-2xl border border-slate-300 bg-white">
            <table className="min-w-full divide-y divide-slate-200 text-left">
              <thead className="bg-slate-50">
                <tr>
                  {[
                    "Account",
                    "Account ID",
                    "Environment / State",
                    "Provider / Platform",
                    "Server",
                    "Currency",
                  ].map((column) => (
                    <th
                      key={column}
                      className="px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500"
                    >
                      {column}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {rows.map((row, index) => (
                  <tr key={`${row.accountName}-${row.accountId}-${index}`}>
                    <td className="px-4 py-4 align-top text-sm font-semibold text-slate-950">
                      {row.accountName}
                    </td>
                    <td className="px-4 py-4 align-top font-mono text-xs text-slate-700">
                      {row.accountId}
                    </td>
                    <td className="px-4 py-4 align-top">
                      <span className="inline-flex rounded-full border border-blue-300 bg-blue-50 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.1em] text-blue-800">
                        {row.environment}
                      </span>
                      <div className="mt-1 text-xs text-slate-500">
                        State · {row.state}
                      </div>
                    </td>
                    <td className="px-4 py-4 align-top text-sm text-slate-700">
                      {row.provider}
                    </td>
                    <td className="px-4 py-4 align-top text-sm text-slate-700">
                      {row.server}
                    </td>
                    <td className="px-4 py-4 align-top text-sm text-slate-700">
                      {row.currency}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="mt-5 rounded-2xl border border-amber-200 bg-amber-50 p-5 text-sm leading-7 text-amber-950">
            Account-level operating environment is not currently materialized
            as a renderable public output for this locked claim version. TTL
            does not infer LIVE/DEMO/PAPER/FUNDED status from trading metrics.
          </div>
        )}

        {operatingState?.methodology ? (
          <div className="mt-4 text-xs leading-5 text-slate-600">
            <span className="font-semibold text-slate-700">Method:</span>{" "}
            {operatingState.methodology}
          </div>
        ) : null}
      </div>
    </details>
  );
}

function IdentityClaimOutputs({
  computed,
}: {
  computed: PublicComputedOutput[];
}) {
  const subjects = outputByKey(computed, "subjects");
  const accounts = outputByKey(computed, "accounts");
  const ownership = outputByKey(computed, "ownership");
  const accountScope = outputByKey(computed, "account_scope");
  const authority = outputByKey(computed, "authority");
  const operatingState = outputByKey(computed, "account_operating_state");

  return (
    <div className="space-y-5">
      <div className="grid gap-5 md:grid-cols-3">
        <IdentityCompactOutput title="Accounts" output={accounts} />
        <IdentityCompactOutput title="Ownership" output={ownership} />
        <IdentityCompactOutput title="Account Scope" output={accountScope} />
      </div>

      <IdentityObservationTable
        title="Subjects"
        description="Identity subjects explicitly exposed by canonical claim-scoped DAS output."
        output={subjects}
        rows={subjects ? readSubjectRows(subjects.value) : []}
        columns={["Observed Subject", "Subject ID", "Evidence Source"]}
      />

      <IdentityObservationTable
        title="Authority & Permissions"
        description="Explicit authority, role or permission attributes observed for the supplied authentication/account evidence."
        output={authority}
        rows={authority ? readAuthorityRows(authority.value) : []}
        columns={["Account", "Account ID", "Authority / Source"]}
      />

      <IdentityObservationTable
        title="Account Operating State"
        description="Explicit account-to-state associations observed within the claim-scoped evidence."
        output={operatingState}
        rows={
          operatingState
            ? readAccountOperatingStateRows(operatingState.value)
            : []
        }
        columns={["Observed Account", "Account ID", "Operating State"]}
      />
    </div>
  );
}

function MetricOutputCard({
  output,
  claimOutputs,
}: {
  output: NonNullable<VerificationResponse["claim_outputs"]>["computed"][number];
  claimOutputs: NonNullable<VerificationResponse["claim_outputs"]>;
}) {
  const isDas = output.source_system === "DAS";
  const sourceClass = isDas
    ? "border-indigo-200 bg-indigo-50 text-indigo-800"
    : "border-emerald-200 bg-emerald-50 text-emerald-800";
  const measurement = publicMeasurementForOutput(claimOutputs, output);
  const summary = summarizePublicMetricOutput(output);

  return (
    <article className="min-w-0 overflow-hidden rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition hover:shadow-md">
      <header className="flex min-w-0 items-start justify-between gap-3">
        <div className="min-w-0 break-words text-sm font-semibold text-slate-950">{display(output.label)}</div>
        <span className={`shrink-0 rounded-full border px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.14em] ${sourceClass}`}>{display(output.source_system)}</span>
      </header>

      <div className="mt-4 rounded-xl bg-slate-50 p-4">
        <div className="text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Materialized value</div>
        <div className="mt-1 break-words text-lg font-semibold leading-7 tracking-tight text-slate-950">
          {summary.structured ? summary.headline : formatPublicMetricValue(output.value, measurement)}
        </div>
        {summary.structured && summary.detail ? <p className="mt-2 break-words text-xs leading-5 text-slate-600">{summary.detail}</p> : null}
      </div>

      <div className="mt-3 flex min-w-0 flex-wrap gap-2">
        <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-emerald-800">Computed by owner</span>
        {measurement?.unit ? <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[9px] font-medium uppercase tracking-[0.12em] text-slate-600">{humanizeMeasurementUnit(measurement.unit)}</span> : null}
        {measurement?.currency ? <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-600">{measurement.currency}</span> : null}
      </div>
      <div className="mt-3 border-t border-slate-100 pt-3 text-[11px] leading-5 text-slate-500">
        {output.methodology ? "Calculation method is recorded by the owning system." : "Calculation method was not supplied in the public projection."}
      </div>
    </article>
  );
}

function DefinitionPanel({
  label,
  value,
}: {
  label: string;
  value: React.ReactNode;
}) {
  return (
    <div className="rounded-2xl border-2 border-slate-300 bg-slate-50 p-5">
      <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
        {label}
      </div>
      <div className="mt-2 text-sm leading-7 text-slate-800">{value}</div>
    </div>
  );
}

function ExpandableDefinitionPanel({
  label,
  values,
}: {
  label: string;
  values: string[];
}) {
  const itemCount = values.filter((value) => typeof value === "string" && value.trim()).length;

  return (
    <details className="group min-w-0 overflow-hidden rounded-2xl border-2 border-slate-300 bg-slate-50 shadow-sm">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-4 p-5 marker:content-none [&::-webkit-details-marker]:hidden focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-[-3px] focus-visible:outline-blue-600">
        <div className="min-w-0">
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
            {label}
          </div>
          <div className="mt-2 text-sm font-semibold text-slate-950">
            {itemCount.toLocaleString("en-US")} {itemCount === 1 ? "item" : "items"}
          </div>
        </div>
        <span className="inline-flex shrink-0 items-center gap-2 rounded-full border border-slate-300 bg-white px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600">
          <span className="group-open:hidden">Expand</span>
          <span className="hidden group-open:inline">Collapse</span>
          <svg
            aria-hidden="true"
            className="h-3.5 w-3.5 transition-transform duration-200 group-open:rotate-180"
            viewBox="0 0 16 16"
            fill="none"
          >
            <path d="m3.5 6 4.5 4 4.5-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </span>
      </summary>
      <div className="max-h-72 overflow-y-auto border-t border-slate-200 bg-white p-5">
        {tags(values)}
      </div>
    </details>
  );
}

function TimelineCard({
  label,
  value,
  emphasized = false,
}: {
  label: string;
  value: React.ReactNode;
  emphasized?: boolean;
}) {
  return (
    <div
      className={`rounded-2xl border p-5 shadow-sm ${
        emphasized
          ? "border-2 border-emerald-300 bg-emerald-50 shadow-[0_4px_14px_rgba(5,150,105,0.10)]"
          : "border-slate-200 bg-white"
      }`}
    >
      <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
        {label}
      </div>
      <div className="mt-2 text-sm font-semibold leading-6 text-slate-950">
        {value}
      </div>
    </div>
  );
}
