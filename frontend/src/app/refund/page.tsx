import { PublicLegalDocumentShell } from "@/components/public-documents/PublicLegalDocumentShell";
import { createPublicLegalPageMetadata } from "@/lib/public-legal-documents/metadata";
import { publicLegalDocuments } from "@/lib/public-legal-documents/registry";

const document = publicLegalDocuments.refund_policy;

export const metadata = createPublicLegalPageMetadata(document);

export default function RefundPage() {
  return <PublicLegalDocumentShell document={document} />;
}
