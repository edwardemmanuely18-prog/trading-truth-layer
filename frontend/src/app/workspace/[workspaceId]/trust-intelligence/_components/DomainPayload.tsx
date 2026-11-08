import type { TrustIntelligenceSubdomainResponse } from "@/lib/api";
import { isRecord, record } from "./data";
import type { TIRecord } from "./types";

export default function DomainPayload({
  response,
}: {
  response: TrustIntelligenceSubdomainResponse | null;
}): TIRecord {
  if (!response) return {};
  if (isRecord(response.data)) return response.data;
  if (isRecord(response.subdomain)) return response.subdomain as unknown as TIRecord;
  return {};
}

export function domainMetadata(response: TrustIntelligenceSubdomainResponse | null): TIRecord {
  return record(response?.metadata);
}
