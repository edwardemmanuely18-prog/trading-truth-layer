import { apiFetch } from "./api";

export type MarketEnvironmentOverview = {
  workspace_id: number;
  domain: string;
  dimensions: number;
  sources: number;
  datasets: number;
  series: number;
  latest_states: MarketEnvironmentState[];
  principles: {
    universal_market_score: boolean;
    causal_inference: boolean;
    regime_enabled: boolean;
    claim_scope_authority: string;
  };
  provider_readiness?: {
    scope: string;
    summary: {
      total: number;
      credentials_configured: number;
      credentials_not_required: number;
      last_successful: number;
      not_tested: number;
      credentials_missing: number;
      license_required: number;
      recent_failure: number;
      disabled: number;
      not_configured: number;
    };
    items: MarketEnvironmentProviderReadiness[];
    interpretation: string;
  };
  data_health?: {
    scope: string;
    current_observations: number;
    series_with_observations: number;
    latest_observation_period?: string | null;
    latest_ingested_at?: string | null;
  };
  acquisition_summary?: {
    scope: string;
    total: number;
    succeeded: number;
    failed: number;
    pending: number;
    running: number;
    cancelled: number;
    last_success_at?: string | null;
  };
};

export type MarketEnvironmentProviderReadiness = {
  source_id: string;
  source_code: string;
  source_name: string;
  authority_class: string;
  producer_authority?: string | null;
  base_url: string;
  documentation_url: string;
  authentication_type: string;
  licensing_class: string;
  terms_url?: string | null;
  source_enabled: boolean;
  connector_enabled: boolean;
  connector_present: boolean;
  credential_status: string;
  required_env_names: string[];
  missing_env_names: string[];
  licensing_status: string;
  health_status: string;
  last_success_at?: string | null;
  last_failure_at?: string | null;
  last_error_code?: string | null;
  credential_values_exposed: false;
  readiness_scope: string;
};

export type MarketEnvironmentSource = {
  id: string;
  source_code: string;
  source_name: string;
  authority_class: string;
  producer_authority?: string | null;
  base_url: string;
  documentation_url: string;
  authentication_type: string;
  licensing_class: string;
  terms_url?: string | null;
  enabled: boolean;
  source_metadata: Record<string, unknown>;
};

export type MarketEnvironmentConnector = {
  id: string;
  source_id: string;
  connector_code: string;
  connector_version: string;
  enabled: boolean;
  credential_env_names: string[];
  configuration: Record<string, unknown>;
  licensing_status: string;
  last_success_at?: string | null;
  last_failure_at?: string | null;
  last_error_code?: string | null;
  credential_values_exposed: false;
};

export type MarketEnvironmentDataset = {
  id: string;
  source_id: string;
  dataset_code: string;
  dataset_name: string;
  description?: string | null;
  default_frequency?: string | null;
  enabled: boolean;
  schedule_interval_minutes?: number | null;
  revision_policy?: string | null;
};

export type MarketEnvironmentSeries = {
  id: string;
  dataset_id: string;
  series_code: string;
  source_series_key: string;
  series_name: string;
  dimension_code: string;
  producer_authority?: string | null;
  native_unit?: string | null;
  currency_code?: string | null;
  frequency?: string | null;
  directional_role: string;
  series_metadata: Record<string, unknown>;
};

export type MarketEnvironmentAcquisitionSeriesGuidance = {
  series_code: string;
  series_name: string;
  source_series_key?: string | null;
  dimension_code?: string | null;
  frequency: string;
  frequency_label: string;
  reference_period_definition: string;
  native_unit?: string | null;
  currency_code?: string | null;
  seasonal_adjustment: string;
  temporal_capability: string;
  temporal_capability_label: string;
  vintage_support: string;
  lookback_days?: number | null;
  lookback_months?: number | null;
  lookback_label: string;
  collection_guidance: string;
  release_schedule: string;
  metadata_basis: string;
  availability: {
    current_observation_count: number;
    collection_window_count: number;
    source_timed_observation_count: number;
    linked_release_published_at_count: number;
    linked_release_vintage_count: number;
    observation_date_only_count: number;
    unknown_or_unresolved_timing_count: number;
    first_observation_period?: string | null;
    latest_observation_period?: string | null;
    inventory_basis: string;
    coverage_status: string;
    period_gap_assessment: string;
  };
};

