/** Shared, versioned API contracts for Claim Evidence Intelligence presentation. */

export const TIMELINE_EVENT_CONTRACT_VERSION = "1.2.0" as const;
export const RELATIONSHIP_GRAPH_CONTRACT_VERSION = "1.1.0" as const;
export const CEI_ASSESSMENT_CONTRACT_VERSION = "1.1.0" as const;
export const CEI_FINDING_CONTRACT_VERSION = "1.1.0" as const;
export const CEI_EVIDENCE_DISPOSITION_CONTRACT_VERSION = "1.0.0" as const;
export const CEI_CONTINUOUS_ASSURANCE_CONTRACT_VERSION = "1.1.0" as const;

export type TimelineTimezoneState =
  | "EXPLICIT_TIMEZONE"
  | "TIMEZONE_NOT_PROVIDED_BY_SOURCE"
  | "DATE_ONLY_NO_INSTANT"
  | "UNPARSEABLE_SOURCE_TIME"
  | "NOT_SUPPLIED"
  | string;

export interface TimelineEventRecord {
  composite_snapshot_id?: string | null;
  item_id?: string;
  event_id?: string;
  registry_object_id?: string | null;
  provided_registry_object_id?: string | null;
  title?: string;
  text?: string;
  display_summary?: string;
  status?: string;
  event_kind?: string;
  evidence_type?: string;
  source_system_id?: string | null;
  source_connection_id?: string | null;
  source_schema_version?: string | null;
  source_event_time?: string | null;
  source_event_time_utc?: string | null;
  source_event_timezone_state?: TimelineTimezoneState;
  source_observed_at?: string | null;
  source_observed_at_utc?: string | null;
  source_observation_timezone_state?: TimelineTimezoneState;
  evidence_period_start?: string | null;
  evidence_period_start_utc?: string | null;
  evidence_period_start_timezone_state?: TimelineTimezoneState;
  evidence_period_end?: string | null;
  evidence_period_end_utc?: string | null;
  evidence_period_end_timezone_state?: TimelineTimezoneState;
  ingested_at?: string | null;
  temporal_basis?: string;
  temporal_confidence?: string;
  eligibility_state?: string;
  source_metric?: Record<string, unknown> | null;
  display_timezone?: string | null;
  question_refs?: string[];
  effective_question_ref?: string;
  requirement_ids?: string[];
  matched_registry_object_ids?: string[];
  lineage_state?: string;
  qualification?: string;
  [key: string]: unknown;
}

