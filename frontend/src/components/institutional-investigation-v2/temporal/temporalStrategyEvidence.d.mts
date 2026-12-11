export type StrategyEvidenceIdentity = {
  eligible: boolean;
  reason: string;
  strategyId?: string;
  portfolioId?: string;
  evidenceLinkId?: string;
  canonicalEvidenceId?: string;
  evidenceVersion?: string;
  sourceRecordType?: string;
};

export function resolveStrategyEvidenceIdentity(
  record: Record<string, unknown> | null | undefined,
): StrategyEvidenceIdentity;


export function normalizeStrategyInvestigationId(
  value: unknown,
): string | undefined;