export type MarketEnvironmentAcquisitionIntelligence = {
  dataset: {
    id: string;
    dataset_code: string;
    dataset_name: string;
    description?: string | null;
    default_frequency?: string | null;
    revision_policy?: string | null;
    schedule_interval_minutes?: number | null;
    enabled: boolean;
  };
  provider: {
    source_code: string;
    source_name: string;
    documentation_url?: string | null;
    terms_url?: string | null;
    base_url?: string | null;
    authentication_type: string;
    authority_class: string;
    licensing_class: string;
    connector_code?: string | null;
    connector_present: boolean;
    connector_enabled: boolean;
    source_enabled: boolean;
    licensing_status: string;
    readiness_status: string;
    missing_environment_names: string[];
    last_success_at?: string | null;
    last_failure_at?: string | null;
    last_error_code?: string | null;
    credential_values_exposed: false;
  };
  dataset_guidance: {
    collection_summary: string;
    collection_method: string;
    period_selection: string;
    availability_method: string;
    endpoint_limitations: string;
    metadata_basis: string;
  };
  collection_modes: Array<{ code: string; label: string; description: string }>;
  selected_series_count: number;
  guidance_scope: string;
  frequency_scope: string[];
  recommended_window?: {
    claim_period_start?: string;
    claim_period_end?: string;
    as_of_date?: string;
    end_period_basis?: string;
    recommended_start_date: string;
    recommended_end_date: string;
    lookback_days: number;
    lookback_basis: string;
    frequency_scope: string[];
    basis: string;
    recommendation_type: string;
    explanation: string;
  } | null;
  inventory_window: { start_date?: string | null; end_date?: string | null; basis: string };
  provider_availability_assessment: {
    status: string;
    message: string;
    missing_period_assessment: string;
    missing_period_note: string;
  };
  stored_data_inventory: {
    series_with_current_observations: number;
    series_with_observations_in_inventory_window: number;
    selected_series: number;
    current_observation_rows: number;
    collection_window_observation_rows: number;
    source_timed_observation_rows: number;
    linked_release_published_at_rows: number;
    linked_release_vintage_rows: number;
    observation_date_only_rows: number;
    unknown_or_unresolved_timing_rows: number;
    basis: string;
  };
  preflight: {
    blocking_issues: Array<{ code: string; severity: string; message: string }>;
    warnings: Array<{ code: string; severity: string; message: string }>;
    can_create_run: boolean;
  };
  series: MarketEnvironmentAcquisitionSeriesGuidance[];
};

export type MarketEnvironmentDimension = {
  dimension_code: string;
  display_name: string;
  description: string;
  core_dimension: boolean;
  methodology_status: string;
  display_order: number;
};

export type MarketEnvironmentObservation = {
  id: number;
  series_id: string;
  observation_period_start: string;
  observation_period_end?: string | null;
  vintage_date?: string | null;
  temporal_availability_basis: string;
  revision_number: number;
  raw_value?: string | null;
  normalized_value?: string | null;
  unit?: string | null;
  source_value_text?: string | null;
  observed_at?: string | null;
  released_at?: string | null;
  is_current: boolean;
  ingested_at: string;
};

export type MarketEnvironmentObservationPage = {
  items: MarketEnvironmentObservation[];
  total: number;
  limit: number;
  offset: number;
  has_next: boolean;
  has_previous: boolean;
};

