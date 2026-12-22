import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Domain 06 — Investigation Centre | TTL Guidebooks",
  description:
    "A practical guide to the Institutional Investigation System: intake, authority, case governance, evidence, temporal reconstruction, analysis, findings, actions, reporting and closure.",
  alternates: {
    canonical: "/guidebooks/domains/investigation-centre",
  },
};

export default async function InvestigationCentreGuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "domain-06-investigation-centre.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="06"
      domainTitle="Investigation Centre"
      operationalPath="institutional-investigation-v2"
      publicReaderPath="/guidebooks/domains/investigation-centre"
    />
  );
}