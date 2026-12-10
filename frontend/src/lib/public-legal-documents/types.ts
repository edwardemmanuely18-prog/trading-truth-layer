export type PublicLegalDocumentStatus =
  | "DRAFT"
  | "STAGED"
  | "EFFECTIVE"
  | "SUPERSEDED"
  | "WITHDRAWN";

export type PublicLegalAcceptanceType = "AGREEMENT" | "ACKNOWLEDGEMENT" | "NONE";

export type PublicLegalContentBlock =
  | { type: "paragraph"; text: string }
  | { type: "list"; items: readonly string[] };

export type PublicLegalDocument = {
  documentKey: string;
  title: string;
  version: string;
  locale: string;
  jurisdictionScope: string;
  routePath: string;
  lifecycleStatus: PublicLegalDocumentStatus;
  publishedAt: string | null;
  effectiveAt: string | null;
  lastUpdatedAt: string | null;
  draftPreparedOn: string;
  acceptanceType: PublicLegalAcceptanceType;
  requiredContexts: readonly string[];
  requiresReacceptance: boolean;
  supersedesVersion: string | null;
  approvalReference: string | null;
  sourceDisposition: string;
  summary: string;
  introduction: readonly PublicLegalContentBlock[];
  sections: readonly {
    id: string;
    title: string;
    blocks: readonly PublicLegalContentBlock[];
  }[];
  contentSha256: string;
};
