import { PublicLegalDocumentShell } from "@/components/public-documents/PublicLegalDocumentShell";
import { createPublicLegalPageMetadata } from "@/lib/public-legal-documents/metadata";
import { publicLegalDocuments } from "@/lib/public-legal-documents/registry";

const document = publicLegalDocuments.risk_disclosure;

export const metadata = createPublicLegalPageMetadata(document);

export default function RiskPage() {
  return <PublicLegalDocumentShell document={document} />;
}