export type MarketEnvironmentRelease = {
  id: string;
  source_id: string;
  source_code?: string | null;
  source_name?: string | null;
  dataset_id?: string | null;
  dataset_code?: string | null;
  dataset_name?: string | null;
  series_code?: string | null;
  series_name?: string | null;
  source_release_key: string;
  release_name?: string | null;
  published_at?: string | null;
  reference_period_start?: string | null;
  reference_period_end?: string | null;
  vintage_date?: string | null;
  created_at?: string | null;
  release_metadata: Record<string, unknown>;
};

export type MarketEnvironmentReleasePage = {
  items: MarketEnvironmentRelease[];
  total: number;
  limit: number;
  offset: number;
  has_next: boolean;
  has_previous: boolean;
  summary: {
    total: number;
    with_publication_timestamp: number;
    with_reference_period: number;
    with_vintage: number;
    providers_represented: number;
  };
};

export type MarketEnvironmentReleaseQuery = {
  source_code?: string;
  search?: string;
  published_from?: string;
  published_to?: string;
  metadata_status?: string;
  limit: number;
  offset: number;
  exclude_source_ids?: string[];
};

export type MarketEnvironmentIndicator = {
  id: number;
  series_id: string;
  series_code?: string | null;
  series_name?: string | null;
  provider_code?: string | null;
  provider_name?: string | null;
  dataset_code?: string | null;
  dataset_name?: string | null;
  dimension_code: string;
  indicator_code: string;
  methodology_version: string;
  observation_period_start: string;
  vintage_date?: string | null;
  indicator_value?: string | null;
  unit?: string | null;
  direction: string;
  result_status: string;
  input_observation_ids: number[];
  methodology_metadata?: Record<string, unknown>;
  calculated_at?: string | null;
};

export type MarketEnvironmentIndicatorPage = {
  items: MarketEnvironmentIndicator[];
  total: number;
  limit: number;
  offset: number;
  has_next: boolean;
  has_previous: boolean;
};

export type MarketEnvironmentAnalyticsBatch = {
  id: string;
  scope_code: string;
  indicator_code: string;
  methodology_version: string;
  execution_engine_version: string;
  start_date?: string | null;
  end_date?: string | null;
  target_period?: string | null;
  comparison_basis: string;
  status: string;
  selected_series_count: number;
  periods_evaluated: number;
  outputs_computed: number;
  outputs_persisted: number;
  outputs_reused: number;
  outputs_skipped: number;
  result_count: number;
  input_observation_count: number;
  started_at?: string | null;
  completed_at?: string | null;
  created_at?: string | null;
  request_hash: string;
  summary?: Record<string, unknown>;
};

export type MarketEnvironmentAnalyticsBatchPage = {
  items: MarketEnvironmentAnalyticsBatch[];
  total: number;
  limit: number;
  offset: number;
  has_next: boolean;
  has_previous: boolean;
};

export type MarketEnvironmentAnalyticsTimelineResult = {
  id: number;
  batch_id: string;
  batch_sequence: number;
  indicator_id?: number | null;
  series_id: string;
  series_code: string;
  series_name: string;
  provider_code?: string | null;
  provider_name?: string | null;
  dataset_code?: string | null;
  dataset_name?: string | null;
  dimension_code: string;
  indicator_code: string;
  methodology_version: string;
  observation_period_start?: string | null;
  comparison_period_start?: string | null;
  indicator_value?: string | null;
  unit?: string | null;
  result_status: string;
  reason_code?: string | null;
  explanation?: string | null;
  direction: string;
  change_sign: string;
  input_observation_ids: number[];
  input_snapshot: Array<Record<string, unknown>>;
  methodology_metadata: Record<string, unknown>;
  persisted_new: boolean;
  calculated_at?: string | null;
};

export type MarketEnvironmentAnalyticsTimelinePage = {
  batch: MarketEnvironmentAnalyticsBatch & { summary?: Record<string, unknown> };
  items: MarketEnvironmentAnalyticsTimelineResult[];
  total: number;
  limit: number;
  offset: number;
  has_next: boolean;
  has_previous: boolean;
};

