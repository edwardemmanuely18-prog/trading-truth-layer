import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Domain 02 — Evidence Registry | TTL Guidebooks",
  description: "A practical guide to finding, reviewing and understanding records in the Trading Truth Layer Evidence Registry.",
  alternates: {
    canonical: "/guidebooks/domains/evidence-registry",
  },
};

export default async function EvidenceRegistryGuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "domain-02-evidence-registry.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="02"
      domainTitle="Evidence Registry"
      operationalPath="evidence-explorer"
      publicReaderPath="/guidebooks/domains/evidence-registry"
    />
  );
}