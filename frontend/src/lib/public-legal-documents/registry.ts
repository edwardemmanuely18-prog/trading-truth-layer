import termsJson from "@/content/public-legal-documents/terms_of_service/v1.0.3.json";
import privacyJson from "@/content/public-legal-documents/privacy_notice/v1.0.3.json";
import riskJson from "@/content/public-legal-documents/risk_disclosure/v1.0.3.json";
import refundJson from "@/content/public-legal-documents/refund_policy/v1.0.3.json";
import hashManifest from "@/content/public-legal-documents/content-hashes.json";
import type { PublicLegalDocument } from "./types";

function withHash<T extends object>(document: T, contentSha256: string): PublicLegalDocument {
  return { ...document, contentSha256 } as unknown as PublicLegalDocument;
}

export const publicLegalDocuments = {
  terms_of_service: withHash(termsJson, hashManifest.documents.terms_of_service),
  privacy_notice: withHash(privacyJson, hashManifest.documents.privacy_notice),
  risk_disclosure: withHash(riskJson, hashManifest.documents.risk_disclosure),
  refund_policy: withHash(refundJson, hashManifest.documents.refund_policy),
} as const;