export type MarketEnvironmentAnalyticsScope = "LATEST" | "SINGLE_PERIOD" | "DATE_RANGE" | "FULL_HISTORY";

export type MarketEnvironmentIndicatorMethod = {
  code: string;
  version: string;
  name: string;
  minimum_points: number;
  description: string;
  formula: string;
  unit_rule: string;
  input_requirements: string;
};

export type MarketEnvironmentSeriesAvailability = {
  series_id: string;
  available_observations: number;
  latest_period?: string | null;
  with_provider_release_time: number;
  with_source_vintage: number;
  unknown_temporal_availability: number;
  availability_basis: string;
};

export type MarketEnvironmentIndicatorRecomputeResult = {
  series_id: string;
  series_code: string;
  series_name: string;
  dimension_code: string;
  provider_code?: string | null;
  provider_name?: string | null;
  dataset_code?: string | null;
  dataset_name?: string | null;
  indicator_code: string;
  methodology_name: string;
  methodology_version: string;
  methodology_description: string;
  methodology_formula: string;
  value?: string | number | null;
  unit?: string | null;
  status: string;
  direction: string;
  change_sign: string;
  inputs: number[];
  period_start?: string | null;
  comparison_period_start?: string | null;
  minimum_points: number;
  available_points: number;
  ignored_invalid_value_count: number;
  input_temporal_availability_bases?: string[];
  input_source_release_timestamp_count?: number;
  input_source_vintage_count?: number;
  point_in_time_eligibility?: string;
  calculation_basis?: string;
  reason_code?: string | null;
  explanation?: string | null;
  persisted: boolean;
  persisted_indicator_id?: number;
};

export type MarketEnvironmentState = {
  id: string;
  scope_code: string;
  as_of_date: string;
  dimension_code: string;
  state_label: string;
  directional_state: string;
  confidence_band: string;
  series_observed: number;
  series_expected: number;
  freshness_status: string;
  coherence_status: string;
  methodology_version: string;
  lineage: Record<string, unknown>;
  generated_at: string;
  snapshot_id?: string;
};

export type MarketEnvironmentStateSnapshot = {
  snapshot_id: string;
  scope_code: string;
  as_of_date: string;
  generated_at: string;
  state_record_count: number;
  dimension_count: number;
  methodology_version: string;
  coherence_status: string;
};

export type MarketEnvironmentStateSnapshotPage = {
  items: MarketEnvironmentStateSnapshot[];
  total: number;
};

export type MarketEnvironmentStateSnapshotResult = {
  snapshot_id: string;
  scope_code: string;
  as_of_date: string;
  generated_at: string;
  methodology_version: string;
  dimension_count: number;
  state_record_count: number;
  dimensions: Array<{
    dimension_code: string;
    state_label: string;
    directional_state: string;
    confidence_band: string;
    series_observed: number;
    series_expected: number;
    freshness_status: string;
    coherence_status: string;
  }>;
  coherence?: { status?: string; [key: string]: unknown };
  temporal_eligibility?: Record<string, unknown>;
};

export type MarketEnvironmentAcquisitionRun = {
  id: string;
  status: string;
  /** Queue acknowledgement returned by execute/retry requests. */
  queued?: boolean;
  /** Provider collection is performed by the dedicated worker, not the API request. */
  execution_mode?: string | null;
  requested_start_date?: string | null;
  requested_end_date?: string | null;
  requested_series_codes: string[];
  attempt_count: number;
  max_attempts?: number;
  records_received: number;
  records_inserted: number;
  records_revised: number;
  records_unchanged: number;
  created_at?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  provider_diagnostics?: Array<{ series_code?: string; code?: string; message: string }>;
  source_id?: string;
  dataset_id?: string;
};

export type MarketEnvironmentAcquisitionRunPage = {
  items: MarketEnvironmentAcquisitionRun[];
  total: number;
  limit: number;
  offset: number;
  has_next: boolean;
  has_previous: boolean;
};

