export type TemporalSourceFacts = {
  decisionId?: string;
  committeeName?: string;
  strategyName?: string;
  decisionStatus?: string;
  eventOccurredAt?: string;
  effectiveFrom?: string;
  sourceObservedAt?: string;
  sourceAsOfAt?: string;
  sourcePublishedAt?: string;
  acquiredAt?: string;
  effectiveTo?: string;
  observationPeriodStart?: string;
  observationPeriodEnd?: string;
  sourceVintageDate?: string;
  sourceTimezone: string;
  eventTimePrecision: "EXACT" | "DATE_ONLY" | "UNKNOWN";
  hasSourceTemporalFacts: boolean;
};

export function extractTemporalSourceFacts(inspection: unknown): TemporalSourceFacts;
export function canonicalReferencesMatch(left: unknown, right: unknown): boolean;
export function matchingSupersessionCandidates(records: unknown, sourceReference: unknown): Record<string, unknown>[];

export function temporalPayloadFieldsFromSourceFacts(facts: TemporalSourceFacts): Record<string, string>;
