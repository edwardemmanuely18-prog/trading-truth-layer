import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Workflow 01 — Evidence-to-Claim Governance | TTL Guidebooks",
  description:
    "Connect source acquisition, canonical evidence, claim-specific review, governance and verification into one traceable workflow.",
  alternates: {
    canonical: "/guidebooks/workflows/evidence-to-claim-governance",
  },
};

export default async function Workflow01GuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "workflow-01-evidence-to-claim-governance.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="01"
      domainTitle="Evidence-to-Claim Governance"
      contentLabel="Workflow"
      showOperationalLink={false}
      publicReaderPath="/guidebooks/workflows/evidence-to-claim-governance"
    />
  );
}