export type MarketEnvironmentAuditEvent = {
  id: string;
  event_type: string;
  entity_type: string;
  entity_id: string;
  event_payload: Record<string, unknown>;
  actor_user_id?: number | null;
  created_at: string;
};

export type MarketEnvironmentClaimContext = {
  id: string;
  workspace_id: number;
  claim_id: number;
  version_number: number;
  snapshot_version: number;
  scope_period_start?: string | null;
  scope_period_end?: string | null;
  market_scope_code: string;
  context_status: string;
  relevance_basis: Record<string, unknown>;
  dimension_codes: string[];
  context_payload: Record<string, unknown>;
  snapshot_hash: string;
  created_at: string;
};

export type MarketEnvironmentObservationFilters = {
  series_id?: string;
  dimension_code?: string;
  start_date?: string;
  end_date?: string;
  limit?: number;
};

const root = (workspaceId: number) =>
  `/workspaces/${workspaceId}/market-environment`;

function queryString(values: Record<string, string | number | string[] | undefined | null>) {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (Array.isArray(value)) {
      value.forEach((item) => {
        if (item !== undefined && item !== null && String(item).trim() !== "") params.append(key, String(item));
      });
    } else if (value !== undefined && value !== null && String(value).trim() !== "") {
      params.set(key, String(value));
    }
  });
  const encoded = params.toString();
  return encoded ? `?${encoded}` : "";
}

export type MarketEnvironmentContemporaneousStateMaterialization = {
  status: "MATERIALIZED" | "ALREADY_MATERIALIZED" | "BLOCKED_SCOPE_MAPPING" | "BLOCKED" | string;
  already_materialized: boolean;
  snapshot_id: string | null;
  scope_code: string;
  scope_descriptor: Record<string, unknown>;
  as_of_date: string;
  generated_at: string;
  dimension_count: number;
  state_record_count: number;
  eligible_for_claim_period: boolean;
  claim_id: number;
  claim_version_number: number;
  claim_period_end: string | null;
  daily_schedule_enabled: boolean;
  scheduled_time_utc?: string;
  schedule_note?: string;
  limitation?: string;
  temporal_eligibility?: { eligible: number; unknown: number; future: number };
  scope_mapping_summary?: {
    dimensions_total: number;
    dimensions_with_applicable_series: number;
    dimensions_without_applicable_series: number;
    applicable_series_total: number;
  };
  methodology_version?: string;
};