export interface RelationshipGraphNode {
  composite_snapshot_id?: string | null;
  node_id: string;
  node_type: string;
  label: string;
  status?: string;
  claim_ref?: string;
  question_refs?: string[];
  registry_object_id?: string;
  detail?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface RelationshipGraphEdge {
  composite_snapshot_id?: string | null;
  edge_id: string;
  source_node_id: string;
  target_node_id: string;
  relationship_type: string;
  status: string;
  basis?: string;
  matched_registry_object_ids?: string[];
  qualification?: string | null;
  claim_ref?: string;
  question_refs?: string[];
  [key: string]: unknown;
}

export interface RelationshipGraphSummary {
  node_count?: number;
  edge_count?: number;
  node_limit?: number;
  edge_limit?: number;
  omitted_nodes_by_projection_limit?: number;
  omitted_edges_by_projection_limit?: number;
  established_object_linked_edge_count?: number;
  unresolved_candidate_edge_count?: number;
  configured_profile_families_are_not_edges?: boolean;
  unmatched_edges_rendered_as_established?: boolean;
  conflicted_edge_count?: number;
  source_metric_node_count?: number;
  source_metric_registry_link_count?: number;
  source_metric_unresolved_reference_count?: number;
  source_metric_conflicted_count?: number;
  nodes_without_snapshot_id?: number;
  edges_without_snapshot_id?: number;
  [key: string]: unknown;
}

export interface RelationshipGraphRecord {
  composite_snapshot_id?: string | null;
  schema_version?: string;
  claim_ref?: string;
  version_number?: number | null;
  snapshot_context?: string;
  nodes?: RelationshipGraphNode[];
  edges?: RelationshipGraphEdge[];
  summary?: RelationshipGraphSummary;
  boundary?: string;
  [key: string]: unknown;
}

export type CEIAssessmentOutcome =
  | "SUPPORTED_WITHIN_SCOPE"
  | "PARTIALLY_SUPPORTED"
  | "CONTRADICTED"
  | "CONFLICTED"
  | "NOT_ESTABLISHED"
  | "UNABLE_TO_ASSESS"
  | "NOT_APPLICABLE"
  | "MIXED_REQUIREMENT_OUTCOMES"
  | string;

export interface CEIMaterialFindingContract {
  contract_version?: string;
  finding_id?: string;
  finding_kind?: string;
  claim_ref?: string;
  claim_type?: string;
  claim_version?: number | null;
  snapshot_id?: string | null;
  effective_question_ref?: string;
  requirement_ids?: string[];
  unresolved_requirement_reference_tokens?: string[];
  requirement_linkage_state?: string;
  observation?: Record<string, unknown>;
  evidence_basis?: Record<string, unknown>;
  evaluation?: Record<string, unknown>;
  limitation_and_uncertainty?: Record<string, unknown>;
  consequence?: Record<string, unknown>;
  next_action?: Record<string, unknown>;
  revalidation?: Record<string, unknown>;
  lineage?: Record<string, unknown>;
  evidence_disposition?: Array<Record<string, unknown>>;
  source_finding_ids?: string[];
  unresolved_finding_reference_tokens?: string[];
  [key: string]: unknown;
}

export interface CEIAssessmentContract {
  contract_version?: string;
  assessment_id?: string;
  assessment_target?: Record<string, unknown>;
  intended_reliance?: Record<string, unknown>;
  subject_and_scope?: Record<string, unknown>;
  assessment_criteria?: Record<string, unknown>;
  evidence_contract?: Record<string, unknown>;
  evaluation_summary?: Record<string, unknown>;
  follow_up_action_count?: number;
  follow_up_action_linkage_summary?: Record<string, unknown>;
  requirement_lineage_summary?: Record<string, unknown>;
  continuous_assurance_contract_version?: string;
  boundaries?: string[];
  [key: string]: unknown;
}

export interface CEIEvidenceDisposition {
  contract_version?: string;
  requirement_id?: string;
  expected_classes?: string[];
  observed_classes?: string[];
  eligible_classes?: string[];
  not_represented_classes?: string[];
  observed_not_eligible_classes?: string[];
  eligibility_unknown_classes?: string[];
  conflicted_classes?: string[];
  stale_classes?: string[];
  insufficient_classes?: string[];
  mapping_state?: string;
  eligibility_state?: string;
  acquisition_state?: string;
  source_basis?: string;
  population_counts_are_sufficiency?: boolean;
}

export interface CEIRevalidationImpact extends Record<string, unknown> {
  impact_state?: "NO_MATERIAL_IMPACT_IDENTIFIED" | "POTENTIAL_IMPACT" | "CONFIRMED_IMPACT" | "UNABLE_TO_DETERMINE" | "NOT_EVALUATED" | string;
  impact_state_origin?: string;
  impact_evaluation_state?: string;
  impact_scope_state?: string;
  baseline_snapshot_id?: string | null;
  detected_change_ref?: string | null;
  baseline_conclusion?: unknown;
  current_conclusion?: unknown;
  dependency_linkage_state?: string;
  historical_snapshot_mutated?: boolean;
}

export interface CEIFollowUpAction extends Record<string, unknown> {
  action_id?: string;
  title?: string;
  text?: string;
  display_summary?: string;
  action_category?: string;
  action_target?: string | Record<string, unknown>;
  expected_outcome?: string;
  acceptance_criteria?: string | string[];
  governed_priority?: string;
  priority_policy_version?: string;
  priority_state?: string;
  priority_factors?: Record<string, unknown>;
  priority_explanation?: string;
  responsible_party?: string;
  workflow_status?: string;
  dependency_ids?: string[];
  source_finding_ids?: string[];
  unresolved_finding_reference_tokens?: string[];
  action_readiness?: Record<string, unknown>;
  action_deduplication_key?: string;
  deduplication_scope?: string;
  prior_action_ids?: string[];
  closure_evidence_refs?: string[];
  reassessment_required_before_resolution?: boolean | null;
  action_basis?: string;
  action_boundary?: string;
  finding_contract?: CEIMaterialFindingContract;
}
