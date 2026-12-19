import { apiFetch } from "@/lib/api";

export type EventTimePrecision = "INSTANT" | "DATE_ONLY" | "INTERVAL" | "UNKNOWN";
export type EventOccurrenceStatus = "OBSERVED" | "REPORTED" | "ASSERTED" | "INFERRED" | "UNRESOLVED";
export type EventIdentityState = "RESOLVED" | "CANDIDATE" | "DISPUTED" | "SUPERSEDED";
export type EventEpistemicStatus =
  | "OBSERVED_IN_SOURCE"
  | "REPORTED_BY_SOURCE"
  | "CORROBORATED"
  | "CONFLICTED"
  | "NOT_ESTABLISHED";

export type CanonicalEventV2 = {
  event_id: string;
  workspace_id: number;
  event_type: string;
  title: string;
  description?: string | null;
  occurrence_status: EventOccurrenceStatus;
  identity_basis?: string;
  identity_state: EventIdentityState;
  source_owner_domain: string;
  source_object_type: string;
  source_canonical_id: string;
  source_event_id: string;
  identity_fingerprint?: string;
  time_precision: EventTimePrecision;
  occurred_at?: string | null;
  occurrence_date?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  source_timezone?: string | null;
  created_at?: string | null;
};

export type EventSourceObservationV2 = {
  observation_id: string;
  workspace_id: number;
  event_id: string;
  source_owner_domain: string;
  source_object_type: string;
  source_canonical_id: string;
  source_version?: string | null;
  source_snapshot_id?: string | null;
  source_domain?: string | null;
  source_event_id: string;
  observation_idempotency_key: string;
  observation_fingerprint: string;
  source_identity_fingerprint: string;
  event_type: string;
  epistemic_status: EventEpistemicStatus;
  time_precision: EventTimePrecision;
  source_event_time?: string | null;
  source_event_date?: string | null;
  source_period_start?: string | null;
  source_period_end?: string | null;
  source_timezone?: string | null;
  source_published_at?: string | null;
  source_available_at?: string | null;
  source_observed_at?: string | null;
  source_vintage?: string | null;
  source_vintage_date?: string | null;
  acquired_at?: string | null;
  ingested_at?: string | null;
  source_hash?: string | null;
  limitations?: string[] | null;
};

export type EventRelationshipV2 = {
  relationship_id: string;
  supersedes_relationship_id?: string | null;
  workspace_id: number;
  event_id: string;
  relationship_type: string;
  target_owner_domain: string;
  target_object_type: string;
  target_canonical_id: string;
  target_version?: string | null;
  target_snapshot_id?: string | null;
  related_event_id?: string | null;
  relationship_state: "ACTIVE" | "ENDED" | "REVOKED" | "SUPERSEDED";
  effective_from?: string | null;
  effective_to?: string | null;
  basis: string;
  source_owner_domain?: string | null;
  source_object_type?: string | null;
  source_canonical_id?: string | null;
  source_version?: string | null;
  source_snapshot_id?: string | null;
  limitations?: string[] | null;
};

export type EventIdentityAdjudicationV2 = {
  adjudication_id: string;
  supersedes_adjudication_id?: string | null;
  workspace_id: number;
  left_event_id: string;
  right_event_id: string;
  decision: "SAME_OCCURRENCE" | "DISTINCT_OCCURRENCES" | "UNRESOLVED";
  decision_state: "PROPOSED" | "APPROVED" | "REJECTED" | "REVOKED";
  canonical_event_id?: string | null;
  basis: "SOURCE_CROSSWALK" | "AUTHORITATIVE_REFERENCE" | "HUMAN_REVIEW" | "INDEPENDENT_CORROBORATION";
  rationale: string;
  decided_at?: string | null;
  adjudicator_owner_domain?: string | null;
  adjudicator_object_type?: string | null;
  adjudicator_canonical_id?: string | null;
};



export type EventIdentityCandidateV2 = {
  left_event_id: string;
  right_event_id: string;
  event_type: string;
  title: string;
  left_source_owner_domain: string;
  left_source_object_type: string;
  left_source_canonical_id: string;
  left_identity_state: EventIdentityState;
  right_source_owner_domain: string;
  right_source_object_type: string;
  right_source_canonical_id: string;
  right_identity_state: EventIdentityState;
  time_precision: EventTimePrecision;
  occurred_at?: string | null;
  occurrence_date?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  match_signals: string[];
  review_state: "AWAITING_HUMAN_REVIEW";
};

export type EventCreateResult = {
  event: CanonicalEventV2;
  observation: EventSourceObservationV2;
  event_created: boolean;
  observation_created: boolean;
};

export type EventCreatePayload = {
  event_type: string;
  title: string;
  description?: string | null;
  occurrence_status: EventOccurrenceStatus;
  identity_state: "RESOLVED" | "CANDIDATE" | "DISPUTED";
  source_owner_domain: string;
  source_object_type: string;
  source_canonical_id: string;
  source_event_id: string;
  time_precision: EventTimePrecision;
  occurred_at?: string | null;
  occurrence_date?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  source_timezone?: string | null;
  epistemic_status: EventEpistemicStatus;
};