export const marketEnvironmentApi = {
  getOverview: (workspaceId: number) =>
    apiFetch<MarketEnvironmentOverview>(`${root(workspaceId)}/overview`),
  getSources: (workspaceId: number) =>
    apiFetch<MarketEnvironmentSource[]>(`${root(workspaceId)}/sources`),
  getConnectors: (workspaceId: number) =>
    apiFetch<MarketEnvironmentConnector[]>(`${root(workspaceId)}/connectors`),
  updateConnector: (
    workspaceId: number,
    connectorCode: string,
    payload: {
      enabled?: boolean;
      licensing_status?: string;
      configuration?: Record<string, unknown>;
      credential_env_names?: string[];
    },
  ) =>
    apiFetch<Partial<MarketEnvironmentConnector>>(
      `${root(workspaceId)}/connectors/${encodeURIComponent(connectorCode)}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    ),
  getDatasets: (workspaceId: number, sourceCode?: string) =>
    apiFetch<MarketEnvironmentDataset[]>(
      `${root(workspaceId)}/datasets${queryString({ source_code: sourceCode })}`,
    ),
  getSeries: (workspaceId: number, dimensionCode?: string) =>
    apiFetch<MarketEnvironmentSeries[]>(
      `${root(workspaceId)}/series${queryString({ dimension_code: dimensionCode })}`,
    ),
  getDimensions: (workspaceId: number) =>
    apiFetch<MarketEnvironmentDimension[]>(`${root(workspaceId)}/dimensions`),
  getObservations: (workspaceId: number, filters: MarketEnvironmentObservationFilters = {}) =>
    apiFetch<MarketEnvironmentObservation[]>(
      `${root(workspaceId)}/observations${queryString(filters)}`,
    ),
  getObservationPage: (workspaceId: number, filters: {
    series_id?: string;
    dimension_code?: string;
    start_date?: string;
    end_date?: string;
    limit: number;
    offset: number;
    exclude_series_ids?: string[];
  }) =>
    apiFetch<MarketEnvironmentObservationPage>(
      `${root(workspaceId)}/observations${queryString({ ...filters, paged: "true" })}`,
    ),
  getReleases: (workspaceId: number, sourceCode?: string, limit = 250) =>
    apiFetch<MarketEnvironmentRelease[]>(
      `${root(workspaceId)}/releases${queryString({ source_code: sourceCode, limit })}`,
    ),
  getReleasePage: (workspaceId: number, filters: MarketEnvironmentReleaseQuery) =>
    apiFetch<MarketEnvironmentReleasePage>(
      `${root(workspaceId)}/releases${queryString({ ...filters, paged: "true" })}`,
    ),
  getIndicators: (
    workspaceId: number,
    filters: { series_id?: string; dimension_code?: string; limit?: number } = {},
  ) =>
    apiFetch<MarketEnvironmentIndicator[]>(
      `${root(workspaceId)}/indicators${queryString(filters)}`,
    ),
  getIndicatorPage: (
    workspaceId: number,
    filters: {
      series_id?: string; dimension_code?: string; indicator_code?: string; provider_code?: string; frequency?: string; search?: string;
      start_date?: string; end_date?: string; limit?: number; offset?: number; exclude_series_ids?: string[];
    } = {},
  ) =>
    apiFetch<MarketEnvironmentIndicatorPage>(
      `${root(workspaceId)}/indicators${queryString({ ...filters, paged: "true" })}`,
    ),
  getAnalyticsBatches: (
    workspaceId: number,
    filters: {
      limit?: number; offset?: number; indicator_code?: string; scope_code?: string; status?: string;
      search?: string; exclude_series_ids?: string[];
    } = {},
  ) =>
    apiFetch<MarketEnvironmentAnalyticsBatchPage>(
      `${root(workspaceId)}/analytics/batches${queryString(filters)}`,
    ),
  getAnalyticsBatchResults: (
    workspaceId: number,
    batchId: string,
    filters: { limit?: number; offset?: number; exclude_series_ids?: string[] } = {},
  ) =>
    apiFetch<MarketEnvironmentAnalyticsTimelinePage>(
      `${root(workspaceId)}/analytics/batches/${encodeURIComponent(batchId)}/results${queryString(filters)}`,
    ),
  getIndicatorMethods: (workspaceId: number) =>
    apiFetch<MarketEnvironmentIndicatorMethod[]>(`${root(workspaceId)}/analytics/methods`),
  getAnalyticsAvailability: (workspaceId: number, seriesIds: string[]) =>
    apiFetch<MarketEnvironmentSeriesAvailability[]>(
      `${root(workspaceId)}/analytics/availability${queryString({ series_ids: seriesIds })}`,
    ),
  getStates: (workspaceId: number, scopeCode = "GLOBAL", limit = 100) =>
    apiFetch<MarketEnvironmentState[]>(
      `${root(workspaceId)}/states${queryString({ scope_code: scopeCode, limit })}`,
    ),
  getStateSnapshots: (workspaceId: number, scopeCode = "GLOBAL", limit = 50) =>
    apiFetch<MarketEnvironmentStateSnapshotPage>(
      `${root(workspaceId)}/states/snapshots${queryString({ scope_code: scopeCode, limit })}`,
    ),
  createStateSnapshot: (workspaceId: number, scopeCode = "GLOBAL", asOfDate?: string) =>
    apiFetch<MarketEnvironmentStateSnapshotResult>(
      `${root(workspaceId)}/states/snapshot${queryString({ scope_code: scopeCode, as_of_date: asOfDate })}`,
      { method: "POST" },
    ),
  getAcquisitionRuns: (workspaceId: number, limit = 50) =>
    apiFetch<MarketEnvironmentAcquisitionRun[]>(
      `${root(workspaceId)}/acquisition/runs${queryString({ limit })}`,
    ),
  getAcquisitionRunPage: (
    workspaceId: number,
    filters: { limit?: number; offset?: number; exclude_source_ids?: string[]; exclude_dataset_ids?: string[] } = {},
  ) =>
    apiFetch<MarketEnvironmentAcquisitionRunPage>(
      `${root(workspaceId)}/acquisition/runs${queryString({ ...filters, paged: "true" })}`,
    ),
  getAcquisitionIntelligence: (
    workspaceId: number,
    datasetCode: string,
    filters: {
      start_date?: string;
      end_date?: string;
      claim_period_start?: string;
      claim_period_end?: string;
      collection_mode?: string;
      series_codes?: string[];
    } = {},
  ) =>
    apiFetch<MarketEnvironmentAcquisitionIntelligence>(
      `${root(workspaceId)}/acquisition/intelligence/${encodeURIComponent(datasetCode)}${queryString(filters)}`,
    ),
  createAcquisitionRun: (
    workspaceId: number,
    payload: {
      dataset_code: string;
      series_codes: string[];
      start_date?: string;
      end_date?: string;
      idempotency_key?: string;
    },
  ) =>
    apiFetch<MarketEnvironmentAcquisitionRun>(`${root(workspaceId)}/acquisition/runs`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  executeAcquisitionRun: (workspaceId: number, runId: string) =>
    apiFetch<MarketEnvironmentAcquisitionRun>(
      `${root(workspaceId)}/acquisition/runs/${encodeURIComponent(runId)}/execute`,
      { method: "POST" },
    ),
  retryAcquisitionRun: (workspaceId: number, runId: string) =>
    apiFetch<MarketEnvironmentAcquisitionRun>(
      `${root(workspaceId)}/acquisition/runs/${encodeURIComponent(runId)}/retry`,
      { method: "POST" },
    ),
  recomputeAnalytics: (
    workspaceId: number,
    payload: {
      series_ids: string[];
      indicator_code: string;
      calculation_scope: MarketEnvironmentAnalyticsScope;
      start_date?: string;
      end_date?: string;
      target_period?: string;
      comparison_basis?: "REGISTERED_METHOD_DEFAULT";
      idempotency_key?: string;
    },
  ) =>
    apiFetch<{
      batch: MarketEnvironmentAnalyticsBatch;
      message: string;
    }>(
      `${root(workspaceId)}/analytics/recompute`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  getAuditEvents: (workspaceId: number, limit = 250) =>
    apiFetch<MarketEnvironmentAuditEvent[]>(
      `${root(workspaceId)}/audit-events${queryString({ limit })}`,
    ),
  materializeContemporaneousClaimStates: (workspaceId: number, claimId: number, versionNumber: number) =>
    apiFetch<MarketEnvironmentContemporaneousStateMaterialization>(
      `${root(workspaceId)}/states/materialize-for-claim/${claimId}${queryString({ version_number: versionNumber })}`,
      { method: "POST" },
    ),
  getClaimContext: (workspaceId: number, claimId: number, versionNumber: number) =>
    apiFetch<MarketEnvironmentClaimContext>(
      `${root(workspaceId)}/claim-context/${claimId}${queryString({ version_number: versionNumber })}`,
    ),
  materializeClaimContext: (workspaceId: number, claimId: number, versionNumber: number) =>
    apiFetch<MarketEnvironmentClaimContext>(
      `${root(workspaceId)}/claim-context/${claimId}/materialize${queryString({ version_number: versionNumber })}`,
      { method: "POST" },
    ),
};
