import type {
  TrustIntelligenceDomainResponse,
  TrustIntelligenceSubdomainResponse,
  TrustIntelligenceSubdomainSlug,
} from "@/lib/api";

export type TIRecord = Record<string, unknown>;

export type TIPageProps = {
  workspaceId: number;
};

export type TITitleConfig = {
  slug?: TrustIntelligenceSubdomainSlug;
  title: string;
  description: string;
  eyebrow: string;
};

export type TIDomainData = TrustIntelligenceDomainResponse | TrustIntelligenceSubdomainResponse;
