import { PublicLegalDocumentShell } from "@/components/public-documents/PublicLegalDocumentShell";
import { createPublicLegalPageMetadata } from "@/lib/public-legal-documents/metadata";
import { publicLegalDocuments } from "@/lib/public-legal-documents/registry";

const document = publicLegalDocuments.terms_of_service;

export const metadata = createPublicLegalPageMetadata(document);

export default function TermsPage() {
  return <PublicLegalDocumentShell document={document} />;
}
