import { PublicLegalDocumentShell } from "@/components/public-documents/PublicLegalDocumentShell";
import { createPublicLegalPageMetadata } from "@/lib/public-legal-documents/metadata";
import { publicLegalDocuments } from "@/lib/public-legal-documents/registry";

const document = publicLegalDocuments.privacy_notice;

export const metadata = createPublicLegalPageMetadata(document);

export default function PrivacyPage() {
  return <PublicLegalDocumentShell document={document} />;
}