export type RelationshipCreatePayload = {
  relationship_type:
    | "INVOLVES_SUBJECT"
    | "AFFECTS_SUBJECT"
    | "CLAIM_ASSERTS_EVENT"
    | "CLAIM_REFERENCES_EVENT"
    | "CLASSIFIED_UNDER_PILLAR"
    | "SUPPORTED_BY_EVIDENCE"
    | "CONTRADICTED_BY_EVIDENCE"
    | "CORROBORATED_BY_EVIDENCE"
    | "EXAMINED_BY_IIS_CASE"
    | "CONTEXTUALIZED_BY_MARKET"
    | "RELATED_TO_EVENT";
  target_owner_domain: string;
  target_object_type: string;
  target_canonical_id: string;
  related_event_id?: string | null;
  relationship_state: "ACTIVE" | "ENDED" | "REVOKED" | "SUPERSEDED";
  basis:
    | "EXACT_CANONICAL_REFERENCE"
    | "EXACT_CLAIM_SCOPE"
    | "EXACT_SOURCE_LINEAGE"
    | "GOVERNED_ADJUDICATION"
    | "HUMAN_REVIEW"
    | "SOURCE_REPORTED_LINK";
  supersedes_relationship_id?: string | null;
};

export type IdentityAdjudicationCreatePayload = {
  left_event_id: string;
  right_event_id: string;
  decision: "SAME_OCCURRENCE" | "DISTINCT_OCCURRENCES" | "UNRESOLVED";
  decision_state: "PROPOSED" | "APPROVED" | "REJECTED" | "REVOKED";
  canonical_event_id?: string | null;
  basis: "SOURCE_CROSSWALK" | "AUTHORITATIVE_REFERENCE" | "HUMAN_REVIEW" | "INDEPENDENT_CORROBORATION";
  rationale: string;
  supersedes_adjudication_id?: string | null;
};

type WorkspaceItems<T> = {
  workspace_id: number;
  items: T[];
};

function eventBase(workspaceId: number): string {
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    throw new Error("A valid workspace identifier is required.");
  }
  return "/workspaces/" + String(workspaceId) + "/event-intelligence";
}

export async function listEventIntelligenceEvents(
  workspaceId: number,
  filters: { eventType?: string; identityState?: string; limit?: number } = {},
): Promise<WorkspaceItems<CanonicalEventV2>> {
  const query = new URLSearchParams();
  if (filters.eventType) query.set("event_type", filters.eventType);
  if (filters.identityState) query.set("identity_state", filters.identityState);
  query.set("limit", String(filters.limit ?? 100));
  return apiFetch<WorkspaceItems<CanonicalEventV2>>(
    eventBase(workspaceId) + "/events?" + query.toString(),
    { cache: "no-store" },
  );
}

export async function createEventIntelligenceEvent(
  workspaceId: number,
  payload: EventCreatePayload,
  idempotencyKey: string,
): Promise<EventCreateResult> {
  return apiFetch<EventCreateResult>(eventBase(workspaceId) + "/events", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function getEventIntelligenceDetail(
  workspaceId: number,
  eventId: string,
): Promise<{
  event: CanonicalEventV2;
  observations: EventSourceObservationV2[];
  relationships: EventRelationshipV2[];
}> {
  return apiFetch<{
    event: CanonicalEventV2;
    observations: EventSourceObservationV2[];
    relationships: EventRelationshipV2[];
  }>(
    eventBase(workspaceId) + "/events/" + encodeURIComponent(eventId),
    { cache: "no-store" },
  );
}

export async function createEventIntelligenceRelationship(
  workspaceId: number,
  eventId: string,
  payload: RelationshipCreatePayload,
): Promise<EventRelationshipV2> {
  return apiFetch<EventRelationshipV2>(
    eventBase(workspaceId) + "/events/" + encodeURIComponent(eventId) + "/relationships",
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export async function listEventIdentityAdjudications(
  workspaceId: number,
  filters: { decisionState?: string; limit?: number } = {},
): Promise<WorkspaceItems<EventIdentityAdjudicationV2>> {
  const query = new URLSearchParams();
  if (filters.decisionState) query.set("decision_state", filters.decisionState);
  query.set("limit", String(filters.limit ?? 100));
  return apiFetch<WorkspaceItems<EventIdentityAdjudicationV2>>(
    eventBase(workspaceId) + "/identity-adjudications?" + query.toString(),
    { cache: "no-store" },
  );
}

export async function createEventIdentityAdjudication(
  workspaceId: number,
  payload: IdentityAdjudicationCreatePayload,
): Promise<EventIdentityAdjudicationV2> {
  return apiFetch<EventIdentityAdjudicationV2>(
    eventBase(workspaceId) + "/identity-adjudications",
    { method: "POST", body: JSON.stringify(payload) },
  );
}


export async function listEventIdentityCandidates(
  workspaceId: number,
  limit = 50,
): Promise<WorkspaceItems<EventIdentityCandidateV2>> {
  const query = new URLSearchParams();
  query.set("limit", String(Math.max(1, Math.min(limit, 200))));
  return apiFetch<WorkspaceItems<EventIdentityCandidateV2>>(
    eventBase(workspaceId) + "/identity-candidates?" + query.toString(),
    { cache: "no-store" },
  );
}
